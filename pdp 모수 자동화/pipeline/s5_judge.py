"""S5 최종 판정: 1차 필터(S2)에서 남은 행끼리 요청 URL 중복을 보고, 브랜드·제품코드를 채워 내부판을 만든다.

페이지를 열지 않는다(2026-12-08 사용자 결정). 페이지 상태, 페이지 분류, 판매자, 접속 후 URL로 하던 판단과 그 값은
상연님의 PDP 판정에서 본다. 그 판단으로 빠지던 행은 이제 빠지지 않고 남는다.
판정 순서는 bundle/flow.json의 s5 본선 판단 단계가 정한다(flow_steps.py). 지금은 d_duplicate(요청 URL이 같은 앞 행만 남김) 하나다.
검색 행의 브랜드·제품코드는 검색 카드 브랜드와 상품명에서 읽는다(페이지 원본이 없다).
판정 뒤 회차 설정 manual_fixes.json의 수동 보정(manual_fix.py)을 적용한다.
"""
import re
from collections import Counter
from datetime import date
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import flow_steps
import manual_fix
from common import REPO_ROOT, ConfigError, RunPaths, get_logger, load_config, load_output_spec, new_parser, outputs_ready, read_csv, write_csv
from flow_steps import STEP_COLUMNS, whole_rows
from rules import codes
from rules.codes.retailers import CARD
from s2_filter import CHECK, DUPLICATE_STAGE, EXCLUDE, KEEP, OSM_FLOW, brand_prefix

NULL_VALUES = ("", "\\N")
OSM_FILE = "osm_candidates.csv"
CODE_EVIDENCE_NAME = "product_code_evidence.csv"
CODE_EVIDENCE_COLUMNS = ["행번호", "국가", "리테일러", "URL", "상품명", "브랜드", "제품코드", "브랜드 찾은곳", "제품코드 찾은곳"]
INTERNAL_NAME = "전체판정_내부_{rows}행_{date}.csv"
PREVIOUS_INCLUDED = "포함"
VS_COLUMNS = ["국가", "리테일러", "전월 포함", "이번 달 포함", "공통", "새로 포함", "빠짐"]
# 요청 URL이 그대로 같은 중복의 사유. 회차 설정 dedupe.reasons.url은 예전(접속 후 URL 비교) 문구라 쓰지 않는다.
URL_REASON = "같은 상품(요청 URL 같음, 대표 행 {first})"


def add_memo(row, text):
    row["메모"] = "; ".join(part for part in (row["메모"], text) if part)


def exclude(row, stage, reason):
    row["판정"], row["제외단계"], row["제외사유"] = EXCLUDE, stage, reason


@whole_rows
def check_duplicate(rows, settings, step="d_duplicate"):
    remove_duplicates(rows, settings["dedupe"], step)


CHECKS = {"d_duplicate": check_duplicate}
STAGE = "s5"
_PLANS = {}


def plan_for(flow=None):
    """flow.json(기본: bundle/flow.json)의 s5 단계와 CHECKS를 맞춘 실행 계획. 다르면 ConfigError로 멈춘다."""
    if flow is None:
        if None not in _PLANS:
            _PLANS[None] = flow_steps.Plan(flow_steps.load_flow(), STAGE, CHECKS)
        return _PLANS[None]
    return flow_steps.Plan(flow, STAGE, CHECKS)


def drop_params(url, names):
    parts = urlsplit(url)
    kept = [(key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True) if key not in names]
    return urlunsplit(parts._replace(query=urlencode(kept)))


def norm(url, dedupe):
    url = re.sub(r"^https?://(www\.)?", "", url.split("#")[0].rstrip("/"), flags=re.I).lower()
    found = re.search(dedupe["amazon_pattern"], url, re.I)
    return f"{found.group(1)}/dp/{found.group(2)}".lower() if found else url


