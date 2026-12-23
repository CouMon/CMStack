<script setup lang="ts">
withDefaults(
  defineProps<{
    id?: string
    name?: string
    value: string | number
    disabled?: boolean
    required?: boolean
  }>(),
  {},
)
const model = defineModel<string | number | null>()
</script>

<template>
  <input
    :id="id"
    :name="name"
    :value="value"
    :checked="Object.is(model, value)"
    :disabled="disabled"
    :required="required"
    type="radio"
    class="cm-radio"
    data-cm-component="CmRadio"
    @change="model = value"
  />
</template>

<style>
.cm-radio {
  accent-color: var(--cm-accent);
  inline-size: 1rem;
  block-size: 1rem;
  margin: 0;
  vertical-align: middle;
}
.cm-radio:disabled {
  cursor: not-allowed;
  opacity: 0.6;
}
</style>
