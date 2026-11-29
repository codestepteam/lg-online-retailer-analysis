"""10월 PDP 모수(v8.1)에서 '페이지 id는 같고 접속 후 URL이 다른' 쌍 중 62쌍 엑셀에 없던 11쌍을 골라 jobs.json 으로 쓴다.
Elgiganten 6쌍, El Corte Inglés 1쌍, Darty 1쌍, Falabella 3쌍(10월에 둘 다 포함으로 남은 것). 열 주소는 글자 하나도 바꾸지 않는다.
쌍 안에서 행번호가 앞선 행을 '대표 행', 뒤 행을 '중복 후보 행'으로 부른다(11월 페이지 id 규칙을 쓰면 뒤 행이 빠진다)."""
import csv, json, re, hashlib
from collections import defaultdict
from pathlib import Path

OUT = Path(__file__).resolve().parent
SRC = OUT.parents[1] / "pdp 모수 추출/최종_20261029/PDP모수_공유용_v8.1_1P3P구분추가_25개국_35개리테일러_전체판정_55129행_20261118.csv"
PID = {
    ("Sweden", "ELGIGANTEN"): r"/(\d{4,})(?:[/?#]|$)",
    ("Spain", "ELCORTEINGLES_ELECTRONICA"): r"/(A\d+)-",
    ("France", "DARTY"): r"/ref/([A-Z]*\d+)\.html",
    ("Chile", "FALABELLA"): r"/product/(\d+)",
}
def url(r):
    """열 주소: v8.1 '접속 후 URL'. 10월에 페이지 확인 전에 제외되어 그 칸이 빈 행(Elgiganten, El Corte Inglés)은 '확인 요청 URL'."""
    return r["접속 후 URL"] or r["확인 요청 URL"]


rows = list(csv.DictReader(SRC.open(encoding="utf-8-sig", newline="")))
assert len(rows) == 55129
pairs = []
for key, pat in PID.items():
    g = defaultdict(list)
    for r in rows:
        if (r["국가"], r["리테일러"]) == key and url(r):
            m = re.search(pat, url(r))
            if m:
                g[m.group(1)].append(r)
    for pid, v in g.items():
        if len({url(x) for x in v}) < 2:
            continue
        if any("상품 번호 같음" in x["제외사유"] for x in v):  # 62쌍 엑셀에서 이미 확인한 쌍
            continue
        if any(x["제외단계"] == "④페이지없음" for x in v):
            continue
        assert len(v) == 2, (key, pid, len(v))
        a, b = sorted(v, key=lambda x: int(x["행번호"]))
        pairs.append({"retailer": key[1], "country": key[0], "page_id": pid, "rep": a["행번호"], "dup": b["행번호"]})
order = ["ELGIGANTEN", "ELCORTEINGLES_ELECTRONICA", "DARTY", "FALABELLA"]
pairs.sort(key=lambda p: (order.index(p["retailer"]), int(p["rep"])))
cnt = {r: sum(p["retailer"] == r for p in pairs) for r in order}
assert cnt == {"ELGIGANTEN": 6, "ELCORTEINGLES_ELECTRONICA": 1, "DARTY": 1, "FALABELLA": 3}, cnt
for r in order:  # 쌍 번호는 리테일러마다 1부터
    for i, p in enumerate([p for p in pairs if p["retailer"] == r], 1):
        p["pair"] = i
by = {r["행번호"]: r for r in rows}
jobs = {"source_sha256": hashlib.sha256(SRC.read_bytes()).hexdigest(), "pairs": pairs, "controls": [], "slug": [],
        "urls": {i: url(by[i]) for p in pairs for i in (p["rep"], p["dup"])}}
(OUT / "jobs.json").write_text(json.dumps(jobs, ensure_ascii=False, indent=1), encoding="utf-8")
print(cnt)
for p in pairs:
    print(p["retailer"], p["pair"], p["rep"], jobs["urls"][p["rep"]]); print(p["retailer"], p["pair"], p["dup"], jobs["urls"][p["dup"]])
