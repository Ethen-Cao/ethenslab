import {rail} from './orbit.mjs';
import {clipRange, panelGap, requireDepth} from './depth.mjs';
import * as THREE from 'three';
import {GLTFLoader} from 'three/addons/loaders/GLTFLoader.js';
import {studio, shade} from './studio.js';
import {noir} from './noir.js';

const {Vector3, Box3, MathUtils} = THREE;
const {lerp, smoothstep} = MathUtils;
// The only frame conversion. Inputs use mm, +Z up and -Y front. GLB uses m, +Y up and +Z front.
const vector = ([x, y, z]) => new Vector3(x, z, -y).multiplyScalar(.001);

function corners([min, max]) {
  const points = [];
  for (const x of [min[0], max[0]]) for (const y of [min[1], max[1]]) {
    for (const z of [min[2], max[2]]) points.push(vector([x, y, z]));
  }
  return points;
}

function axes(scene, guides = []) {
  if (!guides.length) return () => 0;
  const contacts = guides.map(({owners, lower, upper}) => ({owners, a:vector(lower), b:vector(upper)}));
  const points = new THREE.BufferAttribute(new Float32Array(6 * contacts.length), 3);
  const distance = new THREE.BufferAttribute(new Float32Array(2 * contacts.length), 1);
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', points);
  geometry.setAttribute('lineDistance', distance);
  const material = new THREE.LineDashedMaterial({
    color:0x286974, transparent:true, depthWrite:false, dashSize:.0021, gapSize:.0014, toneMapped:false,
  });
  const lines = new THREE.LineSegments(geometry, material);
  lines.frustumCulled = false;
  scene.add(lines);
  return (boxes, opacity) => {
    let count = 0;
    if (opacity > 0) for (const {owners:[lo, hi], a, b} of contacts) {
      const bottom = a.y + boxes[lo].shift.y;
      const top = b.y + boxes[hi].shift.y;
      if (top - bottom < .001) continue;
      points.setXYZ(count++, a.x, bottom, a.z);
      distance.setX(count, top - bottom);
      points.setXYZ(count++, b.x, top, b.z);
    }
    lines.visible = count > 0;
    if (count) {
      material.opacity = .7 * opacity;
      geometry.setDrawRange(0, count);
      points.needsUpdate = distance.needsUpdate = true;
    }
    return count / 2;
  };
}

