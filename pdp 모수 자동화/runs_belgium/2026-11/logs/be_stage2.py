"""벨기에 MediaMarkt(fr) 검색어 8개 전체 수집(2단계, 사용자 승인 2026-11-30: 필터 없음, 전체 카드, 건조기는 모든 건조기 목록).
기존 s1b_search.collect_term/fetch_page를 그대로 쓰고, 벨기에 설정만 여기서 만든다. 11월 PDP 모수 설정은 건드리지 않는다.
Zyte 호출 상한 400건(재시도 포함). 쪽 기록(pages.jsonl)이 있으면 다시 실행해도 받은 쪽은 다시 사지 않는다.
"""
import csv, json, sys, threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PIPE = Path("/Users/codestepseunghee/codestep/lg-online-retailer-analysis/pdp 모수 자동화/pipeline")
sys.path.insert(0, str(PIPE))
from common import ResumeLog, read_secret  # noqa: E402
import s1b_search as s  # noqa: E402

OUT = Path(sys.argv[1]); OUT.mkdir(parents=True, exist_ok=True)
CAP = 400
base = json.loads((PIPE.parent / "runs/2026-11/config/search_urls.json").read_text())
nl = base["retailers"]["Netherlands|MEDIAMARKT"]
DRYER_ALL = "https://www.mediamarkt.be/fr/category/seche-linge-1279.html"
retailer = {
    "country": "Belgium", "retailer": "Mediamarkt", "zyte_geolocation": "BE", "zyte_geolocation_group": "standard",
    "start_url_template": "https://www.mediamarkt.be/fr/search.html?query={percent}", "query_encoding": "percent",
    "pagination": {"kind": "query_param", "param": "page", "applies_to": "arrival_url", "per_page": 12, "continue_to_total": True},
    "search_method": "zyte_html",
    "start_from_arrival": True, "october_arrivals": {"7": DRYER_ALL},  # 건조기만 안내 화면 대신 '모든 건조기' 목록에서 시작
    "parser": {**nl["parser"],
               "ad": {"text": "Sponsorisé|Sponsorisée|Sponsored|Gesponsord"},
               "total": [{"css": "#mms-search-productlist", "parent": True, "regex": r"[\d.]+\s+de\s+([\d.]+)"},
                         {"css": "h1", "regex": r"^([\d.]+) Résultats"}],
               "next": {"css": "button:not([disabled])", "text": r"Afficher \d+ autres produits"}},
}
settings = {"card_limit": 2000, "collection": base["collection"], "probe": base["probe"]}
TERMS = [("Refrigerator", "Refrigerator", "Réfrigérateur"), ("Refrigerator", "side by side refrigerator", "Frigo américain"),
         ("Refrigerator", "bottom freezer refrigerator", "Frigo-congélateur"), ("Washing Machine", "Washing Machine", "Lave-Linge"),
         ("Washing Machine", "front loading washing machine", "Lave-Linge frontal"), ("Washing Machine", "washer dryer combo", "Lave-linge séchant"),
         ("Dryer", "Dryer", "Sèche-linge"), ("Dryer", "heatpump dryer", "Sèche-linge pompe à chaleur")]
terms = [{"excel_row": i, "country": "Belgium", "retailer": "Mediamarkt", "category": c, "english": e, "keyword": k} for i, (c, e, k) in enumerate(TERMS, 1)]

key = read_secret("ZYTE_API_KEY")
lock, count = threading.Lock(), [0]
calls = (OUT / "calls.jsonl").open("a", encoding="utf-8")


def capped_post(payload, key_, api_url, timeout):
    with lock:
        if count[0] >= CAP:
            raise RuntimeError(f"Zyte 호출 상한 {CAP}건 도달")
        count[0] += 1
    status, body = s.zyte_post(payload, key_, api_url, timeout)
    with lock:
        calls.write(json.dumps({"url": payload["url"], "mode": "browser" if "browserHtml" in payload else "http", "api_status": status, "site_status": body.get("statusCode")}, ensure_ascii=False) + "\n"); calls.flush()
    return status, body


log = ResumeLog(OUT / "pages.jsonl", "page_key")
fetch = lambda url, r, page: s.fetch_page(url, r, page, settings, key, post=capped_post)


def work(term):
    out = s.collect_term(retailer, term, settings, fetch, log, write_lock=lock)
    print(term["keyword"], "stop:", out["stop"], "cards:", len(out["cards"]), "pages:", len(out["pages"]), flush=True)
    return out


with ThreadPoolExecutor(4) as pool:
    outcomes = list(pool.map(work, terms))

s.write_csv(OUT / "search_cards.csv", s.CARD_COLUMNS, [row for o in outcomes for row in s.card_rows(o)]) if hasattr(s, "write_csv") else None
with (OUT / "search_reconcile.csv").open("w", newline="", encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, s.RECONCILE_COLUMNS); w.writeheader(); [w.writerow(s.reconcile_row(o, settings["card_limit"])) for o in outcomes]
print("Zyte calls this run:", count[0])