def duplicate_keys(url, retailer, dedupe):
    """(비교 키, 정규화한 원래 URL, 비교 방식). 방식은 page_id(URL 속 리테일러 내 페이지 id, D150)·tail(꼬리표 제거)·url 중 하나다."""
    raw = norm(url, dedupe)
    tail = dedupe.get("tail_pattern", {}).get(retailer)
    if tail and re.search(tail, url, re.I):  # Lazada ___{compress…} 꼬리(D151): 떼고 비교한다
        return norm(re.sub(tail, "", url, flags=re.I), dedupe), raw, "tail"
    pattern = dedupe["page_id"].get(retailer)
    found = re.search(pattern, raw) if pattern else None
    if found:
        return f"page_id:{found.group(1)}", raw, "page_id"
    names = dedupe["drop_params"].get(retailer)
    return (norm(drop_params(url, names), dedupe), raw, "tail") if names else (raw, raw, "url")


def remove_duplicates(rows, dedupe, step="d_duplicate"):
    """제외되지 않은 행끼리 같은 국가·리테일러 안에서 요청 URL(URL 열)이 같으면 앞 행만 남긴다. 페이지를 열지 않으므로 접속 후 URL은 보지 않는다.
    꼬리 URL(설정 tail_pattern, D151) 행은 꼬리 없는 행보다 뒤에 본다. 그래서 둘 다 있으면 꼬리 URL 행이 빠진다."""
    first = {}

    def has_tail(row):
        tail = dedupe.get("tail_pattern", {}).get(row["리테일러"])
        return bool(tail and re.search(tail, row["URL"], re.I))

    for row in sorted(rows, key=has_tail):  # 정렬은 안정적이라 꼬리 없는 행끼리, 꼬리 행끼리는 원래 순서를 지킨다
        if row["판정"] == EXCLUDE:
            continue
        key, raw, how = duplicate_keys(row["URL"], row["리테일러"], dedupe)
        scope = (row["국가"], row["리테일러"], key)
        if scope in first:
            number, first_raw = first[scope]
            template = URL_REASON if raw == first_raw else dedupe["reasons"][how]
            exclude(row, DUPLICATE_STAGE, template.format(first=number))
            if flow_steps.has_step_columns(row):
                row["excluded_at"], row["reason_group"] = step, template
        else:
            first[scope] = (row["행번호"], raw)


def osm_codes(path, prefix=None):
    """OSM 후보 순서대로 (원본 주소, 브랜드, 제품코드). 제품코드는 MPC, 없으면 MODEL_DEDUP_KEY(D082). 브랜드는 osm_brand_prefix 리테일러면 맨 앞 영문 단어(D144)."""
    _, rows = read_csv(path)
    return [(row["RAW_URL"], brand_prefix(row["BRAND"], row.get("RTLR_NAME", "").strip(), prefix), next((row[name].strip().upper() for name in ("MPC", "MODEL_DEDUP_KEY") if row[name] not in NULL_VALUES), "")) for row in rows]


def card_brands(folder):
    """검색 카드 파일의 카드에서확인되는브랜드 값. {(리테일러, 카드PDP링크): 값}. 열이 없는 파일(11월까지, 수동 카드 파일)은 값이 없다(D191)."""
    found = {}
    for name in ("search_cards.csv", "search_cards_manual.csv"):
        if (folder / name).exists():
            _, rows = read_csv(folder / name)
            for row in rows:
                value = " ".join((row.get(CARD) or "").split())
                if value:
                    found.setdefault((row["리테일러"].strip(), row["카드PDP링크"]), value)
    return found


def search_codes(rows, read, config, cards=None):
    """검색 행의 브랜드·제품코드를 뽑는다. 카드에서확인되는브랜드는 행 복사본에만 붙여 넘긴다(내부판 열에는 넣지 않는다)."""
    cards = cards or {}
    return codes.extract([{**row, CARD: cards.get((row["리테일러"], row["원본URL"] or row["URL"]), "")} for row in rows if row["흐름"] != OSM_FLOW], read, config)


