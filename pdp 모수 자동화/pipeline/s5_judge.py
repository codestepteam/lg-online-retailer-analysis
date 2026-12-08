"""S5 최종 판정: S2 결과에 페이지 상태·판매자를 합쳐 내부판을 만든다.

판정 순서는 bundle/flow.json의 s5 본선 판단 단계(seq 순, 단계 안에서는 checks 순)가 정한다(flow_steps.py). 지금 순서:
d_page(페이지 기록 → 페이지 없음 → 규칙 없는 상태) → d_category_path(페이지 분류의 제품군 밖 → 액세서리) → d_seller_known → d_seller_excluded
→ d_duplicate(행 전체). 한 행은 처음 걸린 단계에서 멈춘다.
페이지가 없으면 판매자를 읽을 수 없으므로 그 상태로 바로 제외한다. 규칙 값은 retailer_rules.json의 final 절에서 읽는다.
D193(2026-12-07): 품절, 판매중단, 영구품절(단종), 구매 불가는 보지 않는다(동료의 PDP 판정에서 본다). 설정에 그 제외단계가 남아 있으면 멈춘다(check_settings).
판정 뒤 회차 설정 manual_fixes.json의 수동 보정(manual_fix.py)을 적용한다.
"""
import json
import re
from html import unescape
from collections import Counter
from datetime import date
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import flow_steps
import manual_fix
from common import REPO_ROOT, ConfigError, RunPaths, get_logger, load_config, load_output_spec, new_parser, outputs_ready, read_csv, write_csv
from flow_steps import STEP_COLUMNS, whole_rows
from rules import codes
from rules.codes.retailers import CARD
from s2_filter import CHECK, DUPLICATE_STAGE, EXCLUDE, KEEP, OSM_FLOW, brand_prefix
from s4_sellers import NORMAL_PAGE, html_reader

UNKNOWN_KIND = "확인불가"
NULL_VALUES = ("", "\\N")
OSM_FILE = "osm_candidates.csv"
CODE_EVIDENCE_NAME = "product_code_evidence.csv"
CODE_EVIDENCE_COLUMNS = ["행번호", "국가", "리테일러", "URL", "상품명", "브랜드", "제품코드", "브랜드 찾은곳", "제품코드 찾은곳"]
INTERNAL_NAME = "전체판정_내부_{rows}행_{date}.csv"
PREVIOUS_INCLUDED = "포함"
VS_COLUMNS = ["국가", "리테일러", "전월 포함", "이번 달 포함", "공통", "새로 포함", "빠짐"]


def add_memo(row, text):
    row["메모"] = "; ".join(part for part in (row["메모"], text) if part)


def exclude(row, stage, reason, case=None, template=None):
    """제외로 적는다. case가 있으면 지금 단계 id와 사유 틀(template, 없으면 사유)을 남기고 그 행의 뒤 검사를 멈춘다."""
    row["판정"], row["제외단계"], row["제외사유"] = EXCLUDE, stage, reason
    if case is not None:
        case.excluded(reason if template is None else template)


def effective_status(row, page, settings):
    """저장된 상태를 주소 기준으로 보정한다: not-found 주소로 간 페이지와, 사람이 직접 열어도 차단 화면만 나와 없는 페이지로 친 경우(D068)."""
    status = page["status"]
    if re.search(settings["not_found_url"], row["실제URL"]):
        return settings["not_found_status"]
    if status == settings["block_status"] and row["리테일러"] in settings["block_as_missing_retailers"] and page.get("method") in settings["block_as_missing_methods"]:
        return f'없음({status})'
    return status


def page_outcome(status, settings, retailer=None):
    """상태 앞부분이 맞는 처리. 리테일러가 적힌 항목(그 리테일러 화면 문구를 사유에 씀, 11-24 Magalu)을 먼저 본다."""
    items = [item for item in settings["page_outcomes"] if status.startswith(item["status_prefix"]) and item.get("retailer") in (None, retailer)]
    return next((item for item in items if item.get("retailer") == retailer), None) or next(iter(items), None)


