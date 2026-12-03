"""2026-11 PDP 모수 묶음을 12/2 기준 최종 모수(D186: 공유본 v2 + Worten 81행 + 벨기에 MediaMarkt 1,825행)로 다시 만든다(D190).

D186은 셋을 합친 새 공유본 판을 만들지 않기로 했다. 그래서 이 도구는 EY 공유본이 아니라 lg-pipeline "PDP 모수 흐름" 화면용
묶음과 적재 파일만 만든다.

- 행: 지금 GCS의 v2 묶음 rows.csv(판정 코드가 단계 열을 남긴 행) 뒤에 Worten 내부판(행번호 59,726~59,806 그대로)과 벨기에 내부판을
  붙인다. 벨기에 행번호(1~1,825)는 v2와 겹치므로 Worten 다음(59,807~61,631)으로 옮기고, 제외사유의 "대표 행 N"도 같이 옮긴다.
- 단계 열: 두 내부판은 판정 코드가 단계 열을 남기기 전에 만들었다. 그래서 excluded_at·reason_group은 v2 묶음 행의 (제외단계, 사유 틀)
  가운데 제외사유가 맞는 틀(빈자리 {이름}은 아무 글자)로 고른다. 맞는 틀이 없거나 같은 길이의 다른 틀과 겹치면 멈춘다. kept_by는 판정
  코드가 메모에 쓰는 예외 문구로 찾고, check_needed는 판정 '확인 필요', corrected_by는 없음(두 파일에 손 보정 없음).
- 규칙: rules.json·terms.csv는 v2 묶음을 만든 11월 설정(search_urls.json은 커밋 5559cee 판, 나머지는 지금 판과 같음)에 벨기에 설정의
  더한 값(브랜드·키워드·판매자 규칙·검색어 8개 등)을 합쳐 다시 만들고, 11월만으로 다시 만든 값이 v2 묶음과 같은지 먼저 확인한다.
  벨기에 수집 설정(search_urls.json, 카드 상한 2000)은 합치지 않고 v2 값(1000)을 둔다. osm.json은 v2 묶음 그대로(두 추가분은 검색 흐름뿐).
- lg-pipeline 적재 파일: 공유본 세 개(v2·Worten·벨기에 xlsx)를 같은 행번호로 합친 CSV(이름이 manifest share_file)와 검색어 대조표
  (v2 search_reconcile.csv 커밋 5559cee 판 + 벨기에 search_reconcile.csv, 벨기에 리테일러 표기는 행과 같은 MEDIAMARKT로).

외부 호출·GCS 쓰기 없음. 사용(pipeline 폴더에서):
  python bundle/tools/combine_2026_11.py --base <지금 GCS 11월 묶음 폴더> --out <새 묶음 폴더> --lgp-out <적재 파일 폴더>
"""
import argparse
import copy
import csv

import json
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # pipeline 폴더
import openpyxl  # noqa: E402

from bundle import rules_export  # noqa: E402
from bundle.bundle import LIST_SEPARATOR, ROW_EXTRA_COLUMNS, check_bundle, make_checks, read_rows, sha256_file  # noqa: E402
from common import REPO_ROOT  # noqa: E402

MONTH = "2026-11"
AUTO = REPO_ROOT / "pdp 모수 자동화"
NOV, BE = AUTO / "runs/2026-11", AUTO / "runs_belgium/2026-11"
V2_CONFIG_COMMIT = "5559cee"  # v2 묶음 config_fingerprint의 search_urls.json, v2 검색어 대조표
WORTEN = {"internal": NOV / "worten_haeun/내부판_Worten_하은님추가요청_81행_20261201.csv",
          "share": NOV / "final/PDP모수_공유용_Worten_하은님추가요청_10월포함_11월누락_81행_20261201.xlsx"}
BELGIUM = {"internal": BE / "final/전체판정_내부_1825행_20261130.csv",
           "share": BE / "final/PDP모수_공유용_v1_벨기에MediaMarkt검색어추가_1개국_1개리테일러_전체판정_1825행_20261130.xlsx",
           "terms": BE / "candidates/search_reconcile.csv", "config": BE / "config"}
