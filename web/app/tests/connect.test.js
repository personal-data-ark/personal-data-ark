// "Connect an AI" on Domains (Part J2, DR-57), in jsdom against a fake page's server: each step's
// content; the real calls it makes (the page's existing ones) and none other; the countdown from the
// real window; the sign-in followed from the real state (its consent card, Allow, the gateway's
// signed-in entry); a failed sign-in backing off to step 3's start and saying why; the picture's
// moments; reduced motion; the plain controls kept.
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';
import { mount, unmount } from 'svelte';
import App from '../src/App.svelte';
import { AIS, SIGNS_IN } from '../src/lib/connect.js';
import { byText, fakeServer, settle, testNames } from './helpers.js';

const names = testNames();
const CARD = 'c-madeUpConsent000000001';
const PAIRING = '48291375';            // what the fake server's window gives
const PUBLIC = 'https://pda-connector.example.ts.net';
let app;
let target;
let realMatch;

const CALLER = {
  caller: 'claude', kind: 'outside', on: true, contract: 'claude@1',
  levels: { mail: { level: 'basics', beyond: 'ask' }, calendar: { level: 'summary', beyond: 'ask' },
    errands: { level: 'summary', beyond: 'never' } },
};

const connectorOf = (fields = {}) => ({ set_up: true, switch: true, closed: false, refused: 0, window: 0, window_seconds: 300,
  pairing: null, window_ended: null, signed_out_at: null, public_url: PUBLIC, ...fields });

const consent = (fields = {}) => ({ card: CARD, kind: 'consent', state: 'waiting', caller: 'claude', code: 'K7Q2MX',
  pairing: PAIRING, client: 'https://claude.ai/oauth/mcp-oauth-client-metadata',
  redirect: 'https://claude.ai/api/mcp/auth_callback', created_at: '2026-10-05T09:00:00+00:00',
  lapses_at: '2026-10-05T09:10:00+00:00', answered_at: null, value: [], purpose: null, ...fields });

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] });
  realMatch = window.matchMedia;
  globalThis.requestAnimationFrame = vi.fn(() => 1);
  globalThis.cancelAnimationFrame = vi.fn();
  window.location.hash = '';
  target = document.createElement('div');
  document.body.replaceChildren(target);
});

afterEach(() => {
  if (app) unmount(app);
  app = undefined;
  vi.useRealTimers();
  window.matchMedia = realMatch;
});

async function open(connector = connectorOf(), extra = {}) {
  window.location.hash = '#/domains';
  const server = fakeServer({ names, callers: [CALLER], connector, log: [{ log_id: 40, tool: 'ask', status: 'answered', crossed: {} }],
    ...extra });
  app = mount(App, { target });
  await settle();
  return server;
}

const section = () => target.querySelector('.connector');
const guide = () => target.querySelector('[data-connect-step]');
const click = async (el) => {
  el.click();
  await settle();
};
const button = (root, words) => [...root.querySelectorAll('button')].find((b) => b.textContent.replace(/\s+/g, ' ').trim().startsWith(words));
const tick = async (ms) => {
  vi.advanceTimersByTime(ms);
  await settle();
};

async function toStep3(server) {
  await click(section().querySelector('[data-connect-ai]'));
  await click(guide().querySelector('[data-next]'));
  await click(guide().querySelector('[data-next]'));
  expect(guide().dataset.connectStep).toBe('match');
  return server;
}

async function openSignIns(server) {
  await toStep3(server);
  await click(guide().querySelector('[data-open]'));
  expect(guide().querySelector('[data-pairing]').textContent).toBe('4829 1375');
}

// The code raised its card: what the gateway does when a sign-in types the right code.
function signInTypesTheCode(server, fields = {}) {
  Object.assign(server.connector, { window: 0, pairing: null });
  server.cards.push(consent(fields));
}

