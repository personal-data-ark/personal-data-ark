import { describe, expect, test } from 'vitest';
import { addDays, dayFromWord, dueLabel, groupErrands, localToday, parseQuickAdd } from '../src/lib/dates.js';

const MONDAY = '2026-10-05';

describe('quick add', () => {
  test.each([
    ['pick up dry cleaning, Friday', 'pick up dry cleaning', '2026-10-09'],
    ['pick up dry cleaning,friday', 'pick up dry cleaning', '2026-10-09'],
    ['call the plumber, fri', 'call the plumber', '2026-10-09'],
    ['water the plants, today', 'water the plants', MONDAY],
    ['post the parcel, Tomorrow', 'post the parcel', '2026-10-06'],
    ['renew the passport, 2026-12-01', 'renew the passport', '2026-12-01'],
    ['book the dentist, Monday', 'book the dentist', MONDAY],          // the coming Monday is today
    ['bread, milk, eggs', 'bread, milk, eggs', null],                    // no day after the last comma
    ['renew the passport, 2026-02-30', 'renew the passport, 2026-02-30', null],
    ['tidy up, constructor', 'tidy up, constructor', null],
    ['  just a title  ', 'just a title', null],
  ])('%s', (text, title, due) => {
    expect(parseQuickAdd(text, MONDAY)).toEqual({ title, due_on: due });
  });

  test('a weekday is the coming one, a week at most away', () => {
    expect(dayFromWord('Sunday', MONDAY)).toBe('2026-10-11');
    expect(dayFromWord('Friday', '2026-10-09')).toBe('2026-10-09');
    expect(dayFromWord('Thursday', '2026-10-09')).toBe('2026-10-15');
  });
});

describe('due dates in words', () => {
  test('near days by name, others by date', () => {
    expect(dueLabel(MONDAY, MONDAY)).toBe('Today');
    expect(dueLabel('2026-10-06', MONDAY)).toBe('Tomorrow');
    expect(dueLabel('2026-10-04', MONDAY)).toBe('Yesterday');
    expect(dueLabel('2026-10-09', MONDAY)).toBe('Friday');
    expect(dueLabel('2026-10-20', MONDAY)).toMatch(/20/);
  });

  test('days are counted across month and year ends', () => {
    expect(addDays('2026-12-31', 1)).toBe('2027-01-01');
    expect(addDays('2028-02-28', 1)).toBe('2028-02-29');
    expect(localToday(new Date(2026, 9, 5, 23, 59))).toBe(MONDAY);
  });
});

test('errands are grouped by when they are due, done ones latest first, dropped ones left out', () => {
  const e = (id, due, state = 'open', done_at = null) => ({ errand_id: id, title: `e${id}`, due_on: due, state, done_at });
  const groups = groupErrands([e(1, '2026-10-01'), e(2, MONDAY), e(3, '2026-10-09'), e(4, '2026-10-07'), e(5, null),
    e(6, null, 'done', '2026-10-02T10:00:00Z'), e(7, null, 'done', '2026-10-04T10:00:00Z'), e(8, MONDAY, 'dropped')], MONDAY);
  expect(groups.overdue.map((x) => x.errand_id)).toEqual([1]);
  expect(groups.today.map((x) => x.errand_id)).toEqual([2]);
  expect(groups.upcoming.map((x) => x.errand_id)).toEqual([4, 3]);
  expect(groups.anyday.map((x) => x.errand_id)).toEqual([5]);
  expect(groups.done.map((x) => x.errand_id)).toEqual([7, 6]);
});
