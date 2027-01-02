// No network requests or map tiles. Only the current cell's JSON becomes objects.
const byId = id => document.getElementById(id);
const put = (id, text) => { byId(id).textContent=text; };
const count = n => n.toLocaleString("ja-JP")+"件";
const metres = value => value==null ? "不明" : Number(value.toFixed(3))+" m";
const hint3 = "ドラッグで回転・傾き、右ドラッグで移動。";
const hint2 = "ドラッグで移動。ホイールで拡大縮小。";
const scope = JSON.parse(byId("metadata").textContent);
const cells = scope.cells;
const view = createShimadaView(pick, {mesh:true});
const locatorButtons = new Map();
let cell, rows=[], colors=[], heights=[], selected=-1, available=cells;

function readRows(c) {
  const raw=JSON.parse(byId("m"+c.code).textContent);
  return raw.map(([source_id, district, usage, structure, height, floors, base, relief,
                   area, review, origin, cross, path]) => ({
    source_id,district,usage,structure,height,floors,base,relief,area,review,origin,cross,path
  }));
}

function tone(r) {
  if (r.review) return "held";
  if (r.height==null) return "absent";
  return r.height>=10 ? "high" : r.height>=8 ? "mid" : "low";
}

function describe(r) {
  if (r.review==="terrain") return "地盤の高低差が推定高さ以上です。立体の採用を保留しています。";
  if (r.review==="small_area") return "面積が1㎡未満です。独立した建物かどうかの確認が必要です。";
  if (r.origin) {
    const name=["","R01H0059","R02H0039","R01H0059・R02H0039"][r.origin];
    return "地理院の地盤標高の原典は "+name+"。屋根点の有無は未確認です。"+
      (r.cross ? "外形が区画をまたいでいます。" : "");
  }
  return "県が階数から推定した高さです。実際の屋根の高さは未検証です。";
}

function pick(i) {
  const r=rows[i];
  if (!r) return;
  selected=i;
  put("message","");
  put("identifier","ID "+r.source_id);
  put("building",scope.district[r.district]+"　"+scope.usage_local[r.usage]);
  put("measure",r.height==null ? "高さ不明" : "推定 "+metres(r.height));
  put("state",r.review ? "要確認" : r.origin ? "観測待ち" : "立体あり");
  put("floors",(r.floors==null ? "階数不明" : r.floors+"階")+"・"+scope.structure_local[r.structure]);
  put("area",r.area.toLocaleString("ja-JP",{maximumFractionDigits:r.area<1 ? 6 : 2})+" ㎡");
  put("base",metres(r.base));
  put("roof",metres(r.height==null ? null : r.base+r.height));
  put("relief",metres(r.relief));
  put("reason",describe(r));
  byId("reason").style.setProperty("--tone","var(--"+colors[i]+")");
  view.set(rows,i,true,heights,colors);
}

function label(c) {
  return c.districts.slice(0,2).map(d=>scope.district[d]).join("・")+(c.districts.length>2?" ほか":"");
}

function menu(district) {
  const menu=byId("mesh");
  byId("district").value=String(district);
  available=district<0 ? cells : cells.filter(c=>c.districts.includes(district));
  menu.replaceChildren(...available.map(c=>new Option(c.code+"　"+label(c),c.code)));
}

// Start near an actual footprint in the selected district, with context around it.
function startIndex(district) {
  const indexes=[];
  for (let i=0;i<rows.length;i++) if (district<0 || rows[i].district===district) indexes.push(i);
  const targets=indexes.filter(i=>rows[i].origin && rows[i].area>=30);
  const choices=targets.length ? targets : indexes;
  const points=choices.map(i=>rows[i].path.slice(1).split(" ",1)[0].split(",").map(Number));
  const [x,y]=points.reduce(([x,y],p)=>[x+p[0]/points.length,y+p[1]/points.length],[0,0]);
  let best=0, distance=Infinity;
  for (let j=0;j<points.length;j++) {
    const d=(points[j][0]-x)**2+(points[j][1]-y)**2;
    if (d<distance) {distance=d;best=j;}
  }
  return choices[best];
}

function go(next, choose=null) {
  if (!available.includes(next)) menu(-1);
  if (cell!==next) {
    if (cell) locatorButtons.get(cell.code).removeAttribute("aria-current");
    cell=next;
    locatorButtons.get(cell.code).setAttribute("aria-current","true");
    rows=readRows(cell);
    colors=rows.map(tone);
    heights=rows.map(r=>r.height);
  }
  byId("mesh").value=cell.code;
  put("rank",cell.rank ? "観測待ち "+cell.rank+"位" : "観測待ちなし");
  put("names",label(cell));
  put("total",count(cell.total));
  put("known",count(cell.total-cell.pending-cell.tiny));
  put("waiting",count(cell.pending));
  put("tiny",count(cell.tiny));
  pick(choose ? choose(rows) : startIndex(Number(byId("district").value)));
  view.focus(false,choose ? 190 : 400);
}

function moveCell(dir) {
  go(available[(available.indexOf(cell)+dir+available.length)%available.length]);
}

