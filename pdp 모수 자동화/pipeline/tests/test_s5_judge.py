"""WP7 S5: 판정 순서, 예외 포함, 실제 주소 중복, 브랜드·제품코드, 그리고 v5 재현."""
import json
import re
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

import common
import s2_filter as s2
import s5_judge as s5

RUN = common.RunPaths("2026-11")
NOVEMBER = common.load_config(RUN, "retailer_rules")["final"]


def d193(final):
    """11월 설정을 D193(품절 계열을 모수에서 보지 않음)에 맞게 바꾼 사본: 품절 계열 페이지 처리는 지우고, 판매자 미확인 규칙은 메모만 남긴다."""
    removed = s5.REMOVED_STAGES
    unknown = [{**{k: v for k, v in rule.items() if k not in ("stage", "reason")}, "memo": f"판매자 확인 불가: {rule['reason']}"}
               if rule["stage"] in removed else rule for rule in final["unknown_seller_outcomes"]]
    return {**final, "page_outcomes": [item for item in final["page_outcomes"] if item["stage"] not in removed], "unknown_seller_outcomes": unknown}


SETTINGS = d193(NOVEMBER)
SPEC = common.load_output_spec(RUN)


def row(number="1", retailer="ALZA", country="Czech Republic", url="https://x/1", status=s2.KEEP, **fields):
    base = {name: "" for name in SPEC.internal_columns}
    return {**base, "행번호": number, "흐름": s2.SEARCH_FLOW, "국가": country, "리테일러": retailer, "URL": url, "원본URL": url, "판정": status, **fields}


def page(status="정상", url="https://x/1", **fields):
    return {"url": url, "status": status, "final_url": url, "title": "제목", **fields}


def seller(name="Shop", kind="외부판매자", evidence="근거"):
    return {"판매자": name, "판매자구분": kind, "근거": evidence}


def judged(item, page_record, seller_record):
    s5.judge_row(item, page_record, seller_record, SETTINGS)
    return item["판정"], item["제외단계"], item["제외사유"], item["메모"]