def exception_for(row, name, kind, exceptions):
    for rule in exceptions:
        if rule["retailer"] != row["리테일러"] or rule.get("country", row["국가"]) != row["국가"]:
            continue
        if ("sellers" in rule and name not in rule["sellers"]) or ("kinds" in rule and kind not in rule["kinds"]) or name in rule.get("not_sellers", ()):
            continue
        return rule
    return None


REMOVED_STAGES = ("④영구품절", "④품절", "④판매중단")  # D193: 모수에서 보지 않는 품절 계열 제외단계


def check_settings(settings):
    """final 설정에 품절 계열 제외단계(D193)가 남아 있으면 멈춘다. 전월 설정을 그대로 복사했을 때 걸러 내려는 것이다."""
    left = [f'{key}: {item.get("retailer", "")} {item.get("status_prefix", item.get("evidence", ""))} → {item["stage"]}'
            for key in ("page_outcomes", "unknown_seller_outcomes") for item in settings[key] if item.get("stage") in REMOVED_STAGES]
    if left:
        raise ConfigError("D193: 품절, 판매중단, 영구품절은 모수에서 빼지 않습니다. retailer_rules.json final에서 지우거나 memo로 바꾸세요: " + "; ".join(left))
    return settings


def unknown_outcome(row, evidence, settings):
    for rule in settings["unknown_seller_outcomes"]:
        if rule["retailer"] == row["리테일러"] and rule.get("country", row["국가"]) == row["국가"] and rule.get("evidence", "") in evidence and rule.get("url_contains", "") in row["URL"]:
            return rule
    return None


def category_exclusion(row, path, rules):
    """페이지 분류 경로가 조사 제품군 밖이면 (제외단계, 제외사유). 아니면 None."""
    found = category_exclusion_hit(row, path, rules)
    return found[:2] if found else None


def category_exclusion_hit(row, path, rules):
    """category_exclusion과 같고 사유 틀(설정 문구)까지 (제외단계, 제외사유, 사유 틀)로 돌려준다."""
    for rule in rules:
        if rule["retailer"] != row["리테일러"] or not path:
            continue
        found = re.search(rule["pattern"], path)
        if found:
            return rule["stage"], rule["reason"].format(hit=found.group(0)), rule["reason"]
    return None


def exclude_for_page(row, outcome, status, page, settings, case=None):
    exclude(row, outcome["stage"], outcome["reason"].format(status=status, title=page.get("title", "")[:settings["title_chars"]]), case, outcome["reason"])


class Page(flow_steps.Case):
    """S5 한 행의 판정 진행: 페이지 기록(page), 판매자 행(seller), 주소로 보정한 상태(status)와 그 처리(outcome)."""

    def __init__(self, row, page, seller):
        super().__init__(row, page=page, seller=seller, status="", outcome=None)


# 판정 함수(검사 id → 함수). 순서는 bundle/flow.json이 정한다. 행 검사는 (case, settings), 전체 검사는 (rows, settings, 단계 id).
def check_page_recorded(case, settings):
    """페이지 확인 기록이 없으면 확인 필요. 있으면 페이지·판매자 열을 채우고 상태 처리를 찾아 둔다."""
    row, page, seller = case.row, case.page, case.seller
    if page is None:
        row["판정"] = CHECK
        add_memo(row, settings["no_page_memo"])
        case.stop()
        return
    row["페이지상태"], row["실제URL"] = page["status"], page.get("final_url") or row["URL"]
    if seller:
        row["판매자"], row["판매자구분"], row["판매자근거"] = seller["판매자"], seller["판매자구분"], seller["근거"][:settings["evidence_chars"]]
    case.status = effective_status(row, page, settings)
    case.outcome = page_outcome(case.status, settings, row["리테일러"])


