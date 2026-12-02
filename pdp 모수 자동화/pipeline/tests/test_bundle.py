"""PDP 모수 묶음(bundle): 단계 정의, 숫자 세는 식, 임시 변환 규칙."""
import importlib.util
import json
import unittest
from pathlib import Path

from bundle import bundle
from bundle.tools import derive_v2_bundle as derive

FLOW = json.loads((Path(bundle.__file__).parent / "flow.json").read_text(encoding="utf-8"))
HAS_JSONSCHEMA = importlib.util.find_spec("jsonschema") is not None


def row(flow="search", excluded_at="", kept_by="", check="false", corrected=""):
    return {"flow": flow, "excluded_at": excluded_at, "kept_by": kept_by, "check_needed": check, "corrected_by": corrected}


class FlowDefinition(unittest.TestCase):
    def test_flow_is_consistent(self):
        self.assertEqual(bundle.flow_problems(FLOW), [])

    @unittest.skipUnless(HAS_JSONSCHEMA, "jsonschema 없음")
    def test_flow_matches_schema(self):
        import jsonschema
        schema = json.loads((bundle.SCHEMA_DIR / "flow.schema.json").read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator(schema).validate(FLOW)

    def test_rule_refs_point_to_bundle_files(self):
        rules_schema = json.loads((bundle.SCHEMA_DIR / "rules.schema.json").read_text(encoding="utf-8"))
        osm_schema = json.loads((bundle.SCHEMA_DIR / "osm.schema.json").read_text(encoding="utf-8"))
        tops = {"rules.json": set(rules_schema["required"]), "osm.json": set(osm_schema["required"]), "terms.csv": {""}}
        for step in FLOW["steps"]:
            for ref in step.get("rules", []):
                name, _, pointer = ref.partition("#")
                self.assertIn(pointer.lstrip("/").split("/")[0], tops[name], f"{step['id']} {ref}")

    def test_derived_steps_exist(self):
        ids = {step["id"] for step in FLOW["steps"]}
        stages = ["①브랜드", "②제품군", "③리리부", "④페이지없음", "④영구품절", "④품절", "④판매중단", "④중복"]
        self.assertTrue({derive.excluded_at(stage, "x") for stage in stages} <= ids)
        self.assertTrue({name for name, _ in derive.KEPT_MARKERS} <= ids)


class Mermaid(unittest.TestCase):
    def test_readme_chart_is_generated_from_flow(self):
        readme = (Path(bundle.__file__).parent / "README.md").read_text(encoding="utf-8")
        self.assertIn("```mermaid\n" + bundle.mermaid(FLOW) + "```", readme)

    def test_every_step_is_drawn_and_reserved_word_is_renamed(self):
        chart = bundle.mermaid(FLOW)
        for step in FLOW["steps"]:
            self.assertIn(f"{step['id'] if step['id'] != 'end' else 'end_'}", chart)
        self.assertIn("final --> end_", chart)
        self.assertIn("d_seller_rule -- 예 --> x_unknown_seller", chart)


class Counting(unittest.TestCase):
    def test_formula(self):
        rows = [row(excluded_at="d_brand"), row(flow="osm", excluded_at="d_keyword"), row(flow="osm", excluded_at="d_seller_known"),
                row(kept_by="d_ey_exception", excluded_at="d_duplicate"), row(check="true"), row(flow="osm", corrected="M1")]
        counts = bundle.step_counts(FLOW, rows)
        self.assertEqual(counts["merge"]["all"]["in"], 6)
        self.assertEqual(counts["osm_candidates"]["all"]["in"], 3)
        self.assertEqual(counts["search_collect"]["search"]["in"], 3)
        self.assertEqual(counts["d_brand"]["all"], {"in": 6, "excluded": 1, "passed": 5})
        self.assertEqual(counts["d_keyword"]["osm"], {"in": 3, "excluded": 1, "passed": 2})
        self.assertEqual(counts["d_seller_known"]["all"], {"in": 4, "excluded": 1, "passed": 3})
        self.assertEqual(counts["d_duplicate"]["all"], {"in": 3, "excluded": 1, "passed": 2})
        self.assertEqual(counts["final"]["all"]["in"], 2)
        self.assertEqual(counts["d_ey_exception"]["all"], {"kept": 1})
        self.assertEqual(counts["p_check_needed"]["all"], {"check_needed": 1})
        self.assertEqual(counts["manual_fix"]["all"], {"corrected": 1})
        self.assertNotIn("d_seller_rule", counts)  # 곁가지는 대상·통과를 세지 않는다

    def test_osm_counts(self):
        osm = {"counts": {"query_rows": 49008, "same_url_excluded": 31105, "home_excluded": 3, "candidate_rows": 17900}}
        counts = bundle.osm_counts(FLOW, osm)
        self.assertEqual(counts["d_osm_same_url"]["all"], {"in": 49008, "excluded": 31105, "passed": 17903})
        self.assertEqual(counts["d_osm_home"]["all"], {"in": 17903, "excluded": 3, "passed": 17900})


class Derive(unittest.TestCase):
    def test_excluded_at_follows_dashboard_rules(self):
        cases = [("③리리부", "외부 판매자 (Shop)", "d_seller_excluded"), ("③리리부", "외부 판매자(EY 검토에서 확인)", "d_seller_excluded"),
                 ("③리리부", "부품(리테일러 카테고리가 액세서리, 저장 페이지 확인)", "d_accessory"), ("③리리부", "리퍼·중고(주소 /bazar/)", "d_seller_known"),
                 ("③리리부", '부품 단어 "filter"(제외키워드 시트)', "d_keyword"), ("④페이지없음", "페이지 없음(없음(404), t)", "d_page"),
                 ("④페이지없음", "상품 페이지 아님", "d_seller_known"), ("④영구품절", "현재 구매 불가", "d_seller_known"),
                 ("②제품군", "대상 제품군 아님(페이지 분류 four)", "d_category_path"), ("④판매중단", "x", "d_soldout")]
        for stage, reason, expected in cases:
            self.assertEqual(derive.excluded_at(stage, reason), expected, reason)
        with self.assertRaises(ValueError):
            derive.excluded_at("⑤기타", "")

    def test_reason_group(self):
        self.assertEqual(derive.reason_group("d_duplicate", "같은 상품(실제 도착 주소 같음, 대표 행 12)"), "같은 상품(실제 도착 주소 같음)")
        self.assertEqual(derive.reason_group("d_page", "페이지 없음(없음(404), Page title)"), "페이지 없음(없음(404))")
        self.assertEqual(derive.reason_group("d_seller_excluded", "외부 판매자 (Shop)"), "외부 판매자 (Shop)")


if __name__ == "__main__":
    unittest.main()
