"use strict";
/* ------------------------------------------------------------ Food: what you eat against what today asks for */
// The target comes from the server (nutrition.py): today's burn (Garmin, the sessions done and still planned),
// minus a deficit that follows the weight trend and is kept small on hard days; protein 1.75 g/kg, fat at the
// minimum, carbohydrate the rest (ride fuel included). This page only logs what you eat, as fast as possible:
// your saved meals and recent foods in one tap, a big generic list for unbranded food, Open Food Facts by name or
// barcode for packaged food, the AI for anything else (saved in your foods), a whole meal said aloud ("Say it"), and quick kcal when nothing fits. Swipe an entry left to delete it.
//
// Storage: one value per day (rd_fd:YYYY-MM-DD: items and the target of that day) and a library (rd_flib: your
// foods, saved meals, recents), both synced between devices and read by the server for the calendar event.

const MEALS=[["b","Breakfast"],["s1","Morning snack"],["l","Lunch"],["s2","Afternoon snack"],["r","Ride fuel"],["d","Dinner"],["s3","Evening snack"]];
const MEAL_NAME=Object.fromEntries(MEALS);
const MEAL_IT={b:"colazione",s1:"spuntino merenda mattina",l:"pranzo mensa",s2:"merenda spuntino pomeriggio pre",r:"bici borraccia fiaschetta gel",d:"cena",s3:"spuntino sera"};
let fdSel=null;                                   // the day shown (iso)
const fdDate=()=>fdSel||todayISO();
const fdKey=d=>"rd_fd:"+d;
const fdDay=d=>lsJSON(fdKey(d),null)||{items:[]};
const fdLib=()=>{const l=lsJSON("rd_flib",null)||{};return {foods:l.foods||[],meals:l.meals||[],recent:l.recent||[],use:l.use||{}};};
function fdSaveDay(d,day){syncSet(fdKey(d),day,8000);}
function fdSaveLib(l){l.recent=l.recent.slice(0,40);syncSet("rd_flib",l,8000);}
const fdId=()=>Date.now().toString(36)+Math.random().toString(36).slice(2,6);
const r0=v=>Math.round(v||0),f1=v=>Math.round((v||0)*10)/10;
const nf=v=>r0(v).toLocaleString("en-GB");
function itTot(it){
  if(it.abs) return {k:it.abs.k||0,c:it.abs.c||0,p:it.abs.p||0,f:it.abs.f||0};
  const q=(it.q||0)/100;return {k:(it.k||0)*q,c:(it.c||0)*q,p:(it.p||0)*q,f:(it.f||0)*q};
}
function sumTot(items){const t={k:0,c:0,p:0,f:0};for(const it of items){const x=itTot(it);t.k+=x.k;t.c+=x.c;t.p+=x.p;t.f+=x.f;}return t;}
function foodGuessMeal(){const n=new Date(),h=n.getHours()+n.getMinutes()/60;return h<10.5?"b":h<12?"s1":h<15?"l":h<18.5?"s2":h<21.5?"d":"s3";}
const fnorm=s=>norm(String(s||"")).replace(/[^a-z0-9 ]/g," ").replace(/\s+/g," ").trim();

/* ---------- foods from the three sources, in one shape: {key,n,b,k,c,p,f,por:[[label,g]],src,code} */
const GEN=(typeof GENERIC_FOODS!=="undefined"?GENERIC_FOODS:[]).map(([it,en,k,c,p,f,por,syn])=>({key:"gen:"+it,n:it,en,syn:syn||"",k,c,p,f,src:"gen",
  por:(por||"").split("|").filter(Boolean).map(x=>{const [a,b]=x.split(":");return [a,+b];})}));
function foodByKey(key){
  if(key.startsWith("gen:")) return GEN.find(f=>f.key===key);
  const l=fdLib();return l.foods.find(f=>f.key===key)||l.recent.find(f=>f.key===key)||null;
}
function offName(v){if(!v) return "";if(typeof v==="string") return v;return v.it||v.main||v.en||Object.values(v)[0]||"";}
function offFood(p){
  if(!p) return null;const n=p.nutriments||{};
  let k=n["energy-kcal_100g"];if(k==null&&n["energy_100g"]!=null) k=n["energy_100g"]/4.184;
  const name=offName(p.product_name_it)||offName(p.product_name)||offName(p.generic_name);
  if(k==null||!name) return null;
  const brands=Array.isArray(p.brands)?p.brands.join(", "):(p.brands||"");
  const sq=+p.serving_quantity||0,por=sq>0&&sq<2000?[[p.serving_size?String(p.serving_size).slice(0,18):"serving",Math.round(sq*10)/10]]:[];
  if(p.product_quantity&&+p.product_quantity<=600&&+p.product_quantity!==sq) por.push(["pack",+p.product_quantity]);
  return {key:"off:"+p.code,n:String(name).trim(),b:String(brands).split(",")[0].trim(),k:f1(k),c:f1(n.carbohydrates_100g),p:f1(n.proteins_100g),f:f1(n.fat_100g),
    por,src:"off",code:String(p.code||""),it:(p.countries_tags||[]).some(t=>/italy|italia/.test(t))};
}
const OFF_FIELDS="code,product_name,product_name_it,generic_name,brands,nutriments,serving_size,serving_quantity,product_quantity,countries_tags";
async function offProduct(code){
  const r=await fetch(`https://world.openfoodfacts.org/api/v2/product/${encodeURIComponent(code)}.json?fields=${OFF_FIELDS}`);
  if(!r.ok) return null;const j=await r.json();return j.status===1||j.product?offFood({...j.product,code}):null;
}
const OFF_CACHE=new Map();
async function offSearch(q){
  if(OFF_CACHE.has(q)) return OFF_CACHE.get(q);
  let list=null;
  try{   // Search-a-licious: full text over names, brands and categories
    const r=await fetch(`https://search.openfoodfacts.org/search?q=${encodeURIComponent(q)}&langs=it,en&page_size=30&fields=${OFF_FIELDS}`);
    if(r.ok){const j=await r.json();list=(j.hits||j.products||[]).map(offFood).filter(Boolean);}
  }catch(e){}
  if(!list||!list.length){   // the classic search on the Italian site
    const r=await fetch(`https://it.openfoodfacts.org/cgi/search.pl?search_terms=${encodeURIComponent(q)}&search_simple=1&action=process&json=1&page_size=30&fields=${OFF_FIELDS}`);
    if(!r.ok) throw new Error("off "+r.status);
    const j=await r.json();list=(j.products||[]).map(offFood).filter(Boolean);
  }
  const seen=new Set();list=list.filter(f=>!seen.has(f.key)&&seen.add(f.key)).sort((a,b)=>(b.it-a.it));
  OFF_CACHE.set(q,list);return list;
}
// a word matches when it starts with what you typed, also across singular and plural (caco → cachi, pesche → pesca)
const stem=w=>w.length>=4?w.replace(/[aeiouy]+$/,""):w;
function wordHit(tok,words){const st=stem(tok);
  return words.some(w=>w.startsWith(tok)||(st.length>=3&&w.startsWith(st))||(w.length>=4&&stem(w).length>=3&&tok.startsWith(stem(w))&&tok.length-stem(w).length<=3));}
