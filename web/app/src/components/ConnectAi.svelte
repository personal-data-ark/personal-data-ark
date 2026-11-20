<!-- "Connect an AI" (Part J2, DR-57): a five-step guide on Domains around the doors the page already
     has: (1) choose the AI, (2) line up (the connector's public address to copy, where to add it),
     (3) match the spin (Open sign-ins: the real window, its pairing code and its time left), (4)
     lock (the real consent card, answered through the card API), (5) docked (the three tools, a
     question to try, Sign every outside client out). It calls only what the page already calls,
     and reads the real state to move on, or to back off to step 3's start and say why. It reads
     nothing while the tab is hidden (and once more as soon as it is shown again); leaving it with
     sign-ins open says they stay open and offers to close them (Part J2's review, 8). -->
<script>
  import { onDestroy, onMount } from 'svelte';
  import { answerCard, changeConnector, getCard, listCards, loadDomains, loadLog } from '../lib/api.js';
  import { STEPS } from '../lib/dock.js';
  import { aiOf, AIS, countdown, mcpAddress, newest, pairingShown, reading, SIGNS_IN, signedIn, TOOLS, TRY, UNTESTED,
    WHY } from '../lib/connect.js';
  import Card from './Card.svelte';
  import Dock from './Dock.svelte';

  let { names, connector, onconnector, onclose, every = 3000 } = $props();

  let step = $state(0);
  let ai = $state('claude');
  let why = $state('');            // why the picture backed off to step 3's start
  let problem = $state('');
  let note = $state('');
  let copied = $state('');
  let busy = $state(false);
  let pairing = $state(null);      // the code of the window this guide is following
  let after = 0;                   // the newest log entry when that window opened
  let left = $state(0);            // its seconds left, counted down here, set from each reading
  let card = $state(null);         // its consent card
  let allowedAt = 0;
  let docked = $state(false);
  let timer = null;
  let following = false;           // a sign-in is under way: read every few seconds while the tab is shown
  let leaving = $state(false);     // Leave was pressed with sign-ins open: say so, offer to close them

  let chosen = $derived(aiOf(ai));
  let address = $derived(mcpAddress(connector?.public_url));
  let takes = $derived(SIGNS_IN.includes(ai));
  let phase = $derived(
    step === 2 ? (pairing && left > 0 && !why ? 'held' : 'start')
      : step === 3 ? (card?.state === 'approved' ? 'held' : 'start') : 'held');
  let pictured = $derived(chosen.key === 'other' ? 'Your AI' : chosen.name);

  // The window counts down here between readings.
  const second = setInterval(() => {
    if (left > 0) left -= 1;
  }, 1000);

  const hidden = () => typeof document !== 'undefined' && document.visibilityState === 'hidden';

  // Page Visibility: no reading while the tab is hidden; one at once when it is shown again.
  function shownAgain() {
    if (hidden()) {
      pause();
    } else if (following && timer === null) {
      look();
      timer = setInterval(look, every);
    }
  }

  onMount(() => {
    document.addEventListener('visibilitychange', shownAgain);
    return () => document.removeEventListener('visibilitychange', shownAgain);
  });

  onDestroy(() => {
    clearInterval(second);
    stop();
  });

  function pause() {
    if (timer !== null) clearInterval(timer);
    timer = null;
  }

  function stop() {
    following = false;
    pause();
  }

  function follow() {
    stop();
    following = true;
    if (!hidden()) timer = setInterval(look, every);
  }

  let windowOpen = $derived((pairing && left > 0) || connector?.window > 0);

  function leave() {
    if (step !== 4 && windowOpen && !leaving) {
      leaving = true;
      return;
    }
    stop();
    onclose?.();
  }

  async function closeAndLeave() {
    await closeWindow();
    if (!problem) {
      leaving = false;
      onclose?.();
    }
  }

  function go(to) {
    problem = '';
    note = '';
    step = to;
    if (to === 2 && connector?.window > 0 && connector?.pairing && !pairing) adopt(connector);
  }

  // A window already open (from the plain controls, or this guide before) is followed as it stands.
  async function adopt(state) {
    pairing = state.pairing;
    left = state.window;
    try {
      after = newest(await loadLog());
    } catch {
      after = 0;
    }
    follow();
  }

  async function openWindow() {
    busy = true;
    problem = '';
    why = '';
    card = null;
    try {
      after = newest(await loadLog());
      const state = await changeConnector({ window: 'open' });
      onconnector?.(state);
      pairing = state.pairing;
      left = state.window;
      follow();
    } catch (error) {
      problem = error.message;
    } finally {
      busy = false;
    }
  }

  async function closeWindow() {
    stop();
    try {
      onconnector?.(await changeConnector({ window: 'close' }));
    } catch (error) {
      problem = error.message;
    }
    pairing = null;
    left = 0;
  }

  function backOff(kind) {
    stop();
    why = WHY[kind](chosen.short === 'your AI' ? 'your AI' : chosen.name);
    pairing = null;
    card = null;
    left = 0;
    docked = false;
    step = 2;
  }

  // One reading of the real state, every few seconds while a sign-in is under way.
  async function look() {
    try {
      if (step === 2 && pairing) {
        const state = (await loadDomains()).connector;
        onconnector?.(state);
        const cards = await listCards('all');
        const log = await loadLog();
        const found = reading({ connector: state, cards, log, pairing, after, left });
        if (found.kind === 'card') {
          card = found.card;
          why = '';
          step = 3;
          answered(card);
        } else if (found.kind === 'open' || found.kind === 'wrong-code') {
          left = state.window;
          why = found.kind === 'wrong-code' ? WHY['wrong-code'](chosen.short === 'your AI' ? 'your AI' : chosen.name) : why;
        } else {
          backOff(found.kind);
        }
      } else if (step === 3 && card) {
        if (card.state === 'waiting') {
          card = await getCard(card.card);
          answered(card);
        } else if (card.state === 'approved') {
          if (signedIn(await loadLog(), card.card, after)) {
            docked = true;
            stop();
            step = 4;
          } else if (allowedAt && Date.now() - allowedAt > 600_000) {
            backOff('unfinished');
          }
        }
      } else {
        stop();
      }
    } catch (error) {
      problem = error.message;
    }
  }

  function answered(found) {
    if (found.state === 'declined') backOff('declined');
    else if (found.state === 'lapsed') backOff('lapsed');
    else if (found.state === 'approved' && !allowedAt) allowedAt = Date.now();
  }

  async function answer(shown, choice) {
    busy = true;
    problem = '';
    try {
      card = await answerCard(shown.card, choice);
      answered(card);
    } catch (error) {
      problem = error.message;
    } finally {
      busy = false;
    }
  }

  async function copy() {
    copied = '';
    try {
      await navigator.clipboard.writeText(address);
      copied = 'Copied.';
    } catch {
      copied = 'Copy it by hand: select the address above.';
    }
  }

  async function signOut() {
    problem = '';
    try {
      onconnector?.(await changeConnector({ sign_out: true }));
      note = 'Every outside sign-in has ended. Connect again from step 1 whenever you like.';
      docked = false;
    } catch (error) {
      problem = error.message;
    }
  }
</script>

<div class="connect" data-connect-step={STEPS[step].key}>
  <Dock {step} {phase} ai={pictured} />
  <p class="quiet small">Step {step + 1} of {STEPS.length}</p>
  <h4 data-step-title>{STEPS[step].title}</h4>
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}

  {#if step === 0}
    <p>Your Ark is the ship; the AI you choose docks with it, and then asks only what its levels let it.</p>
    <div class="choices" role="radiogroup" aria-label="Your AI">
      {#each AIS as one (one.key)}
        <label class="choice" class:on={ai === one.key}>
          <input type="radio" name="connect-ai" value={one.key} checked={ai === one.key} onchange={() => (ai = one.key)} />
          {one.name}{#if one.untested}{' '}<span class="untested" data-untested-mark>untested</span>{/if}
        </label>
      {/each}
    </div>
    {#if !takes}
      <p class="problem" data-not-yet>Not yet: this Ark's connector lets only the clients on its list sign in, Claude
        and ChatGPT (untested); the list is fixed in its code. {chosen.name} would be refused at its sign-in. Choose
        one of those, or wait for a version that lists {chosen.short}.</p>
    {:else if chosen.untested}
      <p class="hint" data-untested>{chosen.name}: {UNTESTED}</p>
    {/if}
  {:else if step === 1}
    {#if address}
      <p>Give {chosen.name} your Ark's address. Until you allow its sign-in, all it gets there is the way to sign in.</p>
      <p class="address"><code data-address>{address}</code> <button type="button" onclick={copy}>Copy</button></p>
      {#if copied}<p class="hint" aria-live="polite">{copied}</p>{/if}
      <ol>
        <li>{chosen.where}</li>
        <li><strong>Don't press Connect yet</strong>: sign-ins open in the next step, for five minutes.</li>
      </ol>
    {:else}
      <p class="problem" data-no-address>Not on the internet yet: the connector has no public address, so no AI can
        reach it. deploy/README.md, "The connector on the internet", puts it there (the Funnel sidecar and your
        tailnet's name); then come back to this step.</p>
    {/if}
  {:else if step === 2}
    {#if why}<p class="problem" role="alert" data-why>{why}</p>{/if}
    {#if pairing && left > 0}
      <p>Sign-ins are open for <strong data-left>{countdown(left)}</strong>, for one sign-in, and only with this code:</p>
      <p><code class="code" data-pairing>{pairingShown(pairing)}</code></p>
      <ol>
        <li>In {chosen.name}, press Connect on your Ark's connector.</li>
        <li>A sign-in tab opens and asks for a pairing code: type the code above there.</li>
      </ol>
      <p class="quiet small" aria-live="polite">This page moves on by itself when the card comes up.</p>
      <button type="button" onclick={closeWindow}>Close sign-ins</button>
    {:else}
      <p>Open sign-ins here first: for five minutes your Ark takes one sign-in, and only one that types the pairing code
        this page then shows.</p>
      {#if !connector?.switch}
        <p class="problem">Outside access is off: turn it on above first.</p>
      {:else if connector?.closed}
        <p class="problem">The connector closed itself after many refused sign-ins: reopen it first.</p>
      {/if}
      <button class="primary" type="button" disabled={busy || !connector?.switch || connector?.closed} onclick={openWindow}
              data-open>Open sign-ins</button>
    {/if}
  {:else if step === 3}
    {#if card?.state === 'approved'}
      <p data-allowed>Allowed. {chosen.name} now finishes its sign-in in its own tab; this page moves on when it has.</p>
    {:else}
      <p>The card below asks whether {chosen.name} may dock. Compare its code with the one on {chosen.name}'s sign-in
        tab, and allow it only if they match and you started this sign-in a moment ago, in your own {chosen.name}. Not
        yours, or the codes differ? Refuse it.</p>
    {/if}
    {#if card}<Card {card} {names} {busy} onanswer={answer} />{/if}
  {:else}
    <p data-docked>{chosen.name} is docked. It sees three tools, and every answer goes through the gateway under its
      contract and levels:</p>
    <ul class="tools">
      {#each TOOLS as tool (tool.name)}<li><code>{tool.name}</code>: {tool.what}</li>{/each}
    </ul>
    <p>A question to try, in a new chat: <q data-try>{TRY}</q></p>
    <p>To undock every AI at once: <button type="button" onclick={signOut} data-sign-out>Sign every outside client out</button></p>
    {#if note}<p class="hint" aria-live="polite">{note}</p>{/if}
  {/if}

  <div class="steps-foot">
    {#if step > 0 && step < 3}<button type="button" onclick={() => go(step - 1)}>Back</button>{/if}
    {#if step === 0}<button class="primary" type="button" disabled={!takes} onclick={() => go(1)} data-next>Next</button>{/if}
    {#if step === 1}<button class="primary" type="button" disabled={!address} onclick={() => go(2)} data-next>Next</button>{/if}
    <button type="button" onclick={leave} data-leave>{step === 4 ? 'Done' : 'Leave the guide'}</button>
  </div>
  {#if leaving}
    <div class="leaving" role="alertdialog" aria-label="Sign-ins are still open" data-leaving>
      <p>Sign-ins stay open after you leave the guide{left > 0 ? `, for ${countdown(left)} more` : ''}: anyone with the
        code can still start a sign-in (its card would still need your Allow). Close them now?</p>
      <div class="steps-foot">
        <button class="primary" type="button" onclick={closeAndLeave} data-close-leave>Close sign-ins and leave</button>
        <button type="button" onclick={() => { leaving = false; stop(); onclose?.(); }} data-leave-open>Leave them open</button>
        <button type="button" onclick={() => (leaving = false)} data-stay>Stay in the guide</button>
      </div>
    </div>
  {/if}
</div>

<style>
  .connect { display: grid; gap: 8px; border: 1px solid var(--line); border-radius: var(--radius); padding: 12px;
    background: var(--surface); }
  h4 { margin: 0; }
  .choices { display: grid; gap: 6px; }
  .choice { display: flex; gap: 8px; align-items: center; border: 1px solid var(--line); border-radius: var(--radius);
    padding: 8px 10px; }
  .choice.on { border-color: var(--accent); }
  .untested { font-size: 0.75rem; text-transform: uppercase; letter-spacing: 0.04em; color: var(--muted);
    border: 1px solid var(--line); border-radius: var(--radius); padding: 0 6px; }
  .address { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
  .address code { overflow-wrap: anywhere; }
  .steps-foot { display: flex; gap: 8px; flex-wrap: wrap; }
  .leaving { display: grid; gap: 6px; border-top: 1px solid var(--line); padding-top: 8px; }
  ol, ul { margin: 0; padding-left: 20px; display: grid; gap: 4px; }
</style>
