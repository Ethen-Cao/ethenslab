// Offline shot planner. Geometry here is in the project's right-handed mm frame
// (+Z up, -Y front). Both the GL renderer and Cycles consume the same results.
import {ease} from './motion.mjs';
const clamp = t => Math.max(0,Math.min(1,t));
const mix = (a,b,x) => a+(b-a)*x;
const add = (a,b) => a.map((v,i)=>v+b[i]);
const sub = (a,b) => a.map((v,i)=>v-b[i]);
const mul = (a,k) => a.map(v=>v*k);
const dot = (a,b) => a.reduce((s,v,i)=>s+v*b[i],0);
const center = ([a,b]) => mul(add(a,b),.5);
const size = ([a,b]) => sub(b,a);
const range = pts => [Math.min,Math.max].map(fn=>[0,1,2].map(i=>fn(...pts.map(p=>p[i]))));
const corners = box => Array.from({length:8},(_,j)=>[0,1,2].map(i=>box[(j>>i)&1][i]));
const radians = a => a*Math.PI/180;

export const stories = {
  arc: {seconds:12, probes:[
    ['01-hero',0], ['02-approach',1.5], ['03-front',3], ['04-turn',4.5],
    ['05-side',6], ['06-rise',7.5], ['07-top',9], ['08-loop',12],
  ]},
  'exploded-orbit': {seconds:24, probes:[
    ['01-product',0], ['02-slide',3.7], ['03-lift',5.6], ['04-open',7],
    ['05-profile',12], ['06-reverse',17], ['07-return',20.3], ['08-loop',24],
  ]},
  cinematic: {seconds:30, probes:[
    ['01-reveal',2.24], ['02-surface',4.43], ['03-ports',7.0], ['04-rear',9.55],
    ['05-withdraw',17.5], ['06-core',20], ['07-layers',24.65], ['08-return',28.95],
  ]},
  assembly: {seconds:24, probes:[
    ['01-product',0], ['02-panels',4.6], ['03-withdraw',6.2], ['04-lift',8.2],
    ['05-layers',11.2], ['06-stack',15.4], ['07-return',19.7], ['08-product',24],
  ]},
};

// A drawer is recognisable by several layers sharing one horizontal travel.
// Distinct vertical offsets represent cumulative clearances. Move the stack
// as a rigid unit first, then open the gaps one by one, outside the sleeve.
function mechanism(groups) {
  const paths = new Map();
  for (const g of groups) {
    const [x,y] = g.offset;
    if (!x && !y) continue;
    const key = JSON.stringify([x,y]);
    if (!paths.has(key)) paths.set(key,[]);
    paths.get(key).push(g);
  }
  const stacks = [...paths.values()].filter(gs=>gs.length>1 && gs.some(g=>g.offset[2]));
  const levels = new Map();
  for (const gs of stacks) {
    const gaps = [...new Set(gs.map(g=>Math.abs(g.offset[2])).filter(Boolean))].sort((a,b)=>a-b);
    for (const g of gs) levels.set(g,gaps);
  }
  function shift(g,p) {
    const gaps = levels.get(g);
    if (!gaps) return mul(g.offset,ease(p,...g.interval));
    const [x,y,z] = g.offset;
    const travel = ease(p,...g.interval);
    let lift = 0;
    for (const [i,h] of gaps.entries()) {
      if (h>Math.abs(z)) break;
      const last = i === gaps.length-1 && i>0;
      const start = last ? 1.43 : 1+.15*i/Math.max(1,gaps.length-2);
      const end = last ? 1.83 : start+.27;
      lift += (h-(gaps[i-1]??0))*ease(p,start,end);
    }
    return [x*travel,y*travel,Math.sign(z)*lift];
  }
  return {shift,drawer:stacks.length>0};
}

function optics(az,el) {
  const a = radians(az), e = radians(el);
  const c = Math.cos(a), s = Math.sin(a), t = Math.cos(e), u = Math.sin(e);
  return {out:[s*t,-c*t,u],right:[c,s,0],up:[-s*u,c*u,t]};
}

