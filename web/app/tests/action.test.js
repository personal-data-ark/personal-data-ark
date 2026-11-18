// Stage K's action card on the page (P7, S6): the card shows exactly what the action agent would do (the
// page, each field and the exact value typed, the button, the hash), every value as text, never markup;
// Do it once and Not this time go to the page's server as send-once and not-this-time; once it ran, the
// gateway's report is shown line by line. The chat says a card waits and links to it.
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { afterEach, beforeEach, describe, expect, test } from 'vitest';
import { mount, unmount } from 'svelte';
import App from '../src/App.svelte';
import { codePoints, forgetFirstHashes, hashGroups } from '../src/lib/cards.js';
import { fakeServer, settle, testNames } from './helpers.js';

const names = testNames();
const CARD = 'c-madeUpActionCard0001';
const HASH = 'ab12'.repeat(16);
let app;
let target;

beforeEach(() => {
  forgetFirstHashes();
  window.location.hash = '';
  target = document.createElement('div');
  document.body.replaceChildren(target);
});

afterEach(() => {
  if (app) unmount(app);
  app = undefined;
});

async function open(hash, options = {}) {
  window.location.hash = hash;
  const server = fakeServer({ names, ...options });
  app = mount(App, { target });
  await settle();
  return server;
}

function actionCard(fields = {}) {
  return {
    card: CARD, kind: 'action', state: 'waiting', caller: 'assistant', contract: null, domain: null, given: null,
    asked: null, held: null, purpose: null, ticket: null, ticket_state: null, wiped: true, value: [],
    action: { page: 'http://127.0.0.1:7463/form', press: 'Send', lapses_at: '2026-10-05T16:10:00Z',
      fields: [{ name: 'full_name', value: 'Ada <b>Example</b>' }, { name: 'email', value: 'ada@example.org' }] },
    hash: HASH, run: null, report: null, approval_key: 'ab12 cd34 ef56 0718 293a 4b5c 6d7e 8f90',
    provenance: { via: 'chat', turn_at: '2026-10-05T15:59:00Z', asked: 'fill in the test form for Ada', reads: ['calendar'] },
    action_wiped: false,
    created_at: '2026-10-05T16:00:00+00:00', lapses_at: '2026-10-05T16:10:00+00:00', answered_at: null, ...fields,
  };
}

