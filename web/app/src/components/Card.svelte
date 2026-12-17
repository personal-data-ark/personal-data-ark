<!-- One approval card (PDA-37, PDA-38): what would leave, to whom, why (the caller's own words,
     quoted), the ticket; and, while it waits, the owner's two answers. Every sentence is a fixed
     template (lib/cards.js); the value and the purpose are shown as quoted text alone. Stage H's
     cards about the connector (a sign-in's consent, a spike close) show their own facts. Stage K's
     action card shows the action exactly as stored (the page, each field and value, the button, the
     hash), where the proposal came from (the chat turn, the user's message, the domains read), the
     fingerprint of the key the page signs Do it once with (DR-68) and, once it ran, the report the
     gateway worded. A value with anything beyond ASCII shows its code points under it. All of it, the
     lapse too, is what the page's server computed from the action's one canonical text, the text it
     signs (web/approvals.py): a card without that text shows field names alone, no hash, and Do it
     once cannot be pressed. A card shown again with another hash than the one this page first showed
     for it is marked "changed since you first saw it", and Do it once then needs a second tap. -->
<script>
  import { ACTION, actionAbout, codeOf, actionHeading, cardAbout, cardHeading, changedSince, clock, codePoints, hashGroups,
    OUTSIDE, outsideAbout, outsideHeading, provenanceWords, readsWords, runWords, STATE_WORDS,
    contractName, wipedWords } from '../lib/cards.js';

  let { card, names, focused = false, busy = false, onanswer } = $props();
  // The hash this page first showed for the card, when the one shown now differs (Part K's third fix round).
  let changedFrom = $derived(changedSince(card));
  let tappedOnce = $state(null);           // the changed hash a first tap of Do it once was given for

  function doItOnce() {
    if (changedFrom && tappedOnce !== card.hash) {
      tappedOnce = card.hash;               // a second tap, on this same hash, approves it
      return;
    }
    onanswer?.(card, 'send-once');
  }
</script>

<article class="card {card.state}" class:focused id={card.card} data-card={card.card} data-kind={card.kind}>
  {#if card.kind === 'action'}
  <h3 class="card-title">{actionHeading(card, names)}</h3>
  <p class="quiet">{actionAbout()}</p>
  <div class="provenance" data-provenance>
    <p class="quiet small">{provenanceWords(card.provenance)}</p>
    {#if card.provenance?.asked}
      <p class="small">Your message that started it:</p>
      <q class="quoted" data-asked>{card.provenance.asked}</q>
      {#if codePoints(card.provenance.asked).length}<p class="points" data-points="asked">{codePoints(card.provenance.asked).join(' ')}</p>{/if}
    {/if}
    {#if card.provenance}<p class="quiet small" data-reads>{readsWords(card.provenance)}</p>{/if}
    {#if card.state === 'waiting'}<p class="quiet small">If you did not ask for this, choose Not this time.</p>{/if}
  </div>
  {#if card.action}
    <dl class="facts action">
      {#if card.action.page}<dt>Page</dt><dd><code data-page>{card.action.page}</code></dd>{/if}
      {#each card.action.fields as field, i (i)}
        <dt>Type into <code>{field.name}</code></dt>
        <dd>
          {#if field.value === null}<span class="quiet" data-field={field.name}>(the value is wiped)</span>
          {:else}
            <q class="quoted" data-field={field.name}>{field.value}</q>
            {#if codePoints(field.value).length}<p class="points" data-points={field.name}>{codePoints(field.value).join(' ')}</p>{/if}
          {/if}
        </dd>
      {/each}
      {#if card.action.press}
        <dt>Then press</dt>
        <dd>
          <q class="quoted" data-press>{card.action.press}</q>
          {#if codePoints(card.action.press).length}<p class="points" data-points="press">{codePoints(card.action.press).join(' ')}</p>{/if}
        </dd>
      {/if}
      {#if card.hash}<dt>Hash</dt><dd><code class="hash" data-hash>{hashGroups(card.hash)}</code>
        {#if changedFrom}<p class="state" data-changed>Changed since you first saw it: this page first showed this card with
          the hash <code>{hashGroups(changedFrom)}</code>. Read every value again before you approve it.</p>{/if}</dd>
      {:else if card.state === 'waiting'}<dt>Hash</dt><dd><span class="quiet" data-hash>none: this page has no text of the action to compute it from</span></dd>{/if}
      {#if card.state === 'waiting'}
        <dt>Signed with</dt>
        <dd>{#if card.approval_key}your page's key <code data-approval-key>{card.approval_key}</code> (the host side prints the
          one it trusts at its start: they should match){:else}<span data-approval-key>no key: this page cannot approve an action</span>{/if}</dd>
      {/if}
      <dt>Raised</dt><dd>{clock(card.created_at)}</dd>
      {#if card.state === 'waiting' && card.action.lapses_at}<dt>Lapses</dt><dd data-lapses>{clock(card.action.lapses_at)}</dd>{/if}
    </dl>
  {:else if card.state === 'waiting'}
    <p class="state" data-unreadable>The action stored for this card is not one this page can read: do not approve it.</p>
  {/if}
  {#if card.state === 'waiting'}
    <div class="answers">
      <button class="primary" disabled={busy || !card.action || !card.hash || !card.approval_key} onclick={doItOnce}>{ACTION.yes}</button>
      <button disabled={busy} onclick={() => onanswer?.(card, 'not-this-time')}>{ACTION.no}</button>
    </div>
    {#if changedFrom}<p class="quiet small" data-second-tap>{tappedOnce === card.hash
      ? 'It changed since you first saw it: tap Do it once again to approve it as it is shown now.'
      : 'It changed since you first saw it: Do it once needs a second tap.'}</p>{/if}
    <p class="quiet small">Once, for this card alone; it allows nothing else.</p>
  {:else}
    <p class="state">{ACTION[card.state] || STATE_WORDS[card.state]}{card.answered_at ? ` (${clock(card.answered_at)})` : ''}</p>
    {#if card.state === 'approved' || card.run}
      <p class="run" data-run={card.run ?? 'waiting'}>{runWords(card)}</p>
      {#if card.report?.length}
        <ol class="report">
          {#each card.report as line, i (i)}<li>{line}</li>{/each}
        </ol>
      {/if}
    {/if}
  {/if}
  {:else if OUTSIDE[card.kind]}
  <h3 class="card-title">{outsideHeading(card, names)}</h3>
  <p class="quiet">{outsideAbout(card, names)}</p>
  {#if card.kind === 'consent'}
    <dl class="facts">
      {#if card.pairing}<dt>Pairing code</dt><dd><code class="code" data-pairing>{card.pairing}</code></dd>{/if}
      <dt>Code</dt><dd><code class="code" data-code>{codeOf(card)}</code></dd>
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
    <dt>Contract</dt><dd>{contractName(names, card.caller, card.contract)}</dd>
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
