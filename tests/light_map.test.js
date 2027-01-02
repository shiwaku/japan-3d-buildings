// Exercise the offline viewer in Node without a browser or a network connection.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const test = require("node:test");
const src=name=>fs.readFileSync(path.join(__dirname,"../src",name),"utf8");

function viewer(html,width=520,height=350) {
  const events=[], nodes=new Map();
  let frame, last, draws=0;
  class Element {
    constructor(text="",value="") {
      this.textContent=text; this.value=String(value);
      this.style={setProperty(k,v){this[k]=v;}};
      this.children=[]; this.clientWidth=width; this.clientHeight=height;
    }
    setAttribute(k,v) {this[k]=v;}
    removeAttribute(k) {delete this[k];}
    addEventListener(type,fn) {events.push([this,type,fn]);}
    fire(type,props={}) {
      for (const [node,name,fn] of events) {
        if (node===this && type===name) fn({target:this,preventDefault(){},...props});
      }
    }
    append(c) {this.children.push(c);}
    add(c) {this.append(c); if (this.children.length===1) this.value=c.value;}
    replaceChildren(...c) {this.children=c;this.value=c[0]?.value||"";}
    getContext() {return {putImageData(data){ last=data;draws++; }};}
    getBoundingClientRect(){return {left:0,top:0,width,height};}
    setPointerCapture(){}
  }
  for (const match of html.matchAll(/\bid="([\w-]+)"/g)) {
    const id=match[1];
    assert(!nodes.has(id),"duplicate ID "+id);
    nodes.set(id,new Element());
  }
  const el=k=>{assert(nodes.has(k),"element "+k);return nodes.get(k);};
  for (const m of html.matchAll(/<script id="(\w+)" type="application\/json">([\s\S]+?)<\/script>/g)) {
    el(m[1]).textContent=m[2];
  }
  const script=html.match(/<script>\s*([\s\S]+?)<\/script>/)[1];
  const context=vm.createContext({
    document:{getElementById:el,createElement:()=>new Element(),documentElement:{}},
    window:{matchMedia:()=>new Element()},Option:Element,
    getComputedStyle:()=>({getPropertyValue:name=>html.match(new RegExp(name+":\\s*(#[\\da-f]{6})","i"))[1]}),
    Math, ImageData:class {constructor(rgba,w,h){Object.assign(this,{rgba,w,h});}},
    ResizeObserver:class{observe(){}},
    requestAnimationFrame:fn=>{frame=fn;return 1;}, setTimeout:()=>1,clearTimeout(){}
  });
  vm.runInContext(script,context);
  const run=s=>vm.runInContext(s,context);
  function draw() {
    assert(frame);
    const f=frame; frame=null; f();
    assert.equal(frame,null,"no animation loop");
    assert.equal(last.rgba.length,last.w*last.h*4);
    return last;
  }
  return {el,run,draw,click:k=>el(k).fire("click"),draws:()=>draws};
}
const pathA="M0,0 30,0 30,20 0,20Z";
const pathB="M70,40 93,40 93,60 70,60Z";
const pathTiny="M120,0 120.001,0 120.001,0.001Z";

function demo() {
  const a={code:"51343206",districts:[0],total:2,rank:1,pending:1,held:0,tiny:0};
  const b={code:"51343207",districts:[1],total:2,rank:0,pending:0,held:1,tiny:1};
  const meta={district:["北","南"],usage_local:["住宅"],structure_local:["木造"],cells:[a,b]};
  const payload=(code,entries)=>'<script id="m'+code+'" type="application/json">[\n'+
    entries.map(e=>JSON.stringify(e)).join(",\n")+"\n]</script>";
  const blocks=payload(a.code,[
    [17,0,0,0,null,null,6,1,600,"",2,0,pathA],
    [171,0,0,0,8,2,10,1,460,"",0,0,pathB]
  ])+payload(b.code,[
    [21,1,0,0,null,null,3,0,0.000001,"small_area",0,0,pathTiny],
    [22,1,0,0,5,1,2,6,600,"terrain",0,0,pathA]
  ]);
  return viewer(src("higashikagawa_light.html")
    .replace("<!--META-->",()=>JSON.stringify(meta))
    .replace("<!--CELLS-->",()=>blocks)
    .replace("/*RENDERER*/",()=>src("shimada_3d.js"))
    .replace("/*VIEWER*/",()=>src("higashikagawa_light.js")),300,210);
}

test("one mesh at a time, a flat pending roof and precise citywide ID search",()=>{
  const {el,run,draw,draws}=demo();
  assert.equal(run("rows.length"),2);
  assert.equal(el("all").textContent,"4件");
  assert.equal(el("identifier").textContent,"ID 17");
  assert.equal(el("roof").textContent,"不明");
  assert.match(el("reason").textContent,/R02H0039/);
  assert.equal(draws(),0);
  draw();
  assert.equal(draws(),1);
  el("query").value="１７１"; el("find").fire("submit");
  assert.equal(el("identifier").textContent,"ID 171");
  assert.equal(el("roof").textContent,"18 m");
  el("query").value="1"; el("find").fire("submit");
  assert(el("message").textContent.length>0);
  assert.equal(el("identifier").textContent,"ID 171");
  el("query").value="22"; el("find").fire("submit");
  assert.equal(el("mesh").value,"51343207");
  assert.match(el("reason").textContent,/高低差/);
  draw();
  assert.equal(draws(),2);
});

