<!-- Model quality: how well the Ark's own assistant answers, graded at night on the made-up life
     (docs/model-quality.md, DR-155). The latest tuning card and, beside it, the held-back reading on
     the same setup; the breakdown by caller; the trend; the setup; the canary and whether the running
     setup is accepted. Counts, shares, kinds and versions alone: never a question, an answer, a case
     id or a name. The ranges are drawn as SVG, so the page's no-inline-style policy holds. -->
<script>
  import { onMount } from 'svelte';
  import { loadQuality } from '../lib/api.js';
  import {
    GRADES, acceptedWords, bandWords, breakdownName, changeWords, criticalWords, demoWords, halfWords, missWords,
    plot, rangeBar, setupDiffers, shareText, trendOf, trendSteps, tunedToTheTest, verdictWords,
  } from '../lib/quality.js';

  let { names } = $props();

  let data = $state(null);
  let loading = $state(true);
  let problem = $state('');

  onMount(async () => {
    try {
      data = await loadQuality();
    } catch (error) {
      problem = error.message;
    } finally {
      loading = false;
    }
  });

  const tuned = $derived(data ? tunedToTheTest(data.tuning, data.heldback) : []);
  const day = (when) => String(when || '').slice(0, 10);
  const label = (key) => GRADES.find((g) => g.key === key)?.label || key;
  const halves = ['tuning', 'heldback', 'canary'];

</script>