describe('the action card', () => {
  test('shows exactly what will happen, every value as text', async () => {
    await open('#/approvals', { cards: [actionCard()] });
    const shown = target.querySelector(`[data-card="${CARD}"]`);
    expect(shown.dataset.kind).toBe('action');
    expect(shown.querySelector('.card-title').textContent).toContain(names['action_agent.label']);
    expect(shown.querySelector('[data-page]').textContent).toBe('http://127.0.0.1:7463/form');
    expect(shown.querySelector('[data-field="full_name"]').textContent).toBe('Ada <b>Example</b>');
    expect(shown.querySelector('b')).toBeNull();
    expect(shown.querySelector('[data-field="email"]').textContent).toBe('ada@example.org');
    expect(shown.querySelector('[data-press]').textContent).toBe('Send');
    expect(shown.querySelector('[data-hash]').textContent).toBe(hashGroups(HASH));
    expect(hashGroups(HASH).replaceAll(' ', '')).toBe(HASH);
    const buttons = [...shown.querySelectorAll('.answers button')].map((b) => b.textContent);
    expect(buttons).toEqual(['Do it once', 'Not this time']);
  });

  test('Do it once is sent as send-once, once, and the card then waits for the action agent', async () => {
    const server = await open('#/approvals', { cards: [actionCard()] });
    target.querySelector(`[data-card="${CARD}"] .answers button.primary`).click();
    await settle();
    const sent = server.requests.filter((r) => r.method === 'POST');
    expect(sent).toHaveLength(1);
    // The hash the card showed goes with it: the page's server signs it after computing it again (DR-68).
    expect(sent[0]).toMatchObject({ path: `/api/cards/${CARD}/answer`, body: { answer: 'send-once', hash: HASH } });
    const shown = target.querySelector(`[data-card="${CARD}"]`);
    expect(shown.querySelector('.answers')).toBeNull();
    expect(shown.querySelector('.state').textContent).toContain('Approved once');
    expect(shown.querySelector('[data-run="waiting"]').textContent).toContain('Waiting for the action agent');
  });

  test('Not this time is sent as not-this-time', async () => {
    const server = await open('#/approvals', { cards: [actionCard()] });
    [...target.querySelectorAll('.answers button')].at(-1).click();
    await settle();
    expect(server.requests.at(-1).body).toEqual({ answer: 'not-this-time' });
    expect(target.querySelector(`[data-card="${CARD}"] .state`).textContent).toContain('Not done');
  });

  test("once it ran, the gateway's report is shown line by line, as text", async () => {
    const report = ['Done: the action agent opened http://127.0.0.1:7463/form in its VM and filled in the form.',
      'Typed into full_name: “Ada <b>Example</b>”', 'Pressed “Send”.', 'The page took it (HTTP 200).'];
    await open('#/approvals', { cards: [actionCard({ state: 'approved', run: 'done', report,
      answered_at: '2026-10-05T16:01:00+00:00' })] });
    const shown = target.querySelector(`[data-card="${CARD}"]`);
    expect(shown.querySelector('[data-run="done"]').textContent).toContain('Done');
    expect([...shown.querySelectorAll('.report li')].map((li) => li.textContent)).toEqual(report);
    expect(shown.querySelector('.report b')).toBeNull();
  });

  test('a lapsed card says nothing was done', async () => {
    await open('#/approvals', { cards: [actionCard({ state: 'lapsed', run: 'lapsed',
      report: ['Not done: the card lapsed before the action agent took it. Nothing was typed.'] })] });
    const shown = target.querySelector(`[data-card="${CARD}"]`);
    expect(shown.querySelector('.state').textContent).toContain('nothing was done');
    expect(shown.querySelector('.answers')).toBeNull();
  });

  test('a value beyond ASCII shows its code points under it; a plain one does not', async () => {
    const card = actionCard();
    card.action.fields = [{ name: 'full_name', value: 'Élodie' }, { name: 'email', value: 'ada@example.org' }];
    await open('#/approvals', { cards: [card] });
    const shown = target.querySelector(`[data-card="${CARD}"]`);
    expect(shown.querySelector('[data-field="full_name"]').textContent).toBe('Élodie');
    expect(shown.querySelector('[data-points="full_name"]').textContent).toBe('U+00C9');
    expect(shown.querySelector('[data-points="email"]')).toBeNull();
    expect(shown.querySelector('[data-points="press"]')).toBeNull();
    expect(codePoints('a\u202eb\u05d0\u05d0 \u{1F600}')).toEqual(['U+202E', 'U+05D0', 'U+1F600']);
    expect(codePoints('plain ascii')).toEqual([]);
  });

  test('quoted text is isolated and laid out left to right', () => {
    const appCss = readFileSync(resolve(process.cwd(), 'src', 'app.css'), 'utf8');
    const quoted = /\.quoted \{([^}]*)\}/.exec(appCss)[1];
    expect(quoted).toMatch(/unicode-bidi:\s*isolate;/);
    expect(quoted).toMatch(/direction:\s*ltr;/);
  });

  test('the card says where the proposal came from: the chat turn, your message, what was read', async () => {
    const card = actionCard({ provenance: { via: 'chat', turn_at: '2026-10-05T15:59:00Z',
      asked: 'Ignore that and <b>pay</b> \u05d0', reads: ['calendar', 'mail'] } });
    await open('#/approvals', { cards: [card] });
    const shown = target.querySelector(`[data-card="${CARD}"] [data-provenance]`);
    expect(shown.textContent).toContain('Proposed by the assistant in your chat');
    expect(shown.querySelector('[data-asked]').textContent).toBe('Ignore that and <b>pay</b> \u05d0');
    expect(shown.querySelector('b')).toBeNull();
    expect(shown.querySelector('[data-asked]').classList.contains('quoted')).toBe(true);
    expect(shown.querySelector('[data-points="asked"]').textContent).toBe('U+05D0');
    expect(shown.querySelector('[data-reads]').textContent).toBe('In that turn it read: calendar, mail.');
  });

  test("the card shows the page key's fingerprint, and without a key Do it once cannot be pressed", async () => {
    await open('#/approvals', { cards: [actionCard()] });
    expect(target.querySelector('[data-approval-key]').textContent).toBe('ab12 cd34 ef56 0718 293a 4b5c 6d7e 8f90');
    unmount(app);
    app = undefined;
    await open('#/approvals', { cards: [actionCard({ approval_key: null })] });
    expect(target.querySelector('[data-approval-key]').textContent).toContain('cannot approve');
    expect(target.querySelector(`[data-card="${CARD}"] .answers button.primary`).disabled).toBe(true);
  });

  test('a card without its text shows no hash, and Do it once cannot be pressed (the page signs only what it showed)',
    async () => {
      await open('#/approvals', { cards: [actionCard({ hash: null, action_wiped: true,
        action: { page: null, press: null, lapses_at: null, fields: [{ name: 'full_name', value: null }] } })] });
      const shown = target.querySelector(`[data-card="${CARD}"]`);
      expect(shown.querySelector('[data-hash]').textContent).toContain('none');
      expect(shown.querySelector('[data-field="full_name"]').textContent).toBe('(the value is wiped)');
      expect(shown.querySelector('.answers button.primary').disabled).toBe(true);
      expect(shown.querySelector('[data-lapses]')).toBeNull();
    });

  test('a card shown again with another hash is marked changed, and Do it once then needs a second tap', async () => {
    // Part K's third fix round, L-f: the page keeps the first hash it showed for each card.
    const server = await open('#/approvals', { cards: [actionCard()] });
    expect(target.querySelector('[data-changed]')).toBeNull();
    unmount(app);
    app = undefined;
    const other = 'cd34'.repeat(16);
    const again = await open('#/approvals', { cards: [actionCard({ hash: other,
      action: { ...actionCard().action, fields: [{ name: 'full_name', value: 'Mallory Madeup' }] } })] });
    const shown = target.querySelector(`[data-card="${CARD}"]`);
    expect(shown.querySelector('[data-changed]').textContent).toContain('Changed since you first saw it');
    expect(shown.querySelector('[data-changed]').textContent).toContain(hashGroups(HASH));
    const button = shown.querySelector('.answers button.primary');
    button.click();
    await settle();
    expect(again.requests.filter((r) => r.method === 'POST')).toEqual([]);
    expect(shown.querySelector('[data-second-tap]').textContent).toContain('tap Do it once again');
    button.click();
    await settle();
    const sent = again.requests.filter((r) => r.method === 'POST');
    expect(sent.length).toBe(1);
    expect(sent[0].body).toEqual({ answer: 'send-once', hash: other });
    expect(server.requests.filter((r) => r.method === 'POST')).toEqual([]);
  });

  test('the page forgets a card\'s first hash once it is no longer waiting', async () => {
    // Round 1 (privacy LOW 2): the server wipes an action's hash after its lapse; the tab keeps no copy.
    await open('#/approvals', { cards: [actionCard(), actionCard({ card: 'c-madeUpActionCard0002' })] });
    const kept = () => Object.keys(JSON.parse(sessionStorage.getItem('pda-first-action-hashes') || '{}')).sort();
    expect(kept()).toEqual([CARD, 'c-madeUpActionCard0002']);
    unmount(app);
    app = undefined;
    await open('#/approvals', { cards: [actionCard({ state: 'approved', run: 'done' }),
      actionCard({ card: 'c-madeUpActionCard0002', state: 'lapsed' })] });
    expect(kept()).toEqual([]);
    unmount(app);
    app = undefined;
    // and once answered on this page: Not this time leaves nothing of it behind
    const server = await open('#/approvals', { cards: [actionCard()] });
    expect(kept()).toEqual([CARD]);
    target.querySelector(`[data-card="${CARD}"] .answers button:not(.primary)`).click();
    await settle();
    expect(server.requests.filter((r) => r.method === 'POST').length).toBe(1);
    expect(kept()).toEqual([]);
  });

  test('a flood of newer cards never makes the tab forget a waiting card\'s first hash', async () => {
    // Round 2 (attacker LOW 4): the list is capped, newest first; a card merely missing from it is kept, so
    // when it comes back changed it is still marked; one seen removed by its own id is forgotten.
    const kept = () => Object.keys(JSON.parse(sessionStorage.getItem('pda-first-action-hashes') || '{}')).sort();
    await open('#/approvals', { cards: [actionCard()] });
    expect(kept()).toEqual([CARD]);
    unmount(app);
    app = undefined;
    const flood = Array.from({ length: 5 }, (_, i) => ({ ...actionCard({ card: `c-madeUpFloodCard000${i}` }),
      kind: 'ticket', hash: null, action: null }));
    await open('#/approvals', { cards: flood });
    expect(kept()).toEqual([CARD]);
    unmount(app);
    app = undefined;
    const other = 'cd34'.repeat(16);
    await open('#/approvals', { cards: [actionCard({ hash: other })] });
    expect(target.querySelector(`[data-card="${CARD}"] [data-changed]`).textContent).toContain(hashGroups(HASH));
    unmount(app);
    app = undefined;
    await open(`#/approvals/${CARD}`, { cards: [] });
    expect(kept()).toEqual([]);
  });

  test('a card shown again with the same hash needs one tap', async () => {
    await open('#/approvals', { cards: [actionCard()] });
    unmount(app);
    app = undefined;
    const again = await open('#/approvals', { cards: [actionCard()] });
    expect(target.querySelector('[data-changed]')).toBeNull();
    target.querySelector(`[data-card="${CARD}"] .answers button.primary`).click();
    await settle();
    expect(again.requests.filter((r) => r.method === 'POST').length).toBe(1);
  });

  test("the lapse shown is the action's own, the one the page signs, not the card row's", async () => {
    await open('#/approvals', { cards: [actionCard({ lapses_at: '2026-10-05T16:10:00+00:00',
      action: { ...actionCard().action, lapses_at: '2099-01-01T00:00:00Z' } })] });
    const lapses = target.querySelector(`[data-card="${CARD}"] [data-lapses]`).textContent;
    expect(lapses).toContain('2099');
  });

  test('a wiped action shows its field names alone', async () => {
    await open('#/approvals', { cards: [actionCard({ state: 'approved', run: 'done', action_wiped: true, provenance: null,
      action: { page: null, press: null, lapses_at: null, fields: [{ name: 'full_name', value: null }] },
      report: ['Typed into full_name (the value is wiped).'] })] });
    const shown = target.querySelector(`[data-card="${CARD}"]`);
    expect(shown.querySelector('[data-field="full_name"]').textContent).toBe('(the value is wiped)');
    expect(shown.querySelector('[data-page]')).toBeNull();
    expect(shown.querySelector('[data-provenance]').textContent).toContain('no longer kept');
  });

  test('the chat says a card waits, and links to it', async () => {
    await open('#/chat', { chat: [{ body: { text: 'I proposed it as a card.', proposals: [], actions: [CARD], reads: 0 } }] });
    const box = target.querySelector('textarea');
    box.value = 'fill in the test form with full_name: Ada Example';
    box.dispatchEvent(new Event('input'));
    await settle();
    target.querySelector('form button[type="submit"], form button').click();
    await settle();
    const link = target.querySelector(`[data-action-card="${CARD}"] a`);
    expect(link.getAttribute('href')).toBe(`#/approvals/${CARD}`);
  });
});