class PageAndSeller(unittest.TestCase):
    def test_no_page_record_needs_check(self):
        self.assertEqual(judged(row(), None, None), (s2.CHECK, "", "", "페이지 확인 기록 없음"))

    def test_missing_page_excluded_with_title(self):
        self.assertEqual(judged(row(), page("없음(404)"), None)[:3], (s2.EXCLUDE, "④페이지없음", "페이지 없음(없음(404), 제목)"))

    def test_not_found_address_counts_as_missing(self):
        result = judged(row(retailer="UNIEURO"), page(final_url="https://x/online/not-found"), seller("Unieuro", "직판"))
        self.assertEqual(result[:2], (s2.EXCLUDE, "④페이지없음"))

    def test_magalu_block_counts_as_missing_only_when_a_person_saw_it(self):
        self.assertEqual(judged(row(retailer="MAGAZINELUIZA"), {**page("차단화면"), "method": "manual"}, None)[1], "④페이지없음")
        self.assertEqual(judged(row(retailer="MAGAZINELUIZA"), {**page("차단화면"), "method": "zyte_browser"}, None)[:1], (s2.CHECK,))
        self.assertEqual(judged(row(), {**page("차단화면"), "method": "manual"}, None)[:1], (s2.CHECK,))

    def test_sold_out_stages_in_settings_stop(self):
        """D193: 전월(11월) 설정을 그대로 쓰면 품절 계열 제외단계가 남아 있어 멈춘다."""
        with self.assertRaisesRegex(common.ConfigError, "D193"):
            s5.check_settings(NOVEMBER)
        self.assertIs(s5.check_settings(SETTINGS), SETTINGS)

    def test_seller_kinds_excluded_with_name(self):
        self.assertEqual(judged(row(), page(), seller("Shop", "외부판매자"))[2], "외부 판매자 (Shop)")
        self.assertEqual(judged(row(), page(), seller("B", "브랜드공식점"))[2], "브랜드 공식점(외부 판매자) (B)")
        self.assertEqual(judged(row(), page(), seller("R", "리퍼·중고"))[2], "리퍼·중고 (R)")

    def test_direct_stays(self):
        self.assertEqual(judged(row(), page(), seller("Alza", "직판"))[:2], (s2.KEEP, ""))

    def test_unknown_seller_needs_check(self):
        self.assertEqual(judged(row(), page(), seller("", "확인불가"))[:1] + judged(row(), page(), seller("", "확인불가"))[3:], (s2.CHECK, "판매자 확인 불가"))

    def test_amazon_unavailable_stays_with_memo(self):
        """D193: 현재 구매 불가는 빼지 않고 메모를 남겨 남긴다(확인 필요도 아님)."""
        result = judged(row(retailer="AMAZON", country="Italy"), page(), seller("", "확인불가", '구매상자에 "현재 구매 불가" 문구(판매자 표시 없음)'))
        self.assertEqual(result, (s2.KEEP, "", "", "판매자 확인 불가: 현재 구매 불가"))

    def test_amazon_no_seller_stays_for_review(self):
        self.assertEqual(judged(row(retailer="AMAZON", country="Italy"), page(), seller("", "확인불가", "구매상자에 판매자 표시 없음(제안 없음)"))[0], s2.CHECK)

    def test_datart_bazar_shell_page_is_refurbished(self):
        result = judged(row(retailer="DATART", url="https://x/bazar/a"), page(url="https://x/bazar/a"), seller("", "확인불가", "ld+json Product 없음, 본문이 빈 껍데기 페이지"))
        self.assertEqual(result[:3], (s2.EXCLUDE, "③리리부", "리퍼·중고(주소 /bazar/)"))

    def test_other_appliance_category_is_excluded(self):
        item = row(retailer="Electroplanet", country="Morocco")
        result = judged(item, page(category_path="Accueil > Cuisson > Tables de cuisson"), seller("Electroplanet", "직판"))
        self.assertEqual(result[:3], (s2.EXCLUDE, "②제품군", "대상 제품군 아님(페이지 분류 Cuisson)"))
        kept = judged(row(retailer="Electroplanet", country="Morocco"), page(category_path="Accueil > Froid > Réfrigérateurs"), seller("Electroplanet", "직판"))
        self.assertEqual(kept[0], s2.KEEP)
        self.assertEqual(judged(row(), page(category_path="Cuisson"), seller("Alza", "직판"))[0], s2.KEEP)  # 다른 리테일러에는 적용 안 함

    def test_momoshop_unavailable_notice_is_missing_page(self):
        result = judged(row(retailer="MOMOSHOP", country="Taiwan"), page("없음(商品目前無展售)"), None)
        self.assertEqual(result[:2], (s2.EXCLUDE, "④페이지없음"))

    def test_accessory_category_is_excluded(self):
        result = judged(row(retailer="ALZA"), page(category_path="Domácí spotřebiče > Příslušenství"), seller("Alza", "직판"))
        self.assertEqual(result[:2], (s2.EXCLUDE, "③리리부"))
        self.assertEqual(judged(row(retailer="ALZA"), page(category_path="Lednice"), seller("Alza", "직판"))[0], s2.KEEP)
        # 11-24: 이미 저장된 경로에 HTML 기호가 남아 있어도 풀고 비교한다
        coded = judged(row(retailer="ALZA"), page(category_path="Sušičky > Př&#237;slušenstv&#237; pro sušičky"), seller("Alza", "직판"))
        self.assertEqual(coded[:2], (s2.EXCLUDE, "③리리부"))
        # 11-24 사용자 결정(검토 5번): eXtra 화면 보호 필름, Elgiganten 석회 제거제. 같은 리테일러의 실제 가전 분류는 남김
        for retailer, country, accessory, appliance in (
                ("EXTRA", "Saudi Arabia", "الجوالات و الأجهزة اللوحية > إكسسوارات > واقي الشاشة", "الأجهزة المنزلية الكبيرة > ثلاجات"),
                ("ELGIGANTEN", "Sweden", "Vitvaror > Tillbehör till Vitvaror > Tillbehör till Diskmaskin", "Vitvaror > Kyl & Frys > Kylskåp")):
            with self.subTest(retailer=retailer):
                self.assertEqual(judged(row(retailer=retailer, country=country), page(category_path=accessory), seller("Shop", "직판"))[:2], (s2.EXCLUDE, "③리리부"))
                self.assertEqual(judged(row(retailer=retailer, country=country), page(category_path=appliance), seller("Shop", "직판"))[0], s2.KEEP)

    def test_row_values_are_filled(self):
        item = row()
        s5.judge_row(item, page(final_url="https://x/final"), seller("Alza", "직판", "e" * 300), SETTINGS)
        self.assertEqual((item["페이지상태"], item["실제URL"], item["판매자"], len(item["판매자근거"])), ("정상", "https://x/final", "Alza", 200))



