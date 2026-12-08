"""S2 1차 거르기: 상품명·주소만으로 브랜드 → 제품군 → 리리부 순서로 판정한다. 중복은 여기서 빼지 않고 S5가 접속 후 URL로 본다(2026-11-23).

판정 순서는 bundle/flow.json의 s2 본선 판단 단계(seq 순, 단계 안에서는 checks 순)가 정한다(flow_steps.py). 지금 순서:
d_brand(검색어 제품군 해석 → 브랜드 이름 → 상품명 맨 앞 브랜드)
→ d_category(식기세척기 조사 국가 → 리테일러별 상품명 규칙, URL 분류 규칙의 제품군 밖(D143) → OSM 상품명 제외 단어 → 검색 행 제품군 단어)
→ d_keyword(리테일러별 상품명 규칙, URL 분류 규칙의 부품(D143) → 제외 키워드 → 주소 리셀 표시 → 부품 의심 → 주소 메모).

페이지를 열어야 아는 판단(판매자, 실제 도착 주소)은 S3 이후에 한다. 규칙 값은 회차 폴더의 config에서 읽는다.
"""
import re
from collections import Counter
from urllib.parse import urlparse

import flow_steps
from common import ConfigError, RunPaths, get_logger, load_config, load_output_spec, new_parser, outputs_ready, read_csv, write_csv
from flow_steps import STEP_COLUMNS

BRAND_STAGE, CATEGORY_STAGE, KEYWORD_STAGE, DUPLICATE_STAGE = "①브랜드", "②제품군", "③리리부", "④중복"
KEEP, EXCLUDE, CHECK = "남김", "제외", "확인 필요"
# 묶음 상품 판정(D052)에서 대상 제품군 단어를 찾는 상품명 앞부분 단어 수. AI가 정한 값이다(사용자·EY 결정 아님, 2026-11-23).
# 왜 전체가 아니라 앞부분만 보나: 전체에서 찾으면 단품 설명의 기능 목록 단어가 대상 단어로 맞아 단품이 묶음으로 남는다.
#   실제 사례(10월 폴란드 MEDIAEXPERT): 'Kuchenka mikrofalowa HISENSE H28SO1 Speed Oven 7w1 Air Fry Grill Pizza Toster Suszarka …'
#   (Hisense 전자레인지 단품). 12번째 단어 Suszarka(여기서는 '식품 건조 기능')가 건조기 단어 suszark에 맞아, 전체에서 찾으면 남는다.
# 왜 8인가: 묶음은 본 상품을 상품명 맨 앞에 쓰고 끼워 주는 물건을 '+' 뒤에 붙인다. 확인한 진짜 묶음 92행(11월 연습 68 + 10월 24)은
#   대상 단어가 모두 1~6번째 단어에 있었다(가장 뒤: Sharaf DG 'Samsung Series 8 Front Load Washing Machine'의 Washing, 6번째).
#   12 이상으로 늘리면 위 전자레인지가 다시 묶음으로 남는다.
BUNDLE_HEAD_WORDS = 8
# 묶음 상품의 구성품을 잇는 기호와, 제외키워드 시트의 부품 종류 이름(part_in_bundle).
BUNDLE_JOINER, PART_KIND = "+", "부품"
OSM_FLOW, SEARCH_FLOW = "OSM", "검색"
SUMMARY_COLUMNS = ["흐름", "국가", "리테일러", "전체", BRAND_STAGE, CATEGORY_STAGE, KEYWORD_STAGE, DUPLICATE_STAGE, KEEP, CHECK]
# 검색 카드에 따로 있는 브랜드 값(S1b search_cards.csv의 카드에서확인되는브랜드 열, D191). 판정 재료로만 쓰고 내부판 열에는 넣지 않는다.
CARD_BRAND = "카드에서확인되는브랜드"
JUDGED_ELSEWHERE = ("브랜드", "제품코드", "페이지상태", "실제URL", "판매자", "판매자구분", "판매자근거")


def brand_regex(brand):
    parts = [re.escape(part) for part in brand.lower().replace("&", " ").split()]
    return re.compile(r"(?<![a-z0-9])" + r"[\s\-_&+]*".join(parts) + r"(?![a-z0-9])")


