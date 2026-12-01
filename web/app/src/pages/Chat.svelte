<!-- Chat: the user talks with the assistant, on the user's own computer (stage G). Each turn goes
     to the page's server, then the gateway, which holds the assistant: it reads the user's records
     through the gateway alone and answers whole (a local model can take a minute). Its words are
     shown as text, never as markup: its bold, italics and lists are read by lib/markdown.js into
     plain data and rendered as text (ChatText.svelte, DR-324); the user's own words are shown as typed. An errand it proposes is shown here for the user to add or
     not: it never adds one itself, and the page's own errand rules check it when added. Under each reply,
     the gateway's figures (code's counts of every read the reply drew on) and its mark of a number no read
     gave (gold first, GF9 and GF10), as text. -->
<script>
  import { api, addErrand } from '../lib/api.js';
  import { dueLabel, localToday } from '../lib/dates.js';
  import ChatText from '../components/ChatText.svelte';

  let { names, today: pinned = null } = $props();

  const MOST_TURNS = 20;
  const MOST_TEXT = 2000;
  let turns = $state([]);
  let draft = $state('');
  let busy = $state(false);
  let problem = $state('');

  async function send(event) {
    event?.preventDefault();
    const text = draft.trim();
    if (!text || busy) return;
    if (text.length > MOST_TEXT) {
      problem = `A message is at most ${MOST_TEXT} characters.`;
      return;
    }
    problem = '';
    draft = '';
    turns = [...turns, { role: 'user', text }];
    busy = true;
    try {
      const messages = turns.slice(-MOST_TURNS).map(({ role, text: words }) => ({ role, text: words }));
      while (messages.length && messages[0].role !== 'user') messages.shift();
      const answer = await api('POST', '/api/chat', { messages });
      const proposals = (answer.proposals || []).map((p) => ({ ...p, state: 'shown' }));
      const cardsRaised = (answer.actions || []).filter((c) => /^c-[A-Za-z0-9_-]{16,40}$/.test(c));
      const figures = (Array.isArray(answer.figures) ? answer.figures : [])
        .filter((f) => f && typeof f.title === 'string' && Array.isArray(f.lines))
        .map((f) => ({ title: f.title, person: f.person === true, lines: f.lines.filter((l) => typeof l === 'string') }));
      const marked = typeof answer.marked === 'string' ? answer.marked : '';
      turns = [...turns, { role: 'assistant', text: answer.text, proposals, cards: cardsRaised, figures, marked }];
    } catch (error) {
      problem = error.message;
      turns = turns.slice(0, -1);
      draft = text;
    } finally {
      busy = false;
    }
  }

  async function add(turn, proposal) {
    problem = '';
    try {
      await addErrand({ title: proposal.title, ...(proposal.due ? { due_on: proposal.due } : {}) });
      proposal.state = 'added';
    } catch (error) {
      problem = error.message;
    }
    turns = [...turns];
  }

  function dismiss(proposal) {
    proposal.state = 'dismissed';
    turns = [...turns];
  }

  function keydown(event) {
    if (event.key === 'Enter' && !event.shiftKey) send(event);
  }
</script>

<section class="chat">
  <h2>{names['pages.chat']}</h2>
  <ol class="turns" aria-live="polite">
    <li class="turn assistant greeting"><span class="who">{names['assistant.name']}</span><p>{names['assistant.greeting']}</p></li>
    {#each turns as turn, i (i)}
      <li class="turn {turn.role}" data-turn={i}>
        <span class="who">{turn.role === 'user' ? 'You' : names['assistant.name']}</span>
        {#if turn.role === 'assistant'}<ChatText text={turn.text} />{:else}<p class="said">{turn.text}</p>{/if}
        {#if turn.marked}<p class="marked" data-marked>{turn.marked}</p>{/if}
        {#if turn.role === 'assistant' && turn.figures}
          <div class="figures" data-figures={turn.figures.length}>
            <p class="small quiet">Figures from the records, worked out by code:</p>
            {#each turn.figures as figure, k (k)}
              <p class="small"><span class="figure-title">{figure.title}{figure.person ? ", one person's records" : ''}:</span>
                {figure.lines.join(' ')}</p>
            {:else}
              <p class="small quiet">No records were read for this reply.</p>
            {/each}
          </div>
        {/if}
        {#each turn.cards || [] as card (card)}
          <p class="proposal action" data-action-card={card}>
            {names['assistant.name']} proposes an action: <a href="#/approvals/{card}">see its card on {names['pages.approvals']}</a>
            and approve it there or not. Nothing is done until you do.
          </p>
        {/each}
        {#each turn.proposals || [] as proposal, j (j)}
          <div class="proposal" data-proposal={proposal.state}>
            <p>
              {names['assistant.name']} proposes an errand: <q class="quoted">{proposal.title}</q>{#if proposal.due}, due {dueLabel(proposal.due, pinned || localToday())}{/if}.
            </p>
            {#if proposal.state === 'shown'}
              <button class="primary" onclick={() => add(turn, proposal)}>Add to {names['pages.errands']}</button>
              <button class="quiet" onclick={() => dismiss(proposal)}>Not now</button>
            {:else if proposal.state === 'added'}
              <p class="quiet">Added.</p>
            {:else}
              <p class="quiet">Not added.</p>
            {/if}
          </div>
        {/each}
      </li>
    {/each}
    {#if busy}<li class="turn assistant quiet" data-busy>{names['assistant.name']} is reading and writing; a local model can take a minute…</li>{/if}
  </ol>
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  <form class="say" onsubmit={send}>
    <label for="chat-draft" class="quiet small">Your message</label>
    <textarea id="chat-draft" rows="2" maxlength={MOST_TEXT} bind:value={draft} onkeydown={keydown}
              placeholder="Pick up dry cleaning, Friday"></textarea>
    <button class="primary" type="submit" disabled={busy || !draft.trim()}>Send</button>
  </form>
</section>

<style>
  .turns { list-style: none; padding: 0; margin: 0 0 12px; display: flex; flex-direction: column; gap: 10px; }
  .turn { background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius); padding: 8px 12px; }
  .turn.user { align-self: flex-end; max-width: 85%; }
  .turn.assistant { align-self: flex-start; max-width: 95%; }
  .who { font-size: 0.75rem; color: var(--muted); }
  .said, .turn p { margin: 4px 0; white-space: pre-wrap; overflow-wrap: anywhere; }
  .proposal { border-top: 1px dashed var(--line); margin-top: 8px; padding-top: 6px; }
  .figures { border-top: 1px dashed var(--line); margin-top: 8px; padding-top: 4px; }
  .figure-title { font-weight: 600; }
  .marked { font-weight: 600; }
  .proposal button { margin-right: 8px; }
  .say { display: flex; flex-direction: column; gap: 6px; }
</style>
