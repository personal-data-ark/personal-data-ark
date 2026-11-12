// The page in jsdom, against a fake page's server: the shell shows the names it is given and
// nothing else; S3's first half (docs/scenarios.md) on the page (add "pick up dry cleaning, Friday", see it, tick one
// off, edit one), unticking; and the user's words shown as text, never as markup.
import { afterEach, beforeEach, describe, expect, test } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import App from '../src/App.svelte';
import { PAGES } from '../src/lib/pages.js';
import { byText, fakeServer, settle, testNames, type } from './helpers.js';

const names = testNames();
let app;
let target;

beforeEach(() => {
  window.location.hash = '';
  target = document.createElement('div');
  document.body.replaceChildren(target);
});

afterEach(() => {
  if (app) unmount(app);
  app = undefined;
});

async function open(options = {}) {
  const server = fakeServer({ names, ...options });
  app = mount(App, { target });
  await settle();
  return server;
}

const section = (key) => target.querySelector(`[data-section="${key}"]`);
const titles = (key) => [...(section(key)?.querySelectorAll('.title') ?? [])].map((el) => el.textContent);

describe('the shell', () => {
  test('shows the display names it is given, and the pages in order', async () => {
    await open();
    expect(document.title).toBe(names['app.title']);
    expect(target.querySelector('header h1').textContent).toBe(names['app.title']);
    const links = [...target.querySelectorAll('nav a')];
    expect(links.map((a) => a.textContent)).toEqual(PAGES.map((p) => names[`pages.${p.key}`]));
    expect(links.map((a) => a.getAttribute('href'))).toEqual(PAGES.map((p) => `#/${p.key}`));
    expect(target.querySelector('nav a[aria-current="page"]').textContent).toBe(names['pages.errands']);
    expect(target.querySelector('h2').textContent).toBe(names['pages.errands']);
  });

  test('later pages say what they will be, under their own names', async () => {
    await open();
    for (const page of PAGES.filter((p) => p.stage)) {
      window.location.hash = `#/${page.key}`;
      window.dispatchEvent(new HashChangeEvent('hashchange'));
      flushSync();
      expect(target.querySelector('h2').textContent).toBe(names[`pages.${page.key}`]);
      expect(target.querySelector('.later').textContent).toContain(`stage ${page.stage}`);
      if (page.key === 'chat') expect(target.textContent).toContain(names['assistant.name']);
    }
  });

  test('a refused visitor sees no names and no errands', async () => {
    const server = await open({ status: 403 });
    expect(target.textContent).toContain('admits its owner alone');
    expect(target.textContent).not.toContain(names['app.title']);
    expect(server.requests.map((r) => r.path)).toEqual(['/api/session']);
  });

  test('the demo says it is the made-up life', async () => {
    await open({ mode: 'demo' });
    expect(target.querySelector('.badge').textContent).toContain('made-up');
  });
});

describe('errands (S3, first half)', () => {
  test('add "pick up dry cleaning, Friday", see it due Friday', async () => {
    const server = await open();
    const input = target.querySelector('input[name="title"]');
    type(input, 'pick up dry cleaning, Friday');
    expect(target.querySelector('[data-testid="quick-due"]').textContent).toBe('Due Friday');
    input.form.requestSubmit();
    await settle();
    const post = server.requests.find((r) => r.method === 'POST');
    expect(post.body).toEqual({ title: 'pick up dry cleaning', due_on: '2026-10-09', notes: null });
    expect(post.headers['X-Ark-Request']).toBe('page');
    expect(titles('upcoming')).toEqual(['pick up dry cleaning']);
    expect(section('upcoming').querySelector('.due').textContent).toBe('Friday');
    expect(input.value).toBe('');
    expect(target.querySelector('[data-testid="open-count"]').textContent).toBe('1 open');
  });

  test('tick one off, and untick it', async () => {
    const server = await open({ errands: [
      { errand_id: 1, title: 'Return the library books', due_on: '2026-10-05', state: 'open', notes: null, done_at: null },
      { errand_id: 2, title: 'Water the plants', due_on: null, state: 'open', notes: null, done_at: null },
    ] });
    expect(titles('today')).toEqual(['Return the library books']);
    section('today').querySelector('input[type="checkbox"]').click();
    await settle();
    expect(server.requests.at(-1)).toMatchObject({ method: 'PATCH', path: '/api/errands/1', body: { state: 'done' } });
    expect(section('today')).toBeNull();
    byText(target, 'button', 'Done (1)').click();
    flushSync();
    expect(titles('done')).toEqual(['Return the library books']);
    section('done').querySelector('input[type="checkbox"]').click();
    await settle();
    expect(server.requests.at(-1).body).toEqual({ state: 'open' });
    expect(titles('today')).toEqual(['Return the library books']);
  });

  test('edit one: its title, its day, its notes', async () => {
    const server = await open({ errands: [
      { errand_id: 7, title: 'Book the dentist', due_on: '2026-10-01', state: 'open', notes: null, done_at: null },
    ] });
    expect(titles('overdue')).toEqual(['Book the dentist']);
    target.querySelector('button[aria-label="Edit: Book the dentist"]').click();
    flushSync();
    const form = target.querySelector('form[aria-label="Edit the errand"]');
    type(form.querySelector('input[name="title"]'), 'Book the dentist for a check-up');
    type(form.querySelector('input[name="due_on"]'), '2026-10-12');
    type(form.querySelector('textarea[name="notes"]'), 'Mornings are best');
    form.requestSubmit();
    await settle();
    expect(server.requests.at(-1)).toMatchObject({ method: 'PATCH', path: '/api/errands/7',
      body: { title: 'Book the dentist for a check-up', due_on: '2026-10-12', notes: 'Mornings are best' } });
    expect(titles('upcoming')).toEqual(['Book the dentist for a check-up']);
    expect(section('upcoming').querySelector('.notes').textContent).toBe('Mornings are best');
  });

  test('an empty title is not sent', async () => {
    const server = await open();
    type(target.querySelector('input[name="title"]'), '   ');
    target.querySelector('form').requestSubmit();
    await settle();
    expect(server.requests.some((r) => r.method === 'POST')).toBe(false);
    expect(target.querySelector('[role="alert"]')).not.toBeNull();
  });

  test("the user's words are shown as text, never as markup", async () => {
    const words = '<img src=x onerror="window.hit=1"><b>bold</b>';
    await open({ errands: [
      { errand_id: 3, title: words, due_on: null, state: 'open', notes: '<script>window.hit=2</script>', done_at: null },
    ] });
    expect(titles('anyday')).toEqual([words]);
    expect(target.querySelector('img')).toBeNull();
    expect(target.querySelector('b')).toBeNull();
    expect(target.querySelector('.errand script')).toBeNull();
    expect(window.hit).toBeUndefined();
  });
});
