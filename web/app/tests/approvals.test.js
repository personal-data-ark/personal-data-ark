// Stage F's pages in jsdom, against a fake page's server: Approvals (a card shows what would leave,
// to whom, why as quoted text, and its ticket; Send once and Not this time go to the page's server
// with its write header; a notification's address opens the page at its card), Domains (S2, docs/scenarios.md: Email
// from basics to summary; the connector's controls, stage H's S5), the Log (newest first, with
// each answer's rule and level), and the service worker's push and tap.
import { readFileSync } from 'node:fs';
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';
import { mount, unmount } from 'svelte';
import App from '../src/App.svelte';
import { fakeServer, settle, testNames } from './helpers.js';

const names = testNames();
const CARD = 'c-madeUpCard0000000001';
const OTHER_CARD = 'c-madeUpCard0000000002';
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

async function open(hash, options = {}) {
  window.location.hash = hash;
  const server = fakeServer({ names, ...options });
  app = mount(App, { target });
  await settle();
  return server;
}

function card(id, fields = {}) {
  return {
    card: id, kind: 'release', state: 'waiting', caller: 'claude', contract: 'claude@1', domain: 'errands',
    given: 'basics', asked: 'basics', held: 'contacts', purpose: 'to book the plumber <b>today</b>',
    ticket: `t-ticket-of-${id}`, ticket_state: 'waiting', wiped: false,
    value: [{ record: 4, text: '[phone of Person A]: 555-0142' }],
    created_at: '2026-10-05T09:00:00+00:00', lapses_at: '2026-10-05T10:00:00+00:00', answered_at: null, ...fields,
  };
}

const CALLER = {
  caller: 'claude', kind: 'outside', on: true, contract: 'claude@1',
  levels: { mail: { level: 'basics', beyond: 'ask' }, calendar: { level: 'summary', beyond: 'ask' },
    errands: { level: 'summary', beyond: 'never' } },
};

describe('approvals', () => {
  test('a card shows what would leave, to whom, why (quoted, as text) and its ticket', async () => {
    await open('#/approvals', { cards: [card(CARD)] });
    expect(target.querySelector('h2').textContent).toBe(names['pages.approvals']);
    const shown = target.querySelector(`[data-card="${CARD}"]`);
    expect(shown.querySelector('.value').textContent).toContain('[phone of Person A]: 555-0142');
    expect(shown.querySelector('.card-title').textContent).toContain(names['callers.claude']);
    expect(shown.querySelector('.card-title').textContent).toContain(names['domains.errands']);
    expect(shown.querySelector('.purpose').textContent).toBe('to book the plumber <b>today</b>');
    expect(shown.querySelector('b')).toBeNull();
    expect(shown.textContent).toContain('claude@1');
    expect(shown.textContent).toContain(`t-ticket-of-${CARD}`);
    const buttons = [...shown.querySelectorAll('.answers button')].map((b) => b.textContent);
    expect(buttons).toEqual([names['cards.send_once'], names['cards.not_this_time']]);
  });

  test('Send once goes to the page server once, with the write header, and the card says so', async () => {
    const server = await open('#/approvals', { cards: [card(CARD)] });
    target.querySelector(`[data-card="${CARD}"] .answers button.primary`).click();
    await settle();
    const sent = server.requests.filter((r) => r.method === 'POST');
    expect(sent).toHaveLength(1);
    expect(sent[0]).toMatchObject({ path: `/api/cards/${CARD}/answer`, body: { answer: 'send-once' } });
    expect(sent[0].headers['X-Ark-Request']).toBe('page');
    const shown = target.querySelector(`[data-card="${CARD}"]`);
    expect(shown.querySelector('.answers')).toBeNull();
    expect(shown.querySelector('.state').textContent).toContain('Sent once');
    expect(target.querySelector('[data-section="waiting"] .empty')).not.toBeNull();
  });

  test('Not this time is sent as not-this-time', async () => {
    const server = await open('#/approvals', { cards: [card(CARD)] });
    [...target.querySelectorAll('.answers button')].at(-1).click();
    await settle();
    expect(server.requests.at(-1).body).toEqual({ answer: 'not-this-time' });
    expect(target.querySelector(`[data-card="${CARD}"] .state`).textContent).toContain('Not sent');
  });

  test("a notification's address opens the page at its card, marked, even when it is not listed", async () => {
    const server = await open(`#/approvals/${CARD}`, { cards: [card(OTHER_CARD)], unlisted: [card(CARD)] });
    expect(target.querySelector('nav a[aria-current="page"]').textContent).toBe(names['pages.approvals']);
    expect(server.requests.some((r) => r.path === `/api/cards/${CARD}`)).toBe(true);
    expect(target.querySelector('.card.focused')?.dataset.card).toBe(CARD);
  });

  test('following a second notification while the page is open marks the new card', async () => {
    await open('#/approvals', { cards: [card(CARD), card(OTHER_CARD)] });
    expect(target.querySelector('.card.focused')).toBeNull();
    window.location.hash = `#/approvals/${OTHER_CARD}`;
    window.dispatchEvent(new HashChangeEvent('hashchange'));
    await settle();
    expect(target.querySelector('.card.focused').dataset.card).toBe(OTHER_CARD);
  });

  test('without notifications set up, the page says so and offers no switch', async () => {
    await open('#/approvals', { cards: [] });
    expect(target.querySelector('.push').dataset.push).toBe('not-set-up');
    expect(target.querySelector('.push button')).toBeNull();
    expect(target.querySelector('.empty')).not.toBeNull();
  });
});

