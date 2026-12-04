"""PDP 모수 묶음(bundle): 단계 정의, 숫자 세는 식."""
import importlib.util
import json
import unittest
from pathlib import Path

from bundle import bundle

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

    def test_branch_labels_replace_yes_no(self):
        chart = bundle.mermaid(FLOW)
        self.assertIn("d_osm -- 보유 --> osm_base_date", chart)
        self.assertIn("d_osm -- 미보유 --> search_collect", chart)
        flow = json.loads(json.dumps(FLOW))
        next(step for step in flow["steps"] if step["id"] == "merge")["branch_labels"] = {"yes": "x"}
        self.assertIn("merge: branch_labels는 판단 단계에만 둔다", bundle.flow_problems(flow))


class ScreenText(unittest.TestCase):
    def test_screen_text_has_no_decision_numbers(self):
        """화면 패널 문구에는 결정 번호·두레이 번호·'칸'을 넣지 않는다(결정 번호는 refs)."""
        for step in FLOW["steps"]:
            texts = [step["name"], step["summary"], step.get("note", ""), (step.get("exclusion") or {}).get("name", "")] + [check["name"] for check in step.get("checks", [])] + step.get("method", []) + step.get("handoff", [])
            for text in texts:
                self.assertNotRegex(text, r"D\d{3}|#\d|칸", step["id"])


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



class BrandGroups(unittest.TestCase):
    PREFIX = {"retailers": ["MOMOSHOP"], "pattern": "^【?\\s*([A-Z]+)"}

    def test_brand_group_reads_lg_like_the_dashboard(self):
        cases = {"LG": "lg", " lg ": "lg", "LG ELECTRONICS": "lg", "LGE": "lg", "LG-Electronics": "lg", "LGENIUS": "competitor",
                 "SAMSUNG": "competitor", "GENERICO": "competitor", "": "unknown", "  ": "unknown", None: "unknown"}
        for brand, group in cases.items():
            self.assertEqual(bundle.brand_group(brand), group, brand)

    def test_osm_brand_uses_leading_word_for_prefix_retailers(self):
        self.assertEqual(bundle.osm_brand_group("【LG 樂金】", "MOMOSHOP", self.PREFIX), "lg")
        self.assertEqual(bundle.osm_brand_group("【LG 樂金】", "OTTO", self.PREFIX), "competitor")
        self.assertEqual(bundle.osm_brand_group("SANLUX 台灣三洋", "MOMOSHOP", self.PREFIX), "competitor")

    def test_checks_by_brand_add_up(self):
        def branded(brand, **fields):
            return {**row(**fields), "브랜드": brand, "제외단계": "①브랜드" if fields.get("excluded_at") == "d_brand" else "④중복"}
        rows = [branded("LG"), branded("LG", excluded_at="d_duplicate"), branded("SAMSUNG", excluded_at="d_brand"),
                branded("", excluded_at="d_brand"), branded("Bosch", kept_by="d_ey_exception", check="true")]
        checks = bundle.make_checks(FLOW, rows, "x")
        by = checks["by_brand"]
        self.assertEqual({group: by[group]["rows"] for group in bundle.BRAND_GROUPS}, {"lg": 2, "competitor": 2, "unknown": 1})
        self.assertEqual((by["lg"]["included"], by["lg"]["excluded_by_step"]["d_duplicate"]), (1, 1))
        self.assertEqual((by["competitor"]["excluded_by_step"]["d_brand"], by["competitor"]["kept_by_step"]["d_ey_exception"], by["competitor"]["check_needed"]), (1, 1, 1))
        for key in ("rows", "included", "excluded", "check_needed"):
            self.assertEqual(sum(by[group][key] for group in bundle.BRAND_GROUPS), checks[key]["all"], key)

    def test_osm_brand_counts_must_add_up_and_match_rows(self):
        counts = {"query_rows": 10, "same_url_excluded": 5, "home_excluded": 1, "candidate_rows": 4}
        by_brand = {"lg": {"query_rows": 4, "same_url_excluded": 2, "home_excluded": 0, "candidate_rows": 2},
                    "competitor": {"query_rows": 6, "same_url_excluded": 3, "home_excluded": 1, "candidate_rows": 2},
                    "unknown": {"query_rows": 0, "same_url_excluded": 0, "home_excluded": 0, "candidate_rows": 0}}
        rows = [{"flow": "osm", "OSM브랜드": brand, "리테일러": retailer} for brand, retailer in
                (("LG", "OTTO"), ("【LG 樂金】", "MOMOSHOP"), ("SAMSUNG", "OTTO"), ("HAIER", "OTTO"))] + [{"flow": "search", "OSM브랜드": "", "리테일러": "X"}]
        self.assertEqual(bundle.osm_brand_problems({"counts": counts}, rows, self.PREFIX), [])  # 이전 묶음: 나눔 없음
        self.assertEqual(bundle.osm_brand_problems({"counts": counts, "counts_by_brand": by_brand}, rows, self.PREFIX), [])
        by_brand["lg"]["candidate_rows"], by_brand["lg"]["home_excluded"] = 3, -1
        problems = bundle.osm_brand_problems({"counts": counts, "counts_by_brand": by_brand}, rows, self.PREFIX)
        self.assertIn("osm.json counts_by_brand lg candidate_rows 3 != rows.csv OSM 행 2(OSM브랜드)", problems)
        self.assertIn("osm.json counts_by_brand candidate_rows: 구분을 더한 값이 counts와 다름", problems)


if __name__ == "__main__":
    unittest.main()
