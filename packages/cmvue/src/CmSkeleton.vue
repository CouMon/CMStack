<script setup lang="ts">
withDefaults(
  defineProps<{
    lines?: number
    shape?: 'text' | 'circle' | 'rect'
    label?: string
    width?: string
  }>(),
  { lines: 1, shape: 'text', label: 'Loading', width: '100%' },
)
</script>

<template>
  <div
    class="cm-skeleton"
    data-cm-component="CmSkeleton"
    :data-shape="shape"
    role="status"
    :aria-label="label"
    aria-busy="true"
  >
    <span
      v-for="line in Math.max(1, lines)"
      :key="line"
      class="cm-skeleton__line"
      :style="{ width: line === lines ? width : '100%' }"
    />
  </div>
</template>
