// A camera rail planned from the articulated scene, in GLB coordinates.
// No per-frame changes to part scale or the project's assembly datums.
import {Vector3, MathUtils} from 'three';
import {pose, ease} from './motion.mjs';
const {lerp, smoothstep} = MathUtils;
const steps = 540;

export function rail(groups, preset, aspect) {
  const tangent = Math.tan(MathUtils.degToRad(preset.fov / 2));
  // A stacked drawer must clear the sleeve before its boards lift.
  const stack = groups.filter(g => g.delta.y && (g.delta.x || g.delta.z) &&
    groups.some(h => h !== g && h.delta.x === g.delta.x && h.delta.z === g.delta.z));
  const heights = [...new Set(stack.map(g => Math.abs(g.delta.y)))].sort((a,b) => a-b);
  const stages = new Map(stack.map(g => [g, heights.indexOf(Math.abs(g.delta.y))]));
  function offset(g, progress) {
    const v = g.delta.clone().multiplyScalar(smoothstep(progress, ...g.interval));
    if (stages.has(g)) {
      const stagger = (heights.length - 1 - stages.get(g)) / heights.length;
      v.y = g.delta.y * ease(progress, .72 + stagger * .085, 1);
    }
    return v;
  }
  // Plan the actual drawer and lift phases separately. A linear phase clock
  // avoids racing through a short interval at the middle of a second ease.
  function phase(p) {
    p = MathUtils.clamp(p,0,1);
    if (!stack.length) return p;
    return p * .3 + .7 * (Math.acos(1 - 2 * p) / Math.PI);
  }
  const deep = Math.max(...groups.map(g => Math.abs(g.delta.z)));
  const wide = Math.max(...groups.map(g => Math.abs(g.delta.x)));
  const sign = preset.openYaw < 0 ? -1 : 1;
  const openYaw = deep > wide ? sign * 1.005 : preset.openYaw;
  const openPitch = deep > wide ? .426 : preset.openPitch;
  const row = Array.from({length:steps+1}, (_,i) => {
    const {yaw, pitch, zoom, progress} = pose(i/steps);
    const p = phase(progress);
    const az = yaw + openYaw * p, el = lerp(pitch, openPitch, p);
    const out = new Vector3(Math.sin(az)*Math.cos(el), Math.sin(el), Math.cos(az)*Math.cos(el));
    const right = new Vector3(Math.cos(az),0,-Math.sin(az));
    const up = new Vector3().crossVectors(out,right);
    const points = groups.flatMap(g => {
      const shift = offset(g,p);
      return g.vertices.map(v => v.clone().add(shift));
    });
    const center = new Vector3();
    for (const axis of ['x','y','z']) {
      const a = points.map(v => v[axis]);
      center[axis] = (Math.min(...a)+Math.max(...a))/2;
    }
    const width = aspect > 1 ? .68 : .83;
    const tx = tangent * aspect * lerp(.902, width, p);
    const ty = tangent * lerp(.735, .75, p);
    // The bounds are perspective frustum planes. Their midpoints provide a
    // balanced aim even with a long tray much nearer than the far end plate.
    let distance = 0;
    const delta = new Vector3();
    for (const [axis, slope] of [[right,tx],[up,ty]]) {
      let lo = Infinity, hi = -Infinity;
      for (const v of points) {
        const local = v.clone().sub(center);
        const x = local.dot(axis), z = local.dot(out);
        lo = Math.min(lo,x-z*slope);
        hi = Math.max(hi,x+z*slope);
      }
      delta.addScaledVector(axis,(hi+lo)*.5);
      distance = Math.max(distance,(hi-lo)*.5/slope);
    }
    return {center:center.addScaledVector(delta,.85+.15*p), distance, zoom, p};
  });
  const radius = 1.012 * Math.max(...row.filter(k => k.p === 0).map(k => k.distance*k.zoom));
  for (const k of row) k.distance = Math.max(k.distance, radius / k.zoom);
  // Anticipate the opening motion; smooth the dolly rather than tracking each
  // change of the most distant corner. Never get closer than the safe frustum.
  const blurred = row.map((k,i) => {
    const center = new Vector3();
    let distance = 0, weight = 0;
    for (let j = -8; j <= 8; j++) {
      const v = row[(steps+i+j)%steps];
      const w = 1+Math.cos(j*Math.PI/9);
      center.addScaledVector(v.center,w);
      distance += w*v.distance;
      weight += w;
    }
    return {...k, center:center.divideScalar(weight),distance:Math.max(k.distance,distance/weight)};
  });
  return frame => {
    const x = frame.clock === 1 ? 0 : frame.clock * steps;
    const i = Math.min(steps-1, Math.floor(x)), f = x-i;
    const a = blurred[i], b = blurred[i+1];
    const p = phase(frame.progress);
    return {
      zoom:pose(frame.clock).zoom,
      center:a.center.clone().lerp(b.center,f), distance:lerp(a.distance,b.distance,f),
      az:frame.clock === 1 ? 0 : frame.yaw + openYaw*p, el:lerp(frame.pitch,openPitch,p), shift:g=>offset(g,p),
    };
  };
}