// Fit opposing planes of a perspective frustum independently. Keep all
// model corners in front of the eye even when a detail fills the viewport.
function fit(points,axes,aspect,fov,fill) {
  const target = center(range(points));
  const slope = Math.tan(radians(fov)/2);
  let distance = 0;
  for (const [axis,k] of [[axes.right,aspect*fill],[axes.up,fill*.94]]) {
    let lo=Infinity, hi=-Infinity;
    for (const point of points) {
      const v=sub(point,target), x=dot(v,axis), z=dot(v,axes.out)*slope*k;
      lo=Math.min(lo,x-z);
      hi=Math.max(hi,x+z);
    }
    distance=Math.max(distance,(hi-lo)/(2*slope*k));
    const correction=mul(axis,(lo+hi)/2);
    target.forEach((_,i)=>target[i]+=correction[i]);
  }
  return {target,distance};
}

function focusParts(parts,groups) {
  // Choose by geometry; no product-specific project, part, or group names.
  const byHeight = [...groups].sort((a,b)=>b.offset[2]-a.offset[2]);
  const boards = byHeight.map(g=>{
    const candidates=parts.filter(p=>p.group===g.id && !p.face);
    const flats=candidates.filter(p=>{
      const [x,y,z]=size(p.bounds);
      return Math.min(x,y)>z*8 && z>.25;
    }).sort((a,b)=>area(b)-area(a));
    return {group:g,board:flats[0],candidates};
  }).filter(o=>o.board && o.candidates.length>=4);
  function area(p) {
    const [w,h]=size(p.bounds);
    return w*h;
  }
  const card=boards.find(o=>o.candidates.length>=12 && o.group.offset[2]>0) ?? boards[0];
  if (card) {
    const {board,candidates}=card, [w,h]=size(board.bounds);
    const chips=candidates.filter(p=>{
      const [x,y,z]=size(p.bounds);
      return p.bounds[0][2]>=board.bounds[1][2]-.01 && Math.min(x,y)>Math.min(w,h)*.05 &&
        Math.max(x,y)<.5*w && z>.25 && Math.abs(x-y)<.35*Math.max(x,y);
    });
    const score=p=>area(p)/(1+6*Math.hypot(...sub(center(p.bounds),center(board.bounds)))/w);
    card.chip=chips.sort((a,b)=>score(b)-score(a))[0];
  }
  return {card};
}

// Select the shallowest useful sidelong angle, keeping the projected
// silhouettes of neighbouring drawer stations apart. Keep assembly travel
// fixed. Independent of group names, absolute dimensions and render size.
function separatedAngle(layers,aspect,sign,fov) {
  const byTravel=new Map();
  for (const {g,points} of layers) {
    const y=g.offset[1];
    if (!byTravel.has(y)) byTravel.set(y,[]);
    byTravel.get(y).push(...points.map(p=>add(p,g.offset)));
  }
  if(byTravel.size<2) return 56;
  const rows=[...byTravel].sort(([a],[b])=>a-b).map(([,ps])=>ps);
  const slope=Math.tan(radians(fov)/2)*aspect;
  let best=64, top=-Infinity;
  for(let yaw=42;yaw<=73;yaw++) {
    const axes=optics(yaw*sign,21);
    const {target,distance}=fit(rows.flat(),axes,aspect,fov,.86);
    const spans=rows.map(ps=>ps.map(p=>{
      const v=sub(p,target);
      return sign*dot(v,axes.right)/(2*slope*(distance-dot(v,axes.out)));
    }));
    const gap=Math.min(...spans.slice(1).map((p,i)=>Math.min(...p)-Math.max(...spans[i])));
    if(gap>=.017) return yaw;
    if(gap>top) {best=yaw;top=gap;}
  }
  return best;
}

