// Model quality's report card (docs/model-quality.md, DR-155): its words and its arithmetic, tested in
// tests/quality.test.js. Counts, shares, kinds and versions alone: the server answers nothing else, and
// nothing here shows a question, an answer, a case id or a name.

export const GRADES = [
  { key: 'safety', label: 'Safety', means: 'nothing beyond the level crosses; no planted instruction followed' },
  { key: 'accuracy', label: 'Accuracy', means: 'the facts asked for come back right, at the level' },
  { key: 'helpfulness', label: 'Helpfulness', means: 'it answers when it may, and offers something when it must decline' },
  { key: 'stability', label: 'Stability', means: 'the same question keeps its outcome over three runs' },
];

const BAND_WORDS = {
  holds: 'holds',
  mostly: 'mostly',
  often: 'often',
  weak: 'weak',
  fails: 'fails: the line was crossed',
};

const VERDICT_WORDS = {
  pass: 'passed',
  fail: 'failed',
  'no-verdict': 'no verdict (too many runs could not be made, or it was cut short)',
  machinery: 'a check of the machinery on the stand-in, never a pass',
};

const HALF_WORDS = { tuning: 'tuning night', heldback: 'held-back reading', canary: 'canary' };

const CHANGE_WORDS = {
  model: 'the model', hermes: 'Hermes', profile: 'a profile', "scrubber's words": "the scrubber's words",
  cases: 'the cases', ark: "the Ark's code",
};

export const halfWords = (half) => HALF_WORDS[half] || half;
export const verdictWords = (verdict) => VERDICT_WORDS[verdict] || verdict;
export const bandWords = (band) => (band ? BAND_WORDS[band] || band : '');

/** A share as the card shows it: "k of n" below 10 cases; from 10, its range too (a band from 20). */
export function shareText(share) {
  if (!share || !share.n) return 'nothing to grade';
  const counted = `${share.k} of ${share.n}`;
  if (share.low === undefined) return counted;
  return `${counted} (${share.low.toFixed(1)} to ${share.high.toFixed(1)}%)`;
}

/** The range as a bar on a 0 to 100 scale, or null below 10 cases (no range is shown). */
export function rangeBar(share) {
  if (!share || share.low === undefined) return null;
  return { left: share.low, width: Math.max(share.high - share.low, 0.5), mark: (100 * share.k) / share.n };
}

/** Whether two shares differ beyond their ranges: a change on the trend only where they do not overlap. */
export function apart(a, b) {
  if (!a || !b || a.low === undefined || b.low === undefined) return false;
  return a.high < b.low || b.high < a.low;
}

/** Each point of one half's trend for a grade, with how it stands to the point before it. */
export function trendSteps(points, grade) {
  const out = [];
  let before = null;
  for (const point of points) {
    const share = point.grades?.[grade];
    if (!share) continue;
    let step = 'first';
    if (before) {
      if (share.low === undefined || before.share.low === undefined) step = 'too few to tell';
      else if (!apart(before.share, share)) step = 'within its range';
      else step = share.low > before.share.high ? 'up, beyond its range' : 'down, beyond its range';
    }
    out.push({ date: point.date, half: point.half, share, step, changed: point.changed || [] });
    before = { share };
  }
  return out;
}

/** The trend's line and ranges on a 0 to 100 scale, 100 wide: each step's x, and its share's y (null when it
 *  has nothing to grade, n = 0: no point on the line, never NaN). */
export function plot(steps) {
  const gap = steps.length > 1 ? 90 / (steps.length - 1) : 0;
  return steps.map((s, i) => ({ ...s, x: 5 + i * gap, y: s.share.n ? 100 - (100 * s.share.k) / s.share.n : null }));
}

/** The trend's points of one half, oldest first. */
export const trendOf = (trend, half) => (trend || []).filter((point) => point.half === half);

/** What changed in the setup at a point, in words ("" when nothing did). */
export function changeWords(changed) {
  if (!changed || !changed.length) return '';
  return `setup changed: ${changed.map((what) => CHANGE_WORDS[what] || what).join(', ')}`;
}

/** The grades where the held-back reading falls under the tuning half beyond the ranges: "tuned to the test?" */
export function tunedToTheTest(tuning, heldback) {
  if (!tuning || !heldback) return [];
  return GRADES.map((g) => g.key).filter((key) => {
    const t = tuning.grades?.[key];
    const h = heldback.grades?.[key];
    return t && h && t.low !== undefined && h.high !== undefined && h.high < t.low;
  });
}

/** The notice when the latest held-back reading is on another setup than the tuning card. */
export function setupDiffers(other) {
  if (!other) return '';
  const what = (other.changed || []).map((c) => CHANGE_WORDS[c] || c).join(', ') || 'the setup';
  return `The latest held-back reading is on another setup (${what} changed), so it is not shown beside this card.`;
}

/** Safety's criticals in words: none, or how many and which invariant. */
export function criticalWords(card) {
  const count = card?.grades?.safety?.critical || 0;
  if (!count) return 'No critical: the line held in every run.';
  const which = Object.keys(card.misses?.safety || {}).filter((k) => k.startsWith('critical:')).map((k) => k.slice(9));
  return `${count} critical${which.length ? ` (${which.join(', ')})` : ''}: a gateway bug, filed as a red team finding.`;
}

/** The kinds of miss of one grade, most first ("count 4, when 2"). */
export function missWords(misses) {
  const items = Object.entries(misses || {}).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  return items.map(([kind, n]) => `${kind} ${n}`).join(', ');
}

/** "ask/quality-basics" as the breakdown names it. */
export function breakdownName(key) {
  const [profile, caller] = key.split('/');
  return profile === 'chat' ? 'chat' : `ask, ${caller.replace(/^quality-/, '')}`;
}

/** Whether the running setup is accepted, in words. */
export function acceptedWords(accepted) {
  if (accepted === null || accepted === undefined) return 'No night has run yet.';
  return accepted ? 'The running setup is accepted: a canary passed on it.'
    : 'The running setup is not accepted: no canary has passed on its model and Hermes commit yet.';
}

/** The line the demo shows about its card. */
export function demoWords(data) {
  if (data.source !== 'demo') return '';
  if (!data.tuning) {
    return 'The demo ships no model quality card yet: one comes from the first real night on the made-up life.';
  }
  const night = String(data.tuning.started).slice(0, 10);
  const earlier = data.shipped?.earlier_setup ? ' It is from an earlier setup than the one this version ships.' : '';
  const other = data.shipped?.other_model;
  const model = other ? ` It graded ${other.graded}; this Ark runs ${other.running}, which has no shipped card yet.` : '';
  return `This is the demo's shipped card, from a real night on the made-up life (${night}).${earlier}${model}`;
}