function localSearch(q){
  const t=fnorm(q).split(" ").filter(w=>w.length>1&&!["di","del","della","al","alla","con","in","e","la","il","lo"].includes(w));if(!t.length) return [];
  const l=fdLib(),pool=[...l.foods,...l.recent.filter(r=>!r.key.startsWith("gen:")),...GEN],seen=new Set(),out=[];
  for(const f of pool){if(seen.has(f.key)) continue;seen.add(f.key);
    const h=fnorm([f.n,f.b,f.en,f.syn].join(" ")),words=h.split(" ");if(!t.every(w=>h.includes(w)||wordHit(w,words))) continue;
    const start=wordHit(t[0],fnorm(f.n).split(" ").slice(0,1));
    out.push([f,(l.use[f.key]||0)*3+(start?5:0)+(f.src==="my"?4:0)-h.length/40]);}
  return out.sort((a,b)=>b[1]-a[1]).slice(0,25).map(x=>x[0]);
}
function remember(f){
  const l=fdLib();const slim={key:f.key,n:f.n,b:f.b||"",k:f.k,c:f.c,p:f.p,f:f.f,por:f.por||[],src:f.src,code:f.code||""};
  l.recent=[slim,...l.recent.filter(x=>x.key!==f.key)];l.use[f.key]=(l.use[f.key]||0)+1;fdSaveLib(l);
}
function addItems(d,meal,list){
  const day=fdDay(d);for(const it of list) day.items.push({...it,id:fdId(),m:meal});
  if(d===todayISO()) snapTarget(day);fdSaveDay(d,day);
}
function addFood(d,meal,f,q){
  addItems(d,meal,[{n:f.n,b:f.b||"",q:f1(q),k:f.k,c:f.c,p:f.p,f:f.f,src:f.src,key:f.key,code:f.code||"",por:f.por||[]}]);remember(f);
}
// today's target is kept with the day, so past days show what they were measured against
function snapTarget(day){
  const N=DATA.nutrition;if(!N||N.date!==todayISO()) return;
  day.t={kcal:N.kcal,c:N.carbs,p:N.protein,f:N.fat,bike:N.bike_carbs||0,kind:N.kind};
}

