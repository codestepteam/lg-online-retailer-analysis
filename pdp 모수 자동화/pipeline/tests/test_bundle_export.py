"""묶음 내보내기(bundle_export.py): 내부판 + 설정 + OSM 기준일 보고 → 7개 파일, 끝에 bundle.py check."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import bundle_export
import common
import flow_steps

RUN = common.RunPaths("2026-11")


def drop_seller_fix(run):
    path = run.sub("config") / "manual_fixes.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["corrections"] = [item for item in data["corrections"] if item["id"] != "M5"]
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
SPEC = common.load_output_spec(RUN)


def internal(number, flow, **fields):
    return {**{name: "" for name in SPEC.internal_columns + flow_steps.STEP_COLUMNS}, "행번호": number, "흐름": flow, "판정": "남김", "check_needed": "false", **fields}


class Export(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.run_paths = common.RunPaths("2026-11", self.folder / "runs").create()
        shutil.copytree(RUN.sub("config"), self.run_paths.sub("config"), dirs_exist_ok=True)
        drop_seller_fix(self.run_paths)  # 11월 M5(판매자 보정)는 2026-12-08 흐름에 맞지 않는다
        for name in ("osm_date_report.md", "osm_query.sql"):
            shutil.copy(RUN.sub("candidates") / name, self.run_paths.sub("candidates") / name)

    def write(self, rows, columns=SPEC.internal_columns + flow_steps.STEP_COLUMNS):
        path = self.run_paths.sub("final") / "전체판정_내부_2행_20261202.csv"
        common.write_csv(path, list(columns), rows)
        return path

    def test_writes_seven_files_and_checks_them(self):
        path = self.write([internal("1", "OSM", 판정="제외", 제외단계="①브랜드", 제외사유="대상 브랜드 아님(X)", excluded_at="d_brand", reason_group="대상 브랜드 아님({brand})"),
                           internal("2", "검색", 판정="확인 필요", check_needed="true", kept_by="d_bundle_category")])
        out = self.folder / "bundle"
        problems = bundle_export.export(self.run_paths, out, path, "v2")
        self.assertEqual(sorted(item.name for item in out.iterdir()), ["checks.json", "flow.json", "manifest.json", "osm.json", "rows.csv", "rules.json", "terms.csv"])
        # 두 행만 넣었으니 OSM 후보 수(17,900)와 다른 것 말고는 문제가 없어야 한다
        self.assertEqual(problems, ["osm.json candidate_rows 17900 != rows.csv OSM 행 1"])
        manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(set(manifest["row_columns_source"].values()), {"judge"})
        self.assertEqual(manifest["source_rows_file"]["rows"], 2)
        checks = json.loads((out / "checks.json").read_text(encoding="utf-8"))
        self.assertEqual((checks["excluded_by_step"]["d_brand"]["osm"], checks["check_needed"]["search"], checks["kept_by_step"]["d_bundle_category"]["all"]), (1, 1, 1))
        rules = json.loads((out / "rules.json").read_text(encoding="utf-8"))
        self.assertEqual([item["id"] for item in rules["manual_corrections"]], ["M1", "M2", "M3", "M4", "M5"])

    def test_default_folder_is_month_bundle(self):
        self.assertEqual(bundle_export.bundle_dir(self.run_paths), self.folder / "runs" / "2026-11" / "bundle")

    def test_internal_without_step_columns_stops(self):
        path = self.write([{name: "" for name in SPEC.internal_columns}], SPEC.internal_columns)
        with self.assertRaisesRegex(common.ConfigError, "단계 열이 없습니다"):
            bundle_export.export(self.run_paths, self.folder / "bundle", path, "v2")


if __name__ == "__main__":
    unittest.main()