GLUED_MODEL = re.compile(r"[a-z]{0,2}\d[a-z0-9]{2,}")
GLUED_PREFIX = re.compile(r"[a-z]?\d{1,2}")
GLUED_WORD_MIN = 6
GLUED_NUMBER = re.compile(r"\d{1,3}")  # 6글자 이상 브랜드 뒤 짧은 숫자: 페루 FALABELLA 'Lavadora Hisense10 Kg'(D162)


def glued_brand(brand, lowered):
    """브랜드가 띄어쓰기 없이 붙은 단어를 찾는다(2026-11-23, 11월 S2 조사).
    - 브랜드 바로 뒤에 모델 번호: Worten 'LGW4X7516TBB'(LG W4X7516TBB, 10월 Elgiganten에서 LG 모델로 확인)
    - 브랜드 바로 앞에 짧은 번호: Worten 'D5BOSCH WGH244A0ES'
    - 6글자 이상 브랜드 뒤에 다른 단어나 세 자리 이하 숫자: 페루 FALABELLA 'HisenseTop Mount', 'Hisense10 Kg'
    'electrolux' 속 'lg'처럼 일반 단어 속 글자는 잡지 않도록 붙은 나머지가 모델 번호 모양일 때만 본다."""
    key = brand.lower()
    if not key.isalpha():
        return False
    for word in re.findall(r"[a-z0-9]+", lowered):
        if word == key:
            continue
        rest = word[len(key):]
        if word.startswith(key) and (GLUED_MODEL.fullmatch(rest) or (len(key) >= GLUED_WORD_MIN and (rest.isalpha() or GLUED_NUMBER.fullmatch(rest)))):
            return True
        if word.endswith(key) and GLUED_PREFIX.fullmatch(word[:-len(key)]):
            return True
    return False


CJK = re.compile(r"[\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef]")


def keyword_regex(word):
    """제외 키워드 정규식. 한자·가나로 시작하는 단어는 띄어쓰기가 없어 앞 글자 경계를 보지 않는다(D144: 福利品이 문장 중간에 붙어도 잡는다)."""
    return re.compile(("" if CJK.match(word) else r"(?<![\w])") + re.escape(word))


def brand_prefix(brand, retailer, prefix):
    """osm_brand_prefix 리테일러면 대문자 브랜드의 맨 앞 영문 단어만 돌려준다(D142·D144). 아니면 대문자 브랜드 그대로."""
    brand = (brand or "").strip().upper()
    if brand == "LG ELECTRONICS":  # S1a 콘솔 쿼리 BRAND_KEY와 같게 LG로 본다(11월 Darty 4행, Amazon 1행이 브랜드로 잘못 빠졌음)
        return "LG"
    if prefix and retailer in prefix.get("retailers", []):
        found = re.match(prefix["pattern"], brand)
        if found:
            return found.group(1)
    return brand


def url_words(url):
    return urlparse(url).path.replace("/", " ").replace("-", " ").replace("_", " ")