describe('domains (S2)', () => {
  test('shows each domain under its own name with what the caller may see, and changes Email to summary', async () => {
    const server = await open('#/domains', { callers: [CALLER] });
    const rows = [...target.querySelectorAll('[data-caller="claude"] tbody tr')];
    expect(rows.map((r) => r.querySelector('th').textContent)).toEqual(
      ['mail', 'calendar', 'errands'].map((d) => names[`domains.${d}`]));
    const mail = target.querySelector('[data-domain="mail"] select.level');
    expect(mail.value).toBe('basics');
    expect([...mail.options].map((o) => o.textContent)).toEqual(
      ['none', 'summary', 'basics', 'full'].map((l) => names[`levels.${l}`]));
    expect(target.querySelector('[data-domain="errands"] select.beyond').value).toBe('never');
    expect(target.querySelector('[data-beyond-unused]')).toBeNull();      // no domain at none: every beyond applies
    mail.value = 'summary';
    mail.dispatchEvent(new Event('change', { bubbles: true }));
    await settle();
    const change = server.requests.at(-1);
    expect(change).toMatchObject({ method: 'PATCH', path: '/api/callers/claude',
      body: { levels: { mail: { level: 'summary' } } } });
    expect(change.headers['X-Ark-Request']).toBe('page');
    expect(target.querySelector('[data-domain="mail"] select.level').value).toBe('summary');
    expect(target.querySelector('.hint').textContent).toContain('claude@2');
  });

  test('DR-391: a caller at none in a domain shows none there, its beyond greyed as not applying', async () => {
    const nothing = { level: 'none', beyond: 'ask' };
    const chatgpt = { caller: 'chatgpt', kind: 'outside', on: false, contract: 'chatgpt@1',
      levels: { mail: nothing, calendar: nothing, errands: { level: 'summary', beyond: 'ask' } } };
    const server = await open('#/domains', { callers: [chatgpt] });
    const row = (d) => target.querySelector(`[data-caller="chatgpt"] [data-domain="${d}"]`);
    expect(row('mail').querySelector('select.level').value).toBe('none');
    expect(row('mail').querySelector('select.beyond').disabled).toBe(true);
    expect(row('mail').querySelector('[data-beyond-unused]')).not.toBeNull();
    expect(row('errands').querySelector('select.beyond').disabled).toBe(false);
    expect(row('errands').querySelector('[data-beyond-unused]')).toBeNull();
    const errands = row('errands').querySelector('select.level');
    errands.value = 'none';
    errands.dispatchEvent(new Event('change', { bubbles: true }));
    await settle();
    expect(server.requests.at(-1)).toMatchObject({ method: 'PATCH', path: '/api/callers/chatgpt',
      body: { levels: { errands: { level: 'none' } } } });
    expect(row('errands').querySelector('select.beyond').disabled).toBe(true);
  });

  test("DR-391: the Ark's own assistant at none somewhere says Chat gets nothing there", async () => {
    const own = { caller: 'assistant', kind: 'assistant', on: true, contract: 'assistant@2',
      levels: { mail: { level: 'none', beyond: 'never' }, calendar: { level: 'full', beyond: 'never' },
        errands: { level: 'full', beyond: 'never' } } };
    await open('#/domains', { callers: [CALLER, own] });
    const folded = target.querySelector('[data-own-assistant]');
    expect(folded.querySelector('[data-below-full]')).toBeNull();          // none is not "placeholders"
    expect(folded.querySelector('[data-at-none]').textContent).toContain(names['domains.mail']);
  });

  test("S5: the connector's switch turns off and on, the window opens, a spike close reopens", async () => {
    const connector = { set_up: true, switch: true, closed: true, refused: 52, window: 0, window_seconds: 300,
      signed_out_at: null };
    const server = await open('#/domains', { callers: [CALLER], connector });
    const section = target.querySelector('.connector');
    expect(section.dataset.connector).toBe('set-up');
    expect(section.querySelector('[data-closed]').textContent).toContain('52');
    const button = (words) => [...section.querySelectorAll('button')].find((b) => b.textContent.trim().startsWith(words));
    expect(button('Open sign-ins').disabled).toBe(true);
    button('Reopen').click();
    await settle();
    expect(server.requests.at(-1)).toMatchObject({ method: 'PATCH', path: '/api/connector', body: { reopen: true } });
    expect(server.requests.at(-1).headers['X-Ark-Request']).toBe('page');
    section.querySelector('button.switch').click();
    await settle();
    expect(server.requests.at(-1).body).toEqual({ on: false });
    expect(section.querySelector('[data-switch]').dataset.switch).toBe('off');
    section.querySelector('button.switch').click();
    await settle();
    expect(section.querySelector('[data-switch]').dataset.switch).toBe('on');
    button('Open sign-ins').click();
    await settle();
    expect(server.requests.at(-1).body).toEqual({ window: 'open' });
    expect(section.querySelector('[data-window]').textContent).toContain('5:00');
    expect(section.querySelector('[data-pairing]').textContent).toBe('4829 1375');
  });

  test('a window closed by wrong pairing codes says so until the user opens it again', async () => {
    const connector = { set_up: true, switch: true, closed: false, refused: 0, window: 0, window_seconds: 300,
      window_ended: 'wrong-codes', signed_out_at: null };
    await open('#/domains', { callers: [CALLER], connector });
    const section = target.querySelector('.connector');
    expect(section.querySelector('[data-window-ended="wrong-codes"]').textContent).toContain('wrong pairing');
    const button = [...section.querySelectorAll('button')].find((b) => b.textContent.trim().startsWith('Open sign-ins'));
    button.click();
    await settle();
    expect(section.querySelector('[data-window-ended]')).toBeNull();
    expect(section.querySelector('[data-pairing]').textContent).toBe('4829 1375');
  });

  test('a consent card shows its code, client and callback, and Allow answers it', async () => {
    const consent = { card: CARD, kind: 'consent', state: 'waiting', caller: 'claude', code: 'K7Q2MX', pairing: '48291375',
      client: 'https://claude.ai/oauth/mcp-oauth-client-metadata', redirect: 'https://claude.ai/api/mcp/auth_callback',
      created_at: '2026-10-05T09:00:00+00:00', lapses_at: '2026-10-05T09:10:00+00:00', value: [], purpose: null };
    const server = await open('#/approvals', { cards: [consent] });
    const shown = target.querySelector('[data-kind="consent"]');
    expect(shown.textContent).toContain('K7Q2MX');
    expect(shown.querySelector('[data-pairing]').textContent).toBe('48291375');
    expect(shown.textContent).toContain('auth_callback');
    expect(shown.textContent).toContain('Compare the code below with the one on the sign-in page');
    expect(shown.textContent).toContain('If you did not start this sign-in moments ago, refuse it');
    expect(shown.textContent).toContain('this card cannot tell your own account from someone else');
    const allow = [...shown.querySelectorAll('button')].find((b) => b.textContent === 'Allow');
    allow.click();
    await settle();
    expect(server.requests.at(-1)).toMatchObject({ method: 'POST', path: `/api/cards/${CARD}/answer`,
      body: { answer: 'send-once' } });
  });

  test("DR-322: the switch says what it does, and the state is said beside it", async () => {
    const connector = { set_up: true, switch: true, closed: false, refused: 0, window: 0, window_seconds: 300,
      signed_out_at: null };
    const server = await open('#/domains', { callers: [CALLER], connector });
    const section = target.querySelector('.connector');
    const control = section.querySelector('button.switch');
    expect(control.textContent.trim()).toBe('Turn outside access off');
    expect(control.hasAttribute('aria-pressed')).toBe(false);
    expect(section.querySelector('[data-switch]').textContent).toContain('On: callers from outside are answered.');
    control.click();
    await settle();
    expect(server.requests.at(-1).body).toEqual({ on: false });
    expect(section.querySelector('button.switch').textContent.trim()).toBe('Turn outside access on');
    expect(section.querySelector('[data-switch]').textContent).toContain('Off: every call from outside is refused.');
  });

  test('DR-322: signing every outside client out is apart from the switch, and asks on the page first', async () => {
    const connector = { set_up: true, switch: true, closed: false, refused: 0, window: 0, window_seconds: 300,
      signed_out_at: null };
    const server = await open('#/domains', { callers: [CALLER], connector });
    const section = target.querySelector('.connector');
    const head = section.querySelector('.caller-head');
    const first = section.querySelector('[data-sign-out]');
    expect(head.contains(first)).toBe(false);                 // not beside the switch any more
    expect(first.classList.contains('danger')).toBe(true);
    const box = section.querySelector('[data-sign-out-all]');                     // under a line of its own, right
    expect(box.previousElementSibling).toBe(head);                                // after the switch (DR-397's order)
    const before = server.requests.length;
    first.click();
    await settle();
    expect(server.requests.length).toBe(before);              // the first press only asks
    const ask = section.querySelector('[data-sign-out-ask]');
    expect(ask.getAttribute('role')).toBe('alertdialog');
    expect(ask.textContent.replace(/\s+/g, ' ')).toContain('must sign in again with a new pairing code');
    section.querySelector('[data-sign-out-keep]').click();
    await settle();
    expect(server.requests.length).toBe(before);              // kept: nothing sent
    expect(section.querySelector('[data-sign-out-ask]')).toBeNull();
    section.querySelector('[data-sign-out]').click();
    await settle();
    section.querySelector('[data-sign-out-yes]').click();
    await settle();
    expect(server.requests.at(-1)).toMatchObject({ method: 'PATCH', path: '/api/connector', body: { sign_out: true } });
    expect(server.requests.at(-1).headers['X-Ark-Request']).toBe('page');
    expect(target.querySelector('.hint').textContent).toContain('Every outside sign-in has ended.');
    expect(section.querySelector('[data-sign-out-ask]')).toBeNull();
  });

  test("DR-323: the Ark's own assistant comes below the outside callers, folded, named for what it is", async () => {
    const full = { level: 'full', beyond: 'never' };
    const own = { caller: 'assistant', kind: 'assistant', on: true, contract: 'assistant@1',
      levels: { mail: full, calendar: full, errands: full } };
    await open('#/domains', { callers: [own, CALLER] });          // the gateway lists them by id: assistant first
    const rows = [...target.querySelectorAll('.caller')];
    expect(rows.map((r) => r.dataset.caller)).toEqual(['claude', 'assistant']);
    const folded = target.querySelector('[data-own-assistant]');
    expect(folded.tagName).toBe('DETAILS');
    expect(folded.open).toBe(false);
    const said = (el) => el.textContent.replace(/\s+/g, ' ').trim();
    expect(said(folded.querySelector('summary'))).toBe(
      `Your Ark's own assistant (${names['pages.chat']}, on this computer's model): sees everything by default`);
    expect(said(folded)).toContain('This is not an outside AI');
    expect(folded.querySelector('[data-below-full]')).toBeNull();     // at full everywhere: no warning
    expect(folded.querySelectorAll('select.level').length).toBe(3);   // its levels are still there, folded
    expect(folded.querySelector('button.switch')).not.toBeNull();
  });

  test("DR-323: the Ark's own assistant below full says what Chat then shows", async () => {
    const own = { caller: 'assistant', kind: 'assistant', on: true, contract: 'assistant@2',
      levels: { mail: { level: 'basics', beyond: 'never' }, calendar: { level: 'full', beyond: 'never' },
        errands: { level: 'full', beyond: 'never' } } };
    const server = await open('#/domains', { callers: [CALLER, own] });
    const folded = target.querySelector('[data-own-assistant]');
    const warning = folded.querySelector('[data-below-full]');
    expect(warning.textContent).toContain(names['domains.mail']);
    expect(warning.textContent).toContain('placeholders');
    const mail = folded.querySelector('[data-domain="mail"] select.level');
    mail.value = 'full';
    mail.dispatchEvent(new Event('change', { bubbles: true }));
    await settle();
    expect(server.requests.filter((r) => r.method === 'PATCH').at(-1)).toMatchObject({ path: '/api/callers/assistant',
      body: { levels: { mail: { level: 'full' } } } });
    expect(target.querySelector('[data-own-assistant] [data-below-full]')).toBeNull();
  });

  test('with only the assistant, the outside list says no outside AI yet', async () => {
    const full = { level: 'full', beyond: 'never' };
    await open('#/domains', { callers: [{ caller: 'assistant', kind: 'assistant', on: true, contract: 'assistant@1',
      levels: { mail: full, calendar: full, errands: full } }] });
    expect(target.querySelector('.domains').textContent).toContain('No outside AI yet.');
    expect(target.querySelector('[data-own-assistant]')).not.toBeNull();
  });

  test("the connector's switch is shown as it stands, with no control before the connector exists", async () => {
    await open('#/domains', { callers: [CALLER] });
    const connector = target.querySelector('.connector');
    expect(connector.dataset.connector).toBe('not-set-up');
    expect(connector.querySelector('h3').textContent).toBe(names['pages.connector']);
    expect(connector.querySelector('button, input, select')).toBeNull();
    expect(target.querySelector('[data-failed-deletes]')).toBeNull();
  });

  test("DR-95: the assistant's failed deletes of its sessions are said, never silent", async () => {
    await open('#/domains', { callers: [CALLER], failedDeletes: { ask: 1, chat: 2 } });
    const said = target.querySelector('[data-failed-deletes]');
    expect(said.dataset.failedDeletes).toBe('3');
    expect(said.classList.contains('problem')).toBe(true);
    expect(said.textContent).toContain('could not delete 3 of its sessions');
  });
});

