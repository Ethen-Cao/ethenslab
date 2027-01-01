// Completed segments can be reused only by the exact same capture recipe.
import {createHash, randomUUID} from 'node:crypto';
import {execFileSync, spawn} from 'node:child_process';
import {existsSync, lstatSync, mkdirSync, mkdtempSync, readFileSync, readdirSync,
  renameSync, rmSync, writeFileSync, linkSync} from 'node:fs';
import {dirname, join} from 'node:path';
import {pipeline} from 'node:stream/promises';
import {once} from 'node:events';

const digest = data => createHash('sha256').update(data).digest('hex');
function read(path) {
  if (!lstatSync(path).isFile()) throw Error('Expected a regular cached file');
  return readFileSync(path);
}
function checkedDir(dir) {
  if (!lstatSync(dir).isDirectory()) throw Error('Invalid segment cache');
}

export async function encode(options, capture) {
  const {input,out,count,fps,quality,cache,resume} = options;
  const recipe = digest(JSON.stringify({
    ...options, out:undefined, cache:undefined, resume:undefined, input:digest(read(input)),
    sources:['video.mjs','encode.mjs','motion.mjs','depth.mjs','story.mjs'].map(n=>digest(readFileSync(new URL(n,import.meta.url)))),
    ffmpeg:execFileSync('ffmpeg',['-version'],{encoding:'utf8'}).split('\n')[0],
  }));
  const temp = mkdtempSync(join(dirname(out),'.frames-'));
  try {
    const store = cache || temp;
    if (cache) {
      if (!resume) mkdirSync(cache,{recursive:true});
      checkedDir(cache);
      const key = join(cache,'recipe.sha256');
      if (resume) {
        if (read(key).toString() !== recipe) throw Error('Cannot resume: capture recipe changed');
      } else {
        if (readdirSync(cache).length) throw Error('Use an empty --cache or --resume');
        writeFileSync(key,recipe,{flag:'wx'});
      }
    }
    // Every chunk starts with an IDR. Choose a constant number of frames,
    // not a rounded time, so the concat step cannot accumulate clock errors.
    const chunk = fps * 2, entries = [];
    for (let start=0, end; start<count; start=end) {
      // A tail of one or two frames cannot carry the same B-frame delay as
      // the preceding GOP. Keep it in that GOP to preserve presentation times.
      end = count-start <= chunk+2 ? count : start+chunk;
      const name = 'take-'+start+'.mp4', dest = join(store,name), proof = dest+'.sha256';
      entries.push('file '+name+'\nduration '+((end-start)/fps).toFixed(9));
      if (resume && existsSync(proof)) {
        if (digest(read(dest)) !== read(proof).toString()) throw Error('Changed video segment '+name);
        console.error('Reused frames '+start+'..'+(end-1));
        continue;
      }
      const work = mkdtempSync(join(store,'.encoding-'));
      try {
        const movie = join(work,name);
        const encoder = spawn('ffmpeg',[
          '-nostdin','-hide_banner','-loglevel','error','-f','image2pipe','-framerate',String(fps),
          '-threads','3','-vcodec','png','-i','pipe:0','-an',
          '-vf','scale=out_color_matrix=bt709:out_range=tv:flags=accurate_rnd+full_chroma_int,format=yuv420p',
          '-c:v','libx264','-threads','8','-preset','fast','-crf',quality==='premium'?'13':'16',
          '-x264-params','stitchable=1','-color_range','tv','-colorspace','bt709',
          '-color_trc','bt709','-color_primaries','bt709','-video_track_timescale',String(fps*1000),movie,
        ],{stdio:['pipe','ignore','inherit']});
        async function* frames() {
          for(let i=start;i<end;i++) yield await capture(i);
        }
        try {
          const [[code]] = await Promise.all([once(encoder,'close'),pipeline(frames(),encoder.stdin)]);
          if (code!==0) throw Error('Video encoder exited with '+code);
        } finally {
          if (encoder.exitCode===null) encoder.kill();
        }
        const hash = digest(read(movie));
        renameSync(movie,dest);
        if (cache) writeFileSync(proof,hash,{flag:'wx'});
        console.error('Rendered '+end+'/'+count);
      } finally { rmSync(work,{recursive:true,force:true}); }
    }
    const list = join(store,'concat-'+randomUUID()+'.txt');
    const result = join(temp,'output.mp4');
    writeFileSync(list,entries.join('\n')+'\n',{flag:'wx'});
    try {
      execFileSync('ffmpeg',['-nostdin','-v','error','-f','concat','-safe','1','-i',list,
        '-c','copy','-video_track_timescale',String(fps*1000),'-movflags','+faststart',result]);
    } finally { rmSync(list,{force:true}); }
    linkSync(result,out);
  } finally { rmSync(temp,{recursive:true,force:true}); }
}
