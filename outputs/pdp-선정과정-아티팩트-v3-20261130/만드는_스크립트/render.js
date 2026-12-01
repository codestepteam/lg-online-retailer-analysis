// 화면 없이 35곳과 모든 검색어를 그려 보고, 그려진 글자를 파일로 남긴다.
const fs=require("fs"); const name=process.argv[2];
const els={}; const mk=id=>els[id]||(els[id]={innerHTML:"",textContent:"",addEventListener(){},scrollIntoView(){},setAttribute(){}});
global.document={getElementById:mk,querySelectorAll:()=>[]};
global.location={hash:""}; global.history={replaceState(){}}; global.window={scrollY:0,scrollTo(){}};
let js=fs.readFileSync(__dirname+"/"+name+".js","utf8");
js+=`\n;globalThis.__api={DATA,select,render,setTerm:i=>{termIdx=i},keyOf};`;
(0,eval)("(function(){"+js+"})()");
const {DATA,select,render:rerender,setTerm,keyOf}=globalThis.__api;
const strip=h=>h.replace(/<a class="u"[^>]*>[^<]*<\/a>/g," ").replace(/<[^>]+>/g," ").replace(/&amp;/g,"&").replace(/&lt;/g,"<").replace(/&gt;/g,">").replace(/&quot;/g,'"').replace(/\s+/g," ");
let out=["[머리] "+els.eyebrow.textContent+" | "+strip(els.stagemap.innerHTML)+" | "+strip(els.total.innerHTML)+" | "+strip(els.foot.innerHTML)], n=0;
for(const r of DATA){
  select(r,false); out.push("\n##### "+keyOf(r)+"\n"+strip(els.view.innerHTML)); n++;
  if(r.flow==="검색") r.search.terms.forEach((t,i)=>{ setTerm(i); rerender(); const h=els.view.innerHTML; const a=h.indexOf('<section class="phase">'), b=h.indexOf('<section class="phase">',a+10); out.push("--- 검색어 "+t.kw+": "+strip(h.slice(a,b).replace(/<table[\s\S]*<\/table>/,"").replace(/<select[\s\S]*<\/select>/,""))); n++; });
}
fs.writeFileSync(__dirname+"/"+name+".txt",out.join("\n"));
console.log(name,"그린 화면",n,"글자",out.join("").length, /undefined|NaN|\[object/.test(out.join("\n"))?"!! undefined/NaN 있음":"undefined/NaN 없음");