def check_page_outcome(case, settings):
    if case.page is not None and case.outcome:
        exclude_for_page(case.row, case.outcome, case.status, case.page, settings, case)


def check_page_unknown(case, settings):
    if case.page is not None and case.status != NORMAL_PAGE and not case.outcome:
        case.row["판정"] = CHECK
        add_memo(case.row, f"페이지 {case.status}")
        case.stop()


def category_path(case):
    # 이미 저장된 분류 경로에 HTML 기호('Př&#237;slušenstv&#237;')가 남아 있을 수 있어 풀고 비교한다(11-24 ALZA)
    return unescape(case.page.get("category_path", "") or "")


def check_path_category(case, settings):
    """페이지 분류 경로가 조사 제품군 밖이면 뺀다(category_exclusions)."""
    if case.page is None:
        return
    found = category_exclusion_hit(case.row, category_path(case), settings.get("category_exclusions", []))
    if found:
        exclude(case.row, found[0], found[1], case, found[2])


def check_path_accessory(case, settings):
    """페이지 분류 경로에 리테일러의 액세서리 분류 이름이 있으면 부품으로 뺀다(accessory_category)."""
    if case.page is None:
        return
    word = settings["accessory_category"].get(case.row["리테일러"])
    if word and word in category_path(case):
        exclude(case.row, "③리리부", settings["accessory_reason"], case)


def check_seller_known(case, settings):
    """판매자를 확인하지 못했으면 리테일러 규칙(unknown_seller_outcomes)대로 빼거나 메모를 남겨 남기고, 규칙 밖이면 확인 필요로 두고 다음 검사로 간다."""
    row, seller = case.row, case.seller
    if case.page is None or (seller is not None and seller["판매자구분"] != UNKNOWN_KIND):
        return
    outcome = unknown_outcome(row, seller["근거"], settings) if seller else None
    if outcome and outcome.get("stage"):
        exclude(row, outcome["stage"], outcome["reason"], case)
        return
    if outcome:  # D193: 단계 없이 memo만 적힌 규칙은 빼지 않고 메모를 남겨 남긴다(예: Amazon 현재 구매 불가)
        add_memo(row, outcome["memo"])
        return
    row["판정"] = CHECK
    add_memo(row, settings["unknown_seller_memo"])


def check_seller_excluded(case, settings):
    """외부 판매자·브랜드 공식점·리퍼·중고면 뺀다. EY 예외 판매자(include_exceptions)면 메모를 남기고 남긴다(d_ey_exception)."""
    row, seller = case.row, case.seller
    if case.page is None or seller is None or seller["판매자구분"] == UNKNOWN_KIND:
        return
    name, kind = seller["판매자"], seller["판매자구분"]
    label = settings["excluded_seller_types"].get(kind)
    if label is None:
        return
    rule = exception_for(row, name, kind, settings["include_exceptions"])
    if rule:
        add_memo(row, rule["memo"])
        case.keep("d_ey_exception")
        return
    exclude(row, "③리리부", f"{label} ({name})", case, f"{label} ({{name}})")


@whole_rows
def check_duplicate(rows, settings, step="d_duplicate"):
    remove_duplicates(rows, settings["dedupe"], step)


CHECKS = {"page_recorded": check_page_recorded, "page_outcome": check_page_outcome, "page_unknown": check_page_unknown,
          "path_category": check_path_category, "path_accessory": check_path_accessory, "d_seller_known": check_seller_known, "d_seller_excluded": check_seller_excluded,
          "d_duplicate": check_duplicate}
STAGE = "s5"
_PLANS = {}


def plan_for(flow=None):
    """flow.json(기본: bundle/flow.json)의 s5 단계와 CHECKS를 맞춘 실행 계획. 다르면 ConfigError로 멈춘다."""
    if flow is None:
        if None not in _PLANS:
            _PLANS[None] = flow_steps.Plan(flow_steps.load_flow(), STAGE, CHECKS)
        return _PLANS[None]
    return flow_steps.Plan(flow, STAGE, CHECKS)


