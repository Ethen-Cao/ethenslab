import * as THREE from 'three';

// A second softbox rig, only baked when a dark shot is requested. Light cards
// live in the reflection environment and never in the assembly or the pick ray.
function reflectionRig(renderer) {
  const tent = new THREE.Scene();
  tent.background = new THREE.Color(.029, .034, .044);
  const plane = new THREE.PlaneGeometry();
  function panel(x, y, z, w, h, rgb, roll = 0) {
    const card = new THREE.Mesh(plane, new THREE.ShaderMaterial({
      uniforms:{radiance:{value:new THREE.Vector3(...rgb)}},
      vertexShader:`
        varying vec2 v;
        void main(){
          v = 2. * uv - 1.;
          gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.);
        }`,
      fragmentShader:`
        varying vec2 v;
        uniform vec3 radiance;
        void main(){
          vec2 edge = 1. - smoothstep(vec2(.66), vec2(1.), abs(v));
          gl_FragColor = vec4(radiance * edge.x * edge.y * (.86 - .14 * v.y), 1.);
        }`,
    }));
    card.position.set(x, y, z);
    card.lookAt(0, 0, 0);
    card.rotateZ(roll);
    card.scale.set(w, h, 1);
    tent.add(card);
  }
  // A broad silk from high camera left, a cool right kicker and two long
  // skimmers. Narrow gaps between cards give the alloy a dark return edge.
  panel(-2.7, 3.8, 2.3, 4.1, 3.4, [11.8, 11.5, 11.1], -.24);
  panel(2.7, 2.4, -2.3, 1.3, 4.5, [9, 10.8, 13.9], -.18);
  panel(-.7, 1.05, -3.1, 4.15, .28, [15, 17, 20], .085);
  panel(1.3, 3.5, .8, .55, 4.2, [8, 8.5, 9.8], .32);
  panel(-3.1, .7, -.9, .8, 3.4, [6.5, 7.4, 8.7]);
  panel(3.1, .6, .6, .43, 4.1, [5.8, 6.6, 7.9]);
  // The two low cards are deliberately wide. Their reflections run through
  // both mating faces as the camera travels, without tinting the plastic.
  panel(-.8, -.9, 3.2, 3.45, 1.8, [2.25, 2.31, 2.4], -.22);
  panel(.4, -.8, -3.3, 3.7, 1.4, [2.5, 2.6, 2.8], .17);
  panel(.8, 1.2, 3.1, 3.8, .36, [5.5, 5.7, 6.2], -.06);
  panel(0, -3, 0, 8, 7, [.32, .34, .39]);
  const generator = new THREE.PMREMGenerator(renderer);
  const texture = generator.fromScene(tent, .024, .1, 20, {size:256}).texture;
  generator.dispose();
  plane.dispose();
  for (const card of tent.children) card.material.dispose();
  return texture;
}

// Opaque seamless sweep in display space, independent of AgX exposure.
// The shadow is an analytic penumbra below the projected assembly silhouette,
// so high-angle macro shots can move it off screen without a visible floor edge.
function sweep() {
  const mesh = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), new THREE.ShaderMaterial({
    uniforms:{foot:{value:new THREE.Vector3()}, level:{value:1}},
    toneMapped:false, depthWrite:false, depthTest:false,
    vertexShader:`
      varying vec2 coord;
      void main(){
        coord = uv;
        gl_Position = vec4(position.xy, 0., 1.);
      }`,
    fragmentShader:`
      uniform vec3 foot;
      uniform float level;
      varying vec2 coord;
      void main(){
        vec2 uv = coord - vec2(.46,.49);
        vec2 d = (coord - foot.xy) / vec2(foot.z, .052);
        float shadow = .39 * exp(-dot(d,d)) + .22 * exp(-.37 * dot(d,d));
        float pool = exp(-dot(uv * vec2(2.08,1.58),uv * vec2(2.08,1.58)));
        float bounce = exp(-20. * (uv.y + .32) * (uv.y + .32));
        vec3 sweep = vec3(.095,.099,.112) + pool * vec3(.204,.204,.206) + .029 * bounce;
        // A sub-code-value stationary dither suppresses contouring in the sweep.
        float dither = fract(52.982 * fract(dot(gl_FragCoord.xy, vec2(.06711, .00584)))) - .5;
        gl_FragColor = vec4(sweep * level * (1. - shadow) + dither / 255., 1.);
      }`,
  }));
  mesh.frustumCulled = false;
  mesh.renderOrder = -1000;
  return mesh;
}