/* ---------- the page */
function ringSVG(frac,col){
  const R=52,C=2*Math.PI*R,v=clip(frac,0,1);
  return `<svg viewBox="0 0 120 120"><circle cx="60" cy="60" r="${R}" fill="none" stroke="var(--surface2)" stroke-width="9"/>
    <circle cx="60" cy="60" r="${R}" fill="none" stroke="${col}" stroke-width="9" stroke-linecap="round" stroke-dasharray="${(C*v).toFixed(1)} ${C.toFixed(1)}" transform="rotate(-90 60 60)"/></svg>`;
}
function macroBar(lbl,eat,tgt,col,unit="g"){
  const over=tgt&&eat>tgt*1.08;
  return `<div class="fo-mb"><div><span>${lbl}</span><b>${r0(eat)}<small>${tgt?` / ${r0(tgt)} ${unit}`:` ${unit}`}</small></b></div>
    <em><i style="width:${tgt?Math.min(100,eat/tgt*100):0}%;background:${over?"var(--amber)":col}"></i></em></div>`;
}
function foodHead(d,day,T){
  const tg=d===todayISO()&&DATA.nutrition&&DATA.nutrition.date===d?{kcal:DATA.nutrition.kcal,c:DATA.nutrition.carbs,p:DATA.nutrition.protein,f:DATA.nutrition.fat,bike:DATA.nutrition.bike_carbs}:day.t;
  const left=tg?tg.kcal-T.k:null,col=left==null?"var(--glacier)":left<-150?"var(--amber)":"var(--alpine)";
  return `<button class="fo-head" id="fo-tgt">
    <div class="fo-ring">${ringSVG(tg?T.k/tg.kcal:0,col)}<div><b>${left==null?nf(T.k):nf(Math.abs(left))}</b><span>${left==null?"kcal eaten":left>=0?"kcal left":"kcal over"}</span></div></div>
    <div class="fo-mbs">
      <div class="fo-k"><span>Eaten <b>${nf(T.k)}</b></span>${tg?`<span>Target <b>${nf(tg.kcal)}</b></span>`:`<span>No target for this day</span>`}</div>
      ${macroBar("Carbs",T.c,tg&&tg.c,"var(--sand)")}${macroBar("Protein",T.p,tg&&tg.p,"var(--hr)")}${macroBar("Fat",T.f,tg&&tg.f,"var(--b3)")}
    </div></button>`;
}
function itemRow(it){
  const t=itTot(it);
  return `<div class="fo-sw"><div class="fo-del">Delete</div><button class="fo-it" data-it="${it.id}">
    <div><b>${esc(it.n)}</b><span>${it.abs?"quick add":`${f1(it.q)} g`}${it.b?` · ${esc(it.b)}`:""}</span></div>
    <em>${nf(t.k)}<small> kcal</small><u>C ${r0(t.c)} · P ${r0(t.p)} · F ${r0(t.f)}</u></em></button></div>`;
}
function mealCard(d,day,m,name){
  const its=day.items.filter(i=>i.m===m),T=sumTot(its);
  let hint="";
  if(!its.length&&m==="r"&&d===todayISO()&&DATA.nutrition?.bike_carbs>0)
    hint=`<button class="fo-hint" data-ride="${DATA.nutrition.bike_carbs}">+ Ride fuel as planned · <b>${DATA.nutrition.bike_carbs} g</b> carbs</button>`;
  else if(!its.length){const sm=fdLib().meals.filter(x=>x.m===m).slice(0,2);
    hint=sm.map(s=>`<button class="fo-hint" data-sm="${s.id}">+ ${esc(s.name)} · <b>${nf(sumTot(s.items).k)}</b> kcal</button>`).join("");}
  return `<section class="fo-meal" data-meal="${m}">
    <div class="fo-mh"><button class="fo-mt" data-madd="${m}"><b>${name}</b>${its.length?`<span>${nf(T.k)} kcal · C ${r0(T.c)} · P ${r0(T.p)} · F ${r0(T.f)}</span>`:""}</button>
      ${its.length?`<button class="fo-mm" data-mmenu="${m}" aria-label="${name} options">⋯</button>`:""}
      <button class="fo-plus" data-madd="${m}" aria-label="Add to ${name}">+</button></div>
    ${its.map(itemRow).join("")}${hint}</section>`;
}
function weekStrip(d){
  const out=[];for(let i=6;i>=0;i--){const x=isoAdd(todayISO(),-i),day=fdDay(x),T=sumTot(day.items),t=x===todayISO()&&DATA.nutrition?.date===x?DATA.nutrition.kcal:day.t?.kcal;out.push([x,T.k,t,day.items.length]);}
  const max=Math.max(1,...out.map(o=>Math.max(o[1],o[2]||0)));
  const logged=out.filter(o=>o[3]&&o[2]&&o[0]!==todayISO()),avg=logged.length?logged.reduce((s,o)=>s+o[1]-o[2],0)/logged.length:null;
  return `<section class="sec"><div class="sec-h"><h2>Last 7 days</h2><span>${avg==null?"Eaten vs target":`${avg>=0?"+":"−"}${nf(Math.abs(avg))} kcal/day vs target`}</span></div>
    <div class="card fo-wk">${out.map(([x,k,t,n])=>`<button data-fday="${x}" class="${x===d?"on":""}"><em>${t?`<s style="bottom:${t/max*100}%"></s>`:""}<i style="height:${k/max*100}%;background:${!n?"transparent":t&&k>t*1.07?"var(--amber)":"var(--alpine)"}"></i></em>
      <span>${fmtDay(x,{weekday:"narrow"})}</span><small>${n?nf(k):"–"}</small></button>`).join("")}</div>
    <p class="fo-note">Line: the target of that day. Days count once they're fully logged: the scale tells the rest.</p></section>`;
}
function weightRow(){
  const w=typeof athLast==="function"?athLast("weight"):null,g=DATA.nutrition?.goal;
  return `<button class="nudge fo-w" id="fo-weight"><div><b>${w?`Weight ${w.v.toFixed(1)} kg`:"Log your weight"}</b>
    <span>${g&&g.rate!=null?`Trend ${g.rate>0?"+":"−"}${Math.abs(g.rate).toFixed(2)} kg/week · goal ${g.lo}–${g.hi} kg`:"Every 3–4 days, same conditions: the target adapts to the trend"}</span></div><span class="fo-arr">›</span></button>`;
}
function renderFood(){
  const d=fdDate(),day=fdDay(d),isT=d===todayISO();
  const T=sumTot(day.items);
  const label=isT?"Food":fmtDay(d,{weekday:"short",day:"numeric",month:"short"});
  const chev=p=>`<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="${p}"/></svg>`;
  $("app").innerHTML=`
  <div class="top"><div class="daypick">
      <button class="chev" id="fo-prev" aria-label="Previous day">${chev("M15 18l-6-6 6-6")}</button>
      <span class="d">${esc(label)}</span>
      <button class="chev" id="fo-next" aria-label="Next day" ${isT?"disabled":""}>${chev("M9 18l6-6-6-6")}</button></div>
    <span class="tb">${ASK}<button class="gear" id="gear" aria-label="Settings">${GEAR}</button></span></div>
  ${foodHead(d,day,T)}
  <div class="fo-quick"><button class="btn" id="fo-dict">${MIC_IC}<span>Say it</span></button><button class="btn quiet" id="fo-add">+ Add food</button><button class="btn quiet" id="fo-scan" aria-label="Scan a barcode">${SCAN_IC}<span>Scan</span></button></div>
  ${MEALS.map(([m,n])=>mealCard(d,day,m,n)).join("")}
  ${weightRow()}
  ${weekStrip(d)}
  <p class="foot">Generic foods: typical values (CREA, USDA). Packaged food: Open Food Facts, open data contributed by users.</p>`;
  $("gear").onclick=openSettings;
  $("fo-prev").onclick=()=>{fdSel=isoAdd(d,-1);buzz(4);render();animIn("swr");};
  $("fo-next").onclick=()=>{if(isT) return;fdSel=isoAdd(d,1);if(fdSel>=todayISO()) fdSel=null;buzz(4);render();animIn("swl");};
  $("fo-add").onclick=()=>openFoodAdd(isT?foodGuessMeal():"b");
  $("fo-dict").onclick=()=>openDictate(isT?foodGuessMeal():"b");
  $("fo-scan").onclick=()=>openFoodScan(isT?foodGuessMeal():"b");
  $("fo-tgt").onclick=openFoodTarget;
  $("fo-weight").onclick=()=>openAth("weight");
  document.querySelectorAll("[data-madd]").forEach(b=>b.onclick=()=>openFoodAdd(b.dataset.madd));
  document.querySelectorAll("[data-mmenu]").forEach(b=>b.onclick=()=>openMealMenu(b.dataset.mmenu));
  document.querySelectorAll("[data-it]").forEach(b=>b.onclick=()=>{if(b.dataset.swiped) return;openItem(b.dataset.it);});
  document.querySelectorAll("[data-fday]").forEach(b=>b.onclick=()=>{const x=b.dataset.fday;fdSel=x===todayISO()?null:x;buzz(4);render();scrollTo({top:0,behavior:"smooth"});});
  document.querySelectorAll("[data-ride]").forEach(b=>b.onclick=()=>{const g=+b.dataset.ride,su=GEN.find(f=>f.en==="Sugar");
    addItems(d,"r",[{n:"Ride fuel (sugar flask)",b:"",q:g,k:su.k,c:su.c,p:0,f:0,src:"gen",key:su.key}]);buzz(10);render();toast(`${g} g of ride fuel logged`);});
  document.querySelectorAll("[data-sm]").forEach(b=>b.onclick=()=>{const s=fdLib().meals.find(x=>x.id===b.dataset.sm);if(!s) return;
    addItems(d,s.m,s.items);buzz(10);render();toast(`${s.name} added`);});
  bindSwipe();
}
const SCAN_IC=`<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"><path d="M4 8V5h3M17 5h3v3M20 16v3h-3M7 19H4v-3M8 9v6M11 9v6M14 9v6M17 9v6"/></svg>`;

/* ---------- swipe left to delete (with undo) */
function bindSwipe(){
  document.querySelectorAll(".fo-sw").forEach(w=>{
    const el=w.querySelector(".fo-it");let x0=null,y0=0,dx=0,lock=null;
    el.addEventListener("touchstart",e=>{x0=e.touches[0].clientX;y0=e.touches[0].clientY;dx=0;lock=null;el.style.transition="none";},{passive:true});
    el.addEventListener("touchmove",e=>{if(x0==null) return;const mx=e.touches[0].clientX-x0,my=e.touches[0].clientY-y0;
      if(lock==null&&(Math.abs(mx)>8||Math.abs(my)>8)) lock=Math.abs(mx)>Math.abs(my)*1.2?"x":"y";
      if(lock!=="x") return;dx=Math.min(0,mx);el.style.transform=`translateX(${dx}px)`;w.classList.toggle("arm",dx<-90);},{passive:true});
    el.addEventListener("touchend",()=>{if(x0==null) return;x0=null;el.style.transition="";
      if(lock==="x"){el.dataset.swiped="1";setTimeout(()=>delete el.dataset.swiped,50);}
      if(dx<-90){el.style.transform="translateX(-110%)";buzz(12);setTimeout(()=>delItem(el.dataset.it),160);}
      else{el.style.transform="";w.classList.remove("arm");}});
  });
}
function delItem(id){
  const d=fdDate(),day=fdDay(d),i=day.items.findIndex(x=>x.id===id);if(i<0) return;
  const [it]=day.items.splice(i,1);fdSaveDay(d,day);render();
  toast(`${it.n} deleted`,"Undo",()=>{const dd=fdDay(d);dd.items.splice(i,0,it);fdSaveDay(d,dd);render();});
}