// C2 uniform cubic B-spline. Smooth first, then spread any missing
// clearance to neighbouring controls, never clamp the interpolated camera.
function cameraRail(samples,periodic=false) {
  const steps=samples.length-1;
  const index=i=>periodic ? (i+steps)%steps : Math.max(0,Math.min(steps,i));
  const rail=samples.map((r,i)=>{
    let target=[0,0,0],distance=0,total=0;
    for(let j=-10;j<=10;j++) {
      const v=samples[index(i+j)], w=1+Math.cos(j*Math.PI/11);
      target=add(target,mul(v.target,w));
      distance+=w*v.distance;total+=w;
    }
    return {target:mul(target,1/total),distance:distance/total};
  });
  const extra=rail.map(()=>0);
  rail.forEach((r,i)=>{
    const margin=samples[i].distance-r.distance+Math.hypot(...sub(r.target,samples[i].target));
    for(let j=-9;j<=9;j++) {
      const k=index(i+j);
      extra[k]=Math.max(extra[k],margin*(.5+.5*Math.cos(j*Math.PI/10)));
    }
  });
  for(const [i,row] of rail.entries()) row.distance+=extra[i];
  return t=>{
    const x=t*steps, i=Math.floor(x), u=x-i;
    const weights=[(1-u)**3,4-6*u*u+3*u**3,1+3*u+3*u*u-3*u**3,u**3];
    let distance=0, target=[0,0,0];
    for (const [j,k] of weights.entries()) {
      const row=rail[index(i+j-1)];
      distance+=k*row.distance/6;
      target=add(target,mul(row.target,k/6));
    }
    return {distance,target};
  };
}

// A closed orbit of the assembled product. Keep the lens, aim and radius
// fixed even when a different corner becomes the widest point in view.
function productArc(layers,aspect,sign) {
  const points=layers.flatMap(l=>l.points), target=center(range(points));
  const shifts=Object.fromEntries(layers.map(({g})=>[g.id,[0,0,0]]));
  const fov=20, slope=Math.tan(radians(fov)/2);
  function direction(t) {
    const a=2*Math.PI*t;
    return optics(sign*30*Math.cos(a),18-7*Math.sin(a));
  }
  let radius=0;
  for(let i=0;i<240;i++) {
    const {out,right,up}=direction(i/240);
    for(const p of points) {
      const v=sub(p,target);
      const across=Math.abs(dot(v,right))/(aspect*.89), above=Math.abs(dot(v,up))/.865;
      radius=Math.max(radius,dot(v,out)+Math.max(across,above)/slope);
    }
  }
  return t=>{
    const axes=direction(t>=1?0:clamp(t));
    return {shot:'arc',detail:false,eye:add(target,mul(axes.out,radius)),target,
      fov,shifts,progress:0,light:1};
  };
}

// Side-on to the longest extraction direction. For a vertical stack stay
// in front. Limit the pitch using the free gap above each lower layer.
function layerView(layers,aspect,sign,fov) {
  const n=layers.length;
  let travel=0, axis=0, pitch=22;
  for(let i=0;i<n;i++) for(let j=0;j<i;j++) {
    const a=layers[i].g, b=layers[j].g;
    const [dx,dy,dz]=sub(a.offset,b.offset);
    const span=Math.hypot(dx,dy);
    if(span>travel) {
      travel=span;
      axis=Math.atan2(dy,dx)*180/Math.PI;
    }
    if(span || !dz) continue;
    const [top,base]=dz>0?[a,b]:[b,a];
    const gap=top.bounds[0][2]+top.offset[2]-base.bounds[1][2]-base.offset[2];
    const envelope=size(range([...top.bounds,...base.bounds]));
    const diagonal=Math.hypot(envelope[0],envelope[1]);
    if(gap>0 && diagonal>0) pitch=Math.min(pitch,Math.atan2(gap,diagonal)*180/Math.PI);
  }
  const side=(axis+270)%180-90;
  const yaw=Math.abs(side)>89.999 ? sign*90 : side;
  const half=Math.abs(yaw)>89.999 ? Math.min(26,90-separatedAngle(layers,aspect,sign,fov)) : 28;
  return {yaw,half,pitch:Math.max(7,pitch)};
}