// Called after studio.light() and shading.update(), before each render. The
// original rig remains the default for the viewer, inspections and orbit360.
export function noir(renderer, scene) {
  const original = scene.environment;
  const rotation = scene.environmentRotation.clone();
  const exposure = renderer.toneMappingExposure;
  const footprints = scene.children.filter(o => o.material?.uniforms?.mask && o.material.uniforms.blur);
  const lights = scene.children.filter(o => o.isDirectionalLight);
  const positions = lights.map(l => l.position.clone());
  let backdrop, reflections, enabled = false;
  const fill = new THREE.PointLight(0xeef6ff);
  return ({active, camera, boxes, clock = 0, progress = 0, light = 1, shot}) => {
    if (!active) {
      if (enabled) {
        backdrop.visible = false;
        scene.remove(fill);
        scene.environment = original;
        scene.environmentRotation.copy(rotation);
        renderer.toneMappingExposure = exposure;
        lights.forEach((l, i) => l.position.copy(positions[i]));
        enabled = false;
      }
      return;
    }
    if (!backdrop) {
      reflections = reflectionRig(renderer);
      backdrop = sweep();
      scene.add(backdrop);
    }
    if (!enabled) scene.add(fill);
    enabled = backdrop.visible = true;
    for (const plane of footprints) plane.visible = false;
    // Absolute phase makes resumed segments identical and the cut seamless.
    // Dampen reflection travel near reading holds without a history-dependent
    // filter. The same normalized time evaluates identically on seek/resume.
    const damp=(start,end)=>{
      const t=Math.min(1,Math.max(0,(clock-start)/(end-start)));
      return t*t*t*(10+t*(-15+6*t));
    };
    const locked=damp(.545,.633)-damp(.80,.90);
    const face=damp(.155,.226)-damp(.335,.423);
    // The arc presets have no reading holds. A small continuous sweep
    // keeps reflections moving with the lens and loops without a light cut.
    const continuous=shot==='arc' || shot==='exploded-orbit';
    const phase = 2 * Math.PI * (continuous ? .13*Math.sin(2*Math.PI*clock)
      : clock+locked*(2/3-clock)+face*(.28-clock));
    const pan = Math.sin(phase), glide = Math.sin(phase * 2);
    // A near-field fill sweeps across otherwise flat, parallel end panels.
    // Keep it outside the current assembly, and scale power with distance
    // squared so moving groups cannot intercept it or cause exposure spikes.
    const view = camera.getWorldDirection(new THREE.Vector3());
    const az = Math.atan2(view.x, -view.z) - .56 * Math.cos(2 * phase + .36);
    const target = new THREE.Box3();
    for (const {box} of boxes) target.union(box);
    const span = target.getSize(new THREE.Vector3()).length();
    target.getCenter(fill.position);
    fill.position.addScaledVector(new THREE.Vector3(Math.sin(az), .18 + .075 * glide, Math.cos(az)), span * .86);
    fill.intensity = .33 * (1 - .4 * Math.max(0, view.z)) * span * span * light * light;
    scene.environment = reflections;
    scene.environmentRotation.y = .34 * pan + .15 * glide;
    scene.environmentIntensity = (.78 + .03 * progress) * light;
    renderer.toneMappingExposure = 1.22;
    const [key, rim] = lights;
    key.position.set(-2.65 + 1.25 * glide, 3.1, 3.7);
    key.intensity = (1.5 - .38 * progress) * light * light;
    rim.position.set(2.25 + 1.56 * pan, 2.45, -3.5);
    rim.intensity = .94 + .23 * light;

    camera.updateMatrixWorld();
    let left = Infinity, right = -Infinity, bottom = Infinity;
    for (const {vertices} of boxes) for (const p of vertices) {
      const {x,y} = p.clone().project(camera);
      left = Math.min(left, x);
      right = Math.max(right, x);
      bottom = Math.min(bottom, y);
    }
    const {foot, level} = backdrop.material.uniforms;
    foot.value.set(.5 + .25 * (left + right), .5 + .5 * bottom - .041, .17 * (right - left));
    level.value = .63 + .37 * light;
  };
}
