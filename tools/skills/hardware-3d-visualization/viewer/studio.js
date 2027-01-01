import * as THREE from 'three';

const {Vector3, Color} = THREE;

// Linear HDR panels in a studio. The floor card returns light to the front
// of metal parts. The cards only enter the specular/diffuse environment map.
export function studio(renderer, {closed = 'studio', open = 'exploded', photography} = {}) {
  const scene = new THREE.Scene(), tent = new THREE.Scene();
  const product = photography !== 'engineering';
  tent.background = product ? new Color(.165, .18, .205) : new Color(.11, .123, .14);
  const plane = new THREE.PlaneGeometry();
  function panel([x, y, z], width, height, rgb) {
    const card = new THREE.Mesh(plane, new THREE.MeshBasicMaterial({color:new Color(...rgb)}));
    card.position.set(x, y, z);
    card.lookAt(0, 0, 0);
    card.scale.set(width, height, 1);
    tent.add(card);
  }
  panel([-2, 3.4, 2.5], 3.1, 2.7, [12, 11.6, 11.1]); // left softbox
  panel([.3, .65, 3], 2.8, .49, [5.2, 5.1, 5]);     // front strip
  // A broad bounce, below the strip, gives a soft highlight to recessed metal.
  if (product) panel([-.65, -.56, 3], 3.56, 1.48, [2.34, 2.38, 2.44]);
  else panel([-.9, -.5, 3], 2.3, 1.15, [1.85, 1.86, 1.9]);
  panel([2.3, 1.6, -1.6], .89, 3.4, [4.5, 5, 5.6]);
  panel([-2.35, 3.5, -2.6], 3.5, 1.25, [9.4, 9.6, 9.75]);
  panel([-1.7, .9, -3.1], 4.5, 2.2, product ? [.062, .07, .082] : [.025, .026, .03]); // board flag
  // Keep the grazing edge of the lid bright without lifting every dark part.
  if (product) panel([-1.7, 1.56, -2.4], 2.1, 1.38, [2.7, 2.8, 2.95]);
  panel([-1.3, 3.5, -1], 1.4, 2.6, [4.4, 4.55, 4.7]);
  panel([2.3, 1.9, 2.6], .93, 3, [5, 5.2, 5.5]);
  panel([0, -2, 0], 10, 9, [.86, .87, .89]);
  if (product && photography !== 'precision') {
    // The orbit sees both mating faces. A low rear bounce reaches recessed
    // terminals; the high ribbon reflects in the lid at grazing incidence.
    panel([.48, -.64, -2.65], 3.16, 1.14, [1.64, 1.66, 1.7]);
    panel([.34, 1.06, -2.56], 3.44, .36, [4.7, 4.95, 5.3]);
    // Stagger the stripboxes so their reflections sweep the side walls at
    // different azimuths. All four cards are baked into the same PMREM.
    panel([-2.85, .38, -.48], .54, 2.76, [4.8, 4.9, 5.05]);
    panel([2.82, .76, .52], .43, 2.58, [3.8, 3.95, 4.15]);
  }
  if (photography === 'precision') {
    // Slim specular edges at the rib crowns and a dark reflection in the channels.
    panel([1.85, 3.2, .25], .38, 4.6, [10.8, 11.8, 13.4]);
    panel([3.7, .3, .3], 1.35, 2.6, [.068, .075, .085]);
    panel([.45, .38, 3.4], 4.2, .24, [3.7, 3.9, 4.25]);
  }
  const generator = new THREE.PMREMGenerator(renderer);
  scene.environment = generator.fromScene(tent, .035, .1, 20, {size:128}).texture;
  generator.dispose();
  plane.dispose();
  for (const card of tent.children) card.material.dispose();
  const key = new THREE.DirectionalLight(0xfff6eb);
  key.position.set(-2, 3.5, 3);
  const rim = new THREE.DirectionalLight(0xe2efff);
  rim.position.set(3, 2.8, -4);
  scene.add(key, rim);
  const profiles = {studio:[.97, .98, .45], exploded:[.88, 1.55, .74], engineering:[1.18, .4, .35]};
  if (photography === 'precision') {
    profiles.studio = [.89, .93, .71];
    profiles.exploded = [.85, 1.54, .81];
  } else if (product) {
    profiles.studio = [.91, 1, .76];
    profiles.exploded = [.84, 1.5, .83];
  }
  function light(progress) {
    const [env, front, back] = profiles[closed].map((v, i) => THREE.MathUtils.lerp(v, profiles[open][i], progress));
    scene.environmentIntensity = env;
    key.intensity = front;
    rim.intensity = back;
  }
  return {scene, light};
}

