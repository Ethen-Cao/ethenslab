"""Exercise the real browser-independent timeline and segmented H.264 encoder."""

from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("node"), "requires Node.js")
class MotionTests(unittest.TestCase):
    def js(self, program, *args):
        result = subprocess.run(
            ["node", "--input-type=module", "-", *args],
            cwd=ROOT,
            input=program,
            text=True,
            capture_output=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_decal_clearance_is_local_to_each_part(self):
        self.js("""
            import assert from 'node:assert/strict';
            import {panelGap} from './viewer/depth.mjs';
            const rect=(name,lo,hi=lo,span=.05)=>({
              name,min:{x:-span,y:-span,z:lo},max:{x:span,y:span,z:hi}
            });
            const panel=rect('face',-.002,.002);
            const front=rect('ink',.002008), rear=rect('ink',-.002006);
            assert.ok(Math.abs(panelGap([[panel,front]])-8)<1e-9);
            assert.ok(Math.abs(panelGap([[front,panel],[panel,rear]])-6)<1e-9);
            assert.equal(panelGap([[panel],[front],[rear]]),null);
            assert.equal(panelGap([[panel,rect('ink',.002,.002052)]]),null);
            assert.equal(panelGap([[front,rect('fastener',-.002,.002,.001)]]),null);
            assert.equal(panelGap([[panel,rect('ink',.002)]]),0);
        """)

    def test_camera_depth_precision_over_motion(self):
        self.js("""
            import assert from 'node:assert/strict';
            import {clipRange,requireDepth} from './viewer/depth.mjs';
            for (const [z0,z1] of [[.601,.894],[.6,1.1],[.3,1.45]]) {
              const {near,far,depth}=clipRange(z0,z1,24,8);
              assert.ok(near>0 && near<z0 && far>z1);
              const code=z=>(2**24-1)*far/(far-near)*(1-near/z);
              assert.ok(code(z1)-code(z1-8e-6)>=depth.levels-.00001);
              assert.ok(depth.levels>=4);
              requireDepth(depth);
            }
            for(const args of [[0,.8,24],[.4,.2,24],[.1,Infinity,24],[.1,.5,0]]) {
              assert.throws(()=>clipRange(...args,8),/depth/);
            }
            for(const args of [[.6,.89,16,8],[.6,.89,24,0],[.0015,1,24,8]]) {
              assert.throws(()=>requireDepth(clipRange(...args).depth),/precision/);
            }
            assert.throws(()=>requireDepth(undefined),/precision/);
            requireDepth(clipRange(.6,.89,16,null).depth);
        """)

    def test_orbit_speed_rear_and_loop(self):
        self.js("""
            import assert from 'node:assert/strict';
            import {duration,pose,probes} from './viewer/motion.mjs';
            const at=s=>pose(s/duration);
            assert.equal(duration,18);
            assert.equal(probes.length,8);
            assert.ok(Math.abs(at(6).yaw-Math.PI)<1e-10);
            assert.ok(Math.abs(at(18).yaw-2*Math.PI)<1e-10);
            for(const key of ['pitch','zoom','progress','labelAlpha']) {
              assert.equal(at(0)[key],at(18)[key]);
            }
            let last=0;
            for(let i=1;i<=1080;i++) {
              const s=i/60, p=at(s);
              const speed=(p.yaw-at((i-1)/60).yaw)*60*180/Math.PI;
              assert.ok(speed>=-1e-9 && speed<50);
              assert.ok(Math.abs(speed-last)<1.3);
              if(s>5.3 && s<6.7) assert.ok(Math.abs(speed-4)<1e-8);
              if(p.labelAlpha>0) assert.equal(p.progress,1);
              if(s>=13.5 && s<=15.6) assert.equal(p.labelAlpha,1);
              assert.equal(p.detail,0);
              last=speed;
            }
        """)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg")
    def test_segment_timing_resume_and_damage(self):
        if "libx264 " not in subprocess.check_output(["ffmpeg", "-v", "error", "-encoders"], text=True):
            self.skipTest("requires libx264")
        with TemporaryDirectory() as work:
            self.js(
                """
                import {encode} from './viewer/encode.mjs';
                import {execFileSync} from 'node:child_process';
                import assert from 'node:assert/strict';
                import {join} from 'node:path';
                import {readFileSync, writeFileSync, unlinkSync} from 'node:fs';
                const base=process.argv[2];
                const input=join(base,'scene.html'), cache=join(base,'cache');
                writeFileSync(input, 'test');
                const frame=execFileSync('ffmpeg',['-v','error','-f','lavfi','-i','color=s=64x64',
                  '-frames:v','1','-threads','1','-c:v','png','-f','image2pipe','-']);
                const cfg={input,cache,quality:'premium',fps:3,count:12,seconds:4};
                async function run(name,options,expected) {
                  const out=join(base,name+'.mp4'), seen=[];
                  await encode({...cfg,...options,out},async i=>{seen.push(i);return frame});
                  assert.deepEqual(seen,expected);
                  const stream=JSON.parse(execFileSync('ffprobe',['-v','error','-show_streams',
                    '-of','json',out])).streams[0];
                  assert.equal(stream.avg_frame_rate,(options.fps??cfg.fps)+'/1');
                  assert.equal(Number(stream.nb_frames),options.count??cfg.count);
                  assert.equal(stream.color_space,'bt709');
                  return readFileSync(out);
                }
                const indices=n=>Array.from({length:n},(_,i)=>i);
                const original=await run('first',{},indices(12));
                assert.deepEqual(await run('resumed',{resume:true},[]),original);
                unlinkSync(join(cache,'take-6.mp4.sha256'));
                assert.deepEqual(await run('partial',{resume:true},indices(12).slice(6)),original);
                writeFileSync(join(cache,'take-0.mp4'),'damaged');
                await assert.rejects(run('invalid',{resume:true},[]),/Changed video segment/);
                await assert.rejects(run('stale',{resume:true,quality:'standard'},[]),/recipe changed/);
                for(const fps of [1,2]) {
                  await run('short-'+fps,{fps,seconds:3,count:3*fps,cache:null},indices(3*fps));
                }
                """,
                work,
            )