def row_plan(plan):
    """행 하나에만 쓰는 계획(전체 검사 빼고)."""
    single = object.__new__(flow_steps.Plan)
    single.__dict__.update(plan.__dict__)
    single.order = [item for item in plan.order if not getattr(item[2], "whole_rows", False)]
    return single


def store(case):
    """판정 결과의 단계 기록을 행에 적는다(행에 단계 열이 있을 때만)."""
    if flow_steps.has_step_columns(case.row):
        flow_steps.record(case.row, case)


def judge_row(row, page, seller, settings, plan=None):
    """제외되지 않은 행 하나에 페이지·판매자 판정을 적용한다(중복은 보지 않는다)."""
    case = Page(row, page, seller)
    row_plan(plan or plan_for()).run([case], settings)
    store(case)
    return case


def drop_params(url, names):
    parts = urlsplit(url)
    kept = [(key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True) if key not in names]
    return urlunsplit(parts._replace(query=urlencode(kept)))


def norm(url, dedupe):
    url = re.sub(r"^https?://(www\.)?", "", url.split("#")[0].rstrip("/"), flags=re.I).lower()
    found = re.search(dedupe["amazon_pattern"], url, re.I)
    return f"{found.group(1)}/dp/{found.group(2)}".lower() if found else url


def duplicate_keys(url, retailer, dedupe):
    """(비교 키, 정규화한 원래 주소, 비교 방식). 방식은 page_id(주소 속 리테일러 내 제품 페이지 식별자, D150)·tail(꼬리표 제거)·url 중 하나다."""
    raw = norm(url, dedupe)
    tail = dedupe.get("tail_pattern", {}).get(retailer)
    if tail and re.search(tail, url, re.I):  # Lazada ___{compress…} 꼬리(D151): 떼고 비교한다
        return norm(re.sub(tail, "", url, flags=re.I), dedupe), raw, "tail"
    pattern = dedupe["page_id"].get(retailer)
    found = re.search(pattern, raw) if pattern else None
    if found:
        return f"page_id:{found.group(1)}", raw, "page_id"
    names = dedupe["drop_params"].get(retailer)
    return (norm(drop_params(url, names), dedupe), raw, "tail") if names else (raw, raw, "url")


def remove_duplicates(rows, dedupe, step="d_duplicate"):
    """제외되지 않은 행끼리 같은 국가·리테일러 안에서 실제 도착 주소가 같으면 앞 행만 남긴다. 대표 주소(canonical)는 쓰지 않는다.
    꼬리 주소(설정 tail_pattern, D151) 행은 꼬리 없는 행보다 뒤에 본다. 그래서 둘 다 있으면 꼬리 주소 행이 빠진다."""
    first = {}

    def has_tail(row):
        tail = dedupe.get("tail_pattern", {}).get(row["리테일러"])
        return bool(tail and re.search(tail, row["실제URL"] or row["URL"], re.I))

    for row in sorted(rows, key=has_tail):  # 정렬은 안정적이라 꼬리 없는 행끼리, 꼬리 행끼리는 원래 순서를 지킨다
        if row["판정"] == EXCLUDE:
            continue
        key, raw, how = duplicate_keys(row["실제URL"] or row["URL"], row["리테일러"], dedupe)
        scope = (row["국가"], row["리테일러"], key)
        if scope in first:
            number, first_raw = first[scope]
            template = dedupe["reasons"]["url" if raw == first_raw else how]
            exclude(row, DUPLICATE_STAGE, template.format(first=number))
            if flow_steps.has_step_columns(row):
                row["excluded_at"], row["reason_group"] = step, template
        else:
            first[scope] = (row["행번호"], raw)


