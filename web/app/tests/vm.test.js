// Stage J: the action agent's VM on the Domains page, against a fake page's server: its state in
// fixed words, Start and Shut down by state, Rebuild only after a second, confirming tap, an action
// under way shown and no control offered meanwhile, the last outcome, and "not set up".
import { afterEach, beforeEach, describe, expect, test } from 'vitest';
import { mount, unmount } from 'svelte';
import App from '../src/App.svelte';
import { byText, fakeServer, settle, testNames } from './helpers.js';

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

async function open(vm) {
  window.location.hash = '#/domains';
  const server = fakeServer({ names, vm });
  app = mount(App, { target });
  await settle();
  return { server, section: target.querySelector('.vm') };
}

const SET_UP = { set_up: true, vm: 'made-up-agent-vm', busy: null, last: null };

describe('the action agent VM', () => {
  test('not set up: says how, offers nothing', async () => {
    const { section } = await open(undefined);
    expect(section.dataset.vm).toBe('not-set-up');
    expect(section.querySelector('h3').textContent).toBe(names['action_agent.label']);
    expect(section.textContent).toContain('python -m action_agent host');
    expect(section.querySelector('button')).toBeNull();
  });

  test('running: Shut down sends stop; the action under way is shown with no control', async () => {
    const { server, section } = await open({ ...SET_UP, state: 'running' });
    expect(section.querySelector('[data-state]').textContent).toContain('Running.');
    expect(byText(section, 'button', 'Start')).toBeUndefined();
    byText(section, 'button', 'Shut down').click();
    await settle();
    expect(server.requests.at(-1)).toMatchObject({ method: 'POST', path: '/api/vm', body: { action: 'stop' } });
    expect(server.requests.at(-1).headers['X-Ark-Request']).toBe('page');
    expect(section.querySelector('[data-busy="stop"]').textContent).toContain('Shutting it down');
    expect(section.querySelector('button')).toBeNull();
  });

  test('off: Start sends start', async () => {
    const { server, section } = await open({ ...SET_UP, state: 'off' });
    expect(byText(section, 'button', 'Shut down')).toBeUndefined();
    byText(section, 'button', 'Start').click();
    await settle();
    expect(server.requests.at(-1).body).toEqual({ action: 'start' });
  });

  test('Rebuild asks first; Cancel sends nothing; Rebuild now sends rebuild', async () => {
    const { server, section } = await open({ ...SET_UP, state: 'running' });
    byText(section, 'button', 'Rebuild…').click();
    await settle();
    expect(section.querySelector('[data-confirm]').textContent).toContain('erases the VM');
    byText(section, 'button', 'Cancel').click();
    await settle();
    expect(server.requests.filter((r) => r.method === 'POST')).toHaveLength(0);
    byText(section, 'button', 'Rebuild…').click();
    await settle();
    byText(section, 'button', 'Rebuild now').click();
    await settle();
    expect(server.requests.at(-1).body).toEqual({ action: 'rebuild' });
    expect(section.querySelector('[data-busy="rebuild"]').textContent).toContain('15 to 30 minutes');
  });

  test('the last outcome in fixed words, and a state it does not know', async () => {
    let { section } = await open({ ...SET_UP, state: 'running', last: { action: 'rebuild', outcome: 'done' } });
    expect(section.querySelector('[data-last="done"]').textContent).toContain('only its proxy answers it');
    unmount(app);
    ({ section } = await open({ ...SET_UP, state: 'other', last: { action: 'rebuild', outcome: 'failed', why: 'wall-failed' } }));
    expect(section.querySelector('[data-last="failed"]').textContent).toContain('network check did not pass');
    expect(section.querySelector('[data-state]').textContent).toContain('does not know');
  });
});