/* ---------- add: search, recents, saved meals */
let ADDED=0;
function openFoodAdd(meal,keepQ){
  const d=fdDate(),l=fdLib(),yest=fdDay(isoAdd(d,-1)).items.filter(i=>i.m===meal);
  const segs=MEALS.map(([m,n])=>`<button data-am="${m}" class="${m===meal?"on":""}">${n.replace(" snack","")}</button>`).join("");
  const saved=l.meals.filter(s=>s.m===meal).concat(l.meals.filter(s=>s.m!==meal));
  openSheet(`<div class="sh-top"><h2>Add to ${MEAL_NAME[meal].toLowerCase()}</h2>${X}</div>
    <div class="fo-ms scroll-x">${segs}</div>
    <div class="fo-sr"><input id="fo-q" type="search" placeholder="Search: caco, piadina, yogurt greco…" autocomplete="off" enterkeyhint="search" value="${esc(keepQ||"")}">
      <button class="btn quiet" id="fo-sc" aria-label="Scan a barcode">${SCAN_IC}</button></div>
    <div class="fo-tools"><button id="fo-dc">Say it</button><button id="fo-qa">Quick kcal</button><button id="fo-nf">New food</button>${ADDED?`<button id="fo-done" class="on">Done · ${ADDED} added</button>`:""}</div>
    <div id="fo-res"></div>`);
  const draw=async()=>{
    const q=$("fo-q").value.trim(),box=$("fo-res");
    if(!q){
      box.innerHTML=`${yest.length?`<button class="fo-row fo-yest" id="fo-y"><div><b>Same as yesterday</b><span>${yest.map(i=>esc(i.n)).join(", ").slice(0,90)}</span></div><em>${nf(sumTot(yest).k)}<small> kcal</small></em></button>`:""}
        ${saved.length?`<h3 class="sh-sub">Saved meals</h3>${saved.map(s=>`<div class="fo-row2"><button class="fo-row" data-smadd="${s.id}"><div><b>${esc(s.name)}</b><span>${esc(MEAL_NAME[s.m])} · ${s.items.length} foods</span></div><em>${nf(sumTot(s.items).k)}<small> kcal</small></em></button><button class="fo-x" data-smdel="${s.id}" aria-label="Delete saved meal">×</button></div>`).join("")}`:""}
        ${l.recent.length?`<h3 class="sh-sub">Recent</h3>${l.recent.slice(0,15).map(foodRow).join("")}`:`<p class="sh-desc">Type a food: over 300 common foods and dishes appear at once (fruit, bread, the canteen, the bar, the pizzeria). Not there? The AI fills it in. Packaged food: scan the barcode.</p>`}`;
      bindRes();return;}
    const loc=localSearch(q);
    const ai=q.length>=3?`<button class="fo-row fo-ai" id="fo-ai"><div><b>${loc.length?"Not the right one?":"Not in the list?"} Ask the AI for “${esc(q)}”</b><span>${aiKey()?"Typical values per 100 g and the usual portions, saved in your foods":"Needs your Gemini key (Settings)"}</span></div><em>✦</em></button>`:"";
    box.innerHTML=(loc.length?loc.map(foodRow).join(""):"")+ai+`<div id="fo-off">${q.length>=3?`<p class="fo-wait">Looking for packaged products…</p>`:""}</div>`;bindRes();
    if(q.length<3) return;
    clearTimeout(offT);offT=setTimeout(async()=>{
      try{const list=(await offSearch(q)).filter(f=>!loc.some(x=>x.key===f.key));if($("fo-q")?.value.trim()!==q) return;
        $("fo-off").innerHTML=list.length?`<h3 class="sh-sub">Packaged products · Open Food Facts</h3>${list.slice(0,12).map(foodRow).join("")}`:"";
      }catch(e){if($("fo-off")) $("fo-off").innerHTML=`<p class="fo-wait">Open Food Facts isn't answering (offline, or too many searches in a minute). Generic and your foods still work.</p>`;}
      bindRes();},offNow?0:800);offNow=false;
  };
  let offT=null,offNow=false;
  const bindRes=()=>{
    document.querySelectorAll("#fo-res [data-fk]").forEach(b=>b.onclick=()=>{const f=FOUND.get(b.dataset.fk);if(f) openFoodQty(f,meal,null,$("fo-q").value);});
    document.querySelectorAll("#fo-res [data-smadd]").forEach(b=>b.onclick=()=>{const s=fdLib().meals.find(x=>x.id===b.dataset.smadd);
      addItems(d,meal,s.items);ADDED+=s.items.length;buzz(10);toast(`${s.name} added`);render();openFoodAdd(meal);});
    document.querySelectorAll("#fo-res [data-smdel]").forEach(b=>b.onclick=()=>{const L=fdLib(),s=L.meals.find(x=>x.id===b.dataset.smdel);
      L.meals=L.meals.filter(x=>x.id!==b.dataset.smdel);fdSaveLib(L);openFoodAdd(meal);toast(`${s.name} removed`,"Undo",()=>{const L2=fdLib();L2.meals.push(s);fdSaveLib(L2);});});
    const y=$("fo-y");if(y) y.onclick=()=>{addItems(d,meal,yest);ADDED+=yest.length;buzz(10);toast("Copied from yesterday");render();openFoodAdd(meal);};
    const ai=$("fo-ai");if(ai) ai.onclick=()=>aiFood($("fo-q").value.trim(),meal,ai);
  };
  $("fo-q").oninput=draw;
  $("fo-q").onkeydown=e=>{if(e.key==="Enter"){offNow=true;draw();$("fo-q").blur();}};
  document.querySelectorAll("[data-am]").forEach(b=>b.onclick=()=>{buzz(4);openFoodAdd(b.dataset.am,$("fo-q").value);});
  $("fo-sc").onclick=()=>openFoodScan(meal);
  $("fo-qa").onclick=()=>openQuick(meal);
  $("fo-dc").onclick=()=>openDictate(meal);
  $("fo-nf").onclick=()=>openFoodNew(meal,{n:$("fo-q").value.trim()});
  const dn=$("fo-done");if(dn) dn.onclick=()=>{ADDED=0;closeSheet();};
  draw();
  if(!keepQ&&!matchMedia("(pointer:coarse)").matches) setTimeout(()=>$("fo-q")?.focus({preventScroll:true}),300);
}
const FOUND=new Map();
function foodRow(f){
  FOUND.set(f.key,f);
  const tag=f.src==="gen"?"generic":f.src==="my"?"yours":f.b||"Open Food Facts";
  return `<button class="fo-row" data-fk="${esc(f.key)}"><div><b>${esc(f.n)}</b><span>${esc(tag)} · C ${r0(f.c)} · P ${r0(f.p)} · F ${r0(f.f)} per 100 g</span></div><em>${nf(f.k)}<small> /100 g</small></em></button>`;
}