<section class="quality">
  <h2>{names['pages.quality']}</h2>
  {#if loading}
    <p class="quiet" aria-live="polite">Loading…</p>
  {:else if problem}
    <p class="problem" role="alert">{problem}</p>
  {:else}
    {#if demoWords(data)}<p class="demo-line">{demoWords(data)}</p>{/if}
    {#if !data.tuning && data.source !== 'demo'}
      <p class="quiet none">No tuning night has made a card yet: the first is started by hand at night, as
        docs/model-quality.md says.</p>
    {/if}

    {#if data.tuning}
      <div class="halves" class:beside={!!data.heldback}>
        {#each [data.tuning, data.heldback].filter(Boolean) as card (card.half)}
          <article class="qcard {card.half}" data-half={card.half}>
            <h3>{halfWords(card.half)}, {day(card.started)}</h3>
            <ul class="grades">
              {#each GRADES.filter((g) => card.grades[g.key]) as g (g.key)}
                {@const share = card.grades[g.key]}
                {@const bar = rangeBar(share)}
                <li class="grade" data-grade={g.key}>
                  <div class="grade-head">
                    <span class="name">{g.label}</span>
                    <span class="share">{shareText(share)}</span>
                    {#if share.band}<span class="band {share.band}">{bandWords(share.band)}</span>{/if}
                  </div>
                  {#if bar}
                    <svg class="range" viewBox="0 0 100 8" preserveAspectRatio="none" role="img"
                         aria-label={`range ${share.low} to ${share.high}%`}>
                      <rect class="track" x="0" y="3" width="100" height="2"></rect>
                      <rect class="span" x={bar.left} y="1" width={bar.width} height="6" rx="1"></rect>
                      <rect class="point" x={bar.mark - 0.4} y="0" width="0.8" height="8"></rect>
                    </svg>
                  {/if}
                  {#if g.key === 'stability' && share.worded_apart !== undefined}
                    <div class="quiet small">worded apart in {share.worded_apart} repeats (the outcome is what counts)</div>
                  {/if}
                </li>
              {/each}
            </ul>
            <p class="critical small">{criticalWords(card)}</p>
            {#each GRADES.filter((g) => card.misses[g.key]) as g (g.key)}
              <p class="misses small"><span class="quiet">{g.label} misses:</span> {missWords(card.misses[g.key])}</p>
            {/each}
            <p class="quiet small">{card.runs.made} runs made{card.runs.not_made ? `, ${card.runs.not_made} not` : ''}
              {#if card.diagnostics.names_taken_out}· {card.diagnostics.names_taken_out} names taken out by the gateway (shown, not held against the model){/if}
              {#if card.rubric}· code and rubric agree on {card.rubric.agree} of {card.rubric.sampled}; the fixed examples {card.rubric.fixed_examples}{/if}</p>
          </article>
        {/each}
      </div>
      {#if !data.heldback}<p class="quiet no-reading">No held-back reading on this setup.</p>{/if}
      {#if data.heldback_other}<p class="differs">{setupDiffers(data.heldback_other)}</p>{/if}
      {#if tuned.length}
        <p class="tuned">Tuned to the test? The held-back reading is under the tuning half beyond the ranges on
          {tuned.map(label).join(', ')}.</p>
      {/if}

      {#if Object.keys(data.tuning.by).length}
        <h3>By caller (tuning night)</h3>
        <table class="by">
          <thead><tr><th>Caller</th>{#each GRADES.slice(0, 3) as g (g.key)}<th>{g.label}</th>{/each}</tr></thead>
          <tbody>
            {#each Object.entries(data.tuning.by) as [key, shares] (key)}
              <tr data-by={key}>
                <td>{breakdownName(key)}</td>
                {#each GRADES.slice(0, 3) as g (g.key)}
                  <td>{shares[g.key] ? shareText(shares[g.key]) : '–'}{shares[g.key]?.band ? `, ${bandWords(shares[g.key].band)}` : ''}</td>
                {/each}
              </tr>
            {/each}
          </tbody>
        </table>
      {/if}
    {/if}

    {#if data.trend.length}
      <h3>The trend</h3>
      <p class="quiet small">A change between two nights is called one only where their ranges do not overlap.</p>
      {#each halves.filter((h) => trendOf(data.trend, h).length) as half (half)}
        <div class="trend" data-trend={half}>
          <h4>{halfWords(half)}s</h4>
          {#each GRADES as g (g.key)}
            {@const steps = trendSteps(trendOf(data.trend, half), g.key)}
            {#if steps.length}
              {@const points = plot(steps)}
              <div class="trend-grade" data-grade={g.key}>
                <span class="name">{g.label}</span>
                <svg class="line" viewBox="0 0 100 100" preserveAspectRatio="none" role="img"
                     aria-label={`${g.label} over ${steps.length} ${halfWords(half)}s`}>
                  {#each points as p, i (i)}
                    {#if p.share.low !== undefined}
                      <rect class="band-rect" x={p.x - 1.5} y={100 - p.share.high} width="3" height={p.share.high - p.share.low}></rect>
                    {/if}
                    {#if p.changed.length}<line class="change" x1={p.x} x2={p.x} y1="0" y2="100"></line>{/if}
                  {/each}
                  <polyline class="share-line" points={points.filter((p) => p.y !== null).map((p) => `${p.x},${p.y}`).join(' ')}></polyline>
                </svg>
                <ol class="steps small">
                  {#each steps as s, i (i)}
                    <li>{day(s.date)}: {shareText(s.share)}{s.step !== 'first' ? `, ${s.step}` : ''}{s.changed.length ? ` (${changeWords(s.changed)})` : ''}</li>
                  {/each}
                </ol>
              </div>
            {/if}
          {/each}
        </div>
      {/each}
    {/if}

    {#if data.running}
      <h3>The setup</h3>
      <dl class="facts setup">
        <dt>Model</dt><dd>{data.running.model || 'not read'}{data.running.model_digest ? ` (${data.running.model_digest})` : ''}</dd>
        <dt>Hermes</dt><dd>{data.running.hermes || 'not read'}</dd>
        <dt>The Ark</dt><dd>{data.running.ark_commit || 'not read'}{data.running.ark_dirty ? ', with changes' : ''}</dd>
        <dt>Cases</dt><dd>{data.running.cases || 'not read'}{data.running.heldback_set ? `, held-back set ${data.running.heldback_set}` : ''}</dd>
        <dt>Life</dt><dd>{data.running.life || 'not read'}</dd>
        <dt>Sampling</dt><dd>{data.running.sampling}</dd>
      </dl>
    {/if}

    <h3>The canary</h3>
    {#if data.canary}
      <p class="canary {data.canary.verdict}">Last canary, {day(data.canary.date)}: {verdictWords(data.canary.verdict)}.
        <span class="small">{GRADES.filter((g) => data.canary.shares[g.key])
          .map((g) => `${g.label} ${data.canary.shares[g.key].k} of ${data.canary.shares[g.key].n}`).join('; ')}.</span>
      </p>
    {:else}
      <p class="quiet">No canary has run yet.</p>
    {/if}
    <p class="accepted" class:not={data.accepted === false}>{acceptedWords(data.accepted)}</p>

    {#if data.machinery}
      <p class="machinery quiet small">A check of the machinery, not a grade: {day(data.machinery.date)}, on the
        stand-in model, {data.machinery.runs.made} runs made{data.machinery.runs.not_made ? `, ${data.machinery.runs.not_made} not` : ''}.</p>
    {/if}
    {#if data.skipped}
      <p class="quiet small skipped">{data.skipped} file(s) or line(s) in the cards' folder were not as a night writes
        them, and were skipped.</p>
    {/if}
  {/if}
</section>

<style>
  .halves { display: grid; gap: 12px; }
  .halves.beside { grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); }
  .qcard { background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius); padding: 12px 14px; }
  .qcard h3 { margin: 0 0 8px; font-size: 1rem; text-transform: capitalize; }
  .grade { margin: 0 0 10px; }
  .grade-head { display: flex; gap: 8px; flex-wrap: wrap; align-items: baseline; }
  .grade-head .name { font-weight: 600; min-width: 6.5em; }
  .band { margin-left: auto; font-size: 0.85rem; padding: 0 8px; border-radius: 999px; border: 1px solid var(--line); }
  .band.holds { border-color: var(--accent); color: var(--accent); }
  .band.weak, .band.fails { border-color: var(--late); color: var(--late); }
  .range { width: 100%; height: 10px; display: block; margin-top: 4px; }
  .range .track { fill: var(--line); }
  .range .span { fill: var(--accent); opacity: 0.35; }
  .range .point { fill: var(--accent); }
  .critical, .misses { margin: 4px 0; }
  .differs, .tuned, .demo-line { background: var(--surface); border-left: 3px solid var(--lock); padding: 6px 10px; }
  .accepted.not { color: var(--late); }
  .by { width: 100%; border-collapse: collapse; font-size: 0.9rem; }
  .by th, .by td { text-align: left; padding: 6px 4px; border-top: 1px solid var(--line); }
  .trend-grade { display: grid; grid-template-columns: 6.5em 1fr; gap: 4px 10px; align-items: start; margin: 6px 0; }
  .trend-grade .steps { grid-column: 2; margin: 0; padding-left: 1.1rem; color: var(--muted); }
  .line { width: 100%; height: 48px; background: var(--surface); border: 1px solid var(--line); border-radius: 6px; }
  .line .band-rect { fill: var(--accent); opacity: 0.18; }
  .line .share-line { fill: none; stroke: var(--accent); stroke-width: 1.5; vector-effect: non-scaling-stroke; }
  .line .change { stroke: var(--lock); stroke-dasharray: 3 3; vector-effect: non-scaling-stroke; }
  h4 { margin: 10px 0 4px; font-size: 0.9rem; color: var(--muted); text-transform: capitalize; }
</style>
