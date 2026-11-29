import sys,json,base64,re,csv,pathlib,time,datetime
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0,"/Users/codestepseunghee/codestep/lg-online-retailer-analysis/pdp 모수 자동화/pipeline")
from s1b_search import zyte_post
from common import read_secret
from bs4 import BeautifulSoup
key=read_secret("ZYTE_API_KEY")
out=pathlib.Path("aod_html"); out.mkdir(exist_ok=True)
calls=[]
def get(dom,asin,geo,page):
    url=f"https://www.{dom}/gp/product/ajax/aodAjaxMain/ref=dp_aod_ALL_mbc?asin={asin}&pc=dp&experienceId=aodAjaxMain"+(f"&pageno={page}" if page>1 else "")
    for attempt in range(4):
        st,b=zyte_post({"url":url,"geolocation":geo,"httpResponseBody":True},key,"https://api.zyte.com/v1/extract",120)
        calls.append(st)
        if st==200:
            h=base64.b64decode(b["httpResponseBody"]).decode("utf-8","replace")
            if 'id="aod-container"' in h or 'aod-offer' in h: return st,h,url
        time.sleep(3*(attempt+1))
    return st,"",url
def T(e): return " ".join(e.get_text(" ").split()) if e else ""
def offers(h):
    s=BeautifulSoup(h,"html.parser")
    total=s.find(id="aod-total-offer-count"); total=total.get("value") if total else ""
    res=[]
    for box in s.select("#aod-pinned-offer, #aod-offer"):
        sold=box.find(id="aod-offer-soldBy")
        if not sold: continue
        a=sold.find("a",href=True); sid=re.search(r"seller=([A-Z0-9]+)",a["href"]).group(1) if a and "seller=" in a["href"] else ""
        name=T(a) if a else T(sold.select_one(".a-col-right .a-size-small, .a-col-right span")) or T(sold)
        price=box.select_one(".a-price .a-offscreen")
        res.append({"pinned":box.get("id")=="aod-pinned-offer","cond":T(box.find(id="aod-offer-heading")),
                    "price":T(price),"ships":T(box.find(id="aod-offer-shipsFrom")),"soldtxt":T(sold),"seller":name,"sid":sid})
    return total,res
def work(r):
    url=r["확인 요청 URL"]; m=re.search(r"(amazon\.[a-z.]+)/(?:.*/)?dp/([A-Z0-9]{10})",url)
    dom,asin=m.group(1),m.group(2); geo="DE" if dom=="amazon.de" else "IT"
    st,h,u=get(dom,asin,geo,1)
    (out/f"{asin}_p1.html").write_text(h)
    if not h: return r,asin,u,"",[],f"실패 HTTP {st}"
    total,lst=offers(h); page=1
    while total.isdigit() and len([o for o in lst if not o["pinned"]])<int(total) and page<5:
        page+=1; st,h2,_=get(dom,asin,geo,page); (out/f"{asin}_p{page}.html").write_text(h2)
        if not h2: break
        _,more=offers(h2); more=[o for o in more if not o["pinned"]]
        if not more: break
        lst+=more
    return r,asin,u,total,lst,""
rows=list(csv.DictReader(open("rows163.csv")))
rows=[r for r in rows if r["모수 포함 여부"]=="포함"]
print(len(rows))
t0=datetime.datetime.now().isoformat(timespec="seconds")
with ThreadPoolExecutor(6) as ex: results=list(ex.map(work,rows))
data=[]
for r,asin,u,total,lst,err in results:
    data.append({"행번호":r["행번호"],"국가":r["국가"],"asin":asin,"url":r["확인 요청 URL"],"브랜드":r["브랜드"],"제품코드":r["제품코드"],"상품명":r["상품명"],"aod_url":u,"total":total,"offers":lst,"err":err})
json.dump({"started":t0,"ended":datetime.datetime.now().isoformat(timespec="seconds"),"calls":calls,"data":data},open("result163.json","w"),ensure_ascii=False,indent=1)
print("calls",len(calls),{c:calls.count(c) for c in set(calls)})
print("errors",sum(1 for d in data if d["err"]))
