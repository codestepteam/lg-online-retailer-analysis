"""묶음 올리기: 검사를 통과한 PDP 모수 묶음 7개 파일을 GCS {위치}/{YYYY-MM}/에 원래 이름으로 올린다(2026-12-02 D188).

같은 달을 다시 올리면 같은 이름을 덮어쓴다. manifest.json은 맨 마지막에 올린다(lg-pipeline이 manifest의 파일별 sha256으로
나머지를 확인하므로, 중간에 끊기면 예전 manifest가 남아 불일치로 드러난다). 올린 객체는 다시 읽어 로컬 sha256과 대조하고,
다르면 실패한다(데이터 파일이 다르면 manifest를 올리지 않는다).

인증(google-cloud-storage): GOOGLE_APPLICATION_CREDENTIALS(키 파일 경로)나 ADC를 쓰고, 그것이 없으면 lg-pipeline처럼
GOOGLE_CREDENTIALS_JSON(서비스 계정 키 JSON 문자열)을 쓴다.
사용: python pipeline/run.py bundle-upload --month YYYY-MM --dir <묶음 폴더>  (run.py bundle은 만든 뒤 이 함수로 올린다)
"""
import argparse
import hashlib
import json
import os
from pathlib import Path

from bundle.bundle import check_bundle, sha256_file
from common import RunPaths, get_logger

# 묶음 위치(lg-pipeline과 약속한 곳). 테스트·시험용으로만 환경 변수로 바꾼다.
DEFAULT_LOCATION = "gs://lg-content-capture-20260909-assets/pipeline/pdp-candidate-bundles"
LOCATION_ENV = "PDP_BUNDLE_GCS_LOCATION"
DATA_FILES = ("flow.json", "rules.json", "osm.json", "checks.json", "rows.csv", "terms.csv")
MANIFEST = "manifest.json"
AUTH_HINT = ("GCS 인증이 없습니다: GOOGLE_APPLICATION_CREDENTIALS(서비스 계정 키 파일 경로)나 GOOGLE_CREDENTIALS_JSON(키 JSON 문자열)을 "
             "설정하거나 gcloud auth application-default login을 하세요")


class UploadError(Exception):
    pass


def location(month, base=None):
    """(버킷, 접두 경로) — 접두 경로는 '…/{month}/'로 끝난다."""
    base = (base or os.environ.get(LOCATION_ENV) or DEFAULT_LOCATION).rstrip("/")
    if not base.startswith("gs://") or "/" not in base[5:]:
        raise UploadError(f"묶음 위치는 gs://버킷/경로 형식이어야 합니다: {base}")
    bucket, prefix = base[5:].split("/", 1)
    return bucket, f"{prefix}/{month}/"


def make_client():
    """google-cloud-storage 클라이언트. 키 값은 어디에도 출력하지 않는다."""
    from google.auth.exceptions import DefaultCredentialsError
    from google.cloud import storage

    text = (os.environ.get("GOOGLE_CREDENTIALS_JSON") or "").strip()
    if text and not os.environ.get("GOOGLE_APPLICATION_CREDENTIALS"):
        from google.oauth2 import service_account
        try:
            info = json.loads(text)
        except ValueError:
            raise UploadError("GOOGLE_CREDENTIALS_JSON이 JSON이 아닙니다") from None
        if not isinstance(info, dict) or info.get("type") != "service_account":
            raise UploadError("GOOGLE_CREDENTIALS_JSON은 서비스 계정 키여야 합니다")
        return storage.Client(project=info.get("project_id"), credentials=service_account.Credentials.from_service_account_info(info))
    try:
        return storage.Client()
    except DefaultCredentialsError:
        raise UploadError(AUTH_HINT) from None


def content_type(name):
    return "application/json; charset=utf-8" if name.endswith(".json") else "text/csv; charset=utf-8"


def verify_local(bundle_dir, month):
    """올리기 전 검사: 7개 파일, bundle.py 검사 통과, manifest 달 == month. 실패하면 UploadError."""
    bundle_dir = Path(bundle_dir)
    missing = [name for name in (*DATA_FILES, MANIFEST) if not (bundle_dir / name).is_file()]
    if missing:
        raise UploadError(f"묶음 파일이 없습니다: {missing} ({bundle_dir})")
    manifest = json.loads((bundle_dir / MANIFEST).read_text(encoding="utf-8"))
    if manifest.get("month") != month:
        raise UploadError(f"manifest 달 {manifest.get('month')!r}이 --month {month}와 다릅니다")
    if set(manifest.get("files", {})) != set(DATA_FILES):
        raise UploadError(f"manifest files가 묶음 6개 파일과 다릅니다: {sorted(manifest.get('files', {}))}")
    problems = check_bundle(bundle_dir)
    if problems:
        raise UploadError(f"묶음 검사 문제 {len(problems)}건으로 올리지 않습니다: " + "; ".join(problems[:5]))
    return manifest


def remote_sha256(blob):
    digest = hashlib.sha256()
    digest.update(blob.download_as_bytes())
    return digest.hexdigest()


def upload(bundle_dir, month, client=None, base=None, logger=None):
    """검사를 통과한 묶음을 올리고 [{name, uri, size, sha256}]를 돌려준다. manifest는 마지막. 실패하면 UploadError."""
    bundle_dir = Path(bundle_dir)
    verify_local(bundle_dir, month)
    bucket_name, prefix = location(month, base)
    bucket = (client or make_client()).bucket(bucket_name)
    done = []
    for name in (*DATA_FILES, MANIFEST):
        path = bundle_dir / name
        local = sha256_file(path)
        blob = bucket.blob(prefix + name)
        blob.upload_from_filename(str(path), content_type=content_type(name))
        remote = remote_sha256(bucket.blob(prefix + name))
        uri = f"gs://{bucket_name}/{prefix}{name}"
        if remote != local:
            raise UploadError(f"올린 객체 sha256이 로컬과 다릅니다: {uri} ({remote} != {local})"
                              + ("" if name == MANIFEST else ". manifest.json은 올리지 않았습니다"))
        done.append({"name": name, "uri": uri, "size": path.stat().st_size, "sha256": local})
        if logger:
            logger.info("올림 %s (%d바이트, sha256 일치)", uri, path.stat().st_size)
    return done


def main(argv):
    parser = argparse.ArgumentParser(description="이미 만든 묶음 폴더를 검사하고 GCS 묶음 위치에 올린다")
    parser.add_argument("--month", required=True, help="회차 YYYY-MM(manifest month와 같아야 한다)")
    parser.add_argument("--dir", required=True, help="묶음 폴더(7개 파일)")
    args = parser.parse_args(argv)
    logger = get_logger(RunPaths(args.month).create(), "bundle_upload")
    try:
        done = upload(args.dir, args.month, logger=logger)
    except UploadError as error:
        logger.error("%s", error)
        return 1
    logger.info("묶음 %s: %d개 파일을 올렸습니다(manifest 마지막)", args.month, len(done))
    return 0
