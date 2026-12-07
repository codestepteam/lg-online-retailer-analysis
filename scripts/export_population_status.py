"""모수 현황 화면(lg-pipeline/dashboard ?view=population-status)의 숫자 파일을 만든다.

- 10월 수집 모수: EY 주간보고 W48 첨부5-1의 확정값을 그대로 쓴다(사용자 결정, 2026-12-02).
  10월 공유본 v8로 세면 2,401이라 다르다(ALZA, electroplanet, eXtra, Momoshop). 그 차이의 출처는 확인하지 못했다.
- 11월 수집 모수: D186대로 공유본 v2 + 벨기에 MediaMarkt 추가 회차 + Worten 81행에서
  `모수 포함 여부 = 포함`이고 `브랜드 = LG`인 행을 센다.

실행: "pdp 모수 자동화/.venv/bin/python" scripts/export_population_status.py <출력 json 경로>
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from datetime import date
from pathlib import Path

import openpyxl

ROOT = Path(__file__).resolve().parents[1] / "pdp 모수 자동화"
NOVEMBER_FILES = [
    ("공유본 v2", ROOT / "runs/2026-11/final/PDP모수_공유용_v2_CairoSales추가_EY답변반영_25개국_35개리테일러_전체판정_59725행_20261125.xlsx"),
    ("벨기에 MediaMarkt 추가 회차", ROOT / "runs_belgium/2026-11/final/PDP모수_공유용_v1_벨기에MediaMarkt검색어추가_1개국_1개리테일러_전체판정_1825행_20261130.xlsx"),
    ("Worten 81행", ROOT / "runs/2026-11/final/PDP모수_공유용_Worten_하은님추가요청_10월포함_11월누락_81행_20261201.xlsx"),
]
V2_LG_TOTAL = 2371  # 첨부5-1 11월 열 합계와 같아야 한다

# (묶음, 표시 국가, 표시 리테일러, 파일의 국가, 파일의 리테일러, OSM 대상, 10월 확정값, 검토 내용)
ROWS = [
    ("2개국", "Germany", "MediaMarkt", "Germany", "MEDIAMARKT", True, 67, "신규 URL 추가"),
    ("2개국", "Germany", "Amazon", "Germany", "AMAZON", True, 84, ""),
    ("2개국", "Germany", "Otto", "Germany", "OTTO", True, 49, "신규 URL 추가"),
    ("2개국", "United Kingdom", "AO", "United Kingdom", "AO", True, 71, ""),
    ("2개국", "United Kingdom", "Currys", "United Kingdom", "CURRYS", True, 76, ""),
    ("7개국", "Netherlands", "COOLBLUE", "Netherlands", "COOLBLUE", True, 19, ""),
    ("7개국", "Netherlands", "MediaMarkt", "Netherlands", "MEDIAMARKT", False, 49, ""),
    ("7개국", "Poland", "Media Expert", "Poland", "MEDIAEXPERT", False, 92, ""),
    ("7개국", "Poland", "RTV EURO AGD", "Poland", "RTV_EURO_AGD", False, 87, ""),
    ("7개국", "Czech Republic", "Datart", "Czech Republic", "DATART", False, 107, ""),
    ("7개국", "Czech Republic", "Alza", "Czech Republic", "ALZA", False, 108, ""),
    ("7개국", "Spain", "ELCORTEINGLES (ECI)", "Spain", "ELCORTEINGLES_ELECTRONICA", True, 78, "신규 URL 추가"),
    ("7개국", "Spain", "MediaMarkt", "Spain", "MEDIAMARKT", True, 56, "신규 URL 추가"),
    ("7개국", "France", "BOULANGER", "France", "BOULANGER", True, 55, ""),
    ("7개국", "France", "DARTY", "France", "DARTY", True, 29, ""),
    ("7개국", "Italy", "MediaWorld", "Italy", "MEDIAWORLD", True, 57, ""),
    ("7개국", "Italy", "UNIEURO", "Italy", "UNIEURO", True, 80, ""),
    ("7개국", "Italy", "Amazon", "Italy", "AMAZON", True, 75, "10월 Amazon (1p) 상품이 11월 Marketplace로 판매자 변경"),
    ("7개국", "Sweden", "ELGIGANTEN", "Sweden", "ELGIGANTEN", True, 90, ""),
    ("16개국", "Canada", "Costco", "Canada", "COSTCO", True, 139, ""),
    ("16개국", "Chile", "FALABELLA", "Chile", "FALABELLA", True, 84, ""),
    ("16개국", "Mexico", "Liverpool", "Mexico", "LIVERPOOL", True, 69, ""),
    ("16개국", "Peru", "FALABELLA", "Peru", "FALABELLA", False, 58, ""),
    ("16개국", "Brazil", "Magazine Luiza (MAGALU)", "Brazil", "MAGAZINELUIZA", True, 30, ""),
    ("16개국", "Hungary", "MediaMarkt", "Hungary", "Mediamarkt", False, 56, ""),
    ("16개국", "Portugal", "Worten", "Portugal", "Worten", False, 87,
     "10월 포함이었으나 11월 검색어 수집 제한(1,000개)으로 빠진 81개 페이지를 12/01 다시 열어 11월 규칙으로 판정해 추가(LG 포함 27)"),
    ("16개국", "Egypt", "Cairo Sales", "Egypt", "Cairo Sales", False, 145, "리테일러 검색 수집 차단 (-45)"),
    ("16개국", "UAE", "Sharaf DG", "UAE", "Sharaf DG", False, 40, ""),
    ("16개국", "Morocco", "electroplanet", "Morocco", "Electroplanet", False, 18, ""),
    ("16개국", "Saudi Arabia", "eXtra", "Saudi Arabia", "EXTRA", True, 52, ""),
    ("16개국", "Australia", "Appliance Online", "Australia", "Appliance Online", False, 65, ""),
    ("16개국", "Singapore", "Lazada", "Singapore", "LAZADA", True, 40, "URL 중복 제거 기준 고도화(10월에도 동일 기준 적용할 경우 40 → 29로 변경)"),
    ("16개국", "Thailand", "Lazada", "Thailand", "LAZADA", True, 56, "URL 중복 제거 기준 고도화(10월에도 동일 기준 적용할 경우 56 → 32로 변경)"),
    ("16개국", "Taiwan", "Momoshop", "Taiwan", "MOMOSHOP", True, 57, "11/19 주간미팅 이후 데이터 확정 과정에서 10월 모수 중 판매 종료된 상품 발견되어 제외 처리"),
    ("16개국", "Vietnam", "DIENMAYXANH", "Vietnam", "DIENMAYXANH", True, 70, "EOL로 URL 삭제"),
    ("추가 1개국", "Belgium", "MediaMarkt", "Belgium", "MEDIAMARKT", False, None, "11월 새로 추가(검색어 수집, LG 포함 27)"),
]
OCTOBER_TOTAL = 2395  # 첨부5-1 10월 합계


def count_lg_included(path: Path) -> tuple[Counter, int]:
    ws = openpyxl.load_workbook(path, read_only=True).worksheets[0]
    rows = ws.iter_rows(values_only=True)
    header = next(rows)
    country, retailer, included, brand = (header.index(n) for n in ("국가", "리테일러", "모수 포함 여부", "브랜드"))
    counts, total = Counter(), 0
    for row in rows:
        total += 1
        if row[included] == "포함" and str(row[brand] or "").upper() == "LG":
            counts[(row[country], row[retailer])] += 1
    return counts, total


def main(out: Path) -> None:
    november, sources = Counter(), []
    for label, path in NOVEMBER_FILES:
        counts, rows = count_lg_included(path)
        if label == "공유본 v2" and sum(counts.values()) != V2_LG_TOTAL:
            sys.exit(f"v2 LG 포함 합계가 {sum(counts.values())}로 {V2_LG_TOTAL}이 아니다. 멈춘다.")
        november += counts
        sources.append({"label": label, "file": path.name, "rows": rows, "lg_included": sum(counts.values())})
    known = {(r[3], r[4]) for r in ROWS}
    unknown = set(november) - known
    if unknown or len(ROWS) != 36:
        sys.exit(f"리테일러 목록이 맞지 않는다: 표에 없는 리테일러 {sorted(unknown)}, 표 줄 수 {len(ROWS)}")
    if sum(r[6] or 0 for r in ROWS) != OCTOBER_TOTAL:
        sys.exit("10월 확정값 합계가 2,395가 아니다. 멈춘다.")
    data = {
        "generated": date.today().isoformat(),
        "basis": {
            "october": "EY 주간보고 W48 첨부5-1 확정값",
            "november": "공유본 v2 + 벨기에 MediaMarkt + Worten 81행 (수정 중, 2026-12-01)",
            "unit": "LG 브랜드 모수 포함 PDP 수",
        },
        "sources": sources,
        "rows": [
            {"group": g, "country": c, "retailer": r, "osm": osm, "october": oct_, "november": november[(fc, fr)], "note": note}
            for g, c, r, fc, fr, osm, oct_, note in ROWS
        ],
    }
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{out}: 줄 {len(ROWS)}, 10월 {OCTOBER_TOTAL}, 11월 {sum(november.values())}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(Path(sys.argv[1]))
