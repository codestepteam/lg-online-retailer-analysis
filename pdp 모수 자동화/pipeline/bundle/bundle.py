"""PDP 모수 묶음(bundle): 읽기, 화면 숫자 세기, 대조값(checks) 만들기, 검사.

묶음 형식은 README.md와 schema/*.schema.json. 숫자는 rows.csv에서 센다. 식(README "숫자 세는 식"):
  대상(step) = flow ∈ step.flows 이고 (excluded_at이 비었거나 seq(excluded_at) ≥ seq(step))인 행
  제외(step) = excluded_at == step.id, 통과 = 대상 − 제외
  예외로 남김(step) = kept_by에 step.id가 있는 행, 확인 필요 = check_needed가 true이고 excluded_at이 빈 행
  수동 보정(step) = corrected_by가 빈 값이 아닌 행
parent가 있는 곁가지 단계는 대상·통과를 세지 않는다(그 갈래로 들어간 행을 행 파일만으로 알 수 없다).

python bundle.py check <묶음 폴더>  : 스키마·참조·checks 대조를 모두 검사한다(jsonschema 필요).
python bundle.py mermaid [flow.json] : 단계 정의를 Mermaid flowchart 글로 출력한다(문서용).
"""
import csv
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCHEMA_DIR = HERE / "schema"
FLOWS = ("osm", "search")
ROW_EXTRA_COLUMNS = ["flow", "excluded_at", "reason_group", "kept_by", "check_needed", "corrected_by"]
LIST_SEPARATOR = ";"
# 브랜드 구분(LG·경쟁사·브랜드 미확인): 빈 값은 미확인, 대문자로 바꾼 값이 LG·LGE로 시작하고 뒤에 영문·숫자가 바로 이어지지 않으면
# LG('LG', 'LG ELECTRONICS', 'LGE'), 그 밖은 경쟁사. lg-pipeline 대시보드의 LG·경쟁사 구분(LGEVAL-016)과 같은 식이다.
BRAND_GROUPS = ("lg", "competitor", "unknown")
LG_BRAND = re.compile(r"LGE?(?![A-Z0-9])")
JSON_FILES = {"manifest.json": "manifest", "flow.json": "flow", "rules.json": "rules", "osm.json": "osm", "checks.json": "checks"}
CSV_FILES = {"rows.csv": "rows", "terms.csv": "terms"}


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def read_rows(path):
    with open(path, encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        return list(reader.fieldnames), list(reader)


def split_list(value):
    return [part for part in (value or "").split(LIST_SEPARATOR) if part]


def is_true(value):
    return value == "true"


def brand_group(brand):
    """행 브랜드 → 'lg' | 'competitor' | 'unknown'."""
    key = (brand or "").strip().upper()
    if not key:
        return "unknown"
    return "lg" if LG_BRAND.match(key) else "competitor"


def osm_brand_group(brand, retailer, prefix=None):
    """OSM 표기 브랜드 → 브랜드 구분. osm_brand_prefix 리테일러('【LG 樂金】' 등)는 S1a 쿼리 BRAND_KEY처럼 맨 앞 영문 단어로 본다."""
    key = (brand or "").strip().upper()
    prefix = prefix or {}
    if key and retailer.upper() in {name.upper() for name in prefix.get("retailers", [])}:
        found = re.match(prefix["pattern"], key)
        key = found.group(1) if found else key
    return brand_group(key)


def step_counts(flow, rows):
    """단계별 숫자. {step id: {"all"|"osm"|"search": {"in", "excluded", "passed", "kept", "check_needed", "corrected"}}}. 세지 않는 값은 넣지 않는다."""
    seq = {step["id"]: step["seq"] for step in flow["steps"]}
    out = {}
    for step in flow["steps"]:
        source, per = step["count_source"], {}
        for scope in ("all", *FLOWS):
            scoped = [row for row in rows if scope == "all" or row["flow"] == scope]
            numbers = {}
            if source == "rows" and not step.get("parent"):
                entering = [row for row in scoped if row["flow"] in step["flows"] and (not row["excluded_at"] or seq[row["excluded_at"]] >= step["seq"])]
                excluded = sum(row["excluded_at"] == step["id"] for row in entering)
                numbers = {"in": len(entering), "excluded": excluded, "passed": len(entering) - excluded}
            elif source == "kept":
                numbers = {"kept": sum(step["id"] in split_list(row["kept_by"]) for row in scoped)}
            elif source == "check_needed":
                numbers = {"check_needed": sum(is_true(row["check_needed"]) and not row["excluded_at"] for row in scoped)}
            elif source == "corrected":
                numbers = {"corrected": sum(bool(row["corrected_by"]) for row in scoped)}
            if numbers:
                per[scope] = numbers
        if per:
            out[step["id"]] = per
    return out


def osm_counts(flow, osm):
    """OSM 조회 단계(행이 LG BigQuery에만 있음)의 숫자. osm.json counts에서 가져온다."""
    counts = dict(osm["counts"])
    counts["url_excluded"] = counts["same_url_excluded"] + counts["home_excluded"]  # URL 정리 단계 = 같은 URL(쿼리) + 사이트 첫 화면(파이썬)
    out = {}
    for step in flow["steps"]:
        if step["count_source"] != "osm":
            continue
        numbers = {"in": counts[step["osm_count"]]}
        if step.get("exclusion"):
            numbers["excluded"] = counts[step["exclusion"]["osm_count"]]
            numbers["passed"] = numbers["in"] - numbers["excluded"]
        out[step["id"]] = {"all": numbers}
    return out


def make_checks(flow, rows, rows_sha256):
    """checks.json 내용. 화면 표시용이 아니라 대조용이다."""
    by_flow = lambda pick: {"all": sum(map(pick, rows)), **{name: sum(pick(row) for row in rows if row["flow"] == name) for name in FLOWS}}
    excluding = [step["id"] for step in flow["steps"] if step.get("exclusion") and step["count_source"] == "rows"]
    keeping = [step["id"] for step in flow["steps"] if step.get("keeps")]
    corrections = Counter(item for row in rows for item in split_list(row["corrected_by"]))
    return {
        "schema_version": 1,
        "rows_sha256": rows_sha256,
        "rows": by_flow(lambda row: 1),
        "included": by_flow(lambda row: not row["excluded_at"]),
        "excluded": by_flow(lambda row: bool(row["excluded_at"])),
        "check_needed": by_flow(lambda row: is_true(row["check_needed"]) and not row["excluded_at"]),
        "excluded_by_step": {step: by_flow(lambda row, step=step: row["excluded_at"] == step) for step in excluding},
        "kept_by_step": {step: by_flow(lambda row, step=step: step in split_list(row["kept_by"])) for step in keeping},
        "corrected_by": dict(sorted(corrections.items())),
        "by_stage_label": dict(sorted(Counter(row["제외단계"] for row in rows if row["excluded_at"]).items())),
        "by_brand": {group: brand_checks(flow, [row for row in rows if brand_group(row["브랜드"]) == group]) for group in BRAND_GROUPS},
    }


def brand_checks(flow, rows):
    """checks.json by_brand 한 구분: 브랜드 구분 행만의 행·포함·제외·확인 필요·단계별 제외·예외로 남김(흐름 나눔 없음)."""
    excluding = [step["id"] for step in flow["steps"] if step.get("exclusion") and step["count_source"] == "rows"]
    keeping = [step["id"] for step in flow["steps"] if step.get("keeps")]
    return {
        "rows": len(rows),
        "included": sum(not row["excluded_at"] for row in rows),
        "excluded": sum(bool(row["excluded_at"]) for row in rows),
        "check_needed": sum(is_true(row["check_needed"]) and not row["excluded_at"] for row in rows),
        "excluded_by_step": {step: sum(row["excluded_at"] == step for row in rows) for step in excluding},
        "kept_by_step": {step: sum(step in split_list(row["kept_by"]) for row in rows) for step in keeping},
    }


def resolve(bundle_dir, ref):
    """'rules.json#/a/b' 또는 'terms.csv' 참조가 묶음 안에 있으면 True."""
    name, _, pointer = ref.partition("#")
    path = Path(bundle_dir) / name
    if not path.exists():
        return False
    if not pointer:
        return True
    node = json.loads(path.read_text(encoding="utf-8"))
    for part in pointer.lstrip("/").split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        if isinstance(node, dict) and part in node:
            node = node[part]
        elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
            node = node[int(part)]
        else:
            return False
    return True


def flow_problems(flow):
    """스키마로 못 잡는 단계 정의의 앞뒤 관계."""
    problems, ids = [], [step["id"] for step in flow["steps"]]
    stages = {stage["id"] for stage in flow["stages"]}
    seqs = [step["seq"] for step in flow["steps"]]
    if len(set(ids)) != len(ids):
        problems.append("step id가 겹친다")
    if seqs != sorted(seqs) or len(set(seqs)) != len(seqs):
        problems.append("seq는 겹치지 않고 steps 순서대로 커져야 한다")
    by_id = {step["id"]: step for step in flow["steps"]}
    exclusion_ids = [step["exclusion"]["id"] for step in flow["steps"] if step.get("exclusion")]
    if len(set(exclusion_ids)) != len(exclusion_ids):
        problems.append("exclusion id가 겹친다")
    check_ids = [check["id"] for step in flow["steps"] for check in step.get("checks", [])]
    if len(set(check_ids)) != len(check_ids) or set(check_ids) & set(ids):
        problems.append("checks id가 겹치거나 단계 id와 같다")
    for step in flow["steps"]:
        if step["stage"] not in stages:
            problems.append(f"{step['id']}: 없는 stage {step['stage']}")
        parent = step.get("parent")
        if parent and (parent not in by_id or by_id[parent]["seq"] >= step["seq"] or by_id[parent].get("parent")):
            problems.append(f"{step['id']}: parent는 앞에 있는 본선 단계여야 한다")
        if parent and step.get("exclusion"):
            problems.append(f"{step['id']}: 곁가지 단계는 exclusion을 갖지 않는다(부모 단계에 둔다)")
        if step.get("keeps") and not parent:
            problems.append(f"{step['id']}: keeps 단계는 parent가 있어야 한다")
        for target in (step.get("branches") or {}).values():
            if target not in ("next", "exclude") and target not in by_id:
                problems.append(f"{step['id']}: 없는 갈래 대상 {target}")
        if bool(step.get("exclusion")) != bool(step.get("exclude_when")):
            problems.append(f"{step['id']}: exclusion과 exclude_when은 함께 쓴다")
        if step.get("branch_labels") and step["kind"] != "decision":
            problems.append(f"{step['id']}: branch_labels는 판단 단계에만 둔다")
        if step.get("checks") and (step["kind"] != "decision" or step["count_source"] != "rows" or parent):
            problems.append(f"{step['id']}: checks는 본선 판단 단계(decision, count_source rows)에만 둔다")
    return problems


def row_problems(flow, rows):
    """행 값이 단계 정의와 맞는지: excluded_at은 exclusion이 있는 본선 단계, kept_by는 keeps 단계, 제외 행의 제외단계 값은 그 단계의 stage_labels."""
    by_id = {step["id"]: step for step in flow["steps"]}
    problems = Counter()
    for row in rows:
        step = by_id.get(row["excluded_at"]) if row["excluded_at"] else None
        if row["excluded_at"] and (not step or not step.get("exclusion") or step["count_source"] != "rows"):
            problems[f"excluded_at {row['excluded_at']}: exclusion이 있는 행 단계가 아님"] += 1
        elif step and row["제외단계"] not in step["exclusion"]["stage_labels"]:
            problems[f"excluded_at {row['excluded_at']}: 제외단계 {row['제외단계']}가 stage_labels 밖"] += 1
        if step and row["flow"] not in step["flows"]:
            problems[f"excluded_at {row['excluded_at']}: flow {row['flow']}가 단계 flows 밖"] += 1
        if bool(row["excluded_at"]) != (row["판정"] == "제외"):
            problems["판정=제외와 excluded_at이 다름"] += 1
        for kept in split_list(row["kept_by"]):
            if not by_id.get(kept, {}).get("keeps"):
                problems[f"kept_by {kept}: keeps 단계가 아님"] += 1
    return [f"{text} ({count}행)" for text, count in problems.items()]


def check_bundle(bundle_dir):
    """묶음 폴더 검사. 문제 목록을 돌려준다(빈 목록이면 통과)."""
    import jsonschema  # 검사에만 쓴다(requirements.txt)

    bundle_dir, problems = Path(bundle_dir), []
    loaded = {}
    for name, schema in JSON_FILES.items():
        data = json.loads((bundle_dir / name).read_text(encoding="utf-8"))
        loaded[name] = data
        validator = jsonschema.Draft202012Validator(json.loads((SCHEMA_DIR / f"{schema}.schema.json").read_text(encoding="utf-8")))
        problems += [f"{name}: {'/'.join(map(str, error.absolute_path))} {error.message}" for error in list(validator.iter_errors(data))[:20]]
    for name, schema in CSV_FILES.items():
        columns, rows = read_rows(bundle_dir / name)
        loaded[name] = rows
        validator = jsonschema.Draft202012Validator(json.loads((SCHEMA_DIR / f"{schema}.schema.json").read_text(encoding="utf-8")))
        errors = Counter()
        for row in rows:
            for error in validator.iter_errors(row):
                errors[f"{name}: {'/'.join(map(str, error.absolute_path))} {error.message[:120]}"] += 1
        problems += [f"{text} ({count}행)" for text, count in errors.items()]
    flow, manifest = loaded["flow.json"], loaded["manifest.json"]
    problems += flow_problems(flow)
    problems += [f"참조 없음: {step['id']} → {ref}" for step in flow["steps"] for ref in step.get("rules", []) if not resolve(bundle_dir, ref)]
    problems += row_problems(flow, loaded["rows.csv"])
    for name, record in manifest["files"].items():
        if sha256_file(bundle_dir / name) != record["sha256"]:
            problems.append(f"manifest: {name} sha256 다름")
        if "rows" in record and record["rows"] != len(loaded[name]):
            problems.append(f"manifest: {name} 행 수 다름({record['rows']} != {len(loaded[name])})")
    expected = make_checks(flow, loaded["rows.csv"], sha256_file(bundle_dir / "rows.csv"))
    actual = loaded["checks.json"]
    problems += [f"checks.json {key}: 행에서 센 값과 다름" for key in expected if expected[key] != actual.get(key)]
    osm, osm_rows = loaded["osm.json"]["counts"], sum(row["flow"] == "osm" for row in loaded["rows.csv"])
    if osm["candidate_rows"] != osm_rows:
        problems.append(f"osm.json candidate_rows {osm['candidate_rows']} != rows.csv OSM 행 {osm_rows}")
    if osm["query_rows"] - osm["same_url_excluded"] - osm["home_excluded"] != osm["candidate_rows"]:
        problems.append("osm.json: 조회 − 동일 URL − 첫 화면 ≠ 후보")
    prefix = loaded["rules.json"].get("brands", {}).get("matching", {}).get("osm_brand_prefix")
    problems += osm_brand_problems(loaded["osm.json"], loaded["rows.csv"], prefix)
    return problems


def osm_brand_problems(osm, rows, prefix):
    """osm.json counts_by_brand(있을 때): 구분을 더하면 counts이고, 구분별 후보 행이 rows.csv OSM 행의 OSM브랜드 구분과 같은지."""
    by_brand = osm.get("counts_by_brand")
    if not by_brand:
        return []
    problems = []
    for key, total in osm["counts"].items():
        if sum(by_brand[group][key] for group in BRAND_GROUPS) != total:
            problems.append(f"osm.json counts_by_brand {key}: 구분을 더한 값이 counts와 다름")
    for group in BRAND_GROUPS:
        numbers = by_brand[group]
        if numbers["query_rows"] - numbers["same_url_excluded"] - numbers["home_excluded"] != numbers["candidate_rows"]:
            problems.append(f"osm.json counts_by_brand {group}: 조회 − 동일 URL − 첫 화면 ≠ 후보")
    counted = Counter(osm_brand_group(row["OSM브랜드"], row["리테일러"], prefix) for row in rows if row["flow"] == "osm")
    for group in BRAND_GROUPS:
        if counted[group] != by_brand[group]["candidate_rows"]:
            problems.append(f"osm.json counts_by_brand {group} candidate_rows {by_brand[group]['candidate_rows']} != rows.csv OSM 행 {counted[group]}(OSM브랜드)")
    return problems


SHAPES = {"terminal": ('(["', '"])'), "process": ('["', '"]'), "decision": ('{"', '"}'), "data": ('[/"', '"/]'), "manual": ('[/"', '"\\]')}
ANSWER = {"yes": "예", "no": "아니오"}


def mermaid(flow):
    """flow.json → Mermaid flowchart 글(문서용). 본선 단계는 seq 순으로 흐름이 겹치는 다음 본선 단계로 잇고, 갈래(branches, 말은 branch_labels 또는 예/아니오)·곁가지(parent)·제외 상자(exclusion)를 그린다."""
    steps = sorted(flow["steps"], key=lambda step: step["seq"])
    by_id = {step["id"]: step for step in steps}
    main = [step for step in steps if not step.get("parent")]
    node = lambda step_id: step_id + "_" if step_id == "end" else step_id  # 'end'는 Mermaid 예약어
    text = lambda value: value.replace('"', "#quot;")
    say = lambda step, answer: step.get("branch_labels", {}).get(answer, ANSWER[answer])  # branch_labels가 없으면 예/아니오

    def next_main(step):
        base = by_id[step["parent"]] if step.get("parent") else step
        return next((item["id"] for item in main if item["seq"] > base["seq"] and set(item["flows"]) & set(base["flows"])), None)

    def target(step, value):
        if value == "next":
            return node(next_main(step))
        if value == "exclude":
            return by_id[step["parent"]]["exclusion"]["id"]
        return node(value)

    lines = ["flowchart TD"]
    for stage in flow["stages"]:
        lines.append(f'  subgraph {stage["id"]}["{text(stage["name"])}"]')
        for step in steps:
            if step["stage"] == stage["id"]:
                left, right = SHAPES[step["kind"]]
                lines.append(f"    {node(step['id'])}{left}{text(step['name'])}{right}")
        lines.append("  end")
    for step in steps:
        if step.get("exclusion"):
            lines.append(f'  {step["exclusion"]["id"]}[("{text(step["exclusion"]["name"])}")]')
    for step in steps:
        branches = step.get("branches")
        if step.get("parent") and not by_id[step["parent"]].get("branches"):
            lines.append(f"  {node(step['parent'])} -. 곁가지 .-> {node(step['id'])}")
        if branches:
            for answer, value in branches.items():
                lines.append(f"  {node(step['id'])} -- {say(step, answer)} --> {target(step, value)}")
            continue
        if step.get("exclusion"):
            lines.append(f"  {node(step['id'])} -- {say(step, step['exclude_when'])} --> {step['exclusion']['id']}")
        following = next_main(step)
        if following:
            label = f" -- {say(step, 'no' if step['exclude_when'] == 'yes' else 'yes')} -->" if step.get("exclusion") else " -->"
            lines.append(f"  {node(step['id'])}{label} {node(following)}")
    return "\n".join(lines) + "\n"


def main(argv):
    if len(argv) in (1, 2) and argv[0] == "mermaid":
        flow = json.loads(Path(argv[1] if len(argv) == 2 else HERE / "flow.json").read_text(encoding="utf-8"))
        sys.stdout.write(mermaid(flow))
        return 0
    if len(argv) != 2 or argv[0] != "check":
        print("사용법: python bundle.py check <묶음 폴더> | python bundle.py mermaid [flow.json]")
        return 2
    problems = check_bundle(argv[1])
    for problem in problems:
        print("문제:", problem)
    print("통과" if not problems else f"문제 {len(problems)}건")
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