test("citywide review wraps and marks hidden tiny polygons without adding height",()=>{
  const {el,draw,click,run}=demo();
  el("kind").value="tiny"; el("kind").fire("change");
  draw();
  assert.equal(el("identifier").textContent,"ID 21");
  assert.equal(el("target").hidden,false);
  assert.match(el("pin").textContent,/位置のみ/);
  assert.equal(run("heights[selected]"),null);
  el("kind").value="held"; click("next");
  assert.equal(el("identifier").textContent,"ID 22");
  el("kind").value="pending"; click("prev");
  assert.equal(el("identifier").textContent,"ID 17");
  click("prev");draw();
  assert.equal(el("target").hidden,true);
  assert.equal(el("identifier").textContent,"ID 17");
});

test("district navigation, top-down picking, return to 3D and overview",()=>{
  const {el,draw,click}=demo();
  el("district").value="1";el("district").fire("change");
  assert.equal(el("mesh").children.length,1);
  assert.equal(el("mesh").value,"51343207");
  el("locator").children[0].fire("click");
  assert.equal(el("district").value,"-1");
  assert.equal(el("mesh").value,"51343206");
  click("view2");draw();
  assert.equal(el("view2")["aria-pressed"],"true");
  const p={isPrimary:true,button:0,clientX:200,clientY:146,pointerId:1};
  el("city").fire("pointerdown",p); el("city").fire("pointerup",p);
  assert.equal(el("identifier").textContent,"ID 171");
  click("view3");click("pan");click("fit");draw();
  assert.equal(el("view3")["aria-pressed"],"true");
  assert.equal(el("pan").hidden,false);
  click("prevCell"); assert.equal(el("mesh").value,"51343207");
  click("nextCell");assert.equal(el("mesh").value,"51343206");
});

test("all roofs and corners fit both portrait and landscape extents",()=>{
  const {run}=demo();
  for (const [w,h] of [[340,420],[1050,700]]) {
    for (const plan of [true,false]) {
      const scene=run("Shimada3D");
      const bounds={left:-10,right:1350,top:0,bottom:1050};
      const pose=scene.fitArea(bounds,plan,w,h,32);
      const projection=scene.projection(pose,w,h);
      for (const x of [-10,1350]) for (const y of [0,1050]) for (const z of [0,32]) {
        const [u,v]=projection.project(x,y,z);
        assert(u>=0 && u<w && v>=0 && v<h);
        if (plan) assert.equal(v,projection.project(x,y,0)[1]);
      }
    }
  }
});

function virtualDemo() {
  const fixed={source_id:"001",path:pathA,area:600,kind:"0",lp_h_m:2.3,
      reference_m:null,base_m:20,lp_roof_m:22.3,point_count:990,shift_m:null,
      lp_status:"estimated",flags:"",delta_m:null};
  const compare={...fixed,source_id:"002",path:pathB,kind:"2",lp_h_m:5.5,
      reference_m:7,delta_m:-1.5,shift_m:1.1,flags:"boundary"};
  const withheld={...fixed,lp_h_m:null,lp_status:"nonpositive",lp_roof_m:19};
  const data={"22224":{tile:"08OD5097",city:"菊川市",rows:[fixed,compare]},
              "22214":{tile:"08OD2464",city:"藤枝市",rows:[withheld]}};
  return viewer(src("virtual_map.html")
    .replace("/*DATA*/",()=>JSON.stringify(data))
    .replace("/*RENDERER*/",()=>src("shimada_3d.js"))
    .replace("/*CONTROLS*/",()=>src("virtual_map.js")),340,270);
}

test("point pilot keeps fixed heights out of comparisons and changes view on demand",()=>{
  const {el,draw,run,click}=virtualDemo();
  const first=draw();
  assert.match(el("cityname").textContent,/菊川市/);
  assert.match(el("stats").textContent,/2件中1件を比較。平均絶対差 1.50 m/);
  assert.equal(el("state").textContent,"一律3mの補完候補");
  assert.equal(el("diff").textContent,"—");
  assert.equal(run("heights[0]"),2.3);
  el("mode").value="model";
  el("mode").fire("change");
  draw();
  assert.equal(run("heights[0]"),3);
  assert.equal(run("heights[1]"),7);
  el("mode").value="delta";
  el("mode").fire("change");
  draw();
  assert.equal(run("heights[0]"),null);
  assert.equal(run("colors[1]"),"lower");
  click("next");
  draw();
  assert.equal(el("diff").textContent,"-1.50 m");
  assert.match(el("reason").textContent,/1m超/);
  click("solid");
  const solid=draw();
  assert.notDeepEqual(first.rgba,solid.rgba);
  assert.equal(el("solid")["aria-pressed"],"true");
  click("focus"); draw();
  click("fit"); draw();
  click("plan"); draw();
  assert.equal(el("plan")["aria-pressed"],"true");
});

test("point pilot replaces the active area and explains unestimated heights",()=>{
  const {el,draw,run}=virtualDemo();
  draw();
  el("location").value="22214";
  el("location").fire("change");
  draw();
  assert.equal(el("building").children.length,1);
  assert.match(el("reason").textContent,/標高差/);
  assert.equal(run("heights[0]"),null);
  assert.equal(run("colors[0]"),"missing");
  assert.equal(el("height").textContent,"—");
});
