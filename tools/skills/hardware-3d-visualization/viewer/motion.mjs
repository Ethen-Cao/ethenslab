// One normalized clock for interactive playback, offline capture and verification.
export const duration = 18;
export const probes = [
  ['01-front', 1.1], ['02-right', 3.1], ['03-rear', 6], ['04-left', 8.9],
  ['05-withdraw', 11.5], ['06-open', 14], ['07-close', 17], ['08-loop', 18],
];
const clamp = x => Math.max(0, Math.min(1, x));
const start = .58, cruiseAt = 1.6, turn = 12;
const opening = 10.5, opened = 13, closing = 16, closed = 17.94;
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
  const cruise = ramp(t, start, cruiseAt) - ramp(t, 3.96, 5.28);
  const rear = ramp(t, 3.96, 5.28);
  return (cruise * ((180 - 4 * 1.38) / 3.53) + rear * 4) * Math.PI / 180;
}

// Integral of a rise, cruise and fall, normalized by the interval between
// the two ramp midpoints. Position, velocity and acceleration join the holds.
function travel(t, a, b, c, d) {
  if (t <= a) return 0;
  if (t >= d) return 1;
  return (ramp(t, a, b) - ramp(t, c, d)) / ((c + d - a - b) / 2);
}

export function railProgress(clock, progress, stacked) {
  const s = duration * clock;
  // Match the reflected half-turn's braking ramp exactly. Adding the signed
  // offset then blends cruise speed directly into the opening pan, without
  // a second acceleration. A negative offset makes one smooth reversal.
  const yaw = travel(s, turn - cruiseAt, turn - start, opened - .7, opened)
    - travel(s, closing, closing + .72, closed - .72, closed);
  if (!stacked) return {yaw, parts:progress};
  // A short ease at each end of a nearly linear drawer stroke spreads out
  // the staggered lifts. Use the same curve backwards during reassembly.
  const x = clamp((s - opening) / (opened - opening)) - clamp((s - closing) / (closed - closing));
  return {yaw, parts:.45 * progress + .55 * travel(x, 0, .06, .94, 1)};
}

export function pose(t) {
  const s = duration * clamp(t);
  const orbit = Math.min(s, turn - s);
  const rear = ease(orbit, 3.48, 5.64);
  // Pull out in the same sequence on the return path. Keep a short rest
  // on both sides of the loop and reveal leaders only after the parts settle.
  const progress = ease(s, opening, opened) - ease(s, closing, closed);
  const labelAlpha = ease(s, opened, 13.4) - ease(s, 15.65, closing);
  return {
    clock:clamp(t), cinematic:true, progress, labelAlpha, detail:0,
    yaw:(s <= 6 ? halfTurn(orbit) : 2 * Math.PI - halfTurn(orbit)),
    pitch:.37 - .088 * ease(orbit, 1.15, 3.2) - .178 * rear,
    zoom:1 + .047 * ease(orbit, .08, 1.5) + .069 * rear,
  };
}