function matches(r, kind) {
  if (kind==="pending") return r.origin>0;
  if (kind==="tiny") return r.height==null && !!r.review;
  if (kind==="held") return r.height!=null && !!r.review;
  return true;
}

function step(dir) {
  // The review controls cover the whole city, including cells outside a district filter.
  const kind=byId("kind").value;
  if (Number(byId("district").value)>=0) menu(-1);
  for (let i=selected+dir; i>=0 && i<rows.length; i+=dir) {
    if (matches(rows[i],kind)) return go(cell,()=>i);
  }
  const start=cells.indexOf(cell);
  for (let n=1;n<=cells.length;n++) {
    const c=cells[(start+n*dir+cells.length)%cells.length];
    if (c[kind]>0) return go(c,items=>dir>0 ? items.findIndex(r=>matches(r,kind))
                                         : items.findLastIndex(r=>matches(r,kind)));
  }
}

function findId(text) {
  const id=text.trim().normalize("NFKC");
  // JSON per building starts at column 1. Matching whole IDs avoids partial hits.
  const c=/^[1-9][0-9]*$/.test(id) && cells.find(c=>byId("m"+c.code).textContent.includes("\n["+id+","));
  if (!c) {put("message","該当するIDがありません。数字を確認してください。");return;}
  menu(-1);
  go(c,items=>items.findIndex(r=>r.source_id===Number(id)));
}

function position(code) {
  const n=Array.from(code,Number);
  return [(10*n[2]+n[3])*80+n[5]*10+n[7],(10*n[0]+n[1])*80+n[4]*10+n[6]];
}

function locator() {
  const map=byId("locator");
  const points=cells.map(c=>position(c.code));
  const xs=points.map(p=>p[0]), ys=points.map(p=>p[1]);
  const left=Math.min(...xs), top=Math.max(...ys);
  const w=Math.max(...xs)-left+1, h=top-Math.min(...ys)+1;
  map.style.setProperty("--ratio",String(w*1.24/h));
  map.style.gridTemplateColumns="repeat("+w+",1fr)";
  map.style.gridTemplateRows="repeat("+h+",1fr)";
  cells.forEach((c,i)=>{
    const b=document.createElement("button");
    const level=c.pending===0 ? 0 : c.pending<10 ? 1 : c.pending<40 ? 2 : c.pending<100 ? 3 : 4;
    b.style.gridArea=(top-ys[i]+1)+" / "+(xs[i]-left+1);
    b.style.setProperty("--level","var(--c"+level+")");
    b.title=c.code+"　"+label(c)+"　観測待ち "+count(c.pending);
    b.setAttribute("aria-label",b.title);
    b.tabIndex=-1; // The native mesh selector covers all cells for keyboard users.
    b.addEventListener("click",()=>{menu(-1);go(c);});
    locatorButtons.set(c.code,b);
    map.append(b);
  });
}

let pan=false;
byId("pan").addEventListener("click",()=>{
  pan=!pan;
  view.setPan(pan);
  byId("pan").setAttribute("aria-pressed",String(pan));
  put("hint",pan ? hint2 : hint3);
});

function mode(plan) {
  byId("pan").hidden=plan;
  byId("view3").setAttribute("aria-pressed",String(!plan));
  byId("view2").setAttribute("aria-pressed",String(plan));
  put("hint",plan||pan ? hint2 : hint3);
  view.setPlan(plan);
}

const sum=key=>cells.reduce((s,c)=>s+c[key],0);
const total=sum("total"), missing=sum("pending")+sum("tiny");
put("all",count(total));
put("solids",count(total-missing));
put("missing",count(missing));
put("coverage","全"+count(total)+"のうち立体 "+count(total-missing)+"（要確認 "+count(sum("held"))+"を含む）、高さ不明 "+count(missing)+"。外形の内部点で"+cells.length+"区画に分け、各建物を1回だけ表示します。");
byId("district").add(new Option("全地区","-1"));
scope.district.forEach((name,i)=>byId("district").add(new Option(name,i)));
byId("district").addEventListener("change",e=>{menu(Number(e.target.value));go(available[0]);});
byId("mesh").addEventListener("change",e=>go(cells.find(c=>c.code===e.target.value)));
byId("prevCell").addEventListener("click",()=>moveCell(-1));
byId("nextCell").addEventListener("click",()=>moveCell(1));
byId("view3").addEventListener("click",()=>mode(false));
byId("view2").addEventListener("click",()=>mode(true));
for (const [key,name] of [["pending","観測待ち"],["tiny","高さ不明・微小"],["held","立体の要確認"],["total","全件"]]) {
  byId("kind").add(new Option("市内 "+name+" "+count(sum(key)),key));
}
byId("kind").addEventListener("change",()=>step(1));
byId("prev").addEventListener("click",()=>step(-1));
byId("next").addEventListener("click",()=>step(1));
byId("find").addEventListener("submit",e=>{e.preventDefault();findId(byId("query").value);});
locator();
menu(-1);
mode(false);
go(cells[0]);
