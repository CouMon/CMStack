<script setup lang="ts">
import { computed } from 'vue'

export interface CmDescriptionItem {
  key: string
  label: string
  value?: string | number | null
  span?: number
}

const props = withDefaults(
  defineProps<{
    items: CmDescriptionItem[]
    columns?: number
    bordered?: boolean
    loading?: boolean
    error?: string
    emptyText?: string
  }>(),
  { columns: 2, bordered: false, loading: false, emptyText: 'No details available.' },
)
const columnCount = computed(() =>
  Number.isFinite(props.columns) ? Math.max(1, Math.min(6, Math.floor(props.columns))) : 2,
)
function spanFor(span?: number) {
  return Number.isFinite(span) ? Math.max(1, Math.min(columnCount.value, Math.floor(span!))) : 1
}
</script>

<template>
  <div
    class="cm-descriptions"
    data-cm-component="CmDescriptions"
    aria-live="polite"
    :aria-busy="loading || undefined"
  >
    <p v-if="loading" class="cm-descriptions__state" role="status">
      <slot name="loading">Loading details…</slot>
    </p>
    <p v-else-if="error" class="cm-descriptions__state cm-descriptions__state--error" role="alert">
      {{ error }}
    </p>
    <p v-else-if="items.length === 0" class="cm-descriptions__state" role="status">
      <slot name="empty">{{ emptyText }}</slot>
    </p>
    <dl
      v-else
      class="cm-descriptions__grid"
      :class="[
        `cm-descriptions__grid--columns-${columnCount}`,
        { 'cm-descriptions__grid--bordered': bordered },
      ]"
      :style="{ '--cm-descriptions-columns': columnCount }"
    >
      <div
        v-for="item in items"
        :key="item.key"
        class="cm-descriptions__item"
        :class="`cm-descriptions__item--span-${spanFor(item.span)}`"
        :style="{ '--cm-descriptions-span': spanFor(item.span) }"
      >
        <dt class="cm-descriptions__label">
          <slot :name="`label-${item.key}`" :item="item">{{ item.label }}</slot>
        </dt>
        <dd class="cm-descriptions__value">
          <slot :name="item.key" :item="item">{{ item.value ?? '—' }}</slot>
        </dd>
      </div>
    </dl>
  </div>
</template>

<style scoped>
.cm-descriptions {
  container: cm-descriptions / inline-size;
  min-width: 0;
  color: var(--cm-text-primary, var(--cm-text, inherit));
  font-size: var(--cm-font-size-base, 0.875rem);
  line-height: 1.5;
  overflow-wrap: anywhere;
}
.cm-descriptions__grid {
  display: grid;
  grid-template-columns: repeat(var(--cm-descriptions-columns), minmax(0, 1fr));
  gap: var(--cm-section-gap, 1rem);
  margin: 0;
  min-width: 0;
}
.cm-descriptions__item {
  min-width: 0;
  grid-column: span var(--cm-descriptions-span, 1);
}
.cm-descriptions__label,
.cm-descriptions__state {
  color: var(--cm-text-secondary, var(--cm-text-muted, inherit));
}
.cm-descriptions__label {
  font-size: var(--cm-font-size-xs, 0.75rem);
  font-weight: 500;
}
.cm-descriptions__value {
  margin: var(--cm-space-1, 0.25rem) 0 0;
  font-variant-numeric: tabular-nums;
}
.cm-descriptions__grid--bordered {
  gap: 1px;
  border: 1px solid var(--cm-border, #d9e0e8);
  border-radius: var(--cm-radius-md, 0.5rem);
  background: var(--cm-border, #d9e0e8);
  overflow: clip;
}
.cm-descriptions__grid--bordered .cm-descriptions__item {
  padding: calc(var(--cm-section-gap, 1rem) * 0.65) var(--cm-section-gap, 1rem);
  background: var(--cm-surface, Canvas);
}
.cm-descriptions__state {
  margin: 0;
  padding-block: var(--cm-section-gap, 1rem);
}
.cm-descriptions__state--error {
  color: var(--cm-danger, #b42318);
}
@container cm-descriptions (max-width: 48rem) {
  .cm-descriptions__grid--columns-4,
  .cm-descriptions__grid--columns-5,
  .cm-descriptions__grid--columns-6 {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
  .cm-descriptions__grid--columns-4 .cm-descriptions__item--span-4,
  .cm-descriptions__grid--columns-5 .cm-descriptions__item--span-4,
  .cm-descriptions__grid--columns-5 .cm-descriptions__item--span-5,
  .cm-descriptions__grid--columns-6 .cm-descriptions__item--span-4,
  .cm-descriptions__grid--columns-6 .cm-descriptions__item--span-5,
  .cm-descriptions__grid--columns-6 .cm-descriptions__item--span-6 {
    grid-column: span 3;
  }
}
@container cm-descriptions (max-width: 36rem) {
  .cm-descriptions__grid--columns-3,
  .cm-descriptions__grid--columns-4,
  .cm-descriptions__grid--columns-5,
  .cm-descriptions__grid--columns-6 {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .cm-descriptions__grid--columns-3 .cm-descriptions__item--span-3,
  .cm-descriptions__grid--columns-4 .cm-descriptions__item--span-3,
  .cm-descriptions__grid--columns-4 .cm-descriptions__item--span-4,
  .cm-descriptions__grid--columns-5 .cm-descriptions__item--span-3,
  .cm-descriptions__grid--columns-5 .cm-descriptions__item--span-4,
  .cm-descriptions__grid--columns-5 .cm-descriptions__item--span-5,
  .cm-descriptions__grid--columns-6 .cm-descriptions__item--span-3,
  .cm-descriptions__grid--columns-6 .cm-descriptions__item--span-4,
  .cm-descriptions__grid--columns-6 .cm-descriptions__item--span-5,
  .cm-descriptions__grid--columns-6 .cm-descriptions__item--span-6 {
    grid-column: span 2;
  }
}
@container cm-descriptions (max-width: 24rem) {
  .cm-descriptions__grid--columns-2,
  .cm-descriptions__grid--columns-3,
  .cm-descriptions__grid--columns-4,
  .cm-descriptions__grid--columns-5,
  .cm-descriptions__grid--columns-6 {
    grid-template-columns: minmax(0, 1fr);
  }
  .cm-descriptions__grid .cm-descriptions__item {
    grid-column: auto;
  }
}
</style>
