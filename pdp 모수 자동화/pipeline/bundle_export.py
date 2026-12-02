"""묶음 내보내기: 판정 코드가 단계 열을 남긴 내부판 + 회차 설정 + OSM 기준일 보고로 PDP 모수 묶음 7개 파일을 로컬 폴더에 만든다.

끝에 bundle/bundle.py check와 같은 검사를 하고, 문제가 있으면 올리지 않고 실패(1)로 끝난다. 통과하면 GCS 묶음 위치
(bundle_upload.py, gs://…/pdp-candidate-bundles/{월}/)에 올린다. --no-upload면 만들기만 한다. 유료 호출은 없다.
사용: python pipeline/run.py bundle --month YYYY-MM --share-version v2 [--out <폴더>(기본 runs/{월}/bundle/)] [--internal <내부판 CSV>] [--share-file <공유본 이름>] [--no-upload]
"""
import csv
import hashlib
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import bundle_upload
import flow_steps
import manual_fix
from bundle import rules_export
from bundle.bundle import ROW_EXTRA_COLUMNS, check_bundle, make_checks, sha256_file
from common import REPO_ROOT, ConfigError, RunPaths, get_logger, load_output_spec, new_parser, read_csv
from s6_share import latest_internal

PIPELINE_DIR = Path(__file__).resolve().parent
FLOW_IDS = {"OSM": "osm", "검색": "search"}
JSON_NAMES = ("flow.json", "rules.json", "osm.json", "checks.json")
GENERATED_BY = "pipeline/run.py bundle(bundle_export.py)"


def bundle_rows(rows, columns):
    """내부판 행 → rows.csv 행(내부판 열 + flow, 판정 코드가 남긴 단계 열). 단계 열이 없는 내부판이면 멈춘다."""
    missing = [name for name in flow_steps.STEP_COLUMNS if name not in columns]
    if missing:
        raise ConfigError(f"내부판에 판정 코드가 남기는 단계 열이 없습니다: {missing}. S2부터 다시 판정한 내부판이어야 합니다")
    out = []
    for row in rows:
        if row["흐름"] not in FLOW_IDS:
            raise ConfigError(f"행 {row['행번호']}: 흐름 값 {row['흐름']!r}")
        out.append({**row, "flow": FLOW_IDS[row["흐름"]]})
    return out


def git(*args):
    return subprocess.run(["git", "-c", "core.quotepath=false", "-C", str(REPO_ROOT), *args], check=True, capture_output=True, text=True).stdout.strip()


def code_fingerprint():
    """판정 코드 파일(pipeline/ 아래 .py, tests·bundle 제외)의 지금 내용 sha256."""
    out = {}
    for path in sorted(PIPELINE_DIR.rglob("*.py")):
        relative = path.relative_to(PIPELINE_DIR).as_posix()
        if relative.startswith(("tests/", "bundle/")) or "__pycache__" in relative:
            continue
        out[relative] = hashlib.sha256(path.read_bytes()).hexdigest()
    return out


def config_fingerprint(run):
    return {path.name: sha256_file(path) for path in sorted(run.sub("config").glob("*.json"))}


