import {pose} from './motion.mjs';
import {spawn} from 'node:child_process';
import {mkdirSync, writeFileSync, renameSync, mkdtempSync, rmSync} from 'node:fs';
import {createRequire} from 'node:module';
import {dirname, join} from 'node:path';
import {pipeline} from 'node:stream/promises';
import {pathToFileURL} from 'node:url';
import {parseArgs} from 'node:util';

const flags = ['input', 'out', 'width', 'height', 'fps', 'seconds', 'progress', 'projection'];
const {values} = parseArgs({options: Object.fromEntries(flags.map(key => [key, {type:'string'}]))});
const {input, out, projection} = values;
const still = out?.endsWith('.png');
if (!input?.endsWith('.html') || !still && !out?.endsWith('.mp4')) {
  throw Error('Usage: node viewer/video.mjs --input view.html --out movie.mp4|still.png ' +
    '[--width 1280 --height 720] [--fps 24 --seconds 8 | --progress 0 --projection points.json]');
}
if (projection && !projection.endsWith('.json')) throw Error('Use a JSON file for --projection');
function option(name, fallback, min, max, integer = false) {
  const n = Number(values[name] ?? fallback);
  if (!Number.isFinite(n) || n < min || n > max || (integer && !Number.isInteger(n))) {
    throw Error('Invalid --' + name);
  }
  return n;
}
const width = option('width', 1280, 240, 8192, true), height = option('height', 720, 240, 8192, true);
const fps = option('fps', 24, 1, 120, true), seconds = option('seconds', 8, .1, 3600);
const progress = option('progress', 0, 0, 1), count = Math.round(fps * seconds);
if (!still && (width % 2 || height % 2 || count < 2 || values.progress != null || projection)) {
  throw Error('For MP4, use even dimensions and at least two frames. Only PNG accepts --progress and --projection.');
}

async function encode(page, check) {
  const temp = mkdtempSync(join(dirname(out), '.frames-'));
  const movie = join(temp, 'video.mp4');
  try {
    const encoder = spawn('ffmpeg', [
      '-nostdin', '-hide_banner', '-loglevel', 'error', '-f', 'image2pipe', '-framerate', String(fps),
      '-vcodec', 'png', '-i', 'pipe:0', '-an', '-c:v', 'libx264', '-preset', 'medium', '-crf', '16',
      '-pix_fmt', 'yuv420p', '-movflags', '+faststart', movie,
    ], {stdio:['pipe', 'ignore', 'inherit']});
    const finished = new Promise((resolve, reject) => {
      encoder.on('error', reject);
      encoder.on('close', code => code === 0 ? resolve() : reject(Error('ffmpeg exited with ' + code)));
    });
    async function* frames() {
      let previous, pixels;
      for (let i = 0; i < count; i++) {
        const frame = pose(i / (count - 1));
        // A static reading pause still needs every frame in the output.
        if (!previous || Object.keys(frame).some(k => previous[k] !== frame[k])) {
          await page.evaluate(p => { window.renderAssembly(p); }, frame);
          pixels = await page.screenshot();
          check();
          previous = frame;
        }
        yield pixels;
      }
    }
    await Promise.all([finished, pipeline(frames(), encoder.stdin)]);
    check();
    renameSync(movie, out);
  } finally {
    rmSync(temp, {recursive:true, force:true});
  }
}

const local = createRequire(new URL('../.local/web/package.json', import.meta.url));
const {chromium} = local('playwright-core');
const browser = await chromium.launch({
  ...(process.env.CHROME_PATH ? {executablePath:process.env.CHROME_PATH} : {channel:'chrome'}),
  headless:true, args:['--use-angle=swiftshader', '--enable-unsafe-swiftshader'],
});
try {
  const page = await browser.newPage({viewport:{width, height}, offline:true, serviceWorkers:'block'});
  let failure;
  const check = () => { if (failure) throw failure; };
  page.on('pageerror', error => { failure ??= error; });
  page.on('console', entry => {
    if (entry.type() === 'error' && /THREE\.WebGLProgram|shader error/i.test(entry.text())) {
      failure ??= Error('WebGL shader compilation failed');
    }
  });
  await page.goto(pathToFileURL(input).href + '?capture=1');
  await page.waitForFunction(() => window.assemblyReady || window.assemblyError, null, {timeout:90000});
  const error = await page.evaluate(() => window.assemblyError);
  if (error) throw Error(error);
  check();
  mkdirSync(dirname(out), {recursive:true});
  if (still) {
    const points = await page.evaluate(progress => window.renderAssembly({progress}, true), progress);
    const stillPixels = await page.screenshot();
    check();
    writeFileSync(out, stillPixels);
    if (projection) {
      mkdirSync(dirname(projection), {recursive:true});
      writeFileSync(projection, JSON.stringify(points, null, 2) + '\n');
    }
  } else await encode(page, check);
  console.log(out);
} finally {
  await browser.close();
}
