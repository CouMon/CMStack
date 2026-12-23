<script setup lang="ts">
import { Primitive } from 'reka-ui'
withDefaults(
  defineProps<{
    variant?: 'primary' | 'secondary' | 'danger'
    loading?: boolean
    disabled?: boolean
    type?: 'button' | 'submit'
  }>(),
  { variant: 'secondary', type: 'button' },
)
</script>
<template>
  <Primitive
    as="button"
    data-cm-component="CmButton"
    :type="type"
    class="cm-button"
    :data-variant="variant"
    :disabled="disabled || loading"
    :aria-busy="loading || undefined"
    ><slot
  /></Primitive>
</template>
