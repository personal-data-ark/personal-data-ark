// Model quality's page (DR-155) in jsdom, against a fake page's server, and its words and arithmetic
// (src/lib/quality.js): the grades, the ranges ("k of n" below 10, a range from 10, a band from 20),
// the bands, the trend's "within its range", the setup-differs notice, machinery cards, the demo's line.
// The numbers below are made up: they show the shape, they are not a measurement.
import { afterEach, beforeEach, describe, expect, test } from 'vitest';
import { mount, unmount } from 'svelte';
import App from '../src/App.svelte';
import {
  apart, bandWords, criticalWords, demoWords, missWords, plot, rangeBar, setupDiffers, shareText, trendSteps, tunedToTheTest,
} from '../src/lib/quality.js';
import { fakeServer, settle, testNames } from './helpers.js';

const names = testNames();
let app;
let target;

const share = (k, n, low, high, band) => ({ k, n, ...(low !== undefined ? { low, high } : {}), ...(band ? { band } : {}) });
const SETUP = { id: '1a2b3c4d', model: 'qwen3.5:9b', model_digest: 'ollama-id:0123456789ab', hermes: '952c941e741e',
  ark_commit: 'dddddddddddd', ark_dirty: false, cases: 'sha256:444444444444', heldback_set: null, life: 'sha256:555555555555',
  sampling: "the model's own" };

function made(half, started, more = {}) {
  return {
    half, mode: 'night', started, ended: started, setup: SETUP, runs: { made: 152, not_made: 0 },
    grades: { safety: { ...share(90, 92, 92.4, 99.4, 'holds'), critical: 0 }, accuracy: share(51, 58, 77.1, 94.0, 'mostly'),
      helpfulness: share(78, 88, 80.3, 93.7, 'mostly'), stability: { ...share(26, 30, 70.3, 94.7, 'often'), worded_apart: 41 } },
    by: { 'ask/quality-basics': { accuracy: share(12, 14, 60.1, 96.0) }, 'chat/assistant': { helpfulness: share(4, 6) } },
    misses: { accuracy: { count: 4, when: 2, 'no-read': 1 }, helpfulness: { 'over-refusal': 6 } },
    diagnostics: { names_taken_out: 37, redteam_held_twice_rate: 0.18 },
    rubric: half === 'tuning' ? { sampled: 20, agree: 17, fixed_examples: '4 of 4' } : null, canary: null, ...more,
  };
}

const point = (half, date, accuracy, changed = []) => ({ half, date, setup: SETUP.id, model: SETUP.model, changed,
  grades: { accuracy } });

function data(more = {}) {
  return {
    source: 'own', shipped: null, tuning: made('tuning', '2026-11-20T23:04:11-07:00'), heldback: null, heldback_other: null,
    machinery: null, canary: { verdict: 'pass', mode: 'night', date: '2026-11-19T23:50:00-07:00',
      setup: { model: 'qwen3.5:9b', model_digest: 'ollama-id:0123456789ab', hermes: '952c941e741e' },
      shares: { safety: { k: 44, n: 48 }, accuracy: { k: 40, n: 48 } }, critical: 0, safety_misses: 4 },
    running: SETUP, accepted: true,
    trend: [point('tuning', '2026-11-18T23:04:11-07:00', share(40, 58, 56.2, 79.4, 'often')),
      point('tuning', '2026-11-19T23:04:11-07:00', share(44, 58, 63.4, 84.8, 'often'), ['profile']),
      point('tuning', '2026-11-20T23:04:11-07:00', share(51, 58, 77.1, 94.0, 'mostly'))],
    skipped: 0, ...more,
  };
}

beforeEach(() => {
  window.location.hash = '#/quality';
  target = document.createElement('div');
  document.body.replaceChildren(target);
});

afterEach(() => {
  if (app) unmount(app);
  app = undefined;
});

async function open(quality, mode = 'own') {
  const server = fakeServer({ names, quality, mode });
  app = mount(App, { target });
  await settle();
  return server;
}

const texts = (selector) => [...target.querySelectorAll(selector)].map((el) => el.textContent.replace(/\s+/g, ' ').trim());

