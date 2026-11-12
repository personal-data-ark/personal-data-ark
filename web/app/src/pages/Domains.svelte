<!-- Domains: what each caller may see of each domain (summary, basics, full) and what happens past
     it (ask: a card for you; never). A change makes a new contract version, in force from the
     caller's next call. A caller can be switched off here. The connector's switch is shown as it
     stands: its control comes with the connector (stage H). -->
<script>
  import { onMount } from 'svelte';
  import { changeCaller, loadDomains } from '../lib/api.js';
  import { BEYOND, callerName, DOMAINS, LEVELS } from '../lib/cards.js';

  let { names } = $props();

  let callers = $state([]);
  let connector = $state(null);
  let loading = $state(true);
  let problem = $state('');
  let saved = $state('');

  async function load() {
    try {
      const found = await loadDomains();
      callers = found.callers;
      connector = found.connector;
    } catch (error) {
      problem = error.message;
    } finally {
      loading = false;
    }
  }

  onMount(load);

  async function change(caller, body) {
    problem = '';
    saved = '';
    try {
      const changed = await changeCaller(caller.caller, body);
      callers = callers.map((c) => (c.caller === changed.caller ? changed : c));
      saved = `Saved: ${callerName(names, changed.caller)} is now under ${changed.contract}.`;
    } catch (error) {
      problem = error.message;
      await load(); // show what is in force, not the choice that was refused
    }
  }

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
    {#each callers as caller (caller.caller)}
      <div class="caller" data-caller={caller.caller}>
        <div class="caller-head">
          <h3>{callerName(names, caller.caller)}</h3>
          <span class="quiet">{caller.contract}</span>
          <button class="switch" aria-pressed={caller.on} onclick={() => change(caller, { on: !caller.on })}>
            {caller.on ? 'On' : 'Off'}
          </button>
        </div>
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
                  <select class="beyond" aria-label={`${names[`domains.${domain}`]}: beyond that`}
                          value={caller.levels[domain].beyond} onchange={(e) => beyond(caller, domain, e)}>
                    {#each BEYOND as bd (bd)}<option value={bd}>{names[`beyond.${bd}`]}</option>{/each}
                  </select>
                </td>
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
    {:else}
      <p class="quiet">No caller yet.</p>
    {/each}

    <div class="connector" data-connector={connector?.set_up ? 'set-up' : 'not-set-up'}>
      <h3>{names['pages.connector']}</h3>
      {#if connector?.set_up}
        <p>{connector.switch ? 'On: callers from outside are answered.' : 'Off: every call from outside is refused.'}</p>
      {:else}
        <p class="quiet">Not set up yet: the connector, and its switch here, come in stage H of the build.</p>
      {/if}
    </div>
  {/if}
</section>