describe('Connect an AI', () => {
  test('Domains offers the guide in place of the bare button, and keeps the plain controls', async () => {
    await open();
    const entry = section().querySelector('[data-connect-ai]');
    expect(entry.textContent).toBe('Connect an AI');
    expect(button(section(), 'Open sign-ins')).toBeTruthy();
    await click(entry);
    expect(guide()).not.toBeNull();
    expect(button(section(), 'Sign every outside client out')).toBeTruthy();
    await click(guide().querySelector('[data-leave]'));
    expect(guide()).toBeNull();
    expect(button(section(), 'Open sign-ins')).toBeTruthy();
  });

  test('step 1: three choices; only an AI the connector lets sign in goes on', async () => {
    await open();
    await click(section().querySelector('[data-connect-ai]'));
    expect(guide().querySelector('[data-step-title]').textContent).toBe('Choose your AI');
    const choices = [...guide().querySelectorAll('.choice')].map((c) => c.textContent.trim());
    expect(choices).toEqual(['Claude', 'ChatGPT untested', 'Another MCP client that signs in with OAuth']);
    expect(guide().querySelector('[data-next]').disabled).toBe(false);
    expect(guide().querySelector('[data-untested]')).toBeNull();
    const pick = async (key) => {
      const input = guide().querySelector(`input[value="${key}"]`);
      input.checked = true;
      input.dispatchEvent(new Event('change', { bubbles: true }));
      await settle();
    };
    await pick('other');
    expect(guide().querySelector('[data-not-yet]').textContent).toContain('Another MCP client that signs in with OAuth would be refused at its sign-in');
    expect(guide().querySelector('[data-next]').disabled).toBe(true);
    expect(SIGNS_IN).toEqual(['claude', 'chatgpt']);
  });

  test('step 1: an untested AI is marked so, and what untested means is shown before it goes on (DR-223)', async () => {
    await open();
    await click(section().querySelector('[data-connect-ai]'));
    const marks = [...guide().querySelectorAll('[data-untested-mark]')].map((m) => m.closest('.choice').querySelector('input').value);
    expect(marks).toEqual(AIS.filter((a) => a.untested).map((a) => a.key));
    expect(marks).toEqual(['chatgpt']);
    const chatgpt = guide().querySelector('input[value="chatgpt"]');
    chatgpt.checked = true;
    chatgpt.dispatchEvent(new Event('change', { bubbles: true }));
    await settle();
    expect(guide().querySelector('[data-not-yet]')).toBeNull();
    const said = guide().querySelector('[data-untested]').textContent;
    expect(said).toContain('ChatGPT: Untested');
    expect(said).toContain("only if this Ark's settings choose it");
    expect(said).toContain('a caller of its own');
    expect(guide().querySelector('[data-next]').disabled).toBe(false);
  });

  test("step 2: the connector's public address to copy, where to add it, and not to press Connect yet", async () => {
    await open();
    const copied = [];
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText: async (t) => copied.push(t) } });
    await click(section().querySelector('[data-connect-ai]'));
    await click(guide().querySelector('[data-next]'));
    expect(guide().querySelector('[data-step-title]').textContent).toBe('Line up');
    expect(guide().querySelector('[data-address]').textContent).toBe(`${PUBLIC}/mcp`);
    expect(guide().textContent).toContain('Settings, then Connectors, then Add custom connector');
    expect(guide().textContent).toContain("Don't press Connect yet");
    await click(button(guide(), 'Copy'));
    expect(copied).toEqual([`${PUBLIC}/mcp`]);
    expect(guide().textContent).toContain('Copied.');
  });

  test('step 2 says plainly when the connector is not on the internet yet, and goes no further', async () => {
    await open(connectorOf({ public_url: null }));
    await click(section().querySelector('[data-connect-ai]'));
    await click(guide().querySelector('[data-next]'));
    expect(guide().querySelector('[data-no-address]').textContent).toContain('Not on the internet yet');
    expect(guide().querySelector('[data-address]')).toBeNull();
    expect(guide().querySelector('[data-next]').disabled).toBe(true);
  });

  test('step 3: Open sign-ins opens the real window; its code and its real time left, counting down', async () => {
    const server = await open();
    await toStep3(server);
    expect(guide().querySelector('[data-pairing]')).toBeNull();
    expect(guide().querySelector('[data-dock]').dataset.phase).toBe('start');
    await click(guide().querySelector('[data-open]'));
    expect(server.requests.filter((r) => r.method === 'PATCH')).toMatchObject([{ path: '/api/connector', body: { window: 'open' } }]);
    expect(guide().querySelector('[data-pairing]').textContent).toBe('4829 1375');
    expect(guide().querySelector('[data-left]').textContent).toBe('5:00');
    expect(guide().querySelector('[data-dock]').dataset.phase).toBe('held');
    expect(guide().querySelector('[data-dock]').dataset.matched).toBe('true');
    await tick(2000);
    expect(guide().querySelector('[data-left]').textContent).toBe('4:58');
    server.connector.window = 250;            // the real window, read again, sets the clock
    await tick(1000);
    expect(guide().querySelector('[data-left]').textContent).toBe('4:10');
  });

  test('a window already open is followed as it stands', async () => {
    await open(connectorOf({ window: 123, pairing: PAIRING }));
    await click(section().querySelector('[data-connect-ai]'));
    await click(guide().querySelector('[data-next]'));
    await click(guide().querySelector('[data-next]'));
    expect(guide().querySelector('[data-left]').textContent).toBe('2:03');
    expect(guide().querySelector('[data-pairing]').textContent).toBe('4829 1375');
  });

  test('steps 4 and 5: the real consent card, Allow through the card API, docked once the gateway registers it', async () => {
    const server = await open();
    await openSignIns(server);
    signInTypesTheCode(server);
    await tick(3000);
    expect(guide().dataset.connectStep).toBe('lock');
    expect(guide().querySelector('[data-dock]').dataset.phase).toBe('start');
    const shown = guide().querySelector(`[data-card="${CARD}"]`);
    expect(shown.textContent).toContain('K7Q2MX');
    expect(shown.querySelector('[data-pairing]').textContent).toBe(PAIRING);
    expect(guide().textContent).toContain('you started this sign-in a moment ago');
    await click(byText(shown, 'button', 'Allow'));
    expect(server.requests.at(-1)).toMatchObject({ method: 'POST', path: `/api/cards/${CARD}/answer`, body: { answer: 'send-once' } });
    expect(guide().querySelector('[data-allowed]')).not.toBeNull();
    expect(guide().querySelector('[data-dock]').dataset.phase).toBe('held');
    expect(guide().querySelector('[data-dock]').dataset.lock).toBe('1');
    await tick(3000);
    expect(guide().dataset.connectStep).toBe('lock');          // not docked before the gateway says so
    server.log.push({ log_id: 41, tool: 'connector', status: 'signed-in', crossed: { card: 'c-someOtherCard000000' } });
    await tick(3000);
    expect(guide().dataset.connectStep).toBe('lock');
    server.log.push({ log_id: 42, tool: 'connector', status: 'signed-in', crossed: { card: CARD } });
    await tick(3000);
    expect(guide().dataset.connectStep).toBe('docked');
    expect(guide().querySelector('[data-step-title]').textContent).toBe('Docked');
    expect([...guide().querySelectorAll('.tools code')].map((c) => c.textContent)).toEqual(['ask', 'get_details', 'get_answer']);
    expect(guide().querySelector('[data-try]').textContent).toContain('errands');
    await click(guide().querySelector('[data-sign-out]'));
    await click(guide().querySelector('[data-sign-out-yes]'));      // asked on the page first (DR-322)
    expect(server.requests.at(-1)).toMatchObject({ method: 'PATCH', path: '/api/connector', body: { sign_out: true } });
  });

  test('the guide makes the page\'s existing calls alone', async () => {
    const server = await open();
    const before = server.requests.length;
    await openSignIns(server);
    await tick(3000);
    signInTypesTheCode(server);
    await tick(3000);
    await click(byText(guide(), 'button', 'Allow'));
    server.log.push({ log_id: 42, tool: 'connector', status: 'signed-in', crossed: { card: CARD } });
    await tick(3000);
    await click(guide().querySelector('[data-sign-out]'));
    await click(guide().querySelector('[data-sign-out-yes]'));      // asked on the page first (DR-322)
    const made = new Set(server.requests.slice(before).map((r) => `${r.method} ${r.path.replace(CARD, '<card>')}`));
    const allowed = new Set(['GET /api/domains', 'PATCH /api/connector', 'GET /api/cards?state=all', 'GET /api/cards/<card>',
      'POST /api/cards/<card>/answer', 'GET /api/log']);
    expect([...made].filter((m) => !allowed.has(m))).toEqual([]);
    const changes = server.requests.slice(before).filter((r) => r.method !== 'GET').map((r) => r.body);
    expect(changes).toEqual([{ window: 'open' }, { answer: 'send-once' }, { sign_out: true }]);
  });

  describe('a failed sign-in backs off to step 3 and says why', () => {
    test('a wrong code: the window stays open, the picture backs off', async () => {
      const server = await open();
      await openSignIns(server);
      server.log.push({ log_id: 41, tool: 'connector', status: 'refused', crossed: { sign_in: 'authorize-pairing', address: '203.0.113.9' } });
      await tick(3000);
      expect(guide().dataset.connectStep).toBe('match');
      expect(guide().querySelector('[data-why]').textContent).toContain('wrong pairing code');
      expect(guide().querySelector('[data-pairing]')).not.toBeNull();
      expect(guide().querySelector('[data-dock]').dataset.phase).toBe('start');
      expect(guide().querySelector('[data-dock]').dataset.matched).toBe('false');
    });

    test('a refusal from before the window opened is not this sign-in\'s', async () => {
      const server = await open(undefined, { log: [{ log_id: 39, tool: 'connector', status: 'refused', crossed: { sign_in: 'authorize-pairing' } }] });
      await openSignIns(server);
      await tick(3000);
      expect(guide().querySelector('[data-why]')).toBeNull();
    });

    test('five wrong codes closed the window', async () => {
      const server = await open();
      await openSignIns(server);
      Object.assign(server.connector, { window: 0, pairing: null, window_ended: 'wrong-codes' });
      await tick(3000);
      expect(guide().querySelector('[data-why]').textContent).toContain('Five wrong pairing codes closed the window');
      expect(guide().querySelector('[data-pairing]')).toBeNull();
      expect(guide().querySelector('[data-open]')).not.toBeNull();
      expect(guide().querySelector('[data-dock]').dataset.phase).toBe('start');
    });

    test('the window closed by its time', async () => {
      const server = await open(connectorOf({ window: 4, pairing: PAIRING }));
      await click(section().querySelector('[data-connect-ai]'));
      await click(guide().querySelector('[data-next]'));
      await click(guide().querySelector('[data-next]'));
      Object.assign(server.connector, { window: 0, pairing: null });
      await tick(3000);
      expect(guide().querySelector('[data-why]').textContent).toContain('closed by its time');
    });

    test('closed before its time, elsewhere', async () => {
      const server = await open();
      await openSignIns(server);
      Object.assign(server.connector, { window: 0, pairing: null });
      await tick(3000);
      expect(guide().querySelector('[data-why]').textContent).toContain('Sign-ins were closed before');
    });

    test('its one card refused, or lapsed', async () => {
      const server = await open();
      await openSignIns(server);
      signInTypesTheCode(server);
      await tick(3000);
      await click(byText(guide(), 'button', 'Not this time'));
      expect(guide().dataset.connectStep).toBe('match');
      expect(guide().querySelector('[data-why]').textContent).toContain('You refused this sign-in');
      await click(guide().querySelector('[data-open]'));
      server.cards.length = 0;
      signInTypesTheCode(server);
      await tick(3000);
      expect(guide().dataset.connectStep).toBe('lock');
      server.cards[0].state = 'lapsed';
      await tick(3000);
      expect(guide().querySelector('[data-why]').textContent).toContain('lapsed unanswered');
    });
  });

  test('Open sign-ins is not offered while outside access is off or closed', async () => {
    await open(connectorOf({ switch: false }));
    await click(section().querySelector('[data-connect-ai]'));
    await click(guide().querySelector('[data-next]'));
    await click(guide().querySelector('[data-next]'));
    expect(guide().querySelector('[data-open]').disabled).toBe(true);
    expect(guide().textContent).toContain('Outside access is off');
  });

  test("the picture: a text equivalent for each moment, moving unless reduced motion is asked for", async () => {
    await open();
    await click(section().querySelector('[data-connect-ai]'));
    const dock = guide().querySelector('[data-dock]');
    expect(dock.dataset.still).toBe('false');
    expect(globalThis.requestAnimationFrame).toHaveBeenCalled();
    expect(dock.querySelector('svg').getAttribute('role')).toBe('img');
    expect(dock.querySelector('svg').getAttribute('aria-label')).toContain("Claude's port is far off");
    await click(guide().querySelector('[data-next]'));
    expect(guide().querySelector('svg').getAttribute('aria-label')).toContain('in line with');
  });

  test('reduced motion shows the held frame, still', async () => {
    window.matchMedia = (query) => ({ matches: query.includes('prefers-reduced-motion'), media: query });
    await open();
    await click(section().querySelector('[data-connect-ai]'));
    const dock = guide().querySelector('[data-dock]');
    expect(dock.dataset.still).toBe('true');
    expect(globalThis.requestAnimationFrame).not.toHaveBeenCalled();
    await click(guide().querySelector('[data-next]'));
    // Line up's held frame at once: the AI's port centred on the Ark's.
    const visitor = guide().querySelector('.visitor').getAttribute('transform');
    expect(visitor).toMatch(/^translate\(120\.0 120\.0\) scale\(0\.700\) rotate\(38\.0\)$/);
    expect(globalThis.requestAnimationFrame).not.toHaveBeenCalled();
  });
});

