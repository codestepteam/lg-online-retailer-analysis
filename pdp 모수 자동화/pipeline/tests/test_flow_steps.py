"""판정 코드가 bundle/flow.json 순서대로 실행되는지(등록표 대조, 순서를 바꾸면 실행 순서가 바뀜)."""
import copy
import unittest

import common
import flow_steps
import s2_filter as s2
import s5_judge as s5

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
        self.assertEqual(s2.plan_for().step_ids, ["d_brand", "d_dishwasher", "d_retailer_code", "d_category", "d_keyword"])
        self.assertEqual(s5.plan_for().step_ids, ["d_page", "d_accessory", "d_category_path", "d_seller_known", "d_seller_excluded", "d_soldout", "d_duplicate"])

    def test_step_without_function_stops(self):
        flow = copy.deepcopy(FLOW)
        step = next(item for item in flow["steps"] if item["id"] == "d_keyword")
        step["checks"] = step["checks"] + [{"id": "new_check", "name": "새 검사"}]
        with self.assertRaisesRegex(common.ConfigError, "함수 없음 \\['new_check'\\]"):
            s2.plan_for(flow)

    def test_function_without_step_stops(self):
        flow = flow_with({"d_accessory": {"kind": "process"}})  # 본선 판단 단계에서 빠짐
        with self.assertRaisesRegex(common.ConfigError, "flow.json에 없음 \\['d_accessory'\\]"):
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
        flow = flow_with({"d_keyword": {"seq": 10.5}})  # 브랜드보다 앞
        self.assertEqual(s2.judge(row, RULES, s2.plan_for(flow))[:2], (s2.EXCLUDE, s2.KEYWORD_STAGE))

    def test_s2_check_order_inside_step(self):
        flow = copy.deepcopy(FLOW)
        step = next(item for item in flow["steps"] if item["id"] == "d_keyword")
        self.assertEqual([check["id"] for check in step["checks"]][:2], ["keyword_word", "url_exclusion"])
        row = search(국가="Czech Republic", 리테일러="ALZA", 상품명="Lednice LG GBB61 outlet", URL="https://www.alza.cz/lednice-lg-bazar-d1.htm")
        first = s2.judge(row, RULES)
        step["checks"][:2] = step["checks"][1::-1]
        second = s2.judge(row, RULES, s2.plan_for(flow))
        self.assertEqual((first[1], second[1]), (s2.KEYWORD_STAGE, s2.KEYWORD_STAGE))
        self.assertNotEqual(first[2], second[2])  # 걸린 검사가 달라 사유가 다르다

    def test_s5_step_order_follows_seq(self):
        settings = {**SETTINGS, "accessory_category": {"ALZA": "acc"},
                    "category_exclusions": [{"retailer": "ALZA", "pattern": "acc", "stage": "②제품군", "reason": "대상 제품군 아님(페이지 분류 {hit})"}]}
        item = page(category_path="acc")
        first = s5.judge_row(internal(), item, seller("Alza", "직판"), settings)
        swapped = flow_with({"d_accessory": {"seq": 22}, "d_category_path": {"seq": 21}})
        second = s5.judge_row(internal(), item, seller("Alza", "직판"), settings, s5.plan_for(swapped))
        self.assertEqual((first.excluded_at, second.excluded_at), ("d_accessory", "d_category_path"))


if __name__ == "__main__":
    unittest.main()
