"""판정 코드가 bundle/flow.json 순서대로 실행되고(A1), 행마다 단계 식별자를 남기며(A2), 수동 보정을 설정으로 적용하는지."""
import copy
import glob
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import common
import flow_steps
import manual_fix
import s2_filter as s2
import s5_judge as s5
import s6_share as s6

RUN = common.RunPaths("2026-11")
SPEC = common.load_output_spec(RUN)
SETTINGS = common.load_config(RUN, "retailer_rules")["final"]
RULES = s2.load_rules(RUN)
FLOW = flow_steps.load_flow()
COLUMNS = SPEC.internal_columns + flow_steps.STEP_COLUMNS


def flow_with(changes):
    """flow.json 복사본에서 단계별 필드를 바꾼다. changes: {단계 id: {필드: 값}}."""
    flow = copy.deepcopy(FLOW)
    for step in flow["steps"]:
        step.update(changes.get(step["id"], {}))
    return flow


def search(**changes):
    row = {"흐름": s2.SEARCH_FLOW, "출처파일": "t", "국가": "Poland", "리테일러": "MEDIAEXPERT", "제품군": "REF", "OSM브랜드": "", "상품명": "Lodówka LG GBB61",
           "URL": "https://www.mediaexpert.pl/lodowka-lg", "원본URL": "", "기준일": "", "검색어": "", "엑셀행번호": "", "광고여부": "", "OSM_RK": "", "OSM_SOURCE_TYPE": ""}
    return {**row, **changes}


def internal(number="1", retailer="ALZA", country="Czech Republic", url="https://x/1", status=s2.KEEP, **fields):
    base = {name: "" for name in COLUMNS}
    return {**base, "행번호": number, "흐름": s2.SEARCH_FLOW, "국가": country, "리테일러": retailer, "URL": url, "원본URL": url, "판정": status, **fields}


def page(status="정상", url="https://x/1", **fields):
    return {"url": url, "status": status, "final_url": url, "title": "제목", **fields}


def seller(name="Shop", kind="외부판매자"):
    return {"판매자": name, "판매자구분": kind, "근거": "근거"}


class Registry(unittest.TestCase):
    def test_real_flow_matches_registered_functions(self):
        self.assertEqual(s2.plan_for().step_ids, ["d_brand", "d_category", "d_keyword"])
        self.assertEqual(s5.plan_for().step_ids, ["d_page", "d_category_path", "d_seller_known", "d_seller_excluded", "d_duplicate"])

    def test_step_without_function_stops(self):
        flow = copy.deepcopy(FLOW)
        step = next(item for item in flow["steps"] if item["id"] == "d_keyword")
        step["checks"] = step["checks"] + [{"id": "new_check", "name": "새 검사"}]
        with self.assertRaisesRegex(common.ConfigError, "함수 없음 \\['new_check'\\]"):
            s2.plan_for(flow)

    def test_function_without_step_stops(self):
        flow = flow_with({"d_duplicate": {"kind": "process"}})  # 본선 판단 단계에서 빠짐
        with self.assertRaisesRegex(common.ConfigError, "flow.json에 없음 \\['d_duplicate'\\]"):
            s5.plan_for(flow)

    def test_unknown_kept_step_stops(self):
        plan = flow_steps.Plan(FLOW, "s2", {**{check: (lambda case, context: case.keep("d_brand")) for check in s2.CHECKS}})
        with self.assertRaises(common.ConfigError):
            plan.run([flow_steps.Case({})], None)


