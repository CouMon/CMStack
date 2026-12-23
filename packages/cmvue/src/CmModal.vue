<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref, useId, watch } from 'vue'
import './feedback.css'

const props = withDefaults(
  defineProps<{
    modelValue: boolean
    title: string
    description?: string
    labelledBy?: string
    describedBy?: string
    closeOnEscape?: boolean
    closeOnBackdrop?: boolean
  }>(),
  { closeOnEscape: true, closeOnBackdrop: false },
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

function syncOpen(value: boolean) {
  const element = dialog.value
  if (!element) return
  if (value && !element.open) {
    previousFocus.value = document.activeElement instanceof HTMLElement ? document.activeElement : null
    element.showModal()
  } else if (!value && element.open) {
    element.close()
  }
}

watch(
  () => props.modelValue,
  (value) => {
    if (value) {
      void nextTick().then(() => syncOpen(true))
      return
    }
    syncOpen(value)
    void nextTick().then(() => {
      const target = previousFocus.value
      previousFocus.value = null
      if (target?.isConnected) target.focus({ preventScroll: true })
    })
  },
  { immediate: true, flush: 'sync' },
)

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
      class="cm-modal"
      data-cm-component="CmModal"
      aria-modal="true"
      :aria-labelledby="labelledBy || titleId"
      :aria-describedby="describedBy || (description ? descriptionId : undefined)"
      @cancel="onCancel"
      @close="onNativeClose"
      @click="onBackdropClick"
    >
      <header class="cm-modal__header">
        <h2 :id="titleId">{{ title }}</h2>
        <button
          class="cm-modal__close"
          type="button"
          aria-label="Close dialog"
          @click="close('close-button')"
        >
          <span aria-hidden="true">×</span>
        </button>
      </header>
      <p v-if="description" :id="descriptionId" class="cm-modal__description">{{ description }}</p>
      <div class="cm-modal__body"><slot /></div>
      <footer v-if="$slots.footer" class="cm-modal__footer"><slot name="footer" /></footer>
    </dialog>
  </Teleport>
</template>
