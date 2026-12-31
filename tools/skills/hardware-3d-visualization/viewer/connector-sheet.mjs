/** Compose an offline PNG proof sheet from part renders with verified provenance. */
import {createHash} from 'node:crypto';
import {execFileSync} from 'node:child_process';
import {readFileSync, mkdirSync, mkdtempSync, rmSync, writeFileSync} from 'node:fs';
import {local} from './workspace.mjs';
import {tmpdir} from 'node:os';
import {join, dirname, resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {parseArgs} from 'node:util';

const {values:{input,out,family,front},positionals:ids} = parseArgs({
  options:{input:{type:'string'},out:{type:'string'},family:{type:'string'},front:{type:'boolean'}},
  allowPositionals:true,
});
if (!input || !out?.endsWith('.png') || (family && ids.length)) {
  throw Error('Use --input parts --out overview.png [--front] [--family NAME | MPN ...]');
}
const getJSON = path => JSON.parse(readFileSync(path,'utf8'));
const hash = data => createHash('sha256').update(data).digest('hex');
const index = getJSON(new URL('../assets/connector-index/p0.json', import.meta.url)).models;
const rows = ids.length ? ids.map(id => index.find(r => r.mpn === id)) :
  index.filter(r => !family || r.family === family)
    .sort((a,b) => b.mount.localeCompare(a.mount) || a.ports-b.ports || a.mpn.localeCompare(b.mpn));
if (!rows.length || rows.length > 16 || new Set(rows).size !== rows.length || rows.some(r => !r)) {
  throw Error('Select 1–16 different indexed connectors per sheet');
}
const library = fileURLToPath(new URL('../scripts/connector_library.py',import.meta.url));
// Use exactly the records verified by the library, including its legacy cache lookup.
const models = execFileSync('python3',['-B',library,'check',...rows.map(r=>r.mpn)],
  {encoding:'utf8',stdio:['ignore','pipe','inherit']}).trim().split(/\r?\n/).map(line => JSON.parse(line));
if (models.length !== rows.length) throw Error('Missing connector verification records');
const data=rows.map((r,i)=>{
  if (!/^[A-Za-z0-9][A-Za-z0-9._-]+$/.test(r.mpn)) throw Error('Invalid MPN');
  const name = join(input,r.mpn+(front?'-front':''));
  const meta = getJSON(name+'.json'), png = readFileSync(name+'.png');
  if (r.sha256 !== meta.stepSha256 || r.mpn !== meta.mpn || hash(png) !== meta.pngSha256 ||
      String(meta.rotation) !== String(r.viewRotation) || String(meta.yawPitch) !== (front?'0,0':'31,19')) {
    throw Error('Re-render '+r.mpn+' before composing the sheet');
  }
  const model = models[i];
  if (model.mpn!==r.mpn || model.meshSha256!==meta.meshSha256 || model.stepSha256!==r.sha256) {
    throw Error('Stale mesh for '+r.mpn);
  }
  const side = r.mount==='cable'?'线端':'板端';
  const style = r.configuration==='right angle'?'弯式':'直式';
  const coding = r.code==='-' ? '键码待核' : r.code+' 码';
  const note = (model.faceColours.default===model.faces)?'   ·   中性灰':'';
  return {image:'data:image/png;base64,'+png.toString('base64'), title:r.mpn,
    name:family?(r.manufacturer==='TE'?'TE Connectivity':r.manufacturer):r.family,
    specs:side+'   /   '+style+'   /   '+r.ports+' 口   /   '+coding+note};
});
const {chromium} = local('playwright-core');
const options = process.env.CHROME_PATH ? {executablePath:resolve(process.env.CHROME_PATH)} : {channel:'chrome'};
const original = process.cwd();
const tmp = mkdtempSync(join(tmpdir(),'hardware-sheet-'));
let browser;
try {
  const cwd = join(tmp,'run','work'), env = {...process.env};
  mkdirSync(cwd,{recursive:true});
  for (const key of ['HOME','USERPROFILE','XDG_CACHE_HOME','XDG_CONFIG_HOME','XDG_DATA_HOME','TMPDIR']) {
    env[key] = join(cwd,key.toLowerCase());
    mkdirSync(env[key]);
  }
  // Playwright inherits the launching process's cwd. Keep all relative caches in tmp.
  process.chdir(cwd);
  try {
    browser = await chromium.launch({...options,env,headless:true});
  } finally {
    process.chdir(original);
  }
  const columns = data.length<=2 ? data.length : (data.length===8 || data.length>=10 ? 4 : 3);
  const width = columns*(columns===4?507:592)+96;
  const page = await browser.newPage({viewport:{width,height:480},offline:true,serviceWorkers:'block'});
  await page.setContent(`<!DOCTYPE html><html lang="zh-CN"><meta charset="utf-8">
  <style>
    *{box-sizing:border-box} body{background:#fff;color:#132334;font-family:Arial,'Noto Sans CJK SC',sans-serif;margin:0;padding:42px 56px 35px}
    header{display:flex;align-items:end;justify-content:space-between;margin:0 0 30px;gap:18px}
    small{font-size:17px;font-weight:700;letter-spacing:3px;color:#006b70;display:block;margin-bottom:12px}
    h1{margin:0;font-size:46px;line-height:1.24;letter-spacing:-.7px}
    aside{font-weight:500;line-height:1.55;text-align:right;color:#4d6271;font-size:20px}
    main{display:grid;grid-template-columns:repeat(${columns},minmax(0,1fr));gap:29px 16px}
    img{width:100%;height:auto;display:block} section{min-width:0}
    b{font-size:26px;font-variant-numeric:tabular-nums;letter-spacing:.3px}
    em{font: bold 20px Arial,sans-serif;color:#006e70;white-space:nowrap}
    div.row{display:flex;align-items:baseline;justify-content:space-between;gap:5px;margin:16px 2px 6px}
    p{font-size:18px;margin:0 2px;color:#4d6271;white-space:pre-wrap}
    footer{margin-top:31px;border-top:1px solid #c9d2d6;padding-top:18px;font-size:18px;color:#4d6271;line-height:1.5}
  </style><header><div><small>P0　 /　 CONNECTOR LIBRARY</small><h1></h1></div><aside></aside></header>
  <main></main><footer>仅供本地评审。原厂简化模型按各自画面缩放，颜色仅供参考。</footer>
  <template><section><img><div class="row"><b></b><em></em></div><p></p></section></template></html>`);
  await page.evaluate(async({data,title,sub})=>{
    const q=s=>document.querySelector(s);
    q('h1').textContent=title;
    q('aside').textContent=sub;
    for (const item of data) {
      const part=q('template').content.cloneNode(true);
      part.querySelector('img').src=item.image;
      for (const [tag,key] of [['b','title'],['em','name'],['p','specs']]) part.querySelector(tag).textContent=item[key];
      q('main').append(part);
    }
    await Promise.all([...document.images].map(x=>x.decode()));
    await document.fonts.ready;
    for (const node of document.querySelectorAll('section,.row,p')) {
      if (node.scrollWidth>node.clientWidth+1) throw Error('Check caption for '+node.textContent);
    }
  },{data,title:family || '车载连接器',sub:(front?'插合面正视图':'插合面斜视图')+'　/　'+data.length+' 款'});
  const stage = join(tmp,'proof');
  mkdirSync(stage);
  // Scan visible labels before they disappear into pixels, as well as the final PNG metadata.
  const labels = await page.locator('body').innerText();
  writeFileSync(join(stage,'labels.json'),JSON.stringify({labels,distribution:'local-only'}));
  const png = await page.screenshot({path:join(stage,'sheet.png'),fullPage:true});
  const checker = fileURLToPath(new URL('../scripts/review_output.py',import.meta.url));
  execFileSync('python3',['-B',checker,'check-sheet',stage],{stdio:['ignore','ignore','inherit']});
  mkdirSync(dirname(out),{recursive:true});
  writeFileSync(out,png,{flag:'wx'});
} finally {
  try { await browser?.close(); }
  finally { rmSync(tmp,{force:true,recursive:true}); }
}