class Rules:
    """설정 파일을 판정에 바로 쓸 수 있는 형태로 묶는다."""

    def __init__(self, brands, keywords, categories, retailer_rules, s0_input):
        self.brands, self.category_fallback, self.alias = brands["brands"], s0_input["category_fallback"], s0_input["country_alias"]
        self.categories, self.retailer_rules = categories, retailer_rules
        self.common = retailer_rules["common"]
        self.keywords = {country: [(item["type"], item["keyword"], keyword_regex(item["keyword"])) for item in items]
                         for country, items in keywords["keywords"].items()}
        self.brand_regexes = {}
        self.page_rule_text = {(rule["country"], rule["retailer"]): rule["text"] for rule in retailer_rules["page_rule_text"]}
        self.name_codes = {retailer: [(item["name"], item["stage"], re.compile(item["pattern"]), re.compile(item["unless"]) if item.get("unless") else None, item.get("how", "상품명 약어")) for item in items]
                           for retailer, items in categories.get("retailer_name_codes", {}).items() if not retailer.startswith("_")}
        unknown = sorted({stage for items in self.name_codes.values() for _, stage, *_ in items} - {CATEGORY_STAGE, KEYWORD_STAGE})
        if unknown:  # 제품군 단계와 리리부 단계가 자기 제외단계인 규칙만 보므로, 다른 값이면 어느 단계도 그 규칙을 쓰지 않는다
            raise ConfigError(f"categories.json retailer_name_codes의 stage는 {CATEGORY_STAGE} 또는 {KEYWORD_STAGE}여야 합니다: {unknown}")
        self.url_categories = [{**rule, "allow": re.compile(rule["allow"]), "parts": re.compile(rule["parts"])} for rule in retailer_rules.get("url_categories", [])]
        osm_names = set(categories.get("osm_negative", {}).get("names", []))
        self.osm_negative = [(item["name"], re.compile(item["pattern"])) for item in categories["negative"] if item["name"] in osm_names]
        self.positive = [re.compile(pattern) for pattern in categories["positive"].values()]
        self.part_suspect_regexes = {}

    def part_suspect(self, country):
        """부품 의심 단어 정규식. 공통 단어에 그 나라 말 단어(part_suspect_by_language)만 더한다(D162: 폴란드어 worki가 싱가포르 'working days'에 걸렸음)."""
        if country not in self.part_suspect_regexes:
            words = [self.categories["part_suspect"]] + [group["words"] for name, group in self.categories.get("part_suspect_by_language", {}).items()
                                                         if not name.startswith("_") and country in group["countries"]]
            self.part_suspect_regexes[country] = re.compile(r"(?<![\w])(?:" + "|".join(words) + ")")
        return self.part_suspect_regexes[country]

    def country(self, name):
        name = (name or "").strip()
        return self.alias.get(name, name)

    def target_brands(self, country, div):
        category = {"D/W": "DW"}.get(div) or self.category_fallback.get(div, div)
        return self.brands.get(country, {}).get(category, [])

    def brands_in(self, text, targets):
        lowered = text.lower()
        found = []
        for brand in targets:
            regex = self.brand_regexes.setdefault(brand, brand_regex(brand))
            arabic = self.common["arabic_brand_patterns"].get(brand.lower())
            if regex.search(lowered) or (arabic and re.search(arabic, " ".join(lowered.split()[:3]))) or glued_brand(brand, lowered):
                found.append(brand)
        return found

    def head(self, name):
        return " ".join(re.split(r"\s+", name.strip().lower())[:self.categories["head_words"]])

    def search_category(self, value):
        lowered = value.lower()
        return next((div for word, div in self.categories["search_category_map"].items() if word in lowered), "?")

    def check_search_category(self, text):
        """(결과, 이름). 결과는 제외·묶음·냉동고·통과·단어없음 중 하나다.

        제외 단어가 있어도, 그 단어를 지운 나머지에 대상 제품군 단어가 있으면 묶음 상품으로 보고 남긴다(D052: 대상 제품이 하나라도 들어
        있으면 유지). 예: 'Lavadora WT19BVTB + Tendedero'(세탁기 + 빨래 건조대). 지우고 보는 이유는 'dishwasher' 안의 'washer'처럼
        제외 단어 속 글자가 대상 단어로 잘못 맞지 않게 하려는 것이다(2026-11-23).
        대상 단어는 앞 8단어 안에서만 찾는다. 묶음은 본 상품이 상품명 앞에 오고, 'Kuchenka mikrofalowa … grill pizza toster suszarka'
        (전자레인지 기능 목록의 '건조')처럼 단품 설명 뒤쪽에 나오는 단어는 묶음이 아니다(10월 MEDIAEXPERT 실제 상품명).
        """
        lowered = text.lower()
        hit, rest = None, " ".join(lowered.split()[:BUNDLE_HEAD_WORDS])
        for item in self.categories["negative"]:
            if re.search(item["pattern"], lowered):
                hit = hit or item["name"]
                rest = re.sub(item["pattern"], " ", rest)
        if hit:
            if any(re.search(pattern, rest) for pattern in self.categories["positive"].values()):
                return "묶음", hit
            return "제외", hit
        if re.search(self.categories["freezer_head"], self.head(lowered)) and not re.search(self.categories["freezer_combo_search"], lowered):
            return "냉동고", ""
        if any(re.search(pattern, lowered) for pattern in self.categories["positive"].values()):
            return "통과", ""
        return "단어없음", ""

    def keyword_hit(self, country, name):
        lowered = name.lower()
        return next(((kind, word) for kind, word, regex in self.keywords.get(country, []) if regex.search(lowered)), None)

    def part_in_bundle(self, country, name):
        """'본 제품 + 부품' 꼴 묶음이면 True. 부품 단어가 걸려도 빼지 않는다(D052: 대상 제품이 하나라도 들어 있으면 유지, 2026-12-01 사용자 결정).

        상품명을 첫 '+'에서 나눠, 앞쪽에 대상 제품군 단어가 있고 제외 키워드가 하나도 없으며, 걸린 제외 키워드가 모두 부품 단어일 때만이다.
        예: 벨기에 MediaMarkt 'SAMSUNG Lave-linge WW11DB7B34GBU3 + sèche-linge … + kit de superposition (bundle)'(세탁기 + 건조기 + 쌓는 키트).
        'SAMSUNG Kit de superposition Bespoke'(키트만), 'NEDIS Kit de Superposition pour Lave-linge'(앞쪽에 부품 단어)는 그대로 부품이다.
        리퍼비시, 리셀 단어는 상품 전체의 상태라 이 예외를 쓰지 않는다.
        """
        lowered = name.lower()
        front, plus, _ = lowered.partition(BUNDLE_JOINER)
        if not plus:
            return False
        hits = [(kind, regex) for kind, _, regex in self.keywords.get(country, []) if regex.search(lowered)]
        if not hits or any(kind != PART_KIND or regex.search(front) for kind, regex in hits):
            return False
        return any(re.search(pattern, front) for pattern in self.categories["positive"].values())

    def name_code(self, row):
        """상품명 맨 앞 종류 약어로 조사 제품군 밖 상품이면 (제외단계, 제외사유). 아니면 None."""
        lowered = " ".join((row["상품명"] or "").lower().split())
        for name, stage, regex, unless, how in self.name_codes.get(row["리테일러"], []):
            if regex.search(lowered) and not (unless and unless.search(lowered)):
                return stage, (f"부품({name}, {how})" if stage == KEYWORD_STAGE else f"대상 제품군 아님({name}, {how})")
        return None

    def lead_brand(self, row):
        """상품명이 【브랜드 …】로 시작하는 리테일러(name_lead_brand)면 그 맨 앞 브랜드(대문자). 아니면 None."""
        pattern = self.common.get("name_lead_brand", {}).get(row["리테일러"])
        found = re.match(pattern, (row["상품명"] or "").strip()) if pattern else None
        return found.group(1).upper() if found else None

    def url_category(self, row):
        """주소 경로 첫 칸(리테일러 상품 분류)으로 판정한다. 대상 분류면 None, 아니면 (제외단계, 제외사유)."""
        found = self.url_category_hit(row)
        return found[:2] if found else None

    def url_category_hit(self, row):
        """url_category와 같고 사유 틀(설정 문구)까지 (제외단계, 제외사유, 사유 틀)로 돌려준다."""
        for rule in self.url_categories:
            if rule["country"] != row["국가"] or rule["retailer"] != row["리테일러"]:
                continue
            segment = (urlparse(row["URL"]).path.strip("/").split("/") or [""])[0].lower()
            if rule["parts"].search(segment):
                return KEYWORD_STAGE, rule["parts_reason"].format(segment=segment), rule["parts_reason"]
            if rule["allow"].search(segment):
                return None
            return CATEGORY_STAGE, rule["other_reason"].format(segment=segment), rule["other_reason"]
        return None

    def osm_negative_hit(self, name):
        """OSM 상품명에 제외 단어(osm_negative 이름만)가 있고 대상 제품군 단어가 없으면 그 이름. 아니면 None."""
        lowered = name.lower()
        hit = next((label for label, regex in self.osm_negative if regex.search(lowered)), None)
        if hit and not any(regex.search(lowered) for regex in self.positive):
            return hit
        return None

    def url_exclusion(self, row):
        found = self.url_exclusion_hit(row)
        return found[0] if found else None

    def url_exclusion_hit(self, row):
        """주소에 리셀·아웃렛 표시가 있으면 (제외사유, 사유 틀). 아니면 None."""
        for rule in self.retailer_rules["url_exclusions"]:
            if rule["country"] != row["국가"] or rule.get("retailer", row["리테일러"]) != row["리테일러"]:
                continue
            url = row["URL"].lower() if rule["ignore_case"] else row["URL"]
            hit = next((word for word in rule["contains"] if word in url), None)
            if hit:
                return rule["reason"].format(hit=hit), rule["reason"]
        return None


