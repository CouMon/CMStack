<script setup lang="ts">
import './layout.css'

withDefaults(
  defineProps<{
    title?: string
    label?: string
  }>(),
  { title: '', label: 'Application toolbar' },
)
</script>

<template>
  <div class="cm-topbar" data-cm-component="CmTopbar" role="group" :aria-label="label">
    <div class="cm-topbar__identity">
      <slot name="brand">{{ title }}</slot>
    </div>
    <div class="cm-topbar__content"><slot /></div>
    <div v-if="$slots.actions" class="cm-topbar__actions"><slot name="actions" /></div>
  </div>
</template>