class CategoryByName(unittest.TestCase):
    def test_search_rows_take_category_from_name(self):
        """11-24 사용자 결정: 세탁기, 세탁건조기, 세탁기와 건조기 묶음은 W/M, 건조기만이면 DRY. 단어가 없으면, 냉장고 검색 행과 OSM 행은 그대로."""
        cases = [("DRY", "ال جى غسالة ملابس 20 كيلو F0Z8DYP24", "W/M"),                       # Cairo Sales 건조기 검색어의 세탁기
                 ("DRY", "ال جى غسالة ملابس 20 كيلو بالمجفف 10 كيلو F0Z8DRP24", "W/M"),        # 세탁건조기
                 ("DRY", "إل جى مجفف بمضخة حرارية سعة 10 كيلو RH10X54V2NP", "DRY"),
                 ("W/M", "Suszarka Bosch Serie 6 WQG1417EPL 61,3cm 9kg", "DRY"),               # RTV 세탁기 검색어의 건조기
                 ("DRY", "Pralko-suszarka do zabudowy ELECTROLUX EW7WN368SPI", "W/M"),
                 ("DRY", "Pralka SAMSUNG WW90DG6U85LBU4 + Suszarka SAMSUNG DV9XDG6845LBU4", "W/M"),  # 묶음
                 ("W/M", "SAMSUNG WW90DG6U25LKU3 + Samsung DV90DG6845LKU3 + Samsung Stapelkit Wasmaschine Droger", "W/M"),
                 ("W/M", "LG F2DV5S7S1E mosó- és szárítógép", "W/M"),                         # 헝가리 세탁건조기
                 ("W/M", "LAV SECH WD90T654DBN/MF 9/6KG 1400T INOX SAMSUNG", "W/M"),           # 모로코 세탁건조기
                 ("W/M", "LG WashTower WT1210BBF", "W/M"),                                    # 단어 없음
                 ("REF", "Suszarka Bosch WQG1417EPL", "REF")]
        rows = [row(str(number), 상품명=name, 제품군=was) for number, (was, name, _) in enumerate(cases, start=1)]
        rows.append(row("99", 상품명="Suszarka Bosch WQG1417EPL", 제품군="W/M", 흐름=s2.OSM_FLOW))
        s5.relabel_categories(rows, SETTINGS["category_by_name"])
        self.assertEqual([item["제품군"] for item in rows], [to for _, _, to in cases] + ["W/M"])
        self.assertEqual(rows[0]["메모"], "상품명 기준 제품군 W/M(검색어 제품군 DRY, 11-24 사용자 결정)")
        self.assertEqual(rows[2]["메모"], "")


class TailReopen(unittest.TestCase):
    """D158: 일반 주소가 페이지 없음이라 S3가 꼬리 주소를 다시 열었을 때. 일반 주소 행은 일반 주소 결과, 꼬리 주소 행은 자기 꼬리 주소 결과로 판정한다."""
    PLAIN, TAIL1, TAIL2 = "https://www.amazon.it/dp/B00799JTJI", "https://www.amazon.it/dp/B00799JTJI?smid=A1", "https://www.amazon.it/dp/B00799JTJI?smid=A2"

    def rows(self):
        return [row(str(number), "AMAZON", "Italy", self.PLAIN, 원본URL=raw) for number, raw in enumerate((self.PLAIN, self.TAIL1, self.TAIL2), 1)]

    def test_plain_row_missing_and_tail_rows_use_their_own_page(self):
        pages = {self.PLAIN: page("없음(404)", self.PLAIN), self.TAIL1: page(url=self.TAIL1, fallback_url=self.TAIL1, fallback_from_status="없음(404)"),
                 self.TAIL2: page(url=self.TAIL2, fallback_url=self.TAIL2, fallback_from_status="없음(404)")}
        sellers = {self.TAIL1: seller("Amazon", "직판"), self.TAIL2: seller("Shop", "외부판매자")}
        rows = s5.judge_all(self.rows(), pages, sellers, SETTINGS)
        memo = "일반 주소 없음(404), 꼬리 주소로 다시 엶"
        self.assertEqual([(r["판정"], r["제외단계"], r["메모"]) for r in rows], [(s2.EXCLUDE, "④페이지없음", ""), (s2.KEEP, "", memo), (s2.EXCLUDE, "③리리부", memo)])
        self.assertEqual([r["실제URL"] for r in rows], [self.PLAIN, self.TAIL1, self.TAIL2])

    def test_found_plain_page_is_used_for_every_row(self):
        pages = {self.PLAIN: page(url=self.PLAIN)}
        rows = s5.judge_all(self.rows(), pages, {self.PLAIN: seller("Amazon", "직판")}, SETTINGS)
        self.assertEqual([(r["판정"], r["제외단계"], r["메모"]) for r in rows], [(s2.KEEP, "", ""), (s2.EXCLUDE, "④중복", ""), (s2.EXCLUDE, "④중복", "")])

