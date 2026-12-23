<script setup lang="ts">
import { onMounted, ref } from 'vue'
import CmButton from '@cmvue/ui/button'
import CmField from '@cmvue/ui/field'
import { api } from '../../api'
import type { components } from '../../generated/schema'
const rows = ref<components['schemas']['EventOut'][]>([]), offset = ref(0), next = ref<number | null>(null), action = ref(''), days = ref(90)
const error = ref(''), message = ref('')
async function load() { const r = await api.GET('/api/v1/system/audit', { params: { query: { offset: offset.value, action: action.value || undefined } } }); if (r.data) { rows.value = r.data.items; next.value = r.data.next_offset } else error.value = r.error?.detail ?? 'Unable to load audit events' }
async function move(n: number) { offset.value = n; await load() }
async function retain() {
  const r = await api.POST('/api/v1/system/audit/retention', { body: { days: days.value, batch_size: 500 } })
  if (r.data) { message.value = `Removed ${r.data.deleted} expired events.${r.data.more ? ' More remain; repeat to continue.' : ''}`; await move(0) } else error.value = r.error?.detail ?? 'Unable to apply retention'
}
onMounted(load)
</script>
<template><section><h2>Operation audit</h2><p v-if="error" role="alert">{{ error }}</p><p role="status">{{ message }}</p>
  <form @submit.prevent="move(0)"><CmField id="audit-filter" label="Filter action"><input id="audit-filter" v-model="action" /></CmField><CmButton type="submit">Filter events</CmButton></form>
  <div class="card"><table><thead><tr><th>Time</th><th>Actor</th><th>Action</th><th>Target</th><th>Changes</th></tr></thead><tbody><tr v-for="row in rows" :key="row.id"><td>{{ new Date(row.created_at * 1000).toISOString() }}</td><td>{{ row.actor_id }}</td><td>{{ row.action }}</td><td>{{ row.target }}</td><td>{{ JSON.stringify(row.changes) }}</td></tr></tbody></table><CmButton :disabled="offset === 0" @click="move(Math.max(0, offset-20))">Previous events</CmButton><CmButton :disabled="next === null" @click="move(next!)">Next events</CmButton></div>
  <form class="card" @submit.prevent="retain"><h3>Retention</h3><p>Delete up to 500 events older than the selected retention period. This operation cannot be undone.</p><CmField id="audit-days" label="Retention days"><input id="audit-days" v-model.number="days" type="number" min="7" max="3650" required /></CmField><CmButton type="submit">Apply retention</CmButton></form>
</section></template>