function volume(bytes, x, y, z, format = THREE.RedFormat) {
  const map = new THREE.Data3DTexture(bytes, x, y, z);
  map.format = format;
  map.magFilter = THREE.LinearFilter;
  map.minFilter = THREE.LinearMipmapLinearFilter;
  map.generateMipmaps = true;
  map.needsUpdate = true;
  return map;
}

// Rasterize a thin shell once per rigid group. Sampling coarse mip levels
// along the surface normal gives stable local occlusion without screen-space
// halos, a costly per-frame depth pass, or a baked image of one camera angle.
function bake(root, resolution) {
  const box = new THREE.Box3().setFromObject(root);
  const size = box.getSize(new Vector3());
  const unit = Math.max(...size) / resolution;
  const origin = box.min.clone().addScalar(-12 * unit);
  const dims = size.divideScalar(unit).ceil().addScalar(24);
  const cells = new Uint8Array(dims.x * dims.y * dims.z);
  const a = new Vector3(), b = new Vector3(), c = new Vector3();
  const start = new Vector3(), end = new Vector3(), step = new Vector3();
  root.traverse(mesh => {
    if (!mesh.isMesh) return;
    const {index, attributes:{position}} = mesh.geometry;
    const read = (v, i) => v.fromBufferAttribute(position, index ? index.getX(i) : i)
      .applyMatrix4(mesh.matrixWorld).sub(origin).divideScalar(unit);
    for (let i = 0; i < (index ?? position).count; i += 3) {
      read(a, i);
      read(b, i + 1);
      read(c, i + 2);
      // Use the shortest side for scan lines, especially on narrow bevels.
      const ab = a.distanceTo(b), bc = b.distanceTo(c), ca = c.distanceTo(a);
      const [p, q, r] = ab <= bc && ab <= ca ? [a, b, c] : bc <= ca ? [b, c, a] : [c, a, b];
      const rows = Math.max(1, Math.ceil(Math.min(ab, bc, ca) * 1.5));
      for (let j = 0; j <= rows; j++) {
        start.lerpVectors(p, q, j / rows);
        end.copy(r);
        const n = Math.max(1, Math.ceil(start.distanceTo(end) * 1.5));
        step.subVectors(end, start).divideScalar(n);
        for (let k = 0; k <= n; k++) {
          cells[(start.x | 0) + dims.x * ((start.y | 0) + dims.y * (start.z | 0))] = 255;
          start.add(step);
        }
      }
    }
  });
  return {field:volume(cells, ...dims), unit, origin, dims, box};
}

// Project actual underside geometry onto the floor. Higher details cast a
// broader, lighter shadow. Only the lowest groups contribute at each pose.
function footprint({field, dims:{x:w, y:h, z:d}, box, unit}) {
  const pad = Math.ceil(Math.max(w, d) * .5);
  const width = w + 2 * pad, depth = d + 2 * pad;
  const pixels = new Uint8Array(width * depth);
  for (let z = 0; z < d; z++) for (let x = 0; x < w; x++) {
    for (let y = 12; y < h; y++) {
      if (!field.image.data[x + w * (y + h * z)]) continue;
      pixels[x + pad + width * (z + pad)] = 255 * Math.exp(-(y - 12) / (w * .14));
      break;
    }
  }
  const mask = new THREE.DataTexture(pixels, width, depth, THREE.RedFormat);
  mask.generateMipmaps = mask.needsUpdate = true;
  mask.minFilter = THREE.LinearMipmapLinearFilter;
  const material = new THREE.ShaderMaterial({
    transparent:true, depthWrite:false,
    uniforms:{mask:{value:mask}, strength:{value:1}, blur:{value:Math.log2(Math.max(w,d) / 240)}},
    vertexShader:`
      varying vec2 coord;
      void main() {
        coord = vec2(uv.x, 1. - uv.y);
        gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.);
      }`,
    fragmentShader:`
      uniform sampler2D mask;
      uniform float strength, blur;
      varying vec2 coord;
      void main() {
        float near = textureLod(mask, coord, 2.9 + blur).r;
        float mid = textureLod(mask, coord - vec2(.012), 4.65 + blur).r;
        float far = textureLod(mask, coord - vec2(.042), 5.65 + blur).r;
        gl_FragColor = vec4(.065, .092, .13, strength * (.34 * near + .23 * mid + .18 * far));
      }`,
  });
  const plane = new THREE.Mesh(new THREE.PlaneGeometry(width * unit, depth * unit), material);
  plane.rotation.x = -Math.PI / 2;
  box.getCenter(plane.position);
  return plane;
}

