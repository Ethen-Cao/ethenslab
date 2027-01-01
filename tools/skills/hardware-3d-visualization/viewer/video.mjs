import {duration, pose, probes} from './motion.mjs';
import {encode} from './encode.mjs';
import {requireDepth} from './depth.mjs';
import {mkdirSync, readFileSync, writeFileSync} from 'node:fs';
import {plan, stories} from './story.mjs';
import {createHash} from 'node:crypto';
import {local} from './workspace.mjs';
import {dirname, join} from 'node:path';
import {pathToFileURL} from 'node:url';
import {parseArgs} from 'node:util';

const flags = ['input','out','width','height','fps','seconds','progress','projection','probe','quality','cache','preset'];
const {values} = parseArgs({options:{
  ...Object.fromEntries(flags.map(key=>[key,{type:'string'}])),
  resume:{type:'boolean'},gpu:{type:'boolean'},
}});
const {input,out,projection,quality='standard',probe,cache,resume=false,gpu=false} = values;
const still = out?.endsWith('.png'), premium = quality==='premium';
const preset = values.preset ?? 'orbit360';
if (preset!=='orbit360' && (still || !Object.hasOwn(stories,preset))) throw Error('Invalid movie preset');
const story = stories[preset];
if (!input?.endsWith('.html') || (probe ? out : !still && !out?.endsWith('.mp4')) ||
    !['standard','premium'].includes(quality) || (resume && !cache) || ((probe || still) && cache)) {
  throw Error('Usage: node viewer/video.mjs --input viewer.html (--out movie.mp4|still.png | --probe DIR) '+
    '[--quality standard|premium --gpu --cache DIR --resume --width W --height H --seconds S --fps N]');
}
if (projection && !projection.endsWith('.json')) throw Error('Use a JSON file for --projection');
function option(name, fallback, min, max, integer = false) {
  const n = Number(values[name] ?? fallback);
  if (!Number.isFinite(n) || n < min || n > max || (integer && !Number.isInteger(n))) {
    throw Error('Invalid --' + name);
  }
  return n;
}
const width=option('width',still?1280:premium?3840:1920,240,8192,true);
const height=option('height',still?720:premium?2160:1080,240,8192,true);
const fps=option('fps',premium?60:30,1,120,true),seconds=option('seconds',story?.seconds??duration,.1,3600);
const sceneData=story && readFileSync(join(dirname(input),'scene.json'),'utf8');
const sceneHash=story && createHash('sha256').update(sceneData).digest('hex');
const take=story && plan(JSON.parse(sceneData),preset,width/height);
const progress=option('progress',0,0,1),count=Math.round(fps*seconds);
if (!still && (width%2 || height%2 || count<2 || values.progress!=null || projection)) {
  throw Error('Use even dimensions and at least two frames. Only PNG accepts --progress and --projection.');
}

function validate(stats,t) {
  requireDepth(stats.depth);
  const {near,far,bounds:[l,u,r,b],labelBoxes=[]} = stats;
  const fail = why=>{throw Error(why+' at '+(t*seconds).toFixed(3)+'s')};
  if (['core','board','ports','rear'].includes(stats.shot)) {
    const scale=height/stats.orthoHeight; // pixels per millimetre
    if (!(stats.detail && scale>0 && Math.abs(near-scale)<1e-5 && Math.abs(far-scale)<1e-5 &&
        stats.columnDriftPx<.01 && stats.rowDriftPx<.01)) fail('Invalid board projection');
    if (['ports','rear'].includes(stats.shot) && (Math.abs(stats.el)>1e-7 ||
        Math.cos(stats.az)*(stats.shot==='rear'?-1:1)<.999999)) fail('Oblique panel');
  } else if(stats.perspectiveWeight!==undefined) {
    const k=stats.perspectiveWeight, d=stats.distance*1000;
    const expected=(k*stats.depth.farthestMm+(1-k)*d)/(k*stats.depth.closestMm+(1-k)*d);
    if (!(k>=0 && k<=1 && near>=far-1e-6 && far>0 && Math.abs(near/far-expected)<1e-5))
      fail('Discontinuous perspective transition');
  } else if (!(near>=far*1.01 && far>0)) fail('Invalid perspective');
  if (stats.detail) {
    if (!(l<width/2 && r>width/2 && u<height/2 && b>height/2)) fail('Missed detail');
  } else if (!(l>=0 && u>=0 && r<=width && b<=height && r>l && b>u)) fail('Cropped assembly');
  for (let i=0;i<labelBoxes.length;i++) {
    const {x,y,w,h}=labelBoxes[i];
    if (x<0 || y<0 || x+w>width || y+h>height) fail('Label outside frame');
    if (labelBoxes.slice(0,i).some(q=>q.x<x+w && x<q.x+q.w && q.y<y+h && y<q.y+q.h)) fail('Label collision');
  }
}

