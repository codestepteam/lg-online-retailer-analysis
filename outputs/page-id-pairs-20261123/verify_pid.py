"""끝 검증. 하나라도 어긋나면 '실패'를 출력한다. 62쌍 폴더의 verify.py를 리테일러별 엑셀 4개에 맞게 고친 것.

검증 2: 엑셀 행 시트의 모든 칸 = values.csv, v8.1 열 = v8.1 원본, raw 원본에서 다시 뽑은 값 = values.csv 원문, 연 주소 = 열어 본 URL
검증 3: 행 수와 쌍 수가 jobs.json과 같음, 쌍마다 대표 행 1과 중복 후보 행 1, 두 행의 페이지 id가 같고 열어 본 URL이 다름, 그림 링크가 같은 행번호 자리로 감
검증 4: 스크린샷이 행마다 있고 전체 페이지 그림의 높이가 수집 기록과 같음, 그림 맨 위에서 상품명이 글자로 읽힘(ocr 인자 있을 때)
검증 6: 요약 시트의 판정 숫자가 행 시트와 같음
"""
import csv, gzip, json, re, subprocess, sys
from collections import Counter
from pathlib import Path
from openpyxl import load_workbook

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import extract_values as X
import judge as J
import build_excel as B
import texts_pid as T

fails = []


def check(name, ok, detail=""):
    print(("통과" if ok else "실패"), "|", name, "|", detail)
    if not ok:
        fails.append(name)


def raw_payload(name):
    for d in ("raw", "raw2"):
        f = HERE / d / f"{name}.json.gz"
        if f.exists():
            return json.loads(gzip.open(f, "rt", encoding="utf-8").read())
        f = HERE / d / f"{name}.json"
        if f.exists():
            return json.loads(f.read_text(encoding="utf-8"))
    return None


