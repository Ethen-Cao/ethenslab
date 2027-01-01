// Distances are in metres. Only pair a flat decal with its own supporting
// surface. Raised lettering, connector pins and ink on a separate PCB
// aren't evidence of a panel-to-print clearance.
export function panelGap(parts) {
  let gap = Infinity;
  for (const surfaces of parts) {
    for (const ink of surfaces) {
      if (ink.name !== 'ink' || ink.min.z !== ink.max.z) continue;
      for (const base of surfaces) {
        if (base.name === 'ink' || base.max.z <= base.min.z ||
            base.min.x > ink.min.x || base.max.x < ink.max.x ||
            base.min.y > ink.min.y || base.max.y < ink.max.y) continue;
        const z = ink.min.z;
        gap = Math.min(gap, Math.max(z - base.max.z, base.min.z - z, 0));
      }
    }
  }
  return gap === Infinity ? null : gap * 1e6;
}

// Use the entire moving assembly, even while optically zoomed on one port.
// Half the clear distance in front and extra room for the floor shadow behind.
export function clipRange(closest, farthest, bits, gapUm, ortho=false) {
  if (!(closest > 0 && farthest >= closest && Number.isFinite(farthest) &&
      Number.isInteger(bits) && bits > 0)) throw Error('Invalid camera depth range or depth buffer');
  const near = closest * .5, far = farthest * 1.2;
  // Worst perspective quantization at the farthest model corner. Treat a
  // floating depth buffer conservatively as no better than fixed D24.
  // Orthographic projection has a constant depth step throughout the slab.
  const range = ortho ? far - near : farthest ** 2 * (1/near - 1/far);
  const stepUm = 1e6 * range / (2 ** Math.min(24,bits) - 1);
  const levels = gapUm === null ? null : gapUm / stepUm;
  const depth = {bits, nearMm:near*1000, farMm:far*1000,
    closestMm:closest*1000, farthestMm:farthest*1000, stepUm, gapUm, levels,
    safe:levels === null || levels >= 4};
  return {near, far, depth};
}

export function requireDepth(depth) {
  if (!depth?.safe) throw Error('Insufficient panel depth precision: ' + JSON.stringify(depth));
}