/* ---------- the AI fills in a food that isn't in the list (Gemini, your free key) */
async function aiFood(q,meal,btn){
  if(!aiKey()) return toast("Add your Gemini key in Settings");
  btn.disabled=true;btn.querySelector("span").textContent="Asking…";
  try{
    const {json:j}=await aiCall([{role:"user",parts:[{text:`An Italian athlete logs food. Give typical nutrition values for: "${q}".
It may be in Italian, a dish, a regional or home-made food. Use typical values from food composition tables (CREA, USDA), for the food as usually eaten
(cooked if it is normally eaten cooked, edible part only). Carbohydrate = available carbohydrate (fibre excluded), as on an EU label.
Reply with JSON only: {"name":"short Italian name, singular, with (cotto)/(crudo) when it matters","kcal":0,"carbs":0,"protein":0,"fat":0,
"portions":[{"name":"short Italian portion name, e.g. fetta, porzione, frutto","g":0}],"sure":true}
Values per 100 g. 1-3 realistic portions. "sure": false if the food is ambiguous or unknown.`}]}],25000);
    const n=+j.kcal;if(!j.name||!(n>=0&&n<=900)) throw new Error("The AI's answer didn't make sense: try other words");
    const f={key:"my:"+fdId(),n:String(j.name).slice(0,60),b:"AI estimate",k:f1(n),c:f1(j.carbs),p:f1(j.protein),f:f1(j.fat),src:"my",code:"",
      por:(j.portions||[]).filter(x=>x&&x.name&&+x.g>0&&+x.g<2000).slice(0,3).map(x=>[String(x.name).slice(0,20),Math.round(+x.g)])};
    const L=fdLib();L.foods.push(f);fdSaveLib(L);
    if(j.sure===false) toast("Rough guess: check it against a label if you can");
    openFoodQty(f,meal,null,q);
  }catch(e){btn.disabled=false;btn.querySelector("span").textContent=e.message;}
}

/* ---------- quantity */
function openFoodQty(f,meal,item,backQ){
  const d=fdDate(),por=[...(f.por||[])];
  const last=item?item.q:(fdLib().use[f.key]&&lastQty(f.key))||(por[0]?por[0][1]:100);
  let q=last,m=item?item.m:meal;
  openSheet(`<div class="sh-top"><h2>${esc(f.n)}</h2>${X}</div>
    <p class="sh-desc">${esc(f.b||(f.src==="gen"?"Generic food: typical values":f.src==="my"?"Your food":"Open Food Facts"))}${f.code?` · ${esc(f.code)}`:""}</p>
    <div class="fo-qrow"><div class="field"><label for="fo-g">Grams</label><input id="fo-g" type="number" inputmode="decimal" min="0" step="any" value="${f1(q)}"></div>
      <div class="fo-prev" id="fo-pv"></div></div>
    <div class="fo-por">${por.map(([n,g])=>`<button data-pg="${g}">${esc(n)} <small>${g} g</small></button>`).join("")}<button data-pg="100">100 g</button></div>
    ${item?`<div class="field"><label for="fo-m">Meal</label><select id="fo-m">${MEALS.map(([k,n])=>`<option value="${k}"${k===m?" selected":""}>${n}</option>`).join("")}</select></div>`:""}
    <div class="savebar" style="margin-top:18px">${item?`<button class="btn quiet" id="fo-x" style="color:var(--rose)">Delete</button>`:`<button class="btn quiet" id="fo-back">Back</button>`}<button class="btn" id="fo-ok">${item?"Save":"Add"}</button></div>`);
  const pv=()=>{q=+String($("fo-g").value).replace(",",".")||0;const t=itTot({q,k:f.k,c:f.c,p:f.p,f:f.f});
    $("fo-pv").innerHTML=`<b>${nf(t.k)}</b><span>kcal</span><small>C ${r0(t.c)} · P ${r0(t.p)} · F ${r0(t.f)}</small>`;};
  $("fo-g").oninput=pv;pv();
  document.querySelectorAll("[data-pg]").forEach(b=>b.onclick=()=>{buzz(4);
    const g=+b.dataset.pg,cur=+String($("fo-g").value).replace(",",".")||0;
    $("fo-g").value=b.classList.contains("on")?f1(cur+g):g;   // tap again: one more portion
    document.querySelectorAll("[data-pg]").forEach(x=>x.classList.toggle("on",x===b));pv();});
  $("fo-ok").onclick=()=>{if(!(q>0)) return toast("Enter the grams");buzz(10);
    if(item){const day=fdDay(d),it=day.items.find(x=>x.id===item.id);if(it){it.q=f1(q);it.m=$("fo-m").value;}fdSaveDay(d,day);closeSheet();render();return;}
    addFood(d,meal,f,q);ADDED++;render();toast(`${f.n} · ${f1(q)} g added`);openFoodAdd(meal,backQ);};
  const bk=$("fo-back");if(bk) bk.onclick=()=>openFoodAdd(meal,backQ);
  const x=$("fo-x");if(x) x.onclick=()=>{closeSheet();delItem(item.id);};
  if(!matchMedia("(pointer:coarse)").matches) setTimeout(()=>$("fo-g")?.select(),300);
}
function lastQty(key){for(let i=0;i<30;i++){const day=fdDay(isoAdd(todayISO(),-i));for(let j=day.items.length-1;j>=0;j--) if(day.items[j].key===key&&day.items[j].q) return day.items[j].q;}return null;}
function openItem(id){
  const it=fdDay(fdDate()).items.find(x=>x.id===id);if(!it) return;
  if(it.abs) return openQuick(it.m,it);
  openFoodQty({key:it.key||"",n:it.n,b:it.b,k:it.k,c:it.c,p:it.p,f:it.f,por:it.por||[],src:it.src,code:it.code},it.m,it);
}