def osm_rows(path, source_name, rules, keep=lambda row: True):
    _, rows = read_csv(path)
    for row in rows:
        if not keep(row):
            continue
        crawl = row.get("CRAWL_URL")
        yield {"흐름": OSM_FLOW, "출처파일": source_name, "국가": rules.country(row["CNTRY"]), "리테일러": row["RTLR_NAME"].strip(), "제품군": row["DIV"],
               "OSM브랜드": row["BRAND"], "상품명": row["PRODUCT_DESC"], "URL": crawl if crawl not in (None, "", "\\N") else row["RAW_URL"],
               "원본URL": row["RAW_URL"], "기준일": row["RPT_DATE"], "검색어": "", "엑셀행번호": "", "광고여부": "", "OSM_RK": row["RK"], "OSM_SOURCE_TYPE": row["SOURCE_TYPE"]}


def search_rows(path, source_name, rules):
    _, rows = read_csv(path)
    for row in rows:
        yield {"흐름": SEARCH_FLOW, "출처파일": source_name, "국가": rules.country(row["국가"]), "리테일러": row["리테일러"].strip(), "제품군": rules.search_category(row["F열제품군"]),
               "OSM브랜드": "", "상품명": row["상품명"], "URL": row["카드PDP링크"], "원본URL": row["카드PDP링크"], "기준일": row["수집시각"][:10],
               "검색어": row["J열검색어"], "엑셀행번호": row["엑셀행번호"], "광고여부": row["광고여부"], "OSM_RK": "", "OSM_SOURCE_TYPE": "",
               CARD_BRAND: " ".join((row.get(CARD_BRAND) or "").split())}  # 11월까지 파일, 수동 카드 파일에는 열이 없다


