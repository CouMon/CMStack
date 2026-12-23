<script setup lang="ts">
import { computed, useAttrs } from 'vue'

defineOptions({ inheritAttrs: false })

const props = withDefaults(
  defineProps<{
    id?: string
    name?: string
    disabled?: boolean
    required?: boolean
    invalid?: boolean
  }>(),
  {},
)
const model = defineModel<string | number | null>()
const attrs = useAttrs()
const ariaInvalid = computed(
  () => props.invalid || attrs['aria-invalid'] === true || attrs['aria-invalid'] === 'true',
)
</script>

<template>
  <select
    v-bind="attrs"
    v-model="model"
    :id="id"
    :name="name"
    :disabled="disabled"
    :required="required"
    :aria-invalid="ariaInvalid || undefined"
    class="cm-select"
    data-cm-component="CmSelect"
  >
    <slot />
  </select>
</template>

<style>
.cm-select {
  width: 100%;
}
.cm-select[aria-invalid='true'] {
  border-color: var(--cm-danger);
}
.cm-select:disabled {
  cursor: not-allowed;
  opacity: 0.65;
}
</style>