const {chromium}=local('playwright-core');
const browser=await chromium.launch({
  ...(process.env.CHROME_PATH?{executablePath:process.env.CHROME_PATH}:{channel:'chrome'}),
  headless:true,args:gpu?['--enable-gpu','--use-angle=gl']:['--use-angle=swiftshader','--enable-unsafe-swiftshader'],
});
try {
  const page=await browser.newPage({viewport:{width,height},offline:true,serviceWorkers:'block'});
  let failure;
  const check=()=>{if(failure) throw failure};
  page.on('pageerror',e=>{failure??=e});
  page.on('console',e=>{
    if(e.type()==='error' && /THREE\.WebGLProgram|shader error/i.test(e.text())) failure??=Error('WebGL shader error');
  });
  await page.goto(pathToFileURL(input).href+'?capture=1');
  await page.waitForFunction(()=>window.assemblyReady||window.assemblyError,null,{timeout:90000});
  const error=await page.evaluate(()=>window.assemblyError);
  if(error) throw Error(error);
  check();
  const cdp=await page.context().newCDPSession(page);
  const device=await page.evaluate(()=>{
    const gl=document.querySelector('canvas').getContext('webgl2');
    const ext=gl.getExtension('WEBGL_debug_renderer_info');
    return {renderer:gl.getParameter(ext?.UNMASKED_RENDERER_WEBGL??gl.RENDERER),
      samples:gl.getParameter(gl.SAMPLES),bits:gl.getParameter(gl.DEPTH_BITS)};
  });
  console.error('WebGL:',device.renderer,'MSAA',device.samples,'depth bits',device.bits);
  const screenshot=async()=>{
    const {data}=await cdp.send('Page.captureScreenshot',{format:'png',optimizeForSpeed:true});
    check();
    return Buffer.from(data,'base64');
  };
  const frame=async t=>{
    const p=pose(t);
    // Sub-frame exposure is limited to fast sweeps. Keep text, rear and
    // the reading hold crisp. The two spatial samples each retain MSAA.
    const dt=.043/(count-1);
    const span=Math.abs(pose(t+dt).yaw-pose(t-dt).yaw);
    const offset=dt*Math.min(1,span*count/.8);
    let views=[premium ? [{...pose(t-offset),sample:0},{...pose(t+offset),sample:1}] : [p]];
    if (take) {
      const current=take(t);
      const shutter=(t>0 && t<1 ? .036 : 0)/(count-1);
      const clocks=premium ? [Math.max(0,t-shutter),Math.min(1,t+shutter)] : [t];
      // Keep the two cameras at the same physical time and the same blend
      // weight. At the midpoint the dominant and secondary views exchange.
      const samples=clocks.map(clock=>{
        const frame=take(clock);
        return frame.shot===current.shot && !!frame.dissolve===!!current.dissolve
          ? {frame,clock} : {frame:current,clock:t};
      });
      function view(secondary) {
        return samples.map(({frame,clock},i)=>{
          const {dissolve,...primary}=frame;
          const story=secondary ? {...dissolve,shifts:frame.shifts,progress:frame.progress,light:frame.light} : primary;
          if (current.dissolve) story.blend=secondary?'store':current.dissolve.weight;
          return {clock,story,progress:story.progress,labelAlpha:0,sample:premium?i:undefined};
        });
      }
      views=current.dissolve ? [view(true),view(false)] : [view(false)];
    }
    const results=await page.evaluate(views=>views.map(poses=>{
      for (const shot of poses) window.renderAssembly(shot,shot===poses.at(-1));
      return window.assemblyStats;
    }),views);
    check();
    for (const result of results) validate(result,t);
    const stats=results.at(-1);
    if (results.length===2) stats.dissolve={weight:views[1][0].story.blend,other:results[0]};
    return {stats,png:await screenshot()};
  };
  if (probe) {
    mkdirSync(probe,{recursive:true});
    const frames=[];
    for (const [name,s] of story?.probes ?? probes) {
      const time=s/(story?.seconds??duration);
      const {stats,png}=await frame(time);
      writeFileSync(join(probe,name+'.png'),png,{flag:'wx'});
      frames.push({name,time:time*seconds,...stats});
    }
    writeFileSync(join(probe,'motion.json'),JSON.stringify({width,height,quality,fps,seconds,frames},null,2)+'\n',{flag:'wx'});
  } else if(still) {
    mkdirSync(dirname(out),{recursive:true});
    const points=await page.evaluate(progress=>window.renderAssembly({progress},true),progress);
    writeFileSync(out,await screenshot());
    if(projection) {
      mkdirSync(dirname(projection),{recursive:true});
      writeFileSync(projection,JSON.stringify(points,null,2)+'\n');
    }
  } else {
    mkdirSync(dirname(out),{recursive:true});
    let holdPixels;
    await encode({input,out,width,height,fps,seconds,count,quality,preset,sceneHash,cache,resume,device,chrome:browser.version()},async i=>{
      const t=i/(count-1);
      // A cache hit may skip the entire transition into the reading hold.
      // Only memoize a settled shot, never the last frame of a moving part.
      if (take || t*duration<13.42 || t*duration>15.65) return (await frame(t)).png;
      return holdPixels ??= (await frame(t)).png;
    });
  }
  console.log(out??probe);
} finally { await browser.close(); }