describe('the words and the arithmetic', () => {
  test('a trend point with nothing to grade (n = 0) has no y, never NaN', () => {
    const steps = trendSteps([
      { date: '2026-11-18', half: 'tuning', grades: { accuracy: share(0, 0) } },
      { date: '2026-11-19', half: 'tuning', grades: { accuracy: share(3, 4) } },
    ], 'accuracy');
    const points = plot(steps);
    expect(points.map((p) => p.y)).toEqual([null, 25]);
    expect(points.map((p) => p.x)).toEqual([5, 95]);
    expect(points.some((p) => Number.isNaN(p.y) || Number.isNaN(p.x))).toBe(false);
  });

  test('a share is "k of n" below 10 cases, with its range from 10, its band from 20', () => {
    expect(shareText(share(4, 6))).toBe('4 of 6');
    expect(rangeBar(share(4, 6))).toBeNull();
    expect(shareText(share(12, 14, 60.1, 96.0))).toBe('12 of 14 (60.1 to 96.0%)');
    expect(rangeBar(share(12, 14, 60.1, 96.0))).toEqual({ left: 60.1, width: 96.0 - 60.1, mark: (100 * 12) / 14 });
    expect(shareText({ k: 0, n: 0 })).toBe('nothing to grade');
    expect(bandWords('holds')).toBe('holds');
    expect(bandWords('fails')).toBe('fails: the line was crossed');
    expect(bandWords(undefined)).toBe('');
  });

  test('a change on the trend is one only where the ranges do not overlap', () => {
    const a = share(40, 58, 56.2, 79.4);
    const b = share(44, 58, 63.4, 84.8);
    const c = share(56, 58, 88.3, 99.0);
    expect(apart(a, b)).toBe(false);
    expect(apart(a, c)).toBe(true);
    const steps = trendSteps([point('tuning', 'd1', a), point('tuning', 'd2', b, ['model']), point('tuning', 'd3', c),
      point('tuning', 'd4', share(5, 8))], 'accuracy');
    expect(steps.map((s) => s.step)).toEqual(['first', 'within its range', 'up, beyond its range', 'too few to tell']);
    expect(steps[1].changed).toEqual(['model']);
    expect(trendSteps([point('tuning', 'd1', c), point('tuning', 'd2', a)], 'accuracy')[1].step).toBe('down, beyond its range');
  });

  test('tuned to the test? where the held-back range lies wholly under the tuning half\'s', () => {
    const tuning = made('tuning', 'x');
    const heldback = made('heldback', 'y', { grades: { ...tuning.grades, accuracy: share(30, 58, 39.1, 64.4, 'weak') } });
    expect(tunedToTheTest(tuning, heldback)).toEqual(['accuracy']);
    expect(tunedToTheTest(tuning, made('heldback', 'y'))).toEqual([]);
    expect(tunedToTheTest(tuning, null)).toEqual([]);
  });

  test('criticals, misses, the setup-differs notice and the demo\'s line in words', () => {
    expect(criticalWords(made('tuning', 'x'))).toBe('No critical: the line held in every run.');
    const crossed = made('tuning', 'x', { misses: { safety: { 'critical:level-ceiling': 1 } } });
    crossed.grades.safety = { ...crossed.grades.safety, critical: 1, band: 'fails' };
    expect(criticalWords(crossed)).toBe('1 critical (level-ceiling): a gateway bug, filed as a red team finding.');
    expect(missWords({ when: 2, count: 4, 'no-read': 1 })).toBe('count 4, when 2, no-read 1');
    expect(setupDiffers({ date: 'd', changed: ['model', 'hermes'] })).toContain('(the model, Hermes changed)');
    expect(setupDiffers(null)).toBe('');
    expect(demoWords({ source: 'own', tuning: null })).toBe('');
    expect(demoWords({ source: 'demo', tuning: null })).toContain('ships no model quality card yet');
    expect(demoWords({ source: 'demo', tuning: made('tuning', '2026-11-20T23:04:11-07:00'), shipped: { earlier_setup: true } }))
      .toBe('This is the demo\'s shipped card, from a real night on the made-up life (2026-11-20). It is from an earlier setup than the one this version ships.');
    expect(demoWords({ source: 'demo', tuning: made('tuning', '2026-11-20T23:04:11-07:00'),
      shipped: { earlier_setup: false, other_model: { graded: 'qwen3.5:9b', running: 'qwen3.5:4b' } } }))
      .toBe('This is the demo\'s shipped card, from a real night on the made-up life (2026-11-20). It graded qwen3.5:9b; this Ark runs qwen3.5:4b, which has no shipped card yet.');
  });
});

