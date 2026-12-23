<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, useId, useSlots, watch } from 'vue'
import './layout.css'

const props = withDefaults(
  defineProps<{
    layout?: 'sidebar' | 'topbar' | 'rail' | 'workspace' | 'focus'
    sidebarLabel?: string
    mainLabel?: string
  }>(),
  { sidebarLabel: 'Primary navigation', mainLabel: 'Main content' },
)

const slots = useSlots()
const sidebarOpen = ref(false)
const menuButton = ref<HTMLButtonElement>()
const sidebar = ref<HTMLElement>()
const sidebarId = `cm-shell-sidebar-${useId()}`
const mainId = `cm-app-shell-main-${useId()}`
const mobileQuery = typeof window !== 'undefined' ? window.matchMedia('(max-width: 48rem)') : null
let pendingSidebarFocus: number | undefined
let sidebarFocusGeneration = 0

function invalidateSidebarFocus() {
  sidebarFocusGeneration += 1
  if (pendingSidebarFocus !== undefined) {
    window.clearTimeout(pendingSidebarFocus)
    pendingSidebarFocus = undefined
  }
  return sidebarFocusGeneration
}

function closeSidebar(restoreFocus = true) {
  const focusGeneration = invalidateSidebarFocus()
  if (!sidebarOpen.value) return
  sidebarOpen.value = false
  if (restoreFocus) {
    nextTick(() => {
      if (!sidebarOpen.value && focusGeneration === sidebarFocusGeneration)
        menuButton.value?.focus()
    })
  }
}

function onKeydown(event: KeyboardEvent) {
  if (!sidebarOpen.value || event.defaultPrevented || document.querySelector('dialog[open]')) return
  if (event.key === 'Escape') {
    event.preventDefault()
    closeSidebar()
    return
  }
  if (event.key !== 'Tab') return
  const focusable = Array.from(
    sidebar.value?.querySelectorAll<HTMLElement>(
      'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
    ) ?? [],
  ).filter(
    (element) =>
      element.getClientRects().length > 0 &&
      !element.closest('[aria-hidden="true"], [inert]') &&
      !element.matches(':disabled, [aria-disabled="true"]'),
  )
  if (!focusable.length) {
    event.preventDefault()
    sidebar.value?.focus()
    return
  }
  const first = focusable[0]
  const last = focusable[focusable.length - 1]
  if (!sidebar.value?.contains(document.activeElement)) {
    event.preventDefault()
    const target = event.shiftKey ? last : first
    target?.focus()
  } else if (event.shiftKey && document.activeElement === first) {
    event.preventDefault()
    last?.focus()
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault()
    first?.focus()
  }
}

function onViewportChange(event: MediaQueryListEvent) {
  if (!event.matches) closeSidebar(false)
}

watch(
  () => props.layout,
  () => closeSidebar(false),
)

function onNavigationClick(event: MouseEvent) {
  const target = event.target
  if (target instanceof Element && target.closest('a[href]') && sidebarOpen.value) {
    closeSidebar(false)
    nextTick(() => document.getElementById(mainId)?.focus({ preventScroll: true }))
  }
}

onMounted(() => {
  window.addEventListener('keydown', onKeydown)
  mobileQuery?.addEventListener('change', onViewportChange)
})
onBeforeUnmount(() => {
  invalidateSidebarFocus()
  window.removeEventListener('keydown', onKeydown)
  mobileQuery?.removeEventListener('change', onViewportChange)
})

async function openSidebar() {
  const focusGeneration = invalidateSidebarFocus()
  sidebarOpen.value = true
  await nextTick()
  if (!sidebarOpen.value || focusGeneration !== sidebarFocusGeneration) return
  pendingSidebarFocus = window.setTimeout(() => {
    pendingSidebarFocus = undefined
    if (!sidebarOpen.value || focusGeneration !== sidebarFocusGeneration) return
    sidebar.value?.focus()
    sidebar.value
      ?.querySelector<HTMLElement>(
        'a[href], button:not([disabled]), [tabindex]:not([tabindex="-1"])',
      )
      ?.focus()
  }, 200)
}
</script>

<template>
  <div
    class="cm-app-shell"
    data-cm-component="CmAppShell"
    :data-layout="props.layout"
    :data-has-sidebar="Boolean(slots.sidebar) || undefined"
    :data-sidebar-open="sidebarOpen || undefined"
  >
    <a class="cm-app-shell__skip-link" :href="`#${mainId}`">Skip to main content</a>
    <header class="cm-app-shell__topbar" :inert="sidebarOpen">
      <button
        v-if="slots.sidebar"
        ref="menuButton"
        class="cm-app-shell__menu-button"
        type="button"
        :aria-expanded="sidebarOpen"
        :aria-controls="sidebarId"
        @click="sidebarOpen ? closeSidebar(false) : openSidebar()"
      >
        <span aria-hidden="true">☰</span>
        <span class="cm-app-shell__menu-label">Menu</span>
      </button>
      <slot name="topbar" />
    </header>
    <button
      v-if="sidebarOpen"
      class="cm-app-shell__backdrop"
      type="button"
      aria-label="Close navigation"
      tabindex="-1"
      @click="closeSidebar()"
    />
    <aside
      v-if="slots.sidebar"
      :id="sidebarId"
      ref="sidebar"
      class="cm-app-shell__sidebar"
      tabindex="-1"
      :aria-label="sidebarLabel"
      :role="sidebarOpen ? 'dialog' : undefined"
      :aria-modal="sidebarOpen ? 'true' : undefined"
      @click="onNavigationClick"
    >
      <slot name="sidebar" />
    </aside>
    <div class="cm-app-shell__content" :inert="sidebarOpen">
      <slot name="page-header" />
      <main :id="mainId" class="cm-app-shell__main" tabindex="-1" :aria-label="mainLabel">
        <slot />
      </main>
      <footer v-if="$slots.footer" class="cm-app-shell__footer"><slot name="footer" /></footer>
    </div>
  </div>
</template>
