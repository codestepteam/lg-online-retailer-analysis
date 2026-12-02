"""임시: A2 이후 삭제. 판정 코드가 excluded_at·kept_by·corrected_by를 아직 남기지 않아, 이미 만든 내부판에서 묶음을 만든다.

- excluded_at: lg-pipeline dashboard/shared/pdp-candidate-flow.ts의 classifyExclusion과 같은 규칙(제외단계 + 제외사유 앞부분)으로 단계를 고른다.
  수동 보정으로 뺀 행도 그 보정이 대신한 판단 단계에 둔다(README "수동 보정").
- kept_by: 판정 코드가 메모에 남긴 문구로 찾는다. S2 묶음 예외는 S2에서 뒤 단계로 빠진 행의 메모가 남지 않아 일부만 찾는다.
- corrected_by: 2026-11 손 보정(darty_check.py, lg-online-retailer-analysis docs/DECISIONS.md D179~D183, 06 문서 2-8a)의 행번호 목록.
- rules.json: lg-pipeline dashboard/shared/pdp-candidate-rules/2026-11.json(lg-online-retailer-analysis 커밋 5559cee 설정)을 재배치한다.

외부 호출·GCS·DB 쓰기 없음. 사용:
  python tools/derive_v2_bundle.py --internal <v2 내부판 CSV> --snapshot <규칙 스냅샷 JSON> --repo <lg-online-retailer-analysis 경로> --out <묶음 폴더>
"""
import argparse
import csv
import hashlib
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # pipeline 폴더
from bundle.bundle import LIST_SEPARATOR, ROW_EXTRA_COLUMNS, make_checks, sha256_file  # noqa: E402

FLOW_FILE = Path(__file__).resolve().parents[1] / "flow.json"
MONTH, SHARE_VERSION, ANALYSIS_COMMIT = "2026-11", "v2", "5559cee"
SHARE_FILE = "PDP모수_공유용_v2_CairoSales추가_EY답변반영_25개국_35개리테일러_전체판정_59725행_20261125.xlsx"
PIPELINE_DIR = "pdp 모수 자동화/pipeline"
FLOW_IDS = {"OSM": "osm", "검색": "search"}

# classifyExclusion(lg-pipeline)의 판매자 사유 앞부분
SELLER = re.compile(r"^(외부 판매자 \(|외부 판매자\(EY 검토|외부 판매자 상품\(본 상품 마켓플레이스|외부 판매자\(Vendu et installé par |본 상품 판매 영역: |리퍼·중고 \(|브랜드 공식점\(외부 판매자\) \()")


def excluded_at(stage, reason):
    """제외 행의 단계 id. classifyExclusion과 같고, S5 페이지 분류 ②제품군만 d_category_path로 나눈다(11월 0행)."""
    reason = (reason or "").strip()
    stage = (stage or "").strip()
    if stage == "①브랜드":
        return "d_brand"
    if stage == "②제품군":
        return "d_category_path" if reason.startswith("대상 제품군 아님(페이지 분류") else "d_category"
    if stage == "③리리부":
        if SELLER.match(reason):
            return "d_seller_excluded"
        if reason.startswith("부품(리테일러 카테고리가 액세서리"):
            return "d_accessory"
        if reason.startswith("리퍼·중고(주소 "):
            return "d_seller_known"
        return "d_keyword"
    if stage == "④페이지없음":
        return "d_page" if reason.startswith("페이지 없음(") else "d_seller_known"
    if stage == "④영구품절":
        return "d_page" if reason.startswith("영구 품절(단종) 표시") else "d_seller_known"
    if stage in ("④품절", "④판매중단"):
        return "d_soldout"
    if stage == "④중복":
        return "d_duplicate"
    raise ValueError(f"분류할 수 없는 제외 행: {stage} {reason}")