V2_SHARE = NOV / "final/PDP모수_공유용_v2_CairoSales추가_EY답변반영_25개국_35개리테일러_전체판정_59725행_20261125.xlsx"
NOV_TERMS = "pdp 모수 자동화/runs/2026-11/candidates/search_reconcile.csv"
REPRESENTATIVE = re.compile(r"대표 행 (\d+)")
KEPT_MARKERS = [  # 판정 코드가 예외로 남길 때 메모에 쓰는 문구(옛 derive_v2_bundle.py와 같음)
    ("d_bundle_category", lambda memo: "묶음 상품(" in memo and "함께 판매" in memo),
    ("d_bundle_part", lambda memo: "묶음 상품(부품 단어" in memo),
    ("d_ey_exception", lambda memo: "EY 검토 기준 포함:" in memo),
]


class CombineError(Exception):
    pass


def git_show(commit, path):
    return subprocess.run(["git", "-C", str(REPO_ROOT), "show", f"{commit}:{path}"], check=True, capture_output=True).stdout


def read_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        return list(reader.fieldnames), list(reader)


def read_xlsx(path):
    sheet = openpyxl.load_workbook(path, read_only=True, data_only=True).worksheets[0]
    values = [["" if v is None else str(v) for v in row] for row in sheet.iter_rows(values_only=True)]
    header = values[0]
    return header, [dict(zip(header, row)) for row in values[1:] if any(v.strip() for v in row)]


