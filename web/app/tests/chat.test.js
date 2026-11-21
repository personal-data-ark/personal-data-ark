// The Chat page (stage G) in jsdom, against a fake page's server: a turn goes as the conversation
// with the page's own header; the assistant's words are shown as text, never as markup; S3's chat
// path: "pick up dry cleaning, Friday" comes back as a proposal, and only the user's Add adds it.
import { afterEach, beforeEach, describe, expect, test } from 'vitest';
import { mount, unmount } from 'svelte';
import App from '../src/App.svelte';
import { byText, fakeServer, settle, testNames, type } from './helpers.js';

const names = testNames();
let app;
let target;

beforeEach(() => {
  window.location.hash = '#/chat';
  target = document.createElement('div');
  document.body.replaceChildren(target);
});

afterEach(() => {
  if (app) unmount(app);
  app = undefined;
});

async function open(chat) {
  const server = fakeServer({ names, chat });
  app = mount(App, { target });
  await settle();
  return server;
}

async function say(text) {
  type(target.querySelector('#chat-draft'), text);
  target.querySelector('form.say').dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
  await settle();
}

describe('the chat', () => {
  test('greets under the assistant\'s name and sends the turn with the page\'s header', async () => {
    const server = await open([{ body: { text: 'You have 4 open errands.', proposals: [], reads: 1 } }]);
    expect(target.querySelector('h2').textContent).toBe(names['pages.chat']);
    expect(target.querySelector('.greeting').textContent).toContain(names['assistant.greeting']);
    await say('What is on my plate?');
    const sent = server.requests.find((r) => r.path === '/api/chat');
    expect(sent.method).toBe('POST');
    expect(sent.headers['X-Ark-Request']).toBe('page');
    expect(sent.body).toEqual({ messages: [{ role: 'user', text: 'What is on my plate?' }] });
    const said = [...target.querySelectorAll('.turn .said')].map((el) => el.textContent);
    expect(said).toEqual(['What is on my plate?', 'You have 4 open errands.']);
  });

  test('the assistant\'s words and a proposal\'s title are text, never markup', async () => {
    await open([{ body: { text: '<img src=x onerror=alert(1)><b>bold</b>', reads: 0,
      proposals: [{ title: '<script>x()</script>Pay', due: null }] } }]);
    await say('hello');
    expect(target.querySelector('img')).toBeNull();
    expect(target.querySelector('.turn.assistant:not(.greeting) b')).toBeNull();
    expect(target.textContent).toContain('<b>bold</b>');
    expect(target.querySelector('.proposal q').textContent).toBe('<script>x()</script>Pay');
  });

  test('S3 by chat: the proposal is added only when the user adds it', async () => {
    const server = await open([
      { body: { text: 'I proposed that errand.', reads: 0, proposals: [{ title: 'Pick up dry cleaning', due: '2026-10-09' }] } },
      { body: { text: 'Another.', reads: 0, proposals: [{ title: 'Water the ferns', due: null }] } },
    ]);
    await say('pick up dry cleaning, Friday');
    expect(server.requests.filter((r) => r.path === '/api/errands' && r.method === 'POST')).toEqual([]);
    expect(target.querySelector('.proposal').textContent).toContain('Pick up dry cleaning');
    byText(target, '.proposal button', `Add to ${names['pages.errands']}`).click();
    await settle();
    const added = server.requests.filter((r) => r.path === '/api/errands' && r.method === 'POST');
    expect(added.map((r) => r.body)).toEqual([{ title: 'Pick up dry cleaning', due_on: '2026-10-09' }]);
    expect(server.errands.map((e) => [e.title, e.due_on])).toEqual([['Pick up dry cleaning', '2026-10-09']]);
    expect(target.querySelector('[data-proposal="added"]')).not.toBeNull();
    await say('and water the ferns');
    const second = server.requests.filter((r) => r.path === '/api/chat')[1].body.messages;
    expect(second.map((m) => m.role)).toEqual(['user', 'assistant', 'user']);
    byText(target, '[data-proposal="shown"] button', 'Not now').click();
    await settle();
    expect(target.querySelector('[data-proposal="dismissed"]')).not.toBeNull();
    expect(server.errands).toHaveLength(1);
  });

  test("code's figures and the mark of a number no read gave show under the reply, as text (GF9, GF10)", async () => {
    await open([{ body: { text: 'You have 7 open errands.', proposals: [], reads: 1, marked: 'Not in the records: 7.',
      figures: [{ title: 'Errands, every errand', person: false,
        lines: ['4 errands: 4 open, 0 done, 0 dropped.', 'Open: 1 overdue, 0 due today, <b>2</b> due in the next 7 days.'] },
      { title: 'Mail, this week', person: true, lines: ['3 messages: 2 received, 1 sent.'] }] } },
    { body: { text: 'Hello.', proposals: [], reads: 0, marked: null, figures: [] } }]);
    await say('What is on my plate?');
    const reply = target.querySelector('[data-turn="1"]');
    expect(reply.querySelector('.marked').textContent).toBe('Not in the records: 7.');
    const figures = reply.querySelector('.figures');
    expect(figures.dataset.figures).toBe('2');
    expect(figures.textContent).toContain('Errands, every errand:');
    expect(figures.textContent).toContain('4 errands: 4 open, 0 done, 0 dropped.');
    expect(figures.textContent).toContain("Mail, this week, one person's records:");
    expect(figures.textContent).toContain('<b>2</b>');
    expect(figures.querySelector('b')).toBeNull();
    await say('hi');
    const second = target.querySelector('[data-turn="3"]');
    expect(second.querySelector('.marked')).toBeNull();
    expect(second.querySelector('.figures').textContent).toContain('No records were read');
    expect(target.querySelector('[data-turn="0"] .figures')).toBeNull();
  });

  test('when the assistant is not there, the page says so and keeps the draft', async () => {
    await open([{ status: 503, body: { error: 'no-assistant', message: 'the assistant is not set up' } }]);
    await say('hello?');
    expect(target.querySelector('.problem').textContent).toContain('not set up');
    expect(target.querySelector('#chat-draft').value).toBe('hello?');
    expect(target.querySelectorAll('.turn:not(.greeting)')).toHaveLength(0);
  });
});
