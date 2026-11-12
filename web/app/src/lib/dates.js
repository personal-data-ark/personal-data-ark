// Days, as the page counts them: ISO dates (YYYY-MM-DD), worked out against the "today" the
// server gives (the demo's anchor, or a pinned day) or, when it gives none, the device's own
// date. Nothing here reads the clock but `localToday`, so the tests pin every day.

const DAY = 86_400_000;
const WEEKDAYS = ['sunday', 'monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday'];
const SHORT = Object.fromEntries(WEEKDAYS.map((name, i) => [name.slice(0, 3), i]));
const QUICK = /^(.*\S)\s*,\s*([A-Za-z]+|\d{4}-\d{2}-\d{2})\s*$/;

const toTime = (iso) => Date.parse(`${iso}T00:00:00Z`);
const toIso = (time) => new Date(time).toISOString().slice(0, 10);

export function addDays(iso, days) {
  return toIso(toTime(iso) + days * DAY);
}

export function daysBetween(from, to) {
  return Math.round((toTime(to) - toTime(from)) / DAY);
}

export function weekdayOf(iso) {
  return new Date(toTime(iso)).getUTCDay();
}

export function isRealDate(text) {
  return /^\d{4}-\d{2}-\d{2}$/.test(text) && toIso(toTime(text)) === text;
}

/** The device's own date (what "today" is when the server pins none). */
export function localToday(now = new Date()) {
  const pad = (n) => String(n).padStart(2, '0');
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}

/** The day a word names, counted from `today`: today, tomorrow, a weekday (the coming one,
 *  today included), or an ISO date; null for anything else. */
export function dayFromWord(word, today) {
  const w = word.toLowerCase();
  if (w === 'today') return today;
  if (w === 'tomorrow') return addDays(today, 1);
  const index = WEEKDAYS.includes(w) ? WEEKDAYS.indexOf(w) : Object.hasOwn(SHORT, w) ? SHORT[w] : -1;
  if (index >= 0) return addDays(today, (index - weekdayOf(today) + 7) % 7);
  return isRealDate(word) ? word : null;
}

/** "pick up dry cleaning, Friday" -> { title: 'pick up dry cleaning', due_on: <that Friday> }.
 *  A title without a day after its last comma is kept whole, with no due date. */
export function parseQuickAdd(text, today) {
  const whole = text.trim();
  const match = QUICK.exec(whole);
  if (match) {
    const day = dayFromWord(match[2], today);
    if (day) return { title: match[1].trim(), due_on: day };
  }
  return { title: whole, due_on: null };
}

/** A due date in words: Today, Tomorrow, Yesterday, a weekday within the coming week, else the date. */
export function dueLabel(due, today) {
  const gap = daysBetween(today, due);
  if (gap === 0) return 'Today';
  if (gap === 1) return 'Tomorrow';
  if (gap === -1) return 'Yesterday';
  if (gap > 1 && gap < 7) {
    const name = WEEKDAYS[weekdayOf(due)];
    return name[0].toUpperCase() + name.slice(1);
  }
  const options = { weekday: 'short', day: 'numeric', month: 'short', timeZone: 'UTC' };
  if (Math.abs(gap) > 300) options.year = 'numeric';
  return new Intl.DateTimeFormat(undefined, options).format(new Date(toTime(due)));
}

/** Open errands by when they are due, and the done ones, latest first; dropped ones are left out. */
export function groupErrands(errands, today) {
  const groups = { overdue: [], today: [], upcoming: [], anyday: [], done: [] };
  for (const errand of errands) {
    if (errand.state === 'done') groups.done.push(errand);
    else if (errand.state !== 'open') continue;
    else if (!errand.due_on) groups.anyday.push(errand);
    else if (errand.due_on < today) groups.overdue.push(errand);
    else if (errand.due_on === today) groups.today.push(errand);
    else groups.upcoming.push(errand);
  }
  const byDue = (a, b) => (a.due_on < b.due_on ? -1 : a.due_on > b.due_on ? 1 : a.errand_id - b.errand_id);
  groups.overdue.sort(byDue);
  groups.upcoming.sort(byDue);
  groups.done.sort((a, b) => (a.done_at < b.done_at ? 1 : a.done_at > b.done_at ? -1 : b.errand_id - a.errand_id));
  return groups;
}
