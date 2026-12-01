"""Worten 하은님 추가 요청(2026-12-01): 10월 최종본(v8)에서 포함이었는데 11월 v2에 행 자체가 없는 81개 페이지를
오늘 다시 열어 11월 규칙(S2 → S3 → S4 → S5)으로 포함/제외를 판정하고 공유본 형식 xlsx를 만든다.

- 입력: 같은 폴더 targets_81.csv(10월 최종본 v8의 해당 행). 주소, 제품군, 검색어, 엑셀행번호만 가져다 쓴다.
- 10월 관찰값(판매자, 페이지 상태, 상품명)은 쓰지 않는다(D168). 상품명은 오늘 연 페이지의 제목(h1)이다.
- 행번호는 11월 v2 마지막 번호(59725) 뒤부터 붙인다.
- 기본 실행은 호출 없이 건수만 보여 준다. --run일 때만 Zyte를 부른다. 이미 연 주소는 다시 부르지 않는다(pages_fetch.jsonl).
실행(pdp 모수 자동화 폴더에서):
  uv run --python 3.12 --with-requirements pipeline/requirements.txt python runs/2026-11/worten_haeun/make_worten_haeun.py [--run]
"""
import csv
import gzip
import json
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "pipeline"))

from common import RunPaths, load_config, load_output_spec, read_secret, ResumeLog, write_csv  # noqa: E402
import s2_filter  # noqa: E402
import s3_pages  # noqa: E402
import s4_sellers  # noqa: E402
import s5_judge  # noqa: E402
import s6_share  # noqa: E402
from rules import codes  # noqa: E402
from rules.sellers.base import main_heading  # noqa: E402

MONTH = "2026-11"
TODAY = "2026-12-01"
FIRST_NUMBER = 59726
SOURCE = "하은님추가요청(10월 최종본 포함, 11월 검색에 없던 페이지)"
OUT_NAME = "PDP모수_공유용_Worten_하은님추가요청_10월포함_11월누락_81행_20261201.xlsx"


def main():
    live = "--run" in sys.argv
    run = RunPaths(MONTH)
    with (HERE / "targets_81.csv").open(encoding="utf-8-sig") as stream:
        targets = list(csv.DictReader(stream))
    common_rules = load_config(run, "retailer_rules")["common"]
    status_rules, fetch = common_rules["page_status"], common_rules["page_fetch"]
    targets_cfg = load_config(run, "targets")["targets"]

    # S3: 81개 주소를 모두 연다(S2 제외 여부와 상관없이. 상품명을 오늘 페이지 제목으로 쓰기 위해)
    plan_rows = [{"판정": s2_filter.KEEP, "국가": t["국가"], "리테일러": t["리테일러"], "URL": t["확인 요청 URL"], "원본URL": t["확인 요청 URL"]} for t in targets]
    planned = s3_pages.plan_pages(plan_rows, targets_cfg, status_rules, fetch)
    html_folder = HERE / "html"
    html_folder.mkdir(exist_ok=True)
    log = ResumeLog(HERE / "pages_fetch.jsonl", "url")
    todo = s3_pages.to_open(planned, log)
    print(f"주소 {len(planned)}개, 이번에 새로 열 주소 {len(todo)}개, 방식: {'브라우저' if planned[0]['browser_first'] else 'HTML → 막히면 브라우저'}, 지역 {planned[0]['geolocation']}")
    if todo and not live:
        print("호출하지 않았습니다(--run으로 실행)")
        return 0
    if todo:
        import logging
        logging.basicConfig(level=logging.INFO)
        s3_pages.run_checks(planned, status_rules, fetch, log, read_secret("ZYTE_API_KEY"), html_folder, logging.getLogger("worten"))
    pages_list = s3_pages.build_pages(planned, log)
    pages = {page["url"]: page for page in pages_list}
    with (HERE / "pages.jsonl").open("w", encoding="utf-8") as stream:
        for page in pages_list:
            stream.write(json.dumps(page, ensure_ascii=False) + "\n")
    read_html = s4_sellers.html_reader(html_folder)

    # S2: 11월 규칙으로 브랜드, 제품군, 리리부를 판정. 상품명은 오늘 페이지 제목
    rules = s2_filter.load_rules(run)
    spec = load_output_spec(run)
    rows = []
    for t in targets:
        page = pages[t["확인 요청 URL"]]
        html = read_html(page)
        title = (main_heading(html)[0] if html else "") or page.get("title", "")
        rows.append({"흐름": s2_filter.SEARCH_FLOW, "출처파일": SOURCE, "국가": t["국가"], "리테일러": t["리테일러"], "제품군": t["제품군"],
                     "OSM브랜드": "", "상품명": title, "URL": t["확인 요청 URL"], "원본URL": t["확인 요청 URL"], "기준일": TODAY,
                     "검색어": t["검색어"], "엑셀행번호": t["엑셀행번호"], "광고여부": "", "OSM_RK": "", "OSM_SOURCE_TYPE": ""})
    judged = s2_filter.judge_all(rows, rules, spec.internal_columns)
    for number, row in enumerate(judged, start=FIRST_NUMBER):
        row["행번호"] = str(number)

    # S4: 판매자
    seller_items = [page for page in pages_list if page["status"] in s4_sellers.SELLER_PAGES]
    seller_rows, unread = s4_sellers.judge_all(seller_items, read_html, s4_sellers.load_rules(run))
    sellers = {row["요청URL"]: row for row in seller_rows}
    write_csv(HERE / "sellers.csv", s4_sellers.COLUMNS, seller_rows, overwrite=True)

    # S5: 페이지 상태, 판매자, 중복 + 브랜드, 제품코드
    s5_judge.judge_all(judged, pages, sellers, load_config(run, "retailer_rules")["final"])
    found = codes.extract(judged, lambda row: read_html(pages[row["URL"]]) if pages.get(row["URL"], {}).get("html_file") else None, load_config(run, "product_codes"))
    s5_judge.fill_codes(judged, [], found)
    for row in judged:
        s5_judge.add_memo(row, "하은님 추가 요청(10월 포함, 11월 검색에 없던 페이지)")
    internal = HERE / "내부판_Worten_하은님추가요청_81행_20261201.csv"
    write_csv(internal, list(spec.internal_columns), judged, overwrite=True)

    # S6: 공유본
    past = s6_share.past_problems(judged, MONTH)
    if past:
        print("D168 검사 걸림:", past[:5])
        return 1
    shared = s6_share.to_share(judged, spec)
    out = run.sub("final") / OUT_NAME
    s6_share.write_share_xlsx(out, list(spec.columns_for("xlsx")), shared, overwrite=True)
    print("공유본:", out)
    print("페이지 상태:", dict(Counter(p["status"] for p in pages_list)), "수집 방식:", dict(Counter(p["method"] or "실패" for p in pages_list)))
    print("판정:", dict(Counter(r["판정"] for r in judged)))
    for brand in ("LG", "SAMSUNG", "BOSCH", "HISENSE"):
        mine = [r for r in judged if r["브랜드"] == brand]
        print(brand, len(mine), dict(Counter(r["판정"] for r in mine)), dict(Counter(r["제외단계"] + " " + r["제외사유"] for r in mine if r["판정"] == s2_filter.EXCLUDE)))
    other = [r for r in judged if r["브랜드"] not in ("LG", "SAMSUNG", "BOSCH", "HISENSE")]
    if other:
        print("브랜드 다름:", [(r["행번호"], r["브랜드"], r["상품명"]) for r in other])
    return 0


if __name__ == "__main__":
    sys.exit(main())
