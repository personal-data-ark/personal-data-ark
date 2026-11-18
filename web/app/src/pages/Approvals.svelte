<!-- Approvals: the cards waiting for the owner, then the ones answered lately. A notification opens
     the page at its card (#/approvals/<card>), which is shown first and marked. Notifications on
     this device are turned on here (a tap is what lets a phone's browser ask). -->
<script>
  import { onMount } from 'svelte';
  import { answerCard, getCard, listCards } from '../lib/api.js';
  import { cardInHash, forgetFirstHash, forgetSettledHashes } from '../lib/cards.js';
  import { pushState, turnOff, turnOn } from '../lib/push.js';
  import Card from '../components/Card.svelte';

  let { names } = $props();

  let cards = $state([]);
  let loading = $state(true);
  let problem = $state('');
  let busy = $state(false);
  let focus = $state(cardInHash(typeof location === 'undefined' ? '' : location.hash));
  let push = $state('');

  let waiting = $derived(cards.filter((c) => c.state === 'waiting'));
  let answered = $derived(cards.filter((c) => c.state !== 'waiting'));

  async function load() {
    try {
      let found = await listCards('all');
      if (focus && !found.some((c) => c.card === focus)) {
        try {
          found = [await getCard(focus), ...found];
        } catch (error) {
          problem = 'That card is not here any more.';
          if (error?.status === 404) forgetFirstHash(focus);    // removed, by its own id
        }
      }
      cards = found;
      forgetSettledHashes(found);
    } catch (error) {
      problem = error.message;
    } finally {
      loading = false;
    }
  }

  $effect(() => {
    const follow = () => {
      focus = cardInHash(location.hash);
      if (focus) load();
    };
    window.addEventListener('hashchange', follow);
    return () => window.removeEventListener('hashchange', follow);
  });

  $effect(() => {
    if (!focus || loading) return;
    const shown = document.getElementById(focus);
    if (shown && typeof shown.scrollIntoView === 'function') shown.scrollIntoView({ block: 'start' });
  });

  onMount(async () => {
    await load();
    try {
      push = await pushState();
    } catch {
      push = 'not-set-up';
    }
  });

  async function answer(card, choice) {
    busy = true;
    problem = '';
    try {
      const changed = await answerCard(card.card, choice, card.kind === 'action' ? card.hash : undefined);
      cards = cards.map((c) => (c.card === changed.card ? changed : c));
      if (changed.state !== 'waiting') forgetFirstHash(changed.card);
    } catch (error) {
      problem = error.message;
      await load();
    } finally {
      busy = false;
    }
  }

  async function toggle() {
    try {
      push = push === 'on' ? await turnOff() : await turnOn();
    } catch (error) {
      problem = error.message;
    }
  }

  const PUSH_WORDS = {
    'not-set-up': 'Notifications are not set up on this computer (deploy/README.md, Notifications).',
    unsupported: 'This browser cannot show notifications here. On an iPhone, open the page from its home-screen icon.',
    blocked: 'Notifications are blocked for this page in the browser’s settings.',
    on: 'Notifications are on for this device.',
    off: 'Notifications are off for this device.',
  };
</script>

<section class="approvals">
  <h2>{names['pages.approvals']}</h2>

  {#if loading}
    <p class="quiet" aria-live="polite">Loading…</p>
  {:else}
    {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
    <div data-section="waiting">
      {#each waiting as card (card.card)}
        <Card {card} {names} {busy} focused={card.card === focus} onanswer={answer} />
      {:else}
        <p class="quiet empty">No card is waiting.</p>
      {/each}
    </div>
    {#if answered.length}
      <h3>Answered lately</h3>
      <div data-section="answered">
        {#each answered as card (card.card)}
          <Card {card} {names} focused={card.card === focus} />
        {/each}
      </div>
    {/if}
  {/if}

  {#if push}
    <div class="push" data-push={push}>
      <p class="quiet">{PUSH_WORDS[push]}</p>
      {#if push === 'on' || push === 'off'}
        <button onclick={toggle}>{push === 'on' ? 'Turn notifications off' : 'Turn notifications on'}</button>
      {/if}
    </div>
  {/if}
</section>
