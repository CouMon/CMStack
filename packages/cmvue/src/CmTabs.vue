<script setup lang="ts">
import { computed, nextTick, ref, useId, watch } from 'vue'
import './layout.css'

export interface CmTab {
  value: string
  label: string
  disabled?: boolean
}

const props = withDefaults(
  defineProps<{
    tabs: CmTab[]
    modelValue?: string
    label?: string
    activation?: 'automatic' | 'manual'
  }>(),
  { label: 'Sections', activation: 'automatic' },
)

const emit = defineEmits<{
  'update:modelValue': [value: string]
  change: [value: string]
}>()

const baseId = `cm-tabs-${useId()}`
const localValue = ref('')
const tabElements = ref<(HTMLButtonElement | undefined)[]>([])
const enabledTabs = computed(() => props.tabs.filter((tab) => !tab.disabled))
const activeValue = computed(() => {
  const selected = props.modelValue ?? localValue.value
  return enabledTabs.value.some((tab) => tab.value === selected)
    ? selected
    : (enabledTabs.value[0]?.value ?? '')
})

watch(
  enabledTabs,
  (tabs) => {
    if (!tabs.some((tab) => tab.value === activeValue.value) && tabs[0]) select(tabs[0].value)
  },
  { immediate: true },
)

function select(value: string) {
  if (!enabledTabs.value.some((tab) => tab.value === value)) return
  localValue.value = value
  emit('update:modelValue', value)
  emit('change', value)
}

function tabId(value: string) {
  return `${baseId}-tab-${encodeURIComponent(value)}`
}

function panelId(value: string) {
  return `${baseId}-panel-${encodeURIComponent(value)}`
}

async function onKeydown(event: KeyboardEvent, index: number) {
  const previousKey = event.key === 'ArrowLeft' || event.key === 'ArrowUp'
  const nextKey = event.key === 'ArrowRight' || event.key === 'ArrowDown'
  if (!previousKey && !nextKey && event.key !== 'Home' && event.key !== 'End') return
  event.preventDefault()
  const tabs = props.tabs
  let nextIndex = index
  if (event.key === 'Home') nextIndex = tabs.findIndex((tab) => !tab.disabled)
  else if (event.key === 'End') {
    for (let indexFromEnd = tabs.length - 1; indexFromEnd >= 0; indexFromEnd -= 1) {
      if (!tabs[indexFromEnd]?.disabled) {
        nextIndex = indexFromEnd
        break
      }
    }
  } else {
    for (let step = 0; step < tabs.length; step += 1) {
      nextIndex = (nextIndex + (previousKey ? -1 : 1) + tabs.length) % tabs.length
      if (!tabs[nextIndex]?.disabled) break
    }
  }
  const target = tabs[nextIndex]
  if (!target || target.disabled) return
  tabElements.value[nextIndex]?.focus()
  if (props.activation === 'automatic') {
    select(target.value)
    await nextTick()
  }
}
</script>

<template>
  <div class="cm-tabs" data-cm-component="CmTabs">
    <div class="cm-tabs__list" role="tablist" :aria-label="label">
      <button
        v-for="(tab, index) in tabs"
        :id="tabId(tab.value)"
        :key="tab.value"
        :ref="(element) => (tabElements[index] = element as HTMLButtonElement | undefined)"
        class="cm-tabs__tab"
        type="button"
        role="tab"
        :aria-selected="activeValue === tab.value"
        :aria-controls="activeValue === tab.value ? panelId(tab.value) : undefined"
        :tabindex="activeValue === tab.value ? 0 : -1"
        :disabled="tab.disabled"
        @click="select(tab.value)"
        @keydown="onKeydown($event, index)"
      >
        {{ tab.label }}
      </button>
    </div>
    <div
      v-if="activeValue"
      :id="panelId(activeValue)"
      class="cm-tabs__panel"
      role="tabpanel"
      :aria-labelledby="tabId(activeValue)"
      tabindex="0"
    >
      <slot :active-value="activeValue" />
    </div>
    <slot v-else name="empty" />
  </div>
</template>
