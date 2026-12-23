<script setup lang="ts">
import { ref } from 'vue'
import {
  TooltipContent,
  TooltipPortal,
  TooltipProvider,
  TooltipRoot,
  TooltipTrigger,
} from 'reka-ui'
import './feedback.css'

withDefaults(
  defineProps<{
    text: string
    side?: 'top' | 'right' | 'bottom' | 'left'
    delayDuration?: number
    disabled?: boolean
  }>(),
  { side: 'top', delayDuration: 400, disabled: false },
)

const anchor = ref<HTMLElement>()
const open = ref(false)
const portalTarget = ref<HTMLElement | 'body'>('body')

function isModalDialog(element: HTMLDialogElement) {
  try {
    return element.matches(':modal')
  } catch {
    return element.open
  }
}

function onOpenChange(open: boolean) {
  if (!open || !anchor.value) return
  let ancestor: Element | null = anchor.value
  while (ancestor) {
    if (ancestor instanceof HTMLDialogElement && isModalDialog(ancestor)) {
      portalTarget.value = ancestor
      return
    }
    ancestor = ancestor.parentElement
  }
  portalTarget.value = 'body'
}

function onEscapeKeyDown(event: KeyboardEvent) {
  event.preventDefault()
  open.value = false
}
</script>

<template>
  <span ref="anchor" class="cm-tooltip-anchor">
    <TooltipProvider :delay-duration="delayDuration">
      <TooltipRoot v-model:open="open" :disabled="disabled" @update:open="onOpenChange">
        <TooltipTrigger as-child data-cm-component="CmTooltip">
          <slot name="trigger" />
        </TooltipTrigger>
        <TooltipPortal :to="portalTarget">
          <TooltipContent
            class="cm-tooltip"
            :side="side"
            :side-offset="6"
            @escape-key-down="onEscapeKeyDown"
          >
            <slot>{{ text }}</slot>
          </TooltipContent>
        </TooltipPortal>
      </TooltipRoot>
    </TooltipProvider>
  </span>
</template>

<style>
.cm-tooltip-anchor {
  display: contents;
}

.cm-tooltip {
  z-index: var(--cm-layer-tooltip, 50);
  max-inline-size: 20rem;
  padding: 0.4rem 0.6rem;
  border: 1px solid var(--cm-border);
  border-radius: var(--cm-radius);
  background: var(--cm-text);
  color: var(--cm-surface);
  font-size: 0.875rem;
  line-height: 1.4;
  box-shadow: 0 4px 14px rgb(0 0 0 / 16%);
}
</style>