def write_csv(path, columns, rows, bom=False):
    with open(path, "w", encoding="utf-8-sig" if bom else "utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, columns, extrasaction="raise")
        writer.writeheader()
        writer.writerows(rows)


def write_json(path, data):
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def renumber(row, offset, number_key="행번호"):
    """행번호와 제외사유의 대표 행 번호를 offset만큼 옮긴 사본."""
    if not offset:
        return dict(row)
    out = dict(row)
    out[number_key] = str(int(row[number_key]) + offset)
    out["제외사유"] = REPRESENTATIVE.sub(lambda m: f"대표 행 {int(m.group(1)) + offset}", row["제외사유"])
    return out


def templates(base_rows):
    """v2 묶음 행의 (제외단계, excluded_at, reason_group) 틀과 그 정규식."""
    found = {(r["제외단계"], r["excluded_at"], r["reason_group"]) for r in base_rows if r["excluded_at"]}
    out = []
    for stage, step, group in found:
        parts = re.split(r"(\{[a-z_]+\})", group)
        pattern = re.compile("^" + "".join("(.*?)" if re.fullmatch(r"\{[a-z_]+\}", p) else re.escape(p) for p in parts) + "$", re.S)
        out.append((stage, step, group, pattern, len(re.sub(r"\{[a-z_]+\}", "", group))))
    return out


def step_of(row, tpl):
    reason = row["제외사유"].strip()
    hits = sorted((t for t in tpl if t[0] == row["제외단계"] and t[3].match(reason)), key=lambda t: -t[4])
    if not hits:
        raise CombineError(f"행 {row['행번호']}: 맞는 사유 틀이 없음 {row['제외단계']} {reason}")
    if len(hits) > 1 and hits[1][4] == hits[0][4] and hits[1][1:3] != hits[0][1:3]:
        raise CombineError(f"행 {row['행번호']}: 사유 틀이 둘 이상 {hits[0][2]} / {hits[1][2]}")
    return hits[0][1], hits[0][2]


def added_rows(path, offset, tpl, columns):
    cols, rows = read_csv(path)
    if cols != columns[:len(cols)] or len(cols) + len(ROW_EXTRA_COLUMNS) != len(columns):
        raise CombineError(f"{path.name}: 내부판 열이 v2 묶음과 다름")
    out = []
    for row in rows:
        row = renumber(row, offset)
        step, group = step_of(row, tpl) if row["판정"] == "제외" else ("", "")
        kept = [name for name, test in KEPT_MARKERS if test(row["메모"])]
        out.append({**row, "flow": {"OSM": "osm", "검색": "search"}[row["흐름"]], "excluded_at": step, "reason_group": group,
                    "kept_by": LIST_SEPARATOR.join(kept), "check_needed": "true" if row["판정"] == "확인 필요" else "false", "corrected_by": ""})
    return out


def merge(base, extra, path=""):
    """벨기에 설정의 더한 값을 11월 설정에 합친다. 같은 키의 다른 값은 목록이면 없는 항목만 더하고, 그 밖은 멈춘다."""
    if isinstance(base, dict) and isinstance(extra, dict):
        out = dict(base)
        for key, value in extra.items():
            out[key] = merge(base[key], value, f"{path}/{key}") if key in base else value
        return out
    if isinstance(base, list) and isinstance(extra, list):
        return base + [item for item in extra if item not in base]
    if base != extra and not path.endswith("/_source") and "/_" not in path:
        raise CombineError(f"설정 값이 다름: {path} {base!r} → {extra!r}")
    return base


def merged_config(folder, with_belgium):
    """11월 설정(v2 묶음 판) 폴더를 만들고, with_belgium이면 벨기에 설정을 합친다(targets는 더하기, output은 11월 그대로)."""
    folder.mkdir(parents=True, exist_ok=True)
    for path in sorted((NOV / "config").glob("*.json")):
        data = path.read_bytes()
        if path.name == "search_urls.json":
            data = git_show(V2_CONFIG_COMMIT, f"pdp 모수 자동화/runs/2026-11/config/{path.name}")
        if with_belgium and (BELGIUM["config"] / path.name).exists() and path.name not in ("output.json", "search_urls.json"):
            nov, be = json.loads(data), json.loads((BELGIUM["config"] / path.name).read_text(encoding="utf-8"))
            data = json.dumps(merge(nov, be, path.stem), ensure_ascii=False, indent=2).encode("utf-8")
        (folder / path.name).write_bytes(data)
    return folder


def without_source(rules):
    return {k: v for k, v in rules.items() if k != "source"}


def build_rules(base_rules, analysis_commit, folder):
    corrections = base_rules["manual_corrections"]
    candidates = NOV / "candidates"
    kwargs = dict(month=MONTH, analysis_commit=analysis_commit, osm_report=candidates / "osm_date_report.md",
                  osm_sql=candidates / "osm_query.sql", manual_corrections=corrections)
    nov_rules, _, nov_terms = rules_export.build(merged_config(folder / "nov", False), **kwargs)
    if without_source(nov_rules) != without_source(base_rules):
        raise CombineError("11월 설정만으로 다시 만든 rules.json이 v2 묶음과 다름")
    rules, _, terms = rules_export.build(merged_config(folder / "all", True), **kwargs)
    return nov_terms, rules, terms


def leaves(value, path=""):
    if isinstance(value, dict):
        for key, item in value.items():
            yield from leaves(item, f"{path}/{key}")
    elif isinstance(value, list):
        for i, item in enumerate(value):
            yield from leaves(item, f"{path}[{i}]")
    else:
        yield path, value


def share_file(base_share, out_dir, number_of_rows):
    """공유본 세 개를 같은 행번호로 합친 CSV(lg-pipeline import-pdp-candidates 입력)."""
    name = f"PDP모수_11월최종_v2+Worten81행+벨기에1825행_합본_{number_of_rows}행_20261202기준.csv"
    header, v2 = read_xlsx(V2_SHARE)
    rows = list(v2)
    if base_share != V2_SHARE.name:
        raise CombineError(f"v2 묶음 share_file {base_share} != {V2_SHARE.name}")
    for source, offset in ((WORTEN["share"], 0), (BELGIUM["share"], len(v2) + 81)):
        h, extra = read_xlsx(source)
        if h != header:
            raise CombineError(f"{source.name}: 공유본 열이 v2와 다름")
        rows += [renumber(r, offset) for r in extra]
    write_csv(out_dir / name, header, rows, bom=True)
    return name, rows


def _bytes_path(data):
    handle = tempfile.NamedTemporaryFile("wb", suffix=".csv", delete=False)
    handle.write(data)
    handle.close()
    return handle.name


def reconcile_file(out_dir):
    nov_cols, nov = read_csv(_bytes_path(git_show(V2_CONFIG_COMMIT, NOV_TERMS)))
    be_cols, be = read_csv(BELGIUM["terms"])
    columns = nov_cols + [c for c in be_cols if c not in nov_cols]
    for row in be:
        if row["리테일러"] != "Mediamarkt" or row["국가"] != "Belgium":
            raise CombineError(f"벨기에 대조표 행: {row['국가']} {row['리테일러']}")
        row["리테일러"] = "MEDIAMARKT"  # 공유본 행의 리테일러 표기와 맞춘다
    keys = {(r["리테일러"], r["엑셀행번호"]) for r in nov}
    if any((r["리테일러"], r["엑셀행번호"]) in keys for r in be):
        raise CombineError("벨기에 검색어 엑셀행번호가 11월 대조표와 겹침")
    name = "search_reconcile_11월최종_v2+벨기에.csv"
    write_csv(out_dir / name, columns, [{c: r.get(c, "") for c in columns} for r in nov + be], bom=True)
    return name


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", required=True, help="지금 GCS 11월 묶음(v2)을 받은 폴더")
    parser.add_argument("--out", required=True, help="새 묶음 폴더")
    parser.add_argument("--lgp-out", required=True, help="lg-pipeline 적재 파일(합본 공유본 CSV·검색어 대조표) 폴더")
    args = parser.parse_args(argv)
    base, out, lgp = Path(args.base), Path(args.out), Path(args.lgp_out)
    out.mkdir(parents=True, exist_ok=True)
    lgp.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((base / "manifest.json").read_text(encoding="utf-8"))
    columns, base_rows = read_rows(base / "rows.csv")
    if len(base_rows) != 59725 or manifest["share_version"] != "v2":
        raise CombineError("--base가 11월 v2 묶음(59,725행)이 아님")
    tpl = templates(base_rows)
    worten = added_rows(WORTEN["internal"], 0, tpl, columns)
    belgium = added_rows(BELGIUM["internal"], len(base_rows) + len(worten), tpl, columns)
    if [r["행번호"] for r in worten] != [str(n) for n in range(59726, 59807)]:
        raise CombineError("Worten 행번호가 59,726~59,806이 아님")
    rows = base_rows + worten + belgium
    head = subprocess.run(["git", "-C", str(REPO_ROOT), "rev-parse", "--short", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
    base_rules = json.loads((base / "rules.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as tmp:
        _, rules, terms = build_rules(base_rules, head, Path(tmp))
    before = dict(leaves(without_source(base_rules)))
    changed = [p for p, v in leaves(without_source(rules)) if p in before and before[p] != v and not re.search(r"\[\d+\]", p) and p != "/search/term_count"]  # 검색어 수는 벨기에 8개만큼 는다
    if changed:
        raise CombineError(f"벨기에를 합치며 11월 규칙 값이 바뀜: {changed[:5]}")
    name, share_rows = share_file(manifest["share_file"], lgp, len(rows))
    if [r["행번호"] for r in share_rows] != [r["행번호"] for r in rows] or any(a["URL"] != b["확인 요청 URL"] for a, b in zip(rows, share_rows)):
        raise CombineError("합본 공유본과 묶음 행의 행번호·URL이 다름")
    terms_name = reconcile_file(lgp)
    write_csv(out / "rows.csv", columns, rows)
    write_csv(out / "terms.csv", rules_export.TERM_COLUMNS, terms)
    for name_ in ("flow.json", "osm.json"):
        (out / name_).write_bytes((base / name_).read_bytes())
    write_json(out / "rules.json", rules)
    flow = json.loads((base / "flow.json").read_text(encoding="utf-8"))
    write_json(out / "checks.json", make_checks(flow, rows, sha256_file(out / "rows.csv")))
    files = {n: {"sha256": sha256_file(out / n)} for n in ("flow.json", "rules.json", "osm.json", "checks.json", "rows.csv", "terms.csv")}
    files["rows.csv"]["rows"], files["terms.csv"]["rows"] = len(rows), len(terms)
    new = copy.deepcopy(manifest)
    new.update({
        "share_file": name, "analysis_commit": head,
        "source_rows_file": {"name": name, "sha256": sha256_file(lgp / name), "rows": len(rows)},
        "files": files, "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "generated_by": ("bundle/tools/combine_2026_11.py(D190): 12/2 기준 최종 모수 = 공유본 v2 묶음 59,725행(" + manifest["generated_by"]
                         + ") + Worten 81행 + 벨기에 MediaMarkt 1,825행(행번호 59,807~61,631로 옮김, D186). 추가 행의 단계 열은 v2 묶음 사유 틀로 정함"),
    })
    write_json(out / "manifest.json", new)
    problems = check_bundle(out)
    checks = json.loads((out / "checks.json").read_text(encoding="utf-8"))
    print(json.dumps({"rows": len(rows), "included": checks["included"]["all"], "by_brand_included": {g: v["included"] for g, v in checks.get("by_brand", {}).items()},
                      "terms": len(terms), "share_csv": name, "reconcile_csv": terms_name, "problems": problems}, ensure_ascii=False, indent=1))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
