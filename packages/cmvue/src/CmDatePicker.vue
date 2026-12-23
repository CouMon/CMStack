<script setup lang="ts">
import { useAttrs } from 'vue'

defineOptions({ inheritAttrs: false })
withDefaults(
  defineProps<{
    id?: string
    name?: string
    min?: string
    max?: string
    disabled?: boolean
    required?: boolean
    invalid?: boolean
  }>(),
  {},
)
const model = defineModel<string | null>({ default: null })
const attrs = useAttrs()
</script>

<template>
  <input
    v-bind="attrs"
    v-model="model"
    :id="id"
    :name="name"
    type="date"
    :min="min"
    :max="max"
    :disabled="disabled"
    :required="required"
    :aria-invalid="invalid || undefined"
    class="cm-date-picker"
    data-cm-component="CmDatePicker"
  />
</template>

<style scoped>
.cm-date-picker {
  width: 100%;
}
.cm-date-picker[aria-invalid='true'] {
  border-color: var(--cm-danger);
}
.cm-date-picker:disabled {
  cursor: not-allowed;
  opacity: 0.65;
}
</style>