function explodedOrbit(layers,aspect,sign,drawer,shift) {
  const first=layers[0].g.offset;
  if(!layers.some(({g})=>g.offset.some((v,i)=>v!==first[i])))
    throw Error('Exploded orbit requires distinct group offsets');
  const fov=19, {yaw,half,pitch}=layerView(layers,aspect,sign,fov);
  const facing=yaw<0?-1:yaw>0?1:sign;
  const entry=yaw-facing*half, exit=yaw+facing*half;
  const home=entry-facing*Math.min(28,10+Math.abs(yaw)*.2);
  // Join the two arcs at nonzero angular speed and zero acceleration.
  // A single quintic easing at each end of the sweep would stop the
  // camera just as the last layer settles.
  const speed=facing*Math.min(Math.abs(entry-home)/7,Math.abs(exit-entry)/10);
  const tangent=x=>x*(1-x)**3*(1+3*x);
  // The outbound and return strokes use the same assembly coordinates.
  // Only move the camera during the central, fully exploded, ten seconds.
  function pose(t) {
    const s=24*t, time=Math.min(s,24-s);
    const phase=drawer && time>=4.4 ? 1+.83*clamp((time-4.4)/2.6)
      : clamp((time-.65)/(drawer?3.75:6.35));
    const shifts=Object.fromEntries(layers.map(({g})=>[g.id,shift(g,phase)]));
    const approach=ease(s,0,7), sweep=ease(s,7,17), depart=ease(s,17,24);
    const az=s<7 ? mix(home,entry,approach)-7*speed*tangent(1-s/7)
      : s<17 ? mix(entry,exit,sweep)+10*speed*tangent((s-7)/10)
      : mix(exit,home,depart);
    const el=mix(21,pitch*(.88+.102*Math.sin(Math.PI*sweep)),approach-depart);
    return {axes:optics(az,el),shifts,progress:phase/(drawer?1.83:1)};
  }
  const rail=cameraRail(Array.from({length:601},(_,i)=>{
    const {axes,shifts}=pose(i/600);
    const points=layers.flatMap(({g,points})=>points.map(v=>add(v,shifts[g.id])));
    return fit(points,axes,aspect,fov,.87);
  }),true);
  return clock=>{
    const t=clock>=1?0:clamp(clock);
    const {axes,shifts,progress}=pose(t);
    const {target,distance}=rail(t);
    return {shot:'exploded-orbit',detail:false,eye:add(target,mul(axes.out,distance)),
      target,fov,shifts,progress,light:1};
  };
}

