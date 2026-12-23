<script setup lang="ts">
import { computed } from 'vue'

const props = withDefaults(defineProps<{
  title?: string
  description?: string
  icon?: string
  headingLevel?: 2 | 3 | 4 | 5 | 6
}>(), {
  title: 'Nothing here yet',
  description: '',
  icon: '○',
  headingLevel: 2,
})

const headingTag = computed(() =>
  [2, 3, 4, 5, 6].includes(props.headingLevel) ? `h${props.headingLevel}` : 'h2',
)
</script>

<template>
  <section
    class="cm-empty"
    data-cm-component="CmEmpty"
    aria-live="polite"
  >
    <span class="cm-empty__icon" aria-hidden="true">{{ props.icon }}</span>
    <component :is="headingTag">{{ props.title }}</component>
    <p v-if="props.description">{{ props.description }}</p>
    <div v-if="$slots.default" class="cm-empty__actions"><slot /></div>
  </section>
</template>
