// "Connect your actual AI" on Domains (Part J2, DR-57), in jsdom against a fake page's server: each step's
// content; the real calls it makes (the page's existing ones) and none other; the countdown from the
// real window; the sign-in followed from the real state (its consent card, Allow, the gateway's
// signed-in entry); a failed sign-in backing off to step 3's start and saying why; the picture's
// moments; reduced motion; the plain controls kept.
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';
import { mount, unmount } from 'svelte';
import App from '../src/App.svelte';
import { codeOf } from '../src/lib/cards.js';
import { AIS, ALREADY_OPEN, ASK, backOf, canNext, cardAi, dotTo, finish, forget, give, HELD_COPY, lineUp, NOTHING_YET,
  openWords, parts, remember, SIGNS_IN, trouble, WHICH, windowAi, windowLine } from '../src/lib/connect.js';
import { byText, fakeServer, settle, testNames } from './helpers.js';

const names = testNames();
const CARD = 'c-madeUpConsent000000001';
const PAIRING = '48291375';            // what the fake server's window gives
const PUBLIC = 'https://ark-connector.example.ts.net';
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

async function toLineUp(server) {
  await click(section().querySelector('[data-connect-ai]'));
  await click(guide().querySelector('[data-next]'));
  expect(guide().dataset.connectStep).toBe('line-up');
  return server;
}

async function openSignIns(server) {
  await toLineUp(server);
  await click(guide().querySelector('[data-open]'));
  expect(guide().dataset.connectStep).toBe('match');
  expect(guide().querySelector('[data-pairing]').textContent).toBe('4829 1375');
}

// The code raised its card: what the gateway does when a sign-in types the right code.
function signInTypesTheCode(server, fields = {}) {
  Object.assign(server.connector, { window: 0, pairing: null });
  server.cards.push(consent(fields));
}

const pickAi = async (key) => {
  const input = guide().querySelector(`input[value="${key}"]`);
  input.checked = true;
  input.dispatchEvent(new Event('change', { bubbles: true }));
  await settle();
};

const after = (a, b) => Boolean(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);

