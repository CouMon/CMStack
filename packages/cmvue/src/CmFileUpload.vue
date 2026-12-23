<script setup lang="ts">
import { computed, onMounted, ref, useId, watch } from 'vue'

const props = withDefaults(
  defineProps<{
    id?: string
    name?: string
    accept?: string
    disabled?: boolean
    multiple?: boolean
    required?: boolean
    maxFiles?: number
    maxSize?: number
    hint?: string
  }>(),
  { multiple: false, disabled: false },
)
const files = defineModel<File[]>({ default: () => [] })
const emit = defineEmits<{ change: [files: File[]]; error: [message: string] }>()
const input = ref<HTMLInputElement | null>(null)
const dragActive = ref(false)
const validationError = ref('')
const generatedId = useId()
const controlId = computed(() => props.id ?? generatedId)
const describedBy = computed(
  () =>
    [
      props.hint ? `${controlId.value}-hint` : '',
      validationError.value ? `${controlId.value}-error` : '',
    ]
      .filter(Boolean)
      .join(' ') || undefined,
)

function acceptFiles(incoming: File[]) {
  const next = props.multiple ? [...files.value, ...incoming] : incoming.slice(0, 1)
  const unique = next.filter(
    (file, index, all) =>
      all.findIndex(
        (other) =>
          other.name === file.name &&
          other.size === file.size &&
          other.lastModified === file.lastModified,
      ) === index,
  )
  let error = ''
  if (props.maxFiles && unique.length > props.maxFiles)
    error = `Select no more than ${props.maxFiles} files.`
  else if (props.maxSize && unique.some((file) => file.size > props.maxSize!))
    error = `Each file must be ${formatBytes(props.maxSize)} or smaller.`
  else if (!matchesAccept(unique)) error = 'One or more files do not match the accepted file types.'
  if (error) {
    validationError.value = error
    emit('error', error)
    syncInputFiles(files.value)
  } else {
    validationError.value = ''
    files.value = unique
    syncInputFiles(unique)
    emit('change', unique)
  }
}
function matchesAccept(incoming: File[]) {
  if (!props.accept) return true
  const accepted = props.accept
    .split(',')
    .map((type) => type.trim().toLowerCase())
    .filter(Boolean)
  return incoming.every((file) =>
    accepted.some((type) => {
      if (type.startsWith('.')) return file.name.toLowerCase().endsWith(type)
      if (type.endsWith('/*')) return file.type.toLowerCase().startsWith(type.slice(0, -1))
      return file.type.toLowerCase() === type
    }),
  )
}
function onInput(event: Event) {
  acceptFiles(Array.from((event.target as HTMLInputElement).files ?? []))
}
function onDrop(event: DragEvent) {
  dragActive.value = false
  if (!props.disabled) acceptFiles(Array.from(event.dataTransfer?.files ?? []))
}
function removeFile(index: number) {
  const next = files.value.filter((_, fileIndex) => fileIndex !== index)
  files.value = next
  syncInputFiles(next)
  emit('change', next)
}
function syncInputFiles(next: File[]) {
  if (!input.value) return
  const transfer = new DataTransfer()
  next.forEach((file) => transfer.items.add(file))
  input.value.files = transfer.files
}
watch(files, syncInputFiles, { flush: 'post' })
onMounted(() => syncInputFiles(files.value))
function formatBytes(bytes: number) {
  if (bytes < 1024) return `${bytes} bytes`
  const units = ['KB', 'MB', 'GB']
  let amount = bytes / 1024
  let unit = units[0]!
  for (let index = 1; amount >= 1024 && index < units.length; index += 1) {
    amount /= 1024
    unit = units[index]!
  }
  return `${Number(amount.toFixed(1))} ${unit}`
}
</script>

<template>
  <div
    class="cm-file-upload"
    :class="{ 'cm-file-upload--drag-active': dragActive, 'cm-file-upload--disabled': disabled }"
    data-cm-component="CmFileUpload"
    @dragenter.prevent="!disabled && (dragActive = true)"
    @dragover.prevent
    @dragleave.prevent="dragActive = false"
    @drop.prevent="onDrop"
  >
    <label class="cm-file-upload__control" :for="controlId">
      <span class="cm-file-upload__title"
        ><slot>Select file{{ multiple ? 's' : '' }}</slot></span
      >
      <span :id="hint ? `${controlId}-hint` : undefined" class="cm-file-upload__hint">{{
        hint ?? (accept ? `Accepted types: ${accept}` : 'Choose a file from your device')
      }}</span>
      <input
        ref="input"
        :id="controlId"
        class="cm-file-upload__input"
        type="file"
        :name="name"
        :accept="accept"
        :disabled="disabled"
        :multiple="multiple"
        :required="required"
        :aria-describedby="describedBy"
        :aria-invalid="validationError ? 'true' : undefined"
        @change="onInput"
      />
    </label>
    <p v-if="validationError" :id="`${controlId}-error`" class="cm-file-upload__error" role="alert">
      {{ validationError }}
    </p>
    <ul
      v-if="files.length"
      class="cm-file-upload__list"
      :aria-label="`Selected ${files.length === 1 ? 'file' : 'files'}`"
    >
      <li v-for="(file, index) in files" :key="`${file.name}-${file.size}-${file.lastModified}`">
        <span class="cm-file-upload__file-name">{{ file.name }}</span><span
          class="cm-file-upload__file-size"
          >{{ formatBytes(file.size) }}</span
        >
        <button
          v-if="!disabled"
          class="cm-file-upload__remove"
          type="button"
          :aria-label="`Remove ${file.name}`"
          @click="removeFile(index)"
        >
          Remove
        </button>
      </li>
    </ul>
  </div>
</template>

<style scoped>
.cm-file-upload {
  display: grid;
  gap: 0.5rem;
  min-width: 0;
}
.cm-file-upload__control {
  display: grid;
  gap: 0.35rem;
  padding: 1rem;
  border: 1px dashed var(--cm-border);
  border-radius: var(--cm-radius);
  background: var(--cm-surface);
  cursor: pointer;
}
.cm-file-upload--drag-active .cm-file-upload__control {
  outline: 2px solid var(--cm-focus);
  outline-offset: 2px;
}
.cm-file-upload--disabled .cm-file-upload__control {
  cursor: not-allowed;
  opacity: 0.65;
}
.cm-file-upload__title {
  font-weight: 600;
}
.cm-file-upload__hint,
.cm-file-upload__file-size {
  color: var(--cm-text-muted, var(--cm-text));
  font-size: 0.875em;
}
.cm-file-upload__input {
  max-width: 100%;
}
.cm-file-upload__list {
  list-style: none;
  margin: 0;
  padding: 0;
}
.cm-file-upload__list li {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem;
  padding-block: 0.35rem;
}
.cm-file-upload__file-name {
  overflow-wrap: anywhere;
}
.cm-file-upload__remove {
  margin-inline-start: auto;
  font: inherit;
  color: var(--cm-danger);
}
.cm-file-upload__error {
  margin: 0;
  color: var(--cm-danger);
}
</style>