class Order(unittest.TestCase):
    """flow.json 순서를 바꾸면 실행 순서가 바뀐다."""

    def test_s2_step_order_follows_seq(self):
        row = search(상품명="Lodówka Amica outlet", URL="https://www.mediaexpert.pl/a")  # 대상 브랜드 이름 없음 + 리셀 단어
        self.assertEqual(s2.judge(row, RULES)[:2], (s2.EXCLUDE, s2.BRAND_STAGE))
        flow = flow_with({"d_keyword": {"seq": 9.5}})  # 브랜드보다 앞
        self.assertEqual(s2.judge(row, RULES, s2.plan_for(flow))[:2], (s2.EXCLUDE, s2.KEYWORD_STAGE))

    def test_s2_check_order_inside_step(self):
        flow = copy.deepcopy(FLOW)
        step = next(item for item in flow["steps"] if item["id"] == "d_keyword")
        ids = [check["id"] for check in step["checks"]]
        word, url = ids.index("keyword_word"), ids.index("url_exclusion")
        self.assertLess(word, url)
        row = search(국가="Czech Republic", 리테일러="ALZA", 상품명="Lednice LG GBB61 outlet", URL="https://www.alza.cz/lednice-lg-bazar-d1.htm")
        first = s2.judge(row, RULES)
        step["checks"][word], step["checks"][url] = step["checks"][url], step["checks"][word]
        second = s2.judge(row, RULES, s2.plan_for(flow))
        self.assertEqual((first[1], second[1]), (s2.KEYWORD_STAGE, s2.KEYWORD_STAGE))
        self.assertNotEqual(first[2], second[2])  # 걸린 검사가 달라 사유가 다르다

    def test_s5_step_order_follows_seq(self):
        settings = {**SETTINGS, "accessory_category": {"ALZA": "acc"}}
        item = page(category_path="acc")  # 액세서리 분류 + 외부 판매자
        first = s5.judge_row(internal(), item, seller(), settings)
        seq = {step["id"]: step["seq"] for step in FLOW["steps"]}
        swapped = flow_with({"d_category_path": {"seq": seq["d_seller_excluded"] + 0.5}})  # 판매자 뒤로
        second = s5.judge_row(internal(), item, seller(), settings, s5.plan_for(swapped))
        self.assertEqual((first.excluded_at, second.excluded_at), ("d_category_path", "d_seller_excluded"))

    def test_s5_check_order_inside_step(self):
        """페이지 분류 단계 안에서는 제품군 밖을 먼저 보고 액세서리를 본다. checks 순서를 바꾸면 제외단계가 바뀐다."""
        settings = {**SETTINGS, "accessory_category": {"ALZA": "acc"},
                    "category_exclusions": [{"retailer": "ALZA", "pattern": "acc", "stage": "②제품군", "reason": "대상 제품군 아님(페이지 분류 {hit})"}]}
        item = page(category_path="acc")
        flow = copy.deepcopy(FLOW)
        step = next(entry for entry in flow["steps"] if entry["id"] == "d_category_path")
        self.assertEqual([check["id"] for check in step["checks"]], ["path_category", "path_accessory"])
        first = s5.judge_row(internal(), item, seller("Alza", "직판"), settings)
        step["checks"].reverse()
        second = s5.judge_row(internal(), item, seller("Alza", "직판"), settings, s5.plan_for(flow))
        self.assertEqual((first.excluded_at, second.excluded_at), ("d_category_path", "d_category_path"))
        self.assertEqual((first.row["제외단계"], second.row["제외단계"]), ("②제품군", "③리리부"))

    def test_s2_retailer_rules_are_split_by_stage(self):
        """리테일러별 상품명 규칙, URL 분류 규칙은 제품군 밖이면 제품군 단계에서, 부품이면 리리부 단계에서 뺀다."""
        def judged(**changes):
            row = s2.judge_all([search(**changes)], RULES, COLUMNS)[0]
            return row["excluded_at"], row["제외단계"]
        electro = {"국가": "Morocco", "리테일러": "Electroplanet", "URL": "https://www.electroplanet.ma/p1-whirlpool.html"}
        self.assertEqual(judged(**electro, 상품명="TC GOWL 928/NB 90CM GAZ VERRE 5F MULTI LEVEL WHP"), ("d_category", s2.CATEGORY_STAGE))
        self.assertEqual(judged(**electro, 상품명="MEMBRANE KUNO 80 GPD (BY LG CHEM) AQUABO"), ("d_keyword", s2.KEYWORD_STAGE))
        rtv = {"리테일러": "RTV_EURO_AGD", "제품군": "W/M", "상품명": "Bosch WGG"}
        self.assertEqual(judged(**rtv, URL="https://www.euro.com.pl/srubokrety-i-wkretaki/bosch-x.bhtml"), ("d_category", s2.CATEGORY_STAGE))
        self.assertEqual(judged(**rtv, URL="https://www.euro.com.pl/laczniki-do-pralek-i-suszarek/bosch-x.bhtml"), ("d_keyword", s2.KEYWORD_STAGE))

    def test_unknown_name_code_stage_stops(self):
        categories = copy.deepcopy(RULES.categories)
        categories["retailer_name_codes"]["Electroplanet"][0]["stage"] = "④중복"
        with self.assertRaisesRegex(common.ConfigError, "retailer_name_codes"):
            s2.Rules(common.load_config(RUN, "brands"), common.load_config(RUN, "keywords"), categories, RULES.retailer_rules, common.load_config(RUN, "s0_input"))


