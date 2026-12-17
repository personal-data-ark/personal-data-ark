<!-- Domains: what each caller may see of each domain (summary, basics, full) and what happens past
     it (ask: a card for you; never). A change makes a new contract version, in force from the
     caller's next call. A caller can be switched off here. The connector (stage H): its kill switch,
     the enrolment window a new sign-in needs, a reopen after a spike close, and signing every
     outside client out; each change is logged by the gateway. The action agent's VM (stage J): its
     state, start, stop and rebuild. "Connect your actual AI" (Part J2): a guide around the connector's own
     controls, step by step; the plain controls stay for a user who prefers them. -->
<script>
  import { onDestroy, onMount } from 'svelte';
  import { changeCaller, changeConnector, loadDomains } from '../lib/api.js';
  import { BEYOND, callerName, contractName, DOMAINS, LEVELS } from '../lib/cards.js';
  import { CONNECT, mcpAddress, missingWords } from '../lib/connect.js';
  import AgentVm from '../components/AgentVm.svelte';
  import ConnectAi from '../components/ConnectAi.svelte';
  import SignOutAll from '../components/SignOutAll.svelte';

  let { names } = $props();

  let callers = $state([]);
  let connector = $state(null);
  let ask = $state(null);
  let failedDeletes = $state(0);
  let loading = $state(true);
  let problem = $state('');
  let saved = $state('');
  let guide = $state(false);

  // An AI of the user's own reaches the connector by its public address alone: without one the guide can only end at
  // its second step, so it is not offered, and what is missing is said instead (DR-397).
  const reachable = $derived(Boolean(mcpAddress(connector?.public_url)));
  const needs = $derived(missingWords(names));

  async function load() {
    try {
      const found = await loadDomains();
      callers = found.callers;
      connector = found.connector;
      ask = found.ask ?? null;
      failedDeletes = Object.values(found.failed_deletes ?? {}).reduce((a, n) => a + (Number.isInteger(n) ? n : 0), 0);
    } catch (error) {
      problem = error.message;
    } finally {
      loading = false;
    }
  }

  onMount(load);

  // The enrolment window counts down here between loads.
  const tick = setInterval(() => {
    if (connector?.window > 0) connector = { ...connector, window: connector.window - 1 };
  }, 1000);
  onDestroy(() => clearInterval(tick));

  async function outside(body, done) {
    problem = '';
    saved = '';
    try {
      connector = await changeConnector(body);
      saved = done;
    } catch (error) {
      problem = error.message;
      await load();
    }
  }

  const left = (seconds) => `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`;

  async function change(caller, body) {
    problem = '';
    saved = '';
    try {
      const changed = await changeCaller(caller.caller, body);
      callers = callers.map((c) => (c.caller === changed.caller ? changed : c));
      saved = `Saved: ${callerName(names, changed.caller)} is now under ${contractName(names, changed.caller, changed.contract)}.`;
    } catch (error) {
      problem = error.message;
      await load(); // show what is in force, not the choice that was refused
    }
  }

  // The assistant's profile for outside questions, when it is not simply free.
  const ASK_WORDS = {
    answering: 'The assistant is answering a question from outside.',
    closed: 'Answers in words for callers outside are paused: the assistant is still finishing a question '
      + 'that was given up on. They resume when it is done.',
    stuck: 'Answers in words for callers outside are paused: the assistant has run longer than it may. '
      + 'Restart the assistant to end it (deploy/README.md, The assistant).',
  };

  // The outside callers first; the Ark's own assistant (kind `assistant`, gateway/rules.py) apart, below (DR-323).
  const outsiders = $derived(callers.filter((c) => c.kind !== 'assistant'));
  const own = $derived(callers.filter((c) => c.kind === 'assistant'));
  const below = (caller) => DOMAINS.filter((d) => !['full', 'none'].includes(caller.levels[d].level));
  // at none the caller gets nothing of the domain, so its beyond setting does not apply (DR-391)
  const nothing = (caller) => DOMAINS.filter((d) => caller.levels[d].level === 'none');

  const level = (caller, domain, event) => change(caller, { levels: { [domain]: { level: event.currentTarget.value } } });
  const beyond = (caller, domain, event) => change(caller, { levels: { [domain]: { beyond: event.currentTarget.value } } });
