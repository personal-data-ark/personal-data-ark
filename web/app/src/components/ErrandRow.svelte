<!-- One errand: tick it off (or back on), see when it is due, open it to edit. Its words are the
     user's own and are shown as text, never as markup. -->
<script>
  import { dueLabel } from '../lib/dates.js';

  let { errand, today, ontoggle, onedit } = $props();
  let done = $derived(errand.state === 'done');
  let late = $derived(!done && errand.due_on && errand.due_on < today);
</script>

<li class="errand" class:done>
  <input type="checkbox" checked={done} onchange={() => ontoggle(errand)}
         aria-label={done ? `Not done yet: ${errand.title}` : `Done: ${errand.title}`} />
  <button type="button" class="body" onclick={() => onedit(errand)} aria-label={`Edit: ${errand.title}`}>
    <span class="title">{errand.title}</span>
    {#if errand.due_on}
      <span class="due" class:late>{dueLabel(errand.due_on, today)}</span>
    {/if}
    {#if errand.notes}
      <span class="notes">{errand.notes}</span>
    {/if}
  </button>
</li>