def osm_codes(path, prefix=None):
    """OSM 후보 순서대로 (원본 주소, 브랜드, 제품코드). 제품코드는 MPC, 없으면 MODEL_DEDUP_KEY(D082). 브랜드는 osm_brand_prefix 리테일러면 맨 앞 영문 단어(D144)."""
    _, rows = read_csv(path)
    return [(row["RAW_URL"], brand_prefix(row["BRAND"], row.get("RTLR_NAME", "").strip(), prefix), next((row[name].strip().upper() for name in ("MPC", "MODEL_DEDUP_KEY") if row[name] not in NULL_VALUES), "")) for row in rows]


def page_text_reader(run, pages):
    """검색 행의 저장 HTML을 읽는 함수. 그 주소를 받지 못했으면 None."""
    read_html = html_reader(run.sub("html"))

    def read(row):
        page = pages.get(row["URL"])
        return read_html(page) if page and page.get("html_file") else None

    return read


def card_brands(folder):
    """검색 카드 파일의 카드에서확인되는브랜드 값. {(리테일러, 카드PDP링크): 값}. 열이 없는 파일(11월까지, 수동 카드 파일)은 값이 없다(D191)."""
    found = {}
    for name in ("search_cards.csv", "search_cards_manual.csv"):
        if (folder / name).exists():
            _, rows = read_csv(folder / name)
            for row in rows:
                value = " ".join((row.get(CARD) or "").split())
                if value:
                    found.setdefault((row["리테일러"].strip(), row["카드PDP링크"]), value)
    return found


def search_codes(rows, read, config, cards=None):
    """검색 행의 브랜드·제품코드를 뽑는다. 카드에서확인되는브랜드는 행 복사본에만 붙여 넘긴다(내부판 열에는 넣지 않는다)."""
    cards = cards or {}
    return codes.extract([{**row, CARD: cards.get((row["리테일러"], row["원본URL"] or row["URL"]), "")} for row in rows if row["흐름"] != OSM_FLOW], read, config)


def fill_codes(rows, osm, found):
    """브랜드·제품코드를 채운다. OSM 행은 후보 파일을 순서대로 맞추고, 검색 행은 리테일러별 추출 결과(found)를 행번호로 붙인다."""
    osm_rows = [row for row in rows if row["흐름"] == OSM_FLOW]
    if len(osm_rows) != len(osm):
        raise ConfigError(f"S2 결과의 OSM 행 수와 후보 파일이 다릅니다: {len(osm_rows)} != {len(osm)}")
    for row, (url, brand, code) in zip(osm_rows, osm):
        if row["원본URL"] != url:
            raise ConfigError(f"행번호 {row['행번호']}: OSM 후보 파일과 순서가 다릅니다")
        row["브랜드"], row["제품코드"] = brand, code
    for row in rows:
        if row["흐름"] != OSM_FLOW:
            brand, code = found[row["행번호"]][:2]
            row["브랜드"], row["제품코드"] = brand.strip().upper(), code.strip().upper()


def code_evidence(rows, found):
    """검색 행마다 브랜드·제품코드를 어디서 찾았는지."""
    return [{"행번호": row["행번호"], "국가": row["국가"], "리테일러": row["리테일러"], "URL": row["URL"], "상품명": row["상품명"], "브랜드": row["브랜드"], "제품코드": row["제품코드"],
             "브랜드 찾은곳": found[row["행번호"]][2], "제품코드 찾은곳": found[row["행번호"]][3]} for row in rows if row["흐름"] != OSM_FLOW]


def page_for(row, pages, sellers):
    """(페이지 기록, 판매자 행, 메모). 꼬리 주소 행이고 S3가 그 꼬리 주소를 다시 열었으면(일반 주소가 페이지 없음, D158) 그 결과를 쓴다.
    일반 주소 행은 일반 주소 결과 그대로다(일반 주소가 페이지 없음이면 ④페이지없음)."""
    raw = row.get("원본URL") or row["URL"]
    tail = pages.get(raw) if raw != row["URL"] else None
    if tail and tail.get("fallback_from_status"):
        return tail, sellers.get(raw), f"일반 주소 {tail['fallback_from_status']}, 꼬리 주소로 다시 엶"
    return pages.get(row["URL"]), sellers.get(row["URL"]), ""