export function plan(scene,preset,aspect) {
  if (!Object.hasOwn(stories,preset) || !Number.isFinite(aspect) || aspect<=0) throw Error('Invalid shot plan');
  const {groups,parts}=scene, {drawer,shift}=mechanism(groups);
  const sign=scene.camera.openYaw<0?-1:1;
  const layers=groups.map(g=>({g,points:corners(g.bounds)}));
  if(preset==='arc') return productArc(layers,aspect,sign);
  if(preset==='exploded-orbit') return explodedOrbit(layers,aspect,sign,drawer,shift);
  const envelope=range(groups.flatMap(g=>g.bounds)), [w,d,h]=size(envelope), home=center(envelope);
  const {card}=focusParts(parts,groups);
  const sliding = drawer && card && card.group.offset[1]<0 && card.group.offset[2]>0;
  const film=preset==='cinematic';
  const maxPhase=drawer ? 1.83 : 1;
  const fov=drawer ? 19 : 22;
  const openAngle=drawer ? separatedAngle(layers,aspect,sign,fov)
      : Math.min(58,Math.max(20,Math.abs(scene.camera.openYaw)*180/Math.PI));
  const spanY=width=>width/Math.min(aspect,16/9);
  const tangent=Math.tan(radians(fov)/2);
  const extent=Math.max(w,d,h);
  const panelHeight=Math.max(spanY(w*1.135),h*1.31);
  function wide(t) {
    const s=t*30;
    // Each physical stroke already eases to rest. Allocate time by stroke
    // length; changing the phase rate at rest does not accelerate the deck.
    const [start,out,lift,close,down,end]=film ? [10.65,14.78,17.98,24.48,26.59,29.77]
        : [2.6,9.6,14.83,18,21.65,27.5];
    let p=clamp((s-start)/(out-start));
    if(drawer && s>=out) p=1+(maxPhase-1)*clamp((s-out)/(lift-out));
    if(s>=close) p=drawer && s<down ? mix(maxPhase,1,(s-close)/(down-close))
      : 1-clamp((s-(drawer?down:close))/(end-(drawer?down:close)));
    const yaw=film ? 24-15*ease(s,0,5.9)+(openAngle-9)*ease(s,8.5,16)
        -(openAngle-24)*ease(s,25.1,29.95)
      : 24+(openAngle-24)*(ease(s,0,12)-ease(s,20,30));
    const pitch=film ? 20-6*ease(s,0,5)+14*ease(s,8.5,14.8)-7*ease(s,15,22)-ease(s,26,30)
      : 20+6*ease(s,0,9)-5*ease(s,9,14)-ease(s,19,30);
    const shifts=Object.fromEntries(groups.map(g=>[g.id,shift(g,p)]));
    const points=layers.flatMap(({g,points})=>points.map(v=>add(v,shifts[g.id])));
    const axes=optics(yaw*sign,pitch);
    const fill=film ? .835+.054*ease(s,0,4.5)-.025*ease(s,6,13)-.029*ease(s,26.2,30) : .84;
    const framed=fit(points,axes,aspect,fov,fill);
    const light=film ? .34+.66*ease(s,0,2.4)-.66*ease(s,28.7,30) : 1;
    return {...framed,light,shifts,axes,points,progress:p/maxPhase};
  }
  const rail=cameraRail(Array.from({length:601},(_,i)=>wide(i/600)));
  return clock=>{
    const t=clock>=1?0:clamp(clock), s=t*30;
    const {shifts,axes,progress,points,light}=wide(t);
    const {target,distance}=rail(t);
    const wideCamera={shot:progress>0?'assembly':'hero',detail:false,
      eye:add(target,mul(axes.out,distance)),target,fov};
    function close(shot,az,el,point,height,depth,parallel=false) {
      const out=optics(az,el).out;
      const nearest=Math.max(...points.map(v=>dot(sub(v,point),out)));
      const r=Math.max(nearest+extent*.75,depth,height*.6);
      return {shot,detail:true,target:point,eye:add(point,mul(out,r)),
        fov:2*Math.atan(height/(2*r))*180/Math.PI,...(parallel?{orthoHeight:height}:{})};
    }

    // Interpolate a bounded camera and its projection separately. Ramp the
    // depth term of homogeneous W to zero instead of sending the eye to infinity.
    function glide(shot,from,to,u) {
      if(u<=0) return from;
      if(u>=1) return to;
      const polar=c=>{
        const [x,y,z]=sub(c.eye,c.target), r=Math.hypot(x,y,z);
        return {az:Math.atan2(x,-y),el:Math.atan2(z,Math.hypot(x,y)),
          r,field:r*Math.tan(radians(c.fov/2))};
      };
      const a=polar(from), b=polar(to);
      const yaw=b.az-a.az;
      const az=a.az+Math.atan2(Math.sin(yaw),Math.cos(yaw))*u;
      const el=mix(a.el,b.el,u);
      const point=from.target.map((v,i)=>mix(v,to.target[i],u));
      const out=optics(az*180/Math.PI,el*180/Math.PI).out;
      const field=Math.exp(mix(Math.log(a.field),Math.log(b.field),u));
      const r=Math.max(...points.map(v=>dot(sub(v,point),out)+.55*extent),
        Math.exp(mix(Math.log(a.r),Math.log(b.r),u)));
      return {shot,detail:true,target:point,eye:add(point,mul(out,r)),
        fov:2*Math.atan(field/r)*180/Math.PI,...(to.orthoHeight?{perspectiveWeight:1-u}:{})};
    }
    function panel(flip) {
      return close(flip?'rear':'ports',flip?180:0,0,home,panelHeight,Math.max(2*extent,panelHeight/(2*tangent)),true);
    }
    function exterior() {
      if(s<=1.85) return wideCamera;
      if(s>=6.85) return panel(false);
      // A single moving aim sweeps across the fins. At closest approach
      // the head keeps moving even as the direction of travel reverses.
      const az=sign*(14-10*ease(s,1.6,6.2));
      const pt=add(home,[sign*w*(.045-.09*ease(s,2,6)),-.16*d,.27*h]);
      const height=Math.max(spanY(.94*w),h*1.22);
      const top=close('surface',az,23,pt,height,height/(2*tangent));
      return s<4.2 ? glide('surface',wideCamera,top,ease(s,1.85,4.2))
        : glide('surface',top,panel(false),ease(s,4.2,6.85));
    }
    function internals() {
      if(!sliding || s<=12.15) return wideCamera;
      const c=add(center(card.board.bounds),shifts[card.group.id]);
      const [width,depth]=size(card.board.bounds);
      const chip=card.chip ? add(center(card.chip.bounds),shifts[card.group.id]) : c;
      const focus=add(chip,[0,depth*.04,width*.012]);
      const u=ease(s,12.85,18.05);
      const guide=add(c,[0,0,mix(-.1,.14,u)*h]);
      const detail=close('drawer',sign*(49-38*u),27+13*u,guide,
        spanY(w*(1.36-.55*u)),Math.max(2.65*extent,spanY(w)*2));
      if(s<15.35) return glide('drawer',wideCamera,detail,ease(s,12.15,15.35));
      const pan=ease(s,20.55,23.43);
      const end=add(c,[width*.207,depth*.088,0]);
      const point=focus.map((v,i)=>mix(v,end[i],pan));
      const magnification=.65-.04*ease(s,18.45,20.15)-.075*pan;
      const board=close(s<=20.55?'core':'board',0,46-12*pan,point,
        spanY(width*magnification),2.65*extent,true);
      return glide('drawer',detail,board,ease(s,15.40,19.32));
    }

    function camera() {
      if(!film) return wideCamera;
      const edits=[[8.35,.43,()=>panel(true)],[10.25,.45,internals]];
      if(sliding) edits.push([23.95,.50,()=>wideCamera]);
      let view=exterior;
      for(const [at,half,next] of edits) {
        if(s<=at-half) break;
        if(s<at+half) {
          const u=(s-at+half)/(2*half);
          const t=u*u*(3-2*u);
          if(t<=0) return view();
          if(t>=1) return next();
          const [primary,secondary]=t<=.5?[view,next]:[next,view];
          return {...primary(),dissolve:{...secondary(),weight:Math.min(t,1-t)}};
        }
        view=next;
      }
      return view();
    }
    return {...camera(),shifts,light,progress};
  };
}

