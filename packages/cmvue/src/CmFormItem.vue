<script setup lang="ts">
import { computed, useId } from 'vue'

const props = withDefaults(
  defineProps<{
    id?: string
    label?: string
    required?: boolean
    optionalText?: string
    hint?: string
    error?: string
  }>(),
  { required: false, optionalText: 'Optional' },
)
const generatedId = useId()
const fieldId = computed(() => props.id ?? generatedId)
</script>

<template>
  <div
    class="cm-form-item"
    :class="{ 'cm-form-item--invalid': !!error }"
    data-cm-component="CmFormItem"
  >
    <label v-if="label" class="cm-form-item__label" :for="fieldId">
      <span class="cm-form-item__label-content">
        <span>{{ label }}</span>
        <span v-if="required" class="cm-form-item__required" aria-hidden="true">*</span>
        <span v-else-if="optionalText" class="cm-form-item__optional">{{ optionalText }}</span>
      </span>
      <slot
        :id="fieldId"
        :hint-id="hint ? `${fieldId}-hint` : undefined"
        :error-id="error ? `${fieldId}-error` : undefined"
        :invalid="!!error"
      />
    </label>
    <slot
      v-else
      :id="fieldId"
      :hint-id="hint ? `${fieldId}-hint` : undefined"
      :error-id="error ? `${fieldId}-error` : undefined"
      :invalid="!!error"
    />
    <p v-if="hint" :id="`${fieldId}-hint`" class="cm-form-item__hint">{{ hint }}</p>
    <p v-if="error" :id="`${fieldId}-error`" class="cm-form-item__error" role="alert">
      {{ error }}
    </p>
  </div>
</template>

<style scoped>
.cm-form-item {
  display: grid;
  gap: 0.4rem;
  min-width: 0;
}
.cm-form-item__label {
  display: grid;
  gap: 0.4rem;
  font-weight: normal;
}
.cm-form-item__label-content {
  display: flex;
  align-items: baseline;
  gap: 0.35rem;
  font-weight: 600;
}
.cm-form-item__required,
.cm-form-item__error {
  color: var(--cm-danger);
}
.cm-form-item__optional,
.cm-form-item__hint {
  color: var(--cm-text-muted, var(--cm-text));
  font-size: 0.875em;
}
.cm-form-item__hint,
.cm-form-item__error {
  margin: 0;
}
</style>
