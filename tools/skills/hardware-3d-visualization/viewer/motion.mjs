// One normalized clock for interactive playback, offline capture and verification.
export const duration = 18;
export const probes = [
  ['01-front', 1.1], ['02-right', 3.1], ['03-rear', 6], ['04-left', 8.9],
  ['05-withdraw', 11.5], ['06-open', 14], ['07-close', 17], ['08-loop', 18],
];
const clamp = x => Math.max(0, Math.min(1, x));
export function ease(t, a, b) {
  const x = clamp((t - a) / (b - a));
  return x ** 3 * (10 + x * (-15 + 6 * x));
}

// Integral of a cubic velocity ramp. The angular acceleration vanishes
// at both joins. Keep a slow, nonzero pan across the rear instead of stopping.
function ramp(t, a, b) {
  const x = clamp((t - a) / (b - a));
  return (b - a) * (x ** 3 - .5 * x ** 4) + Math.max(0, t - b);
}
function halfTurn(t) {
  const cruise = ramp(t, .58, 1.6) - ramp(t, 3.96, 5.28);
  const rear = ramp(t, 3.96, 5.28);
  return (cruise * ((180 - 4 * 1.38) / 3.53) + rear * 4) * Math.PI / 180;
}

export function pose(t) {
  const s = duration * clamp(t);
  const orbit = Math.min(s, 12 - s);
  const rear = ease(orbit, 3.48, 5.64);
  // Pull out in the same sequence on the return path. Keep a short rest
  // on both sides of the loop and reveal leaders only after the parts settle.
  const progress = ease(s, 10.5, 13) - ease(s, 16, 17.94);
  const labelAlpha = ease(s, 13, 13.4) - ease(s, 15.65, 16);
  return {
    clock:clamp(t), cinematic:true, progress, labelAlpha, detail:0,
    yaw:(s <= 6 ? halfTurn(orbit) : 2 * Math.PI - halfTurn(orbit)),
    pitch:.37 - .088 * ease(orbit, 1.15, 3.2) - .178 * rear,
    zoom:1 + .047 * ease(orbit, .08, 1.5) + .069 * rear,
  };
}