class Verdict(flow_steps.Case):
    """S2 한 행의 판정 진행: (판정, 제외단계, 제외사유)와 메모 두 갈래(memo는 확인 필요로 만드는 말, notes는 덧붙이는 말)."""

    def __init__(self, row, rules):
        country, div = row["국가"], row["제품군"]
        common = rules.common
        super().__init__(row, status=KEEP, stage="", reason="", memo=[], notes=[], country=country, div=div, name=row["상품명"] or "", url=row["URL"],
                         is_search=row["흐름"] == SEARCH_FLOW, targets=rules.target_brands(country, div),
                         dishwasher_outside=div == common["dishwasher_div"] and country not in common["dishwasher_countries"])

    def exclude(self, stage, reason, template):
        self.status, self.stage, self.reason = EXCLUDE, stage, reason
        self.excluded(template)

    def check(self, stage, reason):
        """확인 필요로 두고 S2의 뒤 검사를 하지 않는다(제외단계·사유는 그대로 적는다)."""
        self.status, self.stage, self.reason = CHECK, stage, reason
        self.stop()

    def result(self):
        """(판정, 제외단계, 제외사유, 메모). 중간에 멈춘 행은 메모를 남기지 않는다."""
        if self.stopped:
            return self.status, self.stage, self.reason, ""
        return (CHECK if self.memo else KEEP), "", "", "; ".join(self.memo + self.notes)


# 판정 함수(검사 id → 함수). 순서는 bundle/flow.json이 정한다.
def check_search_div(case, rules):
    if case.is_search and case.div == "?":
        case.check(CATEGORY_STAGE, "검색어 제품군 해석 불가")


def check_brand_name(case, rules):
    if case.is_search:
        found = rules.brands_in(f"{case.name} {url_words(case.url)}", case.targets)
        card = case.row.get(CARD_BRAND, "")
        on_card = rules.brands_in(card, case.targets) if card else []
        # D191: 카드 브랜드와 상품명, URL 가운데 하나라도 대상 브랜드면 남긴다. 여기서 놓친 행은 페이지를 열지 않아 되살릴 수 없고,
        # 잘못 남긴 행은 뒤 단계에서 페이지 브랜드로 다시 빠진다(11월 Cairo Sales 'LG 컴프레서' PENGUIN, PASSAP 13페이지).
        both = on_card + [brand for brand in found if brand not in on_card]
        if not both:
            if card:
                case.exclude(BRAND_STAGE, f"대상 브랜드 아님(카드 브랜드 {card}, 상품명과 URL에도 없음)", "대상 브랜드 아님(카드 브랜드 {brand}, 상품명과 URL에도 없음)")
            else:
                case.exclude(BRAND_STAGE, "대상 브랜드 이름 없음(상품명·주소)", "대상 브랜드 이름 없음(상품명·주소)")
        elif len(both) > 1:
            case.memo.append("대상 브랜드 여러 개: " + ",".join(both))
        elif on_card and not found:
            case.notes.append(f"대상 브랜드를 카드 브랜드에서 찾음({card}, 상품명과 URL에는 없음)")
        elif card and not on_card:
            case.notes.append(f"카드 브랜드 {card}는 대상 아님, 상품명과 URL의 {found[0]}로 남김")
    elif not case.dishwasher_outside:
        brand = brand_prefix(case.row["OSM브랜드"], case.row["리테일러"], rules.common.get("osm_brand_prefix"))
        if not case.targets:
            case.check(BRAND_STAGE, f"경쟁브랜드 목록 없음({case.country} {case.div})")
        elif brand not in case.targets:
            case.exclude(BRAND_STAGE, f"대상 브랜드 아님({brand})", "대상 브랜드 아님({brand})")


