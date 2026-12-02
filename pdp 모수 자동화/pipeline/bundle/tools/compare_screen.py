"""임시: A2 이후 삭제. 묶음에서 README의 식으로 센 숫자가 lg-pipeline 대시보드 "PDP 모수 흐름" 화면 API의 도형별 숫자와 같은지 본다(읽기 전용).

  python tools/compare_screen.py <묶음 폴더> [--api http://127.0.0.1:8789] [--month 2026-11]
대응표: 화면 도형 → (묶음 단계, 숫자 종류). 묶음에만 있는 단계(d_bundle_category, d_bundle_part, d_category_path)는 화면에 없어 비교하지 않는다.
"""
import argparse
import json
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # pipeline 폴더
from bundle.bundle import FLOWS, osm_counts, read_rows, step_counts  # noqa: E402

DECISIONS = ["d_brand", "d_category", "d_keyword", "d_page", "d_accessory", "d_seller_known", "d_seller_excluded", "d_soldout", "d_duplicate"]
# 화면 제외 도형 → 그 제외를 갖는 묶음 단계
EXCLUSION_OWNER = {"x_brand": "d_brand", "x_category": "d_category", "x_keyword": "d_keyword", "x_page": "d_page", "x_accessory": "d_accessory",
                   "x_unknown_seller": "d_seller_known", "x_seller": "d_seller_excluded", "x_soldout": "d_soldout", "x_duplicate": "d_duplicate"}


def pairs(screen, counts, osm, totals):
    """(이름, 화면 값, 묶음 값) 목록."""
    out = []
    nodes = screen["nodes"]
    for node, part in [("osm_query", "count"), ("d_osm_same_url", "entering"), ("d_osm_same_url", "excluded"), ("x_osm_same_url", "count"),
                       ("d_osm_home", "entering"), ("d_osm_home", "excluded"), ("x_osm_home", "count")]:
        step = {"x_osm_same_url": "d_osm_same_url", "x_osm_home": "d_osm_home"}.get(node, node)
        key = "excluded" if part == "excluded" or node.startswith("x_") else "in"
        out.append((f"{node}.{part}", nodes[node][part], osm[step]["all"][key]))
    for scope in ("all", *FLOWS):
        pick = (lambda n: nodes[n]) if scope == "all" else (lambda n, s=scope: nodes[n]["flows"][s])
        for node in ("osm_candidates", "search_collect", "merge", "final"):
            out.append((f"{node}[{scope}].count", pick(node)["count"], counts[node][scope]["in"]))
        for node in DECISIONS:
            screen_numbers, ours = pick(node), counts[node][scope]
            out.append((f"{node}[{scope}].entering", screen_numbers["entering"], ours["in"]))
            out.append((f"{node}[{scope}].excluded", screen_numbers["excluded"], ours["excluded"]))
            out.append((f"{node}[{scope}].passed", screen_numbers["entering"] - screen_numbers["excluded"], ours["passed"]))
        for node, owner in EXCLUSION_OWNER.items():
            out.append((f"{node}[{scope}].count", pick(node)["count"], counts[owner][scope]["excluded"]))
        out.append((f"p_check_needed[{scope}].count", pick("p_check_needed")["count"], counts["p_check_needed"][scope]["check_needed"]))
        out.append((f"x_confirmed[{scope}].count", pick("x_confirmed")["count"], totals[scope]))
    out.append(("unclassified", screen["unclassified"], 0))
    return out


def main(argv):
    parser = argparse.ArgumentParser()
    parser.add_argument("bundle")
    parser.add_argument("--api", default="http://127.0.0.1:8789")
    parser.add_argument("--month", default="2026-11")
    args = parser.parse_args(argv)
    folder = Path(args.bundle)
    flow = json.loads((folder / "flow.json").read_text(encoding="utf-8"))
    osm = osm_counts(flow, json.loads((folder / "osm.json").read_text(encoding="utf-8")))
    _, rows = read_rows(folder / "rows.csv")
    counts = step_counts(flow, rows)
    totals = {"all": sum(bool(row["excluded_at"]) for row in rows), **{name: sum(bool(row["excluded_at"]) for row in rows if row["flow"] == name) for name in FLOWS}}
    with urllib.request.urlopen(f"{args.api}/api/pdp-candidate-flow?month={args.month}") as response:
        screen = json.load(response)
    compared = pairs(screen, counts, osm, totals)
    wrong = [item for item in compared if item[1] != item[2]]
    for name, theirs, ours in compared:
        print(f"{'OK ' if theirs == ours else 'NG '} {name}: 화면 {theirs} / 묶음 {ours}")
    print(f"비교 {len(compared)}개, 불일치 {len(wrong)}개")
    return 0 if not wrong else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
