<script setup lang="ts">
import { computed, useAttrs } from 'vue'

defineOptions({ inheritAttrs: false })

const props = withDefaults(
  defineProps<{
    id?: string
    name?: string
    type?: 'text' | 'email' | 'password' | 'search' | 'tel' | 'url' | 'number'
    placeholder?: string
    disabled?: boolean
    readonly?: boolean
    required?: boolean
    invalid?: boolean
    autocomplete?: string
    inputmode?: 'none' | 'text' | 'tel' | 'url' | 'email' | 'numeric' | 'decimal' | 'search'
  }>(),
  { type: 'text' },
)
const model = defineModel<string | number | null>()
const attrs = useAttrs()
const ariaInvalid = computed(
  () => props.invalid || attrs['aria-invalid'] === true || attrs['aria-invalid'] === 'true',
)
</script>

<template>
  <input
    v-bind="attrs"
    v-model="model"
    :id="id"
    :name="name"
    :type="type"
    :placeholder="placeholder"
    :disabled="disabled"
    :readonly="readonly"
    :required="required"
    :autocomplete="autocomplete"
    :inputmode="inputmode"
    :aria-invalid="ariaInvalid || undefined"
    class="cm-input"
    data-cm-component="CmInput"
  />
</template>

<style>
.cm-input {
  width: 100%;
}
.cm-input[aria-invalid='true'] {
  border-color: var(--cm-danger);
}
.cm-input:disabled {
  cursor: not-allowed;
  opacity: 0.65;
}
</style>
