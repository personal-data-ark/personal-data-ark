<!-- Adding or editing an errand. Adding ("quick") reads a day after the last comma of the title:
     "pick up dry cleaning, Friday" is "pick up dry cleaning", due the coming Friday. Every
     field's limits are the server's own (it checks them again). -->
<script>
  import { untrack } from 'svelte';
  import { parseQuickAdd, dueLabel } from '../lib/dates.js';

  let { today, initial = null, onsave, oncancel = null, ondrop = null, submitLabel = 'Save', quick = false } = $props();

  const id = $props.id();
  const start = untrack(() => initial); // the form starts from the errand as it was opened
  let title = $state(start?.title ?? '');
  let due = $state(start?.due_on ?? '');
  let notes = $state(start?.notes ?? '');
  let more = $state(Boolean(start));
  let busy = $state(false);
  let problem = $state('');

  let read = $derived(quick && !due ? parseQuickAdd(title, today) : { title: title.trim(), due_on: due || null });

  async function submit(event) {
    event.preventDefault();
    if (!read.title) {
      problem = 'Give it a few words first.';
      return;
    }
    busy = true;
    problem = '';
    try {
      await onsave({ title: read.title, due_on: due || read.due_on || null, notes: notes.trim() || null });
      if (!initial) {
        title = '';
        due = '';
        notes = '';
        more = false;
      }
    } catch (error) {
      problem = error.message || 'That did not work.';
    } finally {
      busy = false;
    }
  }
</script>

<form class="errand-form" class:editing={initial} onsubmit={submit} aria-label={initial ? 'Edit the errand' : 'Add an errand'}>
  <div class="line">
    <label class="sr" for={`${id}-title`}>{initial ? 'What to do' : 'New errand'}</label>
    <input id={`${id}-title`} name="title" bind:value={title} maxlength="200" autocomplete="off"
           placeholder={quick ? 'Add an errand: pick up dry cleaning, Friday' : 'What to do'} />
    <button type="submit" class="primary" disabled={busy}>{submitLabel}</button>
  </div>
  {#if quick && !due && read.due_on}
    <p class="hint" data-testid="quick-due">Due {dueLabel(read.due_on, today)}</p>
  {/if}
  {#if more}
    <div class="more">
      <label for={`${id}-due`}>Due</label>
      <input id={`${id}-due`} name="due_on" type="date" bind:value={due} min="1900-01-01" max="2200-12-31" />
      <label for={`${id}-notes`}>Notes</label>
      <textarea id={`${id}-notes`} name="notes" bind:value={notes} maxlength="2000" rows="3"></textarea>
    </div>
  {:else}
    <button type="button" class="link" onclick={() => (more = true)}>Date and notes</button>
  {/if}
  {#if problem}
    <p class="problem" role="alert">{problem}</p>
  {/if}
  {#if oncancel || ondrop}
    <div class="actions">
      {#if oncancel}<button type="button" onclick={oncancel}>Cancel</button>{/if}
      {#if ondrop}<button type="button" class="quiet" onclick={ondrop}>Remove from the list</button>{/if}
    </div>
  {/if}
</form>