class Exceptions(unittest.TestCase):
    def status(self, retailer, country, name, kind):
        return judged(row(retailer=retailer, country=country), page(), seller(name, kind))[:2]

    def test_falabella_tottus_sodimac(self):
        for country in ("Chile", "Peru"):
            self.assertEqual(self.status("FALABELLA", country, "TOTTUS", "외부판매자"), (s2.KEEP, ""))

    def test_tienda_oficial_only_in_peru(self):
        self.assertEqual(self.status("FALABELLA", "Peru", "LG TIENDA OFICIAL", "외부판매자"), (s2.KEEP, ""))
        self.assertEqual(self.status("FALABELLA", "Chile", "LG TIENDA OFICIAL", "외부판매자")[0], s2.EXCLUDE)

    def test_other_official_store_stays_excluded(self):
        self.assertEqual(self.status("FALABELLA", "Peru", "CARSA TIENDA OFICIAL", "외부판매자")[0], s2.EXCLUDE)

    def test_liverpool(self):
        self.assertEqual(self.status("LIVERPOOL", "Mexico", "LG Store Mx", "브랜드공식점"), (s2.KEEP, ""))

    def test_lazada_official_except_subscription(self):
        self.assertEqual(self.status("LAZADA", "Thailand", "Samsung", "브랜드공식점"), (s2.KEEP, ""))
        self.assertEqual(self.status("LAZADA", "Thailand", "LG Subscribe.Th", "브랜드공식점")[0], s2.EXCLUDE)
        self.assertEqual(self.status("LAZADA", "Thailand", "Random", "외부판매자")[0], s2.EXCLUDE)

    def test_magalu_five_brands(self):
        for name in ("Electrolux", "Brastemp", "Midea Store", "Samsung", "LG"):
            self.assertEqual(self.status("MAGAZINELUIZA", "Brazil", name, "외부판매자"), (s2.KEEP, ""))
        self.assertEqual(self.status("MAGAZINELUIZA", "Brazil", "Loja X", "외부판매자")[0], s2.EXCLUDE)

    def test_exception_writes_memo(self):
        self.assertIn("E1", judged(row(retailer="FALABELLA", country="Chile"), page(), seller("SODIMAC"))[3])


