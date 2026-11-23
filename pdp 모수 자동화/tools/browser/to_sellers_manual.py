"""lazada_sellers.js 결과(receiver.py가 저장한 JSON)를 S4 판매자 수동 보완표(sellers_manual.csv)로 바꾼다.

실행(pdp 모수 자동화 폴더에서, S4를 한 번 돌린 뒤):
  python3 tools/browser/to_sellers_manual.py --month 2026-11 --results <작업 폴더>/lazada_th.json <작업 폴더>/lazada_sg.json --date 11-24
  그다음 run.py s4 --month 2026-11 --force 로 S4를 다시 돌린다.

- 대상: sellers.csv의 LAZADA 행 전부. 같은 나라와 페이지 id(주소의 -i숫자)로 결과를 잇는다. S4 Lazada 규칙은 HTML만으로는 판매자를 정하지 않는다(D168).
- 판매자 이름과 판매자구분은 모두 **이번 회차 화면**으로 정한다. 지난 회차 값이나 사람 판정은 쓰지 않는다(D168).
  · 브랜드공식점: 판매자 이름 옆에 LazMall 상점 배지가 있고, 판매자 이름이 브랜드 이름으로 시작한다(예: LG, LG ELECTRONICS, Samsung,
    Hitachi Home Appliances SG). 10월 EY 기준(D086, D087)의 '브랜드 공식점 = 판매자가 브랜드 자신'을 화면 값으로 옮긴 것이다.
  · 외부판매자: 그 밖 전부. LazMall 배지가 있어도 이름이 브랜드가 아니면 대형 판매점이고(Power Buy, Parisilk 등),
    브랜드 이름으로 시작해도 배지가 없으면 일반 상점이다(Midea Home 등).
  · 상품 화면이 없으면 확인불가.
- 브랜드 이름은 config/brands.json의 모든 나라 대상 브랜드에 BRAND_EXTRA를 더한 목록이다.
- runs/<월>/judgments/sellers_manual.csv에서 LAZADA 행만 새로 쓰고 다른 리테일러 행은 그대로 둔다.
"""
import argparse
import collections
import csv
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COLUMNS = ["요청URL", "판매자", "판매자구분", "근거"]
BRAND_EXTRA = ["LG ELECTRONICS", "SAMSUNG ELECTRONICS", "PANASONIC", "TOSHIBA", "HITACHI", "MIDEA", "SHARP", "HAIER", "ELECTROLUX", "BEKO", "BOSCH",
               "MITSUBISHI", "WHIRLPOOL", "AQUA", "HISENSE", "TCL", "DAIKIN", "CANDY", "SIEMENS", "SMEG", "FISHER & PAYKEL"]


def brand_words(run_dir):
    brands = json.loads((run_dir / "config/brands.json").read_text(encoding="utf-8"))["brands"]
    names = {name.upper() for country in brands.values() for group in country.values() for name in group} | set(BRAND_EXTRA)
    return sorted(names, key=len, reverse=True)


def starts_with_brand(name, brands):
    upper = re.sub(r"\s+", " ", name.upper()).strip()
    return next((brand for brand in brands if upper == brand or upper.startswith(brand + " ")), "")


def kind_of(record, brands):
    brand = starts_with_brand(record["name"], brands)
    badge = bool(record.get("sellerBadge"))
    if badge and brand:
        return "브랜드공식점", f"LazMall 상점 배지 있음, 판매자 이름이 브랜드({brand})로 시작"
    if badge:
        return "외부판매자", "LazMall 상점 배지 있음, 판매자 이름이 브랜드가 아님(판매점)"
    if brand:
        return "외부판매자", f"판매자 이름이 브랜드({brand})로 시작하지만 LazMall 상점 배지 없음"
    return "외부판매자", "LazMall 상점 배지 없음"


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--month", required=True)
    parser.add_argument("--results", nargs="+", required=True, help="lazada_sellers.js 결과 JSON들(파일 이름에 sg가 있으면 싱가포르)")
    parser.add_argument("--date", default="", help="근거에 적을 날짜(예: 11-24)")
    args = parser.parse_args()
    run_dir = ROOT / "runs" / args.month
    brands = brand_words(run_dir)
    pages = {}
    for path in args.results:
        country = "Singapore" if "sg" in Path(path).name.lower() else "Thailand"
        for record in json.loads(Path(path).read_text(encoding="utf-8")):
            pages[(country, str(record["id"]))] = record
    sellers = list(csv.DictReader(open(run_dir / "judgments/sellers.csv", encoding="utf-8-sig")))
    rows, missing = [], []
    for s in sellers:
        if s["리테일러"] != "LAZADA":
            continue
        page_id = re.search(r"-i(\d+)", s["요청URL"].split("___")[0]).group(1)
        record = pages.get((s["국가"], page_id))
        if not record:
            missing.append(s["요청URL"])
            continue
        if record.get("notfound"):
            rows.append({"요청URL": s["요청URL"], "판매자": "", "판매자구분": "확인불가",
                         "근거": f"{args.date} 내장 브라우저에서 상품을 열지 못함(상품 화면 없음: {record.get('title', '')[:40]})"})
            continue
        shop = (re.search(r"/shop/([^/?]+)", record.get("href") or "") or [None, ""])[1]
        kind, why = kind_of(record, brands)
        rows.append({"요청URL": s["요청URL"], "판매자": record["name"], "판매자구분": kind,
                     "근거": f"{args.date} 내장 브라우저 상품 화면 판매자 칸: {record['name']} (상점 /shop/{shop}/); {why}"})
    out = run_dir / "judgments/sellers_manual.csv"
    kept = [r for r in csv.DictReader(open(out, encoding="utf-8-sig")) if "lazada." not in r["요청URL"]] if out.exists() else []
    with out.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(kept + rows)
    print(f"{out}: Lazada {len(rows)}행 {dict(collections.Counter(r['판매자구분'] for r in rows))}, 다른 리테일러 {len(kept)}행 유지, 결과 없는 Lazada 행 {len(missing)}")
    official = collections.Counter(r["판매자"] for r in rows if r["판매자구분"] == "브랜드공식점")
    print("브랜드공식점 판매자:", official.most_common())


if __name__ == "__main__":
    main()
