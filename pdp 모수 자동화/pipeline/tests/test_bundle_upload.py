"""묶음 올리기(bundle_upload.py): 가짜 GCS 클라이언트로 순서·해시 대조·검사 실패·달 불일치를 본다(실제 GCS 호출 없음)."""
import json
import shutil
import tempfile
import unittest
import unittest.mock
from pathlib import Path

import bundle_export
import bundle_upload
import common
import flow_steps
from bundle.bundle import check_bundle, sha256_file

RUN = common.RunPaths("2026-11")


def drop_seller_fix(run):
    path = run.sub("config") / "manual_fixes.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["corrections"] = [item for item in data["corrections"] if item["id"] != "M5"]
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
SPEC = common.load_output_spec(RUN)
BASE = "gs://test-bucket/pipeline/pdp-candidate-bundles"


def internal(number, flow, **fields):
    return {**{name: "" for name in SPEC.internal_columns + flow_steps.STEP_COLUMNS}, "행번호": number, "흐름": flow, "판정": "남김", "check_needed": "false", **fields}


class FakeBlob:
    def __init__(self, store, key, corrupt):
        self.store, self.key, self.corrupt = store, key, corrupt

    def upload_from_filename(self, filename, content_type=None):
        data = Path(filename).read_bytes()
        self.store.uploads.append(self.key)
        self.store.objects[self.key] = data + b"x" if self.key.endswith(self.corrupt or "\0") else data

    def download_as_bytes(self):
        return self.store.objects[self.key]


class FakeBucket:
    def __init__(self, store, name, corrupt):
        self.store, self.name, self.corrupt = store, name, corrupt

    def blob(self, path):
        return FakeBlob(self.store, f"{self.name}/{path}", self.corrupt)


class FakeClient:
    def __init__(self, corrupt=None):
        self.uploads, self.objects, self.corrupt = [], {}, corrupt

    def bucket(self, name):
        return FakeBucket(self, name, self.corrupt)


class Upload(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        run = common.RunPaths("2026-11", self.folder / "runs").create()
        shutil.copytree(RUN.sub("config"), run.sub("config"), dirs_exist_ok=True)
        drop_seller_fix(run)  # 11월 M5(판매자 보정)는 2026-12-08 흐름에 맞지 않는다
        for name in ("osm_date_report.md", "osm_query.sql"):
            shutil.copy(RUN.sub("candidates") / name, run.sub("candidates") / name)
        path = run.sub("final") / "전체판정_내부_2행_20261202.csv"
        common.write_csv(path, list(SPEC.internal_columns + flow_steps.STEP_COLUMNS),
                         [internal("1", "OSM", 판정="제외", 제외단계="①브랜드", 제외사유="대상 브랜드 아님(X)", excluded_at="d_brand", reason_group="대상 브랜드 아님({brand})"),
                          internal("2", "검색")])
        self.out = self.folder / "bundle"
        bundle_export.export(run, self.out, path, "v2")
        # 두 행만 넣은 묶음이라 OSM 숫자를 행에 맞춰 검사를 통과하게 한다
        osm = json.loads((self.out / "osm.json").read_text(encoding="utf-8"))
        counts = osm["counts"]
        counts["candidate_rows"] = 1
        counts["query_rows"] = 1 + counts["same_url_excluded"] + counts["home_excluded"]
        bundle_export.write_json(self.out / "osm.json", osm)
        manifest = json.loads((self.out / "manifest.json").read_text(encoding="utf-8"))
        manifest["files"]["osm.json"]["sha256"] = sha256_file(self.out / "osm.json")
        bundle_export.write_json(self.out / "manifest.json", manifest)
        self.assertEqual(check_bundle(self.out), [])

    def test_uploads_seven_files_manifest_last(self):
        client = FakeClient()
        done = bundle_upload.upload(self.out, "2026-11", client=client, base=BASE)
        prefix = "test-bucket/pipeline/pdp-candidate-bundles/2026-11/"
        self.assertEqual(len(client.uploads), 7)
        self.assertEqual(client.uploads[-1], prefix + "manifest.json")
        self.assertEqual(sorted(client.uploads), sorted(prefix + name for name in (*bundle_upload.DATA_FILES, "manifest.json")))
        for item in done:
            self.assertEqual(item["sha256"], sha256_file(self.out / item["name"]))
            self.assertEqual(item["uri"], "gs://" + prefix + item["name"])

    def test_location_env_override(self):
        with unittest.mock.patch.dict("os.environ", {bundle_upload.LOCATION_ENV: "gs://other/x/y/"}):
            self.assertEqual(bundle_upload.location("2026-11"), ("other", "x/y/2026-11/"))
        with unittest.mock.patch.dict("os.environ", {}, clear=True):
            self.assertEqual(bundle_upload.location("2026-11"), ("lg-content-capture-20260909-assets", "pipeline/pdp-candidate-bundles/2026-11/"))

    def test_hash_mismatch_fails_before_manifest(self):
        client = FakeClient(corrupt="rows.csv")
        with self.assertRaisesRegex(bundle_upload.UploadError, "sha256이 로컬과 다릅니다.*rows.csv"):
            bundle_upload.upload(self.out, "2026-11", client=client, base=BASE)
        self.assertFalse(any(key.endswith("manifest.json") for key in client.uploads))

    def test_manifest_hash_mismatch_fails(self):
        client = FakeClient(corrupt="manifest.json")
        with self.assertRaisesRegex(bundle_upload.UploadError, "manifest.json"):
            bundle_upload.upload(self.out, "2026-11", client=client, base=BASE)

    def test_invalid_bundle_is_not_uploaded(self):
        with open(self.out / "rows.csv", "a", encoding="utf-8") as stream:
            stream.write("\n")
        client = FakeClient()
        with self.assertRaisesRegex(bundle_upload.UploadError, "검사 문제"):
            bundle_upload.upload(self.out, "2026-11", client=client, base=BASE)
        self.assertEqual(client.uploads, [])

    def test_month_mismatch_is_refused(self):
        client = FakeClient()
        with self.assertRaisesRegex(bundle_upload.UploadError, "--month 2026-12"):
            bundle_upload.upload(self.out, "2026-12", client=client, base=BASE)
        self.assertEqual(client.uploads, [])

    def test_missing_file_is_refused(self):
        (self.out / "terms.csv").unlink()
        client = FakeClient()
        with self.assertRaisesRegex(bundle_upload.UploadError, "terms.csv"):
            bundle_upload.upload(self.out, "2026-11", client=client, base=BASE)
        self.assertEqual(client.uploads, [])


if __name__ == "__main__":
    unittest.main()