class StepColumns(unittest.TestCase):
    def judge_s2(self, *rows):
        return s2.judge_all(list(rows), RULES, COLUMNS)

    def test_s2_writes_step_and_reason_template(self):
        rows = self.judge_s2(search(상품명="Lodówka Amica", URL="https://www.mediaexpert.pl/a"), search(), search(제품군="?"))
        self.assertEqual([(row["excluded_at"], row["reason_group"], row["check_needed"]) for row in rows],
                         [("d_brand", "대상 브랜드 이름 없음(상품명·주소)", "false"), ("", "", "false"), ("", "", "true")])

    def test_keyword_template_leaves_the_word_out(self):
        row = self.judge_s2(search(상품명="Lodówka LG outlet"))[0]
        self.assertEqual((row["excluded_at"], row["제외단계"]), ("d_keyword", s2.KEYWORD_STAGE))
        self.assertIn('"{word}"', row["reason_group"])
        self.assertNotIn("{", row["제외사유"])

    def test_bundle_keeps_are_recorded_even_if_a_later_step_excludes(self):
        bundle = search(국가="Spain", 리테일러="MEDIAMARKT", 상품명="Frigorífico LG GBB61 + lavavajillas", URL="https://www.mediamarkt.es/a")
        later = {**bundle, "상품명": "Frigorífico LG GBB61 + lavavajillas reacondicionado"}
        rows = self.judge_s2(bundle, later)
        self.assertEqual([(row["판정"] != s2.EXCLUDE, row["kept_by"]) for row in rows], [(True, "d_bundle_category"), (False, "d_bundle_category")])
        self.assertEqual(rows[1]["excluded_at"], "d_keyword")

    def test_s5_seller_exception_and_duplicate(self):
        rows = [internal("1", "FALABELLA", "Chile", "https://f/1"), internal("2", "FALABELLA", "Chile", "https://f/1"), internal("3", url="https://x/3")]
        pages = {"https://f/1": page(url="https://f/1"), "https://x/3": page(url="https://x/3")}
        sellers = {"https://f/1": seller("TOTTUS", "외부판매자"), "https://x/3": seller("Shop", "외부판매자")}
        s5.judge_all(rows, pages, sellers, SETTINGS)
        self.assertEqual([(row["excluded_at"], row["kept_by"]) for row in rows], [("", "d_ey_exception"), ("d_duplicate", "d_ey_exception"), ("d_seller_excluded", "")])
        self.assertEqual(rows[1]["reason_group"], SETTINGS["dedupe"]["reasons"]["url"])
        self.assertEqual(rows[2]["reason_group"], "외부 판매자 ({name})")

    def test_rows_without_step_columns_stay_as_they_are(self):
        """단계 열 없이 넘긴 행(예전 스크립트)은 열을 늘리지 않는다."""
        rows = s2.judge_all([search()], RULES, SPEC.internal_columns)
        item = {**rows[0]}
        s5.judge_all(rows, {}, {}, SETTINGS)
        self.assertEqual(set(rows[0]), set(item))