/* ---------- quick kcal, new food */
function openQuick(meal,item){
  const a=item?item.abs:{};
  openSheet(`<div class="sh-top"><h2>Quick kcal</h2>${X}</div>
    <p class="sh-desc">For when you only know roughly: a restaurant dish, something at a friend's. Macros are optional.</p>
    <div class="field"><label for="qa-n">What</label><input id="qa-n" type="text" value="${esc(item?item.n:"")}" placeholder="e.g. Pizza with friends"></div>
    <div class="fo-4">${[["k","kcal"],["c","Carbs g"],["p","Protein g"],["f","Fat g"]].map(([k,n])=>`<div class="field"><label for="qa-${k}">${n}</label><input id="qa-${k}" type="number" inputmode="decimal" value="${a[k]!=null?r0(a[k]):""}"></div>`).join("")}</div>
    <div class="savebar" style="margin-top:16px">${item?`<button class="btn quiet" id="qa-x" style="color:var(--rose)">Delete</button>`:"<span></span>"}<button class="btn" id="qa-ok">${item?"Save":"Add"}</button></div>`);
  $("qa-ok").onclick=()=>{const v=k=>+String($("qa-"+k).value).replace(",",".")||0,abs={k:v("k"),c:v("c"),p:v("p"),f:v("f")};
    if(!abs.k) abs.k=r0(abs.c*4+abs.p*4+abs.f*9);if(!abs.k) return toast("Enter the kcal");
    const d=fdDate(),name=$("qa-n").value.trim()||"Quick add";
    if(item){const day=fdDay(d),it=day.items.find(x=>x.id===item.id);if(it){it.abs=abs;it.n=name;}fdSaveDay(d,day);}
    else addItems(d,meal,[{n:name,b:"",q:0,abs,src:"quick"}]);
    buzz(10);closeSheet();render();toast("Logged");};
  const x=$("qa-x");if(x) x.onclick=()=>{closeSheet();delItem(item.id);};
}
function openFoodNew(meal,pre={}){
  openSheet(`<div class="sh-top"><h2>New food</h2>${X}</div>
    <p class="sh-desc">Copy the label (values per 100 g). It's saved in your foods${pre.code?" with its barcode, so next time the scan finds it":""}.</p>
    <div class="field"><label for="nf-n">Name</label><input id="nf-n" type="text" value="${esc(pre.n||"")}" placeholder="e.g. Piadina della Pina"></div>
    <div class="field"><label for="nf-b">Brand (optional)</label><input id="nf-b" type="text" value="${esc(pre.b||"")}"></div>
    <div class="fo-4">${[["k","kcal"],["c","Carbs"],["p","Protein"],["f","Fat"]].map(([k,n])=>`<div class="field"><label for="nf-${k}">${n} /100 g</label><input id="nf-${k}" type="number" inputmode="decimal"></div>`).join("")}</div>
    <div class="fo-2"><div class="field"><label for="nf-pn">Portion name</label><input id="nf-pn" type="text" placeholder="e.g. slice"></div>
      <div class="field"><label for="nf-pg">Portion grams</label><input id="nf-pg" type="number" inputmode="decimal"></div></div>
    <div class="field"><label for="nf-c">Barcode (optional)</label><input id="nf-c" type="text" inputmode="numeric" value="${esc(pre.code||"")}"></div>
    <div class="savebar" style="margin-top:16px"><span></span><button class="btn" id="nf-ok">Save and add</button></div>`);
  $("nf-ok").onclick=()=>{const v=k=>+String($("nf-"+k).value).replace(",",".");
    const n=$("nf-n").value.trim();if(!n||!(v("k")>=0)||$("nf-k").value==="") return toast("Name and kcal are needed");
    const pg=v("pg"),f={key:"my:"+fdId(),n,b:$("nf-b").value.trim(),k:v("k"),c:v("c")||0,p:v("p")||0,f:v("f")||0,src:"my",code:$("nf-c").value.trim(),
      por:pg>0?[[$("nf-pn").value.trim()||"portion",pg]]:[]};
    const L=fdLib();L.foods.push(f);fdSaveLib(L);buzz(10);openFoodQty(f,meal);};
}

