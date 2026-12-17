// The demo's mock AI signs in under Claude's id, and the user took the page's "Claude" for Claude itself (DR-396).
// While the server says the mock AI is that caller, no page names Claude for it: its heading, its contract, its cards
// and its log. Without that, Claude is Claude. And the header's mark is the Ark's ship, not a plain square.
import { afterEach, beforeEach, describe, expect, test } from 'vitest';
import { mount, unmount } from 'svelte';
import App from '../src/App.svelte';
import { contractName, outsideAbout } from '../src/lib/cards.js';
import { fakeServer, settle, testNames } from './helpers.js';

const plain = { ...testNames(), 'callers.claude': 'Claude' };
const beside = { ...plain, 'callers.claude': 'Mock AI', 'demo.mock_ai': 'claude' };
const levels = { mail: { level: 'summary', beyond: 'ask' }, calendar: { level: 'summary', beyond: 'ask' },
  errands: { level: 'summary', beyond: 'ask' } };
const claude = () => ({ caller: 'claude', kind: 'outside', on: true, contract: 'claude@10', levels: structuredClone(levels) });
const desktop = () => ({ caller: 'desktop', kind: 'local', on: true, contract: 'desktop@2', levels: structuredClone(levels) });
let app;
let target;

beforeEach(() => {
  target = document.createElement('div');
  document.body.replaceChildren(target);
});

afterEach(() => {
  if (app) unmount(app);
  app = undefined;
});

async function open(hash, options) {
  window.location.hash = hash;
  fakeServer({ mode: 'demo', ...options });
  app = mount(App, { target });
  await settle();
}

describe('the mock AI under its own name', () => {
  test('Domains names it, its contract and a saved change without Claude', async () => {
    await open('#/domains', { names: beside, callers: [claude(), desktop()] });
    const box = target.querySelector('[data-caller="claude"]');
    expect(box.querySelector('h3').textContent).toBe('Mock AI');
    expect(box.querySelector('.caller-head .quiet').textContent).toBe('contract 10');
    expect(target.querySelector('[data-caller="desktop"] .caller-head .quiet').textContent).toBe('desktop@2');
    const select = box.querySelector('tr[data-domain="mail"] select.level');
    select.value = 'basics';
    select.dispatchEvent(new Event('change', { bubbles: true }));
    await settle();
    expect(target.querySelector('.hint').textContent).toBe('Saved: Mock AI is now under contract 11.');
    expect(target.querySelector('section.domains').textContent).not.toMatch(/claude/i);
  });

  test('the Log names it, and not Claude', async () => {
    await open('#/log', { names: beside, log: [{ log_id: 1, at: '2026-10-05T09:00:00+00:00', caller_id: 'claude',
      contract: 'claude@10', tool: 'get_details', domain: 'mail', level: 'summary', status: 'ok', rule: null }] });
    const entry = target.querySelector('[data-entry="1"]');
    expect(entry.querySelector('.who').textContent).toBe('Mock AI');
    expect(entry.textContent).toContain('contract 10');
    expect(entry.textContent).not.toMatch(/claude/i);
  });

  test('its sign-in card speaks of its own page; a real Claude keeps the warning about its account', () => {
    const card = { kind: 'consent', caller: 'claude' };
    expect(outsideAbout(card, beside)).toContain('connecting Mock AI yourself just now, from its own page');
    expect(outsideAbout(card, beside)).not.toMatch(/claude/i);
    expect(outsideAbout(card, plain)).toContain('from your own Claude settings');
    expect(outsideAbout(card, plain)).toContain('would connect their account');
  });

  test('without the mock AI, Claude is Claude', async () => {
    await open('#/domains', { names: plain, callers: [claude()] });
    expect(target.querySelector('[data-caller="claude"] h3').textContent).toBe('Claude');
    expect(target.querySelector('[data-caller="claude"] .caller-head .quiet').textContent).toBe('claude@10');
    expect(contractName(plain, undefined, 'claude@3')).toBe('claude@3');
  });
});

test("the header's mark is the Ark's ship, hidden from screen readers", async () => {
  await open('#/errands', { names: plain });
  const mark = target.querySelector('header svg.mark');
  expect(mark.getAttribute('aria-hidden')).toBe('true');
  expect([...mark.children].map((part) => part.getAttribute('class'))).toEqual(['mark-roof', 'mark-deck', 'mark-hull']);
});
