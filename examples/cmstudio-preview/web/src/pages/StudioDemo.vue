<template>
  <main class="demo-shell">
    <header class="demo-header">
      <div>
        <p class="eyebrow">CMSTACK · LOCAL EDITOR</p>
        <h1>CMStudio preview canvas</h1>
      </div>
      <CmBadge tone="success">Connected to Vue HMR</CmBadge>
    </header>

    <section class="demo-card" aria-label="Editable example content">
      <h2>Build a clear, focused workspace</h2>
      <p class="demo-copy">
        Select this page in CMStudio, make a reviewed source change, and watch
        the embedded Vue application update through Vite HMR.
      </p>

      <div class="demo-actions">
        <CmButton type="button" variant="primary">Save changes</CmButton>
        <CmButton type="button" variant="secondary">Preview details</CmButton>
      </div>
    </section>

    <section class="demo-grid" aria-label="Content cards">
      <article>
        <h3>Reviewed edits</h3>
        <p>Static text, attributes, layout, and styles are reviewed as source diffs.</p>
      </article>
      <article>
        <h3>Guarded changes</h3>
        <p>Locked source regions stay protected by the existing Change Guard.</p>
      </article>
    </section>
  </main>
</template>

<script setup>
import CmBadge from '@cmvue/ui/badge'
import CmButton from '@cmvue/ui/button'
</script>