def check_lead_brand(case, rules):
    lead = rules.lead_brand(case.row)
    if lead and case.targets and lead not in case.targets:
        case.exclude(BRAND_STAGE, f"상품명 맨 앞 브랜드가 대상 아님({lead})", "상품명 맨 앞 브랜드가 대상 아님({lead})")


def check_dishwasher_country(case, rules):
    if case.dishwasher_outside:
        case.exclude(CATEGORY_STAGE, rules.common["dishwasher_reason"], rules.common["dishwasher_reason"])


def name_code_hit(case, rules):
    """리테일러별 상품명 규칙에 걸리면 (제외단계, 제외사유, 사유 틀). 아니면 None."""
    found = rules.name_code(case.row)
    return (found[0], found[1], found[1]) if found else None


def exclude_at_stage(case, stage, found):
    """리테일러별 규칙에 걸린 결과 found(제외단계, 제외사유, 사유 틀)의 제외단계가 지금 단계의 것(stage)일 때만 뺀다.

    상품명 규칙(retailer_name_codes)과 URL 분류 규칙(url_categories)은 한 규칙 묶음이 조사 제품군 밖이면 ②제품군, 부품이면 ③리리부로 뺀다.
    그래서 제품군 단계(d_category)와 리리부 단계(d_keyword)가 같은 규칙을 보고 저마다 자기 제외단계인 행만 뺀다(2026-12-07 단계 묶기).
    """
    if found and found[0] == stage:
        case.exclude(*found)


def check_name_front_abbr_outside(case, rules):
    exclude_at_stage(case, CATEGORY_STAGE, name_code_hit(case, rules))


def check_url_category_outside(case, rules):
    exclude_at_stage(case, CATEGORY_STAGE, rules.url_category_hit(case.row))


def check_name_front_abbr_part(case, rules):
    exclude_at_stage(case, KEYWORD_STAGE, name_code_hit(case, rules))


def check_url_category_part(case, rules):
    exclude_at_stage(case, KEYWORD_STAGE, rules.url_category_hit(case.row))


def check_osm_negative(case, rules):
    if not case.is_search:
        negative = rules.osm_negative_hit(case.name)
        if negative:
            reason = f"대상 제품군 아님({negative}, OSM 상품명에 대상 제품군 단어 없음)"
            case.exclude(CATEGORY_STAGE, reason, reason)


def check_search_category(case, rules):
    categories = rules.categories
    if case.is_search:
        result, category_name = rules.check_search_category(f"{case.name} {url_words(case.url)}")
        if result == "제외":
            reason = f"대상 제품군 아님({category_name})"
            case.exclude(CATEGORY_STAGE, reason, reason)
        elif result == "묶음":
            case.notes.append(f"묶음 상품({category_name} 함께 판매, 대상 제품이 있어 유지, D052)")
            case.keep("d_bundle_category")
        elif result == "냉동고":
            case.notes.append(categories["freezer_note"])
        elif result == "단어없음":
            case.notes.append(categories["no_category_note"])
    elif re.search(categories["freezer_head"], rules.head(case.name)) and not re.search(categories["freezer_combo_osm"], case.name.lower()):
        case.notes.append(categories["freezer_note"])


def check_keyword_word(case, rules):
    hit = rules.keyword_hit(case.country, case.name)
    if hit and rules.part_in_bundle(case.country, case.name):
        case.notes.append(f'묶음 상품(부품 단어 "{hit[1]}"는 + 뒤에 덧붙은 구성품, 앞에 대상 제품이 있어 유지, D052)')
        case.keep("d_bundle_part")
    elif hit:
        case.exclude(KEYWORD_STAGE, f'{hit[0]} 단어 "{hit[1]}"(제외키워드 시트)', f'{hit[0]} 단어 "{{word}}"(제외키워드 시트)')


