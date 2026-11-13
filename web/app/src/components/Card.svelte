<!-- One approval card (PDA-37, PDA-38): what would leave, to whom, why (the caller's own words,
     quoted), the ticket; and, while it waits, the owner's two answers. Every sentence is a fixed
     template (lib/cards.js); the value and the purpose are shown as quoted text alone. Stage H's
     cards about the connector (a sign-in's consent, a spike close) show their own facts. -->
<script>
  import { cardAbout, cardHeading, clock, OUTSIDE, outsideAbout, outsideHeading, STATE_WORDS, wipedWords }
    from '../lib/cards.js';

  let { card, names, focused = false, busy = false, onanswer } = $props();
</script>

<article class="card {card.state}" class:focused id={card.card} data-card={card.card} data-kind={card.kind}>
  {#if OUTSIDE[card.kind]}
  <h3 class="card-title">{outsideHeading(card, names)}</h3>
  <p class="quiet">{outsideAbout(card, names)}</p>
  {#if card.kind === 'consent'}
    <dl class="facts">
      {#if card.pairing}<dt>Pairing code</dt><dd><code class="code" data-pairing>{card.pairing}</code></dd>{/if}
      <dt>Code</dt><dd><code class="code">{card.code}</code></dd>
      <dt>Client</dt><dd><code>{card.client}</code></dd>
      <dt>Answers go to</dt><dd><code>{card.redirect}</code></dd>
      <dt>Raised</dt><dd>{clock(card.created_at)}</dd>
      {#if card.state === 'waiting'}<dt>Lapses</dt><dd>{clock(card.lapses_at)}</dd>{/if}
    </dl>
  {/if}
  {#if card.state === 'waiting'}
    <div class="answers">
      <button class="primary" disabled={busy} onclick={() => onanswer?.(card, 'send-once')}>{OUTSIDE[card.kind].yes}</button>
      <button disabled={busy} onclick={() => onanswer?.(card, 'not-this-time')}>{OUTSIDE[card.kind].no}</button>
    </div>
  {:else}
    <p class="state">{OUTSIDE[card.kind][card.state] || STATE_WORDS[card.state]}{card.answered_at ? ` (${clock(card.answered_at)})` : ''}</p>
  {/if}
  {:else}
  <h3 class="card-title">{cardHeading(card, names)}</h3>
  <p class="quiet">{cardAbout(card, names)}</p>

  <h4>What would leave</h4>
  {#if card.value.length}
    <ol class="value">
      {#each card.value as item, i (i)}
        <li><q class="quoted">{item.text}</q></li>
      {/each}
    </ol>
  {:else}
    <p class="quiet">{wipedWords(card)}</p>
  {/if}

  <h4>Why, as the caller put it</h4>
  {#if card.purpose}
    <blockquote class="quoted purpose">{card.purpose}</blockquote>
  {:else}
    <p class="quiet">No purpose was given.</p>
  {/if}

  <dl class="facts">
    <dt>Contract</dt><dd>{card.contract}</dd>
    <dt>Ticket</dt><dd><code>{card.ticket}</code></dd>
    <dt>Raised</dt><dd>{clock(card.created_at)}</dd>
    {#if card.state === 'waiting'}<dt>Lapses</dt><dd>{clock(card.lapses_at)}</dd>{/if}
  </dl>

  {#if card.state === 'waiting'}
    <div class="answers">
      <button class="primary" disabled={busy} onclick={() => onanswer?.(card, 'send-once')}>{names['cards.send_once']}</button>
      <button disabled={busy} onclick={() => onanswer?.(card, 'not-this-time')}>{names['cards.not_this_time']}</button>
    </div>
    <p class="quiet small">Once, for this ticket alone; it changes no level.</p>
  {:else}
    <p class="state">{STATE_WORDS[card.state]}{card.answered_at ? ` (${clock(card.answered_at)})` : ''}</p>
  {/if}
  {/if}
</article>