def judge_all(rows, pages, sellers, settings, plan=None):
    """S2에서 빠지지 않은 행을 flow.json 순서대로 판정한다(중복은 행 전체로)."""
    cases = []
    for row in rows:
        if row["판정"] != EXCLUDE:
            page, seller, memo = page_for(row, pages, sellers)
            add_memo(row, memo)
            cases.append(Page(row, page, seller))
    (plan or plan_for()).run(cases, settings, rows)
    for case in cases:
        store(case)
    if "category_by_name" in settings:
        relabel_categories(rows, settings["category_by_name"])
    return rows


def relabel_categories(rows, rule):
    """검색 행의 제품군은 검색어의 제품군이다. 세탁기 검색어에 건조기가 섞이는 식이라, rule["groups"]에 든 제품군의 검색 행은 이번 회차
    상품명으로 다시 적는다. rule["order"]에서 처음 맞는 단어의 제품군을 쓰고, 맞는 단어가 없으면 그대로 둔다(11-24 사용자 결정). 판정은 바꾸지 않는다."""
    order = [(item["to"], re.compile(item["pattern"], re.I)) for item in rule["order"]]
    for row in rows:
        was = row["제품군"]
        if row["흐름"] == OSM_FLOW or was not in rule["groups"]:
            continue
        to = next((group for group, pattern in order if pattern.search(row["상품명"] or "")), was)
        if to != was:
            row["제품군"] = to
            add_memo(row, rule["memo"].format(to=to, was=was))


def summarize(rows, stages):
    counts = {}
    for row in rows:
        counter = counts.setdefault((row["흐름"], row["국가"], row["리테일러"]), Counter())
        counter["전체"] += 1
        counter[row["제외단계"] if row["판정"] == EXCLUDE else row["판정"]] += 1
    names = ["전체", *stages, KEEP, CHECK]
    return ["흐름", "국가", "리테일러", *names], [{"흐름": flow, "국가": country, "리테일러": retailer, **{name: str(counter[name]) for name in names}} for (flow, country, retailer), counter in sorted(counts.items())]


def included_urls(rows, status_column, included, url_column):
    found = {}
    for row in rows:
        if row[status_column] in included:
            found.setdefault((row["국가"], row["리테일러"]), set()).add(row[url_column])
    return found


def compare_months(current, previous):
    """(국가, 리테일러)별 포함 URL 집합을 비교한 행 목록."""
    table = []
    for key in sorted(set(current) | set(previous)):
        now, before = current.get(key, set()), previous.get(key, set())
        table.append({"국가": key[0], "리테일러": key[1], "전월 포함": len(before), "이번 달 포함": len(now), "공통": len(now & before), "새로 포함": len(now - before), "빠짐": len(before - now)})
    return table


def render_compare(month, previous_name, table):
    lines = [f"# {month} 전월 대비", "", f"전월 파일: `{previous_name}`. 포함 행의 확인 요청 URL 집합을 비교했다. 내부용이며 EY에 보내지 않는다.", "",
             "| " + " | ".join(VS_COLUMNS) + " |", "| " + " | ".join("---" for _ in VS_COLUMNS) + " |"]
    lines += ["| " + " | ".join(str(item[column]) for column in VS_COLUMNS) + " |" for item in table]
    total = {column: sum(item[column] for item in table) for column in VS_COLUMNS[2:]}
    lines += ["| 합계 | | " + " | ".join(str(total[column]) for column in VS_COLUMNS[2:]) + " |"]
    return "\n".join(lines) + "\n"


def load_pages(path):
    with open(path, encoding="utf-8") as stream:
        return {record["url"]: record for record in map(json.loads, filter(str.strip, stream))}