def main():
    jobs = json.loads((HERE / "jobs.json").read_text(encoding="utf-8"))
    src = {r["행번호"]: r for r in csv.DictReader(J.SRC.open(encoding="utf-8-sig", newline=""))}
    allvals = list(csv.DictReader((HERE / "values.csv").open(encoding="utf-8-sig", newline="")))
    ocr = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    for ret in ["ELGIGANTEN", "ELCORTEINGLES_ELECTRONICA", "DARTY", "FALABELLA"]:
        print("==", ret)
        pairs = [p for p in jobs["pairs"] if p["retailer"] == ret]
        vals = [v for v in allvals if v["리테일러"] == ret]
        xlsx = HERE / T.R[ret]["file"]
        if not xlsx.exists():
            check(f"{ret} 엑셀 있음", False, xlsx.name)
            continue
        wb = load_workbook(xlsx)
        n = len(pairs) * 2
        check(f"{ret} 시트 4개", wb.sheetnames == ["요약", f"{n}행", "스크린샷", "검사 방법"], str(wb.sheetnames))
        ws = wb[f"{n}행"]
        head = [c.value for c in ws[1]]
        rows = [list(r) for r in ws.iter_rows(min_row=2)]
        g = lambda r, name: r[head.index(name)].value
        # 검증 3
        check(f"{ret} 3 행 수 {n}", len(rows) == n == len(vals), f"엑셀 {len(rows)}, values.csv {len(vals)}")
        ids = [str(g(r, "v8.1 행번호")) for r in rows]
        want_ids = [x for p in pairs for x in (p["rep"], p["dup"])]
        check(f"{ret} 3 행번호와 순서가 jobs.json과 같음", ids == want_ids, str(ids))
        okp = True
        for i, p in enumerate(pairs):
            a, b = rows[2 * i], rows[2 * i + 1]
            if not (g(a, "쌍 번호") == g(b, "쌍 번호") == p["pair"] and g(a, "역할") if "역할" in head else True):
                okp = False
            if not (str(g(a, "주소 속 페이지 id")) == str(g(b, "주소 속 페이지 id")) == p["page_id"] and g(a, "열어 본 URL") != g(b, "열어 본 URL")):
                okp = False
                print("   쌍 구성 문제", p)
            if g(a, "열어 본 URL") != jobs["urls"][p["rep"]] or g(b, "열어 본 URL") != jobs["urls"][p["dup"]]:
                okp = False
                print("   열어 본 URL이 jobs.json과 다름", p)
        check(f"{ret} 3 쌍마다 페이지 id 같고 주소 다름, 열어 본 URL = v8.1 값", okp)
        # 검증 2
        mism = 0
        for r, v in zip(rows, vals):
            for name, cell in zip(head, r):
                if name == "스크린샷":
                    continue
                got = "" if cell.value is None else str(cell.value)
                if got != v[name]:
                    mism += 1
                    if mism <= 5:
                        print("   칸 불일치", v["v8.1 행번호"], name, repr(got[:60]), repr(v[name][:60]))
            s = src[v["v8.1 행번호"]]
            for name in ("리테일러", "국가", "브랜드", "제품코드", "모수 포함 여부", "제외단계", "제외사유"):
                if v[name] != s[name]:
                    mism += 1
                    print("   v8.1 불일치", v["v8.1 행번호"], name)
            if v["열어 본 URL"] != (s["접속 후 URL"] or s["확인 요청 URL"]):
                mism += 1
                print("   열어 본 URL이 v8.1과 다름", v["v8.1 행번호"])
        check(f"{ret} 2 엑셀 모든 칸 = values.csv, v8.1 열 = v8.1 원본", mism == 0, f"불일치 {mism}건")
        re_m = 0
        for v in vals:
            name = Path(v["원본 자료 파일"]).name.replace(".json", "")
            p = raw_payload(name)
            if p is None:
                re_m += 1
                print("   원본 없음", name)
                continue
            e = X.extract(p)
            for k, label in X.FIELDS:
                if v[label] in ("확인 못 함", "Product not available"):
                    continue
                if e["values"][k] != v[f"원문 {label}"].split("\n[2차] ")[0]:
                    re_m += 1
                    print("   다시 뽑은 값 불일치", name, label)
            if p["requested_url"] != v["열어 본 URL"]:
                re_m += 1
                print("   연 주소가 열어 본 URL과 다름", name)
            if p["final_url"] != v["이번에 열었을 때 도착한 주소"]:
                re_m += 1
                print("   도착 주소 불일치", name)
        check(f"{ret} 2 raw 원본에서 다시 뽑은 값 = values.csv 원문, 연 주소와 도착 주소 = 원본 기록", re_m == 0, f"불일치 {re_m}건")
        # 검증 4
        missing = [v["v8.1 행번호"] for v in vals if not (B.SHOTS / Path(v["스크린샷 파일"]).name).exists()]
        check(f"{ret} 4 스크린샷 파일이 행마다 있음", not missing, str(missing))
        from PIL import Image
        Image.MAX_IMAGE_PIXELS = None
        hbad = []
        for v in vals:
            nm = Path(v["스크린샷 파일"]).stem
            meta = B.SHOTS / f"{nm}.full.json"
            im = B.SHOTS / f"{nm}.jpg"
            if meta.exists() and im.exists():
                info = json.loads(meta.read_text())
                if Image.open(im).size != (info["width"], info["height"]):
                    hbad.append(nm)
            else:
                hbad.append(nm)
        check(f"{ret} 4 전체 페이지 그림 크기 = 수집 때 잰 폭과 높이", not hbad, str(hbad))
        if ocr and ocr.exists():
            tmp = HERE / "_ocr_top"
            tmp.mkdir(exist_ok=True)
            files = []
            for v in vals:
                f = B.SHOTS / Path(v["스크린샷 파일"]).name
                im = Image.open(f)
                im.crop((0, 0, im.size[0], min(1600, im.size[1]))).convert("RGB").save(tmp / f.name, quality=90)
                files.append(str(tmp / f.name))
            out = subprocess.run([str(ocr)] + files, capture_output=True, text=True).stdout
            texts = {Path(l.split("\t")[1]).name: l.split("\t", 2)[2] for l in out.splitlines() if l.startswith("##FILE")}
            low = lambda s: re.sub(r"[^a-z0-9áéíóúñüåäöèàç]+", " ", s.lower())
            bad = []
            for v in vals:
                t = low(texts.get(Path(v["스크린샷 파일"]).name, ""))
                words = [w for w in low(v["4. 상품명"]).split() if len(w) >= 3]
                hit = sum(w in t for w in words) / max(1, len(words))
                if hit < 0.8:
                    bad.append((v["v8.1 행번호"], round(hit, 2)))
            check(f"{ret} 4 그림 맨 위에서 상품명 낱말 80% 이상이 글자로 읽힘", not bad, str(bad))
        wsS = wb["스크린샷"]
        link_bad = 0
        for r, v in zip(rows, vals):
            cell = r[head.index("스크린샷")]
            loc = (cell.hyperlink.location if cell.hyperlink else "") or ""
            m = re.search(r"!([A-Z]+\d+)$", loc)
            if not m or v["v8.1 행번호"] not in str(wsS[m.group(1)].value):
                link_bad += 1
        check(f"{ret} 3 행 시트의 그림 링크가 스크린샷 시트의 같은 행번호 자리로 감", link_bad == 0, f"어긋남 {link_bad}")
        # 검증 6
        verdicts = Counter(g(r, "쌍 판정") for r in rows[::2])
        summ = {str(r[0].value): str(r[1].value) for r in wb["요약"].iter_rows() if r[0].value}
        want = f"같음 {verdicts.get('같음', 0)}쌍, 다름 {verdicts.get('다름', 0)}쌍, 확인 못 함 {verdicts.get('확인 못 함', 0)}쌍, 합계 {len(pairs)}쌍"
        check(f"{ret} 6 요약 시트 판정 숫자 = 행 시트", summ.get("쌍 판정") == want, f"{summ.get('쌍 판정')} / {want}")
    print("실패 항목:", fails if fails else "없음")


if __name__ == "__main__":
    main()
