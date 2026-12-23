<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { api, userRole } from '../../api'
import type { {{TYPE_NAME}}Input, {{TYPE_NAME}}Record } from '../../../../sdk/src/{{MODULE_ID}}'
import {{COMPONENT_NAME}}Form from './{{COMPONENT_NAME}}Form.vue'

const canWrite = computed(() => userRole.value === 'admin')
const rows = ref<{{TYPE_NAME}}Record[]>([])
const selected = ref<{{TYPE_NAME}}Record | null>(null)
const formKey = ref(0)
const busy = ref(false)
const loading = ref(false)
const error = ref('')
const message = ref('')
const offset = ref(0)
const next = ref<number | null>(null)
const limit = 20

function edit(row: {{TYPE_NAME}}Record | null) {
  selected.value = row
  formKey.value++
  error.value = ''
  message.value = ''
}
async function run(action: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  message.value = ''
  try {
    await action()
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : 'Request failed'
  } finally {
    busy.value = false
  }
}
async function load(start: number) {
  loading.value = true
  try {
    const result = await api.GET('{{ENDPOINT}}', { params: { query: { limit, offset: start } } })
    if (!result.data) throw new Error(result.error?.detail ?? `Request failed (${result.response.status})`)
    rows.value = result.data.items
    next.value = result.data.next_offset
    offset.value = start
  } finally {
    loading.value = false
  }
}
function refresh(start: number) {
  return run(async () => {
    await load(start)
    edit(null)
  })
}
function save(body: {{TYPE_NAME}}Input) {
  if (!canWrite.value) return
  return run(async () => {
    const row = selected.value
    const result = row
      ? await api.PATCH('{{ENDPOINT}}/{record_id}', {
          params: { path: { record_id: row.id } }, body: { ...body, version: row.version },
        })
      : await api.POST('{{ENDPOINT}}', { body })
    if (!result.response.ok) throw new Error(result.error?.detail ?? `Request failed (${result.response.status})`)
    edit(null)
    message.value = 'Record saved.'
    await load(row ? offset.value : 0)
  })
}
function remove(row: {{TYPE_NAME}}Record) {
  if (!canWrite.value || busy.value || !window.confirm('Delete this record?')) return
  return run(async () => {
    const result = await api.DELETE('{{ENDPOINT}}/{record_id}', {
      params: { path: { record_id: row.id }, query: { version: row.version } },
    })
    if (!result.response.ok) throw new Error(result.error?.detail ?? `Request failed (${result.response.status})`)
    if (selected.value?.id === row.id) edit(null)
    message.value = 'Record deleted.'
    await load(rows.value.length === 1 ? Math.max(0, offset.value - limit) : offset.value)
  })
}
onMounted(() => refresh(0))
</script>

<template>
  <section aria-labelledby="{{MODULE_ID}}-title" :aria-busy="busy">
    <h2 id="{{MODULE_ID}}-title">{{TITLE}}</h2>
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-if="message" role="status">{{ message }}</p>
    <button type="button" :disabled="busy" @click="refresh(offset)">Reload</button>
    <div class="grid">
      <div class="card">
        <p v-if="loading" role="status">Loading records…</p>
        <p v-else-if="!rows.length && !error" role="status">No records.</p>
        <div v-else-if="rows.length" class="table-wrap">
          <table>
            <thead><tr>{{COLUMNS}}<th v-if="canWrite" scope="col">Actions</th></tr></thead>
            <tbody>
              <tr v-for="row in rows" :key="row.id">
                {{ROW_CELLS}}
                <td v-if="canWrite">
                  <button type="button" :disabled="busy" @click="edit(row)">Edit</button>
                  <button type="button" :disabled="busy" @click="remove(row)">Delete</button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-if="offset || next !== null" class="actions">
          <button :disabled="busy || !offset" @click="refresh(Math.max(0, offset - limit))">Previous</button>
          <span>Page {{ offset / limit + 1 }}</span>
          <button :disabled="busy || next === null" @click="next !== null && refresh(next)">Next</button>
        </div>
      </div>
      <{{COMPONENT_NAME}}Form v-if="canWrite" :key="formKey" :row="selected" :busy="busy"
        @save="save" @cancel="edit(null)" />
    </div>
  </section>
</template>
