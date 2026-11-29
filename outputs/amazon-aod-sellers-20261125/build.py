import json,collections,re,openpyxl,sys
from openpyxl.styles import Font
R=json.load(open("result163.json")); d=R["data"]
BRAND=re.compile(r"^(samsung (deutschland|italia|electronics.*)|lg electronics.*|bosch.*home.*|miele.*|hisense.*|haier.*|candy.*)$",re.I)
# 사용자가 11-25 직접 확인해 고친 행
OVR={4044:("외부판매자만(AVISTA)","사용자 직접 확인(11-25): 판매자 AVISTA. Zyte로 연 전체 구매 옵션 창에는 판매 옵션 없음"),
     4064:("외부판매자만(AVISTA)","사용자 직접 확인(11-25): 판매자 AVISTA. Zyte로 연 전체 구매 옵션 창에는 판매 옵션 없음"),
     5001:("현재 구매 불가","사용자 직접 확인(11-25): 현재 구매 불가"),
     7606:("현재 구매 불가","사용자 직접 확인(11-25): 현재 구매 불가")}
def name(o):
    if o["sid"]: return o["seller"]
    t=re.sub(r"^(Verkäufer|Venditore)\s+","",o["soldtxt"]); return re.sub(r"\s*Rücknahmerichtlinien$","",t).strip()
def used(o): return o["cond"].startswith(("Gebraucht","Usato"))
KO={"Neu":"Neu(새상품)","Nuovo":"Nuovo(새상품)"}
def cond(o): return KO.get(o["cond"], o["cond"]+"(중고)" if used(o) else o["cond"])
summ=[];detail=[]
for x in d:
    offs=x["offers"]; row=int(x["행번호"])
    for o in offs: o["name"]=name(o)
    new=[o for o in offs if not used(o)]; old=[o for o in offs if used(o)]
    amz_new=[o for o in new if o["name"]=="Amazon"]; brand=[o for o in new if BRAND.match(o["name"])]
    pin=[o for o in offs if o["pinned"]]
    if not offs: j,why="판매자 없음","전체 구매 옵션 창에 판매 옵션 없음"
    elif amz_new: j,why="Amazon 직판 새상품 있음",f"새상품 판매자 {len(new)}곳 중 Amazon 직접 판매 포함"
    elif brand: j,why="브랜드 공식점 있음",f"브랜드 공식점: {brand[0]['name']}"
    elif not new: j,why="중고만 있음","판매 옵션이 모두 중고(Gebraucht/Usato)"
    else: j,why="외부판매자만(마켓플레이스)",f"새상품 판매자 {len(new)}곳 모두 외부판매자"
    if row in OVR: j,why=OVR[row]
    pintxt=(pin[0]["name"]+" / "+cond(pin[0])) if pin else "(대표 판매 없음)"
    seen=list(dict.fromkeys(o["name"] for o in new)); useen=list(dict.fromkeys(o["name"] for o in old))
    if j.startswith("외부판매자만"): inc,rule="제외","외부판매자는 제외(D067)"
    elif j=="중고만 있음": inc,rule="제외","리퍼·중고는 제외"
    elif j=="현재 구매 불가": inc,rule="제외","'현재 구매 불가'는 제외(EY E6)"
    elif j=="Amazon 직판 새상품 있음" and pin and pin[0]["name"]=="Amazon": inc,rule="포함","대표 판매가 Amazon 직판"
    elif j=="Amazon 직판 새상품 있음" and seen==["Amazon"]: inc,rule="포함","새상품 판매자가 Amazon 하나뿐"
    elif row in (7215,7216): inc,rule="제외","사용자 결정(11-25): 대표 판매가 외부판매자(iCOM)이면 목록에 Amazon 직판이 있어도 제외"
    else: inc,rule="결정 필요","대표 판매는 외부판매자인데 목록에 Amazon 직판도 있음"
    summ.append([row,x["국가"],x["브랜드"],x["제품코드"],x["상품명"],x["url"],"포함",len(offs),len(new),len(old),pintxt,", ".join(seen),", ".join(useen),
                 "예" if amz_new else "아니오",j,why,inc,rule,x["aod_url"]])
    for i,o in enumerate(offs,1):
        detail.append([row,x["국가"],x["제품코드"],x["url"],i,"대표 판매" if o["pinned"] else "목록",cond(o),o["name"],o["sid"],o["ships"],o["soldtxt"]])
summ.sort(key=lambda r:r[0])
wb=openpyxl.Workbook(); ws=wb.active; ws.title="요약"
ws.append(["Amazon 독일, 이탈리아 판매자 확인 불가 163행: 전체 구매 옵션(See All Buying Options) 판매자 확인"])
ws.append([f"수집: Zyte, 전체 구매 옵션 창 주소(aodAjaxMain) 직접 요청, 위치 DE/IT, {R['started']} ~ {R['ended']}, 요청 {len(R['calls'])}번. 4044, 4064, 5001, 7606은 사용자 직접 확인값(11-25)"])
ws.append([]); ws.append(["분류","모수 포함 여부(제안)","독일","이탈리아","합계"])
c=collections.Counter((r[1],r[14],r[16]) for r in summ)
for (k,inc) in sorted({(r[14],r[16]) for r in summ},key=lambda t:(t[1]!="제외",t[0])):
    g,i=c[("Germany",k,inc)],c[("Italy",k,inc)]; ws.append([k,inc,g,i,g+i])
ws.append([])
ci=collections.Counter((r[1],r[16]) for r in summ)
for inc in ["제외","포함","결정 필요"]: ws.append(["소계",inc,ci[("Germany",inc)],ci[("Italy",inc)],ci[("Germany",inc)]+ci[("Italy",inc)]])
ws.append(["합계","",sum(1 for r in summ if r[1]=="Germany"),sum(1 for r in summ if r[1]=="Italy"),len(summ)])
ws2=wb.create_sheet("페이지별 163행")
ws2.append(["행번호","국가","브랜드","제품코드","상품명","확인 요청 URL","모수 포함 여부_EY 검토","판매 옵션 수","새상품 옵션 수","중고 옵션 수","대표 판매(창 맨 위 고정)","새상품 판매자","중고 판매자","Amazon 직판 새상품","분류","근거","모수 포함 여부(제안)","제안 이유","확인한 창 주소"])
for r in summ: ws2.append(r)
ws3=wb.create_sheet("판매 옵션 전체")
ws3.append(["행번호","국가","제품코드","확인 요청 URL","순번","위치","상태","판매자","판매자 번호(seller id)","배송 문구 원문","판매자 문구 원문"])
for r in detail: ws3.append(r)
for w,hr in ((ws,4),(ws2,1),(ws3,1)):
    for cell in w[hr]: cell.font=Font(bold=True)
for w,widths in ((ws2,[7,9,10,14,40,40,10,8,8,8,30,50,25,10,26,40,12,36,30]),(ws3,[7,9,14,40,6,9,22,30,18,30,50]),(ws,[30,18,8,8,8])):
    for i,wd in enumerate(widths): w.column_dimensions[openpyxl.utils.get_column_letter(i+1)].width=wd
ws2.freeze_panes="A2"; ws3.freeze_panes="A2"; ws2.auto_filter.ref=ws2.dimensions; ws3.auto_filter.ref=ws3.dimensions
wb.save(sys.argv[1])
for row in ws.iter_rows(min_row=4,values_only=True): print(row)
for r in summ:
    if r[16]!="제외" or r[0] in OVR: print(r[0],r[1],r[3],"|",r[10],"|",r[11][:70],"|",r[14],"|",r[16],r[17])
