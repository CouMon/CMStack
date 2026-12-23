<script setup lang="ts">
import { useId } from 'vue'
import './layout.css'

withDefaults(
  defineProps<{
    title?: string
    description?: string
    variant?: 'default' | 'subtle'
    as?: 'section' | 'article' | 'div'
  }>(),
  { title: '', description: '', variant: 'default', as: 'section' },
)

const titleId = `cm-card-title-${useId()}`
</script>

<template>
  <component
    :is="as"
    class="cm-card"
    data-cm-component="CmCard"
    :data-variant="variant"
    :aria-labelledby="title ? titleId : undefined"
  >
    <div v-if="title || description || $slots.header" class="cm-card__header">
      <div v-if="title || description" class="cm-card__heading">
        <h2 v-if="title" :id="titleId" class="cm-card__title">{{ title }}</h2>
        <p v-if="description" class="cm-card__description">{{ description }}</p>
      </div>
      <slot name="header" />
    </div>
    <div class="cm-card__body"><slot /></div>
    <div v-if="$slots.footer" class="cm-card__footer"><slot name="footer" /></div>
  </component>
</template>
