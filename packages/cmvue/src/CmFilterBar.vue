<script setup lang="ts">
import { useAttrs } from 'vue'

defineOptions({ inheritAttrs: false })
defineProps<{ label?: string; disabled?: boolean; loading?: boolean }>()
const emit = defineEmits<{ submit: [event: SubmitEvent]; reset: [event: Event] }>()
const attrs = useAttrs()
</script>

<template>
  <form
    v-bind="attrs"
    class="cm-filter-bar"
    :aria-label="label ?? 'Filters'"
    :aria-busy="loading || undefined"
    :inert="disabled || loading ? true : undefined"
    data-cm-component="CmFilterBar"
    @submit.prevent="emit('submit', $event)"
    @reset.prevent="emit('reset', $event)"
  >
    <div class="cm-filter-bar__fields"><slot /></div>
    <div v-if="$slots.actions" class="cm-filter-bar__actions"><slot name="actions" /></div>
  </form>
</template>

<style scoped>
.cm-filter-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: end;
  gap: 0.75rem;
  min-width: 0;
}
.cm-filter-bar__fields {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 12rem), 1fr));
  align-items: end;
  gap: 0.75rem;
  flex: 1 1 24rem;
  min-width: 0;
}
.cm-filter-bar__actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem;
}
@media (max-width: 36rem) {
  .cm-filter-bar {
    align-items: stretch;
  }
  .cm-filter-bar__actions {
    width: 100%;
  }
}
</style>