export async function loadAssembly(canvas, data) {
  const renderer = new THREE.WebGLRenderer({canvas, alpha: true, antialias: true});
  const gl = renderer.getContext();
  const depthBits = gl.getParameter(gl.DEPTH_BITS);
  renderer.toneMapping = THREE.AgXToneMapping;
  renderer.toneMappingExposure = 1.32;
  const compact = matchMedia('(pointer:coarse)').matches || navigator.deviceMemory <= 4;
  renderer.setPixelRatio(Math.min(devicePixelRatio, compact ? 1.5 : 2));
  const bytes = atob(data.glb);
  delete data.glb;
  const raw = new Uint8Array(bytes.length);
  for (let i = 0; i < raw.length; i++) raw[i] = bytes.charCodeAt(i);
  const {scene: model, parser} = await new GLTFLoader().parseAsync(raw.buffer, '');
  const nodes = new Map();
  model.traverse(obj => {
    const index = parser.associations.get(obj)?.nodes;
    if (index != null) nodes.set(index, obj);
  });
  model.updateMatrixWorld(true);
  // Multi-primitive GLB nodes are Groups in GLTFLoader. Select and move
  // their common instance, never an individual material or shared mesh.
  const parts = new Map(data.parts.map(part => [nodes.get(part.node), part]));
  if (parts.has(undefined) || parts.size !== data.parts.length) throw Error('Unresolved GLB instances');
  // Before shading or explosion, measure the original GLB once. Group
  // translations preserve this gap, including in legacy assemblies.
  const gapUm = panelGap([...parts.keys()].map(root => {
    const surfaces = [];
    root.traverse(obj => {
      if (!obj.isMesh) return;
      const geometry = obj.geometry;
      if (!geometry.boundingBox) geometry.computeBoundingBox();
      const {min, max} = geometry.boundingBox.clone().applyMatrix4(obj.matrixWorld);
      surfaces.push({name:obj.material.name, min, max});
    });
    return surfaces;
  }));
  const byId = new Map([...parts].map(([obj, p]) => [p.id, obj]));
  const ports = new Map((data.pickPorts ?? []).map(p => [p.id, p]));
  const first = data.contacts[0]?.part;
  const macro = data.studio?.macro ?? ports.get(first)?.housing ?? first;
  const detailObjects = data.detailParts?.map(id => byId.get(id));
  const groups = data.groups.map(g => {
    const root = nodes.get(g.node);
    return {...g, root, home: root.position.clone(), delta: vector(g.offset), vertices: corners(g.bounds)};
  });
  const {scene, light} = studio(renderer, data.studio);
  const shading = shade(scene, groups, data.studio, compact);
  const guideLines = axes(scene, data.studio?.guides);
  scene.add(model);
  const dark = noir(renderer, scene);
  const preset = data.camera;
  const perspective = new THREE.PerspectiveCamera(preset.fov);
  const parallel = new THREE.OrthographicCamera();
  let camera = perspective;
  const ray = new THREE.Raycaster();
  const materials = new Map();
  let selected = null, selectedPort;
  // Keep the overlay outside the pickable model and the contact-shadow volume.
  const outline = new THREE.Box3Helper(new Box3(), 0xffac39);
  outline.material.toneMapped = false;
  outline.visible = false;
  scene.add(outline);
  const portBoxes = new Map();
  for (const port of ports.values()) {
    const box = new Box3().setFromPoints(corners(port.bounds));
    // A pick rectangle is on the mating face, not the full depth of a solder tail.
    if (port.face === 'rear') box.max.z = box.min.z + .00008;
    else box.min.z = box.max.z - .00008;
    portBoxes.set(port.id, {home:box, box:box.clone()});
  }

  function hit(x, y) {
    const pos = new THREE.Vector2(x / canvas.clientWidth * 2 - 1, 1 - y / canvas.clientHeight * 2);
    ray.setFromCamera(pos, camera);
    const surface = ray.intersectObject(model, true)[0];
    const mesh = surface?.object;
    let target = mesh;
    while (target && !parts.has(target)) target = target.parent;
    const owner = parts.get(target)?.id;
    let nearest = surface?.distance ?? Infinity, aperture = null;
    // A seated plug or a nearer part occludes the opening. Never select
    // a front connector through its rear face, even in exploded mode.
    for (const port of ports.values()) {
      if (port.face === 'rear' ? ray.ray.direction.z <= 0 : ray.ray.direction.z >= 0) continue;
      const point = ray.ray.intersectBox(portBoxes.get(port.id).box, new Vector3());
      if (!point) continue;
      const distance = point.distanceTo(ray.ray.origin);
      if (distance <= nearest + (owner === port.housing ? .0001 : 0)) {
        nearest = distance;
        aperture = port.id;
      }
    }
    return {id:aperture ?? owner ?? null, material:mesh?.material.name, surface:owner};
  }

  function pick(x, y) {
    return hit(x, y).id;
  }

  function select(id, highlight) {
    for (const [mesh, original] of materials) {
      mesh.material.dispose();
      mesh.material = original;
    }
    materials.clear();
    selectedPort = highlight && ports.get(id);
    selected = byId.get(selectedPort?.housing ?? id);
    outline.visible = !!selectedPort;
    if (highlight && !selectedPort) selected?.traverse(mesh => {
      if (!mesh.isMesh) return;
      materials.set(mesh, mesh.material);
      mesh.material = mesh.material.clone();
      mesh.material.onBeforeCompile = materials.get(mesh).onBeforeCompile;
      mesh.material.customProgramCacheKey = materials.get(mesh).customProgramCacheKey;
      // Warm selection contrasts with the blue moulding even in a shaded recess.
      const contact = !!parts.get(selected).housing;
      mesh.material.color.lerp(new THREE.Color(contact ? 0xffa334 : 0x009cb9), contact ? .4 : .68);
      mesh.material.emissive?.setHex(contact ? 0x923f03 : 0x004359);
      mesh.material.metalness *= .6;
    });
    return selectedPort || parts.get(selected);
  }

  // Integrate the two jittered samples for each camera separately, then
  // dissolve the two views. Never reuse a pixel from a previous movie frame.
  // The third texture exists only for transitions. The DOM stays sharp.
  let exposure;
  function integrate(sample,blend) {
    if (!exposure) {
      const images = [0, 1].map(() => new THREE.FramebufferTexture(canvas.width, canvas.height));
      const quad = new THREE.Mesh(new THREE.PlaneGeometry(2,2), new THREE.ShaderMaterial({
        uniforms:{a:{value:images[0]}, b:{value:images[1]}, weight:{value:.5}, stepUV:{value:new THREE.Vector2()}},
        depthWrite:false, depthTest:false, toneMapped:false,
        vertexShader:'varying vec2 v; void main(){ v=uv;gl_Position=vec4(position.xy,0.,1.); }',
        fragmentShader:`
          varying vec2 v;
          uniform sampler2D a,b;
          uniform vec2 stepUV;
          uniform float weight;
          vec4 readView(vec2 uv) {
            if (weight==0.) return texture2D(a,uv);
            return mix(texture2D(a,uv),texture2D(b,uv),weight);
          }
          void main(){
            vec4 pixel=readView(v);
            if (dot(stepUV,stepUV)>0.) {
              vec2 p=stepUV*1.384615, q=stepUV*3.230769;
              pixel=.227027*pixel+.316216*(readView(v+p)+readView(v-p))
                    +.0702705*(readView(v+q)+readView(v-q));
            }
            gl_FragColor=pixel;
          }`,
      }));
      quad.frustumCulled = false;
      exposure = {images, quad};
    }
    const {images,quad}=exposure;
    function capture(i) {
      if (!images[i]) images[i]=new THREE.FramebufferTexture(canvas.width,canvas.height);
      const image=images[i];
      image.minFilter=image.magFilter=THREE.LinearFilter;
      // A preceding fullscreen pass can leave texture unit 1 active while
      // unit 0 is still bound to the destination. Select 0 even on a cache hit.
      renderer.state.activeTexture(gl.TEXTURE0);
      renderer.copyFramebufferToTexture(image);
    }
    function combine(other,weight,x=0,y=0) {
      const uniforms=quad.material.uniforms;
      uniforms.b.value=images[other];
      uniforms.weight.value=weight;
      uniforms.stepUV.value.set(x/canvas.width,y/canvas.height);
      renderer.render(quad,camera);
    }
    if (sample!==undefined) {
      capture(sample);
      if (!sample) return;
      combine(1,.5);
    }
    if (blend==='store') capture(2);
    else if (blend>0) {
      // Short focus pull at mid-dissolve suppresses overlapping fine type.
      const radius=1.35*Math.min(canvas.width,canvas.height)/1080*(4*blend*(1-blend))**2;
      capture(0);
      combine(2,blend,radius,0);
      capture(0);
      combine(1,0,0,radius);
    }
  }
  let track, railAspect;
  function draw({sample, clock, cinematic, story, progress, yaw, pitch, zoom, offsetY = 0, detail = 0, guides = 0,
      faceYaw = 0, facePitch = 0}, record, labels) {
    const width = canvas.clientWidth, height = canvas.clientHeight;
    const ratio = renderer.getPixelRatio();
    if (canvas.width !== Math.floor(width * ratio) || canvas.height !== Math.floor(height * ratio)) {
      renderer.setSize(width, height, false);
    }
    const aspect = width/height;
    if (cinematic && railAspect !== aspect) {
      track = rail(groups, preset, aspect);
      railAspect = aspect;
    }
    let shot = cinematic ? track({clock, progress, yaw, pitch}) : null;
    const ortho = story?.orthoHeight !== undefined;
    camera = ortho ? parallel : perspective;
    if (ortho) {
      camera.top = story.orthoHeight / 2000;
      camera.bottom = -camera.top;
      camera.right = camera.top * aspect;
      camera.left = -camera.right;
    }
    camera.fov = story?.fov ?? preset.fov;
    if (story) {
      const center = vector(story.target), eye = vector(story.eye).sub(center);
      shot = {center, distance:eye.length(), zoom:1, shift:g=>vector(story.shifts[g.id]),
        az:Math.atan2(eye.x,eye.z), el:Math.atan2(eye.y,Math.hypot(eye.x,eye.z))};
    }
    const union = new Box3();
    const boxes = groups.map(g => {
      const step = smoothstep(progress, ...g.interval);
      const shift = shot ? shot.shift(g) : g.delta.clone().multiplyScalar(step);
      g.root.position.copy(g.home).add(shift);
      const vertices = g.vertices.map(point => point.clone().add(shift));
      const box = new Box3().setFromPoints(vertices);
      union.union(box);
      return {id:g.id, label:g.label, vertices, box, shift, root:g.root};
    });
    for (const port of ports.values()) {
      const {home, box} = portBoxes.get(port.id);
      box.copy(home).translate(boxes.find(g => g.id === port.group).shift);
    }
    if (selectedPort) outline.box.copy(portBoxes.get(selectedPort.id).box).expandByScalar(.00006);
    const center = shot ? shot.center : union.getCenter(new Vector3());
    light(smoothstep(progress, 0, 1));
    const peers = shading.update(boxes, union.min.y);
    const guideCount = guideLines(boxes, guides);

    const target = selected ?? byId.get(macro);
    const contact = parts.get(target);
    // Detail/video can frame several separate sockets, or one shared housing.
    // Inspect always targets only the chosen instance, including during travel.
    const grouped = !selectedPort && !materials.size && detailObjects;
    const single = !!selectedPort || (materials.size > 0 && !!contact?.housing);
    const subject = contact?.housing && !single && !grouped ? byId.get(contact.housing) : target;
    const face = parts.get(subject)?.face;
    let az = shot ? shot.az : lerp(preset.yaw, preset.openYaw, progress) + yaw;
    let el = shot ? shot.el : lerp(preset.pitch, preset.openPitch, progress) + pitch;
    if (face && detail) {
      // Approach from the specified mating side by the shorter arc. Manual
      // orbit in the detail view remains independent of the assembly view.
      const delta = (face === 'rear' ? Math.PI : 0) + (single ? .05 : grouped ? .08 : .15) - az;
      az += detail * (Math.atan2(Math.sin(delta), Math.cos(delta)) + faceYaw);
      el = lerp(el, (single ? .03 : grouped ? .055 : .10) + facePitch, detail);
    }
    el = MathUtils.clamp(el, -1.55, 1.55);
    const out = new Vector3(Math.sin(az) * Math.cos(el), Math.sin(el), Math.cos(az) * Math.cos(el));
    const right = new Vector3(Math.cos(az), 0, -Math.sin(az));
    const up = new Vector3().crossVectors(out, right);
    const tangent = .8 * Math.tan(MathUtils.degToRad(camera.fov / 2));
    camera.aspect = width / height;
    // Fit the projected corners of each translated group, including depth foreshortening.
    let distance = 0;
    for (const {vertices} of boxes) for (const vertex of vertices) {
      const v = vertex.clone().sub(center);
      const extent = Math.max(Math.abs(v.dot(right)) / camera.aspect, Math.abs(v.dot(up)));
      distance = Math.max(distance, v.dot(out) + extent / tangent);
    }
    const manualZoom = shot ? distance / shot.distance * zoom / shot.zoom : zoom;
    if (shot) {
      distance = shot.distance;
      zoom /= shot.zoom;
    }
    const manualAngles = [az, el];
    let size;
    if (subject && detail) {
      // Size against the shorter side, preserving context around even tiny
      // pins. Use current world transforms, including an in-flight explosion.
      // Box3 updates descendants but not the moving parent. Read the new
      // transform before framing, including a single jump to either end.
      const focus = new Box3();
      if (selectedPort) focus.copy(portBoxes.get(selectedPort.id).box);
      else for (const object of grouped || [subject]) {
        object.updateWorldMatrix(true, false);
        focus.expandByObject(object);
      }
      center.lerp(focus.getCenter(new Vector3()), detail);
      size = focus.getSize(new Vector3());
    }
    // The target can move independently of the model, so evaluate both
    // clipping planes only after applying the focus shift and rail motion.
    const depths = boxes.flatMap(({vertices}) => vertices.map(v => v.clone().sub(center).dot(out)));
    const front = Math.max(...depths), back = Math.min(...depths);
    distance = Math.max(distance, front * 1.02);
    const {near, far, depth} = clipRange(distance-front, distance-back, depthBits, gapUm, ortho);
    if (record || sample !== undefined) requireDepth(depth);
    if (size) {
      const span = Math.max(...size);
      const visible = distance * (2 * tangent / .8) * Math.min(camera.aspect, 1);
      let magnify = MathUtils.clamp(.175 * visible / span, 1, 9);
      if (face) {
        // Zoom optically, with the camera kept outside all moving groups.
        const field = distance * (2 * tangent / .8);
        const framing = single ? .24 * Math.min(1, camera.aspect) / span :
          Math.min(.72 * camera.aspect / size.x, .64 / size.y);
        magnify = MathUtils.clamp(framing * field, 1, 24);
      }
      zoom *= magnify ** detail;
    }
    camera.position.copy(center).addScaledVector(out, distance);
    camera.lookAt(center);
    camera.near = near;
    camera.far = far;
    camera.zoom = zoom;
    const jitter = sample === undefined ? 0 : sample === 0 ? -.21 : .21;
    camera.setViewOffset(width, height, jitter, offsetY+jitter*.7, width, height);
    const perspectiveWeight=story?.perspectiveWeight;
    if (perspectiveWeight!==undefined) {
      // D is the bounded distance to the focus plane. Keep its pixel scale
      // while W moves from Z to D. Re-map Z at both clipping planes, and
      // preserve the off-axis pixel shift (including the two jitter samples).
      const k=perspectiveWeight, bias=(1-k)*distance;
      const m=camera.projectionMatrix.elements;
      m[12]=-m[8]*bias; m[13]=-m[9]*bias;
      m[8]*=k; m[9]*=k;
      m[10]=-(k*(far+near)+2*bias)/(far-near);
      m[11]=-k; m[14]=m[10]*near-(k*near+bias); m[15]=bias;
      camera.projectionMatrixInverse.copy(camera.projectionMatrix).invert();
    }
    dark({active:!!story,camera,boxes,clock,progress,light:story?.light,shot:story?.shot});
    renderer.render(scene, camera);
    if (sample !== undefined || story?.blend) integrate(sample,story?.blend);

    const project = point => {
      const v = point.clone().project(camera);
      return {x: (1 + v.x) * width / 2, y: (1 - v.y) * height / 2};
    };
    let points;
    if (record) {
      function xy(point) {
        const {x, y} = project(point);
        return [x, y];
      }
      const {x, y, z} = camera.position;
      // Check the actual projection matrix at the nearest and furthest
      // assembly planes. Use the same one-millimetre ruler on both planes.
      const ruler = depth => {
        const p = center.clone().addScaledVector(out, depth);
        return project(p.clone().addScaledVector(right, .001)).x - project(p).x;
      };
      // Verify the actual first surface at each contact, not merely its
      // projected centre (which may lie behind a shroud or an adjacent part).
      const pins = [];
      if (detail === 1 && !single && face) {
        const objects = grouped || [...parts.keys()].filter(obj => parts.get(obj).housing === parts.get(subject).id);
        const sample = (part, box) => {
          const {x, y} = project(box.getCenter(new Vector3()));
          if (x > 0 && x < width && y > 0 && y < height) pins.push({part, ...hit(x, y)});
        };
        const targets = objects.length ? objects : [subject];
        for (const obj of targets) {
          const p = parts.get(obj);
          const children = [...ports.values()].filter(port => port.housing === p.id);
          if (children.length) {
            for (const port of children) sample(port.id, portBoxes.get(port.id).box);
          } else if (grouped || objects.length) sample(p.id, new Box3().setFromObject(obj));
        }
      }
      const corners = boxes.flatMap(g => g.vertices.map(project));
      const xs = corners.map(c=>c.x), ys = corners.map(c=>c.y);
      window.assemblyStats = {bounds:[Math.min(...xs),Math.min(...ys),Math.max(...xs),Math.max(...ys)],
        az, el, distance, peers, axes:guideCount, compact, pins, gridBytes:shading.bytes,
        near:ruler(front), far:ruler(back), depth};
      if (story) {
        const {shot,detail,fov,shifts,target,eye}=story;
        Object.assign(window.assemblyStats,{shot,detail,fov,shifts,target,eye,perspectiveWeight});
        if (ortho) {
          // Measure drift using the actual camera matrix over a board-width
          // square. Check both axes independently of the depth rulers.
          const p = project(center);
          const row = project(center.clone().add(new Vector3(camera.right,0,0)));
          const column = project(center.clone().add(new Vector3(0,0,camera.right)));
          Object.assign(window.assemblyStats,{orthoHeight:story.orthoHeight,
            rowDriftPx:Math.abs(p.y-row.y),columnDriftPx:Math.abs(p.x-column.x)});
        }
      }
      points = {
        camera_mm:[x * 1000, -z * 1000, y * 1000],
        groups_px:Object.fromEntries(boxes.map(({id, box}) => [id, xy(box.getCenter(new Vector3()))])),
        parts_px:Object.fromEntries([...parts].map(([obj, part]) => [part.id, xy(obj.getWorldPosition(new Vector3()))])),
      };
    }
    if (!labels) return {manualZoom, manualAngles, points, anchors:[]};
    const anchors = boxes.map(({id, label, vertices, box, root}, i) => {
      const center = box.getCenter(new Vector3());
      const side = cinematic && width > height ? (project(center).x < width/2 ? -1 : 1)
        : width > height && i % 2 === 0 ? -1 : 1;
      const outer = vertices.reduce((a, b) => a.dot(right) * side > b.dot(right) * side ? a : b).clone();
      outer.y = lerp(center.y, box.max.y, .52);
      const anchor = project(center.clone().lerp(outer, .78));
      if (progress > .66) {
        // Follow a hit on the group when its box includes air, e.g. a PCB with tall standoffs.
        const mid = project(center);
        const dy = box.getSize(new Vector3()).y * height / (distance * tangent);
        for (const step of [0, .15, .30, -.15, -.30]) {
          const y = anchor.y + dy * step;
          const x = lerp(anchor.x, mid.x, Math.abs(step));
          ray.setFromCamera(new THREE.Vector2(x / width * 2 - 1, 1 - y / height * 2), camera);
          if (ray.intersectObject(root, true).length) {
            Object.assign(anchor, {x, y});
            break;
          }
        }
      }
      const bounds = vertices.map(project);
      return {id, label, ...anchor, side, top:Math.min(...bounds.map(p=>p.y)), left:Math.min(...bounds.map(p => p.x)),
        right:Math.max(...bounds.map(p => p.x)), bottom:Math.max(...bounds.map(p => p.y))};
    });
    return {manualZoom, manualAngles, points, anchors};
  }
  return {draw, select, pick, macro};
}