def check_url_exclusion(case, rules):
    found = rules.url_exclusion_hit(case.row)
    if found:
        case.exclude(KEYWORD_STAGE, *found)


def check_part_suspect(case, rules):
    if rules.part_suspect(case.country).search(rules.head(case.name)):
        case.memo.append(rules.categories["part_suspect_memo"])


def check_url_notes(case, rules):
    case.notes += [item["note"] for item in rules.retailer_rules["url_notes"] if item["retailer"] == case.row["리테일러"] and item["contains"] in case.url]


CHECKS = {"search_div": check_search_div, "brand_name": check_brand_name, "lead_brand": check_lead_brand,
          "dishwasher_country": check_dishwasher_country, "name_front_abbr_outside": check_name_front_abbr_outside, "url_category_outside": check_url_category_outside,
          "osm_negative": check_osm_negative, "search_category": check_search_category,
          "name_front_abbr_part": check_name_front_abbr_part, "url_category_part": check_url_category_part,
          "keyword_word": check_keyword_word, "url_exclusion": check_url_exclusion, "part_suspect": check_part_suspect, "url_notes": check_url_notes}
STAGE = "s2"
_PLANS = {}


def plan_for(flow=None):
    """flow.json(기본: bundle/flow.json)의 s2 단계와 CHECKS를 맞춘 실행 계획. 다르면 ConfigError로 멈춘다."""
    if flow is None:
        if None not in _PLANS:
            _PLANS[None] = flow_steps.Plan(flow_steps.load_flow(), STAGE, CHECKS)
        return _PLANS[None]
    return flow_steps.Plan(flow, STAGE, CHECKS)


def judge_cases(rows, rules, plan=None):
    """행마다 Verdict를 만들어 flow.json 순서대로 판정한다."""
    return (plan or plan_for()).run([Verdict(row, rules) for row in rows], rules)


def judge(row, rules, plan=None):
    """(판정, 제외단계, 제외사유, 메모)를 돌려준다."""
    return judge_cases([row], rules, plan)[0].result()


def judge_all(rows, rules, columns, plan=None):
    """모든 행을 판정하고 내부판 열로 채운다. columns에 단계 열(STEP_COLUMNS)이 있으면 excluded_at·reason_group·kept_by·check_needed도 적는다.

    요청 URL이 같아도 여기서는 중복으로 빼지 않는다(2026-11-23 사용자 결정). 중복은 S5가 접속 후 URL로만 판정한다.
    S3는 겹치지 않는 요청 URL만 한 번씩 열므로 Zyte 호출 수는 늘지 않는다.
    """
    steps = set(STEP_COLUMNS) <= set(columns)
    judged = []
    for number, (row, case) in enumerate(zip(rows, judge_cases(rows, rules, plan)), start=1):
        status, stage, reason, memo = case.result()
        item = {**{name: value for name, value in row.items() if name != CARD_BRAND}, "행번호": str(number), "판정": status, "제외단계": stage, "제외사유": reason, "메모": memo,
                "페이지확인규칙": rules.page_rule_text.get((row["국가"], row["리테일러"]), ""), **{name: "" for name in JUDGED_ELSEWHERE}}
        if steps:
            flow_steps.blank(item)
            flow_steps.record(item, case)
            flow_steps.finish(item)
        judged.append(item)
    extra = set(judged[0]) ^ set(columns) if judged else set()
    if extra:
        raise ConfigError(f"S2 행의 열이 output.json과 다릅니다: {sorted(extra)}")
    return judged


def summarize(judged):
    counts = {}
    for row in judged:
        key = (row["흐름"], row["국가"], row["리테일러"])
        counter = counts.setdefault(key, Counter())
        counter["전체"] += 1
        counter[row["제외단계"] if row["판정"] == EXCLUDE else row["판정"]] += 1
    return [{"흐름": flow, "국가": country, "리테일러": retailer, **{name: str(counter[name]) for name in SUMMARY_COLUMNS[3:]}}
            for (flow, country, retailer), counter in sorted(counts.items())]


