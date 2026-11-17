<!-- The action agent's VM (stage J): its state, and start, stop and rebuild, through the controller
     on the computer. Every sentence is fixed here; the server sends only words from short lists. -->
<script>
  import { onDestroy, onMount } from 'svelte';
  import { changeVm, loadVm } from '../lib/api.js';

  let { names } = $props();

  let vm = $state(null);
  let problem = $state('');
  let confirming = $state(false);

  const STATES = {
    running: 'Running.',
    off: 'Off.',
    starting: 'Starting…',
    stopping: 'Shutting down…',
    saved: 'Saved (paused to disk).',
    paused: 'Paused.',
    missing: 'Not built yet: run the build on the computer (action_agent/README.md).',
    other: 'In a state this page does not know: look on the computer.',
  };
  const BUSY = {
    start: 'Starting it…',
    stop: 'Shutting it down…',
    rebuild: 'Rebuilding it: a fresh install takes 15 to 30 minutes, then its network check runs.',
  };
  const WHY = {
    'not-this-vm': 'the controller looks after another VM (check action_agent.vm_name)',
    'not-an-action': 'the controller does not know that action',
    busy: 'something else was under way',
    'bad-request': 'the controller could not read the request',
    'script-failed': 'the script on the computer failed (run it by hand there to see why)',
    'agent-silent': 'the new VM did not answer in time',
    'wall-failed': 'its network check did not pass: something besides its proxy answered it',
    'task-failed': 'the task on the computer did not finish it (see its last run below)',
    'task-silent': 'the task on the computer wrote no result in time: it may still be under way, or it stopped before '
      + 'it could write one (not run as SYSTEM, its copy moved, or its folder changeable by others: register the tasks '
      + 'again as administrator; Task Scheduler\'s history says which)',
    'seed-failed': 'the new seed could not be made on the computer',
    'seed-refused': 'the task refused the new seed (it was not the one made for it)',
    'secrets-unlocked': 'the secrets folder on the computer may be changed by another account, so no seed was made: '
      + 'run python -m action_agent secure-secrets there once (as you), then rebuild again',
  };
  // The VM's SYSTEM tasks (Part J3): whether they are registered, and the last result one wrote.
  const RAN = { running: 'under way', done: 'done', failed: 'failed' };
  const TASK_WHY = {
    'seed-refused': 'the seed it found was not the one made for it',
    'not-ours': 'the VM of that name was not made by the build',
    'not-built': 'the VM, its switch or its install disc is missing: run the build',
    'boot-iso-changed': 'the install disc is not the one the build made',
    busy: 'another of its tasks was under way, so it did nothing',
    error: 'an error on the computer',
  };
  // When the tasks are stale, the files that changed since they were registered (the review of J3, M1).
  const FILES = { 'vm.ps1': "the VM's script (vm.ps1)", 'common.ps1': 'its shared functions (common.ps1)',
    'config.json': 'the settings (config.json)' };
  const changed = (files) => (files || []).filter((f) => FILES[f]).map((f) => FILES[f]).join(', ');
  const when = (at) => new Date(at).toLocaleString();
  const ran = (r) => `Last run on the computer: ${r.action}, ${RAN[r.result]}, ${when(r.at)}`
    + (r.result === 'failed' && TASK_WHY[r.why] ? ` (${TASK_WHY[r.why]}).` : '.');
  const DONE = { start: 'Started.', stop: 'Shut down.', rebuild: 'Rebuilt: a clean VM, and only its proxy answers it.' };

  async function load() {
    try {
      vm = await loadVm();
      problem = '';
    } catch (error) {
      problem = error.message;
    }
  }

  onMount(load);
  const poll = setInterval(load, 10000);
  onDestroy(() => clearInterval(poll));

  async function act(action) {
    problem = '';
    confirming = false;
    try {
      vm = await changeVm(action);
    } catch (error) {
      problem = error.message;
      await load();
    }
  }

  const last = (l) => (l.outcome === 'done' ? DONE[l.action]
    : `The last ${l.action} did not finish: ${WHY[l.why] || 'it was refused'}.`);
</script>

<div class="vm" data-vm={vm?.set_up ? 'set-up' : 'not-set-up'}>
  <h3>{names['action_agent.label']}</h3>
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  {#if vm?.set_up}
    <p data-state={vm.state}>Its computer (a VM): {STATES[vm.state] || 'asking…'}</p>
    {#if vm.tasks === 'stale'}
      <p class="problem" data-tasks="stale">The computer's tasks run an older copy of the VM's scripts or settings{#if
        changed(vm.changed)}: {changed(vm.changed)} changed since they were registered{/if}. Check that the change is one you
        pulled yourself, then register them again: as your daily account, python -m action_agent register-prepare (it shows
        the git state and the scripts' SHA-256), then action_agent\vm\register.ps1 -User &lt;that account&gt; in Windows
        PowerShell opened as administrator (it shows the same SHA-256 and the change before it asks).</p>
    {:else if vm.tasks === 'none'}
      <p class="quiet" data-tasks="none">No tasks registered on the computer: a rebuild needs them (python -m action_agent
        register-prepare as your daily account, then action_agent\vm\register.ps1 once, as administrator;
        action_agent/README.md, step 8).</p>
    {/if}
    {#if vm.ran}<p class={vm.ran.result === 'failed' ? 'problem' : 'quiet'} data-ran={vm.ran.result}>{ran(vm.ran)}</p>{/if}
    {#if vm.busy}
      <p class="quiet" data-busy={vm.busy} aria-live="polite">{BUSY[vm.busy]}</p>
    {:else}
      {#if vm.last}<p class={vm.last.outcome === 'done' ? 'hint' : 'problem'} data-last={vm.last.outcome}>{last(vm.last)}</p>{/if}
      <p>
        {#if vm.state === 'running'}
          <button onclick={() => act('stop')}>Shut down</button>
        {:else if vm.state === 'off' || vm.state === 'saved'}
          <button onclick={() => act('start')}>Start</button>
        {/if}
        {#if !confirming}
          <button onclick={() => (confirming = true)}>Rebuild…</button>
        {/if}
      </p>
      {#if confirming}
        <p data-confirm>Rebuilding erases the VM and installs it again from the start (15 to 30 minutes). Nothing of
          yours is on it.</p>
        <p><button onclick={() => act('rebuild')}>Rebuild now</button>
          <button onclick={() => (confirming = false)}>Cancel</button></p>
      {/if}
    {/if}
  {:else}
    <p class="quiet">Not set up: start the host side on the computer (python -m action_agent host; action_agent/README.md).</p>
  {/if}
</div>
