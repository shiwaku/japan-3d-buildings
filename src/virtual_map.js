"use strict";
const byId = id => document.getElementById(id);
const put = (id,value) => {byId(id).textContent=value;};
const metres = value => value==null ? "—" : value.toFixed(2)+" m";
const signed = value => value==null ? "—" : (value>=.005 ? "+" : "")+metres(value);
const pages = JSON.parse(byId("observations").textContent);
const view = createShimadaView(choose,{mesh:true});
const reasons = {
  low:"高さ2m未満", wide:"標高の四分位範囲が5m超", sparse:"密度が2点/㎡未満",
  ground:"地盤点が半数以上", slope:"外周地盤の高低差が5m超",
  boundary:"内側50cmで中央値が1m超変化", untested:"内側が10点未満で境界の影響は未評価",
  too_few_points:"外形内が10点未満", incomplete_ground:"地盤が一部欠損",
  nonpositive:"標高差が0以下", no_estimate:"屋根候補の標高を算出できず"
};
const keys = {
  status:[["matched","比較対象・検査通過"],["fill","補完候補"],["caution","要確認・未評価"],["missing","保留"]],
  delta:[["lower","−1m未満"],["near","±1m以内"],["higher","＋1m超"],["missing","比較対象外"]],
  model:[["matched","点群由来"],["missing","一律3m"]]
};
let rows=[], heights=[], colors=[], selected=-1, moving=false;

function status(row) {
  if (row.lp_h_m==null) return "missing";
  if (row.flags) return "caution";
  return row.kind==="0" ? "fill" : "matched";
}
function appearance(row,mode) {
  if (mode==="model") return row.kind==="0" ? [3,"missing"] : [row.reference_m,"matched"];
  if (mode==="delta") {
    const d=row.delta_m;
    return d==null ? [null,"missing"] : [row.lp_h_m,d < -1 ? "lower" : d > 1 ? "higher" : "near"];
  }
  return [row.lp_h_m,status(row)];
}
function choose(i) {
  const row=rows[i];
  if (!row) return;
  selected=i;
  byId("building").value=String(i);
  const state=status(row);
  const name={matched:"点群由来と比較・検査通過",fill:"一律3mの補完候補",
    caution:row.flags==="untested" ? "境界の影響を未評価" : "要確認",missing:"推定保留"};
  put("state",name[state]);
  put("height",metres(row.lp_h_m));
  put("ref",row.kind==="0" ? "一律 3.00 m" : metres(row.reference_m));
  put("diff",signed(row.delta_m));
  put("base",metres(row.base_m)); put("roof",metres(row.lp_roof_m));
  put("area",row.area.toFixed(1)+" ㎡");
  put("count",row.point_count.toLocaleString("ja-JP")+" 点");
  put("shift",signed(row.shift_m));
  const notes=row.flags ? row.flags.split(",").map(flag=>reasons[flag]) : [];
  if (row.lp_status!=="estimated") notes.unshift(reasons[row.lp_status]);
  put("reason",notes.length ? notes.join("。")+"。" : state==="fill" ?
      "点群と境界の検査を通過しました。比較できるモデル高さはありません。" :
      "外形内とその内側の点群を確認しました。高さを現地で検証した建物ではありません。");
  view.set(rows,i,true,heights,colors);
}

function styleMap() {
  const mode=byId("mode").value;
  const values=rows.map(r=>appearance(r,mode));
  heights=values.map(v=>v[0]); colors=values.map(v=>v[1]);
  byId("legend").replaceChildren(...keys[mode].map(([key,label])=>{
    const span=document.createElement("span");
    span.textContent=label;
    span.style.setProperty("--dot","var(--"+key+")");
    return span;
  }));
  choose(selected);
}

function change() {
  const entry=pages[byId("location").value];
  rows=entry.rows;
  const compare=rows.filter(r=>r.delta_m!=null);
  const fill=rows.filter(r=>status(r)==="fill");
  const fixed=rows.filter(r=>r.kind==="0").length;
  const mae=compare.length ? compare.reduce((s,r)=>s+Math.abs(r.delta_m),0)/compare.length : null;
  put("cityname",entry.city+"　"+entry.tile);
  put("stats",rows.length+"件中"+compare.length+"件を比較。平均絶対差 "+metres(mae)+"。"+
      (fixed ? "一律3mの"+fixed+"件中"+fill.length+"件が補完候補。" : ""));
  byId("building").replaceChildren(...rows.map((r,i)=>new Option("ID "+r.source_id,String(i))));
  selected=rows.findIndex(r=>status(r)==="fill");
  if (selected<0) selected=Math.max(0,rows.findIndex(r=>status(r)==="matched"));
  styleMap();
}
function plan(value) {
  byId("plan").setAttribute("aria-pressed",String(value));
  byId("solid").setAttribute("aria-pressed",String(!value));
  byId("pan").disabled=value;
  view.setPlan(value);
}
byId("plan").addEventListener("click",()=>plan(true));
byId("solid").addEventListener("click",()=>plan(false));
byId("pan").addEventListener("click",()=>{
  moving=!moving;
  view.setPan(moving);
  byId("pan").setAttribute("aria-pressed",String(moving));
});
byId("mode").addEventListener("change",styleMap);
byId("building").addEventListener("change",()=>{choose(Number(byId("building").value)); view.focus(false,160);});
byId("location").addEventListener("change",change);
byId("next").addEventListener("click",()=>{
  for (let step=1;step<=rows.length;step++) {
    const i=(selected+step)%rows.length;
    if (["caution","missing"].includes(status(rows[i]))) {
      choose(i);
      view.focus(false,140);
      break;
    }
  }
});
byId("location").replaceChildren(...Object.entries(pages).map(([code,p])=>new Option(p.city,code)));
byId("location").value="22224";
byId("mode").value="status";
plan(true);
change();