def write_csv(path, columns, rows):
    """묶음 CSV: BOM 없는 UTF-8(bundle.read_rows와 같게)."""
    with open(path, "w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, columns, extrasaction="raise")
        writer.writeheader()
        writer.writerows(rows)


def write_json(path, data):
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def bundle_dir(run):
    """묶음을 만드는 로컬 작업 폴더: 회차 폴더의 bundle/(runs/{월}/bundle/, Git 제외). lg-pipeline에는 GCS로 전달한다."""
    return run.directory / "bundle"


def export(run, out, internal, share_version, share_file=None, logger=None):
    """묶음을 out 폴더에 쓰고 검사 문제 목록을 돌려준다(빈 목록이면 통과)."""
    spec = load_output_spec(run)
    columns, rows = read_csv(internal)
    if tuple(columns[:len(spec.internal_columns)]) != spec.internal_columns:
        raise ConfigError("내부판 앞 열이 output.json internal_columns와 다릅니다")
    converted = bundle_rows(rows, columns)
    flow = flow_steps.load_flow()
    head = git("rev-parse", "--short", "HEAD")
    tracked = [str(path) for path in (PIPELINE_DIR, run.sub("config")) if path.resolve().is_relative_to(REPO_ROOT.resolve())]
    dirty = git("status", "--porcelain", "--", *tracked)
    if dirty and logger:
        logger.warning("판정 코드·설정에 커밋하지 않은 수정이 있습니다. manifest의 analysis_commit(%s)과 code_fingerprint가 맞지 않을 수 있습니다", head)
    candidates = run.sub("candidates")
    rules, osm, terms = rules_export.build(run.sub("config"), month=run.month, analysis_commit=head, osm_report=candidates / "osm_date_report.md",
                                           osm_sql=candidates / "osm_query.sql", manual_corrections=manual_fix.summary(manual_fix.load(run, flow)))
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    write_csv(out / "rows.csv", list(spec.internal_columns) + ROW_EXTRA_COLUMNS, [{name: row[name] for name in list(spec.internal_columns) + ROW_EXTRA_COLUMNS} for row in converted])
    write_csv(out / "terms.csv", rules_export.TERM_COLUMNS, terms)
    write_json(out / "flow.json", flow)
    write_json(out / "rules.json", rules)
    write_json(out / "osm.json", osm)
    write_json(out / "checks.json", make_checks(flow, converted, sha256_file(out / "rows.csv")))
    files = {name: {"sha256": sha256_file(out / name)} for name in (*JSON_NAMES, "rows.csv", "terms.csv")}
    files["rows.csv"]["rows"], files["terms.csv"]["rows"] = len(converted), len(terms)
    manifest = {
        "schema_version": 1, "month": run.month, "share_version": share_version,
        **({"share_file": share_file} if share_file else {}),
        "source_rows_file": {"name": Path(internal).name, "sha256": sha256_file(internal), "rows": len(rows)},
        "analysis_commit": head, "code_fingerprint": code_fingerprint(), "config_fingerprint": config_fingerprint(run),
        "row_columns_source": {name: "judge" for name in flow_steps.STEP_COLUMNS},
        "files": files, "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "generated_by": GENERATED_BY + (" (커밋하지 않은 수정 있음)" if dirty else ""),
    }
    write_json(out / "manifest.json", manifest)
    return check_bundle(out)


def main(argv):
    parser = new_parser("묶음 내보내기: 내부판 + 설정 + OSM 기준일 보고 → 묶음 7개 파일을 만들고 GCS에 올린다")
    parser.add_argument("--out", help="묶음을 쓸 폴더(기본: runs/{월}/bundle/)")
    parser.add_argument("--share-version", required=True, help="이 묶음이 맞는 공유본 판(예: v2)")
    parser.add_argument("--share-file", help="공유본 파일 이름(manifest 기록용)")
    parser.add_argument("--internal", help="내부판 CSV(기본: 회차 final 폴더의 내부판 하나)")
    parser.add_argument("--no-upload", action="store_true", help="만들고 검사만 하고 GCS에 올리지 않는다")
    args = parser.parse_args(argv)
    run = RunPaths(args.month)
    logger = get_logger(run.create(), "bundle")
    internal = Path(args.internal) if args.internal else latest_internal(run.sub("final"))
    out = Path(args.out) if args.out else bundle_dir(run)
    problems = export(run, out, internal, args.share_version, args.share_file, logger)
    for problem in problems:
        logger.error("묶음 검사 문제: %s", problem)
    rows = json.loads((out / "checks.json").read_text(encoding="utf-8"))
    logger.info("묶음 %s: 행 %d(포함 %d, 제외 %d), 검사 %s", out, rows["rows"]["all"], rows["included"]["all"], rows["excluded"]["all"],
                "통과" if not problems else f"문제 {len(problems)}건")
    if problems:
        logger.error("검사 문제가 있어 GCS에 올리지 않습니다")
        return 1
    if args.no_upload:
        logger.info("--no-upload: GCS에 올리지 않았습니다")
        return 0
    try:
        done = bundle_upload.upload(out, run.month, logger=logger)
    except bundle_upload.UploadError as error:
        logger.error("%s", error)
        return 1
    logger.info("묶음 %s: %d개 파일을 GCS에 올렸습니다(manifest 마지막)", run.month, len(done))
    return 0