class Duplicates(unittest.TestCase):
    def run_rows(self, retailer, urls):
        rows = [row(str(number), retailer=retailer, 실제URL=url) for number, url in enumerate(urls, start=1)]
        s5.remove_duplicates(rows, SETTINGS["dedupe"])
        return rows

    def test_same_final_url_keeps_first(self):
        rows = self.run_rows("AO", ["https://www.a.com/p/", "http://a.com/p#x"])
        self.assertEqual(rows[1]["제외단계"], "④중복")
        self.assertEqual(rows[1]["제외사유"], "같은 상품(실제 도착 주소 같음, 대표 행 1)")
        self.assertEqual(rows[0]["판정"], s2.KEEP)

    def test_amazon_dp(self):
        rows = self.run_rows("AMAZON", ["https://www.amazon.de/a/dp/B01234567X?x=1", "https://www.amazon.de/dp/B01234567X"])
        self.assertEqual(rows[1]["제외단계"], "④중복")

    def test_eci_params_removed(self):
        rows = self.run_rows("ELCORTEINGLES_ELECTRONICA", ["https://e/p?stype=a&color=b", "https://e/p?parentCategoryId=c"])
        self.assertIn("꼬리표", rows[1]["제외사유"])

    def test_eci_keeps_other_params(self):
        rows = self.run_rows("ELCORTEINGLES_ELECTRONICA", ["https://e/p?id=1", "https://e/p?id=2"])
        self.assertEqual(rows[1]["판정"], s2.KEEP)

    def test_alza_tail_only(self):
        rows = self.run_rows("ALZA", ["https://www.alza.cz/a-d1.htm", "https://www.alza.cz/a-d1.htm?o=1"])
        self.assertEqual(rows[1]["제외사유"], "같은 상품(주소 꼬리표만 다름, 대표 행 1, #119)")

    def test_costco_and_falabella_page_id(self):
        costco = self.run_rows("COSTCO", ["https://www.costco.ca/p/-/old-name/4000123", "https://www.costco.ca/p/-/new-name/4000123"])
        falabella = self.run_rows("FALABELLA", ["https://f/falabella-pe/product/111/a/222", "https://f/falabella-pe/product/111/b/222"])
        self.assertEqual(costco[1]["제외사유"], "같은 페이지(주소의 페이지 id 같음, 대표 행 1, #119)")
        self.assertIn("페이지 id", falabella[1]["제외사유"])

    def test_lazada_compress_tail_row_is_dropped(self):
        tail = "https://www.lazada.sg/products/pdp-i13732955093.html___{compress-%3EeJyFU9Fq3DAQ}"
        plain = "https://www.lazada.sg/products/pdp-i13732955093.html"
        rows = self.run_rows("LAZADA", [tail, plain, "https://www.lazada.sg/products/pdp-i999.html___%7Bcompress-%3Eabc"])
        self.assertEqual([r["제외단계"] for r in rows], ["④중복", "", ""])
        self.assertEqual(rows[0]["제외사유"], "같은 상품(주소 꼬리표만 다름, 대표 행 2, #119)")

    def test_momoshop_page_id(self):
        rows = self.run_rows("MOMOSHOP", ["https://www.momoshop.com.tw/goods/GoodsDetail.jsp?i_code=10041707&kw=a",
                                          "https://www.momoshop.com.tw/goods/GoodsDetail.jsp?i_code=10041707&kw=b",
                                          "https://www.momoshop.com.tw/product/10041707?Area=search",
                                          "https://www.momoshop.com.tw/goods/GoodsDetail.jsp?i_code=10041708&kw=a"])
        self.assertEqual([r["제외단계"] for r in rows], ["", "④중복", "④중복", ""])
        self.assertIn("페이지 id", rows[2]["제외사유"])

    def test_excluded_rows_are_not_representatives(self):
        rows = [row("1", retailer="AO", 실제URL="https://a/p", status=s2.EXCLUDE, 제외단계="③리리부"), row("2", retailer="AO", 실제URL="https://a/p")]
        s5.remove_duplicates(rows, SETTINGS["dedupe"])
        self.assertEqual(rows[1]["판정"], s2.KEEP)

    def test_other_country_is_not_duplicate(self):
        rows = [row("1", retailer="AO", country="Germany", 실제URL="https://a/p"), row("2", retailer="AO", country="UK", 실제URL="https://a/p")]
        s5.remove_duplicates(rows, SETTINGS["dedupe"])
        self.assertEqual(rows[1]["판정"], s2.KEEP)

    def test_canonical_is_not_used(self):
        self.assertNotIn("canonical", json.dumps(SETTINGS["dedupe"]))


