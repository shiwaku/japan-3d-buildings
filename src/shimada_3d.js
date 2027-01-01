// Orthographic extrusion of the same survey polygons used by the plan view.
// Coordinates are metres east and south of the NW sheet corner. Height is above
// one common horizontal plane. No point cloud, terrain service or GPU is needed.
const Shimada3D = (() => {
  "use strict";
  const clamp = (a, lo, hi) => Math.max(lo, Math.min(hi, a));

  function footprint(path) {
    const rings = path.split("M").slice(1).map(ring =>
      ring.slice(0, -1).split(" ").map(pair => pair.split(",").map(Number)));
    const points = rings.flat(), xs = points.map(p => p[0]), ys = points.map(p => p[1]);
    const left = Math.min(...xs), right = Math.max(...xs), top = Math.min(...ys), bottom = Math.max(...ys);
    return {rings, x:(left + right)/2, y:(top + bottom)/2, width:right-left, length:bottom-top};
  }

  function home(shape) {
    return shape
      ? {x:shape.x, y:shape.y, span:clamp(Math.max(shape.width, shape.length)*3.5, 115, 510), yaw:-.63, elevation:.64}
      : {x:200, y:150, span:530, yaw:-.48, elevation:.68};
  }

  function projection(camera, w, h) {
    const {x,y,yaw,elevation,span} = camera;
    const co = Math.cos(yaw), si = Math.sin(yaw);
    const pitch = Math.sin(elevation), rise = Math.cos(elevation);
    const scale = Math.min(w, h * 1.58) / span;
    const ox = w / 2, oy = h * .55;
    // At fixed screen x and y the nearest surface has the greatest visible height.
    const project = (px,py,z=0) => [
      ox + scale*(co*(px-x) - si*(py-y)),
      oy + scale*(pitch*(si*(px-x) + co*(py-y)) - rise*z)
    ];
    function offset(dx,dy) {
      return [(co*dx+si*dy/pitch)/scale, (-si*dx+co*dy/pitch)/scale];
    }
    return {project, offset, scale, pitch, rise, north:Math.atan2(si,co*pitch)};
  }

  function rgb(code, gain=1) {
    const n = parseInt(code.slice(1),16);
    const ch = shift => Math.min(255, Math.round(((n>>shift)&255)*gain));
    return (255<<24)|(ch(0)<<16)|(ch(8)<<8)|ch(16);
  }

  function material(color) {
    return {
      roof:rgb(color), lip:rgb(color,1.13), edge:rgb(color,.74),
      side:Array.from({length:17},(_,i)=>rgb(color,.54+i*.021)),
    };
  }

  function render(shapes, styles, camera, w, h, selected, dark) {
    const P = projection(camera,w,h);
    const pixels = new Uint32Array(w*h), hit = new Uint16Array(w*h);
    const depth = new Float32Array(w*h);
    const colors = new Map();
    const outside = rgb(dark ? "#14252e" : "#dce6eb");
    const floor = rgb(dark ? "#243944" : "#edf2f3");
    const grid = rgb(dark ? "#304954" : "#dce6e8");
    const shade = rgb(dark ? "#172933" : "#c8d6dd");
    const border = rgb(dark ? "#708793" : "#a6b9c0");
    const highlight = rgb(dark ? "#fff1ae" : "#102d3a");
    const u = P.offset(1,0), v = P.offset(0,1);
    const origin = P.offset(.5-w/2,.5-h*.55);
    const lineX = .45 * Math.hypot(u[0],v[0]), lineY = .45 * Math.hypot(u[1],v[1]);
    const step = P.scale < 2 ? 50 : 25;
    for (let j=0; j<h; j++) {
      let x = camera.x+origin[0]+v[0]*j, y = camera.y+origin[1]+v[1]*j;
      for (let i=0; i<w; i++, x+=u[0], y+=u[1]) {
        const k = w*j+i;
        if (x < 0 || y < 0 || x > 400 || y > 300) pixels[k]=outside;
        else if (Math.min(x,400-x)<2*lineX || Math.min(y,300-y)<2*lineY) pixels[k]=border;
        else if (Math.abs(x-step*Math.round(x/step)) < lineX ||
                 Math.abs(y-step*Math.round(y/step)) < lineY) pixels[k]=grid;
        else pixels[k]=floor;
      }
    }

    const firstPixel = n => Math.ceil(n-.5);
    // Scan a vertical screen ray through all rings together. Even/odd pairs
    // describe solid intervals including courtyards and disjoint parts.
    for (let id=0; id<shapes.length; id++) {
      const shape = shapes[id], style = styles[id];
      const height = (style.height || 0)*P.scale*P.rise;
      const [cx,cy] = P.project(shape.x,shape.y);
      const radius = Math.hypot(shape.width,shape.length)*P.scale*.5+1;
      if (cx+radius<0 || cx-radius>=w || cy+radius<0 || cy-radius-height>=h) continue;
      if (!colors.has(style.color)) colors.set(style.color,material(style.color));
      const surface = colors.get(style.color);
      const left = Math.max(0,Math.floor(cx-radius)), right = Math.min(w,Math.ceil(cx+radius));
      const slices = new Array(right-left);
      for (const ring of shape.rings) {
        let a = P.project(...ring[ring.length-1]);
        for (const point of ring) {
          const b = P.project(...point);
          const start = Math.max(left,firstPixel(Math.min(a[0],b[0])));
          const end = Math.min(right,firstPixel(Math.max(a[0],b[0])));
          if (end > start) {
            const slope = (b[1]-a[1])/(b[0]-a[0]);
            const facing = slope / Math.hypot(slope,P.pitch);
            const wall = surface.side[Math.round(8+8*facing)];
            for (let i=start; i<end; i++) {
              const line = slices[i-left] || (slices[i-left]=[]);
              line.push({y:a[1]+(i+.5-a[0])*slope, wall});
            }
          }
          a = b;
        }
      }
      for (let dx=0; dx<slices.length; dx++) {
        const line = slices[dx];
        if (!line) continue;
        line.sort((a,b)=>a.y-b.y);
        const x = dx+left;
        for (let i=1; i<line.length; i+=2) {
          const back = line[i-1].y, front = line[i].y;
          const start = Math.max(0,firstPixel(back-height));
          const end = Math.min(h,firstPixel(front));
          const lip = firstPixel(front-height);
          const shadowEnd = Math.min(h,firstPixel(front + height*.52*P.pitch));
          for (let y=Math.max(0,end); y<shadowEnd; y++) {
            const q = y*w+x;
            if (!hit[q] && pixels[q]!==outside) pixels[q]=shade;
          }
          for (let y=start, k=start*w+x; y<end; y++, k+=w) {
            const z = Math.min(height, front-y-.5);
            if (hit[k] && z < depth[k]) continue;
            hit[k] = id+1;
            depth[k] = z;
            pixels[k] = y<lip ? surface.roof : y===lip ? surface.lip : line[i].wall;
          }
        }
      }
    }
    // Crisp silhouettes and selection are applied only at visible pixels.
    const edges = styles.map(s=>colors.get(s.color)?.edge);
    let visible = false;
    for (let y=1; y<h-1; y++) {
      for (let k=y*w+1, end=k+w-2; k<end; k++) {
        const id=hit[k];
        if (!id) continue;
        if (id===selected+1) visible=true;
        if (hit[k-1]!==id || hit[k+1]!==id || hit[k-w]!==id || hit[k+w]!==id) {
          pixels[k]=id===selected+1 ? highlight : edges[id-1];
        }
      }
    }
    return {rgba:new Uint8ClampedArray(pixels.buffer), hit, visible, projection:P};
  }

  return {footprint, home, projection, render, clamp};
})();