function grainTexture() {
  const data = new Uint8Array(64 ** 3 * 4);
  let seed = 137;
  for (let i = 0; i < data.length; i++) {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
    data[i] = seed >>> 24;
  }
  const noise = volume(data, 64, 64, 64, THREE.RGBAFormat);
  noise.wrapS = noise.wrapT = noise.wrapR = THREE.RepeatWrapping;
  return noise;
}

// Share the grids already baked for local AO. Sample only other rigid groups,
// in their translated coordinates. AABB distance is just a cheap early-out;
// attenuation within that bound comes from the actual triangulated surfaces.
function gap(a, b) {
  const axis = key => Math.max(0, a.min[key] - b.max[key], b.min[key] - a.max[key]);
  return Math.hypot(axis('x'), axis('y'), axis('z'));
}

const neighbourShader = `
  float neighbour(highp sampler3D field, vec3 origin, vec4 dimensions, float weight,
                  vec3 point, vec3 normalWorld) {
    if (weight <= 0.) return 0.;
    vec3 cell = (point - origin) * dimensions.w;
    if (any(lessThan(cell, vec3(3.))) || any(greaterThan(cell, dimensions.xyz - 3.))) return 0.;
    vec3 inv = 1. / dimensions.xyz;
    float closest = textureLod(field, (cell + normalWorld * .85) * inv, 1.).r;
    float nearby = textureLod(field, (cell + normalWorld * 2.6) * inv, 2.).r;
    return weight * (1.65 * closest + 1.1 * nearby);
  }
`;