describe('log', () => {
  test('every crossing newest first, with the rule and level each used, and what crossed as text', async () => {
    const entries = [
      { log_id: 9, at: '2026-10-05T09:05:00+00:00', caller_id: 'claude', contract: 'claude@2', tool: 'get_details',
        domain: 'mail', purpose: 'who waits on me', status: 'ok', reason: null, rule: 'mail: summary, beyond ask',
        level: 'summary', ticket_id: null, crossed: { text: 'Email, this week, at summary. <i>12</i> messages' } },
      { log_id: 8, at: '2026-10-05T09:04:00+00:00', caller_id: 'claude', contract: 'claude@2', tool: 'levels',
        domain: null, purpose: null, status: 'changed', reason: null, rule: 'mail: summary, beyond ask', level: null,
        ticket_id: null, crossed: { levels: { mail: { level: 'summary' } } } },
      { log_id: 7, at: '2026-10-05T09:00:00+00:00', caller_id: 'claude', contract: 'claude@1', tool: 'get_details',
        domain: 'mail', purpose: 'who waits on me', status: 'ok', reason: null, rule: 'mail: basics, beyond ask',
        level: 'basics', ticket_id: null, crossed: { text: 'Email, this week, at basics.' } },
    ];
    await open('#/log', { log: entries });
    expect(target.querySelector('h2').textContent).toBe(names['pages.log']);
    const shown = [...target.querySelectorAll('[data-entry]')];
    expect(shown.map((e) => e.dataset.entry)).toEqual(['9', '8', '7']);
    expect(shown[0].querySelector('.rule').textContent).toContain('mail: summary, beyond ask');
    expect(shown[0].textContent).toContain(names['levels.summary']);
    expect(shown[2].querySelector('.rule').textContent).toContain('mail: basics, beyond ask');
    expect(shown[2].textContent).toContain(names['levels.basics']);
    expect(shown[0].querySelector('.crossed').textContent).toContain('<i>12</i>');
    expect(shown[0].querySelector('i')).toBeNull();
    expect(target.querySelector('button, select, input')).toBeNull();
    expect(target.querySelector('.placement')).toBeNull();
  });

  test("an answer's placement counts are shown as counts alone (DR-112)", async () => {
    const entries = [{ log_id: 3, at: '2026-10-05T09:05:00+00:00', caller_id: 'claude', contract: 'claude@2', tool: 'ask',
      domain: null, purpose: 'the week', status: 'ok', reason: null, rule: null, level: 'basics', ticket_id: null,
      crossed: { text: 'It came from [a person].', removed: 0, held: 0, names: 2, markers: 1 } }];
    await open('#/log', { log: entries });
    const line = target.querySelector('[data-entry="3"] .placement');
    expect(line.textContent).toContain('2 name(s), 1 line(s)');
  });

  test('numbers marked as not in the records are counted, per answer and over the entries shown (GF10)', async () => {
    const ask = (id, marked) => ({ log_id: id, at: '2026-10-05T09:05:00+00:00', caller_id: 'claude', contract: 'claude@2',
      tool: 'ask', domain: null, purpose: 'the week', status: 'ok', reason: null, rule: null, level: 'basics', ticket_id: null,
      crossed: { text: 'Seven came in.', removed: 0, held: 0, names: 0, markers: 0, ...(marked === undefined ? {} : { marked }) } });
    await open('#/log', { log: [ask(5, 2), ask(4, 0), ask(3, 1), ask(2)] });
    expect(target.querySelector('[data-entry="5"] .marks').textContent).toContain('2 number(s)');
    expect(target.querySelector('[data-entry="3"] .marks').textContent).toContain('1 number(s)');
    expect(target.querySelector('[data-entry="4"] .marks')).toBeNull();
    expect(target.querySelector('[data-entry="2"] .marks')).toBeNull();
    const total = target.querySelector('.marks-total');
    expect(total.dataset.marks).toBe('3');
    expect(total.textContent).toContain('not in the records: 3 (in 2 answers)');
  });
});

