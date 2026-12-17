// The docking drawing of "Connect your actual AI" (Part J2, DR-57), as plain functions: where the AI's port
// is, how far the locks are home and whether the two spins are matched, for each step's moments;
// how the two ports turn; the drawing's numbers for a pose; and the words a screen reader hears.
// Nothing here touches the page: components/Dock.svelte draws what these return.

// The drawing's square: the Ark's port sits at its centre, seen end on from behind.
export const SIZE = 240;
export const CENTRE = SIZE / 2;
export const RADIUS = 84;            // the ports' ring
export const TEETH = 6;              // around each ring; one of them marked, so a turn can be seen
export const LATCHES = 4;            // the Ark's locks, on its inner ring
export const PLAY_S = 1.4;           // a change of pose plays over this long, then holds

// The poses. x and y: the AI's port's offset from the Ark's, as a share of RADIUS; scale: its size
// (it comes nearer); lock: 0 open to 1 home; matched: the spins turn together; docked: held fast.
const FAR = { x: 0.85, y: -0.85, scale: 0.42, lock: 0, matched: false, docked: false };
const LINED = { x: 0, y: 0, scale: 0.7, lock: 0, matched: false, docked: false };
const MATCHED = { ...LINED, matched: true };
const CLOSE = { ...MATCHED, scale: 1 };
const LOCKED = { ...CLOSE, lock: 1 };
const DOCKED = { ...LOCKED, docked: true };

// Each step has a start (where it begins, or where a failed sign-in backs the picture off to) and
// a held moment (what its real state reached). The wizard picks the phase from the real state.
export const STEPS = [
  { key: 'choose', title: 'Choose your AI', start: FAR, held: FAR },
  { key: 'line-up', title: 'Line up', start: FAR, held: LINED },
  { key: 'match', title: 'Match the spin', start: LINED, held: MATCHED },
  { key: 'lock', title: 'Lock', start: CLOSE, held: LOCKED },
  { key: 'docked', title: 'Docked', start: DOCKED, held: DOCKED },
];

export function moment(step, phase = 'held') {
  const found = STEPS[Math.max(0, Math.min(STEPS.length - 1, step))];
  return { ...(phase === 'start' ? found.start : found.held) };
}

/** The stage the picture is handed (DR-388): step 5 before the person says the AI is connected is Finish in the AI,
 *  and its picture is held at Lock's end, the locks home; Docked plays only once `finished`. */
export function stageOf(step, phase, finished) {
  const last = STEPS.length - 1;
  return step >= last && !finished ? { step: last - 1, phase: 'held' } : { step, phase };
}

const smooth = (u) => (u <= 0 ? 0 : u >= 1 ? 1 : u * u * (3 - 2 * u));
const lerp = (a, b, u) => a + (b - a) * u;

/** The pose `u` of the way (0 to 1, eased) from `a` to `b`: positions and locks move; the spins'
 *  matching and the hold are `b`'s once it is reached, and a match is never shown before it. */
export function between(a, b, u) {
  const k = smooth(u);
  return {
    x: lerp(a.x, b.x, k), y: lerp(a.y, b.y, k), scale: lerp(a.scale, b.scale, k), lock: lerp(a.lock, b.lock, k),
    matched: u >= 1 ? b.matched : a.matched && b.matched, docked: u >= 1 ? b.docked : false,
  };
}

// The spins, in degrees. The ports never stop turning; out of step, each keeps its own rate; once
// matched, the AI's port catches up with the Ark's (its marked tooth facing the Ark's) and turns with it.
export const NEAR_RATE = 24;         // degrees a second
export const FAR_RATE = 61;
export const CATCH_RATE = 90;        // how fast a matching port closes the gap

/** The angle from b to a, folded into -180..180. */
export function gap(a, b) {
  const d = (((a - b) % 360) + 540) % 360 - 180;
  return d === -180 ? 180 : d;
}

/** The ports' angles `dt` seconds on. */
export function turn(spin, dt, matched) {
  const near = (spin.near + NEAR_RATE * dt) % 360;
  if (!matched) return { near, far: (spin.far + FAR_RATE * dt) % 360 };
  const off = gap(spin.far + NEAR_RATE * dt, near);
  const step = Math.min(Math.abs(off), CATCH_RATE * dt);
  return { near, far: (((near + off - Math.sign(off) * step) % 360) + 360) % 360 };
}

/** The angles a still picture shows (reduced motion): matched, the marked teeth face each other;
 *  out of step, they are plainly apart. */
export function stillSpin(matched) {
  return { near: 0, far: matched ? 0 : 38 };
}

/** The drawing's numbers for a pose and the spins: the AI's port's place, size and turn; the
 *  Ark's turn; each lock's distance from the centre and the teeth's grip. */
export function geometry(pose, spin) {
  const lock = Math.max(0, Math.min(1, pose.lock));
  return {
    far: { cx: CENTRE + pose.x * RADIUS, cy: CENTRE + pose.y * RADIUS, scale: pose.scale, angle: spin.far },
    near: { cx: CENTRE, cy: CENTRE, angle: spin.near },
    latch: { at: 34 - 14 * lock, shown: 0.3 + 0.7 * lock },
    grip: 16 * lock,
    spinOff: Math.round(Math.abs(gap(spin.far, spin.near))),
  };
}

/** What the picture shows, in words: its text equivalent for a screen reader. */
export function describe(pose, ai = 'The AI') {
  if (pose.docked) return `${ai}'s port is docked with your Ark's: the locks hold it, and both turn together.`;
  if (pose.lock >= 1) return `${ai}'s port is against your Ark's, turning with it, and the locks are home.`;
  const far = Math.abs(pose.x) + Math.abs(pose.y) > 0.01;
  const where = far ? 'far off and out of line with your Ark\'s port' : (pose.scale >= 1
    ? 'close against your Ark\'s port, the locks still open' : 'in line with your Ark\'s port');
  const spins = pose.matched ? 'the two spins are matched' : 'the two spins are out of step';
  return `${ai}'s port is ${where}; ${spins}.`;
}
