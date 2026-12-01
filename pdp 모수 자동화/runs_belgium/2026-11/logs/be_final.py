import csv, json, sys, collections
from pathlib import Path
D = Path(sys.argv[1])
TERMS = {1:("Refrigerator","Refrigerator","Réfrigérateur"),2:("Refrigerator","side by side refrigerator","Frigo américain"),3:("Refrigerator","bottom freezer refrigerator","Frigo-congélateur"),4:("Washing Machine","Washing Machine","Lave-Linge"),5:("Washing Machine","front loading washing machine","Lave-Linge frontal"),6:("Washing Machine","washer dryer combo","Lave-linge séchant"),7:("Dryer","Dryer","Sèche-linge"),8:("Dryer","heatpump dryer","Sèche-linge pompe à chaleur")}
pages = {json.loads(l)["page_key"]: json.loads(l) for l in open(D/"pages.jsonl")}
fix = {json.loads(l)["page_key"]: json.loads(l) for l in open(D/"browser_refetch.jsonl")}
rows, summary = [], []
for t,(cat,eng,kw) in TERMS.items():
    keys = sorted([k for k in pages if k.split("|")[0]==str(t)], key=lambda k:int(k.split("|")[1]))
    seen, n, total = set(), 0, None
    for k in keys:
        p = pages[k]; cards = (fix[k]["cards"] if k in fix else p["cards"])
        total = p["total"] or total
        for c in cards:
            if c["link"] in seen: continue
            seen.add(c["link"]); n += 1
            rows.append({"제품군":cat,"영어검색어":eng,"검색어(FR)":kw,"페이지":int(k.split("|")[1]),"카드순번":n,"상품명":c["name"],"카드PDP링크":c["link"],"광고여부":c["ad"],"표시된전체수":p["total_display"],"수집방식":"zyte_browser" if k in fix else "zyte_html","검색결과URL":p["final_url"],"수집시각":p["collected_at"]})
    summary.append((kw,total,n))
with open(D/"search_cards_final.csv","w",newline="",encoding="utf-8-sig") as f:
    w=csv.DictWriter(f,list(rows[0])); w.writeheader(); w.writerows(rows)
for s in summary: print(s)
