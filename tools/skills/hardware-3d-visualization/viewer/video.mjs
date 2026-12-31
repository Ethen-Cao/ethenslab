import {duration, pose, probes} from './motion.mjs';
import {encode} from './encode.mjs';
import {requireDepth} from './depth.mjs';
import {mkdirSync, writeFileSync} from 'node:fs';
import {local} from './workspace.mjs';
import {dirname, join} from 'node:path';
import {pathToFileURL} from 'node:url';
import {parseArgs} from 'node:util';

const flags = ['input','out','width','height','fps','seconds','progress','projection','probe','quality','cache'];
const {values} = parseArgs({options:{
  ...Object.fromEntries(flags.map(key=>[key,{type:'string'}])),
  resume:{type:'boolean'},gpu:{type:'boolean'},
}});
const {input,out,projection,quality='standard',probe,cache,resume=false,gpu=false} = values;
const still = out?.endsWith('.png'), premium = quality==='premium';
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
const fps=option('fps',premium?60:30,1,120,true),seconds=option('seconds',duration,.1,3600);
const progress=option('progress',0,0,1),count=Math.round(fps*seconds);
if (!still && (width%2 || height%2 || count<2 || values.progress!=null || projection)) {
  throw Error('Use even dimensions and at least two frames. Only PNG accepts --progress and --projection.');
}

function validate(stats,t) {
  requireDepth(stats.depth);
  const {near,far,bounds:[l,u,r,b],labelBoxes=[]} = stats;
  const fail = why=>{throw Error(why+' at '+(t*seconds).toFixed(3)+'s')};
  if (!(near>=far*1.01 && far>0)) fail('Invalid perspective');
  if (!(l>=0 && u>=0 && r<=width && b<=height && r>l && b>u)) fail('Cropped assembly');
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
    const shots=premium ? [{...pose(t-offset),sample:0},{...pose(t+offset),sample:1}] : [p];
    const stats=await page.evaluate(poses=>{
      for (const shot of poses) window.renderAssembly(shot,shot===poses.at(-1));
      return window.assemblyStats;
    },shots);
    check();
    validate(stats,t);
    return {stats,png:await screenshot()};
  };
  if (probe) {
    mkdirSync(probe,{recursive:true});
    const frames=[];
    for (const [name,s] of probes) {
      const {stats,png}=await frame(s/duration);
      writeFileSync(join(probe,name+'.png'),png,{flag:'wx'});
      frames.push({name,time:s/duration*seconds,...stats});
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
    await encode({input,out,width,height,fps,seconds,count,quality,cache,resume,device,chrome:browser.version()},async i=>{
      const t=i/(count-1);
      // A cache hit may skip the entire transition into the reading hold.
      // Only memoize a settled shot, never the last frame of a moving part.
      if (t*duration<13.42 || t*duration>15.65) return (await frame(t)).png;
      return holdPixels ??= (await frame(t)).png;
    });
  }
  console.log(out??probe);
} finally { await browser.close(); }