def reason_group(step, reason):
    """reasonGroup(lg-pipeline)과 같다: 행마다 다른 대표 행 번호·페이지 제목·결정 번호를 뺀 사유."""
    text = re.sub(r"\s+", " ", (reason or "").strip())
    if not text or step == "d_seller_excluded":
        return text
    if step == "d_duplicate":
        return re.sub(r"\(대표 행 \d+\)", "", re.sub(r", #\d+", "", re.sub(r", 대표 행 \d+", "", text))).strip()
    page = re.match(r"^페이지 없음\((없음\([^)]*\))", text)
    if page:
        return f"페이지 없음({page.group(1)})"
    return re.sub(r"\((?:두레이 #\d+|D\d{3})[^()]*\)$", "", text).strip()


KEPT_MARKERS = [  # (단계, 메모 문구 검사): 판정 코드가 예외로 남길 때 메모에 쓰는 문구
    ("d_bundle_category", lambda memo: "묶음 상품(" in memo and "함께 판매" in memo),
    ("d_bundle_part", lambda memo: "묶음 상품(부품 단어" in memo),
    ("d_ey_exception", lambda memo: "EY 검토 기준 포함:" in memo),
]

# 2026-11 손 보정(rules.json manual_corrections의 id). 행번호는 v2 번호(D181로 v1 번호를 이어받음). 각 행의 리테일러를 함께 검사한다.
CORRECTIONS = {
    "M1": ("2696 2701 2702 2703 2788 2789 2806 2826 2855 2999 3268 3270 3425 3658 3660 3661 3666 3668 3863 10106 10190 7248 13113", None),
    "M2": ("2697 3611", "DARTY"),
    "M3": ("45242 45483 45574 27795 44482", None),
    "M4": ("56633 56641", "Cairo Sales"),  # Passap 2행(D183). 나머지 13행은 메모로 찾는다
    "M5": ("45921 45954 47175 48921 48954", "FALABELLA"),
}
M4_MEMO = re.compile(r"실제 상품은 .+\(주소 분류 .+, 검색어 제품군 .+\), 실제 상품 기준으로 판정")
EXPECTED_CORRECTED = {"M1": 23, "M2": 2, "M3": 5, "M4": 15, "M5": 5}


def corrections(rows):
    by_number = {row["행번호"]: row for row in rows}
    found = {}
    for cid, (numbers, retailer) in CORRECTIONS.items():
        for number in numbers.split():
            row = by_number[number]
            if retailer and row["리테일러"] != retailer:
                raise ValueError(f"{cid} 행번호 {number}: 리테일러 {row['리테일러']} != {retailer}")
            found.setdefault(number, []).append(cid)
    for row in rows:
        if row["리테일러"] == "Cairo Sales" and M4_MEMO.search(row["메모"]):
            found.setdefault(row["행번호"], []).append("M4")
    counts = {cid: sum(cid in ids for ids in found.values()) for cid in CORRECTIONS}
    if counts != EXPECTED_CORRECTED:
        raise ValueError(f"손 보정 행 수가 기록과 다름: {counts} != {EXPECTED_CORRECTED}")
    return found


def bundle_rows(rows):
    fixed = corrections(rows)
    out = []
    for row in rows:
        step = excluded_at(row["제외단계"], row["제외사유"]) if row["판정"] == "제외" else ""
        kept = [name for name, test in KEPT_MARKERS if test(row["메모"])]
        out.append({**row, "flow": FLOW_IDS[row["흐름"]], "excluded_at": step, "reason_group": reason_group(step, row["제외사유"]) if step else "",
                    "kept_by": LIST_SEPARATOR.join(kept), "check_needed": "true" if row["판정"] == "확인 필요" else "false",
                    "corrected_by": LIST_SEPARATOR.join(fixed.get(row["행번호"], []))})
    return out


MANUAL_IDS = ["M1", "M2", "M3", "M4", "M5"]