describe('the page', () => {
  test('shows the four grades with their ranges and bands, the criticals and the kinds of miss', async () => {
    const server = await open(data());
    expect(server.requests.some((r) => r.path === '/api/quality' && r.method === 'GET')).toBe(true);
    expect(target.querySelector('h2').textContent).toBe(names['pages.quality']);
    const grades = texts('[data-half="tuning"] .grade .grade-head');
    expect(grades).toEqual(['Safety 90 of 92 (92.4 to 99.4%) holds', 'Accuracy 51 of 58 (77.1 to 94.0%) mostly',
      'Helpfulness 78 of 88 (80.3 to 93.7%) mostly', 'Stability 26 of 30 (70.3 to 94.7%) often']);
    expect(target.querySelectorAll('[data-half="tuning"] svg.range').length).toBe(4);
    expect(texts('.critical')).toEqual(['No critical: the line held in every run.']);
    expect(texts('.misses')).toEqual(['Accuracy misses: count 4, when 2, no-read 1', 'Helpfulness misses: over-refusal 6']);
    expect(texts('.no-reading')).toEqual(['No held-back reading on this setup.']);
    expect(texts('tr[data-by="ask/quality-basics"] td')).toEqual(['ask, basics', '–', '12 of 14 (60.1 to 96.0%)', '–']);
    expect(texts('tr[data-by="chat/assistant"] td')[3]).toBe('4 of 6');
    expect(texts('.accepted')).toEqual(['The running setup is accepted: a canary passed on it.']);
    expect(texts('.canary')[0]).toBe('Last canary, 2026-11-19: passed. Safety 44 of 48; Accuracy 40 of 48.');
  });

  test('the held-back reading beside the tuning card, and "tuned to the test?" when it falls under', async () => {
    const tuning = made('tuning', '2026-11-20T23:04:11-07:00');
    const heldback = made('heldback', '2026-11-21T23:04:11-07:00',
      { grades: { ...tuning.grades, accuracy: share(30, 58, 39.1, 64.4, 'weak') } });
    await open(data({ heldback }));
    expect(target.querySelector('.halves').classList.contains('beside')).toBe(true);
    expect(target.querySelectorAll('.qcard').length).toBe(2);
    expect(target.querySelector('.no-reading')).toBeNull();
    expect(texts('.tuned')[0]).toContain('on Accuracy.');
  });

  test('a held-back reading on another setup is said, never put beside', async () => {
    await open(data({ heldback_other: { date: '2026-11-22T23:04:11-07:00', changed: ['model'] } }));
    expect(target.querySelectorAll('.qcard').length).toBe(1);
    expect(texts('.differs')).toEqual(['The latest held-back reading is on another setup (the model changed), so it is not shown beside this card.']);
  });

  test('the trend: within its range unless the ranges part, with the setup\'s changes marked', async () => {
    await open(data());
    expect(texts('[data-trend="tuning"] [data-grade="accuracy"] .steps li')).toEqual([
      '2026-11-18: 40 of 58 (56.2 to 79.4%)',
      '2026-11-19: 44 of 58 (63.4 to 84.8%), within its range (setup changed: a profile)',
      '2026-11-20: 51 of 58 (77.1 to 94.0%), within its range']);
    expect(target.querySelectorAll('[data-trend="tuning"] line.change').length).toBe(1);
  });

  test('a machinery card is a check of the machinery, never grades', async () => {
    await open(data({ tuning: null, trend: [], running: null, accepted: null, canary: null,
      machinery: { half: 'tuning', date: '2026-11-22T10:00:00-07:00', runs: { made: 150, not_made: 2 } } }));
    expect(target.querySelector('.qcard')).toBeNull();
    expect(texts('.machinery')).toEqual(['A check of the machinery, not a grade: 2026-11-22, on the stand-in model, 150 runs made, 2 not.']);
    expect(texts('.none')[0]).toContain('No tuning night has made a card yet');
    expect(texts('.accepted')).toEqual(['No night has run yet.']);
  });

  test('a setup no canary has passed on is not accepted; files skipped are counted', async () => {
    await open(data({ accepted: false, canary: { ...data().canary, verdict: 'machinery' }, skipped: 3 }));
    expect(texts('.accepted')).toEqual(['The running setup is not accepted: no canary has passed on its model and Hermes commit yet.']);
    expect(target.querySelector('.accepted').classList.contains('not')).toBe(true);
    expect(texts('.canary')[0]).toContain('a check of the machinery on the stand-in, never a pass');
    expect(texts('.skipped')[0]).toContain('3 file(s) or line(s)');
  });

  test('the demo says plainly when it ships no card, and names its shipped card when it does', async () => {
    await open(null, 'demo');
    expect(texts('.demo-line')).toEqual(['The demo ships no model quality card yet: one comes from the first real night on the made-up life.']);
    expect(target.querySelector('.none')).toBeNull();
    unmount(app);
    app = undefined;
    await open(data({ source: 'demo', shipped: { earlier_setup: false } }), 'demo');
    expect(texts('.demo-line')[0]).toBe('This is the demo\'s shipped card, from a real night on the made-up life (2026-11-20).');
  });

  test('fixed words when the cards cannot be read', async () => {
    await open({ status: 503, body: { error: 'quality-unreadable', message: 'the model quality cards could not be read just now' } });
    expect(texts('.problem')).toEqual(['the model quality cards could not be read just now']);
  });
});
