"""S5: 페이지를 열지 않는 최종 판정(2026-12-08). 요청 URL 중복, 상품명 제품군, 브랜드·제품코드."""
import json
import tempfile
import unittest
from pathlib import Path

import common
import flow_steps
import s2_filter as s2
import s5_judge as s5

RUN = common.RunPaths("2026-11")
SETTINGS = common.load_config(RUN, "retailer_rules")["final"]
SPEC = common.load_output_spec(RUN)


def row(number="1", retailer="ALZA", country="Czech Republic", url="https://x/1", status=s2.KEEP, **fields):
    base = {name: "" for name in SPEC.internal_columns}
    return {**base, "행번호": number, "흐름": s2.SEARCH_FLOW, "국가": country, "리테일러": retailer, "URL": url, "원본URL": url, "판정": status, **fields}


class NoPage(unittest.TestCase):
    """페이지를 열어서 하던 판단(페이지 없음, 페이지 분류, 판매자, EY 예외 판매자, 접속 후 URL 중복)이 없어 그 이유로 빠지는 행이 없다."""

    def test_only_duplicate_step_is_left(self):
        self.assertEqual(s5.plan_for().step_ids, ["d_duplicate"])
        self.assertEqual(set(s5.CHECKS), {"d_duplicate"})

    def test_rows_kept_by_s2_stay_kept(self):
        rows = [row("1", "FALABELLA", "Peru", "https://f/falabella-pe/product/1/a/1"), row("2", "AMAZON", "Germany", "https://www.amazon.de/dp/B0FKBY2ZV4"),
                row("3", "DARTY", "France", "https://www.darty.com/p.html", status=s2.CHECK, 메모="대상 브랜드 2개")]
        s5.judge_all(rows, SETTINGS)
        self.assertEqual([(r["판정"], r["제외단계"], r["제외사유"]) for r in rows], [(s2.KEEP, "", ""), (s2.KEEP, "", ""), (s2.CHECK, "", "")])

    def test_s2_exclusions_stay(self):
        rows = [row("1", status=s2.EXCLUDE, 제외단계="①브랜드", 제외사유="대상 브랜드 아님(X)")]
        s5.judge_all(rows, SETTINGS)
        self.assertEqual((rows[0]["판정"], rows[0]["제외단계"]), (s2.EXCLUDE, "①브랜드"))

    def test_duplicate_records_step(self):
        rows = [flow_steps.blank(row("1", "AO", "United Kingdom", "https://ao.com/p")), flow_steps.blank(row("2", "AO", "United Kingdom", "https://ao.com/p"))]
        s5.judge_all(rows, SETTINGS)
        self.assertEqual((rows[1]["제외단계"], rows[1]["excluded_at"], rows[1]["reason_group"]), ("④중복", "d_duplicate", s5.URL_REASON))

    def test_codes_get_no_page(self):
        self.assertIsNone(s5.no_page(row()))


class PageColumns(unittest.TestCase):
    """전월 output.json에 페이지 열이 남아 있어도 내부판, 공유본에서 빠진다."""

    def test_internal_and_share_columns_have_no_page_columns(self):
        names = set(SPEC.internal_columns) | set(SPEC.all_share_columns) | set(SPEC.share_columns_xlsx)
        self.assertFalse(names & {"페이지확인규칙", "페이지상태", "실제URL", "판매자", "판매자구분", "판매자근거", "페이지 접속 확인 결과", "접속 후 URL", "판매구분(1P/3P)"})

    def test_other_columns_keep_their_order(self):
        raw = common.load_config(RUN, "output")
        self.assertEqual(list(SPEC.internal_columns), [name for name in raw["internal_columns"] if name not in common.PAGE_COLUMNS])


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



class Duplicates(unittest.TestCase):
    def run_rows(self, retailer, urls):
        rows = [row(str(number), retailer=retailer, url=url) for number, url in enumerate(urls, start=1)]
        s5.remove_duplicates(rows, SETTINGS["dedupe"])
        return rows

    def test_same_request_url_keeps_first(self):
        rows = self.run_rows("AO", ["https://www.a.com/p/", "http://a.com/p#x"])
        self.assertEqual(rows[1]["제외단계"], "④중복")
        self.assertEqual(rows[1]["제외사유"], "같은 상품(요청 URL 같음, 대표 행 1)")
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
        rows = [row("1", retailer="AO", url="https://a/p", status=s2.EXCLUDE, 제외단계="③리리부"), row("2", retailer="AO", url="https://a/p")]
        s5.remove_duplicates(rows, SETTINGS["dedupe"])
        self.assertEqual(rows[1]["판정"], s2.KEEP)

    def test_other_country_is_not_duplicate(self):
        rows = [row("1", retailer="AO", country="Germany", url="https://a/p"), row("2", retailer="AO", country="UK", url="https://a/p")]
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



if __name__ == "__main__":
    unittest.main()