def split_snapshot(snapshot):
    """lg-pipeline 규칙 스냅샷 → (rules.json, osm.json 일부, 검색어 행)."""
    rules = json.loads(json.dumps(snapshot))
    osm = rules["osm"]
    report, selection = osm.pop("report"), osm.pop("selection")
    search = rules["search"]
    terms = [{**term, "excluded": "false"} for term in search.pop("terms")] + [{**term, "excluded": "true"} for term in search.pop("excluded_terms")]
    if len(rules["manual_corrections"]) != len(MANUAL_IDS):
        raise ValueError("손 보정 항목 수가 M1~M5와 다릅니다")
    rules["manual_corrections"] = [{"id": cid, **item} for cid, item in zip(MANUAL_IDS, rules["manual_corrections"])]
    rules = {"schema_version": 1, "month": MONTH, **{key: value for key, value in rules.items() if key != "schema_version"}}
    osm_part = {"schema_version": 1, "month": MONTH, "selection": selection, "retailers": report["retailers"],
                "counts": {"query_rows": report["audit_rows"], "same_url_excluded": report["dropped_rows"], "home_excluded": report["home_rows"],
                           "candidate_rows": report["candidate_rows"]}}
    return rules, osm_part, terms


TERM_COLUMNS = ["excel_row", "country", "retailer", "category", "english", "keyword", "excluded", "ey_proposal", "source_note"]


def code_fingerprint(repo, commit):
    """판정 코드 파일(테스트 제외 .py)의 그 커밋 내용 sha256."""
    listed = subprocess.run(["git", "-c", "core.quotepath=false", "-C", str(repo), "ls-tree", "-r", "--name-only", commit, "--", PIPELINE_DIR],
                            check=True, capture_output=True, text=True).stdout.splitlines()
    out = {}
    for path in sorted(listed):
        relative = str(PurePosixPath(path).relative_to(PIPELINE_DIR))
        if not path.endswith(".py") or relative.startswith("tests/") or relative.startswith("bundle/"):
            continue
        blob = subprocess.run(["git", "-C", str(repo), "show", f"{commit}:{path}"], check=True, capture_output=True).stdout
        out[relative] = hashlib.sha256(blob).hexdigest()
    return out


def write_csv(path, columns, rows):
    with open(path, "w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, columns, extrasaction="raise")
        writer.writeheader()
        writer.writerows(rows)


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--internal", required=True)
    parser.add_argument("--snapshot", required=True)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    with open(args.internal, encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        columns, rows = list(reader.fieldnames), list(reader)
    flow = json.loads(FLOW_FILE.read_text(encoding="utf-8"))
    snapshot = json.loads(Path(args.snapshot).read_text(encoding="utf-8"))
    rules, osm, terms = split_snapshot(snapshot)
    converted = bundle_rows(rows)
    write_csv(out / "rows.csv", columns + ROW_EXTRA_COLUMNS, converted)
    write_csv(out / "terms.csv", TERM_COLUMNS, [{name: "" if term.get(name) is None else str(term.get(name, "")) for name in TERM_COLUMNS} for term in terms])
    write_json(out / "flow.json", flow)
    write_json(out / "rules.json", rules)
    write_json(out / "osm.json", osm)
    write_json(out / "checks.json", make_checks(flow, converted, sha256_file(out / "rows.csv")))
    files = {name: {"sha256": sha256_file(out / name)} for name in ("flow.json", "rules.json", "osm.json", "checks.json", "rows.csv", "terms.csv")}
    files["rows.csv"]["rows"], files["terms.csv"]["rows"] = len(converted), len(terms)
    manifest = {
        "schema_version": 1, "month": MONTH, "share_version": SHARE_VERSION, "share_file": SHARE_FILE,
        "source_rows_file": {"name": Path(args.internal).name, "sha256": sha256_file(args.internal), "rows": len(rows)},
        "analysis_commit": ANALYSIS_COMMIT, "code_fingerprint": code_fingerprint(args.repo, ANALYSIS_COMMIT),
        "config_fingerprint": {item["name"]: item["sha256"] for item in snapshot["source"]["config_files"]},
        "row_columns_source": {"excluded_at": "derived", "reason_group": "derived", "kept_by": "derived_partial", "check_needed": "judge", "corrected_by": "derived"},
        "files": files, "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "generated_by": "tools/derive_v2_bundle.py(임시)",
    }
    write_json(out / "manifest.json", manifest)
    print(f"묶음 생성: {out} 행 {len(converted)}, 검색어 {len(terms)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