def load_rules(run, data_run=None):
    """data_run을 주면 브랜드·키워드만 그 회차 값을 쓴다(10월 대조용)."""
    source = data_run or run
    return Rules(load_config(source, "brands"), load_config(source, "keywords"), load_config(run, "categories"), load_config(run, "retailer_rules"), load_config(run, "s0_input"))


def input_rows(run, rules):
    folder = run.sub("candidates")
    required = [folder / "osm_candidates.csv", folder / "search_cards.csv"]
    missing = [path for path in required if not path.exists()]
    if missing:
        raise ConfigError("S2 입력이 없습니다: " + ", ".join(map(str, missing)))
    rows = list(osm_rows(required[0], required[0].name, rules))
    for path in (required[1], folder / "search_cards_manual.csv"):
        if path.exists():
            rows += search_rows(path, path.name, rules)
    return rows


NUMBER_KEY = ("흐름", "출처파일", "국가", "리테일러", "엑셀행번호", "URL", "OSM_RK")


def keep_numbers(judged, previous):
    """앞 판 내부판과 같은 행은 앞 판 행번호를 그대로 쓰고, 새 행은 앞 판 마지막 번호 뒤에 붙인다(D181, 11월 v2).

    같은 행은 NUMBER_KEY가 같은 행이다. 한 검색어에 같은 주소가 두 번 나온 경우(11-23 건조기 2개)도 있어 같은 키 안에서는 나온 순서대로 짝짓는다.
    결과는 행번호 순으로 정렬한다. 그래서 새 행은 맨 뒤에 놓이고, S5 중복 판정에서 앞 판 행이 대표로 남는다.
    돌려주는 값: (정렬된 행, {"kept": 이어받은 수, "new": 새 번호 수, "gone": 앞 판에만 있던 번호 목록})
    """
    waiting = {}
    for row in previous:
        waiting.setdefault(tuple(row[name] for name in NUMBER_KEY), []).append(row["행번호"])
    last = max((int(row["행번호"]) for row in previous), default=0)
    kept = new = 0
    for row in judged:
        numbers = waiting.get(tuple(row[name] for name in NUMBER_KEY))
        if numbers:
            row["행번호"] = numbers.pop(0)
            kept += 1
        else:
            last += 1
            row["행번호"] = str(last)
            new += 1
    gone = sorted((number for numbers in waiting.values() for number in numbers), key=int)
    return sorted(judged, key=lambda row: int(row["행번호"])), {"kept": kept, "new": new, "gone": gone}


def main(argv):
    parser = new_parser("S2 1차 거르기: 브랜드·제품군·리리부(중복은 S5에서)")
    parser.add_argument("--keep-numbers-from", help="앞 판 내부판 CSV. 같은 행은 그 행번호를 그대로 쓰고 새 행은 맨 뒤 번호를 준다(D181)")
    args = parser.parse_args(argv)
    run = RunPaths(args.month).create()
    logger = get_logger(run, "s2")
    folder = run.sub("judgments")
    outputs = [folder / "step1.csv", folder / "step1_summary.csv"]
    if outputs_ready(outputs, args.force):
        logger.info("출력이 이미 있어 건너뜁니다(다시 하려면 --force)")
        return 0
    spec = load_output_spec(run)
    if not {BRAND_STAGE, CATEGORY_STAGE, KEYWORD_STAGE, DUPLICATE_STAGE} <= set(spec.exclusion_stages):
        raise ConfigError("output.json의 제외단계 값이 S2와 다릅니다")
    plan = plan_for()  # flow.json과 판정 함수가 맞지 않으면 여기서 멈춘다
    logger.info("판정 순서(flow.json): %s", " → ".join(plan.step_ids))
    rules = load_rules(run)
    columns = spec.internal_columns + STEP_COLUMNS
    judged = judge_all(input_rows(run, rules), rules, columns, plan)
    if args.keep_numbers_from:
        judged, kept = keep_numbers(judged, read_csv(args.keep_numbers_from)[1])
        logger.info("앞 판 행번호 이어받음 %d행, 새 번호 %d행, 앞 판에만 있던 번호 %d개 %s", kept["kept"], kept["new"], len(kept["gone"]), kept["gone"][:20])
    write_csv(outputs[0], list(columns), judged, overwrite=args.force)
    write_csv(outputs[1], SUMMARY_COLUMNS, summarize(judged), overwrite=args.force)
    logger.info("S2 끝: %d행, 판정 %s", len(judged), dict(Counter(row["판정"] for row in judged)))
    return 0
