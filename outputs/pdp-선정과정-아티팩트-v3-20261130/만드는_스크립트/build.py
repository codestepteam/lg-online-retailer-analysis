"""틀(head.html + body.html)에 자료를 끼워 EY용과 내부용 두 파일을 만든다."""
import json, sys, re
S, C = sys.argv[1], sys.argv[2]
old = open(f"{S}/template.html", encoding="utf-8").read()
css = old[old.index("<link rel=\"preconnect\""):old.index("</style>") + len("</style>")]
css = css.replace('content:"사람 손 "', 'content:"직접 확인 "')
css = css.replace("</style>", """.total{margin:14px 0 0;font-size:13.5px;color:var(--muted);background:var(--surface);border:1px solid var(--line-soft);border-radius:10px;padding:10px 12px;max-width:80ch}
.total b{color:var(--ink)}
.rowno{font-family:var(--mono);font-size:11px;color:var(--accent);background:var(--accent-soft);padding:0 5px;border-radius:4px;margin-right:2px}
.ph-top.solo{grid-template-columns:minmax(0,1fr)}
.node .exit .ed{margin-top:0}
</style>""")
body = open(f"{S}/body.html", encoding="utf-8").read()
data = open(f"{S}/data.json", encoding="utf-8").read()
brands = json.load(open(f"{C}/brands.json"))["brands"]
kw = {k: [[i["type"], i["keyword"]] for i in v] for k, v in json.load(open(f"{C}/keywords.json"))["keywords"].items()}
seller = open(f"{S}/seller_trees.js", encoding="utf-8").read().strip()
# 목록을 나누는 가운뎃점은 쉼표로. '리퍼·중고'는 구분 이름이라 그대로 둔다.
seller = seller.replace("리퍼·중고", "\u0000").replace("·", ", ").replace("\u0000", "리퍼·중고")
for name, ey in (("pdp-flow-internal", "false"), ("pdp-flow-ey", "true")):
    title = "PDP 모수 선정 과정" + ("" if ey == "true" else " (내부용)")
    out = f"<title>{title}</title>\n<meta name=\"claude:viewport-fit-sides\" content=\"cover\">\n" + css + "\n\n" + body
    for a, b in (("__EY__", ey), ("__DATA__", data.replace("</", "<\\/")), ("__BRANDS__", json.dumps(brands, ensure_ascii=False)),
                 ("__KEYWORDS__", json.dumps(kw, ensure_ascii=False)), ("__SELLER__", seller)):
        assert a in out, a
        out = out.replace(a, b, 1)
    open(f"{S}/{name}.html", "w", encoding="utf-8").write(out)
    open(f"{S}/preview-{name}.html", "w", encoding="utf-8").write('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">' + out)
    js = re.search(r"<script>(.*)</script>", out, re.S).group(1)
    open(f"{S}/{name}.js", "w", encoding="utf-8").write(js)
    print(name, len(out.encode()))
