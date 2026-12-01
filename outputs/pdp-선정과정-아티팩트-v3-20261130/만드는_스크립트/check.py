"""data.json 숫자를 요약표(summary.csv), 공유본, 질문 목록과 대조한다."""
import csv, json, sys
from collections import Counter
S, RUN = sys.argv[1], sys.argv[2]
d = json.load(open(S + "/data.json"))
kinds = json.load(open(S + "/tree_kinds.json"))
summ = {(r["국가"], r["리테일러"]): r for r in csv.DictReader(open(RUN + "/final/summary.csv", encoding="utf-8-sig"))}
bad = 0
def fail(*a):
    global bad; bad += 1; print("MISMATCH", *a)
tot = Counter()
for r in d:
    k = (r["country"], r["retailer"]); s = summ[k]
    s2 = sum(v["c"] for v in r["s2"]["nodes"].values()); s5 = sum(v["c"] for v in r["s5"].values())
    inc = sum(r["s5"].get(x, {}).get("c", 0) for x in ("keep", "check", "exception"))
    if s2 + r["s2"]["pass"] != r["n"]: fail(k, "S2 합")
    if s5 != r["s2"]["pass"]: fail(k, "S5 합", s5, r["s2"]["pass"])
    if inc != r["s6"]["inc"]: fail(k, "포함", inc, r["s6"]["inc"])
    if r["n"] != int(s["전체"]) or r["s6"]["rows"] != r["n"]: fail(k, "전체")
    if r["s5"].get("keep", {}).get("c", 0) + r["s5"].get("exception", {}).get("c", 0) != int(s["남김"]): fail(k, "남김", s["남김"])
    if r["s5"].get("check", {}).get("c", 0) != int(s["확인 필요"]): fail(k, "확인 필요")
    for col in ("①브랜드", "②제품군", "③리리부", "④페이지없음", "④영구품절", "④품절", "④판매중단", "④중복"):
        if r["s6"]["stage"].get(col, 0) != int(s[col]): fail(k, col, r["s6"]["stage"].get(col, 0), s[col])
    if sum(r["s6"]["sale"].values()) != r["s6"]["inc"]: fail(k, "판매구분 합")
    # S3, S4
    s3 = r["s3"]
    if sum(s3["status"].values()) != s3["urls"] or sum(s3["method"].values()) != s3["urls"]: fail(k, "S3 합")
    read = sum(v for st, v in s3["status"].items() if st in ("정상", "품절", "판매중단"))
    s4 = r["s4"]
    if s4["n"] != read: fail(k, "S4 읽은 수", s4["n"], read)
    if sum(sum(v.values()) for v in s4["steps"].values()) != s4["n"] - (0 if s4["fn"] == "lazada" else s4["manual"]): fail(k, "S4 갈래 합")
    if sum(s4["manual_kinds"].values()) != s4["manual"] or sum(s4["kinds"].values()) != s4["n"]: fail(k, "S4 합")
    if r["flow"] == "OSM":
        o = r["osm"]
        if o["dup"] + o["kept"] != o["audit"] or o["kept"] - o["home"] != o["cand"] or o["cand"] != r["n"]: fail(k, "OSM 합")
        tot["osm_dup"] += o["dup"]; tot["osm_home"] += o["home"]; tot["osm_audit"] += o["audit"]; tot["osm_cand"] += o["cand"]
    tree = kinds[s4["fn"]]
    for idx, got in s4["steps"].items():
        if not idx.isdigit(): continue
        on, kind = tree[int(idx)]
        if on in ("fork",): fail(k, "갈래 번호가 fork", idx)
        allowed = {kind} if kind else set()
        fn = s4["fn"]
        if on == "note": allowed = {"직판", "외부판매자", "리퍼·중고", "브랜드공식점"}
        if fn == "mediamarkt_screen" and idx == "7": allowed = {"외부판매자", "리퍼·중고", "브랜드공식점"}
        if fn == "momo" and idx == "4": allowed = {"직판", "리퍼·중고"}
        if fn == "liverpool" and idx == "4": allowed = {"외부판매자", "브랜드공식점"}
        if set(got) - allowed: fail(k, "갈래 구분 어긋남", fn, idx, got, allowed)
    if r["flow"] == "검색":
        for t in r["search"]["terms"]:
            if not t["pages_exact"] and t["npages"]: print("  쪽 기록 수 다름", k, t["row"], t["kw"], "기록", len(t["pages"]), "대조표", t["npages"], t["done"])
            if t["auto"] + t["man"] != t["saved"]: print("  저장 수 다름", k, t["row"], t["kw"], "자동", t["auto"], "수동", t["man"], "대조표 저장", t["saved"])
    tot["rows"] += r["n"]; tot["inc"] += r["s6"]["inc"]
    for kk, v in r["s6"]["stage"].items(): tot[kk] += v
print(dict(tot)); print("문제", bad)
