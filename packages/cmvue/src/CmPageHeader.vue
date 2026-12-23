<script setup lang="ts">
import { useId } from 'vue'
import './layout.css'

withDefaults(
  defineProps<{
    title: string
    description?: string
    eyebrow?: string
  }>(),
  { description: '', eyebrow: '' },
)

const titleId = `cm-page-title-${useId()}`
</script>

<template>
  <header class="cm-page-header" data-cm-component="CmPageHeader" :aria-labelledby="titleId">
    <div class="cm-page-header__copy">
      <p v-if="eyebrow" class="cm-page-header__eyebrow">{{ eyebrow }}</p>
      <h1 :id="titleId" class="cm-page-header__title">{{ title }}</h1>
      <p v-if="description" class="cm-page-header__description">{{ description }}</p>
      <div v-if="$slots.meta" class="cm-page-header__meta"><slot name="meta" /></div>
    </div>
    <div v-if="$slots.actions" class="cm-page-header__actions"><slot name="actions" /></div>
  </header>
</template>

<style scoped>
.cm-page-header {
  align-items: flex-start;
  flex-wrap: wrap;
  gap: var(--cm-space-3, 0.75rem);
  overflow-wrap: anywhere;
}
.cm-page-header__copy,
.cm-page-header__actions {
  max-inline-size: 100%;
  min-inline-size: 0;
}
.cm-page-header__copy {
  flex: 0 1 auto;
}
@media (min-width: 48.001rem) {
  .cm-page-header__copy {
    flex: 1 1 30rem;
  }
}
.cm-page-header__actions {
  flex: 0 1 auto;
}
.cm-page-header__title {
  font-size: var(--cm-font-size-xl, 1.375rem);
  font-weight: 700;
  line-height: 1.25;
  letter-spacing: -0.02em;
}
:global([data-cm-theme='studio']) .cm-page-header__title {
  font-size: var(--cm-font-size-2xl, 1.75rem);
  letter-spacing: -0.01em;
}
.cm-page-header__description,
.cm-page-header__meta,
.cm-page-header__eyebrow {
  font-size: var(--cm-font-size-sm, 0.8125rem);
  line-height: 1.5;
}
.cm-page-header__description,
.cm-page-header__meta {
  margin-block-start: var(--cm-space-1, 0.25rem);
  max-inline-size: 75ch;
}
.cm-page-header__meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--cm-space-2, 0.5rem);
}
</style>