describe('the service worker', () => {
  function worker({ open = [] } = {}) {
    const listeners = {};
    const self = {
      location: new URL('https://page.example.ts.net/sw.js'),
      addEventListener: (kind, fn) => { listeners[kind] = fn; },
      registration: { showNotification: vi.fn(() => Promise.resolve()) },
      clients: { matchAll: vi.fn(() => Promise.resolve(open)), openWindow: vi.fn(() => Promise.resolve(null)) },
    };
    new Function('self', readFileSync('public/sw.js', 'utf8'))(self);
    const fire = async (kind, event) => {
      let waited;
      listeners[kind]({ ...event, waitUntil: (p) => { waited = p; } });
      await waited;
    };
    return { self, fire };
  }

  const pushed = (data) => ({ data: { json: () => data } });
  const tapped = (url) => ({ notification: { close: vi.fn(), data: { url } } });

  test('a push shows its fixed words and keeps the card address alone', async () => {
    const { self, fire } = worker();
    await fire('push', pushed({ title: names['app.title'], body: 'fixed words', card: CARD, url: `/#/approvals/${CARD}` }));
    expect(self.registration.showNotification).toHaveBeenCalledWith(names['app.title'], {
      body: 'fixed words', tag: CARD, data: { url: `https://page.example.ts.net/#/approvals/${CARD}` },
    });
  });

  test('a tap opens the page at the card; an address elsewhere is never followed', async () => {
    const { self, fire } = worker();
    await fire('notificationclick', tapped(`https://page.example.ts.net/#/approvals/${CARD}`));
    expect(self.clients.openWindow).toHaveBeenCalledWith(`https://page.example.ts.net/#/approvals/${CARD}`);
    await fire('push', pushed({ title: 't', body: 'b', card: 'https://collector.example/x', url: 'https://collector.example/x' }));
    expect(self.registration.showNotification.mock.calls[0][1].data.url).toBe('https://page.example.ts.net/#/approvals');
  });

  test('a tap with the page already open takes it to the card', async () => {
    const page = { url: 'https://page.example.ts.net/#/errands', focus: vi.fn(() => Promise.resolve()) };
    page.navigate = vi.fn(() => Promise.resolve(page));
    const { self, fire } = worker({ open: [page] });
    await fire('notificationclick', tapped(`https://page.example.ts.net/#/approvals/${CARD}`));
    expect(page.navigate).toHaveBeenCalledWith(`https://page.example.ts.net/#/approvals/${CARD}`);
    expect(page.focus).toHaveBeenCalled();
    expect(self.clients.openWindow).not.toHaveBeenCalled();
  });
});
