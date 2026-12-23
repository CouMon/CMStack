<script setup lang="ts">
withDefaults(
  defineProps<{
    title?: string
    description?: string
    retryLabel?: string
    retrying?: boolean
    retryable?: boolean
  }>(),
  {
    title: 'Something went wrong',
    description: 'Please try again.',
    retryLabel: 'Try again',
    retrying: false,
    retryable: true,
  },
)

const emit = defineEmits<{ retry: [] }>()
</script>

<template>
  <section
    class="cm-error-state"
    data-cm-component="CmErrorState"
    role="alert"
  >
    <div>
      <h2>{{ title }}</h2>
      <p>{{ description }}</p>
      <slot />
    </div>
    <button
      v-if="retryable"
      type="button"
      :disabled="retrying"
      :aria-busy="retrying || undefined"
      @click="emit('retry')"
    >
      {{ retrying ? 'Retrying…' : retryLabel }}
    </button>
  </section>
</template>
