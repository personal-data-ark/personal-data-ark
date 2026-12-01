<!-- The assistant's words, its small Markdown read by lib/markdown.js into plain data and rendered here as Svelte
     text alone (DR-324): every run is `{run.text}`, so a reply's characters are never markup. No {@html}. -->
<script>
  import { blocks } from '../lib/markdown.js';

  let { text } = $props();
  const shown = $derived(blocks(text));
</script>

{#snippet runs(parts)}{#each parts as run, r (r)}{#if run.bold && run.italic}<strong><em>{run.text}</em></strong>{:else if run.bold}<strong>{run.text}</strong>{:else if run.italic}<em>{run.text}</em>{:else}{run.text}{/if}{/each}{/snippet}

<div class="said" data-said-markdown>
  {#each shown as block, b (b)}
    {#if block.kind === 'ul'}
      <ul>{#each block.items as item, i (i)}<li>{@render runs(item)}</li>{/each}</ul>
    {:else if block.kind === 'ol'}
      <ol start={block.start}>{#each block.items as item, i (i)}<li>{@render runs(item)}</li>{/each}</ol>
    {:else}
      <p>{#each block.lines as line, l (l)}{#if l > 0}<br>{/if}{@render runs(line)}{/each}</p>
    {/if}
  {/each}
</div>

<style>
  .said p { margin: 4px 0; white-space: normal; overflow-wrap: anywhere; }
  .said ul, .said ol { margin: 4px 0; padding-left: 1.4em; overflow-wrap: anywhere; }
</style>
