<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref, useId, watch } from 'vue'
import './feedback.css'

const props = withDefaults(
  defineProps<{
    modelValue: boolean
    title: string
    side?: 'left' | 'right'
    description?: string
    closeOnEscape?: boolean
    closeOnBackdrop?: boolean
  }>(),
  { side: 'right', closeOnEscape: true, closeOnBackdrop: true },
)

const emit = defineEmits<{
  'update:modelValue': [value: boolean]
  close: [reason: 'escape' | 'backdrop' | 'close-button']
}>()

const dialog = ref<HTMLDialogElement>()
const previousFocus = ref<HTMLElement | null>(null)
const id = useId()
const titleId = `${id}-title`
const descriptionId = `${id}-description`

function close(reason: 'escape' | 'backdrop' | 'close-button') {
  if (!props.modelValue) return
  emit('update:modelValue', false)
  emit('close', reason)
}

watch(
  () => props.modelValue,
  (value) => {
    if (value) {
      void nextTick().then(() => syncOpen(true))
      return
    }
    const element = dialog.value
    if (element?.open) element.close()
    void nextTick().then(() => {
      const target = previousFocus.value
      previousFocus.value = null
      if (target?.isConnected) target.focus({ preventScroll: true })
    })
  },
  { immediate: true, flush: 'sync' },
)

function focusInitialContent(element: HTMLDialogElement) {
  const isVisibleAndEnabled = (target: HTMLElement) =>
    !target.matches(':disabled, [hidden], [type="hidden"]') &&
    !target.closest('[hidden], [inert], [aria-hidden="true"]') &&
    target.getClientRects().length > 0
  const explicit = [...element.querySelectorAll<HTMLElement>('[autofocus]')].find(
    isVisibleAndEnabled,
  )
  const candidates = element.querySelectorAll<HTMLElement>(
    '.cm-drawer__body input:not([type="hidden"]), .cm-drawer__body select, .cm-drawer__body textarea, .cm-drawer__body button, .cm-drawer__body a[href], .cm-drawer__body [contenteditable="true"], .cm-drawer__body [tabindex], .cm-drawer__footer input:not([type="hidden"]), .cm-drawer__footer select, .cm-drawer__footer textarea, .cm-drawer__footer button, .cm-drawer__footer a[href], .cm-drawer__footer [contenteditable="true"], .cm-drawer__footer [tabindex]',
  )
  const target =
    explicit ??
    [...candidates].find(
      (candidate) => isVisibleAndEnabled(candidate) && !candidate.matches('[tabindex="-1"]'),
    )
  target?.focus({ preventScroll: true })
}

function syncOpen(value: boolean) {
  const element = dialog.value
  if (!element) return
  if (value && !element.open) {
    previousFocus.value =
      document.activeElement instanceof HTMLElement ? document.activeElement : null
    element.showModal()
    focusInitialContent(element)
  } else if (!value && element.open) {
    element.close()
  }
}

function onCancel(event: Event) {
  event.preventDefault()
  if (!props.closeOnEscape) {
    return
  }
  close('escape')
}

function onNativeClose() {
  if (props.modelValue) emit('update:modelValue', false)
}

function onBackdropClick(event: MouseEvent) {
  if (props.closeOnBackdrop && event.target === dialog.value) close('backdrop')
}

onBeforeUnmount(() => {
  if (dialog.value?.open) dialog.value.close()
  const target = previousFocus.value
  if (target?.isConnected) target.focus({ preventScroll: true })
})
</script>

<template>
  <Teleport to="body">
    <dialog
      v-if="modelValue"
      ref="dialog"
      class="cm-drawer"
      data-cm-component="CmDrawer"
      :data-side="side"
      aria-modal="true"
      :aria-labelledby="titleId"
      :aria-describedby="description ? descriptionId : undefined"
      @cancel="onCancel"
      @close="onNativeClose"
      @click="onBackdropClick"
    >
      <header class="cm-drawer__header">
        <div>
          <h2 :id="titleId">{{ title }}</h2>
          <p v-if="description" :id="descriptionId">{{ description }}</p>
        </div>
        <button
          class="cm-drawer__close"
          type="button"
          aria-label="Close panel"
          @click="close('close-button')"
        >
          <span aria-hidden="true">×</span>
        </button>
      </header>
      <div class="cm-drawer__body"><slot /></div>
      <footer v-if="$slots.footer" class="cm-drawer__footer"><slot name="footer" /></footer>
    </dialog>
  </Teleport>
</template>