def fill_codes(rows, osm, found):
    """브랜드·제품코드를 채운다. OSM 행은 후보 파일을 순서대로 맞추고, 검색 행은 리테일러별 추출 결과(found)를 행번호로 붙인다."""
    osm_rows = [row for row in rows if row["흐름"] == OSM_FLOW]
    if len(osm_rows) != len(osm):
        raise ConfigError(f"S2 결과의 OSM 행 수와 후보 파일이 다릅니다: {len(osm_rows)} != {len(osm)}")
    for row, (url, brand, code) in zip(osm_rows, osm):
        if row["원본URL"] != url:
            raise ConfigError(f"행번호 {row['행번호']}: OSM 후보 파일과 순서가 다릅니다")
        row["브랜드"], row["제품코드"] = brand, code
    for row in rows:
        if row["흐름"] != OSM_FLOW:
            brand, code = found[row["행번호"]][:2]
            row["브랜드"], row["제품코드"] = brand.strip().upper(), code.strip().upper()


def code_evidence(rows, found):
    """검색 행마다 브랜드·제품코드를 어디서 찾았는지."""
    return [{"행번호": row["행번호"], "국가": row["국가"], "리테일러": row["리테일러"], "URL": row["URL"], "상품명": row["상품명"], "브랜드": row["브랜드"], "제품코드": row["제품코드"],
             "브랜드 찾은곳": found[row["행번호"]][2], "제품코드 찾은곳": found[row["행번호"]][3]} for row in rows if row["흐름"] != OSM_FLOW]


def no_page(row):
    """페이지를 열지 않으므로 브랜드·제품코드 추출에 넘길 페이지 원본은 늘 없다."""
    return None


def judge_all(rows, settings, plan=None):
    """S2에서 빠지지 않은 행을 flow.json 순서대로 판정한다(지금은 요청 URL 중복 하나, 행 전체로)."""
    cases = [flow_steps.Case(row) for row in rows if row["판정"] != EXCLUDE]
    (plan or plan_for()).run(cases, settings, rows)
    if "category_by_name" in settings:
        relabel_categories(rows, settings["category_by_name"])
    return rows


def relabel_categories(rows, rule):
    """검색 행의 제품군은 검색어의 제품군이다. 세탁기 검색어에 건조기가 섞이는 식이라, rule["groups"]에 든 제품군의 검색 행은 이번 회차
    상품명으로 다시 적는다. rule["order"]에서 처음 맞는 단어의 제품군을 쓰고, 맞는 단어가 없으면 그대로 둔다(11-24 사용자 결정). 판정은 바꾸지 않는다."""
    order = [(item["to"], re.compile(item["pattern"], re.I)) for item in rule["order"]]
    for row in rows:
        was = row["제품군"]
        if row["흐름"] == OSM_FLOW or was not in rule["groups"]:
            continue
        to = next((group for group, pattern in order if pattern.search(row["상품명"] or "")), was)
        if to != was:
            row["제품군"] = to
            add_memo(row, rule["memo"].format(to=to, was=was))


def summarize(rows, stages):
    counts = {}
    for row in rows:
        counter = counts.setdefault((row["흐름"], row["국가"], row["리테일러"]), Counter())
        counter["전체"] += 1
        counter[row["제외단계"] if row["판정"] == EXCLUDE else row["판정"]] += 1
    names = ["전체", *stages, KEEP, CHECK]
    return ["흐름", "국가", "리테일러", *names], [{"흐름": flow, "국가": country, "리테일러": retailer, **{name: str(counter[name]) for name in names}} for (flow, country, retailer), counter in sorted(counts.items())]


def included_urls(rows, status_column, included, url_column):
    found = {}
    for row in rows:
        if row[status_column] in included:
            found.setdefault((row["국가"], row["리테일러"]), set()).add(row[url_column])
    return found


def compare_months(current, previous):
    """(국가, 리테일러)별 포함 URL 집합을 비교한 행 목록."""
    table = []
    for key in sorted(set(current) | set(previous)):
        now, before = current.get(key, set()), previous.get(key, set())
        table.append({"국가": key[0], "리테일러": key[1], "전월 포함": len(before), "이번 달 포함": len(now), "공통": len(now & before), "새로 포함": len(now - before), "빠짐": len(before - now)})
    return table


