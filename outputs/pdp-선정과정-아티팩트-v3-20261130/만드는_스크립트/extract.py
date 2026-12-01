"""11월 PDP 모수 회차(v3) 자료에서 리테일러별 흐름도용 숫자와 예시를 뽑는다. 읽기만 한다.

사용: python3 extract.py <runs/2026-11 폴더> <공유본 v3을 CSV로 바꾼 파일> <출력 data.json>
화면에 보이는 사유, 메모, 판매자 근거 글자는 공유본 v3에 적힌 글자를 쓴다(내부판 작업 메모 대신).
"""
import csv, json, re, sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from steps import step as seller_step

RUN, SHARE, OUT = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
csv.field_size_limit(10**9)


def rows(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def short(s, n=90):
    s = " ".join((s or "").split())
    return s if len(s) <= n else s[:n - 1] + "…"


def jsonl(path, key):
    out = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                p = json.loads(line)
                out[p[key]] = p
    return out


# 공유본과 같은 글자 바꾸기(output.json share_wording, share_wording_patterns)
SPEC = json.load(open(RUN / "config/output.json"))


def wording(value, column):
    value = value or ""
    for old, new in SPEC["share_wording"].items():
        value = value.replace(old, new)
    for item in SPEC["share_wording_patterns"]:
        if column in item.get("columns", []):
            value = re.sub(item["pattern"], item["replace"], value)
    return value


targets = json.load(open(RUN / "config/targets.json"))["targets"]
step1 = rows(RUN / "judgments/step1.csv")
final = rows(next((RUN / "final").glob("전체판정_내부_*.csv")))
share = rows(SHARE)
assert len(step1) == len(final) == len(share), (len(step1), len(final), len(share))
for a, b, c in zip(step1, final, share):  # 세 파일은 줄 순서가 같다(행번호만 다시 매김)
    assert a["URL"] == b["URL"] == c["확인 요청 URL"] and a["상품명"] == b["상품명"]
    assert b["행번호"] == c["행번호"]
TRIPLES = list(zip(step1, final, share))

sellers = {r["요청URL"]: r for r in rows(RUN / "judgments/sellers.csv")}
manual_urls = {r["요청URL"] for r in rows(RUN / "judgments/sellers_manual.csv")}
FNS = json.load(open(RUN / "config/retailer_rules.json"))["sellers"]["functions"]
pages = jsonl(RUN / "judgments/pages.jsonl", "url")
tries = {u: p.get("tries", []) for u, p in jsonl(RUN / "logs/s3_pages_fetch.jsonl", "url").items()}

spages_base = jsonl(RUN / "logs/search_pages.jsonl", "page_key")
spages_2000 = jsonl(RUN / "logs/search_pages_v3_2000.jsonl", "page_key")
reconcile = rows(RUN / "candidates/search_reconcile.csv")
failures = rows(RUN / "candidates/search_failures.csv")
manual_cards = rows(RUN / "candidates/search_cards_manual.csv")
auto_cards = Counter(r["엑셀행번호"] for r in rows(RUN / "candidates/search_cards.csv"))
osm_report = {}
for line in open(RUN / "candidates/osm_date_report.md", encoding="utf-8"):
    cells = [c.strip() for c in line.strip().strip("|").split("|")]
    if len(cells) == 8 and cells[2][:4] == "2026":
        osm_report[(cells[0], cells[1])] = {"req": cells[2], "sel": cells[3], "lag": cells[4], "why": cells[5], "audit": int(cells[6]), "cand": int(cells[7])}
osm_cands = rows(RUN / "candidates/osm_candidates.csv")
osm_audit = Counter()
with open(RUN / "candidates/osm_audit.jsonl", encoding="utf-8") as f:
    for line in f:
        if line.strip():
            a = json.loads(line)
            if a["RESULT_STATUS"] == "제외":
                assert a["EXCLUSION_REASON"].endswith("동일 URL 중복"), a["EXCLUSION_REASON"]
            else:
                assert a["RESULT_STATUS"] == "포함"
            osm_audit[(a["CNTRY"], a["RTLR_NAME"].strip(), a["RESULT_STATUS"])] += 1
search_terms = json.load(open(RUN / "config/search_terms.json"))["terms"]
alias = json.load(open(RUN / "config/s0_input.json"))["country_alias"]


def cn(c):
    c = (c or "").strip()
    return alias.get(c, c)


def term_pages(row_no, expected, cap):
    """검색어 하나의 페이지 기록. 상한 2,000으로 다시 받은 검색어는 새 기록 파일에서, 나머지는 처음 기록 파일에서 읽는다.
    같은 검색어에 수집 방식이 다른 기록이 섞여 있으면 search_reconcile.csv의 확인페이지수와 수가 같은 묶음을 쓴다."""
    source = spages_2000 if cap == "2000" else spages_base
    groups = defaultdict(list)
    for k, p in source.items():
        parts = k.split("|")
        if parts[0] == row_no:
            groups[parts[2] if len(parts) > 2 else ""].append((int(parts[1]), p))
    if not groups:
        return [], False
    exact = [g for g in groups.values() if len(g) == expected]
    chosen = exact[0] if len(exact) == 1 else max(groups.values(), key=len)
    return sorted(chosen, key=lambda x: x[0]), len(exact) == 1


def s2_node(reason):
    if reason.startswith("대상 브랜드 이름 없음") or reason.startswith("대상 브랜드 아님("):
        return "brand"
    if reason.startswith("상품명 맨 앞 브랜드"):
        return "lead_brand"
    if reason.startswith("식기세척기는 스페인만"):
        return "dishwasher"
    if re.search(r"상품명 약어\)|상품명 맨 앞 단어\)|상품명 단어\)", reason):
        return "name_code"
    if "주소 분류" in reason:
        return "url_cat"
    if "OSM 상품명에 대상 제품군 단어 없음" in reason:
        return "osm_neg"
    if reason.startswith("대상 제품군 아님("):
        return "cat_neg"
    if reason.endswith("(제외키워드 시트)"):
        return "keyword"
    if reason.startswith("URL에 "):
        return "url_rule"
    raise KeyError("S2 사유를 모름: " + reason)


def s5_node(r):
    """S2를 통과한 행이 최종 판정에서 끝난 칸."""
    st, why, memo, kind, page = r["제외단계"], r["제외사유"], r["메모"] or "", r["판매자구분"], r["페이지상태"]
    if r["판정"] == "제외":
        if st == "④중복":
            return "dup2"
        if st == "④페이지없음" and page.startswith("없음"):
            return "page_none"
        if st == "④영구품절" and page == "영구품절":
            return "page_perm"
        if st in ("④페이지없음", "④영구품절") and kind == "확인불가":
            return "unknown_rule"
        if st in ("④품절", "④판매중단") and page in ("품절", "판매중단"):
            return "page_soldout"
        if st == "③리리부" and why.startswith("부품(리테일러 카테고리가 액세서리"):
            return "accessory"
        if st == "③리리부" and kind in ("외부판매자", "브랜드공식점", "리퍼·중고"):
            return "seller_out"
        if st in ("①브랜드", "②제품군"):
            return "recheck"
        raise KeyError(f"S5 제외를 모름: {r['리테일러']} {st} {why} {kind} {page}")
    if r["판정"] == "확인 필요":
        return "check"
    if "EY 검토 기준 포함" in memo:
        return "exception"
    assert kind == "직판" and page == "정상", (r["리테일러"], kind, page, memo)
    return "keep"


def clean_reason(text):
    """'대표 행 123' 같은 행마다 다른 숫자를 묶어 사유별 합계를 낸다."""
    return re.sub(r"대표 행 \d+", "대표 행 번호", text)


data = []
for t in targets:
    country, retailer = t["country"], t["retailer"]
    key = (country, retailer)
    mine = [x for x in TRIPLES if (x[0]["국가"], x[0]["리테일러"]) == key]
    assert mine, key
    flow = mine[0][0]["흐름"]
    rec = {"country": country, "retailer": retailer, "flow": flow, "n": len(mine)}

    # 입력 단계
    if flow == "OSM":
        rep = next(v for (c, r), v in osm_report.items() if cn(c) == country and r == retailer)
        divs = Counter(r["DIV"] for r in osm_cands if cn(r["CNTRY"]) == country and r["RTLR_NAME"].strip() == retailer)
        assert sum(divs.values()) == rep["cand"] == len(mine), (key, sum(divs.values()), rep["cand"], len(mine))
        dup = sum(v for (c, r, s), v in osm_audit.items() if cn(c) == country and r == retailer and s == "제외")
        kept = sum(v for (c, r, s), v in osm_audit.items() if cn(c) == country and r == retailer and s == "포함")
        assert dup + kept == rep["audit"] and kept >= rep["cand"], (key, dup, kept, rep)
        rec["osm"] = {**rep, "divs": dict(divs), "dup": dup, "kept": kept, "home": kept - rep["cand"]}
    else:
        st = {str(x["excel_row"]): x for x in search_terms}
        man = Counter(r["엑셀행번호"] for r in manual_cards if (cn(r["국가"]), r["리테일러"]) == key)
        used = Counter((a["엑셀행번호"], a["출처파일"]) for a, _, _ in mine)
        terms = []
        for rc in [r for r in reconcile if (cn(r["국가"]), r["리테일러"]) == key]:
            row_no = rc["엑셀행번호"]
            plist, exact = term_pages(row_no, int(rc["확인페이지수"] or 0), rc["상한"])
            first = plist[0][1] if plist and plist[0][0] == 1 else None
            sample = [{"n": short(c["name"], 80), "ad": c["ad"]} for c in (first or {}).get("cards", [])[:3]]
            terms.append({"row": row_no, "kw": rc["J열검색어"], "cat": rc["F열제품군"], "en": st.get(row_no, {}).get("english", ""),
                          "shown": rc["최종표시전체수"], "saved": int(rc["최종저장카드수"] or 0), "cap": int(rc["상한"]),
                          "auto": used[(row_no, "search_cards.csv")], "man": used[(row_no, "search_cards_manual.csv")],
                          "pages": [[n, len(p.get("cards", [])), p.get("attempts", 1), bool(p.get("ok", True))] for n, p in plist],
                          "pages_exact": exact, "npages": int(rc["확인페이지수"] or 0),
                          "done": rc["완료구분"], "result": rc["대조결과"],
                          "start": (first or {}).get("url", ""), "arrive": (first or {}).get("final_url", ""), "sample": sample})
            assert used[(row_no, "search_cards.csv")] == auto_cards[row_no], (key, row_no)
            assert used[(row_no, "search_cards_manual.csv")] == man[row_no], (key, row_no)
        terms.sort(key=lambda x: int(x["row"]))
        fails = [{"row": r["엑셀행번호"], "kw": r["검색어"]} for r in failures if (cn(r["국가"]), r["리테일러"]) == key]
        cards = sum(1 for a, _, _ in mine if a["출처파일"] == "search_cards.csv")
        mcards = sum(1 for a, _, _ in mine if a["출처파일"] == "search_cards_manual.csv")
        assert cards + mcards == len(mine) == sum(x["auto"] + x["man"] for x in terms), key
        rec["search"] = {"terms": terms, "fails": fails, "cards": cards, "manual_cards": mcards}

    # S2
    s2 = defaultdict(lambda: {"c": 0, "reasons": Counter(), "ex": []})
    passed, memo_count, check = [], Counter(), 0
    for a, b, c in mine:
        if a["판정"] == "제외":
            assert b["판정"] == "제외" and (a["제외단계"], a["제외사유"]) == (b["제외단계"], b["제외사유"])
            node = s2[s2_node(a["제외사유"])]
            node["c"] += 1
            node["reasons"][c["제외사유"]] += 1
            if len(node["ex"]) < 2:
                node["ex"].append({"n": short(c["상품명"]), "u": c["확인 요청 URL"], "why": c["제외사유"], "no": c["행번호"]})
        else:
            passed.append((a, b, c))
            check += a["판정"] == "확인 필요"
            for m in filter(None, (a["메모"] or "").split("; ")):
                memo_count[wording(m, "메모")] += 1
    rec["s2"] = {"nodes": {k: {"c": v["c"], "reasons": v["reasons"].most_common(4), "kinds": len(v["reasons"]), "ex": v["ex"]} for k, v in s2.items()},
                 "pass": len(passed), "check": check, "memo": memo_count.most_common(5)}

    # S3
    urls, seen = [], set()
    for a, _, _ in passed:
        if a["URL"] not in seen:
            seen.add(a["URL"])
            urls.append(a["URL"])
    status, method, escal, browser_first, ex3 = Counter(), Counter(), 0, 0, defaultdict(list)
    for u in urls:
        p = pages[u]  # 통과한 주소는 모두 페이지 기록이 있어야 한다
        status[p["status"]] += 1
        method[p["method"]] += 1
        tr = tries.get(u, [])
        if p["method"] != "manual":
            escal += len(tr) >= 2
            browser_first += bool(tr) and tr[0]["method"] == "zyte_browser"
        if len(ex3[p["status"]]) < 2:
            ex3[p["status"]].append({"n": short(p.get("title", ""), 80), "u": u, "f": p.get("final_url", "") if p.get("final_url") != u else "", "path": short(p.get("category_path", ""), 90)})
    paths = Counter(pages[u].get("category_path", "") for u in urls)
    rec["s3"] = {"urls": len(urls), "status": dict(status), "method": dict(method), "escal": escal, "browser_first": browser_first,
                 "ex": dict(ex3), "path_read": sum(c for p, c in paths.items() if p), "paths": [[short(p, 90), c] for p, c in paths.most_common(4) if p]}

    # S4: 판매자를 읽은 페이지(상태가 정상, 품절, 판매중단인 것)
    kinds, top, ex4 = Counter(), Counter(), defaultdict(list)
    steps, manual_kinds = defaultdict(Counter), Counter()
    fn = FNS[country + "|" + retailer]
    for u in urls:
        s = sellers.get(u)
        if not s:
            assert pages[u]["status"] not in ("정상", "품절", "판매중단"), (u, pages[u]["status"])
            continue
        kinds[s["판매자구분"]] += 1
        top[s["판매자"] or "(이름 없음)"] += 1
        if u in manual_urls:
            manual_kinds[s["판매자구분"]] += 1
            if fn == "lazada":  # 이 함수는 늘 확인불가를 내고, 그 뒤 직접 확인한 값이 덮어쓴다
                steps[0]["확인불가"] += 1
        else:
            steps[seller_step(fn, s["판매자구분"], s["근거"])][s["판매자구분"]] += 1
        if len(ex4[s["판매자구분"]]) < 2:
            ex4[s["판매자구분"]].append({"s": s["판매자"], "u": u, "why": short(wording(s["근거"], "판매자근거"), 160)})
    rec["s4"] = {"kinds": dict(kinds), "top": top.most_common(5), "ex": dict(ex4), "manual": sum(manual_kinds.values()), "n": sum(kinds.values()),
                 "steps": {str(k): dict(v) for k, v in steps.items()}, "manual_kinds": dict(manual_kinds), "fn": fn}

    # S5
    s5 = defaultdict(lambda: {"c": 0, "reasons": Counter(), "ex": []})
    for a, b, c in passed:
        node = s5[s5_node(b)]
        node["c"] += 1
        if b["판정"] == "제외":
            why = clean_reason(c["제외사유"])
        elif "EY 검토 기준 포함" in (c["메모"] or ""):
            why = re.search(r"EY 검토 기준 포함: [^;]*", c["메모"]).group(0)
        elif b["판정"] == "확인 필요":
            why = "; ".join(m for m in (c["메모"] or "").split("; ") if m)
        else:
            why = c["판매자구분"]
        node["reasons"][why] += 1
        if len(node["ex"]) < 2:
            node["ex"].append({"n": short(c["상품명"]), "u": c["확인 요청 URL"], "why": c["제외사유"] or why, "s": c["판매자"], "k": c["판매자구분"], "p": c["페이지 접속 확인 결과"], "no": c["행번호"]})
    rec["s5"] = {k: {"c": v["c"], "reasons": v["reasons"].most_common(4), "kinds": len(v["reasons"]), "ex": v["ex"]} for k, v in s5.items()}

    # S6: 공유본 v3
    sh = [c for _, _, c in mine]
    stage = Counter(c["제외단계"] for c in sh if c["모수 포함 여부"] == "제외")
    rec["s6"] = {"rows": len(sh), "inc": sum(c["모수 포함 여부"] == "포함" for c in sh), "stage": dict(stage),
                 "sale": dict(Counter(c["판매구분(1P/3P)"] for c in sh if c["모수 포함 여부"] == "포함"))}
    data.append(rec)

OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
print(len(data), "retailers", OUT.stat().st_size, "bytes")
