"""짧게 온 4쪽만 Zyte 브라우저 방식으로 다시 받아 비교(2단계 승인 범위, 상한 400건 안)."""
import json, sys
from pathlib import Path
sys.path.insert(0, "/Users/codestepseunghee/codestep/lg-online-retailer-analysis/pdp 모수 자동화/pipeline")
src = open(sys.argv[1]).read()
exec(src.split("key = read_secret")[0].replace("OUT = Path(sys.argv[1]); OUT.mkdir(parents=True, exist_ok=True)", "OUT = None"))
key = read_secret("ZYTE_API_KEY")
D = Path(sys.argv[2])
recs = {json.loads(l)["page_key"]: json.loads(l) for l in open(D / "pages.jsonl")}
out = (D / "browser_refetch.jsonl").open("a", encoding="utf-8")
for pk in ["1|18", "7|9", "7|17", "8|4"]:
    old = recs[pk]
    status, body = s.zyte_post({"url": old["url"], "geolocation": "BE", "browserHtml": True}, key, settings["probe"]["api_url"], 180)
    html = s.page_html(body) or ""
    p = s.parse_page(html, retailer["parser"], body.get("url", old["url"]), int(pk.split("|")[1]))
    new_links = [c["link"] for c in p["cards"]]; old_links = [c["link"] for c in old["cards"]]
    print(pk, "api", status, "site", body.get("statusCode"), "| old", len(old_links), "-> browser", len(new_links), "| old⊂new:", set(old_links) <= set(new_links))
    out.write(json.dumps({"page_key": pk, "url": old["url"], "status": status, "site_status": body.get("statusCode"), **p}, ensure_ascii=False) + "\n")
