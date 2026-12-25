/* Shared semantic contract for architecture-diagram v2; works in Node and browsers. */
(function (root) {
  'use strict';
  const enums = {
    scope: ['system', 'subsystem'], view: ['layered', 'dataflow'],
    exampleKind: ['layout-specimen', 'platform-skeleton', 'verified-architecture'],
    sourceKind: ['layout', 'technical'],
    colorMode: ['technical', 'origin', 'responsibility'],
    responsibilityBasis: ['development', 'delivery', 'integration', 'maintenance'],
    container: ['domain', 'layer', 'process', 'group', 'hypervisor', 'hardware-region'],
    domainType: ['os', 'vm', 'soc', 'mcu', 'tee'],
    deploymentProfile: ['single-domain', 'multi-domain', 'virtualized-soc'],
    platform: ['android', 'qnx', 'linux', 'other'],
    layerRole: ['applications', 'framework-api', 'client-api', 'system-services', 'services', 'native-services', 'native-libraries', 'runtime', 'hal', 'platform-adaptation', 'resource-managers', 'user-drivers', 'kernel', 'firmware', 'hardware'],
    entityType: ['subsystem', 'process', 'script', 'library', 'class', 'interface', 'kernel-interface', 'driver', 'hardware', 'memory', 'firmware', 'runtime'],
    executionContext: ['userspace', 'kernel', 'hypervisor', 'firmware'],
    relation: ['dependency', 'call', 'launch', 'ipc', 'read', 'write', 'transfer', 'notification', 'configuration'],
    origin: ['oem', 'native', 'vendor', 'unknown'],
    category: ['oem', 'tier1', 'soc-vendor', 'os-vendor', 'other'],
    paletteKey: ['blue', 'green', 'amber', 'purple', 'cyan', 'orange', 'pink', 'indigo'],
    side: ['top', 'bottom', 'left', 'right']
  };
  const fields = {
    model: 'version meta canvas deployment sources parties containers nodes edges junctions',
    meta: 'id title subtitle description scope view colorMode responsibilityBasis specimen exampleKind textScale',
    deployment: 'profile soc vms hypervisor hardware tee independent evidence domain excerpt',
    source: 'id title locator kind', party: 'id label category paletteKey',
    container: 'id kind title subtitle parent x y w h domainType platform order role hosts evidence',
    node: 'id entityType canonicalName description parent processRef x y w h origin responsibleParty configured evidence resourceId interfacePath moduleName executionContext layerRole',
    edge: 'id from to relation mechanism label fromSide toSide fromOffset toOffset keepAnchor anchorReason via labelPosition evidence dataKind',
    junction: 'id edges'
  };
  const categoryPalette = {oem: 'blue', tier1: 'amber', 'soc-vendor': 'purple', 'os-vendor': 'green', other: 'cyan'};
  // Technical role is independent of caller-supplied numeric order and implementation language.
  // Equal ranks permit peers, e.g. Android native libraries and ART, or QNX services and drivers.
  const roleRanks = {
    android: {applications: 0, 'framework-api': 1, 'client-api': 1, 'system-services': 2, services: 2, 'native-services': 3, 'native-libraries': 3, runtime: 3, hal: 4, 'platform-adaptation': 4, kernel: 5, firmware: 6, hardware: 7},
    qnx: {applications: 0, 'client-api': 1, 'framework-api': 1, 'system-services': 2, services: 2, 'resource-managers': 2, 'user-drivers': 2, kernel: 3, firmware: 4, hardware: 5},
    linux: {applications: 0, 'framework-api': 1, 'client-api': 1, 'system-services': 2, services: 2, 'platform-adaptation': 3, hal: 3, 'resource-managers': 3, 'user-drivers': 3, kernel: 4, firmware: 5, hardware: 6},
    other: {applications: 0, 'framework-api': 1, 'client-api': 1, 'system-services': 2, services: 2, 'native-libraries': 2, runtime: 2, 'resource-managers': 2, 'user-drivers': 3, 'platform-adaptation': 3, hal: 3, kernel: 4, firmware: 5, hardware: 6}
  };
  const nonSoftware = new Set(['hardware', 'memory']);
  const object = x => x !== null && typeof x === 'object' && !Array.isArray(x);
  const nonempty = x => typeof x === 'string' && x.trim().length > 0;
  const finite = x => typeof x === 'number' && Number.isFinite(x);
  const identifier = x => nonempty(x) && /^[A-Za-z_][A-Za-z0-9_.$:+/@-]*$/.test(x);
  const displayName = node => node.entityType === 'kernel-interface' ? `${node.interfacePath} · ${node.moduleName}` : node.canonicalName;
  const edgeType = edge => ({dependency: 'dependency', call: 'control', launch: 'control', ipc: 'control', read: 'data', write: 'data', transfer: 'data', notification: 'notification', configuration: 'config'})[edge.relation];

  // Cross-layer placement must leave the actual owner visible in exported HTML.
  function displayDescription(node, containers, nodes) {
    if (!node.processRef) return node.description;
    for (let parent = containers.get(node.parent); parent; parent = containers.get(parent.parent)) {
      if (parent.id === node.processRef) return node.description;
    }
    const owner = containers.get(node.processRef)?.title || nodes.get(node.processRef)?.canonicalName;
    return owner ? [node.description, 'In ' + owner].filter(Boolean).join(' · ') : node.description;
  }

  function validateModel(model, {phase = 'full'} = {}) {
    const errors = [], warnings = [];
    const error = (code, message) => errors.push({code, message});
    const warn = (code, message) => warnings.push({code, message});
    const result = () => ({ok: errors.length === 0, errors, warnings});
    const geometry = phase === 'full';
    if (!geometry && phase !== 'semantic') {
      error('validation-phase', 'Validation phase must be full or semantic.');
      return result();
    }
    const keys = (item, kind, location) => {
      if (!object(item)) {error('object', `${location} must be an object.`); return false;}
      const allowed = fields[kind].split(' ');
      for (const key of Object.keys(item)) if (!allowed.includes(key)) error('unknown-field', `${location}.${key} is not a v2 field.`);
      return true;
    };
    const choice = (value, name, location, optional = false) => {
      if (optional && value === undefined) return;
      if (!enums[name].includes(value)) error('enum', `${location} must be one of: ${enums[name].join(', ')}.`);
    };
    const english = (value, location, required = false) => {
      if (value === undefined && !required) return;
      if (!nonempty(value)) {error('text', `${location} must be nonempty text.`); return;}
      // A language detector cannot establish English. This catches common accidental CJK labels.
      if (/[\u2e80-\u9fff\uac00-\ud7af\uf900-\ufaff\u3040-\u30ff]/u.test(value)) error('english', `${location} must use English diagram text.`);
      if (/[\r\n]/.test(value)) error('text-line', `${location} must be a single logical line; wrapping is measured by the renderer.`);
    };
    if (!keys(model, 'model', 'model')) return result();
    if (model.version !== 2) error('version', 'Model version must be 2.');
    if (!keys(model.meta, 'meta', 'meta')) return result();
    const meta = model.meta;
    if (!nonempty(meta.id) || !/^[a-z][a-z0-9-]*$/.test(meta.id)) error('id', 'meta.id must be a lower-case kebab identifier.');
    ['title', 'subtitle', 'description'].forEach(k => english(meta[k], `meta.${k}`, k === 'title'));
    ['scope', 'view', 'colorMode'].forEach(k => choice(meta[k], k, `meta.${k}`));
    if (meta.textScale !== undefined && (!finite(meta.textScale) || meta.textScale < 1)) error('type-scale', 'meta.textScale must be a finite number at least 1.');
    if (meta.specimen !== undefined && typeof meta.specimen !== 'boolean') error('type', 'meta.specimen must be boolean.');
    choice(meta.exampleKind, 'exampleKind', 'meta.exampleKind', true);
    if (meta.exampleKind !== undefined && (meta.exampleKind === 'layout-specimen') !== (meta.specimen === true)) error('example-kind', 'Only layout-specimen examples must set specimen to true.');
    if (meta.specimen && !/\b(layout|specimen)\b/i.test(meta.title || '')) error('specimen', 'An abstract specimen must identify itself as a layout specimen in its title.');
    if (meta.colorMode === 'responsibility') choice(meta.responsibilityBasis, 'responsibilityBasis', 'meta.responsibilityBasis');
    else if (meta.responsibilityBasis !== undefined) error('color-mode', 'responsibilityBasis applies only to responsibility mode.');
    if (geometry && (!object(model.canvas) || !finite(model.canvas.width) || !finite(model.canvas.height) || model.canvas.width <= 0 || model.canvas.height <= 0)) error('canvas', 'canvas needs positive finite width and height.');
    if (object(model.canvas)) for (const key of Object.keys(model.canvas)) if (!['width', 'height'].includes(key)) error('unknown-field', `canvas.${key} is not a v2 field.`);
    const arrays = {};
    for (const field of ['sources', 'parties', 'containers', 'nodes', 'edges', 'junctions']) {
      const optional = ['parties', 'junctions'].includes(field);
      if (!Array.isArray(model[field]) && !(optional && model[field] === undefined)) error('array', `${field} must be an array.`);
      arrays[field] = Array.isArray(model[field]) ? model[field] : [];
    }
    if (!arrays.nodes.length) error('empty-model', 'A diagram must contain at least one node.');
    if (!arrays.containers.length) error('empty-model', 'A diagram must contain at least one container.');
    const maps = {};
    for (const [plural, kind] of [['sources', 'source'], ['parties', 'party'], ['containers', 'container'], ['nodes', 'node'], ['edges', 'edge']]) {
      maps[plural] = new Map();
      arrays[plural].forEach((item, i) => {
        const location = `${plural}[${i}]`;
        if (!keys(item, kind, location)) return;
        if (!nonempty(item.id) || !/^[A-Za-z][A-Za-z0-9_-]*$/.test(item.id)) error('id', `${location}.id must be a stable identifier.`);
        else if (maps[plural].has(item.id)) error('duplicate-id', `${location}.id duplicates ${item.id}.`);
        else maps[plural].set(item.id, item);
      });
    }
    for (const id of maps.nodes.keys()) if (maps.containers.has(id)) error('duplicate-id', `Node and container ids must be distinct: ${id}.`);
    for (const source of maps.sources.values()) {
      choice(source.kind, 'sourceKind', `source ${source.id}.kind`, true);
      if (!nonempty(source.title)) error('source', `Source ${source.id} needs a title.`);
      if (!nonempty(source.locator)) error('source', `Source ${source.id} needs a URL or repository path locator.`);
      else if (/^\s*(javascript|data):/i.test(source.locator)) error('source', `Source ${source.id} uses an invalid evidence locator.`);
    }
    const evidence = (item, required, label = item.id) => {
      if (item.evidence === undefined && !required) return;
      if (!Array.isArray(item.evidence) || (required && !item.evidence.length)) {error('evidence', `${label} needs nonempty evidence source ids.`); return;}
      for (const ref of item.evidence) if (!nonempty(ref) || !maps.sources.has(ref)) error('evidence-ref', `${label} references an unknown evidence source.`);
      if (required && meta.exampleKind === 'verified-architecture' && !item.evidence.some(ref => maps.sources.get(ref)?.kind === 'technical')) error('technical-evidence', `${label} needs at least one technical source in a verified example.`);
    };
    const ancestors = item => {
      const list = [], seen = new Set([item.id]);
      while (item.parent !== undefined) {
        if (seen.has(item.parent)) {error('parent-cycle', `Containment cycle at ${item.id}.`); break;}
        seen.add(item.parent);
        const parent = maps.containers.get(item.parent);
        if (!parent) {error('parent', `${item.id} has unknown container ${item.parent}.`); break;}
        list.push(parent); item = parent;
      }
      return list;
    };
    const box = item => {
      if (!geometry) return;
      if (!['x', 'y', 'w', 'h'].every(k => finite(item[k])) || item.w <= 0 || item.h <= 0) {error('bounds', `${item.id} needs finite x/y and positive w/h.`); return;}
      if (item.x < 0 || item.y < 0 || item.x + item.w > model.canvas?.width || item.y + item.h > model.canvas?.height) error('canvas-bounds', `${item.id} lies outside the canvas.`);
      const parent = maps.containers.get(item.parent);
      if (parent && (item.x < parent.x || item.y < parent.y || item.x + item.w > parent.x + parent.w || item.y + item.h > parent.y + parent.h)) error('containment', `${item.id} lies outside its parent ${parent.id}.`);
    };
    const validBox = item => geometry && item && ['x', 'y', 'w', 'h'].every(k => finite(item[k])) && item.w > 0 && item.h > 0;
    const aligned = (a, b) => Math.abs(a - b) <= 0.5;
    const platformDomain = item => ancestors(item).find(c => c.kind === 'domain' && c.platform !== undefined);
    for (const c of maps.containers.values()) {
      choice(c.kind, 'container', `container ${c.id}.kind`);
      english(c.title, `${c.id}.title`, true); english(c.subtitle, `${c.id}.subtitle`);
      box(c); ancestors(c); evidence(c, c.kind === 'process' && !meta.specimen);
      if (c.kind === 'process' && !meta.specimen && !identifier(c.title)) error('process-name', `${c.id} must name a real process; put its role in subtitle.`);
      choice(c.domainType, 'domainType', `${c.id}.domainType`, true);
      if (c.domainType !== undefined && c.kind !== 'domain') error('domain-type', `Only domain containers have domainType: ${c.id}.`);
      if (!meta.specimen && c.kind === 'domain' && c.domainType === undefined) error('domain-type', `${c.id} needs an explicit domainType; do not hide deployment identity in an untyped container.`);
      choice(c.platform, 'platform', `${c.id}.platform`, true);
      if (c.platform !== undefined && (c.kind !== 'domain' || !['os', 'vm'].includes(c.domainType))) error('platform', `${c.id}.platform belongs only to an OS or VM domain.`);
      if (!meta.specimen && c.kind === 'domain' && ['os', 'vm'].includes(c.domainType) && c.platform === undefined) error('platform', `${c.id} needs its actual OS platform.`);
      choice(c.role, 'layerRole', `${c.id}.role`, true);
      if (c.role !== undefined && c.kind !== 'layer') error('layer-role', `Only layer containers have role: ${c.id}.`);
      if (c.kind === 'layer') {
        const domain = platformDomain(c);
        if (domain && !meta.specimen && c.role === undefined) error('layer-role', `${c.id} needs a technical role within ${domain.id}.`);
        if (domain && c.role !== undefined && roleRanks[domain.platform] && roleRanks[domain.platform][c.role] === undefined) error('platform-role', `${c.id} uses ${c.role}, which is not a defined technical layer for ${domain.platform}.`);
      }
      if (c.kind === 'layer' && (!Number.isInteger(c.order) || c.order < 0)) error('layer-order', `Layer ${c.id} needs a nonnegative integer order.`);
      if (c.kind !== 'layer' && c.order !== undefined) error('layer-order', `Only layer containers have order: ${c.id}.`);
      if (c.kind !== 'hypervisor' && c.hosts !== undefined) error('hypervisor', `Only hypervisor containers have hosts: ${c.id}.`);
      if (c.kind === 'hypervisor') {
        if (!Array.isArray(c.hosts) || !c.hosts.length || new Set(c.hosts).size !== c.hosts.length) {error('hypervisor-hosts', `${c.id} needs distinct hosted VM domain ids.`); continue;}
        const hosted = c.hosts.map(id => maps.containers.get(id));
        if (hosted.some(vm => !vm || vm.kind !== 'domain' || vm.domainType !== 'vm')) {error('hypervisor-hosts', `${c.id} may host only VM domains.`); continue;}
        if (!geometry) continue;
        const left = Math.min(...hosted.map(v => v.x)), right = Math.max(...hosted.map(v => v.x + v.w));
        if (Math.abs(c.x - left) > 0.5 || Math.abs(c.x + c.w - right) > 0.5) error('hypervisor-span', `${c.id} must align with the combined left/right boundaries of its hosted VMs.`);
        if (c.y < Math.max(...hosted.map(v => v.y + v.h))) error('hypervisor-position', `${c.id} must be below all hosted VMs.`);
        const ancestorsOfHosted = new Set(hosted.flatMap(vm => ancestors(vm).map(a => a.id)));
        for (const other of maps.containers.values()) if (other.kind === 'domain' && !c.hosts.includes(other.id) && !ancestorsOfHosted.has(other.id) && !ancestors(other).some(a => c.hosts.includes(a.id)) && other.x < right && other.x + other.w > left && other.y < c.y) error('hypervisor-scope', `${c.id} spans unrelated domain ${other.id}.`);
      }
    }
    // Deployment is an explicit intent record. Deleting a required object cannot disable its check.
    let deployment;
    if (model.deployment === undefined) {
      if (!meta.specimen) error('deployment-required', 'A real architecture needs an explicit deployment profile before geometry is assigned.');
    } else if (keys(model.deployment, 'deployment', 'deployment')) {
      deployment = model.deployment;
      choice(deployment.profile, 'deploymentProfile', 'deployment.profile');
      if (deployment.excerpt !== undefined && typeof deployment.excerpt !== 'boolean') error('type', 'deployment.excerpt must be boolean.');
      evidence(deployment, (deployment.profile === 'virtualized-soc' || deployment.excerpt === true) && !meta.specimen, 'deployment');
    }
    const actualVMs = [...maps.containers.values()].filter(c => c.kind === 'domain' && c.domainType === 'vm');
    const actualHypervisors = [...maps.containers.values()].filter(c => c.kind === 'hypervisor');
    const excerpt = deployment?.excerpt === true && deployment.profile === 'single-domain' && meta.scope === 'subsystem';
    if ((!meta.specimen || deployment) && (actualVMs.length || actualHypervisors.length) && deployment?.profile !== 'virtualized-soc' && !excerpt) error('deployment-profile', 'VM deployment requires virtualized-soc, except an explicitly evidenced single-domain subsystem excerpt.');
    if (deployment) {
      const ref = (field, kind, domainType, required = false) => {
        const id = deployment[field];
        if (id === undefined && !required) return;
        if (!nonempty(id)) {error('deployment-reference', `deployment.${field} needs a container id.`); return;}
        const c = maps.containers.get(id);
        if (!c || c.kind !== kind || (domainType !== undefined && c.domainType !== domainType)) {error('deployment-reference', `deployment.${field} must reference an existing ${domainType || kind} container.`); return;}
        return c;
      };
      const refs = (field, required = false) => {
        const ids = deployment[field];
        if (ids === undefined && !required) return [];
        if (!Array.isArray(ids) || (required && !ids.length) || ids.some(id => !nonempty(id)) || new Set(ids).size !== ids.length) {error('deployment-reference', `deployment.${field} needs distinct domain ids${required ? ' and must not be empty' : ''}.`); return [];}
        return ids.map(id => {
          const c = maps.containers.get(id);
          if (!c || c.kind !== 'domain') {error('deployment-reference', `deployment.${field} references a missing or non-domain container.`); return;}
          return c;
        }).filter(Boolean);
      };
      const virtual = deployment.profile === 'virtualized-soc';
      if (deployment.excerpt === true) {
        if (!excerpt) error('deployment-excerpt', 'A deployment excerpt requires single-domain and subsystem scope.');
        const domain = ref('domain', 'domain', undefined, true);
        const domains = [...maps.containers.values()].filter(c => c.kind === 'domain');
        if (!domain || !['os', 'vm'].includes(domain.domainType) || domains.length !== 1 || domains[0] !== domain) error('deployment-excerpt', 'An excerpt must contain only its one declared OS/VM domain; no SoC, TEE, MCU or other domain.');
        if (actualHypervisors.length || [...maps.containers.values()].some(c => c.kind === 'hardware-region') || [...maps.nodes.values()].some(n => n.entityType === 'hardware')) error('deployment-excerpt', 'A single-domain excerpt must not claim shared deployment, Hypervisor or physical hardware layout.');
        if (['soc', 'vms', 'hypervisor', 'hardware', 'tee', 'independent'].some(field => deployment[field] !== undefined)) error('deployment-excerpt', 'An excerpt cannot also declare cross-domain or SoC topology.');
        const members = [...maps.nodes.values(), ...[...maps.containers.values()].filter(c => c.kind === 'process' || c.kind === 'layer')];
        for (const item of members) if (domain && !ancestors(item).includes(domain)) error('deployment-excerpt-member', `${item.id} must be inside the declared excerpt domain ${domain.id}.`);
        for (const edge of maps.edges.values()) {
          const a = maps.nodes.get(edge.from), b = maps.nodes.get(edge.to);
          if (a && b && (!ancestors(a).some(c => c.id === domain?.id) || !ancestors(b).some(c => c.id === domain?.id))) error('deployment-excerpt-edge', `${edge.id} is outside the declared single-domain excerpt.`);
        }
      } else if (deployment.domain !== undefined) error('deployment-excerpt', 'deployment.domain is only used by an explicit single-domain excerpt.');
      const soc = ref('soc', 'domain', 'soc', virtual);
      const hypervisor = ref('hypervisor', 'hypervisor', undefined, virtual);
      const hardware = ref('hardware', 'hardware-region', undefined, virtual);
      const tee = ref('tee', 'domain', 'tee');
      const vms = refs('vms', virtual), independent = refs('independent');
      if (deployment.profile === 'single-domain' && [...maps.containers.values()].filter(c => c.kind === 'domain').length > 1) error('deployment-profile', 'single-domain cannot declare multiple domains.');
      if (virtual) {
        if (vms.some(vm => vm.domainType !== 'vm')) error('deployment-vms', 'deployment.vms must contain only VM domains.');
        if (actualVMs.length !== vms.length || actualVMs.some(vm => !vms.includes(vm))) error('deployment-vms', 'deployment.vms must name every VM in this deployment exactly once.');
        const actualTEEs = [...maps.containers.values()].filter(c => c.kind === 'domain' && c.domainType === 'tee');
        if (actualTEEs.some(domain => domain !== tee) || (tee && actualTEEs.length !== 1)) error('deployment-tee', 'A participating TEE must be explicitly declared as deployment.tee.');
        for (const domain of maps.containers.values()) if (domain.kind === 'domain' && domain.domainType === 'mcu' && !independent.includes(domain)) error('deployment-independent', `${domain.id} must be declared as an independent domain outside the SoC.`);
        if (actualHypervisors.length !== 1 || actualHypervisors[0] !== hypervisor) error('deployment-hypervisor', 'virtualized-soc needs the one declared shared Hypervisor.');
        if (hypervisor && (!Array.isArray(hypervisor.hosts) || hypervisor.hosts.length !== vms.length || vms.some(vm => !hypervisor.hosts.includes(vm.id)))) error('deployment-hosts', 'Hypervisor hosts must exactly match deployment.vms.');
        for (const child of [...vms, hypervisor, hardware, tee].filter(Boolean)) if (soc && child.parent !== soc.id) error('deployment-parent', `${child.id} must be a direct child of the declared SoC.`);
        const positionedVMs = vms.filter(validBox).sort((a, b) => a.x - b.x);
        for (let i = 1; i < positionedVMs.length; i++) {
          if (!aligned(positionedVMs[i].y, positionedVMs[0].y)) error('deployment-vm-alignment', 'VM domains must be side by side with aligned tops.');
          if (positionedVMs[i - 1].x + positionedVMs[i - 1].w > positionedVMs[i].x) error('deployment-vm-overlap', 'VM domains must not overlap horizontally or be stacked vertically.');
        }
        if (validBox(hardware)) {
          const above = [...positionedVMs, hypervisor, tee].filter(validBox);
          if (above.some(c => hardware.y < c.y + c.h)) error('deployment-hardware-position', 'Shared Hardware must be below the VMs, Hypervisor and any participating TEE.');
          const span = [...positionedVMs, tee].filter(validBox);
          if (span.length && (hardware.x > Math.min(...span.map(c => c.x)) + 0.5 || hardware.x + hardware.w < Math.max(...span.map(c => c.x + c.w)) - 0.5)) error('deployment-hardware-span', 'Shared Hardware must cover the combined horizontal extent of the VM and TEE regions.');
        }
        if (validBox(tee) && positionedVMs.length && validBox(hypervisor)) {
          if (tee.x + tee.w > positionedVMs[0].x || !aligned(tee.y, positionedVMs[0].y) || !aligned(tee.y + tee.h, hypervisor.y + hypervisor.h)) error('deployment-tee-position', 'Participating TEE must be left of the VMs, top-aligned with them and bottom-aligned with Hypervisor.');
        }
        for (const domain of independent) {
          if (soc && (domain === soc || domain.parent !== soc.parent)) error('deployment-independent-parent', `${domain.id} must be a sibling outside the SoC, not hosted inside it.`);
          if (validBox(soc) && validBox(domain) && (!aligned(domain.y, soc.y) || !aligned(domain.y + domain.h, soc.y + soc.h) || (domain.x < soc.x + soc.w && domain.x + domain.w > soc.x))) error('deployment-independent-position', `${domain.id} must be beside the SoC with its top and bottom aligned.`);
        }
        for (const domain of maps.containers.values()) if (domain.kind === 'domain' && !ancestors(domain).some(c => c.id === soc?.id) && domain !== soc && domain.parent === soc?.parent && !independent.includes(domain)) error('deployment-independent', `${domain.id} is outside the SoC and must be declared in deployment.independent.`);
        const peers = independent.filter(validBox).sort((a, b) => a.x - b.x);
        for (let i = 1; i < peers.length; i++) if (peers[i - 1].x + peers[i - 1].w > peers[i].x) error('deployment-independent-position', 'Independent domains must not overlap horizontally.');
      }
    }
    const layers = [...maps.containers.values()].filter(c => c.kind === 'layer');
    for (let i = 0; i < layers.length; i++) for (let j = i + 1; j < layers.length; j++) {
      const a = layers[i], b = layers[j];
      if (a.parent !== b.parent || a.order === b.order) continue;
      const top = a.order < b.order ? a : b, bottom = top === a ? b : a;
      if (geometry && top.y + top.h > bottom.y) error('layer-order', `${top.id} must be entirely above ${bottom.id}; a horizontal flow does not replace major layers.`);
    }
    for (let i = 0; i < layers.length; i++) for (let j = i + 1; j < layers.length; j++) {
      const a = layers[i], b = layers[j], domain = platformDomain(a);
      if (!domain || platformDomain(b)?.id !== domain.id) continue;
      if (domain.platform === 'android' && a.role !== b.role && [a.role, b.role].every(role => ['native-libraries', 'runtime'].includes(role))) {
        if ((a.parent === b.parent && a.order !== b.order) || (validBox(a) && validBox(b) && (!aligned(a.y, b.y) || (a.x < b.x + b.w && a.x + a.w > b.x)))) error('android-native-runtime-peers', 'Android Native Libraries and Runtime must be side-by-side, top-aligned peer layers, not a serial stack.');
      }
      const ranks = roleRanks[domain.platform], aRank = ranks?.[a.role], bRank = ranks?.[b.role];
      if (aRank === undefined || bRank === undefined || aRank === bRank) continue;
      const top = aRank < bRank ? a : b, bottom = top === a ? b : a;
      if (top.parent === bottom.parent && top.order >= bottom.order) error('technical-layer-order', `${top.id} (${top.role}) must have an earlier order than ${bottom.id} (${bottom.role}) in ${domain.platform}.`);
      if (validBox(top) && validBox(bottom) && top.y + top.h > bottom.y) error('technical-layer-order', `${top.id} (${top.role}) must be above ${bottom.id} (${bottom.role}) in ${domain.platform}, regardless of numeric order.`);
    }
    const resources = new Map(), usedParties = new Set(), processOwners = new Map();
    for (const n of maps.nodes.values()) {
      choice(n.entityType, 'entityType', `${n.id}.entityType`);
      choice(n.executionContext, 'executionContext', `${n.id}.executionContext`, true);
      if (!nonempty(n.parent)) error('parent', `Node ${n.id} needs a parent container.`);
      const chain = ancestors(n); box(n); evidence(n, !meta.specimen);
      choice(n.layerRole, 'layerRole', `${n.id}.layerRole`, true);
      const domain = chain.find(c => c.kind === 'domain' && c.platform !== undefined);
      if (domain && meta.view === 'layered' && !nonSoftware.has(n.entityType) && !meta.specimen && n.layerRole === undefined) error('node-layer-role', `${n.id} needs its technical layerRole within ${domain.id}.`);
      const layer = domain && chain.slice(0, chain.indexOf(domain)).find(c => c.kind === 'layer');
      if (domain && meta.view === 'layered' && !nonSoftware.has(n.entityType) && !meta.specimen && !layer) error('node-layer-role', `${n.id} must be laid out within its technical layer, not only assigned a layerRole label.`);
      if (domain && n.layerRole !== undefined) {
        if (layer && n.layerRole !== layer.role) error('node-layer-role', `${n.id}.layerRole must match its nearest technical layer ${layer.id}.`);
        if (roleRanks[domain.platform] && roleRanks[domain.platform][n.layerRole] === undefined) error('platform-role', `${n.id} uses ${n.layerRole}, which is not a defined technical role for ${domain.platform}.`);
      }
      // A runtime owner may sit in another technical layer, never in another domain.
      let owner = chain.find(c => c.kind === 'process');
      if (n.processRef !== undefined) {
        const ref = maps.containers.get(n.processRef) || maps.nodes.get(n.processRef);
        const local = chain.find(c => c.kind === 'domain');
        if ((ref?.kind !== 'process' && ref?.entityType !== 'process') || ['process', 'script', 'hardware', 'memory', 'firmware', 'kernel-interface'].includes(n.entityType)) {
          error('process-ref', `${n.id}.processRef must identify a process node or container hosting a userspace implementation.`);
        } else if (!local || ancestors(ref).find(c => c.kind === 'domain') !== local) {
          error('process-domain', `${n.id} and process ${ref.id} must be in the same domain.`);
        } else if (owner && owner !== ref) {
          error('process-conflict', `${n.id}.processRef conflicts with its enclosing process ${owner.id}.`);
        } else owner = ref;
      }
      if (n.entityType === 'process') processOwners.set(n.id, n.id);
      else if (owner) processOwners.set(n.id, owner.id);
      const context = n.executionContext;
      const role = chain.find(c => c.kind === 'layer')?.role || n.layerRole;
      const insideHypervisor = chain.some(c => c.kind === 'hypervisor');
      if (context && context !== 'userspace') {
        if (owner || n.entityType === 'process') error('execution-context', `${n.id} cannot claim ${context} execution in a userspace process.`);
        if (context === 'hypervisor' && !insideHypervisor) error('execution-context', `${n.id} must be inside its Hypervisor.`);
        if (context === 'kernel' && role !== 'kernel') error('execution-context', `${n.id} must belong to a kernel layer.`);
        if (context === 'firmware' && role !== 'firmware' && !chain.some(c => c.kind === 'hardware-region')) error('execution-context', `${n.id} needs a firmware layer or its hardware region.`);
      }
      if ((owner || context === 'userspace') && (insideHypervisor || role === 'firmware' || (role === 'kernel' && domain?.platform !== 'qnx'))) error('execution-context', `${n.id} cannot execute in a userspace process in this region.`);
      english(n.description, `${n.id}.description`);
      choice(n.origin, 'origin', `${n.id}.origin`, true);
      if (n.configured !== undefined && typeof n.configured !== 'boolean') error('type', `${n.id}.configured must be boolean.`);
      if (n.entityType === 'kernel-interface') {
        if (!nonempty(n.interfacePath) || !/^\/(dev|sys|proc)\/[^\s<>\\]+$/.test(n.interfacePath)) error('kernel-interface', `${n.id} needs an exported device or filesystem path; do not invent one for a driver.`);
        if (!identifier(n.moduleName)) error('kernel-interface', `${n.id} needs a real moduleName.`);
        if (n.canonicalName !== undefined && n.canonicalName !== displayName(n)) error('kernel-name-order', `${n.id} must use file path before module name.`);
      } else english(n.canonicalName, `${n.id}.canonicalName`, true);
      if (!meta.specimen) {
        if (meta.scope === 'subsystem' && n.entityType === 'subsystem') error('concrete-name', `${n.id} uses a logical subsystem block in a concrete subsystem view.`);
        if (n.entityType === 'library' && (!nonempty(n.canonicalName) || !/^[A-Za-z0-9_+.-]+(?:\.so(?:\.[A-Za-z0-9_.-]+)?|\.a|\.jar|\.dll|\.dylib)$/.test(n.canonicalName))) error('library-name', `${n.id} must use one actual library artifact name, not a role or combined names.`);
        if (['process', 'script', 'class', 'interface', 'driver'].includes(n.entityType) && !identifier(n.canonicalName)) error('concrete-name', `${n.id} must use a concrete implementation identifier; move role wording into description.`);
        if (meta.scope === 'subsystem' && ['library', 'class', 'interface'].includes(n.entityType) && (context || 'userspace') === 'userspace' && !owner) error('process-membership', `${n.id} needs a process ancestor or a same-domain processRef in a subsystem view.`);
        if (n.entityType === 'process' && chain.some(c => c.kind === 'process' && c.title === n.canonicalName)) error('duplicate-process', `${n.id} duplicates its containing process; show internals directly within that process.`);
      }
      if (n.entityType === 'memory') {
        if (!nonempty(n.resourceId)) error('resource-id', `Memory ${n.id} needs a physical resourceId.`);
        else if (resources.has(n.resourceId)) error('duplicate-resource', `${n.id} duplicates physical memory ${resources.get(n.resourceId)}.`);
        else resources.set(n.resourceId, n.id);
      } else if (n.resourceId !== undefined) error('resource-id', `Only memory nodes use resourceId: ${n.id}.`);
      if (!nonSoftware.has(n.entityType) && meta.colorMode === 'origin' && n.origin === undefined) error('origin', `${n.id} needs explicit origin or unknown.`);
      if (n.responsibleParty !== undefined && n.responsibleParty !== 'unknown' && !maps.parties.has(n.responsibleParty)) error('party-ref', `${n.id} references unknown responsibleParty ${n.responsibleParty}.`);
      if (!nonSoftware.has(n.entityType) && meta.colorMode === 'responsibility') {
        if (n.responsibleParty === undefined) error('responsibility', `${n.id} needs explicit responsibleParty or unknown.`);
        if (n.responsibleParty !== undefined && n.responsibleParty !== 'unknown') usedParties.add(n.responsibleParty);
      }
    }
    const usedColors = new Map();
    for (const party of maps.parties.values()) {
      english(party.label, `${party.id}.label`, true); choice(party.category, 'category', `${party.id}.category`);
      choice(party.paletteKey, 'paletteKey', `${party.id}.paletteKey`, true);
      if (meta.colorMode === 'responsibility' && usedParties.has(party.id)) {
        const color = party.paletteKey || categoryPalette[party.category];
        if (usedColors.has(color)) error('party-color', `${party.id} and ${usedColors.get(color)} need distinct paletteKey values in responsibility mode.`);
        else usedColors.set(color, party.id);
      }
    }
    for (const e of maps.edges.values()) {
      choice(e.relation, 'relation', `${e.id}.relation`); evidence(e, !meta.specimen);
      for (const end of ['from', 'to']) if (!maps.nodes.has(e[end])) error('edge-endpoint', `${e.id}.${end} must reference a node, not a container or unknown id.`);
      if (e.from === e.to) error('self-edge', `${e.id} must connect different nodes.`);
      english(e.label, `${e.id}.label`); english(e.mechanism, `${e.id}.mechanism`);
      if (e.relation === 'ipc') {
        const mechanism = nonempty(e.mechanism) ? e.mechanism.trim().replace(/[\s_-]+/g, ' ') : '';
        if (!mechanism || /^(?:(?:local|remote|client|server|generic|unknown|inter process) )*(?:ipc|connection|communication|mechanism|protocol|transport|tbd|unknown|unspecified|n\/?a)$/i.test(mechanism)) {
          error('ipc-mechanism', `${e.id} needs an evidenced transport or protocol. Use dependency when only the dependency is known.`);
        } else if (/^(?:[\w.]+ )?HAL IPC$/i.test(mechanism)) {
          warn('ipc-mechanism-review', `${e.id} names a HAL, not its transport. Verify the actual IPC mechanism.`);
        }
      }
      if (e.dataKind !== undefined && !['payload', 'handle'].includes(e.dataKind)) error('data-kind', `${e.id}.dataKind must be payload or handle.`);
      if (['read', 'write', 'transfer'].includes(e.relation) && e.dataKind === 'handle') error('handle-not-data', `${e.id} passes a handle; use a control relation, not a payload data edge.`);
      const from = maps.nodes.get(e.from), to = maps.nodes.get(e.to);
      if (from && to) {
        const sourceMemory = from.entityType === 'memory', targetMemory = to.entityType === 'memory';
        if (sourceMemory !== targetMemory && ((e.relation === 'read' && targetMemory) || (e.relation === 'write' && sourceMemory))) {
          error('memory-direction', `${e.id}: write carries data to memory and read carries data from memory. Model requests as control edges.`);
        }
        const a = processOwners.get(from.id), b = processOwners.get(to.id);
        if (e.relation === 'launch') {
          if (!['process', 'script'].includes(to.entityType) || (!a && from.entityType !== 'script') || !nonempty(e.label)) {
            error('launch-target', e.id + ' needs a known caller, a launched process or script, and a launch label.');
          }
          if (ancestors(from).find(c => c.kind === 'domain') !== ancestors(to).find(c => c.kind === 'domain')) {
            error('launch-domain', e.id + ' must not imply direct execution in another domain.');
          }
        }
        if (a && b && a !== b && e.relation === 'call') warn('cross-process-call', `${e.id} crosses processes. Verify whether this should be IPC with a mechanism.`);
        if (a && a === b && e.relation === 'ipc') warn('same-process-ipc', `${e.id} stays inside ${a}. Verify whether it uses a local call or the stated transport.`);
      }
      if (!geometry) continue;
      for (const end of ['from', 'to']) {
        choice(e[`${end}Side`], 'side', `${e.id}.${end}Side`, true);
        const offset = e[`${end}Offset`];
        if (offset !== undefined && !finite(offset)) error('port-offset', `${e.id}.${end}Offset must be finite pixels.`);
      }
      if (e.keepAnchor !== undefined && typeof e.keepAnchor !== 'boolean') error('type', `${e.id}.keepAnchor must be boolean.`);
      if (e.keepAnchor && !nonempty(e.anchorReason)) error('anchor-reason', `${e.id} needs an anchorReason for its preserved or named port.`);
      if (e.via !== undefined) {
        if (!Array.isArray(e.via)) error('route', `${e.id}.via must be an array.`);
        else for (const step of e.via) if (!object(step) || Object.keys(step).length !== 1 || !['x', 'y'].includes(Object.keys(step)[0]) || !finite(Object.values(step)[0])) error('route', `${e.id} via step must have exactly one finite x or y.`);
      }
      if (e.labelPosition !== undefined && (!object(e.labelPosition) || !finite(e.labelPosition.x) || !finite(e.labelPosition.y) || ![undefined, 'start', 'middle', 'end'].includes(e.labelPosition.anchor) || Object.keys(e.labelPosition).some(k => !['x', 'y', 'anchor'].includes(k)))) error('label-position', `${e.id}.labelPosition needs finite x/y and an optional text anchor.`);
    }
    const junctionIds = new Set();
    arrays.junctions.forEach((j, i) => {
      if (!keys(j, 'junction', `junctions[${i}]`)) return;
      if (!nonempty(j.id) || !/^[A-Za-z][A-Za-z0-9_-]*$/.test(j.id)) error('id', `junctions[${i}] needs a stable id.`);
      else if (junctionIds.has(j.id)) error('duplicate-id', `Duplicate junction id: ${j.id}.`);
      else junctionIds.add(j.id);
      if (!Array.isArray(j.edges) || j.edges.length < 2 || new Set(j.edges).size !== j.edges.length) {error('junction', `junctions[${i}] needs at least two distinct edge ids.`); return;}
      const edges = j.edges.map(id => maps.edges.get(id));
      if (edges.some(e => !e)) error('junction', `junctions[${i}] references an unknown edge.`);
      else if (edges.some(e => e.from !== edges[0].from || e.relation !== edges[0].relation || e.mechanism !== edges[0].mechanism || e.dataKind !== edges[0].dataKind)) error('junction', 'A branch may share a common source, relation and mechanism; unrelated channels must not merge.');
    });
    return result();
  }
  function validate(model, options) {
    try {return validateModel(model, options);}
    catch (error) {
      // Invalid JSON field types must produce a failed report, never a renderer crash or a pass.
      return {ok: false, errors: [{code: 'invalid-input', message: `Invalid model field type: ${error.message}`}], warnings: []};
    }
  }
  const api = {validate, displayName, displayDescription, edgeType};
  root.ArchitectureModel = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
