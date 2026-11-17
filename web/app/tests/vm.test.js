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
  test('the tasks: register again when stale, a hint when none, the last run in fixed words', async () => {
    const ran = { action: 'rebuild', result: 'failed', at: '2026-11-17T09:30:00Z', why: 'seed-refused' };
    let { section } = await open({ ...SET_UP, state: 'off', tasks: 'stale', ran, changed: ['vm.ps1', 'config.json', '<b>x</b>'] });
    const stale = section.querySelector('[data-tasks="stale"]').textContent.replace(/\s+/g, ' ');
    expect(stale).toContain('register them again');
    expect(stale).toContain("the VM's script (vm.ps1), the settings (config.json) changed since they were registered");
    expect(stale).toContain('one you pulled yourself');
    expect(stale).toContain('register-prepare (it shows the git state');
    expect(stale).toContain('register.ps1 -User <that account>');
    expect(stale).not.toContain('<b>');
    expect(section.querySelector('[data-ran="failed"]').textContent).toContain('rebuild, failed');
    expect(section.querySelector('[data-ran="failed"]').textContent).toContain('not the one made for it');
    unmount(app);
    ({ section } = await open({ ...SET_UP, state: 'off', tasks: 'none', ran: null,
      last: { action: 'rebuild', outcome: 'failed', why: 'task-silent' } }));
    expect(section.querySelector('[data-tasks="none"]').textContent.replace(/\s+/g, ' ')).toContain('register.ps1');
    expect(section.querySelector('[data-ran]')).toBeNull();
    expect(section.querySelector('[data-last="failed"]').textContent).toContain('wrote no result in time');
    expect(section.querySelector('[data-last="failed"]').textContent).toContain('stopped before it could write one');
    unmount(app);
    ({ section } = await open({ ...SET_UP, state: 'off', tasks: 'registered',
      ran: { action: 'stop', result: 'failed', at: '2026-11-17T09:32:00Z', why: 'busy' } }));
    expect(section.querySelector('[data-ran="failed"]').textContent).toContain('another of its tasks was under way');
    unmount(app);
    ({ section } = await open({ ...SET_UP, state: 'running', tasks: 'registered',
      ran: { action: 'start', result: 'done', at: '2026-11-17T09:31:00Z' } }));
    expect(section.querySelector('[data-tasks]')).toBeNull();
    expect(section.querySelector('[data-ran="done"]').textContent).toContain('start, done');
  });
});
