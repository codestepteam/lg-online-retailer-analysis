"""판매자 근거 문구를 흐름도 판매자 질문 목록(seller_trees.json)의 몇 번째 줄인지로 바꾼다.
사람이 화면에서 확인해 덮어쓴 주소는 여기 오지 않는다(extract.py가 따로 센다)."""
U, D, X, B, R = "확인불가", "직판", "외부판매자", "브랜드공식점", "리퍼·중고"


def step(fn, kind, e):
    if e.startswith("본 상품 제목 리퍼 표현:"):
        return "title"
    if fn == "boulanger":
        if kind == R:
            return 1 if "reconditionn" in e.split("vendu")[0].lower() else 4
        return {U: 0, D: 2, B: 3, X: 5}[kind]
    if fn == "darty":
        if kind == U:
            return 1 if "ofmp" in e else 0
        return {R: 2, D: 3, X: 4}[kind]
    if fn == "el_corte_ingles":
        return {U: 0, D: 1, X: 2}[kind]
    if fn == "mediamarkt_screen":
        if e.startswith("본 상품 판매 영역"):
            return {D: 3, R: 4, X: 5}[kind]
        if kind == U and "판매 문구는 있으나" in e:
            return 2
        return {X: 7, R: 7, B: 7, D: 8, U: 9}[kind]
    if fn == "mediamarkt_de":
        if kind == U:
            return 0 if "h1" in e else 3 if "판매 문구는 있으나" in e else 8
        if e.startswith("본 상품 판매 영역"):
            return {R: 4, D: 5, B: 6, X: 7}[kind]
        return 8
    if fn == "mediamarkt_saturn":
        if kind == U:
            return 0 if "상품 id" in e else 1
        if kind == X and "마켓플레이스 표시만" in e:
            return 3
        return {D: 2, R: 4, B: 5, X: 6}[kind]
    if fn == "amazon":
        if kind == U:
            return 5 if "현재 구매 불가" in e else 6
        return {R: 0, D: 2, B: 3, X: 4}[kind]
    if fn == "otto":
        if kind == U:
            return 0 if "블록 없음" in e else 3
        return {X: 1, D: 2}[kind]
    if fn == "unieuro":
        return 0 if kind == D else 1
    if fn == "alza":
        return {U: 0, R: 1, D: 2}[kind]
    if fn == "datart":
        if kind == R:
            return 3 if "product-detail-title" in e else 1
        return {D: 2, U: 4}[kind]
    if fn == "media_expert":
        return {U: 0, R: 1, D: 2, X: 3}[kind]
    if fn == "rtv_euro_agd":
        return {U: 0, R: 1, D: 2}[kind]
    if fn == "elgiganten":
        return {U: 0, X: 1, R: 2, D: 3}[kind]
    if fn == "currys":
        return {U: 0, D: 1}[kind]
    if fn == "ao":
        if kind == U:
            return 0 if "Product 없음" in e else 4
        return {R: 1, D: 2, X: 3}[kind]
    if fn == "worten":
        return {U: 0, R: 1, X: 2, D: 3}[kind]
    if fn == "coolblue":
        return {D: 0}[kind]
    if fn in ("appliance_online", "costco"):
        return {U: 0, D: 1}[kind]
    if fn in ("cairo_sales", "electroplanet", "dienmayxanh"):
        return {D: 0, U: 1}[kind]
    if fn == "extra":
        return {R: 1, X: 2, D: 3, U: 4}[kind]
    if fn == "sharaf":
        if kind == U:
            return 0 if "h1" in e else 1 if "Sold by 없음" in e else 2
        return {D: 3, X: 4}[kind]
    if fn == "liverpool":
        if kind == U:
            return 0
        if kind == D:
            return 5
        if e.startswith("hasHybridSeller"):
            return 4
        return 2 if kind == B else 3
    if fn == "lazada":
        return {U: 0}[kind]
    if fn == "momo":
        if kind == U:
            return 5
        if e.startswith("goodsDetail"):
            return 1 if kind == R else 2
        if "빈 껍데기" in e:
            return 3
        return 4
    if fn == "falabella":
        return {D: 0, X: 1, U: 2}[kind]
    if fn == "magalu":
        return {U: 0, D: 1, X: 2}[kind]
    raise KeyError(fn)
