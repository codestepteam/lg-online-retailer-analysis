"""벨기에 MediaMarkt(fr) 검색어 8개 첫 쪽만 Zyte로 받는다(1단계, 사용자 승인 2026-11-30).
HTML 방식 최대 4회 -> 막히면 브라우저 방식 최대 4회. 모든 호출을 calls.jsonl에 남긴다.
"""
import json, re, sys, time
from pathlib import Path
from urllib.parse import quote

PIPE = Path("/Users/codestepseunghee/codestep/lg-online-retailer-analysis/pdp 모수 자동화/pipeline")
sys.path.insert(0, str(PIPE))
from common import read_secret  # noqa: E402
from s1b_search import zyte_post, page_html  # noqa: E402

OUT = Path(sys.argv[1])
OUT.mkdir(parents=True, exist_ok=True)
TERMS = [
    ("Refrigerator", "Refrigerator", "Réfrigérateur"),
    ("Refrigerator", "side by side refrigerator", "Frigo américain"),
    ("Refrigerator", "bottom freezer refrigerator", "Frigo-congélateur"),
    ("Washing Machine", "Washing Machine", "Lave-Linge"),
    ("Washing Machine", "front loading washing machine", "Lave-Linge frontal"),
    ("Washing Machine", "washer dryer combo", "Lave-linge séchant"),
    ("Dryer", "Dryer", "Sèche-linge"),
    ("Dryer", "heatpump dryer", "Sèche-linge pompe à chaleur"),
]
BLOCK = re.compile(r"captcha|sec-if-cpt|cf-chl|Just a moment|Access Denied|trop rapide|te snel", re.I)
API = "https://api.zyte.com/v1/extract"
key = read_secret("ZYTE_API_KEY")
calls = (OUT / "calls.jsonl").open("a", encoding="utf-8")
for i, (cat, eng, fr) in enumerate(TERMS, 1):
    url = f"https://www.mediamarkt.be/fr/search.html?query={quote(fr, safe='')}"
    done = False
    for mode_name, mode in (("http", {"httpResponseBody": True}), ("browser", {"browserHtml": True})):
        for attempt in range(1, 5):
            status, body = zyte_post({"url": url, "geolocation": "BE", **mode}, key, API, 180)
            html = page_html(body)
            problem = "no html" if html is None else ("site %s" % body.get("statusCode") if (body.get("statusCode") or 200) >= 400 else ("block" if len(html) < 60000 and BLOCK.search(html) else ""))
            calls.write(json.dumps({"i": i, "fr": fr, "mode": mode_name, "attempt": attempt, "api_status": status, "site_status": body.get("statusCode"), "final_url": body.get("url"), "size": len(html or ""), "problem": problem}, ensure_ascii=False) + "\n")
            calls.flush()
            print(i, fr, mode_name, attempt, status, body.get("statusCode"), len(html or ""), problem or "OK", flush=True)
            if not problem:
                (OUT / f"{i:02d}_{mode_name}.html").write_text(html, encoding="utf-8")
                (OUT / f"{i:02d}_meta.json").write_text(json.dumps({"cat": cat, "eng": eng, "fr": fr, "url": url, "final_url": body.get("url"), "mode": mode_name}, ensure_ascii=False), encoding="utf-8")
                done = True
                break
            time.sleep(2)
        if done:
            break
