<!-- The docking picture at the head of each step of "Connect your actual AI" (Part J2, DR-57): the Ark's
     port end on, seen from behind, and the AI's port coming in. Drawn here in plain SVG from
     lib/dock.js; positions and locks play to the step's moment and hold, and the ports never stop
     turning (out of step until the spins are matched, together after). With reduced motion asked
     for, the held frame is shown still. The loop stops while the tab is hidden and when the guide
     closes (Part J2's review, 8). Attributes alone (no style attribute), for the page's
     Content-Security-Policy. -->
<script>
  import { onDestroy, onMount, untrack } from 'svelte';
  import { between, CENTRE, describe, geometry, LATCHES, moment, PLAY_S, RADIUS, SIZE, stillSpin, TEETH, turn }
    from '../lib/dock.js';

  let { step = 0, phase = 'held', ai = 'The AI' } = $props();

  const still = (() => {
    try {
      return Boolean(window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches);
    } catch {
      return false;
    }
  })();

  let target = $derived(moment(step, phase));
  const first = () => moment(step, phase);      // the picture opens at its step's moment
  let from = first();
  let shown = $state(first());
  let spin = $state(stillSpin(first().matched));
  let began = 0;
  let last = 0;
  let frame = null;
  let aimed = null;

  const now = () => (typeof performance !== 'undefined' ? performance.now() : Date.now());

  function tick() {
    const t = now();
    const dt = last ? Math.min(0.1, (t - last) / 1000) : 0;
    last = t;
    const u = Math.min(1, (t - began) / (PLAY_S * 1000));
    shown = between(from, target, u);
    spin = turn(spin, dt, shown.matched);
    frame = requestAnimationFrame(tick);
  }

  $effect(() => {
    const goal = target;
    const key = JSON.stringify(goal);
    if (key === aimed) return;
    aimed = key;
    if (still || typeof requestAnimationFrame !== 'function') {
      shown = goal;
      spin = stillSpin(goal.matched);
      return;
    }
    from = untrack(() => ({ ...shown }));
    began = now();
    if (frame === null && document.visibilityState !== 'hidden') frame = requestAnimationFrame(tick);
  });

  function halt() {
    if (frame !== null && typeof cancelAnimationFrame === 'function') cancelAnimationFrame(frame);
    frame = null;
    last = 0;
  }

  // Page Visibility: no frames while the tab is hidden; the picture picks up where it was when shown.
  function shownAgain() {
    if (document.visibilityState === 'hidden') halt();
    else if (!still && frame === null && typeof requestAnimationFrame === 'function') frame = requestAnimationFrame(tick);
  }

  onMount(() => {
    document.addEventListener('visibilitychange', shownAgain);
    return () => document.removeEventListener('visibilitychange', shownAgain);
  });

  onDestroy(halt);

  let g = $derived(geometry(shown, spin));
  let words = $derived(describe(target, ai));
  const teeth = Array.from({ length: TEETH }, (_, k) => k * (360 / TEETH));
  const latches = Array.from({ length: LATCHES }, (_, k) => 45 + k * (360 / LATCHES));
  const spokes = [30, 150, 270];
</script>

<div class="dock" data-dock data-step={step} data-phase={phase} data-matched={target.matched}
        data-lock={target.lock} data-still={still}>
  <svg viewBox="0 0 {SIZE} {SIZE}" role="img" aria-label={words} data-words={words} focusable="false">
    <g class="visitor" transform="translate({g.far.cx.toFixed(1)} {g.far.cy.toFixed(1)}) scale({g.far.scale.toFixed(3)}) rotate({g.far.angle.toFixed(1)})">
      <circle class="ring" r={RADIUS} />
      {#each spokes as a (a)}
        <line class="spoke" x1="0" y1="0" x2={(RADIUS - 10) * Math.cos((a * Math.PI) / 180)}
              y2={(RADIUS - 10) * Math.sin((a * Math.PI) / 180)} />
      {/each}
      {#each teeth as a, k (a)}
        <rect class={k === 0 ? 'tooth marked' : 'tooth'} x={RADIUS - 8} y="-11" width="18" height="22" rx="3"
              transform="rotate({a})" />
      {/each}
      <circle class="hub" r="16" />
    </g>
    <g class="home" transform="translate({CENTRE} {CENTRE}) rotate({g.near.angle.toFixed(1)})">
      <circle class="ring" r={RADIUS} />
      {#each teeth as a, k (a)}
        <rect class={k === 0 ? 'tooth marked' : 'tooth'} x={RADIUS - 8} y="-11" width="18" height="22" rx="3"
              transform="rotate({a})" />
        <rect class="grip" x={RADIUS - 4} y="11" width="10" height={g.grip.toFixed(1)} rx="2" transform="rotate({a})" />
      {/each}
      <circle class="hub" r="22" />
      {#each latches as a (a)}
        <rect class="latch" x={g.latch.at.toFixed(1)} y="-4" width="10" height="8" rx="2" opacity={g.latch.shown.toFixed(2)}
              transform="rotate({a})" />
      {/each}
    </g>
  </svg>
</div>

<style>
  .dock { margin: 0; display: grid; justify-items: center; }
  svg { width: min(100%, 240px); height: auto; display: block; }
  .ring { fill: none; stroke-width: 3; }
  .home .ring, .home .tooth { stroke: var(--accent); }
  .home .tooth { fill: none; stroke-width: 2; }
  .home .tooth.marked { fill: var(--accent); fill-opacity: 0.35; }
  .home .hub { fill: none; stroke: var(--accent); stroke-width: 2; }
  .visitor .ring, .visitor .spoke, .visitor .tooth, .visitor .hub { stroke: var(--visitor); }
  .visitor .spoke { stroke-width: 3; }
  .visitor .tooth, .visitor .hub { fill: var(--visitor-soft); stroke-width: 2; }
  .visitor .tooth.marked { fill: var(--visitor); }
  .latch, .grip { fill: var(--lock); }
</style>
