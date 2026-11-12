<!-- A page a later stage of the build fills: its name, what it will be, and which stage brings it. -->
<script>
  let { names, page } = $props();
</script>

<section class="later">
  <h2>{names[`pages.${page.key}`]}</h2>
  <p>{page.about(names)}</p>
  <p class="quiet">Arrives in stage {page.stage} of the build.</p>
</section>
