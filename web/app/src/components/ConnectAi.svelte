<!-- "Connect your actual AI" (Part J2, DR-57; made dummy-proof by DR-388): a five-step guide on Domains around the doors the
     page already has: (1) choose the AI, the one step with Next; (2) line up: Open sign-ins alone, nothing to copy
     yet; (3) match the spin: the window's time left, the sign-in tab's question drawn before it is asked, the
     address with Copy (held while the window is shut) and the acts to do now, in order, each warning above its act;
     (4) lock: the card's six characters big, from the card's own reader, the warning above Allow, and "after Allow,
     go back"; (5) finish in the AI, then docked on the person's word once the gateway has registered the sign-in.
     "Didn't work?" on every step. It calls only what the page already calls, and reads the real state to move on,
     or to back off to step 3's start and say why. Opened with a window already open, it lands on step 3 and, with
     no AI known for that window in the page's memory, asks which AI it is for. It reads nothing while the tab is
     hidden (and once more as soon as it is shown again); leaving it with sign-ins open says they stay open and
     offers to close them (Part J2's review, 8). -->
<script>
  import { onDestroy, onMount } from 'svelte';
  import { answerCard, changeConnector, getCard, listCards, loadDomains, loadLog } from '../lib/api.js';
  import { codeOf } from '../lib/cards.js';
  import { stageOf, STEPS } from '../lib/dock.js';
  import { ALREADY_OPEN, ASK, aiOf, AIS, backOf, canNext, cardAi, countdown, dotTo, finish, give, HELD_COPY, lineUp,
    lockWords, mcpAddress, newest, NOTHING_YET, OPEN_ELSEWHERE, openWords, pairingShown, parts, reading, remember, SAFE, SHUT,
    SIGNS_IN, signedIn, TOOLS, trouble, TRY, UNTESTED, WHICH, WHY, windowAi, windowLine } from '../lib/connect.js';
  import Card from './Card.svelte';
  import Dock from './Dock.svelte';
  import SignOutAll from './SignOutAll.svelte';

  let { names, connector, onconnector, onclose, every = 3000 } = $props();

  let step = $state(0);
  let ai = $state('claude');
  let sure = $state(true);         // the AI is known: chosen on step 1, remembered for its window, or its card's caller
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
  let seen = $state(false);        // the gateway registered the allowed card's sign-in
  let finished = $state(false);    // the person said the AI says connected (the page's memory alone)
  let sheet = $state(false);       // "Didn't work?" is open
  let timer = null;
  let following = false;           // a sign-in is under way: read every few seconds while the tab is shown
  let leaving = $state(false);     // Leave was pressed with sign-ins open: say so, offer to close them

  let chosen = $derived(aiOf(ai));
  let named = $derived(chosen.key === 'other' ? 'your AI' : chosen.name);
  let address = $derived(mcpAddress(connector?.public_url));
  let takes = $derived(SIGNS_IN.includes(ai));
  let open = $derived(Boolean(pairing && left > 0));
  let unsure = $derived(!sure && step === 2);   // Lock never asks: a card names its caller
  let phase = $derived(step === 2 ? (open && !why && !unsure ? 'held' : 'start') : step === 3 ? 'start' : 'held');
  let stage = $derived(stageOf(step, phase, finished));
  let pictured = $derived(unsure || chosen.key === 'other' ? 'Your AI' : chosen.name);
  let given = $derived(give({ open, address, ai, pairing }));
  let line = $derived(windowLine(left));
  let lined = $derived(lineUp({ connector, address }));
  let title = $derived(step === 4 ? (finished ? STEPS[4].title : finish(named, seen).title) : STEPS[step].title);
  let key = $derived(step === 4 && !finished ? 'finish' : STEPS[step].key);
  let back = $derived(backOf(step));
  let signers = AIS.filter((one) => SIGNS_IN.includes(one.key));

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
    land();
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

  // Where the guide opens: the real state, not a stored step. A window open: step 3, following it; a consent card
  // waiting: step 4 with it; else step 1. The AI is the one this page opened the window for, or the card's caller
  // (one it does not name is "your AI"); a window with neither, the step asks.
  async function land() {
    if (connector?.window > 0 && connector?.pairing) {
      const known = windowAi(connector.pairing);
      if (known) ai = known;
      sure = Boolean(known);
      step = 2;
      await adopt(connector);
      return;
    }
    try {
      // Only a card of a window this page opened (review, low 2): a card from a sign-in started elsewhere waits on
      // Approvals, never one tap from Allow in a guide just opened.
      const waiting = (await listCards('all')).find((c) => c.kind === 'consent' && c.state === 'waiting'
        && windowAi(c.pairing));
      if (!waiting || step !== 0) return;
      ai = windowAi(waiting.pairing);
      sure = true;
      card = waiting;
      pairing = waiting.pairing || null;
      after = newest(await loadLog());
      step = 3;
      follow();
    } catch {
      // Nothing to land on: the guide starts at step 1.
    }
  }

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
    sheet = false;
    step = to;
    // Back to Match the spin with a window open follows it again (review M1): the reading stopped when the guide
    // left the step, so it restarts here, and a window with another code (opened on another screen) is adopted.
    if (to === 2 && connector?.window > 0 && connector?.pairing) {
      if (pairing !== connector.pairing) adopt(connector);
      else if (!following) follow();
    }
  }

  function next() {
    if (!canNext(step, takes)) return;
    sure = true;
    go(1);
  }

  function pick(key) {
    ai = key;
    sure = true;
    if (pairing) remember(pairing, key);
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
      remember(pairing, ai);
      step = 2;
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
    why = WHY[kind](named);
    pairing = null;
    card = null;
    left = 0;
    allowedAt = 0;
    seen = false;
    finished = false;
    step = 2;
  }

  // "Didn't work?"'s one way to start again: Line up, sending nothing.
  function startAgain() {
    stop();
    sheet = false;
    why = '';
    problem = '';
    card = null;
    pairing = null;
    left = 0;
    allowedAt = 0;
    seen = false;
    finished = false;
    step = 1;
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
          if (!sure) {
            ai = cardAi(card) || 'other';
            sure = true;
          }
          step = 3;
          answered(card);
        } else if (found.kind === 'open' || found.kind === 'wrong-code') {
          left = state.window;
          why = found.kind === 'wrong-code' ? WHY['wrong-code'](named) : why;
        } else {
          backOff(found.kind);
        }
      } else if (step === 3 && card) {
        if (card.state === 'waiting') {
          card = await getCard(card.card);
          answered(card);
        }
      } else if (step === 4 && card && !seen) {
        if (signedIn(await loadLog(), card.card, after)) {
          seen = true;
          stop();
        } else if (allowedAt && Date.now() - allowedAt > 600_000) {
          backOff('unfinished');
        }
      } else {
        stop();
      }
    } catch (error) {
      problem = error.message;
    }
  }

  // The card's answer: refused or lapsed backs off; allowed goes on to Finish in the AI.
  function answered(found) {
    if (found.state === 'declined') backOff('declined');
    else if (found.state === 'lapsed') backOff('lapsed');
    else if (found.state === 'approved') {
      if (!allowedAt) allowedAt = Date.now();
      if (step === 3) step = 4;
    }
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

  // Copy writes only what the window being open gives (`give`'s copy): nothing while it is shut.
  async function copy() {
    copied = '';
    if (!given.copy) return;
    try {
      await navigator.clipboard.writeText(given.copy);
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
    } catch (error) {
      problem = error.message;
    }
  }
</script>

<div class="connect" data-connect-step={key}>
  <Dock step={stage.step} phase={stage.phase} ai={pictured} />
  <ol class="dots" aria-label="Steps">
    {#each STEPS as one, i (one.key)}
      <li>
        {#if dotTo(step, i) !== null}
          <button type="button" class="dot behind" aria-label="Back to {one.title}" onclick={() => go(i)} data-dot={i}></button>
        {:else}
          <span class="dot" class:here={i === step} class:ahead={i > step} aria-current={i === step ? 'step' : undefined}
                data-dot={i}></span>
        {/if}
      </li>
    {/each}
  </ol>
  <p class="quiet small">Step {step + 1} of {STEPS.length}</p>
  <h4 data-step-title>{title}</h4>
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}

  {#if unsure}
    <div class="which" data-which>
      <p><strong>{WHICH}</strong> Sign-ins are open, and this page does not know which AI you opened them for.</p>
      <div class="steps-foot">
        {#each signers as one (one.key)}
          <button type="button" onclick={() => pick(one.key)} data-which-ai={one.key}>{one.name}</button>
        {/each}
        <button type="button" onclick={closeWindow} data-close-window>Close sign-ins</button>
      </div>
    </div>
  {:else if step === 0}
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
    {#if lined.kind === 'no-address'}
      <p class="problem" data-no-address>Not on the internet yet: the connector has no public address, so no AI can
        reach it. deploy/README.md, "The connector on the internet", puts it there (the Funnel sidecar and your
        tailnet's name); then come back to this step.</p>
    {:else if lined.kind === 'open'}
      <p data-already-open>{ALREADY_OPEN}</p>
      <button class="primary" type="button" onclick={() => go(2)} data-go-on>Go on</button>
    {:else}
      <p>First open sign-ins here. For {countdown(connector?.window_seconds || 300)} your Ark then takes one sign-in,
        and only one that types the pairing code this page shows.</p>
      {#if lined.kind === 'off'}
        <p class="problem">Outside access is off: turn it on above first.</p>
      {:else if lined.kind === 'closed'}
        <p class="problem">The connector closed itself after many refused sign-ins: reopen it first.</p>
      {/if}
      <button class="primary" type="button" disabled={busy || lined.kind !== 'shut'} onclick={openWindow}
              data-open>{openWords(connector)}</button>
      <p class="quiet small" data-nothing-yet>{NOTHING_YET}</p>
    {/if}
  {:else if step === 2}
    {#if open}
      <p class="chip {line.tone}" data-window-line data-tone={line.tone}>Sign-ins open · one sign-in ·
        <strong data-left>{countdown(left)}</strong></p>
      {#if why}<p class="problem" role="alert" data-why>{why}</p>{/if}
      <div class="ask" data-ask>
        <p class="quiet small">The sign-in tab will ask you this:</p>
        <div class="ask-box">
          <strong data-ask-heading>{ASK.heading}</strong>
          <span class="ask-row"><code class="field" data-pairing>{pairingShown(pairing)}</code>
            <span class="ringed" data-ringed>{ASK.button}</span></span>
        </div>
      </div>
      <p class="address"><code data-address>{address}</code>
        <button type="button" onclick={copy} data-copy>Copy</button></p>
      {#if copied}<p class="hint" aria-live="polite">{copied}</p>{/if}
      <ol data-now>
        {#each given.list as act, i (i)}
          <li>{#each parts(act) as run, k (k)}{#if run.bold}<strong>{run.text}</strong>{:else}{run.text}{/if}{/each}</li>
        {/each}
      </ol>
      <p class="quiet small" aria-live="polite" data-waiting>{given.waiting}</p>
      <button type="button" onclick={closeWindow}>Close sign-ins</button>
    {:else}
      <p class="problem" role="alert" data-why>{why || SHUT}</p>
      {#if lined.kind === 'off'}
        <p class="problem">Outside access is off: turn it on above first.</p>
      {:else if lined.kind === 'closed'}
        <p class="problem">The connector closed itself after many refused sign-ins: reopen it first.</p>
      {/if}
      {#if lined.kind === 'open'}
        <p data-open-elsewhere>{OPEN_ELSEWHERE}</p>
        <button class="primary" type="button" onclick={() => { why = ''; adopt(connector); }} data-follow>Follow this
          window</button>
      {:else}
        <button class="primary" type="button" disabled={busy || lined.kind !== 'shut'} onclick={openWindow}
                data-open>{openWords(connector, true)}</button>
      {/if}
      {#if address}
        <p class="address dim" aria-disabled="true"><code data-address>{address}</code>
          <button type="button" onclick={copy} data-copy>{HELD_COPY}</button></p>
      {/if}
    {/if}
  {:else if step === 3}
    {#if card}
      {@const words = lockWords(named)}
      <p data-lock-lead>{words.lead}</p>
      <p class="quiet small">{words.same}</p>
      <p class="letters" data-letters>{codeOf(card)}</p>
      <p class="warn" data-warn>{words.warn}</p>
      <Card {card} {names} {busy} onanswer={answer} />
    {/if}
  {:else if !finished}
    {@const fin = finish(named, seen)}
    <p data-allowed>{fin.lead}</p>
    <ol data-finish>
      {#each fin.list as act, i (i)}
        <li>{#each parts(act) as run, k (k)}{#if run.bold}<strong>{run.text}</strong>{:else}{run.text}{/if}{/each}</li>
      {/each}
    </ol>
    <p class="quiet small" aria-live="polite" data-seen={seen}>{fin.state}</p>
    {#if fin.button}
      <button class="primary" type="button" onclick={() => (finished = true)} data-says-connected>{fin.button}</button>
    {/if}
  {:else}
    <p data-docked>{chosen.name} is docked. It sees three tools, and every answer goes through the gateway under its
      contract and levels:</p>
    <ul class="tools">
      {#each TOOLS as tool (tool.name)}<li><code>{tool.name}</code>: {tool.what}</li>{/each}
    </ul>
    <p>A question to try, in a new chat: <q data-try>{TRY}</q></p>
    <SignOutAll lead="To undock every AI at once: " onconfirm={signOut} />
    {#if note}<p class="hint" aria-live="polite">{note}</p>{/if}
  {/if}

  <div class="steps-foot">
    {#if back !== null}<button type="button" onclick={() => go(back)} data-back>Back</button>{/if}
    {#if step === 0}<button class="primary" type="button" disabled={!canNext(step, takes)} onclick={next} data-next>Next</button>{/if}
    {#if !(step === 4 && finished)}
      <button type="button" class="link" onclick={() => (sheet = !sheet)} data-trouble>Didn't work?</button>
    {/if}
    <button type="button" onclick={leave} data-leave>{step === 4 && finished ? 'Done' : 'Leave the guide'}</button>
  </div>
  {#if sheet}
    {@const help = trouble(step, named)}
    <div class="sheet" role="dialog" aria-label="Didn't work?" data-sheet>
      <p><strong>Didn't work?</strong> Usually one of these:</p>
      <ul>
        {#each help.causes as cause, i (i)}<li>{cause}</li>{/each}
      </ul>
      {#if help.again}
        <p>{SAFE}</p>
        <button class="primary" type="button" onclick={startAgain} data-again>{help.again}</button>
      {/if}
      <button type="button" onclick={() => (sheet = false)} data-sheet-close>Close</button>
    </div>
  {/if}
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
  .dim { opacity: 0.5; }
  .dots { list-style: none; display: flex; gap: 8px; justify-content: center; margin: 0; padding: 0; }
  .dot { display: block; width: 10px; height: 10px; border-radius: 50%; border: 1px solid var(--muted); padding: 0;
    background: none; }
  .dot.here { background: var(--accent); border-color: var(--accent); }
  .dot.behind { background: var(--muted); cursor: pointer; }
  .dot.ahead { opacity: 0.4; }
  .chip { margin: 0; padding: 4px 8px; border-radius: var(--radius); border: 1px solid var(--accent); justify-self: start; }
  .chip.low { border-color: var(--lock); }
  .chip.shut { border-color: var(--late); color: var(--late); }
  .ask { display: grid; gap: 4px; }
  .ask-box { display: grid; gap: 6px; border: 1px solid var(--line); border-radius: var(--radius); padding: 8px 10px;
    color: var(--muted); }
  .ask-row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
  .field { border: 1px solid var(--line); border-radius: 4px; padding: 2px 8px; color: var(--ink); }
  .ringed { border: 2px solid var(--accent); border-radius: 999px; padding: 2px 10px; color: var(--ink); }
  .letters { margin: 0; font-family: monospace; font-size: 2rem; letter-spacing: 0.2em; }
  .warn { margin: 0; font-weight: 600; }
  .which, .sheet { display: grid; gap: 6px; border: 1px solid var(--line); border-radius: var(--radius); padding: 8px 10px; }
  .link { background: none; border: none; text-decoration: underline; padding: 0; }
  .steps-foot { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
  .leaving { display: grid; gap: 6px; border-top: 1px solid var(--line); padding-top: 8px; }
  ol, ul { margin: 0; padding-left: 20px; display: grid; gap: 4px; }
</style>
