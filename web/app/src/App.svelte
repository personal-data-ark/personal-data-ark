<!-- The page's shell: who is signed in, the display names, the navigation, and the page shown.
     Every word that names something (the app, the pages, the domains, the assistant) comes
     from the server's session, which takes it from the names file; none is written here. -->
<script>
  import { onMount } from 'svelte';
  import ArkMark from './components/ArkMark.svelte';
  import { loadSession } from './lib/api.js';
  import { PAGES, pageFor } from './lib/pages.js';

  let status = $state('loading'); // loading | ready | refused | failed
  let session = $state(null);
  let current = $state(pageFor(typeof location === 'undefined' ? '' : location.hash));

  $effect(() => {
    const follow = () => (current = pageFor(location.hash));
    window.addEventListener('hashchange', follow);
    return () => window.removeEventListener('hashchange', follow);
  });

  onMount(async () => {
    try {
      session = await loadSession();
      document.title = session.names['app.title'];
      status = 'ready';
    } catch (error) {
      status = error.status === 401 || error.status === 403 ? 'refused' : 'failed';
    }
  });
</script>

{#if status === 'ready'}
  {@const Page = current.component}
  <div class="shell">
    <header class="top">
      <ArkMark />
      <h1>{session.names['app.title']}</h1>
      {#if session.mode === 'demo'}
        <span class="badge" title="The demo: everything here is made up">made-up life</span>
      {/if}
    </header>
    <nav class="tabs" aria-label="Pages">
      {#each PAGES as page (page.key)}
        <a href={`#/${page.key}`} class:active={page.key === current.key}
           aria-current={page.key === current.key ? 'page' : undefined}>{session.names[`pages.${page.key}`]}</a>
      {/each}
    </nav>
    <main>
      {#key current.key}
        <Page names={session.names} today={session.today} page={current} />
      {/key}
    </main>
  </div>
{:else if status === 'refused'}
  <main class="notice">
    <h1>Not for you</h1>
    <p>This page admits its owner alone: open it from your own phone or computer, signed in to your tailnet.</p>
  </main>
{:else if status === 'failed'}
  <main class="notice">
    <h1>Not reachable</h1>
    <p>The page cannot reach its server just now. Try again in a moment.</p>
  </main>
{:else}
  <p class="loading" aria-live="polite">Loading…</p>
{/if}
