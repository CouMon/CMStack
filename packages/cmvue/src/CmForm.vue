<script setup lang="ts">
import { useAttrs } from 'vue'

defineOptions({ inheritAttrs: false })

const props = withDefaults(
  defineProps<{ disabled?: boolean; loading?: boolean; name?: string }>(),
  {
    disabled: false,
    loading: false,
  },
)
const emit = defineEmits<{ submit: [event: SubmitEvent]; reset: [event: Event] }>()
const attrs = useAttrs()
</script>

<template>
  <form
    v-bind="attrs"
    :name="name"
    :aria-busy="loading || undefined"
    class="cm-form"
    data-cm-component="CmForm"
    @submit="emit('submit', $event)"
    @reset="emit('reset', $event)"
  >
    <fieldset class="cm-form__fieldset" :disabled="disabled || loading">
      <slot />
    </fieldset>
  </form>
</template>

<style scoped>
.cm-form {
  min-width: 0;
}
.cm-form__fieldset {
  min-width: 0;
  margin: 0;
  padding: 0;
  border: 0;
}
</style>
