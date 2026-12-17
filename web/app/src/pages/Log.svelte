<!-- Log: every crossing, newest first: who asked, under which contract, what it was given and the
     rule and level it was given by; refusals, card answers, collections and level changes too.
     Read here alone: no caller can read or change it (PDA-43). What crossed is shown as text. -->
<script>
  import { onMount } from 'svelte';
  import { loadLog } from '../lib/api.js';
  import { callerName, clock, contractName } from '../lib/cards.js';

  let { names } = $props();

  let entries = $state([]);
  let loading = $state(true);
  let more = $state(true);
  let problem = $state('');

  async function load(before) {
    try {
      const found = await loadLog(before);
      entries = before ? [...entries, ...found] : found;
      more = found.length === 50;
    } catch (error) {
      problem = error.message;
    } finally {
      loading = false;
    }
  }

  onMount(() => load());

  const TOOL_WORDS = { get_details: 'records', ask: 'a question', get_answer: 'a ticket collected',
    card: 'your answer to a card', levels: 'levels changed', switch: 'caller switched', connector: 'its door',
    action: 'an action for the action agent' };
  // Stage G: a read by the assistant, for a caller's question or for your chat (it crosses nothing itself).
  const VIA_WORDS = { ask: 'for its question', chat: 'for your chat' };
  // Gold first (GF10): numbers in an answer that no read the answer drew on gave, marked by the gateway, counted.
  let marked = $derived(entries.reduce((sum, e) => sum + (Number.isInteger(e.crossed?.marked) ? e.crossed.marked : 0), 0));
  let markedAnswers = $derived(entries.filter((e) => Number.isInteger(e.crossed?.marked) && e.crossed.marked > 0).length);
</script>

<section class="log">
  <h2>{names['pages.log']}</h2>
  {#if loading}
    <p class="quiet" aria-live="polite">Loading…</p>
  {:else}
    {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
    {#if entries.length}
      <p class="small marks-total" data-marks={marked}>Numbers marked as not in the records: {marked}{marked ? ` (in ${markedAnswers} answer${markedAnswers === 1 ? '' : 's'})` : ''}, in the entries shown.</p>
    {/if}
    <ol class="entries">
      {#each entries as entry (entry.log_id)}
        <li class="entry {entry.status}" data-entry={entry.log_id}>
          <div class="entry-head">
            <span class="who">{entry.tool === 'connector' && !entry.caller_id ? names['pages.connector'] : callerName(names, entry.caller_id || 'unknown')}</span>
            <span class="what">{TOOL_WORDS[entry.tool] || entry.tool}{entry.crossed?.door === 'connector' ? `, through ${names['pages.connector']}` : ''}{entry.domain ? `: ${names[`domains.${entry.domain}`] || entry.domain}` : ''}{entry.crossed?.via ? `, read by ${names['assistant.name']} ${VIA_WORDS[entry.crossed.via] || ''}` : ''}</span>
            <span class="status">{entry.status}{entry.reason ? ` (${entry.reason})` : ''}</span>
          </div>
          <div class="quiet small">
            {clock(entry.at)}{entry.contract ? ` · ${contractName(names, entry.caller_id, entry.contract)}` : ''}{entry.level ? ` · given at ${names[`levels.${entry.level}`] || entry.level}` : ''}
          </div>
          {#if entry.crossed?.sign_in}<div class="small">Refused: <code>{entry.crossed.sign_in}</code>{entry.crossed.address ? `, from ${entry.crossed.address}` : ''}</div>{/if}
          {#if entry.rule}<div class="rule small">Rule: <code>{entry.rule}</code></div>{/if}
          {#if entry.purpose}<blockquote class="quoted purpose">{entry.purpose}</blockquote>{/if}
          {#if entry.ticket_id}<div class="small">Ticket <code>{entry.ticket_id}</code></div>{/if}
          {#if entry.crossed?.names || entry.crossed?.markers}
            <div class="small placement">Taken out of the answer: {entry.crossed.names || 0} name(s), {entry.crossed.markers || 0} line(s) shaped like the footer</div>
          {/if}
          {#if entry.crossed?.marked}
            <div class="small marks" data-marked={entry.crossed.marked}>Marked as not in the records: {entry.crossed.marked} number(s)</div>
          {/if}
          {#if entry.crossed?.text}
            <details>
              <summary>What crossed</summary>
              <pre class="crossed">{entry.crossed.text}</pre>
            </details>
          {/if}
        </li>
      {:else}
        <li class="quiet">Nothing has crossed yet.</li>
      {/each}
    </ol>
    {#if more && entries.length}
      <button class="link" onclick={() => load(entries[entries.length - 1].log_id)}>Older</button>
    {/if}
  {/if}
</section>
