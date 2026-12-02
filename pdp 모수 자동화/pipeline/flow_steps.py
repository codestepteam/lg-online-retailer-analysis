"""판정 코드를 단계 정의(bundle/flow.json)의 순서대로 실행하고, 행마다 단계 식별자를 남긴다.

- 본선 판단 단계: kind가 decision이고 count_source가 rows이며 parent가 없는 단계를 seq 순서로 실행한다.
  한 단계가 코드의 여러 검사에 걸치면 flow.json 단계의 checks(하위 검사 목록, 적힌 순서대로 실행)로 나눈다.
  checks가 없으면 단계 id 하나가 곧 검사 id다.
- 등록표: 검사 id → 판정 함수. flow.json에 있는데 함수가 없거나, 함수가 있는데 flow.json에 없으면 시작할 때 멈춘다.
- 행마다 남기는 열(내부판에만, EY 공유본에는 넣지 않음): excluded_at(행을 뺀 단계 id), reason_group(번호·이름을 채우기 전 사유 틀),
  kept_by(예외로 남긴 단계 id, ';'로 이음), check_needed(판정이 확인 필요면 true), corrected_by(수동 보정 id, ';'로 이음).
"""
import json
from pathlib import Path

from common import ConfigError

FLOW_FILE = Path(__file__).resolve().parent / "bundle" / "flow.json"
STEP_COLUMNS = ("excluded_at", "reason_group", "kept_by", "check_needed", "corrected_by")
LIST_SEPARATOR = ";"
CHECK_STATUS = "확인 필요"


def load_flow(path=None):
    return json.loads(Path(path or FLOW_FILE).read_text(encoding="utf-8"))


def judge_steps(flow, stage):
    """그 stage의 본선 판단 단계(decision, count_source rows, parent 없음)를 seq 순서로."""
    steps = [step for step in flow["steps"] if step["stage"] == stage and step["kind"] == "decision" and step["count_source"] == "rows" and not step.get("parent")]
    return sorted(steps, key=lambda step: step["seq"])


def step_checks(step):
    return [check["id"] for check in step.get("checks", [])] or [step["id"]]


def whole_rows(function):
    """행 하나가 아니라 행 전체를 한 번에 보는 검사(예: 중복)임을 표시한다."""
    function.whole_rows = True
    return function


class Case:
    """한 행의 판정 진행. 검사 함수는 이 객체로 결과를 남긴다."""

    def __init__(self, row, **extra):
        self.row, self.step, self.stopped = row, "", False
        self.excluded_at = self.reason_group = ""
        self.kept_by = []
        self.__dict__.update(extra)

    def excluded(self, template):
        """지금 단계에서 행을 뺐다. template은 번호·이름을 채우기 전 사유 틀이다. 이 행의 뒤 검사는 하지 않는다."""
        self.excluded_at, self.reason_group, self.stopped = self.step, template, True

    def stop(self):
        """빼지는 않지만(확인 필요 등) 이 행의 뒤 검사를 하지 않는다."""
        self.stopped = True

    def keep(self, step_id):
        """예외로 남겼다(flow.json의 keeps 단계 id)."""
        if step_id not in self.kept_by:
            self.kept_by.append(step_id)


class Plan:
    """flow.json의 한 stage 판단 단계와 등록표를 맞춘 실행 계획."""

    def __init__(self, flow, stage, registry):
        steps = judge_steps(flow, stage)
        planned = [(step["id"], check) for step in steps for check in step_checks(step)]
        names = [check for _, check in planned]
        doubled = sorted({name for name in names if names.count(name) > 1})
        missing = [name for name in names if name not in registry]
        extra = sorted(set(registry) - set(names))
        if doubled or missing or extra:
            raise ConfigError(f"flow.json({stage})과 판정 함수 등록표가 다릅니다: 겹침 {doubled}, 함수 없음 {missing}, flow.json에 없음 {extra}")
        self.stage = stage
        self.order = [(step_id, check, registry[check]) for step_id, check in planned]
        self.keeps = {step["id"] for step in flow["steps"] if step.get("keeps")}

    @property
    def step_ids(self):
        return list(dict.fromkeys(step_id for step_id, _, _ in self.order))

    def run(self, cases, context, everything=None):
        """단계·검사를 flow.json 순서대로 실행한다. 행 검사는 멈추지 않은 행마다, 전체 검사는 everything(없으면 cases)에 한 번."""
        for step_id, _, function in self.order:
            if getattr(function, "whole_rows", False):
                function(everything if everything is not None else cases, context, step_id)
                continue
            for case in cases:
                if case.stopped:
                    continue
                case.step = step_id
                function(case, context)
        for case in cases:
            unknown = set(case.kept_by) - self.keeps
            if unknown:
                raise ConfigError(f"kept_by에 keeps 단계가 아닌 id가 있습니다: {sorted(unknown)}")
        return cases


def has_step_columns(row):
    return "excluded_at" in row


def blank(row):
    """단계 열을 빈 값으로 채운다(이미 있으면 그대로)."""
    for name in STEP_COLUMNS:
        row.setdefault(name, "")
    return row


def record(row, case):
    """판정 결과(case)의 단계 기록을 행 열에 적는다. 앞 단계(S2)에서 남긴 kept_by는 이어 붙인다."""
    if case.excluded_at:
        row["excluded_at"], row["reason_group"] = case.excluded_at, case.reason_group
    kept = [item for item in row.get("kept_by", "").split(LIST_SEPARATOR) if item]
    row["kept_by"] = LIST_SEPARATOR.join(kept + [item for item in case.kept_by if item not in kept])


def finish(row):
    """마지막에 확인 필요 표시를 판정 값에서 적는다."""
    row["check_needed"] = "true" if row["판정"] == CHECK_STATUS else "false"
    return row