function surface(original, {field, unit, origin, dims, peers}, noise, finish = {}, product) {
  const {grain = 1, spread = 0, depth = 0, stretch = [1,1,1], mottle = 0,
    pitch = 0, anisotropy = 0, coat = 0, coatRoughness = .3} = finish;
  const material = coat || anisotropy ? new THREE.MeshPhysicalMaterial({
    name:original.name, color:original.color, metalness:original.metalness, roughness:original.roughness,
    side:original.side, clearcoat:coat, clearcoatRoughness:coatRoughness, anisotropy,
  }) : original.clone();
  if (finish.roughness != null) material.roughness = finish.roughness;
  const frequency = new Vector3(stretch[0], stretch[2], stretch[1]).multiplyScalar(2200 / (64 * grain));
  material.customProgramCacheKey = () => 'studio-' + peers.length;
  material.onBeforeCompile = shader => {
    Object.assign(shader.uniforms, {
      occluders:{value:field}, gridMin:{value:origin}, voxel:{value:unit}, gridSize:{value:dims},
      noiseMap:{value:noise}, frequency:{value:frequency}, spread:{value:spread}, bump:{value:.28 * depth / grain},
      brushAxis:{value:new Vector3(...(finish.brushAxis ?? [0,0,0])).normalize()},
      turnPitch:{value:pitch * .001}, largeScale:{value:mottle ? 1000 / (64 * mottle) : 0},
      // Keep contact edges defined while reducing broad halos around sockets.
      aoDensity:{value:product ? new THREE.Vector4(2.65, 2.15, .62, .68) : new THREE.Vector4(2.2, 3.8, 5, 1)},
      bounce:{value:product ? .085 : 0},
    });
    // Statically named slots also work on WebGL 2 drivers that do not support
    // indexing sampler arrays with a loop variable.
    let declarations = '', samples = '';
    peers.forEach(({other, weight}, i) => {
      shader.uniforms['otherMap' + i] = {value:other.field};
      shader.uniforms['otherMin' + i] = {value:other.origin};
      shader.uniforms['otherSize' + i] = {value:new THREE.Vector4(...other.dims, 1 / other.unit)};
      shader.uniforms['weight' + i] = weight;
      declarations += `
        uniform highp sampler3D otherMap${i};
        uniform vec3 otherMin${i};
        uniform vec4 otherSize${i};
        uniform float weight${i};
      `;
      samples += `
        sharedAO = max(sharedAO, neighbour(otherMap${i}, otherMin${i}, otherSize${i},
          weight${i}, samplePos, dir));
      `;
    });
    // The last projection row defines both the position on screen and
    // the viewing ray used by the PBR specular lobe. Keep these in sync
    // as the perspective origin recedes to the orthographic limit.
    const lighting=THREE.ShaderChunk.lights_fragment_begin.replace(
      'normalize( vViewPosition )',
      'normalize(lensWeights.x * vViewPosition + vec3(0.,0.,lensWeights.y))');
    shader.fragmentShader=shader.fragmentShader.replace('#include <lights_fragment_begin>',lighting);
    const varyings = 'varying vec2 lensWeights; varying vec3 samplePos, partPos;\n';
    shader.vertexShader = varyings + shader.vertexShader.replace('#include <begin_vertex>', `
      #include <begin_vertex>
      lensWeights = vec2(-projectionMatrix[2][3],projectionMatrix[3][3]);
      partPos = transformed;
      samplePos = (modelMatrix * vec4(transformed, 1.)).xyz;`);
    shader.fragmentShader = varyings + declarations + neighbourShader + `
      uniform highp sampler3D occluders, noiseMap;
      uniform vec3 gridMin, gridSize, frequency, brushAxis;
      uniform vec4 aoDensity;
      uniform float bounce;
      uniform float voxel, spread, bump, turnPitch, largeScale;
    ` + shader.fragmentShader.replace('#include <normal_fragment_maps>', `
      #include <normal_fragment_maps>
      vec3 local = samplePos - gridMin;
      vec3 dir = inverseTransformDirection(normal, viewMatrix);
      vec3 st = (local / voxel) / gridSize;
      vec3 ray = dir / gridSize;
      float contact = textureLod(occluders, st + 1.85 * ray, 1.).r;
      float cavity = textureLod(occluders, st + 3.2 * ray, 2.).r;
      float broad = textureLod(occluders, st + 6. * ray, 3.).r;
      float sharedAO = 0.;
      ${samples}
      // Emphasise the seating edge rather than painting dark halos across
      // the face. Simulate the indirect fill that a white sweep returns.
      float occlusion = mix(bounce, 1., exp2(-dot(aoDensity, vec4(contact, cavity, broad, sharedAO))));
      if (spread + bump > 0.) {
        // Object coordinates and derivatives keep grain locked to the part.
        // Blend to mean roughness before individual texels begin to alias.
        vec3 uvw = partPos * frequency;
        vec3 dx = dFdx(uvw), dy = dFdy(uvw);
        float pixels = max(length(dx), length(dy)) * 64.;
        vec3 micro = textureGrad(noiseMap, uvw, dx * 1.25, dy * 1.25).rgb - .5;
        micro *= 1. - smoothstep(.45, 1.8, pixels);
        roughnessFactor += micro.x * spread;
        normal = normalize(normal + mat3(viewMatrix) * micro * bump);
      }
      if (largeScale > 0.) {
        roughnessFactor += (texture(noiseMap, partPos * largeScale).a - .5) * .039;
      }
      #ifdef USE_ANISOTROPY
        vec3 axis = brushAxis;
        float groove = 0.;
        if (turnPitch > 0.) {
          float radius = length(partPos.xy);
          vec3 radial = radius < .00001 ? vec3(1.,0.,0.) : vec3(partPos.xy / radius, 0.);
          axis = abs(dir.z) > .7 ? radial : vec3(0., 0., 1.);
          float phase = mix(partPos.z, radius, step(.7, abs(dir.z))) / turnPitch;
          float visible = smoothstep(.00012, .0004, radius) * (1. - smoothstep(.18, .48, fwidth(phase)));
          groove = visible * sin(6.2831853 * phase);
        }
        // Project the brush direction into the tangent plane. Use a stable
        // transverse axis on end faces normal to the brush and on caps.
        if (abs(dot(axis,dir)) > .985 || dot(axis,axis) < .01) {
          axis = abs(dir.x) < .85 ? vec3(1.,0.,0.) : vec3(0.,1.,0.);
        }
        axis = normalize(axis - dir * dot(axis, dir));
        vec3 tangentAxis = mat3(viewMatrix) * axis;
        normal = normalize(normal + tangentAxis * groove * .024);
        roughnessFactor += groove * .044;
        vec3 bitangentAxis = normalize(cross(normal, tangentAxis));
        tbn = mat3(cross(bitangentAxis, normal), bitangentAxis, normal);
      #endif
      roughnessFactor = clamp(roughnessFactor, .06, 1.);
    `).replace('#include <aomap_fragment>', `
      #include <aomap_fragment>
      reflectedLight.indirectDiffuse *= occlusion;
      reflectedLight.indirectSpecular *= occlusion;
      reflectedLight.directDiffuse *= sqrt(occlusion);
      reflectedLight.directSpecular *= sqrt(occlusion);
      #ifdef USE_CLEARCOAT
        clearcoatSpecularIndirect *= occlusion;
        clearcoatSpecularDirect *= sqrt(occlusion);
      #endif`);
  };
  return material;
}