// Part J2's review, 8: no reading and no frames while the tab is hidden; Leave with sign-ins open.
describe('Connect an AI, hidden tabs and leaving', () => {
  let visibility = 'visible';
  beforeEach(() => {
    visibility = 'visible';
    Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => visibility });
  });
  afterEach(() => {
    delete document.visibilityState;
  });
  const show = async (state) => {
    visibility = state;
    document.dispatchEvent(new Event('visibilitychange'));
    await settle();
  };
  const reads = (server) => server.requests.filter((r) => r.method === 'GET' && r.path === '/api/domains').length;

  test('no reading while the tab is hidden; one at once when it is shown again, then every few seconds', async () => {
    const server = await open();
    await openSignIns(server);
    await tick(3000);
    const before = reads(server);
    expect(before).toBeGreaterThan(0);
    await show('hidden');
    await tick(15000);
    expect(reads(server)).toBe(before);
    await show('visible');
    expect(reads(server)).toBe(before + 1);
    await tick(3000);
    expect(reads(server)).toBe(before + 2);
  });

  test('the picture stops its frames while the tab is hidden and when the guide closes', async () => {
    await open();
    await click(section().querySelector('[data-connect-ai]'));
    expect(globalThis.requestAnimationFrame).toHaveBeenCalled();
    await show('hidden');
    expect(globalThis.cancelAnimationFrame).toHaveBeenCalledTimes(1);
    globalThis.requestAnimationFrame.mockClear();
    await show('visible');
    expect(globalThis.requestAnimationFrame).toHaveBeenCalledTimes(1);
    await click(guide().querySelector('[data-leave]'));
    expect(guide()).toBeNull();
    expect(globalThis.cancelAnimationFrame).toHaveBeenCalledTimes(2);
  });

  test('Leave with sign-ins open says they stay open and offers to close them', async () => {
    const server = await open();
    await openSignIns(server);
    await click(guide().querySelector('[data-leave]'));
    const asked = guide().querySelector('[data-leaving]');
    expect(asked.textContent).toContain('Sign-ins stay open after you leave the guide, for 5:00 more');
    await click(asked.querySelector('[data-stay]'));
    expect(guide().querySelector('[data-leaving]')).toBeNull();
    expect(guide().querySelector('[data-pairing]')).not.toBeNull();
    await click(guide().querySelector('[data-leave]'));
    await click(guide().querySelector('[data-close-leave]'));
    expect(guide()).toBeNull();
    expect(server.requests.filter((r) => r.method === 'PATCH').map((r) => r.body)).toEqual([{ window: 'open' }, { window: 'close' }]);
  });

  test('Leave them open leaves the window as it is, and the guide follows it no more', async () => {
    const server = await open();
    await openSignIns(server);
    await click(guide().querySelector('[data-leave]'));
    await click(guide().querySelector('[data-leave-open]'));
    expect(guide()).toBeNull();
    expect(server.requests.filter((r) => r.method === 'PATCH').map((r) => r.body)).toEqual([{ window: 'open' }]);
    const after = server.requests.length;
    await tick(9000);
    expect(server.requests.slice(after).filter((r) => r.path === '/api/cards?state=all')).toEqual([]);   // not following
  });

  test('with no window open, Leave just leaves', async () => {
    await open();
    await toStep3();
    await click(guide().querySelector('[data-leave]'));
    expect(guide()).toBeNull();
  });
});
