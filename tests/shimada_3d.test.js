// Offline geometry checks. Run with node --test tests/shimada_3d.test.js
const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const source = fs.readFileSync(path.join(__dirname, "../src/shimada_3d.js"), "utf8");
const scene = vm.runInThisContext(source + "\nShimada3D");
const cam = {x:50, y:50, span:100, yaw:0, elevation:Math.PI/4};
const w=300, h=240;
const square=scene.footprint("M25,25 75,25 75,75 25,75Z");

function draw(shapes, heights, camera=cam) {
  return scene.render(shapes, heights.map(height=>({height, color:"#498abc"})),
                      camera, w, h, 0, false);
}

function pick(view,x,y,z=0) {
  const [u,v]=view.projection.project(x,y,z);
  return view.hit[Math.floor(v)*w+Math.floor(u)];
}

test("rotation, pan and true vertical scale", () => {
  for (const yaw of [0, -0.4, Math.PI/2, Math.PI]) {
    const p=scene.projection({...cam,yaw},w,h);
    const [x,y]=p.project(53,46,0);
    const [dx,dy]=p.offset(x-w/2,y-h*.55);
    assert(Math.abs(dx-3)<1e-9 && Math.abs(dy+4)<1e-9);
    const [rx,ry]=p.project(53,46,25);
    assert.equal(rx,x);
    assert(Math.abs(y-ry-25*p.scale*Math.cos(cam.elevation))<1e-9);
  }
});

test("roof and wall are both selectable, a missing height stays flat", () => {
  const model=draw([square],[12]);
  const flat=draw([square],[null]);
  assert.equal(pick(model,50,28,12),1);
  assert.equal(pick(model,50,75,6),1);
  assert.equal(pick(flat,50,28,12),0);
  assert.equal(pick(flat,50,50),1);
  assert.equal(pick(model,50,78),0);
});

test("courtyards and gaps between building parts are empty", () => {
  const g=scene.footprint("M25,25 75,25 75,75 25,75ZM40,40 60,40 60,60 40,60ZM80,40 90,40 90,60 80,60Z");
  const view=draw([g],[3]);
  assert.equal(pick(view,50,50),0);
  assert.equal(pick(view,32,50),1);
  assert.equal(pick(view,77,50),0);
  assert.equal(pick(view,84,50),1);
});

test("nearer walls occlude distant roofs regardless of drawing order", () => {
  const near=scene.footprint("M30,76 70,76 70,88 30,88Z");
  assert.equal(pick(draw([near,square],[30,5]),50,68,5),1);
  assert.equal(pick(draw([square,near],[5,30]),50,68,5),2);
});
