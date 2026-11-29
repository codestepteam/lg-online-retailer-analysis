"""판정, values.csv, 리테일러별 엑셀을 한 번에 만든다.

실행: python make_excels.py [리테일러 ...]   (빼면 수집이 끝난 리테일러 전부)
앞 단계: extract_values.py (raw 원본 → extracted 값)
"""
import csv
import json
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from extract_values import FIELDS  # noqa: E402
import judge as J  # noqa: E402
import build_excel as B  # noqa: E402
import texts_pid as T  # noqa: E402

LABEL = dict(FIELDS)
ORDER = ["ELGIGANTEN", "ELCORTEINGLES_ELECTRONICA", "DARTY", "FALABELLA"]


def judge_retailer(ret, jobs, src):
    records, verdicts, need = [], [], []
    for p in [p for p in jobs["pairs"] if p["retailer"] == ret]:
        res = J.judge_pair(p["rep"], p["dup"])
        need += res["need"]
        verdicts.append((p, res))
        ua, ub = jobs["urls"][p["rep"]], jobs["urls"][p["dup"]]
        arr = J.arrival_note(res, p["rep"], p["dup"])
        records.append(J.row_record(src[p["rep"]], p, "대표 행", res["a"], res["b"], res, ub, ua, arr, res["ra"], res["rb"]))
        records.append(J.row_record(src[p["dup"]], p, "중복 후보 행", res["b"], res["a"], res, ua, ub, arr, res["rb"], res["ra"]))
    return records, verdicts, need


def collected(ret, jobs):
    return all(J.load(f"{J.MAIN}-{p[k]}") is not None for p in jobs["pairs"] if p["retailer"] == ret for k in ("rep", "dup"))


def main():
    jobs = json.loads((HERE / "jobs.json").read_text(encoding="utf-8"))
    src = {r["행번호"]: r for r in csv.DictReader(J.SRC.open(encoding="utf-8-sig", newline=""))}
    want = [a for a in sys.argv[1:] if not a.startswith("-")] or [r for r in ORDER if collected(r, jobs)]
    all_records, result = [], {}
    for ret in ORDER:
        if ret not in want:
            continue
        records, verdicts, need = judge_retailer(ret, jobs, src)
        tally = Counter(res["verdict"] for _, res in verdicts)
        result[ret] = {"tally": dict(tally), "need": need,
                       "not_same": [{"pair": p["pair"], "rep": p["rep"], "dup": p["dup"], "verdict": res["verdict"],
                                     "diff": [LABEL[k] for k in res["diff"]], "reason": res["reason"]} for p, res in verdicts if res["verdict"] != "같음"],
                       "arrival": [r["두 주소의 도착 주소"] for r in records if r["역할"] == "대표 행"]}
        print(ret, dict(tally), "| 필요:", need)
        for n in result[ret]["not_same"]:
            print("   ", n)
        if "--no-excel" not in sys.argv and not need:
            tx = T.texts_for(ret, len(verdicts))
            summary = T.compose(ret, verdicts, records)
            xlsx = HERE / T.R[ret]["file"]
            B.build(records, summary, xlsx, tx, tx["place_label"])
            print("   엑셀", xlsx.name, round(xlsx.stat().st_size / 1e6, 2), "MB")
        all_records += records
    with (HERE / "values.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(all_records[0].keys()))
        w.writeheader()
        w.writerows(all_records)
    (HERE / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
