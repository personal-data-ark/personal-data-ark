// The docking picture's states as plain functions (Part J2, DR-57), without a browser: each step's
// moments (where the AI's port is, the locks, whether the spins are matched), the play between two
// moments, the ports' turning (out of step, then matched and together), the drawing's numbers and
// the words a screen reader hears.
import { describe, expect, test } from 'vitest';
import { between, CATCH_RATE, describe as words, FAR_RATE, gap, geometry, moment, NEAR_RATE, stageOf, STEPS, stillSpin, turn }
  from '../src/lib/dock.js';

const off = (p) => Math.abs(p.x) + Math.abs(p.y);

describe('the moments', () => {
  test('five steps, each with its title', () => {
    expect(STEPS.map((s) => s.title)).toEqual(['Choose your AI', 'Line up', 'Match the spin', 'Lock', 'Docked']);
  });

  test('choose: far off, small, unlocked, out of step', () => {
    const p = moment(0);
    expect(off(p)).toBeGreaterThan(1);
    expect(p).toMatchObject({ lock: 0, matched: false, docked: false });
    expect(p.scale).toBeLessThan(0.5);
  });

  test('line up: in line, nearer, still out of step', () => {
    expect(moment(1, 'start')).toEqual(moment(0));
    const p = moment(1);
    expect(off(p)).toBe(0);
    expect(p).toMatchObject({ lock: 0, matched: false });
    expect(p.scale).toBeGreaterThan(moment(0).scale);
  });

  test("match the spin: starts where line up held, out of step; its moment has the spins matched", () => {
    expect(moment(2, 'start')).toEqual(moment(1));
    expect(moment(2)).toEqual({ ...moment(1), matched: true });
  });

  test('lock: closed in, locks open at its start, home at its moment; docked holds', () => {
    expect(moment(3, 'start')).toMatchObject({ scale: 1, lock: 0, matched: true });
    expect(moment(3)).toMatchObject({ scale: 1, lock: 1, matched: true, docked: false });
    expect(moment(4)).toMatchObject({ lock: 1, matched: true, docked: true });
    expect(moment(4, 'start')).toEqual(moment(4));
  });

  test('the spins are out of step until step 3 matches them, together after', () => {
    const matched = STEPS.map((_, i) => moment(i).matched);
    expect(matched).toEqual([false, false, true, true, true]);
  });

  test('a step out of range is the nearest one', () => {
    expect(moment(-1)).toEqual(moment(0));
    expect(moment(9)).toEqual(moment(4));
  });
});

describe('the play between moments', () => {
  test('eased from one to the other, held at the end', () => {
    const a = moment(0);
    const b = moment(1);
    expect(between(a, b, 0)).toMatchObject({ x: a.x, y: a.y, scale: a.scale });
    expect(between(a, b, 1)).toMatchObject({ x: b.x, y: b.y, scale: b.scale });
    const mid = between(a, b, 0.5);
    expect(mid.x).toBeCloseTo((a.x + b.x) / 2);
    expect(between(a, b, 2)).toEqual(between(a, b, 1));
  });

  test('a match is never shown before it is reached; a backing off unmatches at once', () => {
    expect(between(moment(1), moment(2), 0.99).matched).toBe(false);
    expect(between(moment(1), moment(2), 1).matched).toBe(true);
    expect(between(moment(2), moment(2, 'start'), 0.01).matched).toBe(false);
  });

  test('the locks move with the play', () => {
    expect(between(moment(3, 'start'), moment(3), 0.5).lock).toBeCloseTo(0.5);
  });
});

describe('the spins', () => {
  test('out of step: each turns at its own rate, so the gap keeps changing', () => {
    let s = { near: 0, far: 0 };
    const gaps = [];
    for (let i = 0; i < 4; i += 1) {
      s = turn(s, 0.5, false);
      gaps.push(Math.round(gap(s.far, s.near)));
    }
    expect(s.near).toBeCloseTo(4 * 0.5 * NEAR_RATE);
    expect(new Set(gaps).size).toBe(4);
    expect(FAR_RATE).not.toBe(NEAR_RATE);
  });

  test('matched: the AI port catches up, then turns with the Ark port; neither ever stops', () => {
    let s = { near: 10, far: 150 };
    const before = Math.abs(gap(s.far, s.near));
    s = turn(s, 0.1, true);
    expect(Math.abs(gap(s.far, s.near))).toBeCloseTo(before - CATCH_RATE * 0.1, 5);
    for (let i = 0; i < 40; i += 1) s = turn(s, 0.1, true);
    expect(gap(s.far, s.near)).toBeCloseTo(0, 6);
    const near = s.near;
    s = turn(s, 0.5, true);
    expect(s.near).toBeCloseTo((near + NEAR_RATE * 0.5) % 360);
    expect(gap(s.far, s.near)).toBeCloseTo(0, 6);
  });

  test('the gap is folded the short way round', () => {
    expect(gap(350, 10)).toBe(-20);
    expect(gap(10, 350)).toBe(20);
    expect(gap(190, 0)).toBe(-170);
  });

  test('a still picture shows the teeth facing when matched, apart when not', () => {
    expect(gap(stillSpin(true).far, stillSpin(true).near)).toBe(0);
    expect(Math.abs(gap(stillSpin(false).far, stillSpin(false).near))).toBeGreaterThan(20);
  });
});

describe("the drawing's numbers and words", () => {
  test('the AI port sits at its pose; the locks travel in and show as they close', () => {
    const open = geometry(moment(3, 'start'), { near: 0, far: 0 });
    const home = geometry(moment(3), { near: 0, far: 0 });
    expect(open.far.cx).toBe(open.near.cx);
    expect(home.latch.at).toBeLessThan(open.latch.at);
    expect(home.latch.shown).toBe(1);
    expect(open.grip).toBe(0);
    expect(home.grip).toBeGreaterThan(0);
    const far = geometry(moment(0), { near: 0, far: 38 });
    expect(far.far.cx).toBeGreaterThan(far.near.cx);
    expect(far.far.cy).toBeLessThan(far.near.cy);
    expect(far.spinOff).toBe(38);
  });

  test("the text equivalent says where the AI's port is and how the spins stand", () => {
    expect(words(moment(0), 'Claude')).toBe("Claude's port is far off and out of line with your Ark's port; the two spins are out of step.");
    expect(words(moment(1), 'Claude')).toContain('in line with');
    expect(words(moment(2), 'Claude')).toContain('the two spins are matched');
    expect(words(moment(3, 'start'), 'Claude')).toContain('the locks still open');
    expect(words(moment(3), 'Claude')).toContain('the locks are home');
    expect(words(moment(4), 'Claude')).toContain('docked');
  });
});

describe('the stage handed to the picture (DR-388)', () => {
  test("step 5 before the person says the AI is connected is held at Lock's end, the locks home; Docked once they do", () => {
    expect(stageOf(4, 'held', false)).toEqual({ step: 3, phase: 'held' });
    expect(moment(stageOf(4, 'held', false).step)).toMatchObject({ lock: 1, docked: false });
    expect(stageOf(4, 'held', true)).toEqual({ step: 4, phase: 'held' });
    for (const step of [0, 1, 2, 3]) {
      expect(stageOf(step, 'start', false)).toEqual({ step, phase: 'start' });
    }
  });
});