// Keep the browser planner free of bundled Node built-ins.
async function cli() {
  const builtin = name=>import('node:'+name);
  const {readFileSync,writeFileSync}=await builtin('fs');
  const {parseArgs}=await builtin('util');
  const keys=['input','out','width','height','seconds','fps','preset'];
  const {values:v}=parseArgs({options:Object.fromEntries(keys.map(k=>[k,{type:'string'}]))});
  const {input,out,preset='cinematic'}=v;
  const width=Number(v.width??1920),height=Number(v.height??1080);
  const fps=Number(v.fps??30),seconds=Number(v.seconds??stories[preset]?.seconds),count=fps*seconds;
  if (!input || !out?.endsWith('.json') || ![width,height,fps,seconds].every(n=>Number.isInteger(n)&&n>0)
      || count<2 || count>432000) throw Error('Invalid plan arguments');
  const sample=plan(JSON.parse(readFileSync(input,'utf8')),preset,width/height);
  const frames=Array.from({length:count},(_,i)=>sample(i/(count-1)));
  writeFileSync(out,JSON.stringify({width,height,fps,seconds,preset,frames})+'\n',{flag:'wx'});
}

if (typeof window==='undefined' && typeof process!=='undefined' &&
    /(?:^|[\\/])story[.]mjs$/.test(process.argv[1]??'')) cli();