def render_compare(month, previous_name, table):
    lines = [f"# {month} 전월 대비", "", f"전월 파일: `{previous_name}`. 포함 행의 확인 요청 URL 집합을 비교했다. 내부용이며 EY에 보내지 않는다.", "",
             "| " + " | ".join(VS_COLUMNS) + " |", "| " + " | ".join("---" for _ in VS_COLUMNS) + " |"]
    lines += ["| " + " | ".join(str(item[column]) for column in VS_COLUMNS) + " |" for item in table]
    total = {column: sum(item[column] for item in table) for column in VS_COLUMNS[2:]}
    lines += ["| 합계 | | " + " | ".join(str(total[column]) for column in VS_COLUMNS[2:]) + " |"]
    return "\n".join(lines) + "\n"


def main(argv):
    parser = new_parser("S5 최종 판정: 요청 URL 중복, 브랜드·제품코드(페이지를 열지 않음)")
    parser.add_argument("--date", default=date.today().strftime("%Y%m%d"), help="파일명에 쓸 날짜(YYYYMMDD)")
    args = parser.parse_args(argv)
    run = RunPaths(args.month).create()
    logger = get_logger(run, "s5")
    spec = load_output_spec(run)
    judgments, final = run.sub("judgments"), run.sub("final")
    needed = [judgments / "step1.csv", run.sub("candidates") / OSM_FILE]
    missing = [str(path) for path in needed if not path.exists()]
    if missing:
        raise ConfigError("S5 입력이 없습니다: " + ", ".join(missing))
    plan = plan_for()  # flow.json과 판정 함수가 맞지 않으면 여기서 멈춘다
    fixes = manual_fix.load(run)
    logger.info("판정 순서(flow.json): %s, 수동 보정 %d항목", " → ".join(plan.step_ids), len(fixes))
    columns, rows = read_csv(needed[0])
    if tuple(columns) == spec.internal_columns:  # 단계 열 없이 만든 예전 step1.csv: S2 제외 행의 excluded_at은 비어 있다
        logger.warning("step1.csv에 단계 열이 없습니다. S2를 다시 돌려야 S2 제외 행의 excluded_at이 채워집니다")
        rows = [flow_steps.blank(row) for row in rows]
    elif tuple(columns) != spec.internal_columns + STEP_COLUMNS:
        raise ConfigError("step1.csv의 열이 output.json(+ 단계 열)과 다릅니다")
    internal, summary, compare = final / INTERNAL_NAME.format(rows=len(rows), date=args.date), final / "summary.csv", final / "vs_prev_month.md"
    if outputs_ready([internal, summary, compare], args.force):
        logger.info("출력이 이미 있어 건너뜁니다(다시 하려면 --force)")
        return 0
    judge_all(rows, load_config(run, "retailer_rules")["final"], plan)
    found = search_codes(rows, no_page, load_config(run, "product_codes"), card_brands(run.sub("candidates")))
    fill_codes(rows, osm_codes(needed[1], load_config(run, "retailer_rules")["common"].get("osm_brand_prefix")), found)
    corrected = manual_fix.apply(rows, fixes)
    logger.info("수동 보정 적용: %s", corrected or "없음")
    for row in rows:
        flow_steps.finish(row)
    write_csv(judgments / CODE_EVIDENCE_NAME, CODE_EVIDENCE_COLUMNS, code_evidence(rows, found), overwrite=True)
    write_csv(internal, list(spec.internal_columns + STEP_COLUMNS), rows, overwrite=args.force)
    summary_columns, summary_rows = summarize(rows, spec.exclusion_stages)
    write_csv(summary, summary_columns, summary_rows, overwrite=args.force)
    previous_path = REPO_ROOT / load_config(run, "output")["previous_share"]
    if not previous_path.exists():
        raise ConfigError(f"전월 공유용 파일이 없습니다: {previous_path}")
    _, previous = read_csv(previous_path)
    current_urls = included_urls(rows, "판정", {status for status, shared in spec.share_status_map.items() if shared == PREVIOUS_INCLUDED}, "URL")
    table = compare_months(current_urls, included_urls(previous, "모수 포함 여부", {PREVIOUS_INCLUDED}, "확인 요청 URL"))
    compare.write_text(render_compare(args.month, previous_path.name, table), encoding="utf-8")
    logger.info("S5 끝: %d행, 판정 %s", len(rows), dict(Counter(row["판정"] for row in rows)))
    return 0