class ManualFix(unittest.TestCase):
    ITEM = {"id": "M1", "title": "t", "basis": ["D1"], "rows": [
        {"행번호": "1", "check": {"리테일러": "ALZA"}, "set": {"판정": "제외", "제외단계": "①브랜드", "제외사유": "대상 브랜드 아님(X)", "브랜드": "X"},
         "memo_add": "실제 페이지 기준", "excluded_at": "d_brand", "reason_group": "대상 브랜드 아님({brand})"},
        {"행번호": "2", "check": {"리테일러": "ALZA"}, "set": {"판정": "남김"}}]}

    def test_applies_and_records(self):
        rows = [internal("1", 메모="기존"), internal("2", status=s2.EXCLUDE, 제외단계="④중복", 제외사유="같음", excluded_at="d_duplicate", reason_group="같음")]
        self.assertEqual(manual_fix.apply(rows, [self.ITEM]), {"M1": 2})
        self.assertEqual([(row["판정"], row["excluded_at"], row["reason_group"], row["corrected_by"]) for row in rows],
                         [(s2.EXCLUDE, "d_brand", "대상 브랜드 아님({brand})", "M1"), (s2.KEEP, "", "", "M1")])
        self.assertEqual((rows[0]["메모"], rows[0]["브랜드"], rows[1]["제외단계"]), ("기존; 실제 페이지 기준", "X", ""))

    def test_wrong_row_stops(self):
        with self.assertRaisesRegex(common.ConfigError, "대조 열"):
            manual_fix.apply([internal("1", "DARTY"), internal("2")], [self.ITEM])

    def test_bad_items_are_reported(self):
        bad = copy.deepcopy(self.ITEM)
        bad["rows"][0]["excluded_at"] = "d_page"
        bad["rows"][1]["set"]["제외사유"] = "x"
        problems = manual_fix.check_items([bad], FLOW)
        self.assertEqual(len(problems), 2)
        self.assertIn("d_page stage_labels 밖", problems[0])
        self.assertIn("제외가 아닌 행", problems[1])
        self.assertTrue(any("겹칩니다" in problem for problem in manual_fix.check_items([self.ITEM, self.ITEM], FLOW)))

    def test_missing_or_empty_file_does_nothing(self):
        with tempfile.TemporaryDirectory() as folder:
            run = common.RunPaths("2026-11", Path(folder)).create()
            self.assertEqual(manual_fix.load(run), [])
            (run.sub("config") / manual_fix.FILE_NAME).write_text('{"corrections": []}', encoding="utf-8")
            self.assertEqual(manual_fix.load(run), [])
        self.assertEqual(manual_fix.apply([internal()], []), {})

    def test_november_file_is_valid(self):
        items = manual_fix.load(RUN)
        self.assertEqual({item["id"]: len(item["rows"]) for item in items}, {"M1": 23, "M2": 4, "M3": 5, "M4": 15, "M5": 5})


class ShareUnchanged(unittest.TestCase):
    """EY 공유본은 단계 열이 있어도 열·값이 그대로다."""

    def test_step_columns_never_reach_the_share(self):
        rows = [internal(status=s2.EXCLUDE, 제외단계="①브랜드", 제외사유="x", 판매자구분="직판", excluded_at="d_brand", reason_group="x", kept_by="d_ey_exception", check_needed="false", corrected_by="M1")]
        plain = [{name: row[name] for name in SPEC.internal_columns} for row in rows]
        self.assertEqual(s6.to_share(rows, SPEC), s6.to_share(plain, SPEC))
        self.assertFalse(set(flow_steps.STEP_COLUMNS) & set(s6.to_share(rows, SPEC)[0]))

    def test_november_v3_share_is_reproduced_from_internal_with_step_columns(self):
        final = RUN.sub("final")
        _, rows = common.read_csv(glob.glob(str(final / "전체판정_내부_65420행_*.csv"))[0])
        columns, expected = common.read_xlsx(glob.glob(str(final / "PDP모수_공유용_v3_*.xlsx"))[0])
        order = list(SPEC.columns_for("xlsx"))
        converted = s6.to_share([{**row, **{name: "x" for name in flow_steps.STEP_COLUMNS}} for row in rows], SPEC)
        self.assertEqual(columns, order)
        self.assertEqual([{name: row[name] for name in order} for row in converted], expected)

    def test_s6_accepts_internal_with_step_columns(self):
        with tempfile.TemporaryDirectory() as folder:
            run = common.RunPaths("2026-11", Path(folder)).create()
            (run.sub("config") / "output.json").write_text((RUN.sub("config") / "output.json").read_text(encoding="utf-8"), encoding="utf-8")
            rows = [internal(판매자구분="직판", excluded_at="", check_needed="false")]
            common.write_csv(run.sub("final") / "전체판정_내부_1행_20261202.csv", list(COLUMNS), rows)
            with mock.patch.object(s6, "RunPaths", return_value=run), mock.patch.object(s6, "get_logger", return_value=mock.Mock()):
                self.assertEqual(s6.main(["--month", "2026-11", "--summary", "t", "--format", "csv", "--date", "20261202"]), 0)
            columns, _ = common.read_csv(next(run.sub("final").glob("PDP모수_공유용_v1_*.csv")))
            self.assertEqual(tuple(columns), SPEC.columns_for("csv"))


if __name__ == "__main__":
    unittest.main()
