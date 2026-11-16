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
  };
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
