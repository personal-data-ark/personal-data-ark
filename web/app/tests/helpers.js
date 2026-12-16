// What the page's tests share: the display names (from the loader, through PDA_TEST_NAMES, when
// the Python suite runs these tests under each theme; else made-up names that no theme has, so
// nothing passes by matching a word written in the page), and a fake page's server.
import { readFileSync } from 'node:fs';
import { flushSync } from 'svelte';

const KEYS = ['app.title', 'app.short_title', 'assistant.name', 'assistant.greeting', 'pages.approvals',
  'pages.domains', 'pages.errands', 'pages.chat', 'pages.log', 'pages.connector', 'pages.quality', 'domains.mail',
  'domains.calendar', 'domains.errands', 'levels.none', 'levels.summary', 'levels.basics', 'levels.full', 'beyond.ask',
  'beyond.never', 'cards.send_once', 'cards.not_this_time', 'callers.claude', 'action_agent.label'];

export function testNames() {
  if (process.env.PDA_TEST_NAMES) return JSON.parse(readFileSync(process.env.PDA_TEST_NAMES, 'utf8'));
  return Object.fromEntries(KEYS.map((key) => [key, `Made-up ${key.split('.')[1]}`]));
}

/** An in-memory stand-in for the page's server, installed as `fetch`: it keeps errands, answers
 *  like the real API, and records every request the page sends. */
export function fakeServer({ names = testNames(), today = '2026-10-05', errands = [], status = 200, mode = 'own',
  cards = [], unlisted = [], callers = [], log = [], connector = { set_up: false, switch: null }, push = { available: false, key: null },
  chat = [], vm = { set_up: false, vm: null, state: null, busy: null, last: null }, failedDeletes = {}, quality = null } = {}) {
  const server = { names, today, errands: errands.map((e) => ({ ...e })), requests: [], nextId: 100,
    cards: cards.map((c) => ({ ...c })), unlisted: unlisted.map((c) => ({ ...c })), callers: structuredClone(callers), log, connector, push,
    chat: [...chat], vm: { ...vm } };
  const reply = (code, body) => Promise.resolve(new Response(JSON.stringify(body), {
    status: code, headers: { 'Content-Type': 'application/json' },
  }));
  globalThis.fetch = (path, options = {}) => {
    const method = options.method || 'GET';
    const body = options.body ? JSON.parse(options.body) : undefined;
    server.requests.push({ method, path, headers: options.headers || {}, body });
    if (status !== 200) return reply(status, { error: 'not-the-owner', message: 'this page admits its owner alone' });
    if (path === '/api/session') return reply(200, { owner: 'owner@example.org', names, today, mode });
    if (path === '/api/errands' && method === 'GET') return reply(200, { errands: server.errands });
    if (path === '/api/errands' && method === 'POST') {
      const made = { errand_id: server.nextId++, title: body.title, notes: body.notes ?? null, due_on: body.due_on ?? null,
        state: 'open', done_at: null, source: 'page', created_at: '2026-10-05T08:00:00+00:00', updated_at: '2026-10-05T08:00:00+00:00' };
      server.errands.push(made);
      return reply(201, made);
    }
    const card = /^\/api\/cards\/(c-[A-Za-z0-9_-]+)(\/answer)?$/.exec(path);
    if (path.startsWith('/api/cards?') && method === 'GET') return reply(200, { cards: server.cards });
    if (card && method === 'GET' && !card[2]) {
      const found = [...server.cards, ...server.unlisted].find((c) => c.card === card[1]);
      return found ? reply(200, found) : reply(404, { error: 'not-found' });
    }
    if (card && method === 'POST' && card[2]) {
      const found = server.cards.find((c) => c.card === card[1]);
      if (found.state !== 'waiting') return reply(409, { error: 'answered', message: 'that card is answered already' });
      Object.assign(found, { state: body.answer === 'send-once' ? 'approved' : 'declined', answered_at: '2026-10-05T09:30:00+00:00' });
      return reply(200, { ...found });
    }
    if (path === '/api/domains' && method === 'GET') return reply(200, { callers: server.callers, connector: server.connector,
      failed_deletes: failedDeletes });
    if (path === '/api/connector' && method === 'PATCH') {
      if ('on' in body) server.connector.switch = body.on;
      if (body.reopen) Object.assign(server.connector, { closed: false, refused: 0 });
      if (body.window) server.connector.window = body.window === 'open' ? server.connector.window_seconds : 0;
      if (body.window) server.connector.pairing = body.window === 'open' ? '48291375' : null;
      if (body.window) server.connector.window_ended = null;
      if (body.sign_out) server.connector.signed_out_at = 1;
      return reply(200, { ...server.connector });
    }
    const caller = /^\/api\/callers\/([a-z0-9_-]+)$/.exec(path);
    if (caller && method === 'PATCH') {
      const found = server.callers.find((c) => c.caller === caller[1]);
      for (const [domain, rule] of Object.entries(body.levels || {})) Object.assign(found.levels[domain], rule);
      if ('on' in body) found.on = body.on;
      const version = Number(found.contract.split('@')[1]) + 1;
      found.contract = `${found.caller}@${version}`;
      return reply(200, structuredClone(found));
    }
    if (path.startsWith('/api/log') && method === 'GET') return reply(200, { entries: server.log });
    if (path === '/api/push' && method === 'GET') return reply(200, server.push);
    if (path === '/api/vm' && method === 'GET') return reply(200, server.vm);
    if (path === '/api/quality' && method === 'GET') {
      return quality?.status ? reply(quality.status, quality.body) : reply(200, quality || { source: mode, shipped: null, tuning: null,
        heldback: null, heldback_other: null, machinery: null, canary: null, running: null, accepted: null, trend: [], skipped: 0 });
    }
    if (path === '/api/vm' && method === 'POST') {
      if (server.vm.busy) return reply(409, { error: 'busy', message: 'the VM is already being started, stopped or rebuilt' });
      server.vm = { ...server.vm, busy: body.action };
      return reply(202, server.vm);
    }
    if (path === '/api/chat' && method === 'POST') {
      // Each answer the test scripted, in turn: {status?, body}.
      const next = server.chat.shift() || { body: { text: 'Nothing scripted.', proposals: [], reads: 0 } };
      return reply(next.status || 200, next.body);
    }
    const match = /^\/api\/errands\/(\d+)$/.exec(path);
    if (match && method === 'PATCH') {
      const errand = server.errands.find((e) => e.errand_id === Number(match[1]));
      Object.assign(errand, body);
      if ('state' in body) errand.done_at = body.state === 'done' ? (errand.done_at || '2026-10-05T09:00:00+00:00') : null;
      return reply(200, { ...errand });
    }
    return reply(404, { error: 'not-found' });
  };
  return server;
}

/** Let the page's pending fetches and updates finish. */
export async function settle(rounds = 6) {
  for (let i = 0; i < rounds; i += 1) {
    await new Promise((resolve) => setTimeout(resolve, 0));
    flushSync();
  }
}

export function type(input, value) {
  input.value = value;
  input.dispatchEvent(new Event('input', { bubbles: true }));
  flushSync();
}

export function byText(root, selector, text) {
  return [...root.querySelectorAll(selector)].find((el) => el.textContent.trim() === text);
}