/* ---------- barcode */
async function openFoodScan(meal){
  const has="BarcodeDetector" in window&&navigator.mediaDevices?.getUserMedia;
  openSheet(`<div class="sh-top"><h2>Scan a barcode</h2>${X}</div>
    ${has?`<div class="fo-cam"><video id="fo-v" playsinline muted></video><i></i></div><p class="sh-desc" id="fo-st">Point the camera at the barcode.</p>`
      :`<p class="sh-desc">This browser can't read barcodes with the camera (Chrome on Android can). Type the number under the bars instead.</p>`}
    <div class="fo-sr"><input id="fo-code" type="text" inputmode="numeric" placeholder="Barcode number" autocomplete="off"><button class="btn" id="fo-go">Find</button></div>`);
  let stream=null,alive=true;
  const stop=()=>{alive=false;if(stream) stream.getTracks().forEach(t=>t.stop());stream=null;};
  const old=camStop;camStop=()=>{stop();camStop=old;};
  const found=async code=>{stop();buzz(15);
    const st=$("fo-st");if(st) st.textContent=`Looking up ${code}…`;
    const mine=fdLib().foods.find(f=>f.code===code)||fdLib().recent.find(f=>f.code===code);
    if(mine) return openFoodQty(mine,meal);
    try{const f=await offProduct(code);if(f) return openFoodQty(f,meal);
      toast("Not on Open Food Facts: add it once from the label");openFoodNew(meal,{code});}
    catch(e){toast("Open Food Facts isn't answering");if($("fo-st")) $("fo-st").textContent="Couldn't reach Open Food Facts. Try again in a moment.";}
  };
  $("fo-go").onclick=()=>{const c=$("fo-code").value.replace(/\D/g,"");if(c.length>=6) found(c); else {toast("Type the number under the bars");$("fo-code").focus();}};
  $("fo-code").onkeydown=e=>{if(e.key==="Enter") $("fo-go").click();};
  if(!has) return;
  try{
    stream=await navigator.mediaDevices.getUserMedia({video:{facingMode:"environment",width:{ideal:1280}},audio:false});
    if(!alive){stop();return;}
    const v=$("fo-v");v.srcObject=stream;await v.play();
    const det=new BarcodeDetector({formats:["ean_13","ean_8","upc_a","upc_e","code_128"]});
    const tick=async()=>{if(!alive) return;try{const r=await det.detect(v);const c=r.find(x=>/^\d{6,14}$/.test(x.rawValue));if(c) return found(c.rawValue);}catch(e){}
      setTimeout(tick,180);};
    tick();
  }catch(e){const st=$("fo-st");if(st) st.textContent="No camera access: type the number below.";}
}

/* ---------- meal options: save as a meal, copy to another day, clear */
function openMealMenu(m){
  const d=fdDate(),its=fdDay(d).items.filter(i=>i.m===m);
  openSheet(`<div class="sh-top"><h2>${MEAL_NAME[m]}</h2>${X}</div>
    <div class="field"><label for="mm-n">Save these ${its.length} foods as a meal</label><input id="mm-n" type="text" placeholder="e.g. My porridge" value=""></div>
    <div class="savebar"><span class="st">Then it's one tap from the ${MEAL_NAME[m].toLowerCase()} card</span><button class="btn" id="mm-save">Save meal</button></div>
    <h3 class="sh-sub">Copy to</h3>
    <div class="fo-2"><button class="btn quiet" id="mm-today" ${d===todayISO()?"disabled":""}>Today</button><button class="btn quiet" id="mm-tom">The next day</button></div>
    <button class="pl-q" id="mm-clr" style="color:var(--rose);margin-top:14px">Delete all ${its.length}</button>`);
  const strip=x=>({n:x.n,b:x.b,q:x.q,k:x.k,c:x.c,p:x.p,f:x.f,src:x.src,key:x.key,code:x.code,por:x.por,abs:x.abs});
  $("mm-save").onclick=()=>{const name=$("mm-n").value.trim();if(!name) return toast("Give it a name");
    const L=fdLib();L.meals.unshift({id:fdId(),name,m,items:its.map(strip)});fdSaveLib(L);buzz(10);closeSheet();render();toast(`Saved: ${name}`);};
  $("mm-today").onclick=()=>{addItems(todayISO(),m,its.map(strip));closeSheet();toast("Copied to today");};
  $("mm-tom").onclick=()=>{addItems(isoAdd(d,1),m,its.map(strip));closeSheet();toast("Copied to the next day");};
  $("mm-clr").onclick=()=>{const day=fdDay(d),old=day.items;day.items=old.filter(i=>i.m!==m);fdSaveDay(d,day);closeSheet();render();
    toast(`${MEAL_NAME[m]} cleared`,"Undo",()=>{const dd=fdDay(d);dd.items=old;fdSaveDay(d,dd);render();});};
}

/* ---------- where the target comes from */
function openFoodTarget(){
  const N=DATA.nutrition;
  if(!N||N.date!==todayISO()) return openSheet(`<div class="sh-top"><h2>Today's target</h2>${X}</div><p class="sh-desc">The target appears once today's Garmin data are in (basal burn). Past days keep the target they had.</p>`);
  const p=N.parts||{},g=N.goal||{};
  openSheet(`<div class="sh-top"><h2>Today's target</h2>${X}</div>
    <div class="sh-big" style="color:var(--alpine)">${nf(N.kcal)}<small>kcal</small></div>
    <p class="sh-desc">Recomputed every 10 minutes from what you actually burn, so a longer ride or a lazier day moves it. Updated ${esc(N.updated)}.</p>
    <div class="kv"><span>Basal</span><b>${nf(p.basal)}</b><span>Active so far</span><b>${nf(p.active_so_far)}</b><span>Rest of the day</span><b>${nf(p.rest_of_day)}</b>
      <span>Sessions still to do</span><b>${nf(p.planned)}</b><span>Burn today</span><b>${nf(N.burn)}</b>
      <span>${N.deficit>=0?"Deficit":"Surplus"}</span><b>${N.deficit>=0?"−":"+"}${nf(Math.abs(N.deficit))}</b></div>
    <p class="sh-desc">${esc(g.why||"")}${N.kind==="hard"?" · hard day: deficit kept small so the session and the refill come first":N.kind==="easy"?" · easy day: carries more of the week's deficit":""}</p>
    <div class="kv"><span>Carbs</span><b>${N.carbs} g · ${N.carbs_gkg} g/kg</b>${N.bike_carbs?`<span>of which on the bike</span><b>${N.bike_carbs} g</b>`:""}<span>Protein (1.75 g/kg)</span><b>${N.protein} g</b><span>Fat (minimum for hormones)</span><b>${N.fat} g</b></div>
    ${(N.notes||[]).length?`<ul class="fo-notes">${N.notes.map(n=>`<li>${esc(n)}</li>`).join("")}</ul>`:""}
    <p class="sh-desc">Garmin's calorie numbers can run high. After 3–4 weeks of logging, what you ate and how the weight moved tell your real burn: that check is the next step.</p>`);
}

/* ---------- dictate a meal: say it in your own words, the AI splits it into foods and grams, the app counts */
// The AI only does what it is good at: understanding "pasta e piselli classica, 120 g di pasta" and turning it into
// ingredients with realistic home grams. The kcal come from the generic list (CREA/USDA) or your own foods whenever
// the AI can point to one, so the same dish always gives the same numbers; only foods outside the list keep the AI's
// estimate (marked ~). Saying the name of one of your saved meals ("colazione classica") brings it back as it is.
const MIC_IC=`<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21"/></svg>`;
function openDictate(meal,pre){
  if(!aiKey()) return aiNeeded("Dictating a meal");
  openSheet(`<div class="sh-top"><h2>Say what you ate</h2>${X}</div>
    <p class="sh-desc">Your words, grams only if you know them: “a pranzo pasta e piselli classica, 120 g di pasta”, “colazione classica”, “una mela e due cracker”.</p>
    <div class="as-in dc-in"><textarea id="dc-t" rows="2" placeholder="Listening…">${esc(pre||"")}</textarea>
      <button class="as-b" id="dc-mic" aria-label="Speak">${MIC_IC}</button></div>
    <div class="savebar" style="margin-top:14px"><span class="st" id="dc-st"></span><button class="btn" id="dc-go">Count it</button></div>`);
  const ta=$("dc-t"),mic=$("dc-mic");let quiet=null,busy=false;
  const grow=()=>{ta.style.height="auto";ta.style.height=Math.min(innerHeight*.4,ta.scrollHeight)+"px";};
  // you stop talking for a moment → it counts by itself (tap the mic to keep editing instead)
  const D=dictation(ta,()=>{grow();clearTimeout(quiet);quiet=setTimeout(()=>{if(D&&D.on&&ta.value.trim()) go();},2600);},
    on=>{mic.classList.toggle("on",on);ta.placeholder=on?"Listening… pause and it counts":"Type or tap the mic";});
  const go=async()=>{
    clearTimeout(quiet);if(D) D.stop();const text=ta.value.trim();if(!text||busy) return;
    busy=true;$("dc-go").disabled=true;
    const t0=Date.now(),tick=setInterval(()=>{const s=$("dc-st");if(s) s.textContent=`Working it out… ${Math.round((Date.now()-t0)/1000)} s`;},500);
    try{const r=await dictateParse(text,meal);clearInterval(tick);openDictReview(r,text);}
    catch(e){clearInterval(tick);busy=false;const s=$("dc-st");if(s){s.textContent=e.message;$("dc-go").disabled=false;}}
  };
  $("dc-go").onclick=go;
  ta.oninput=()=>{grow();clearTimeout(quiet);};
  ta.onkeydown=e=>{if(e.key==="Enter"&&!e.shiftKey){e.preventDefault();go();}};
  if(D){mic.onclick=()=>{clearTimeout(quiet);D.toggle();};const old=camStop;camStop=()=>{clearTimeout(quiet);D.stop();camStop=old;};
    if(!pre) D.start(); else setTimeout(()=>ta.focus({preventScroll:true}),300);}
  else{mic.remove();ta.placeholder="Type, or use the keyboard's mic";setTimeout(()=>ta.focus({preventScroll:true}),300);}
  grow();
}
// ingredients of Italian home cooking that a dish brings in even when you don't name them
const DICT_CORE=GEN.filter(f=>/^(olio extra|burro|parmigiano|grana|cipoll|aglio|passata|pomodori$|pasta di semola \(cruda|riso bianco \(crudo|pane comune|zucchero|latte (intero|parz)|uova|farina)/i.test(f.n)).map(f=>f.n);
async function dictateParse(text,meal){
  const L=fdLib(),mine=L.foods.filter(f=>f.src==="my").slice(-80);
  // only the foods that could matter go to the AI: what the words point to, plus the basics of home cooking.
  // A short request is answered in a few seconds; the whole list made it slow enough to time out.
  const cand=new Set(DICT_CORE);
  for(const w of fnorm(text).split(" ").filter(w=>w.length>=3)) for(const f of localSearch(w).slice(0,6)) cand.add(f.n);
  const names=[...new Set([...mine.map(f=>f.n),...cand])].slice(0,160);
  const saved=L.meals.map(s=>`${s.id}=${s.name} (${s.items.map(i=>i.n).join(", ").slice(0,80)})`).join("; ");
  const now=new Date(),hm=`${now.getHours()}:${String(now.getMinutes()).padStart(2,"0")}`;
  const {json:j}=await aiCall([{role:"user",parts:[{text:`An Italian athlete tells what he ate, in Italian, dictated by voice (expect no punctuation and small recognition slips). Turn it into foods with grams.
Text: "${text}"
Time now ${hm}; the meal open in the app: ${meal}. Meal codes: b breakfast, s1 morning snack, l lunch, s2 afternoon snack, r ride fuel (on the bike), d dinner, s3 evening snack. Use the meal he names, else the open one.
Rules:
- Split a dish into its ingredients as made at home in Italy (pasta e piselli: pasta, piselli, olio, cipolla, passata/pomodoro…). "Classica/normale" = the usual home recipe.
- Grams he says are kept exactly. Pasta, rice, cereals: his grams are dry weight unless he says cooked. Missing quantities: typical Italian home portions; canteen portions if he says mensa; restaurant portions if ristorante/pizzeria/trattoria. Count words: "due fette", "un panino", "una mela". "Abbondante" ≈ 1.3× a normal portion, "un po' / pochettino" ≈ half a portion, "filo d'olio" ≈ 5 g.
- Cooking/dressing oil: realistic home amount (about 10 g per portion of pasta or vegetables, 5 g for a small side) unless he says more or less.
- For every food pick the exact name from LIST when one really is the same food (raw/cooked state must match the grams you give); otherwise leave "ref" empty. Always give values per 100 g as well.
- If he names one of his SAVED meals, return it as one item {"saved":"id","x":1} (x = how many, e.g. 1.5 for a bigger one), not its ingredients.
LIST: ${names.join("; ")}
SAVED: ${saved||"none"}
JSON only: {"meal":"l","dish":"short Italian name of what he ate, e.g. Pasta e piselli","items":[{"ref":"","name":"short Italian name","g":0,"kcal":0,"carbs":0,"protein":0,"fat":0}],"note":"one short English line if you had to guess something important, else empty"}`}]}],45000);
  const m=MEAL_NAME[j.meal]?j.meal:meal,items=[];
  const byName=new Map([...GEN,...mine].map(f=>[fnorm(f.n),f]));
  for(const x of j.items||[]){
    if(x.saved){const s=L.meals.find(z=>z.id===x.saved);if(!s) continue;const k=+x.x>0&&+x.x<=5?+x.x:1;
      for(const it of s.items) items.push({...it,q:it.q?f1(it.q*k):0,abs:it.abs?{k:it.abs.k*k,c:it.abs.c*k,p:it.abs.p*k,f:it.abs.f*k}:undefined,from:s.name});continue;}
    const g=+x.g;if(!(g>0&&g<3000)) continue;
    const f=x.ref&&byName.get(fnorm(x.ref));
    if(f){items.push({n:f.n,b:f.b||"",q:f1(g),k:f.k,c:f.c,p:f.p,f:f.f,src:f.src,key:f.key,code:f.code||"",por:f.por||[]});continue;}
    const k=+x.kcal;if(!x.name||!(k>=0&&k<=900)) continue;
    items.push({n:String(x.name).slice(0,60),b:"AI estimate",q:f1(g),k:f1(k),c:f1(x.carbs),p:f1(x.protein),f:f1(x.fat),src:"ai",key:"ai:"+fnorm(x.name)});
  }
  if(!items.length) throw new Error("Couldn't make out any food: try saying it again");
  return {meal:m,dish:String(j.dish||"").slice(0,50),note:String(j.note||"").slice(0,140),items};
}
function openDictReview(r,text){
  const d=fdDate(),its=r.items.map(x=>({...x}));let m=r.meal;
  const L=fdLib(),known=L.meals.some(s=>fnorm(s.name)===fnorm(r.dish));
  const fromSaved=its.length&&its.every(i=>i.from);
  openSheet(`<div class="sh-top"><h2>${esc(r.dish||"What you ate")}</h2>${X}</div>
    <p class="sh-desc dc-said">“${esc(text)}”</p>
    <div class="fo-ms scroll-x">${MEALS.map(([k,n])=>`<button data-dm="${k}" class="${k===m?"on":""}">${n.replace(" snack","")}</button>`).join("")}</div>
    <div id="dc-list"></div>
    <div class="dc-tot" id="dc-tot"></div>
    ${r.note?`<p class="fo-note">${esc(r.note)}</p>`:""}
    ${r.dish&&!fromSaved?`<label class="dc-keep"><input type="checkbox" id="dc-keep"${known?" checked":""}> Remember as “${esc(r.dish)}”: next time just say the name</label>`:""}
    <div class="savebar" style="margin-top:14px"><button class="btn quiet" id="dc-edit">Edit</button><button class="btn" id="dc-ok">Add</button></div>`);
  const draw=()=>{
    $("dc-list").innerHTML=its.map((it,i)=>{const t=itTot(it);return `<div class="dc-it"><div><b>${esc(it.n)}${it.src==="ai"?` <i title="AI estimate">~</i>`:""}</b>
      <span>${it.from?esc(it.from):it.src==="ai"?"AI estimate":it.src==="my"?"your food":"typical values"}</span></div>
      ${it.abs?`<span class="dc-g">—</span>`:`<label class="dc-g"><input type="number" inputmode="decimal" min="0" step="any" data-dg="${i}" value="${f1(it.q)}"><small>g</small></label>`}
      <em>${nf(t.k)}</em><button class="fo-x" data-dx="${i}" aria-label="Remove">×</button></div>`;}).join("")||`<p class="sh-desc">Nothing left: tap Edit to say it again.</p>`;
    tot();
    document.querySelectorAll("[data-dg]").forEach(inp=>inp.oninput=()=>{const it=its[+inp.dataset.dg];it.q=+String(inp.value).replace(",",".")||0;
      inp.closest(".dc-it").querySelector("em").textContent=nf(itTot(it).k);tot();});
    document.querySelectorAll("[data-dx]").forEach(b=>b.onclick=()=>{its.splice(+b.dataset.dx,1);buzz(4);draw();});
  };
  const tot=()=>{const T=sumTot(its);$("dc-tot").innerHTML=`<b>${nf(T.k)}</b><span>kcal</span><small>C ${r0(T.c)} · P ${r0(T.p)} · F ${r0(T.f)} g</small>`;$("dc-ok").textContent=its.length?`Add ${its.length} to ${MEAL_NAME[m].toLowerCase()}`:"Add";};
  document.querySelectorAll("[data-dm]").forEach(b=>b.onclick=()=>{m=b.dataset.dm;buzz(4);document.querySelectorAll("[data-dm]").forEach(x=>x.classList.toggle("on",x===b));tot();});
  $("dc-edit").onclick=()=>openDictate(m,text);
  $("dc-ok").onclick=()=>{
    const list=its.filter(i=>i.abs||i.q>0).map(({from,...i})=>i);if(!list.length) return toast("Nothing to add");
    addItems(d,m,list);
    for(const i of list) if(i.key&&!i.abs) remember({key:i.key,n:i.n,b:i.b,k:i.k,c:i.c,p:i.p,f:i.f,por:i.por||[],src:i.src,code:i.code});
    const keep=$("dc-keep");
    if(keep&&keep.checked&&r.dish){const L2=fdLib();L2.meals=L2.meals.filter(s=>fnorm(s.name)!==fnorm(r.dish));
      L2.meals.unshift({id:fdId(),name:r.dish,m,items:list.map(({id,m:_m,...i})=>i)});fdSaveLib(L2);}
    buzz(12);closeSheet();render();toast(`${nf(sumTot(list).k)} kcal added to ${MEAL_NAME[m].toLowerCase()}`);
  };
  draw();
}
