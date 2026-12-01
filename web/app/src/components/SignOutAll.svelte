<!-- "Sign every outside client out", with its own confirmation on the page (DR-322). On the demo's first install
     the button sat beside the outside access switch and was pressed by mistake: every AI's sign-in ended, and
     each had to sign in again with a new pairing code. The first press only asks; the second, on "Yes, sign
     them all out", does it. The question is asked on the page itself, never with the browser's confirm(). -->
<script>
  let { onconfirm, lead = '' } = $props();

  let asking = $state(false);
  let busy = $state(false);

  async function yes() {
    busy = true;
    try {
      await onconfirm?.();
    } finally {
      busy = false;
      asking = false;
    }
  }
</script>

<div class="sign-out-all" data-sign-out-all>
  {#if !asking}
    <p>{lead}<button type="button" class="danger" onclick={() => (asking = true)} data-sign-out>Sign every outside
      client out</button></p>
  {:else}
    <div class="confirm" role="alertdialog" aria-label="Sign every outside client out?" data-sign-out-ask>
      <p>Sign every outside client out? Each AI signed in now loses its access at once, and must sign in again with a
        new pairing code and your Allow on Approvals.</p>
      <div class="steps-foot">
        <button type="button" class="danger" disabled={busy} onclick={yes} data-sign-out-yes>Yes, sign them all
          out</button>
        <button type="button" disabled={busy} onclick={() => (asking = false)} data-sign-out-keep>Keep them signed
          in</button>
      </div>
    </div>
  {/if}
</div>

<style>
  .sign-out-all { margin-top: 14px; padding-top: 10px; border-top: 1px solid var(--line); }
  .danger { color: var(--late); border-color: var(--late); }
  .confirm { display: grid; gap: 6px; }
  .steps-foot { display: flex; gap: 8px; flex-wrap: wrap; }
</style>
