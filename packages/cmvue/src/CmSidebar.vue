<script setup lang="ts">
import './layout.css'

withDefaults(
  defineProps<{
    label?: string
    collapsed?: boolean
  }>(),
  { label: 'Primary navigation', collapsed: false },
)
</script>

<template>
  <aside
    class="cm-sidebar"
    data-cm-component="CmSidebar"
    :aria-label="label"
    :data-collapsed="collapsed || undefined"
  >
    <div v-if="$slots.header" class="cm-sidebar__header"><slot name="header" /></div>
    <div class="cm-sidebar__body"><slot /></div>
    <div v-if="$slots.footer" class="cm-sidebar__footer"><slot name="footer" /></div>
  </aside>
</template>
