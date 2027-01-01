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

    def test_story_stages_handoff_and_loop(self):
        self.js("""
            import assert from 'node:assert/strict';
            import {plan,stories} from './viewer/story.mjs';
            const group=(id,offset,interval,bounds)=>({id,offset,interval,bounds});
            const groups=[
              group('a',[0,0,0],[0,1],[[-70,-42,0],[70,42,56]]),
              group('b',[0,-204,0],[0,.45],[[-70,-46,0],[70,-42,56]]),
              group('c',[0,-115,0],[.41,1],[[-58,-21,6],[58,21,8]]),
              group('d',[0,-115,44],[.41,1],[[-50,-20,12],[50,20,17]]),
              group('e',[0,-115,88],[.41,1],[[-50,-20,21],[50,20,28]]),
              group('f',[0,-115,132],[.41,1],[[-8,-10,28],[8,10,32]]),
            ];
            const parts=[{group:'e',bounds:[[-50,-20,21],[50,20,22]]}];
            for(let i=0;i<12;i++) parts.push({group:'e',bounds:[[i-9,0,22],[i-4,5,25]]});
            const data={groups,parts,camera:{openYaw:.5}};
            for(const [preset,{seconds,probes}] of Object.entries(stories)) {
              const take=plan(data,preset,16/9);
              assert.equal(probes.length,8);
              assert.deepEqual(take(0),take(1));
              const names=new Set();
              let open=false;
              for(let i=0;i<seconds*60;i++){
                const {shifts,shot,eye,target,fov,detail,progress}=take(i/(seconds*60-1));
                names.add(shot);
                assert.ok([...eye,...target,fov].every(Number.isFinite));
                assert.ok(fov>0 && fov<90);
                assert.ok(progress>=0 && progress<=1);
                const {b,c,d,e,f}=shifts;
                assert.equal(c[1],d[1]);
                assert.equal(c[1],e[1]);
                assert.equal(c[1],f[1]);
                if(f[2]>0) assert.equal(c[1],-115);
                if(f[2]>e[2]) assert.equal(e[2],88);
                assert.ok(b[1]-42<c[1]-21);
                assert.ok(f[2]>=e[2] && e[2]>=d[2]);
                if(preset!=='cinematic') assert.ok(!detail);
                if(preset==='arc') assert.equal(progress,0);
                if(progress===1) {
                  open=true;
                  for(const g of groups) assert.deepEqual(shifts[g.id],g.offset);
                }
              }
              assert.equal(open,preset!=='arc');
              if(preset==='cinematic') {
                for(const shot of ['ports','rear','drawer','core','board']) assert.ok(names.has(shot));
              }
            }
            // A raised cover can block a top-down shot on a fixed stack.
            for(const g of groups) g.offset[1]=0;
            assert.equal(plan(data,'cinematic',1)(.7).detail,false);
            assert.throws(()=>plan(data,'invalid',1),/Invalid/);
        """)

    def test_readable_panel_speeds_and_board_alignment(self):
        self.js("""
            import assert from 'node:assert/strict';
            import {plan} from './viewer/story.mjs';
            const group=(id,offset,bounds)=>({id,offset,bounds,interval:[0,1]});
            const groups=[
              group('case',[0,0,0],[[-110,-60,0],[110,60,60]]),
              group('card',[0,-200,65],[[-94,-45,18],[94,45,25]]),
              group('cap',[0,-200,130],[[-33,-19,25],[21,19,29]]),
            ];
            const parts=[
              {group:'card',bounds:[[-94,-45,18],[94,45,20]]},
              {group:'card',bounds:[[-16,-10,20],[4,10,25]]},
            ];
            for(const x of [-30,18]) for(let y=-25;y<=25;y+=10)
              parts.push({group:'card',bounds:[[x-4,y-4,20],[x+4,y+4,23]]});
            for(const side of [-1,1]) for(const x of [-88,88])
              parts.push({group:'case',face:side<0?'front':'rear',
                bounds:[[x-6,side*55-4,18],[x+6,side*55+4,38]]});
            const aspect=16/9, fps=60;
            const take=plan({groups,parts,camera:{openYaw:.5}},'cinematic',aspect);
            const seen=new Set();
            let last, panelHeight;
            for(let i=0;i<30*fps;i++) {
              const {shot,eye,target,fov,shifts,orthoHeight}=take(i/(30*fps-1));
              if(!['ports','rear','core','board'].includes(shot)) continue;
              seen.add(shot);
              assert.ok(Math.abs(eye[0]-target[0])<1e-8,'sideways orbit in a reading shot');
              const dy=eye[1]-target[1], dz=eye[2]-target[2], len=Math.hypot(dy,dz);
              const project=([x,y,z])=>{
                const depth=((eye[1]-y)*dy+(eye[2]-z)*dz)/len;
                const scale=(orthoHeight??2*depth*Math.tan(fov*Math.PI/360))*aspect;
                return [Math.sign(-dy)*(x-target[0])/scale,
                        ((y-target[1])*dz-(z-target[2])*dy)/(len*scale)];
              };
              if(shot==='ports'||shot==='rear') {
                assert.ok(orthoHeight>0);
                assert.equal(dz,0);
                panelHeight??=orthoHeight;
                assert.equal(orthoHeight,panelHeight);
                assert.equal(target[0],0);
                assert.equal(target[2],30);
                const side=shot==='ports'?-1:1;
                assert.equal(Math.sign(dy),side);
                const [x]=project([94,side*59,38]);
                assert.ok(Math.abs(x)<.48,'outer port cropped');
                if(last?.shot===shot)
                  assert.ok(Math.abs(x-last.x)*fps<.05,'pan exceeds 5% of frame width per second');
                last={shot,x};
              } else {
                assert.ok(orthoHeight>0 && dy<0 && dz>0);
                const [dx,dyShift,dzShift]=shifts.card;
                const at=(x,y)=>project([x+dx,y+dyShift,23+dzShift]);
                const [left,top]=at(-30,25), [right,other]=at(18,25);
                assert.ok(Math.abs(top-other)<1e-8);
                if(shot==='core') assert.ok(Math.abs(left+right)<1e-8);
                // Edge alignment in a UHD crop, including the outside columns.
                for(const x of [-34,-26,14,22]) {
                  const [far,top]=at(x,29), [near,bottom]=at(x,-29);
                  assert.ok(top>bottom && Math.abs(near-far)*3840<.01);
                }
                if(i===20*fps) assert.ok(shifts.cap[2]-dzShift>50,'cover still over the chip');
              }
            }
            assert.equal(seen.size,4);
        """)

    def test_continuous_product_reveal_and_overlapping_views(self):
        self.js("""
            import assert from 'node:assert/strict';
            import {plan} from './viewer/story.mjs';
            const group=(id,offset,bounds)=>({id,offset,bounds,interval:[0,1]});
            const groups=[
              group('shell',[0,0,0],[[-110,-60,0],[110,60,60]]),
              group('card',[0,-200,65],[[-94,-45,18],[94,45,25]]),
              group('cap',[0,-200,130],[[-33,-19,25],[21,19,29]]),
            ];
            const parts=[{group:'card',bounds:[[-94,-45,18],[94,45,20]]}];
            for(let x=-30;x<30;x+=5) parts.push({group:'card',bounds:[[x,0,20],[x+4,4,23]]});
            const dist=(x,y)=>Math.hypot(...x.map((v,i)=>v-y[i]));
            const field=f=>dist(f.eye,f.target)*Math.tan(f.fov*Math.PI/360);
            for(const aspect of [16/9,9/16]) {
              const take=plan({groups,parts,camera:{openYaw:.6}},'cinematic',aspect);
              let prev=take(0), handoffs=0;
              for(let i=1;i<1800;i++) {
                const f=take(i/1799), second=f.dissolve;
                if(i<=7.9*60) {
                  assert.equal(second,undefined);
                  assert.ok(dist(prev.eye,f.eye)<.02*dist(prev.eye,prev.target) && dist(prev.target,f.target)<.01*field(prev));
                  assert.ok(Math.abs(Math.log(field(f)/field(prev)))<.012);
                }
                if(second) {
                  assert.ok(second.weight>0 && second.weight<=.5);
                  assert.notEqual(second.shot,f.shot);
                  for(const camera of [f,second])
                    assert.equal(camera.orthoHeight>0,['ports','rear','core','board'].includes(camera.shot));
                  // Same frame is reproducible without a preceding framebuffer.
                  if(i%120===0) assert.deepEqual(take(i/1799),f);
                }
                if(prev.shot!==f.shot && (prev.detail||f.detail) && (second||prev.dissolve)) {
                  assert.equal(second.shot,prev.shot);
                  assert.equal(prev.dissolve.shot,f.shot);
                  assert.ok(Math.abs(1-second.weight-prev.dissolve.weight)<.04);
                  handoffs++;
                }
                assert.ok(Math.abs((second?.weight??0)-(prev.dissolve?.weight??0))<.04);
                prev=f;
              }
              assert.equal(handoffs,3);
              const top=take(4.2/30), hero=take(0);
              assert.ok(dist(top.eye,top.target)<dist(hero.eye,hero.target));
              assert.ok(dist(take(4.19/30).eye,take(4.21/30).eye)>.1);
              assert.ok(Math.abs(top.fov-hero.fov)<.001);
              for(const [a,b] of [[4.2,6.85],[15.4,19.32]]) {
                let last=1;
                for(let i=0;i<=120;i++) {
                  const f=take((a+(b-a)*i/120)/30);
                  const k=f.perspectiveWeight??(f.orthoHeight?0:1);
                  assert.ok(k<=last && last-k<.016 && k>=0,'discontinuous projection');
                  last=k;
                }
                assert.ok(last<1e-9);
              }
              for(let i=730;i<=1405;i++) {
                const f=take(i/1799), before=take((i-1)/1799);
                assert.equal(f.dissolve,undefined);
                assert.ok(Math.abs(Math.log(field(f)/field(before)))<.017);
                if(f.shot==='core'||f.shot==='board')
                  assert.deepEqual(f.shifts,take(20/30).shifts);
              }
            }
        """)

    def test_assembled_arc_locks_distance_and_never_moves_parts(self):
        self.js("""
            import assert from 'node:assert/strict';
            import {plan,stories} from './viewer/story.mjs';
            const group={id:'body',bounds:[[-105,-52,-18],[135,62,70]],offset:[5,7,80],interval:[0,1]};
            for(const sign of [-1,1]) {
              const data={groups:[group],parts:[],camera:{openYaw:.5*sign}};
              const take=plan(data,'arc',16/9);
              const start=take(0);
              assert.equal(stories.arc.probes.length,8);
              assert.deepEqual(take(1),start);
              assert.deepEqual(start.target,[15,5,26]);
              const radius=f=>Math.hypot(...f.eye.map((x,i)=>x-f.target[i]));
              const angle=f=>Math.atan2(f.eye[0]-15,5-f.eye[1])*180/Math.PI;
              assert.ok(Math.abs(angle(start)-sign*30)<1e-7);
              assert.ok(Math.abs(angle(take(.5))+sign*30)<1e-7);
              assert.ok(take(.75).eye[2]>take(.25).eye[2]);
              for(let i=0;i<720;i++) {
                const f=take(i/719);
                assert.equal(f.shot,'arc');
                assert.equal(f.progress,0);
                assert.equal(f.dissolve,undefined);
                assert.deepEqual(f.shifts.body,[0,0,0]);
                assert.deepEqual(f.target,start.target);
                assert.equal(f.fov,start.fov);
                assert.ok(Math.abs(radius(f)-radius(start))<1e-8);
              }
              for(const groups of [[group],[group,{...group,id:'same'}]])
                assert.throws(()=>plan({...data,groups},'exploded-orbit',1),/distinct group offsets/);
            }
        """)

    def test_exploded_orbit_stages_then_moves_camera_only(self):
        self.js("""
            import assert from 'node:assert/strict';
            import {plan,stories} from './viewer/story.mjs';
            const groups=[
              {id:'frame',offset:[0,0,0],interval:[0,1],bounds:[[-95,-50,0],[95,50,55]]},
              {id:'tray',offset:[0,-210,0],interval:[.1,1],bounds:[[-90,-48,10],[90,48,16]]},
              {id:'card',offset:[0,-210,75],interval:[.1,1],bounds:[[-88,-45,18],[88,45,25]]},
              {id:'cap',offset:[0,-210,135],interval:[.1,1],bounds:[[-40,-25,25],[40,25,30]]},
            ];
            const name='exploded-orbit';
            assert.equal(stories[name].probes.length,8);
            const dist=(a,b)=>Math.hypot(...a.map((x,i)=>x-b[i]));
            for(const sign of [-1,1]) {
              const take=plan({groups,parts:[],camera:{openYaw:sign*.6}},name,16/9);
              const yaw=f=>sign*Math.atan2(f.eye[0]-f.target[0],f.target[1]-f.eye[1]);
              assert.deepEqual(take(0),take(1));
              assert.ok(dist(take(1-1e-8).eye,take(0).eye)<1e-4);
              const entry=take(7/24), exit=take(17/24);
              assert.ok(yaw(exit)-yaw(entry)>.5,'not enough parallax');
              assert.ok(yaw(take((7+.01)/24))-yaw(take((7-.01)/24))>.0002,'entry pause');
              let last=-Infinity;
              for(let i=0;i<1440;i++) {
                const t=i/1439, f=take(t);
                assert.equal(f.shot,name);
                assert.equal(f.dissolve,undefined);
                assert.equal(f.detail,false);
                const {tray,card,cap}=f.shifts;
                if(Math.abs(tray[1])<210-1e-7) {
                  assert.equal(card[2],0);
                  assert.equal(cap[2],0);
                }
                if(t>=7/24 && t<=17/24) {
                  assert.equal(f.progress,1);
                  for(const g of groups) assert.ok(dist(f.shifts[g.id],g.offset)<1e-8);
                  assert.ok(yaw(f)>=last-1e-10,'orbit changed direction while open');
                  last=yaw(f);
                }
                assert.ok(dist(cap,take(1-t).shifts.cap)<1e-7,'asymmetric reassembly');
              }
            }
        """)

    def test_story_projection_in_landscape_and_portrait(self):
        self.js("""
            import assert from 'node:assert/strict';
            import {plan} from './viewer/story.mjs';
            const groups=[
              {id:'base',offset:[0,0,0],bounds:[[-150,-80,-20],[150,80,40]],interval:[0,1]},
              {id:'cover',offset:[0,0,125],bounds:[[-150,-80,40],[150,80,54]],interval:[.2,.86]},
            ];
            const dot=(a,b)=>a.reduce((s,x,i)=>s+x*b[i],0);
            const unit=v=>v.map(x=>x/Math.hypot(...v));
            for(const aspect of [16/9,9/16,1]) for(const preset of ['assembly','arc','exploded-orbit']) {
              const take=plan({groups,parts:[],camera:{openYaw:-.6}},preset,aspect);
              for(let j=0;j<=480;j++) {
                const {eye,target,fov,shifts}=take(j/480);
                const dir=unit(eye.map((x,i)=>x-target[i]));
                const right=unit([-dir[1],dir[0],0]);
                const up=[-dir[2]*right[1],dir[2]*right[0],dir[0]*right[1]-dir[1]*right[0]];
                for(const g of groups) for(let k=0;k<8;k++) {
                  const v=eye.map((x,i)=>g.bounds[(k>>i)&1][i]+shifts[g.id][i]-x);
                  const h=-dot(v,dir)*Math.tan(fov*Math.PI/360);
                  assert.ok(Math.abs(dot(v,up))<h && Math.abs(dot(v,right))<h*aspect);
                }
              }
            }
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

    def test_orbit_rail_camera_and_drawer_motion(self):
        probe = "import {local} from './viewer/workspace.mjs'; local.resolve('three'); local.resolve('esbuild')"
        if subprocess.run(
            ["node", "--input-type=module", "-e", probe], cwd=ROOT, capture_output=True
        ).returncode:
            self.skipTest("requires the optional Three.js and esbuild environment")
        self.js("""
            import assert from 'node:assert/strict';
            import {local,webModules} from './viewer/workspace.mjs';
            import {pose,duration} from './viewer/motion.mjs';
            const {PerspectiveCamera,Vector3}=local('three');
            const bundle=local('esbuild').buildSync({
              entryPoints:['viewer/orbit.mjs'],nodePaths:[webModules],bundle:true,format:'esm',write:false,
            });
            const {rail}=await import('data:text/javascript;base64,'+
              Buffer.from(bundle.outputFiles[0].contents).toString('base64'));
            const group=(y,z,interval)=>({
              delta:new Vector3(0,y,z), interval,
              vertices:Array.from({length:8},(_,i)=>new Vector3(i&1?70:-70,i&2?12:0,i&4?40:-40)),
            });
            const shell=group(0,0,[0,1]), panel=group(0,204,[0,.52]), tray=group(0,115,[.38,1]);
            const low=group(44,115,[.38,1]), high=group(88,115,[.38,1]);
            const stacked=[shell,panel,tray,low,high];
            const deg=180/Math.PI;
            for(const [groups,angle,aspect] of [[stacked,.5,16/9],[stacked,-.5,9/16],
                [[shell,group(100,0,[.1,1])],.4,1]]) {
              const track=rail(groups,{fov:25,openYaw:angle,openPitch:.45},aspect);
              const camera=new PerspectiveCamera(25,aspect,.1,10000);
              const at=s=>track(pose(s/duration));
              const target=groups===stacked?Math.sign(angle)*1.005:angle;
              assert.equal(at(0).az,at(duration).az);
              assert.equal(at(13).az,2*Math.PI+target);
              assert.equal(at(13).az,at(16).az);
              // Check the composed camera, including the signed offset and loop wrap.
              for(const fps of [30,60,200]) {
                const count=duration*fps, last=fps===200?count:count-1;
                let prev=at(0).az, speed=0;
                for(let i=1;i<=last;i++) {
                  const s=i*duration/last, shot=at(s), {az}=shot, delta=az-prev;
                  const v=Math.atan2(Math.sin(delta),Math.cos(delta))*deg*fps;
                  assert.ok(Math.abs(v)<50 && Math.abs(v-speed)*fps<125);
                  if(s>=10.4 && s<=13 && angle>0) assert.ok(v>=-1e-8 && v<=speed+1e-8);
                  if(s>=16) assert.ok(v*angle<=1e-8);
                  prev=az;
                  speed=v;
                  if(fps!==60) continue;
                  camera.position.setFromSphericalCoords(shot.distance,Math.PI/2-shot.el,az).add(shot.center);
                  camera.lookAt(shot.center);
                  camera.updateMatrixWorld();
                  for(const g of groups) for(const vertex of g.vertices) {
                    const q=vertex.clone().add(shot.shift(g)).project(camera);
                    assert.ok(Math.abs(q.x)<1 && Math.abs(q.y)<1 && Math.abs(q.z)<1);
                  }
                }
              }
              for(const s of [10.4,13,16,17.94]) {
                const h=.005, a=(at(s+h).az-2*at(s).az+at(s-h).az)*deg/(h*h);
                assert.ok(Math.abs(a)<1);
              }
              if(groups!==stacked) continue;
              for(const g of groups) assert.ok(at(13).shift(g).distanceTo(g.delta)<1e-9);
              let previous=at(10.5);
              for(let i=1;i<=500;i++) {
                const open=at(10.5+2.5*i/500), close=at(17.94-1.94*i/500);
                for(const g of stacked) {
                  const v=open.shift(g);
                  assert.ok(v.distanceTo(close.shift(g))<1e-9);
                  assert.ok(v.length()+1e-9>=previous.shift(g).length());
                  assert.ok(v.distanceTo(previous.shift(g))*200<310);
                }
                assert.equal(open.shift(tray).z,open.shift(low).z);
                assert.equal(open.shift(tray).z,open.shift(high).z);
                assert.ok(open.shift(high).y/88>=open.shift(low).y/44-1e-9);
                if(open.shift(high).y>0) assert.equal(open.shift(panel).z,204);
                previous=open;
              }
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
                await assert.rejects(run('preset',{resume:true,preset:'assembly'},[]),/recipe changed/);
                await assert.rejects(run('bounds',{resume:true,sceneHash:'changed'},[]),/recipe changed/);
                for(const fps of [1,2]) {
                  await run('short-'+fps,{fps,seconds:3,count:3*fps,cache:null},indices(3*fps));
                }
                """,
                work,
            )
