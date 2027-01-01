/** Offline WebGL regression. Run node viewer/check-ink.mjs [--gpu] [--uhd]. */
import assert from 'node:assert/strict';
import {fileURLToPath} from 'node:url';
import {parseArgs} from 'node:util';
import {local, webModules} from './workspace.mjs';

const {values:{gpu, uhd}} = parseArgs({options:{gpu:{type:'boolean'}, uhd:{type:'boolean'}}});
const {chromium} = local('playwright-core');
const {outputFiles} = await local('esbuild').build({
  bundle:true, write:false, nodePaths:[webModules],
  stdin:{resolveDir:fileURLToPath(new URL('.', import.meta.url)), contents:`
    import * as THREE from 'three';
    import {GLTFExporter} from 'three/addons/exporters/GLTFExporter.js';
    import {mergeGeometries} from 'three/addons/utils/BufferGeometryUtils.js';
    import {loadAssembly} from './model.js';
    import {pose, duration} from './motion.mjs';
    window.checkInk = () => (${measure.toString()})(THREE, GLTFExporter, mergeGeometries, loadAssembly, pose, duration);
  `},
});

async function measure(THREE, GLTFExporter, mergeGeometries, loadAssembly, pose, duration) {
  // A 280 mm enclosure, with 0.35 mm strokes printed 8 µm above its face.
  const housing = new THREE.Group(), strokes = [];
  for (let x = -120; x <= 120; x += 10) {
    for (const [dx,dy,w,h] of [[0,0,.35,5], [3,0,.35,5], [1.5,0,2.65,.35], [6,0,.35,5]]) {
      strokes.push(new THREE.PlaneGeometry(w/1000,h/1000).translate((x+dx)/1000,dy/1000,.090008));
    }
  }
  // One multi-material part. Drawing the ink first exposes equal-depth ties.
  const part = new THREE.Group();
  part.add(
    new THREE.Mesh(mergeGeometries(strokes), new THREE.MeshStandardMaterial({name:'ink',color:0xffffff})),
    new THREE.Mesh(new THREE.BoxGeometry(.28,.08,.18),new THREE.MeshStandardMaterial({name:'face',color:0x202734})),
  );
  part.name = 'panel';
  housing.add(part);
  const bytes = await new GLTFExporter().parseAsync(housing,{binary:true});
  const canvas = document.body.appendChild(document.createElement('canvas'));
  canvas.style.cssText = 'width:100vw;height:100vh';
  const {draw} = await loadAssembly(canvas, {
    glb:btoa(String.fromCharCode(...new Uint8Array(bytes))),
    camera:{yaw:0,pitch:.37,openYaw:.7,openPitch:.4,fov:19}, contacts:[],
    parts:[{id:'panel',node:1}],
    groups:[{id:'unit',node:0,bounds:[[-140,-90.008,-40],[140,90,40]],interval:[0,1],offset:[0,0,0]}],
  });
  const gl = canvas.getContext('webgl2');
  const ext = gl.getExtension('WEBGL_debug_renderer_info');
  const samples = gl.getParameter(gl.SAMPLES), bits = gl.getParameter(gl.DEPTH_BITS);
  const renderer = gl.getParameter(ext?.UNMASKED_RENDERER_WEBGL ?? gl.RENDERER);
  // The hook exists only on this isolated test page. Change depth mapping,
  // never the projected size, PBR shading, exposure, or subpixel positions.
  const distances = [];
  let mode, sample, minLevels = Infinity;
  THREE.Scene.prototype.onBeforeRender = (_,scene,camera) => {
    if (mode === 'actual') return;
    scene.traverse(mesh => {
      if (mesh.material?.name === 'ink') mesh.visible = mode !== 'blank';
    });
    const legacy = mode === 'legacy';
    camera.near = legacy ? distances[sample] / 500 : .25;
    camera.far = legacy ? distances[sample] * 10 : 2;
    camera.updateProjectionMatrix();
  };
  function capture(shots, control) {
    mode = control;
    for (const shot of shots) {
      sample = shot.sample ?? 0;
      draw(shot, mode === 'actual', false);
      if (mode === 'actual') {
        const {distance,depth} = window.assemblyStats;
        if (!(depth.safe && depth.bits === bits && Math.abs(depth.gapUm-8) < .01 && depth.levels >= 4 &&
            depth.closestMm > 250 && depth.farthestMm < 2000)) {
          throw Error('Incorrect panel depth report: ' + JSON.stringify(depth));
        }
        distances[sample] = distance;
        minLevels = Math.min(minLevels, depth.levels);
      }
    }
    const {width, height} = canvas;
    const pixels = new Uint8Array(width * height * 4);
    gl.readPixels(0,0,width,height,gl.RGBA,gl.UNSIGNED_BYTE,pixels);
    if (gl.isContextLost() || gl.getError() !== gl.NO_ERROR) throw Error('WebGL readback failed');
    return pixels;
  }
  const manual = {progress:0,yaw:Math.PI/36,pitch:0,zoom:1};
  const frames = 60 * duration, dt = .043 / (frames-1);
  const cases = [{frame:'manual',yaw:manual.yaw,shots:[manual]}];
  // Two samples per frame with the premium recording shutter and real rail.
  for (const frame of [64,65,66,67,68]) {
    const t = frame / (frames-1);
    const offset = dt * Math.min(1, Math.abs(pose(t+dt).yaw-pose(t-dt).yaw) * frames / .8);
    const shots = [{...pose(t-offset),sample:0},{...pose(t+offset),sample:1}];
    cases.push({frame,yaw:pose(t).yaw,shots});
  }
  const results = [];
  for (const {frame,yaw,shots} of cases) {
    const actual = capture(shots,'actual'), reference = capture(shots,'reference');
    const blank = capture(shots,'blank'), legacy = capture(shots,'legacy');
    // Use only bright-on-dark stroke pixels, normalizing for coverage as
    // perspective and subpixel sampling change between adjacent frames.
    let inkSignal = 0, error = 0, legacyError = 0;
    for (let i = 0; i < blank.length; i += 4) {
      const contrast = reference[i] - blank[i];
      if (contrast < 10) continue;
      inkSignal += contrast;
      error += Math.abs(reference[i] - actual[i]);
      legacyError += Math.abs(reference[i] - legacy[i]);
    }
    results.push({frame,yaw:yaw*180/Math.PI,inkSignal,error:error/inkSignal,legacyError:legacyError/inkSignal});
  }
  // A 50/50 transition has the same image regardless of which camera is
  // dominant. This also catches a stale framebuffer on the second filter pass.
  mode='actual';
  const base={target:[0,0,0],shifts:{unit:[0,0,0]},light:1,detail:true,fov:21};
  const front={...base,shot:'ports',eye:[0,-585,55]};
  const chip={...base,shot:'core',eye:[0,-440,440],orthoHeight:116};
  function view(camera,blend,premium) {
    for (const sample of premium?[0,1]:[undefined]) {
      draw({progress:0,zoom:1,clock:.5,sample,story:{...camera,blend}},true,false);
    }
    const {near,far,rowDriftPx,columnDriftPx}=window.assemblyStats;
    if (camera.orthoHeight) {
      const scale=canvas.height/camera.orthoHeight;
      if (!(Math.abs(near-scale)<1e-5 && Math.abs(far-scale)<1e-5 &&
            columnDriftPx<.01 && rowDriftPx<.01)) throw Error('Tilted chip array');
    } else if (!(near>far*1.01)) throw Error('Did not restore perspective');
  }
  function grid() {
    const pixels = new Uint8Array(canvas.width*canvas.height*4);
    gl.readPixels(0,0,canvas.width,canvas.height,gl.RGBA,gl.UNSIGNED_BYTE,pixels);
    if (gl.isContextLost() || gl.getError()!==gl.NO_ERROR) throw Error('Transition readback failed');
    const row=[];
    for(let i=0;i<pixels.length;i+=4*67) row.push(pixels[i]);
    return row;
  }
  const mae=(a,b)=>a.reduce((sum,x,i)=>sum+Math.abs(x-b[i]),0)/a.length;
  const transitions=[false,true].map(premium=>{
    view(front,undefined,premium);
    const a=grid();
    view(chip,undefined,premium);
    const b=grid();
    view(front,'store',premium);
    view(chip,.5,premium);
    const ab=grid();
    view(chip,'store',premium);
    view(front,.5,premium);
    const ba=grid();
    return {premium,contrast:mae(a,b),symmetry:mae(ab,ba),mixError:mae(ab,a.map((x,i)=>(x+b[i])/2))};
  });
  return {renderer,samples,bits,minLevels,results,transitions};
}

const browser = await chromium.launch({
  ...(process.env.CHROME_PATH ? {executablePath:process.env.CHROME_PATH} : {channel:'chrome'}),
  headless:true,args:gpu ? ['--enable-gpu','--use-angle=gl'] : ['--use-angle=swiftshader','--enable-unsafe-swiftshader'],
});
try {
  const viewport = uhd ? {width:3840,height:2160} : {width:1280,height:720};
  const page = await browser.newPage({viewport,offline:true,serviceWorkers:'block'});
  await page.addScriptTag({content:outputFiles[0].text});
  const report = await page.evaluate(() => window.checkInk());
  console.log(JSON.stringify({...viewport,...report},null,2));
  for (const row of report.results) {
    assert(row.inkSignal > 10000, 'Missing reference ink at frame ' + row.frame);
    assert(row.error < .01, 'Lost panel strokes at frame ' + row.frame);
  }
  for (const row of report.transitions) {
    assert(row.contrast>5 && row.symmetry<.5 && row.mixError<.2*row.contrast,
      'Invalid dissolve: '+JSON.stringify(row));
  }
  assert(report.results.some(r => r.legacyError > .05), 'Legacy depth range failed to exercise the regression');
} finally {
  await browser.close();
}
