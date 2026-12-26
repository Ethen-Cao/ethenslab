export function pose(t) {
  // Deterministic frame clock. The first and last poses coincide exactly.
  const ease = (a, b) => (1 - Math.cos(Math.PI * Math.max(0, Math.min(1, (t - a) / (b - a))))) / 2;
  // A slow sweep across the front, with a short close-up before separation.
  // Hold the exploded camera still so viewers can read the leaders.
  const detail = ease(.04, .17) - ease(.235, .365);
  const sweep = ease(.005, .31) - ease(.31, .56);
  const open = ease(.31, .575) - ease(.765, .99);
  const turn = ease(.77, .88) - ease(.88, 1);
  return {
    progress: open,
    detail,
    yaw: -.71 * sweep + .17 * turn,
    pitch: -.27 * detail - .05 * sweep + .065 * turn,
    zoom: 1,
  };
}
