<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import './feedback.css'

const props = withDefaults(
  defineProps<{
    title?: string
    message: string
    tone?: 'info' | 'success' | 'warning' | 'error'
    dismissible?: boolean
    placement?: 'inline' | 'viewport'
  }>(),
  { tone: 'info', dismissible: true, placement: 'inline' },
)

const emit = defineEmits<{ dismiss: [] }>()
const toast = ref<HTMLElement>()
const viewportTarget = ref<HTMLElement>()
const viewportOwners = new Map<HTMLElement, { host: HTMLElement; owners: Set<symbol> }>()
const ownerId = Symbol('cm-toast-viewport')

let currentOwner: HTMLElement | undefined
let dialogObserver: MutationObserver | undefined

function isModalDialog(element: HTMLDialogElement) {
  try {
    return element.matches(':modal')
  } catch {
    return element.open
  }
}

function modalFor(element: Element | null) {
  const dialog = element?.closest('dialog')
  return dialog instanceof HTMLDialogElement && isModalDialog(dialog) ? dialog : null
}

function findViewportOwner(element: HTMLElement) {
  const sourceDialog = modalFor(element)
  if (sourceDialog) return sourceDialog

  const focusedDialog = modalFor(document.activeElement)
  if (focusedDialog) return focusedDialog

  const activeDialogs = Array.from(document.querySelectorAll<HTMLDialogElement>('dialog[open]'))
    .filter(isModalDialog)
  return activeDialogs.at(-1) ?? document.body
}

function acquireViewport(owner: HTMLElement) {
  let entry = viewportOwners.get(owner)
  if (!entry) {
    let host = owner.querySelector<HTMLElement>(':scope > [data-cm-toast-viewport]')
    if (!host) {
      host = document.createElement('div')
      host.className = 'cm-toast-viewport'
      host.dataset.cmToastViewport = ''
      const body = owner.querySelector<HTMLElement>(
        ':scope > .cm-modal__body, :scope > .cm-drawer__body',
      )
      if (body) owner.insertBefore(host, body)
      else owner.append(host)
    }
    entry = { host, owners: new Set() }
    viewportOwners.set(owner, entry)
  }
  entry.owners.add(ownerId)
  return entry.host
}

function releaseViewport(owner: HTMLElement) {
  const entry = viewportOwners.get(owner)
  if (!entry) return
  entry.owners.delete(ownerId)
  if (entry.owners.size || entry.host.childElementCount) return
  entry.host.remove()
  viewportOwners.delete(owner)
}

async function syncViewport() {
  await nextTick()
  if (typeof document === 'undefined') return

  const nextOwner =
    props.placement === 'viewport' && toast.value ? findViewportOwner(toast.value) : undefined
  if (nextOwner === currentOwner) return

  const previousOwner = currentOwner
  currentOwner = nextOwner
  viewportTarget.value = nextOwner ? acquireViewport(nextOwner) : undefined
  await nextTick()
  if (previousOwner) releaseViewport(previousOwner)
}

watch(() => props.placement, () => void syncViewport(), { flush: 'post', immediate: true })

onMounted(() => {
  void syncViewport()
  dialogObserver = new MutationObserver(() => void syncViewport())
  dialogObserver.observe(document.documentElement, {
    attributes: true,
    attributeFilter: ['open'],
    childList: true,
    subtree: true,
  })
})

onBeforeUnmount(() => {
  dialogObserver?.disconnect()
  const previousOwner = currentOwner
  currentOwner = undefined
  if (previousOwner) queueMicrotask(() => releaseViewport(previousOwner))
})
</script>

<template>
  <Teleport :to="viewportTarget ?? 'body'" :disabled="props.placement !== 'viewport' || !viewportTarget">
    <section
      ref="toast"
      class="cm-toast"
      data-cm-component="CmToast"
      :data-tone="props.tone"
      :role="props.tone === 'error' ? 'alert' : 'status'"
      aria-atomic="true"
    >
      <div class="cm-toast__content">
        <strong v-if="props.title">{{ props.title }}</strong>
        <p>{{ props.message }}</p>
        <slot />
      </div>
      <button
        v-if="props.dismissible"
        class="cm-toast__close"
        type="button"
        aria-label="Dismiss notification"
        @click="emit('dismiss')"
      >
        <span aria-hidden="true">×</span>
      </button>
    </section>
  </Teleport>
</template>