def main(argv):
    parser = new_parser("S5 최종 판정: 페이지 상태·판매자·실제 주소 중복")
    parser.add_argument("--date", default=date.today().strftime("%Y%m%d"), help="파일명에 쓸 날짜(YYYYMMDD)")
    args = parser.parse_args(argv)
    run = RunPaths(args.month).create()
    logger = get_logger(run, "s5")
    spec = load_output_spec(run)
    judgments, final = run.sub("judgments"), run.sub("final")
    needed = [judgments / "step1.csv", judgments / "pages.jsonl", judgments / "sellers.csv", run.sub("candidates") / OSM_FILE]
    missing = [str(path) for path in needed if not path.exists()]
    if missing:
        raise ConfigError("S5 입력이 없습니다: " + ", ".join(missing))
    plan = plan_for()  # flow.json과 판정 함수가 맞지 않으면 여기서 멈춘다
    fixes = manual_fix.load(run)
    logger.info("판정 순서(flow.json): %s, 수동 보정 %d항목", " → ".join(plan.step_ids), len(fixes))
    columns, rows = read_csv(needed[0])
    if tuple(columns) == spec.internal_columns:  # 단계 열 없이 만든 예전 step1.csv: S2 제외 행의 excluded_at은 비어 있다
        logger.warning("step1.csv에 단계 열이 없습니다. S2를 다시 돌려야 S2 제외 행의 excluded_at이 채워집니다")
        rows = [flow_steps.blank(row) for row in rows]
    elif tuple(columns) != spec.internal_columns + STEP_COLUMNS:
        raise ConfigError("step1.csv의 열이 output.json(+ 단계 열)과 다릅니다")
    internal, summary, compare = final / INTERNAL_NAME.format(rows=len(rows), date=args.date), final / "summary.csv", final / "vs_prev_month.md"
    if outputs_ready([internal, summary, compare], args.force):
        logger.info("출력이 이미 있어 건너뜁니다(다시 하려면 --force)")
        return 0
    pages = load_pages(needed[1])
    _, seller_rows = read_csv(needed[2])
    sellers = {row["요청URL"]: row for row in seller_rows}
    judge_all(rows, pages, sellers, check_settings(load_config(run, "retailer_rules")["final"]), plan)
    found = search_codes(rows, page_text_reader(run, pages), load_config(run, "product_codes"), card_brands(run.sub("candidates")))
    fill_codes(rows, osm_codes(needed[3], load_config(run, "retailer_rules")["common"].get("osm_brand_prefix")), found)
    corrected = manual_fix.apply(rows, fixes)
    logger.info("수동 보정 적용: %s", corrected or "없음")
    for row in rows:
        flow_steps.finish(row)
    write_csv(judgments / CODE_EVIDENCE_NAME, CODE_EVIDENCE_COLUMNS, code_evidence(rows, found), overwrite=True)
    write_csv(internal, list(spec.internal_columns + STEP_COLUMNS), rows, overwrite=args.force)
    summary_columns, summary_rows = summarize(rows, spec.exclusion_stages)
    write_csv(summary, summary_columns, summary_rows, overwrite=args.force)
    previous_path = REPO_ROOT / load_config(run, "output")["previous_share"]
    if not previous_path.exists():
        raise ConfigError(f"전월 공유용 파일이 없습니다: {previous_path}")
    _, previous = read_csv(previous_path)
    current_urls = included_urls(rows, "판정", {status for status, shared in spec.share_status_map.items() if shared == PREVIOUS_INCLUDED}, "URL")
    table = compare_months(current_urls, included_urls(previous, "모수 포함 여부", {PREVIOUS_INCLUDED}, "확인 요청 URL"))
    compare.write_text(render_compare(args.month, previous_path.name, table), encoding="utf-8")
    logger.info("S5 끝: %d행, 판정 %s", len(rows), dict(Counter(row["판정"] for row in rows)))
    return 0
