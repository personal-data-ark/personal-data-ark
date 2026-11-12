<!-- Errands: the user's own to-do list, kept in the data store on the user's own machine. Add,
     edit, tick off and untick, with due dates counted from the session's "today" (the demo's
     anchor, a pinned day) or the device's own date. -->
<script>
  import { onMount, untrack } from 'svelte';
  import { listErrands, addErrand, updateErrand } from '../lib/api.js';
  import { groupErrands, localToday } from '../lib/dates.js';
  import ErrandForm from '../components/ErrandForm.svelte';
  import ErrandRow from '../components/ErrandRow.svelte';

  let { names, today: pinned = null } = $props();

  const today = untrack(() => pinned) || localToday(); // one day for the page's life
  let errands = $state([]);
  let loading = $state(true);
  let problem = $state('');
  let editing = $state(null);
  let showDone = $state(false);

  let groups = $derived(groupErrands(errands, today));
  let sections = $derived([
    { key: 'overdue', label: 'Overdue', items: groups.overdue },
    { key: 'today', label: 'Today', items: groups.today },
    { key: 'upcoming', label: 'Coming up', items: groups.upcoming },
    { key: 'anyday', label: 'Any day', items: groups.anyday },
  ]);
  let open = $derived(groups.overdue.length + groups.today.length + groups.upcoming.length + groups.anyday.length);

  onMount(async () => {
    try {
      errands = await listErrands();
    } catch (error) {
      problem = error.message;
    } finally {
      loading = false;
    }
  });

  function replace(changed) {
    errands = errands.map((e) => (e.errand_id === changed.errand_id ? changed : e));
  }

  async function add(fields) {
    const made = await addErrand(fields);
    errands = [...errands, made];
  }

  async function save(errand, fields) {
    replace(await updateErrand(errand.errand_id, fields));
    editing = null;
  }

  async function toggle(errand) {
    problem = '';
    try {
      replace(await updateErrand(errand.errand_id, { state: errand.state === 'done' ? 'open' : 'done' }));
    } catch (error) {
      problem = error.message;
    }
  }

  async function drop(errand) {
    await save(errand, { state: 'dropped' });
  }
</script>

{#snippet row(errand)}
  {#if editing === errand.errand_id}
    <li class="errand editing">
      <ErrandForm {today} initial={errand} onsave={(fields) => save(errand, fields)}
                  oncancel={() => (editing = null)} ondrop={() => drop(errand)} />
    </li>
  {:else}
    <ErrandRow {errand} {today} ontoggle={toggle} onedit={(e) => (editing = e.errand_id)} />
  {/if}
{/snippet}

<section class="errands">
  <h2>{names['pages.errands']}</h2>
  <ErrandForm {today} onsave={add} submitLabel="Add" quick />
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}

  {#if loading}
    <p class="quiet">Loading…</p>
  {:else if open === 0 && groups.done.length === 0}
    <p class="quiet empty">Nothing on the list.</p>
  {:else}
    <p class="count" data-testid="open-count">{open} open</p>
    {#each sections as section (section.key)}
      {#if section.items.length}
        <h3 id={`errands-${section.key}`}>{section.label}</h3>
        <ul aria-labelledby={`errands-${section.key}`} data-section={section.key}>
          {#each section.items as errand (errand.errand_id)}
            {@render row(errand)}
          {/each}
        </ul>
      {/if}
    {/each}
    {#if groups.done.length}
      <button type="button" class="link" aria-expanded={showDone} onclick={() => (showDone = !showDone)}>
        Done ({groups.done.length})
      </button>
      {#if showDone}
        <ul data-section="done">
          {#each groups.done as errand (errand.errand_id)}
            {@render row(errand)}
          {/each}
        </ul>
      {/if}
    {/if}
  {/if}
</section>
