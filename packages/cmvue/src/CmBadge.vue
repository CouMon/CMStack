<script setup lang="ts">
withDefaults(
  defineProps<{
    tone?: 'neutral' | 'accent' | 'success' | 'warning' | 'danger'
  }>(),
  { tone: 'neutral' },
)
</script>

<template>
  <span class="cm-badge" :data-tone="tone" data-cm-component="CmBadge"><slot /></span>
</template>

<style>
.cm-badge {
  display: inline-flex;
  align-items: center;
  min-block-size: 1.5rem;
  padding-inline: 0.5rem;
  border: 1px solid var(--cm-border);
  border-radius: 999px;
  background: var(--cm-surface);
  color: var(--cm-text);
  font-size: 0.8125em;
  line-height: 1.25;
}
.cm-badge[data-tone='accent'] {
  border-color: var(--cm-accent);
  color: var(--cm-accent);
}
.cm-badge[data-tone='success'] {
  border-color: var(--cm-success, var(--cm-border));
  color: var(--cm-success, var(--cm-text));
}
.cm-badge[data-tone='warning'] {
  border-color: var(--cm-warning, var(--cm-border));
  color: var(--cm-warning, var(--cm-text));
}
.cm-badge[data-tone='danger'] {
  border-color: var(--cm-danger);
  color: var(--cm-danger);
}
</style>