export function shade(scene, groups, {finishes = {}, photography} = {}, compact = false) {
  const noise = grainTexture();
  // Limit total R8 grid storage including border voxels. An unusually large
  // assembly keeps the largest layers shaded and leaves the others on GLB PBR.
  const capacity = compact ? 12e6 : 40e6;
  const extent = g => Math.max(...g.bounds[1].map((v, i) => v - g.bounds[0][i]));
  const ranked = groups.map((g, index) => ({index, size:extent(g)}))
    .sort((a, b) => b.size - a.size).slice(0, compact ? 12 : 24);
  const resolution = Math.floor(Math.min(compact ? 152 : 224, Math.cbrt(capacity / ranked.length) - 25));
  const grids = ranked.map(({index}) => {
    const grid = bake(groups[index].root, resolution);
    const shadow = footprint(grid);
    scene.add(shadow);
    return {...grid, index, shadow, home:grid.origin.clone(), center:shadow.position.clone()};
  });
  for (const grid of grids) {
    const {root} = groups[grid.index];
    // Freeze neighbours at the assembled pose to prevent slot changes
    // during motion. Groups without close neighbours add no texture reads.
    grid.peers = grids.filter(other => other !== grid && gap(grid.box, other.box) < 9 * other.unit)
      .sort((a, b) => gap(grid.box, a.box) - gap(grid.box, b.box))
      .slice(0, compact ? 3 : 4).map(other => ({other, weight:{value:0}}));
    const materials = new Map();
    root.traverse(mesh => {
      if (!mesh.isMesh) return;
      const original = mesh.material;
      if (!materials.has(original)) {
        materials.set(original, surface(original, grid, noise, finishes[original.name], photography !== 'engineering'));
      }
      mesh.material = materials.get(original);
    });
  }
  function update(boxes, floor) {
    let peers = 0;
    for (const grid of grids) {
      const {shift, box} = boxes[grid.index];
      grid.origin.copy(grid.home).add(shift);
      const {shadow} = grid;
      shadow.position.copy(grid.center).add(shift);
      shadow.position.y = floor - .25 * grid.unit;
      const height = grid.box.min.y + shift.y - floor;
      shadow.material.uniforms.strength.value = Math.exp(-height / (grid.unit * 8));
      shadow.visible = shadow.material.uniforms.strength.value > .005;
      for (const {other, weight} of grid.peers) {
        const distance = gap(box, boxes[other.index].box) / other.unit;
        weight.value = 1 - THREE.MathUtils.smoothstep(distance, 2, 9);
        if (weight.value > 0) peers++;
      }
    }
    return peers;
  }
  return {update, bytes:grids.reduce((bytes, g) => bytes + g.field.image.data.byteLength, 0)};
}
