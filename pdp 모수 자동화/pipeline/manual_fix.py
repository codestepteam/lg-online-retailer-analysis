"""수동 보정(bundle/flow.json의 manual_fix 단계): 회차 config/manual_fixes.json의 항목을 S5 판정 뒤 내부판 행에 적용한다.

EY 답변·사용자 결정으로 규칙이 아닌 행 단위로 판정을 바꾼 것을 설정 파일에 남겨, S5를 다시 돌릴 때마다 같은 보정이 들어가게 한다.
설정 파일이 없거나 corrections가 비어 있으면 아무것도 하지 않는다.

manual_fixes.json 형식:
  {"corrections": [{"id": "M1", "title": …, "detail": …, "basis": ["D179", …],
                    "rows": [{"행번호": "2702", "check": {"리테일러": "DARTY", "URL": "…"},
                              "set": {"판정": "제외", "제외단계": "②제품군", "제외사유": "…", "브랜드": …},
                              "memo_add": "…", "excluded_at": "d_category", "reason_group": "…"}]}]}
- 행번호로 행을 찾고 check의 열 값이 모두 같아야 적용한다(다르면 멈춘다. 번호가 바뀐 판에 잘못 들어가지 않게).
- set은 그 열 값을 바꾸고, memo_add는 메모 끝에 '; '로 덧붙인다.
- 판정이 제외로 끝나는 행은 excluded_at(그 보정이 대신한 판단 단계 id)이 있어야 하고, 제외단계는 그 단계의 stage_labels 안이어야 한다.
  reason_group이 없으면 제외사유를 그대로 쓴다. 보정한 행의 corrected_by에 id를 붙인다.
"""
import json
import re

import flow_steps
from common import ConfigError

FILE_NAME = "manual_fixes.json"
EDITABLE = ("판정", "제외단계", "제외사유", "메모", "브랜드", "제품코드", "제품군")  # 페이지 열(판매자, 접속 후 URL)은 2026-12-08부터 없다
STATUSES = ("남김", "확인 필요", "제외")
EXCLUDE = "제외"


def load(run, flow=None):
    """그 회차의 수동 보정 항목 목록. 파일이 없으면 빈 목록. 형식이 틀리면 ConfigError."""
    path = run.sub("config") / FILE_NAME
    if not path.exists():
        return []
    items = json.loads(path.read_text(encoding="utf-8")).get("corrections", [])
    problems = check_items(items, flow or flow_steps.load_flow())
    if problems:
        raise ConfigError(f"{FILE_NAME} 형식이 틀립니다: " + "; ".join(problems[:10]))
    return items


def check_items(items, flow):
    """보정 항목의 형식 문제 목록(빈 목록이면 통과)."""
    steps = {step["id"]: step for step in flow["steps"]}
    problems, ids, numbers = [], set(), set()
    if "manual_fix" not in steps:
        problems.append("flow.json에 manual_fix 단계가 없습니다")
    for item in items:
        cid = item.get("id", "")
        if not re.fullmatch(r"M\d+", cid) or cid in ids:
            problems.append(f"id {cid!r}: M숫자 형식이 아니거나 겹칩니다")
        ids.add(cid)
        if not item.get("title") or not isinstance(item.get("basis"), list) or not item.get("rows"):
            problems.append(f"{cid}: title, basis(목록), rows가 있어야 합니다")
        for target in item.get("rows", []):
            number, changes = target.get("행번호", ""), target.get("set", {})
            where = f"{cid} 행 {number}"
            if not re.fullmatch(r"[1-9]\d*", str(number)) or not target.get("check"):
                problems.append(f"{where}: 행번호와 check(대조 열)가 있어야 합니다")
            if (cid, number) in numbers:
                problems.append(f"{where}: 같은 항목에 같은 행이 두 번 있습니다")
            numbers.add((cid, number))
            unknown = sorted(set(changes) - set(EDITABLE))
            if unknown:
                problems.append(f"{where}: 바꿀 수 없는 열 {unknown}")
            if "판정" in changes and changes["판정"] not in STATUSES:
                problems.append(f"{where}: 판정 값 {changes['판정']!r}")
            if changes.get("판정") == EXCLUDE:
                step = steps.get(target.get("excluded_at", ""))
                if not step or not step.get("exclusion") or step["count_source"] != "rows":
                    problems.append(f"{where}: 제외 행의 excluded_at은 exclusion이 있는 본선 단계여야 합니다")
                elif changes.get("제외단계") not in step["exclusion"]["stage_labels"]:
                    problems.append(f"{where}: 제외단계 {changes.get('제외단계')!r}가 {step['id']} stage_labels 밖")
                if not changes.get("제외사유"):
                    problems.append(f"{where}: 제외 행에는 제외사유가 있어야 합니다")
            elif "판정" in changes and (changes.get("제외단계") or changes.get("제외사유") or target.get("excluded_at")):
                problems.append(f"{where}: 제외가 아닌 행에 제외단계·제외사유·excluded_at을 둘 수 없습니다")
    return problems


def apply(rows, items):
    """보정을 적용하고 {id: 보정한 행 수}를 돌려준다. 행에 단계 열이 있으면 excluded_at·reason_group·corrected_by도 적는다."""
    by_number = {row["행번호"]: row for row in rows}
    applied = {}
    for item in items:
        for target in item["rows"]:
            number = str(target["행번호"])
            row = by_number.get(number)
            if row is None:
                raise ConfigError(f"{item['id']}: 행번호 {number}이 내부판에 없습니다")
            wrong = {column: (row.get(column), value) for column, value in target["check"].items() if row.get(column) != value}
            if wrong:
                raise ConfigError(f"{item['id']} 행 {number}: 대조 열이 다릅니다(내부판, 설정) {wrong}. 행번호가 바뀐 판인지 확인")
            changes = dict(target.get("set", {}))
            if changes.get("판정") and changes["판정"] != EXCLUDE:
                changes.setdefault("제외단계", "")
                changes.setdefault("제외사유", "")
            row.update(changes)
            if target.get("memo_add"):
                row["메모"] = "; ".join(part for part in (row["메모"], target["memo_add"]) if part)
            if flow_steps.has_step_columns(row):
                if "판정" in changes:
                    excluded = row["판정"] == EXCLUDE
                    row["excluded_at"] = target.get("excluded_at", "") if excluded else ""
                    row["reason_group"] = target.get("reason_group") or row["제외사유"] if excluded else ""
                ids = [part for part in row.get("corrected_by", "").split(flow_steps.LIST_SEPARATOR) if part]
                row["corrected_by"] = flow_steps.LIST_SEPARATOR.join(ids + ([item["id"]] if item["id"] not in ids else []))
            applied[item["id"]] = applied.get(item["id"], 0) + 1
    return applied


def summary(items):
    """묶음 rules.json manual_corrections 항목: id, title, detail, rows(행 수), basis."""
    return [{"id": item["id"], "title": item["title"], "detail": item.get("detail", ""), "rows": len(item["rows"]), "basis": item.get("basis", [])} for item in items]
