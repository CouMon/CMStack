<script setup lang="ts">
import './layout.css'

export interface CmNavigationItem {
  id?: string
  label: string
  href?: string
  active?: boolean
  disabled?: boolean
  external?: boolean
  badge?: string | number
}

withDefaults(
  defineProps<{
    items: CmNavigationItem[]
    label?: string
    orientation?: 'vertical' | 'horizontal'
  }>(),
  { label: 'Primary navigation', orientation: 'vertical' },
)

const emit = defineEmits<{
  select: [item: CmNavigationItem]
}>()
</script>

<template>
  <nav
    class="cm-navigation"
    data-cm-component="CmNavigation"
    :aria-label="label"
    :data-orientation="orientation"
  >
    <ul class="cm-navigation__list">
      <li v-for="(item, index) in items" :key="item.id ?? `${item.label}-${index}`">
        <a
          v-if="!item.disabled && item.href"
          class="cm-navigation__item"
          :href="item.href"
          :aria-label="item.label"
          :title="item.label"
          :aria-current="item.active ? 'page' : undefined"
          :target="item.external ? '_blank' : undefined"
          :rel="item.external ? 'noopener noreferrer' : undefined"
          @click="emit('select', item)"
        >
          <span class="cm-navigation__compact-label" aria-hidden="true">{{
            item.label.trim().slice(0, 2)
          }}</span>
          <span class="cm-navigation__label"
            ><slot name="item" :item="item">{{ item.label }}</slot></span
          >
          <span v-if="item.badge !== undefined" class="cm-navigation__badge">{{ item.badge }}</span>
        </a>
        <span
          v-else
          class="cm-navigation__item"
          :aria-label="item.label"
          :title="item.label"
          :aria-current="item.active ? 'page' : undefined"
          :aria-disabled="item.disabled || !item.href ? 'true' : undefined"
        >
          <span class="cm-navigation__compact-label" aria-hidden="true">{{
            item.label.trim().slice(0, 2)
          }}</span>
          <span class="cm-navigation__label"
            ><slot name="item" :item="item">{{ item.label }}</slot></span
          >
          <span v-if="item.badge !== undefined" class="cm-navigation__badge">{{ item.badge }}</span>
        </span>
      </li>
    </ul>
  </nav>
</template>
