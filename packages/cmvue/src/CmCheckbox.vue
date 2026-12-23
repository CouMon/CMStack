<script setup lang="ts">
withDefaults(
  defineProps<{
    id?: string
    name?: string
    value?: string | number
    disabled?: boolean
    required?: boolean
    indeterminate?: boolean
  }>(),
  {},
)

const model = defineModel<boolean | Array<string | number>>({ default: false })
</script>

<template>
  <input
    v-model="model"
    :id="id"
    :name="name"
    :value="value"
    :disabled="disabled"
    :required="required"
    :indeterminate="indeterminate"
    type="checkbox"
    class="cm-checkbox"
    data-cm-component="CmCheckbox"
  />
</template>

<style>
.cm-checkbox {
  accent-color: var(--cm-accent);
  inline-size: 1rem;
  block-size: 1rem;
  margin: 0;
  vertical-align: middle;
}
.cm-checkbox:disabled {
  cursor: not-allowed;
  opacity: 0.6;
}
</style>