</script>

<section class="domains">
  <h2>{names['pages.domains']}</h2>
  {#if loading}
    <p class="quiet" aria-live="polite">Loading…</p>
  {:else}
    {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
    {#if saved}<p class="hint" aria-live="polite">{saved}</p>{/if}
    {#snippet levels(caller)}
      <table>
        <thead><tr><th scope="col"></th><th scope="col">May see</th><th scope="col">Beyond that</th></tr></thead>
        <tbody>
          {#each DOMAINS as domain (domain)}
            <tr data-domain={domain}>
              <th scope="row">{names[`domains.${domain}`]}</th>
              <td>
                <select class="level" aria-label={`${names[`domains.${domain}`]}: may see`}
                        value={caller.levels[domain].level} onchange={(e) => level(caller, domain, e)}>
                  {#each LEVELS as lv (lv)}<option value={lv}>{names[`levels.${lv}`]}</option>{/each}
                </select>
              </td>
              <td>
                <!-- greyed at none, where nothing is given and so nothing is beyond it (DR-391) -->
                <select class="beyond" aria-label={`${names[`domains.${domain}`]}: beyond that`}
                        disabled={caller.levels[domain].level === 'none'}
                        value={caller.levels[domain].beyond} onchange={(e) => beyond(caller, domain, e)}>
                  {#each BEYOND as bd (bd)}<option value={bd}>{names[`beyond.${bd}`]}</option>{/each}
                </select>
                {#if caller.levels[domain].level === 'none'}<span class="quiet small" data-beyond-unused>does not apply</span>{/if}
              </td>
            </tr>
          {/each}
        </tbody>
      </table>
    {/snippet}

    {#each outsiders as caller (caller.caller)}
      <div class="caller" data-caller={caller.caller}>
        <div class="caller-head">
          <h3>{callerName(names, caller.caller)}</h3>
          <span class="quiet">{contractName(names, caller.caller, caller.contract)}</span>
          <button class="switch" aria-pressed={caller.on} onclick={() => change(caller, { on: !caller.on })}>
            {caller.on ? 'On' : 'Off'}
          </button>
        </div>
        {@render levels(caller)}
      </div>
    {:else}
      <p class="quiet">No outside AI yet.</p>
    {/each}

    {#each own as caller (caller.caller)}
      <!-- The Ark's own assistant (DR-323): below the outside callers, folded, and named for what it is. Its Chat
           reads at full everywhere unless the user lowers it, and a lowered domain shows Chat placeholders. -->
      <details class="caller own-assistant" data-caller={caller.caller} data-own-assistant>
        <summary>
          Your Ark's own assistant ({names['pages.chat']}, on this computer's model): sees everything by default
        </summary>
        <div class="caller-head">
          <p class="quiet small">This is not an outside AI: it is the assistant that answers you in
            {names['pages.chat']}, on this computer. <span class="quiet">{caller.contract}</span></p>
          <button class="switch" aria-pressed={caller.on} onclick={() => change(caller, { on: !caller.on })}>
            {caller.on ? 'On' : 'Off'}
          </button>
        </div>
        {#if below(caller).length}
          <p class="problem" data-below-full>Below full in {below(caller).map((d) => names[`domains.${d}`]).join(', ')}:
            {names['pages.chat']} then shows placeholders such as "Person B" there, not names.</p>
        {/if}
        {#if nothing(caller).length}
          <p class="problem" data-at-none>{names['levels.none']} in {nothing(caller).map((d) => names[`domains.${d}`]).join(', ')}:
            {names['pages.chat']} then gets nothing from there.</p>
        {/if}
        {@render levels(caller)}
      </details>
    {/each}

    {#if ask && ASK_WORDS[ask.state]}
      <p class={ask.state === 'answering' ? 'quiet' : 'problem'} data-ask={ask.state}>{ASK_WORDS[ask.state]}</p>
    {/if}
    {#if failedDeletes > 0}
      <!-- DR-95: Hermes refused or missed deletes of its sessions; what they hold stays in its memory. -->
      <p class="problem" data-failed-deletes={failedDeletes}>
        The assistant could not delete {failedDeletes === 1 ? 'one of its sessions' : `${failedDeletes} of its sessions`}
        since the gateway started: what {failedDeletes === 1 ? 'it holds' : 'they hold'} stays in the assistant's memory
        until it restarts. The gateway's log says why (hermes-delete); restarting the assistant clears them
        (deploy/README.md, The assistant).
      </p>
    {/if}

    <div class="connector" data-connector={connector?.set_up ? 'set-up' : 'not-set-up'}>
      <h3>{names['pages.connector']}</h3>
      {#if connector?.set_up}
        <!-- In the order a user meets them (DR-397): sign-ins, the switch, signing everyone out, and last the guide for
             an AI of their own. The guide, once open, opens sign-ins itself. -->
        {#if !guide}
          {#if connector.closed}
            <p class="problem" data-closed>Closed to new sign-ins by itself after {connector.refused} refused sign-ins in a short time (a client already signed in is still served).</p>
            <button onclick={() => outside({ reopen: true }, 'Reopened.')}>Reopen</button>
          {/if}
          {#if connector.window > 0}
            <p data-window>New sign-ins are open for {left(connector.window)}. Connect from the caller now; its
              sign-in page asks for this pairing code, then allow its card on the Approvals page.</p>
            {#if connector.pairing}
              <p>Pairing code: <code class="code" data-pairing>{connector.pairing.slice(0, 4)} {connector.pairing.slice(4)}</code></p>
            {/if}
            <button onclick={() => outside({ window: 'close' }, 'New sign-ins are closed.')}>Close now</button>
          {:else}
            {#if connector.window_ended === 'wrong-codes'}
              <p class="problem" data-window-ended="wrong-codes">Sign-ins closed early: someone typed wrong pairing
                codes. Open sign-ins again for a new code when you are ready to connect.</p>
            {/if}
            <p class="quiet">A new sign-in needs a window you open here, for {Math.round(connector.window_seconds / 60)} minutes.</p>
            <button disabled={!connector.switch || connector.closed}
                    onclick={() => outside({ window: 'open' }, 'New sign-ins are open.')}>Open sign-ins</button>
          {/if}
        {/if}
        <div class="caller-head apart">
          <p data-switch={connector.switch ? 'on' : 'off'}>
            {connector.switch ? 'On: callers from outside are answered.' : 'Off: every call from outside is refused.'}
          </p>
          <!-- labelled by what it does, the state said beside it (DR-322): "On" read as both -->
          <button class="switch" data-switch-action={connector.switch ? 'off' : 'on'}
                  onclick={() => outside({ on: !connector.switch }, connector.switch ? 'Outside access is off.' : 'Outside access is on.')}>
            {connector.switch ? 'Turn outside access off' : 'Turn outside access on'}
          </button>
        </div>
        <!-- under a line of its own, marked as what it is, and asked again on the page before it acts (DR-322) -->
        <SignOutAll onconfirm={() => outside({ sign_out: true }, 'Every outside sign-in has ended.')} />
        <div class="apart">
          {#if guide}
            <ConnectAi {names} {connector} onconnector={(state) => (connector = state)}
                       onclose={async () => { guide = false; await load(); }} />
          {:else}
            <p><button class="primary" type="button" data-connect-ai disabled={!reachable} aria-describedby="connect-ai-says"
                       onclick={() => (guide = true)}>{CONNECT}</button>
              {#if reachable}<span class="quiet small" id="connect-ai-says">a guide, step by step.</span>{/if}</p>
            {#if !reachable}
              <div class="quiet small" id="connect-ai-says" data-connect-needs>
                {#each needs as line (line)}<p>{line}</p>{/each}
              </div>
            {/if}
          {/if}
        </div>
      {:else}
        <p class="quiet">Not set up: the connector runs with deploy/compose.connector.yaml (deploy/README.md,
          "The connector").</p>
      {/if}
    </div>

    <AgentVm {names} />
  {/if}
</section>