class Codes(unittest.TestCase):
    def test_osm_row_uses_mpc_then_dedup_key(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "o.csv"
            columns = ["RAW_URL", "BRAND", "MPC", "MODEL_DEDUP_KEY"]
            common.write_csv(path, columns, [dict(zip(columns, values)) for values in (("u1", " lg ", " a1 ", "K1"), ("u2", "LG", "\\N", "k2"), ("u3", "LG", "", "\\N"))])
            self.assertEqual(s5.osm_codes(path), [("u1", "LG", "A1"), ("u2", "LG", "K2"), ("u3", "LG", "")])

    def test_momoshop_brand_uses_leading_word(self):
        prefix = common.load_config(RUN, "retailer_rules")["common"]["osm_brand_prefix"]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "o.csv"
            columns = ["RAW_URL", "RTLR_NAME", "BRAND", "MPC", "MODEL_DEDUP_KEY"]
            values = (("u1", "MOMOSHOP", "【LG 樂金】", "A1", ""), ("u2", "MOMOSHOP", "SANLUX 台灣三洋", "", "K2"), ("u3", "OTTO", "LG ELECTRONICS", "A3", ""))
            common.write_csv(path, columns, [dict(zip(columns, v)) for v in values])
            self.assertEqual(s5.osm_codes(path, prefix), [("u1", "LG", "A1"), ("u2", "SANLUX", "K2"), ("u3", "LG", "A3")])  # LG ELECTRONICS는 LG로 본다(D160)

    def test_search_row_takes_extracted_values_in_upper_case(self):
        rows = [row("1"), row("2", url="https://x/2")]
        found = {"1": (" lg ", "", "상품명", "없음"), "2": ("Samsung", " rb1 ", "페이지", "페이지")}
        s5.fill_codes(rows, [], found)
        self.assertEqual((rows[0]["브랜드"], rows[0]["제품코드"], rows[1]["브랜드"], rows[1]["제품코드"]), ("LG", "", "SAMSUNG", "RB1"))
        self.assertEqual(s5.code_evidence(rows, found)[1]["제품코드 찾은곳"], "페이지")

    def test_osm_order_mismatch_stops(self):
        rows = [row("1", 흐름=s2.OSM_FLOW, 원본URL="a")]
        with self.assertRaises(common.ConfigError):
            s5.fill_codes(rows, [("b", "LG", "x")], {})

    def test_osm_count_mismatch_stops(self):
        with self.assertRaises(common.ConfigError):
            s5.fill_codes([row("1", 흐름=s2.OSM_FLOW)], [], {})


class Reports(unittest.TestCase):
    def test_compare_months(self):
        table = s5.compare_months({("A", "R"): {"u1", "u2"}}, {("A", "R"): {"u2", "u3"}, ("B", "S"): {"u4"}})
        self.assertEqual(table[0], {"국가": "A", "리테일러": "R", "전월 포함": 2, "이번 달 포함": 2, "공통": 1, "새로 포함": 1, "빠짐": 1})
        self.assertEqual(table[1]["빠짐"], 1)

    def test_render_has_total(self):
        table = s5.compare_months({("A", "R"): {"u1"}}, {})
        self.assertIn("| 합계 | | 0 | 1 | 0 | 1 | 0 |", s5.render_compare("2026-11", "prev.csv", table))

    def test_summary_counts_every_stage(self):
        columns, rows = s5.summarize([row(status=s2.KEEP), row("2", status=s2.EXCLUDE, 제외단계="④중복"), row("3", status=s2.CHECK)], SPEC.exclusion_stages)
        self.assertEqual(columns[3:], ["전체", *SPEC.exclusion_stages, s2.KEEP, s2.CHECK])
        self.assertEqual((rows[0]["전체"], rows[0]["④중복"], rows[0][s2.KEEP], rows[0][s2.CHECK]), ("3", "1", "1", "1"))


def v5_path():
    return common.REPO_ROOT / load_previous()


def load_previous():
    return common.load_config(RUN, "output")["october_reference_share"]  # 10월 대조 기준은 v5 고정(D124). 전월 비교용 previous_share와 따로 둔다


@unittest.skipUnless((common.REPO_ROOT / load_previous()).exists(), "10월 v5 파일이 없습니다")
class ReplayV5(unittest.TestCase):
    """v5의 페이지·판매자 값을 입력으로 되돌려 S5 규칙을 다시 적용한다. 차이는 전부 사유가 정해진 행이어야 한다."""

    @classmethod
    def setUpClass(cls):
        _, cls.v5 = common.read_csv(v5_path())
        rename = {new: old for old, new in SPEC.share_renames.items()}
        cls.rows, pages, sellers = [], {}, {}
        for original in cls.v5:
            item = {**{rename.get(key, key): value for key, value in original.items()}, "OSM_RK": "", "OSM_SOURCE_TYPE": ""}
            if cls.decided_in_s2(original):
                item["판정"] = s2.EXCLUDE
            else:
                item.update({"판정": s2.KEEP, "제외단계": "", "제외사유": "", "메모": "", "페이지상태": "", "실제URL": "", "판매자": "", "판매자구분": "", "판매자근거": ""})
                url, status = original["확인 요청 URL"], original["페이지 접속 확인 결과"]
                if original["제외단계"] in s5.REMOVED_STAGES or status in ("품절", "판매중단", "영구품절"):
                    status = "정상"  # D193: 새 S3는 품절 계열을 상태로 적지 않는다
                if status:
                    pages[url] = {"url": url, "status": status, "final_url": original["접속 후 URL"], "title": "", "method": "manual"}  # v5의 Magalu 2건은 사람이 확인한 기록(D068)
                if original["판매자구분"]:
                    sellers[url] = {"판매자": original["판매자"], "판매자구분": original["판매자구분"], "근거": original["판매자근거"]}
            cls.rows.append(item)
        s5.judge_all(cls.rows, pages, sellers, SETTINGS)

    @staticmethod
    def decided_in_s2(row_):
        return row_["제외단계"] in ("①브랜드", "②제품군") or (row_["제외단계"] == "③리리부" and not row_["판매자구분"]) or (row_["제외단계"] == "④중복" and row_["제외사유"].startswith("같은 주소"))

    def test_differences_are_the_reviewed_ones(self):
        found = Counter()
        for row_, original in zip(self.rows, self.v5):
            if (SPEC.share_status_map[row_["판정"]], row_["제외단계"]) != (original["모수 포함 여부"], original["제외단계"]):
                found[(original["리테일러"], original["제외단계"], row_["제외단계"])] += 1
        self.assertEqual(found, Counter({
            # 11월엔 S3가 읽어 올 카테고리 경로가 없어 이 시험에서만 안 걸리는 부품 행(D071·D083)
            ("RTV_EURO_AGD", "③리리부", ""): 29, ("ALZA", "③리리부", ""): 9, ("Worten", "③리리부", ""): 3, ("Electroplanet", "③리리부", ""): 1,
            ("DATART", "③리리부", ""): 1,  # EY 행별 판단(주소에 /bazar/ 없음)
            ("DARTY", "③리리부", ""): 4,  # 근거 문구가 품절 규칙과 같아 예전엔 ④영구품절, D193 뒤엔 메모만 남기고 남김
            # D193: 품절 계열은 모수에서 보지 않는다. 판매자가 직판이면 남고, 판매자를 못 읽은 행은 리테일러 규칙 메모로 남거나(Amazon, Darty) 확인 필요(v5에 판매자 값 없음)
            ("DIENMAYXANH", "④판매중단", ""): 183, ("EXTRA", "④품절", ""): 129, ("AMAZON", "④영구품절", ""): 36, ("DARTY", "④영구품절", ""): 11,
            ("MEDIAMARKT", "④영구품절", ""): 10, ("Mediamarkt", "④영구품절", ""): 1, ("ELCORTEINGLES_ELECTRONICA", "④영구품절", ""): 1,
            ("FALABELLA", "", "④중복"): 4,  # v5가 놓친 같은 상품
            ("LAZADA", "", "④중복"): 99,  # D151: ___{compress…} 꼬리 주소 행(싱가포르 43, 태국 56). EY 답변 2026-11-23
            ("MEDIAMARKT", "④중복", ""): 1,  # 대표 행 5710이 v5(D103)에서 제외됨
            ("CURRYS", "④중복", "④페이지없음"): 1,  # 판정 순서상 상품 페이지 아님이 먼저
        }))

    def test_duplicates_reproduced_with_same_reason(self):
        ours = {row_["행번호"]: row_["제외사유"] for row_ in self.rows if row_["제외단계"] == "④중복"}
        theirs = {row_["행번호"]: row_["제외사유"] for row_ in self.v5 if row_["제외단계"] == "④중복"}
        self.assertEqual(len(ours.keys() & theirs.keys()), 7589)
        self.assertEqual(len(theirs.keys() - ours.keys()), 2)
        # D150: v5의 "같은 상품(주소의 상품 번호 같음, …)"은 이제 "같은 페이지(주소의 페이지 id 같음, …)"로 적는다. 대표 행은 그대로 비교한다.
        def same(text):
            return re.sub(r", #119", "", text).replace("같은 상품(주소의 상품 번호 같음", "같은 페이지(주소의 페이지 id 같음")
        self.assertEqual({key: value for key, value in ours.items() if key in theirs and same(value) != same(theirs[key])}, {})


if __name__ == "__main__":
    unittest.main()