// Redraw on demand. Dragging uses a smaller buffer and pointer picks use the
// visible surface IDs, including walls. At rest there is no animation loop.
function createShimadaView(onPick) {
  const {footprint,home,projection,render,clamp} = Shimada3D;
  const canvas=byId("city"), ctx=canvas.getContext("2d",{alpha:false});
  const theme=window.matchMedia("(prefers-color-scheme:dark)");
  let sets=[], shapes=[], source=null, selected=-1, styles=[], camera=home();
  let frame=null, pending=0, fullRes=0, drag=null, active=false;
  function redraw(moving=false) {
    if (!active) return;
    clearTimeout(fullRes);
    if (moving) fullRes=setTimeout(()=>redraw(),110);
    if (pending) return;
    pending=requestAnimationFrame(()=>{
      pending=0;
      if (!active || !canvas.clientWidth) return;
      // A bounded high resolution pass improves edges after interaction.
      const w=Math.min(moving ? 680 : 1440, Math.round(canvas.clientWidth*(moving ? 1 : 2)));
      const h=Math.round(w*canvas.clientHeight/canvas.clientWidth);
      if (w<=0 || h<=0) return;
      if (canvas.width!==w || canvas.height!==h) {canvas.width=w;canvas.height=h;}
      frame=render(shapes,styles,camera,w,h,selected,theme.matches);
      ctx.putImageData(new ImageData(frame.rgba,w,h),0,0);
      const P=frame.projection, r=canvas.clientWidth/w;
      const unit=[100,50,20,10,5,2,1].find(m=>m*P.scale<w*.19) || 1;
      byId("scale3d").style.width = (unit*P.scale*r)+"px";
      put("scale3d",unit+" m");
      byId("north").style.transform="rotate("+P.north+"rad)";
      const pin=byId("pin");
      pin.hidden=!frame.visible;
      if (frame.visible) {
        const shape=shapes[selected];
        const level=styles[selected].height;
        const [x,y]=P.project(shape.x,shape.y,level || 0);
        const top = Math.min(...shape.rings.flat().map(p=>P.project(p[0],p[1],level || 0)[1]));
        pin.textContent = "ID "+sets[selected].source_id+"  ·  "+(level==null ? "高さなし" : metres(level));
        pin.style.left=clamp(x*r,78,canvas.clientWidth-78)+"px";
        pin.style.top=clamp(Math.min(y,top)*r-7,36,canvas.clientHeight-12)+"px";
      }
    });
  }
  function set(next, index, show, heights, tones) {
    const switched=sets!==next;
    if (switched) {
      sets=next;
      shapes=sets.map(b=>footprint(b.path));
      camera=home();
    }
    active=show;
    selected=index;
    source={heights,tones};
    if (!show) return;
    const palette=getComputedStyle(document.documentElement);
    const color={};
    for (const name of new Set(tones)) color[name]=palette.getPropertyValue("--"+name).trim();
    styles=sets.map((b,i)=>({height:heights[i],color:color[tones[i]]}));
    redraw();
  }
  function focus(reset=false) {
    const pose=home(shapes[selected]);
    if (!reset) {pose.yaw=camera.yaw;pose.elevation=camera.elevation;}
    camera=pose;
    redraw();
  }
  function zoom(factor, dx=0, dy=0, moving=false) {
    const w=canvas.clientWidth, h=canvas.clientHeight;
    const before=projection(camera,w,h).offset(dx,dy);
    camera.span=clamp(camera.span*factor,45,700);
    const after=projection(camera,w,h).offset(dx,dy);
    camera.x=clamp(camera.x+before[0]-after[0],0,400);
    camera.y=clamp(camera.y+before[1]-after[1],0,300);
    redraw(moving);
  }
  byId("farther").addEventListener("click",()=>zoom(1.35));
  byId("closer").addEventListener("click",()=>zoom(1/1.35));
  byId("fit").addEventListener("click",()=>{camera=home();redraw();});
  byId("focus").addEventListener("click",()=>focus());
  canvas.addEventListener("wheel",e=>{
    e.preventDefault();
    const rect=canvas.getBoundingClientRect();
    const dy=e.deltaY*(e.deltaMode===1?18:e.deltaMode===2?rect.height:1);
    zoom(Math.exp(clamp(dy*.0016,-.42,.42)),e.clientX-rect.left-rect.width*.5,e.clientY-rect.top-rect.height*.55,true);
  },{passive:false});
  canvas.addEventListener("contextmenu",e=>e.preventDefault());
  canvas.addEventListener("pointerdown",e=>{
    if (drag || !e.isPrimary) return;
    drag={id:e.pointerId, x:e.clientX, y:e.clientY, initial:{...camera},
          pan:e.button!==0||e.shiftKey, moved:false};
    canvas.setPointerCapture(e.pointerId);
  });
  canvas.addEventListener("pointermove",e=>{
    if (!drag || drag.id!==e.pointerId) return;
    const dx=e.clientX-drag.x, dy=e.clientY-drag.y;
    if (!drag.moved && Math.hypot(dx,dy)<4) return;
    drag.moved=true;
    const c=drag.initial;
    if (drag.pan) {
      const delta=projection(c,canvas.clientWidth,canvas.clientHeight).offset(dx,dy);
      camera.x=clamp(c.x-delta[0],0,400);
      camera.y=clamp(c.y-delta[1],0,300);
    } else {
      camera.yaw=c.yaw+dx*.008;
      camera.elevation=clamp(c.elevation+dy*.005,.22,1.49);
    }
    redraw(true);
  });
  canvas.addEventListener("pointerup",e=>{
    if (!drag || drag.id!==e.pointerId) return;
    const click=!drag.moved && !drag.pan;
    drag=null;
    if (click && frame) {
      const box=canvas.getBoundingClientRect();
      const x=Math.floor((e.clientX-box.left)*canvas.width/box.width);
      const y=Math.floor((e.clientY-box.top)*canvas.height/box.height);
      const id=frame.hit[y*canvas.width+x];
      if (x>=0 && x<canvas.width && id) onPick(id-1);
    }
    redraw();
  });
  canvas.addEventListener("lostpointercapture",()=>{drag=null;});
  canvas.addEventListener("keydown",e=>{
    switch (e.key) {
      case "ArrowLeft": camera.yaw-=.16;break;
      case "ArrowRight": camera.yaw+=.16;break;
      case "ArrowUp": camera.elevation=clamp(camera.elevation+.1,.22,1.49);break;
      case "ArrowDown": camera.elevation=clamp(camera.elevation-.1,.22,1.49);break;
      case "+":case "=":zoom(1/1.35);break;
      case "-":zoom(1.35);break;
      case "Home": camera=home();break;
      default:return;
    }
    e.preventDefault();
    redraw();
  });
  new ResizeObserver(()=>redraw()).observe(canvas);
  theme.addEventListener("change",()=>{if(active && source) set(sets,selected,true,source.heights,source.tones);});
  return {set,focus};
}
