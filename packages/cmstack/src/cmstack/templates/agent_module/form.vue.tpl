<script setup lang="ts">
import { reactive } from 'vue'
import type { {{TYPE_NAME}}Input, {{TYPE_NAME}}Record } from '../../../../sdk/src/{{MODULE_ID}}'

const props = defineProps<{ row: {{TYPE_NAME}}Record | null; busy: boolean }>()
const emit = defineEmits<{ save: [body: {{TYPE_NAME}}Input]; cancel: [] }>()
function initialValues(row: {{TYPE_NAME}}Record | null) {
  return {
{{FORM_DEFAULTS}}
  }
}
const form = reactive(initialValues(props.row))
function save() {
  if (props.busy) return
  const body: {{TYPE_NAME}}Input = {
{{FORM_VALUES}}
  }
  emit('save', body)
}
</script>

<template>
  <form class="card" @submit.prevent="save" :aria-busy="busy">
    <fieldset :disabled="busy">
      <legend>{{ row ? 'Edit record' : 'Create record' }}</legend>
{{FORM_FIELDS}}
      <button type="submit">Save</button>
      <button v-if="row" type="button" @click="emit('cancel')">Cancel</button>
    </fieldset>
  </form>
</template>
