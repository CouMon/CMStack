<script setup lang="ts">
withDefaults(
  defineProps<{
    id?: string
    name?: string
    disabled?: boolean
    required?: boolean
  }>(),
  {},
)
const model = defineModel<boolean>({ default: false })
</script>

<template>
  <button
    :id="id"
    :name="name"
    type="button"
    role="switch"
    :aria-checked="model"
    :aria-required="required || undefined"
    :disabled="disabled"
    class="cm-switch"
    :data-checked="model ? '' : undefined"
    data-cm-component="CmSwitch"
    @click="model = !model"
  >
    <span class="cm-switch__thumb" aria-hidden="true" />
  </button>
</template>

<style>
.cm-switch {
  display: inline-flex;
  align-items: center;
  inline-size: 2.5rem;
  block-size: 1.5rem;
  padding: 0.125rem;
  border: 1px solid var(--cm-border);
  border-radius: 999px;
  background: var(--cm-surface);
  color: var(--cm-text);
  cursor: pointer;
  transition: background-color 120ms ease;
}
.cm-switch[data-checked] {
  justify-content: flex-end;
  border-color: var(--cm-accent);
  background: var(--cm-accent);
}
.cm-switch:disabled {
  cursor: not-allowed;
  opacity: 0.6;
}
.cm-switch__thumb {
  inline-size: 1.125rem;
  block-size: 1.125rem;
  border-radius: 50%;
  background: var(--cm-surface);
  box-shadow: 0 1px 2px rgb(0 0 0 / 20%);
}
@media (prefers-reduced-motion: reduce) {
  .cm-switch {
    transition: none;
  }
}
</style>