describe('Connect your actual AI', () => {
  test('Domains offers the guide in place of the bare button, and keeps the plain controls', async () => {
    await open();
    const entry = section().querySelector('[data-connect-ai]');
    expect(entry.textContent).toBe('Connect your actual AI');
    expect(entry.disabled).toBe(false);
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
    await pickAi('other');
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
    await pickAi('chatgpt');
    expect(guide().querySelector('[data-not-yet]')).toBeNull();
    const said = guide().querySelector('[data-untested]').textContent;
    expect(said).toContain('ChatGPT: Untested');
    expect(said).toContain("only if this Ark's settings choose it");
    expect(said).toContain('a caller of its own');
    expect(guide().querySelector('[data-next]').disabled).toBe(false);
  });

  test('DR-397: Outside access in order: sign-ins, the switch, signing everyone out, then the guide', async () => {
    await open();
    const order = [button(section(), 'Open sign-ins'), button(section(), 'Turn outside access off'),
      button(section(), 'Sign every outside client out'), button(section(), 'Connect your actual AI')];
    expect(order.every(Boolean)).toBe(true);
    expect([...section().querySelectorAll('button')]).toEqual(order);
    await click(section().querySelector('[data-connect-ai]'));
    expect(button(section(), 'Open sign-ins')).toBeFalsy();                    // the guide opens them itself
    expect(after(button(section(), 'Sign every outside client out'), guide())).toBe(true);
  });

  test('DR-397: without a public address the guide is greyed out, and what is missing is named', async () => {
    for (const public_url of [null, 'http://127.0.0.1:7405', undefined]) {
      await open(connectorOf({ public_url }));
      const entry = section().querySelector('[data-connect-ai]');
      expect(entry.disabled).toBe(true);
      const says = document.getElementById(entry.getAttribute('aria-describedby')).textContent;
      expect(says).toContain('Tailscale Funnel, the part that gives your Ark a public https address');
      expect(says).toContain('"The connector on the internet" in deploy/README.md');
      expect(button(section(), 'Open sign-ins').disabled).toBe(false);         // the mock AI still signs in
      await click(entry);
      expect(guide()).toBeNull();
      unmount(app);
      app = undefined;
    }
  });

  test('DR-397: beside the mock AI it says how the demo adds it, and what that stops', async () => {
    await open(connectorOf({ public_url: 'http://127.0.0.1:7405' }), { names: { ...names, 'demo.mock_ai': 'claude' } });
    const says = section().querySelector('[data-connect-needs]').textContent;
    expect(says).toContain('python -m ark.install change connect.funnel');
    expect(says).toContain('The mock AI stops while Funnel is on.');
  });

  test('Line up says plainly when the connector is not on the internet any more, and offers no window', async () => {
    const server = await open();
    await toLineUp();
    server.connector.public_url = null;                                        // lost while the guide is open
    await click(section().querySelector('[data-switch-action]'));
    expect(guide().querySelector('[data-no-address]').textContent).toContain('Not on the internet yet');
    expect(guide().querySelector('[data-address]')).toBeNull();
    expect(guide().querySelector('[data-open]')).toBeNull();
    expect(guide().querySelector('[data-next]')).toBeNull();
  });

  test('Open sign-ins on Line up opens the real window and moves on by itself; its code and real time left, counting down', async () => {
    const server = await open();
    await toLineUp(server);
    expect(guide().querySelector('[data-dock]').dataset.phase).toBe('held');
    await click(guide().querySelector('[data-open]'));
    expect(server.requests.filter((r) => r.method === 'PATCH')).toMatchObject([{ path: '/api/connector', body: { window: 'open' } }]);
    expect(guide().dataset.connectStep).toBe('match');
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

  test('steps 4 and 5: the real consent card, Allow through the card API, Finish in the AI, docked on the word once the gateway registers it', async () => {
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
    expect(guide().dataset.connectStep).toBe('finish');
    expect(guide().querySelector('[data-allowed]')).not.toBeNull();
    expect(guide().querySelector('[data-dock]').dataset.step).toBe('3');       // held at Lock's end
    expect(guide().querySelector('[data-dock]').dataset.phase).toBe('held');
    expect(guide().querySelector('[data-dock]').dataset.lock).toBe('1');
    await tick(3000);
    expect(guide().querySelector('[data-says-connected]')).toBeNull();      // not before the gateway says so
    server.log.push({ log_id: 41, tool: 'connector', status: 'signed-in', crossed: { card: 'c-someOtherCard000000' } });
    await tick(3000);
    expect(guide().querySelector('[data-says-connected]')).toBeNull();
    server.log.push({ log_id: 42, tool: 'connector', status: 'signed-in', crossed: { card: CARD } });
    await tick(3000);
    expect(guide().dataset.connectStep).toBe('finish');                     // nor before the person's word
    await click(guide().querySelector('[data-says-connected]'));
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
    await click(guide().querySelector('[data-says-connected]'));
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
      const server = await open();
      await openSignIns(server);
      server.connector.window = 4;
      await tick(3000);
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

  test('Back from Match the spin, then Go on: the guide follows the window again, and the card brings Lock (review M1)', async () => {
    const server = await open();
    await openSignIns(server);
    await click(guide().querySelector('[data-back]'));
    expect(guide().dataset.connectStep).toBe('line-up');
    await tick(3000);                                     // the reading stops while the guide is on Line up
    await click(guide().querySelector('[data-go-on]'));
    expect(guide().dataset.connectStep).toBe('match');
    signInTypesTheCode(server);
    await tick(3000);
    expect(guide().dataset.connectStep).toBe('lock');
  });

  test('a window opened again elsewhere, with a new code: Match the spin says so and follows it on a tap', async () => {
    const server = await open();
    await openSignIns(server);
    server.connector.pairing = '11112222';                // another screen closed it and opened a new one
    await tick(3000);
    expect(guide().querySelector('[data-why]').textContent).toContain('Sign-ins were closed before');
    expect(guide().querySelector('[data-open]')).toBeNull();
    expect(guide().querySelector('[data-open-elsewhere]')).not.toBeNull();
    await click(guide().querySelector('[data-follow]'));
    expect(guide().querySelector('[data-pairing]').textContent).toBe('1111 2222');
    expect(guide().querySelector('[data-why]')).toBeNull();
    signInTypesTheCode(server, { pairing: '11112222' });
    await tick(3000);
    expect(guide().dataset.connectStep).toBe('lock');
    expect(server.requests.filter((r) => r.method === 'PATCH').map((r) => r.body)).toEqual([{ window: 'open' }]);
  });

  test('Open sign-ins is not offered while outside access is off or closed', async () => {
    await open(connectorOf({ switch: false }));
    await toLineUp();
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

// The dummy-proof round (DR-388): one test (or two) per point of the round, on the screen.
describe('Connect your actual AI, dummy-proof (DR-388)', () => {
  test('1. sign-ins open first: Line up shows Open sign-ins alone; the address, the code and Copy come with the window; Copy is held while it is shut', async () => {
    const server = await open();
    const copied = [];
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText: async (t) => copied.push(t) } });
    await toLineUp(server);
    expect(guide().querySelector('[data-address]')).toBeNull();
    expect(guide().querySelector('[data-pairing]')).toBeNull();
    expect(guide().querySelector('[data-copy]')).toBeNull();
    expect(guide().querySelector('[data-open]').textContent).toBe('Open sign-ins (5 min)');
    expect(guide().querySelector('[data-nothing-yet]').textContent).toBe(NOTHING_YET);
    expect(guide().textContent).not.toContain("Don't press Connect yet");
    await click(guide().querySelector('[data-open]'));
    expect(guide().querySelector('[data-address]').textContent).toBe(`${PUBLIC}/mcp`);
    expect(guide().querySelector('[data-window-line]').textContent).toContain('Sign-ins open · one sign-in');
    await click(guide().querySelector('[data-copy]'));
    expect(copied).toEqual([`${PUBLIC}/mcp`]);
    expect(guide().textContent).toContain('Copied.');
    // The window shuts: said first, Open again its one button, the address dimmed and Copy holding.
    Object.assign(server.connector, { window: 0, pairing: null });
    await tick(3000);
    const box = guide().querySelector('[data-why]');
    expect(box.textContent).toContain('Sign-ins were closed before');
    expect(guide().querySelector('[data-open]').textContent).toBe('Open again (5 min)');
    expect(after(box, guide().querySelector('[data-open]'))).toBe(true);
    expect(guide().querySelector('.address').classList.contains('dim')).toBe(true);
    const held = guide().querySelector('[data-copy]');
    expect(held.textContent).toBe(HELD_COPY);
    await click(held);
    expect(copied).toEqual([`${PUBLIC}/mcp`]);                    // nothing more written
  });

  test('1. a window already open on Line up: said so, with Go on, and nothing opened again', async () => {
    forget();
    const server = await open(connectorOf({ window: 200, pairing: PAIRING }));
    await click(section().querySelector('[data-connect-ai]'));
    await click(guide().querySelector('[data-which-ai="claude"]'));
    await click(guide().querySelector('[data-dot="1"]'));
    expect(guide().dataset.connectStep).toBe('line-up');
    expect(guide().querySelector('[data-already-open]').textContent).toBe(ALREADY_OPEN);
    expect(guide().querySelector('[data-open]')).toBeNull();
    await click(guide().querySelector('[data-go-on]'));
    expect(guide().dataset.connectStep).toBe('match');
    expect(server.requests.filter((r) => r.method === 'PATCH')).toEqual([]);
    forget();
  });

  test("2. the sign-in tab's question is drawn before it is asked, its button ringed, with the window's code in it", async () => {
    const server = await open();
    await openSignIns(server);
    const ask = guide().querySelector('[data-ask]');
    expect(ask.querySelector('[data-ask-heading]').textContent).toBe(ASK.heading);
    expect(ask.querySelector('[data-ringed]').textContent).toBe(ASK.button);
    expect(ask.querySelector('[data-pairing]').textContent).toBe('4829 1375');
    expect(after(ask, guide().querySelector('[data-now]'))).toBe(true);
  });

  test('3. "do this now": numbered acts in order, each warning above the act it guards', async () => {
    const server = await open();
    await openSignIns(server);
    const acts = [...guide().querySelectorAll('[data-now] li')].map((li) => li.textContent);
    expect(acts).toEqual([
      'Copy the address above.',
      'In Claude: Settings, then Connectors, then Add custom connector.',
      'Paste the address, name it after your Ark, and save it.',
      'Press Connect on it, once.',
      'Only in the tab your own Connect just opened (never one from a link someone sent you): type 4829 1375 and tap Ask for approval.',
      'It then shows six characters: leave that tab open and come back here.',
    ]);
    const typing = acts[4];
    expect(typing.indexOf('never one from a link')).toBeLessThan(typing.indexOf('type 4829'));
    expect(guide().querySelector('[data-waiting]').textContent).toBe("Waiting for Claude's sign-in: the card comes here by itself.");
  });

  test("4. Lock: the six characters big, from the card's own reader, \"go back\" and the warning above Allow", async () => {
    const server = await open();
    await openSignIns(server);
    signInTypesTheCode(server);
    await tick(3000);
    const letters = guide().querySelector('[data-letters]');
    expect(letters.textContent).toBe('K7Q2MX');
    expect(guide().querySelector('[data-card] [data-code]').textContent).toBe(letters.textContent);
    const lead = guide().querySelector('[data-lock-lead]');
    expect(lead.textContent).toContain('After Allow, go back to Claude: it finishes there.');
    const warn = guide().querySelector('[data-warn]');
    expect(warn.textContent).toBe('Not yours, or different characters? Tap Not this time.');
    const allow = byText(guide(), 'button', 'Allow');
    expect(after(warn, allow)).toBe(true);
    expect(after(lead, allow)).toBe(true);
  });

  test("5. Finish in the AI comes before Docked, with no Back, and Docked only on the person's tap", async () => {
    const server = await open();
    await openSignIns(server);
    signInTypesTheCode(server);
    await tick(3000);
    await click(byText(guide(), 'button', 'Allow'));
    expect(guide().querySelector('[data-step-title]').textContent).toBe('Finish in Claude');
    expect(guide().querySelector('[data-back]')).toBeNull();
    expect(guide().querySelectorAll('button[data-dot]').length).toBe(0);
    expect([...guide().querySelectorAll('[data-finish] li')].map((li) => li.textContent)).toEqual(
      ['Go back to Claude.', "The sign-in tab goes back by itself: don't close it.", 'Wait until Claude says your Ark is connected.']);
    expect(guide().querySelector('[data-leave]').textContent).toBe('Leave the guide');
    server.log.push({ log_id: 42, tool: 'connector', status: 'signed-in', crossed: { card: CARD } });
    await tick(3000);
    expect(guide().querySelector('[data-docked]')).toBeNull();
    expect(guide().querySelector('[data-says-connected]').textContent).toBe('Claude says connected');
    await click(guide().querySelector('[data-says-connected]'));
    expect(guide().querySelector('[data-docked]')).not.toBeNull();
    expect(guide().querySelector('[data-dock]').dataset.step).toBe('4');
    expect(guide().querySelector('[data-leave]').textContent).toBe('Done');
  });

  test("6. \"Didn't work?\" on every step: the usual causes and one way to start again, which sends nothing", async () => {
    const server = await open();
    await click(section().querySelector('[data-connect-ai]'));
    const sheet = async () => {
      await click(guide().querySelector('[data-trouble]'));
      const found = guide().querySelector('[data-sheet]');
      expect(found.querySelectorAll('li').length).toBeGreaterThan(1);
      return found;
    };
    expect((await sheet()).querySelector('[data-again]')).toBeNull();     // step 1 is the start
    await click(guide().querySelector('[data-sheet-close]'));
    expect(guide().querySelector('[data-sheet]')).toBeNull();
    await click(guide().querySelector('[data-next]'));
    expect((await sheet()).textContent).toContain('Open sign-ins is off');
    await click(guide().querySelector('[data-sheet-close]'));
    await click(guide().querySelector('[data-open]'));
    const onMatch = await sheet();
    expect(onMatch.textContent).toContain('Not open for sign-ins');
    expect(onMatch.textContent).toContain('nothing is half-connected');
    const before = server.requests.length;
    await click(onMatch.querySelector('[data-again]'));
    expect(guide().dataset.connectStep).toBe('line-up');
    expect(guide().querySelector('[data-already-open]')).not.toBeNull();     // the window still open, said so
    expect(server.requests.slice(before).filter((r) => r.method !== 'GET')).toEqual([]);
    await click(guide().querySelector('[data-go-on]'));
    signInTypesTheCode(server);
    await tick(3000);
    expect(guide().dataset.connectStep).toBe('lock');
    // Lock: a card waits, so no "start again" and no "nothing is half-connected": what to do instead.
    const onLock = await sheet();
    expect(onLock.querySelector('[data-again]')).toBeNull();
    expect(onLock.textContent).toContain('tap Not this time');
    expect(onLock.textContent).not.toContain('half-connected');
    await click(guide().querySelector('[data-sheet-close]'));
    await click(byText(guide(), 'button', 'Allow'));
    // After Allow: it may still finish in the AI, so the same.
    const onFinish = await sheet();
    expect(onFinish.textContent).toContain('The sign-in tab was closed after Allow');
    expect(onFinish.textContent).toContain('Sign every outside client out');
    expect(onFinish.querySelector('[data-again]')).toBeNull();
    expect(onFinish.textContent).not.toContain('half-connected');
  });

  test('7. Next on step 1 alone; dots behind go back where Back does, dots ahead take no tap', async () => {
    const server = await open();
    await click(section().querySelector('[data-connect-ai]'));
    expect(guide().querySelectorAll('button[data-dot]').length).toBe(0);
    expect(guide().querySelectorAll('span[data-dot]').length).toBe(5);
    await click(guide().querySelector('[data-next]'));
    expect(guide().querySelector('[data-next]')).toBeNull();
    expect([...guide().querySelectorAll('button[data-dot]')].map((b) => b.dataset.dot)).toEqual(['0']);
    await click(guide().querySelector('span[data-dot="2"]'));
    expect(guide().dataset.connectStep).toBe('line-up');
    await click(guide().querySelector('[data-open]'));
    expect(guide().querySelector('[data-next]')).toBeNull();
    expect([...guide().querySelectorAll('button[data-dot]')].map((b) => b.dataset.dot)).toEqual(['0', '1']);
    signInTypesTheCode(server);
    await tick(3000);
    expect(guide().querySelector('[data-next]')).toBeNull();
    expect(guide().querySelector('[data-back]')).toBeNull();
    expect(guide().querySelectorAll('button[data-dot]').length).toBe(0);
  });

  test('8. reopened with a window open: "Which AI is this window for?" before anything else, then that AI\'s words; one this page opened is remembered', async () => {
    forget();
    const server = await open(connectorOf({ window: 123, pairing: PAIRING }));
    await click(section().querySelector('[data-connect-ai]'));
    expect(guide().dataset.connectStep).toBe('match');
    expect(guide().querySelector('[data-which]').textContent).toContain(WHICH);
    for (const sel of ['[data-address]', '[data-pairing]', '[data-now]', '[data-window-line]', '[data-copy]']) {
      expect(guide().querySelector(sel)).toBeNull();
    }
    expect(guide().querySelector('svg').getAttribute('aria-label')).toContain('Your AI');
    expect([...guide().querySelectorAll('[data-which-ai]')].map((b) => b.dataset.whichAi)).toEqual(['claude', 'chatgpt']);
    await click(guide().querySelector('[data-which-ai="chatgpt"]'));
    expect(guide().querySelector('[data-left]').textContent).toBe('2:03');
    expect(guide().querySelector('[data-waiting]').textContent).toContain("ChatGPT's sign-in");
    expect(server.requests.filter((r) => r.method !== 'GET')).toEqual([]);   // the answer sends nothing
    // Left and opened again in the same page load: remembered, not asked.
    await click(guide().querySelector('[data-leave]'));
    await click(guide().querySelector('[data-leave-open]'));
    await click(section().querySelector('[data-connect-ai]'));
    expect(guide().querySelector('[data-which]')).toBeNull();
    expect(guide().querySelector('[data-waiting]').textContent).toContain("ChatGPT's sign-in");
    forget();
  });

  test('8. a waiting card of a window this page opened: the guide lands on Lock with its AI, and asks nothing', async () => {
    forget();
    remember(PAIRING, 'chatgpt');
    await open(connectorOf(), { cards: [consent({ caller: 'chatgpt' })] });
    await click(section().querySelector('[data-connect-ai]'));
    expect(guide().dataset.connectStep).toBe('lock');
    expect(guide().querySelector('[data-which]')).toBeNull();
    expect(guide().querySelector('[data-lock-lead]').textContent).toContain('go back to ChatGPT');
    forget();
  });

  test('8. a waiting card of a sign-in started elsewhere is not landed on: it waits on Approvals', async () => {
    forget();
    await open(connectorOf(), { cards: [consent()] });
    await click(section().querySelector('[data-connect-ai]'));
    expect(guide().dataset.connectStep).toBe('choose');
    expect(guide().querySelector(`[data-card="${CARD}"]`)).toBeNull();
  });

  test('8. the question leaves Close sign-ins at hand', async () => {
    forget();
    const server = await open(connectorOf({ window: 123, pairing: PAIRING }));
    await click(section().querySelector('[data-connect-ai]'));
    await click(guide().querySelector('[data-which] [data-close-window]'));
    expect(server.requests.filter((r) => r.method === 'PATCH').map((r) => r.body)).toEqual([{ window: 'close' }]);
  });

  test('8. a card whose caller the guide does not name is shown at once, for "your AI": Lock never hides a card behind the question', async () => {
    forget();
    const server = await open(connectorOf({ window: 123, pairing: PAIRING }));
    await click(section().querySelector('[data-connect-ai]'));
    expect(guide().querySelector('[data-which]')).not.toBeNull();
    signInTypesTheCode(server, { caller: 'conformance-a' });
    await tick(3000);
    expect(guide().dataset.connectStep).toBe('lock');
    expect(guide().querySelector('[data-which]')).toBeNull();
    expect(guide().querySelector(`[data-card="${CARD}"]`)).not.toBeNull();
    expect(guide().querySelector('[data-lock-lead]').textContent).toContain('go back to your AI');
  });

  test('9. the same flow for every AI the connector lists: ChatGPT walks the same steps in its own words', async () => {
    const server = await open();
    await click(section().querySelector('[data-connect-ai]'));
    await pickAi('chatgpt');
    await click(guide().querySelector('[data-next]'));
    expect(guide().querySelector('[data-address]')).toBeNull();
    await click(guide().querySelector('[data-open]'));
    const acts = [...guide().querySelectorAll('[data-now] li')].map((li) => li.textContent);
    expect(acts[0]).toBe('Copy the address above.');
    expect(acts[1]).toContain('In ChatGPT');
    expect(acts.at(-2)).toContain('type 4829 1375 and tap Ask for approval');
    expect(guide().querySelector('[data-ask]')).not.toBeNull();
    signInTypesTheCode(server, { caller: 'chatgpt' });
    await tick(3000);
    expect(guide().querySelector('[data-letters]').textContent).toBe('K7Q2MX');
    expect(guide().querySelector('[data-lock-lead]').textContent).toContain('go back to ChatGPT');
    await click(byText(guide(), 'button', 'Allow'));
    expect(guide().querySelector('[data-step-title]').textContent).toBe('Finish in ChatGPT');
    server.log.push({ log_id: 42, tool: 'connector', status: 'signed-in', crossed: { card: CARD } });
    await tick(3000);
    expect(guide().querySelector('[data-says-connected]').textContent).toBe('ChatGPT says connected');
  });
});

describe("the round's words and gating, as plain functions (DR-388)", () => {
  test('Next on step 1 alone, and only for an AI that signs in', () => {
    expect([0, 1, 2, 3, 4].map((s) => canNext(s, true))).toEqual([true, false, false, false, false]);
    expect(canNext(0, false)).toBe(false);
  });

  test('Back and the dots: back one on Line up and Match the spin; none on Lock, Finish or Docked; none ahead', () => {
    expect([0, 1, 2, 3, 4].map(backOf)).toEqual([null, 0, 1, null, null]);
    for (let step = 0; step < 5; step += 1) {
      for (let i = step; i < 5; i += 1) expect(dotTo(step, i)).toBeNull();
    }
    expect([dotTo(2, 0), dotTo(2, 1), dotTo(3, 0), dotTo(4, 2)]).toEqual([0, 1, null, null]);
  });

  test('give: nothing to copy and no code while the window is shut, for every AI', () => {
    for (const ai of ['claude', 'chatgpt', 'other']) {
      expect(give({ open: false, address: `${PUBLIC}/mcp`, ai, pairing: PAIRING })).toMatchObject({ copy: null, pairing: null });
      expect(give({ open: true, address: `${PUBLIC}/mcp`, ai, pairing: PAIRING })).toMatchObject({ copy: `${PUBLIC}/mcp`, pairing: PAIRING });
    }
    expect(give({ open: true, address: null, ai: 'claude', pairing: PAIRING }).copy).toBeNull();
  });

  test("Line up's state, the window line and its tones", () => {
    expect(lineUp({ connector: connectorOf(), address: null }).kind).toBe('no-address');
    expect(lineUp({ connector: connectorOf({ window: 9 }), address: 'x' }).kind).toBe('open');
    expect(lineUp({ connector: connectorOf({ switch: false }), address: 'x' }).kind).toBe('off');
    expect(lineUp({ connector: connectorOf({ closed: true }), address: 'x' }).kind).toBe('closed');
    expect(lineUp({ connector: connectorOf(), address: 'x' }).kind).toBe('shut');
    expect(windowLine(300)).toEqual({ tone: 'ok', text: 'Sign-ins open · one sign-in · 5:00' });
    expect(windowLine(59).tone).toBe('low');
    expect(windowLine(0)).toEqual({ tone: 'shut', text: 'Window shut' });
    expect(openWords(connectorOf())).toBe('Open sign-ins (5 min)');
    expect(openWords(connectorOf(), true)).toBe('Open again (5 min)');
  });

  test('finish before the word, the trouble sheet per step, the bold runs, and the AI of a card', () => {
    expect(finish('Claude', false).button).toBeNull();
    expect(finish('Claude', true).button).toBe('Claude says connected');
    expect(trouble(0, 'Claude').again).toBeNull();
    for (const step of [1, 2]) expect(trouble(step, 'Claude').again).toBe('Start again at Open sign-ins');
    for (const step of [3, 4]) expect(trouble(step, 'Claude').again).toBeNull();
    expect(parts('a **b** c')).toEqual([{ text: 'a ', bold: false }, { text: 'b', bold: true }, { text: ' c', bold: false }]);
    expect([cardAi({ caller: 'claude' }), cardAi({ caller: 'chatgpt' }), cardAi({ caller: 'mock-ai' })]).toEqual(['claude', 'chatgpt', null]);
    expect(codeOf({ code: 'K7Q2MX' })).toBe('K7Q2MX');
    expect(codeOf(null)).toBe('');
  });

  test('the page remembers the AI of a window it opened, in its memory alone', () => {
    forget();
    expect(windowAi(PAIRING)).toBeNull();
    remember(PAIRING, 'chatgpt');
    expect(windowAi(PAIRING)).toBe('chatgpt');
    forget();
    expect(windowAi(PAIRING)).toBeNull();
  });
});

// Part J2's review, 8: no reading and no frames while the tab is hidden; Leave with sign-ins open.
describe('Connect your actual AI, hidden tabs and leaving', () => {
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
    await toLineUp();
    await click(guide().querySelector('[data-leave]'));
    expect(guide()).toBeNull();
  });
});
