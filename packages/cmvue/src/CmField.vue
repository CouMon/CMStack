<script setup lang="ts">
defineProps<{ id: string; label: string; error?: string }>()
</script>
<template>
  <div class="cm-field" data-cm-component="CmField">
    <label :for="id">{{ label }}</label><slot />
    <p v-if="error" :id="`${id}-error`" role="alert">{{ error }}</p>
  </div>
</template>
