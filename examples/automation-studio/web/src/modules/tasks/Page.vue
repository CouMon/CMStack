<script setup lang="ts">
import { onMounted, ref } from 'vue'
import CmButton from '@cmvue/ui/button'
import CmField from '@cmvue/ui/field'
import { api } from '../../api'
import type { components } from '../../generated/schema'
const rows = ref<components['schemas']['JobOut'][]>([]), schedules = ref<components['schemas']['ScheduleOut'][]>([])
const handlers = ref<string[]>([]), handler = ref('tasks.echo'), payload = ref('{}'), priority = ref(0), delay = ref(0), interval = ref(60)
const error = ref(''), message = ref(''), offset = ref(0), next = ref<number | null>(null), busy = ref(false)
async function load() {
  const result = await api.GET('/api/v1/automation/tasks/jobs', { params: { query: { offset: offset.value } } })
  if (result.data) { rows.value = result.data.items; next.value = result.data.next_offset } else error.value = result.error?.detail ?? 'Unable to load tasks'
  const registered = await api.GET('/api/v1/automation/tasks/handlers'); if (registered.data) handlers.value = registered.data
  const scheduled = await api.GET('/api/v1/automation/tasks/schedules'); if (scheduled.data) schedules.value = scheduled.data.items
}
async function submit(recurring = false) {
  busy.value = true; error.value = ''; message.value = ''
  try {
    const value = JSON.parse(payload.value)
    if (!value || Array.isArray(value) || typeof value !== 'object') throw new Error('Payload must be a JSON object')
    if (recurring) {
      const result = await api.POST('/api/v1/automation/tasks/schedules', { body: { handler: handler.value, payload: value, interval_seconds: interval.value, next_run_at: Date.now()+delay.value*1000 } })
      if (!result.data) throw new Error(result.error?.detail ?? 'Unable to schedule task')
      message.value = 'Schedule created.'
    } else {
      const result = await api.POST('/api/v1/automation/tasks/jobs', { body: { handler: handler.value, payload: value, priority: priority.value, available_at: Date.now()+delay.value*1000, idempotency_key: crypto.randomUUID(), max_attempts:3, timeout_seconds:30 } })
      if (!result.data) throw new Error(result.error?.detail ?? 'Unable to queue task')
      message.value = 'Task queued.'
    }
    await load()
  } catch (e) { error.value = e instanceof Error ? e.message : 'Task failed' } finally { busy.value = false }
}
async function cancel(id: string) {
  const result = await api.POST('/api/v1/automation/tasks/jobs/{job_id}/cancel', { params: { path: { job_id: id } } })
  if (result.data) { message.value = 'Task cancelled.'; await load() } else error.value = result.error?.detail ?? 'Cancellation failed'
}
async function disable(id: string) {
  const result = await api.DELETE('/api/v1/automation/tasks/schedules/{schedule_id}', { params: { path: { schedule_id: id } } })
  if (result.response.ok) { message.value = 'Schedule disabled.'; await load() } else error.value = result.error?.detail ?? 'Disable failed'
}
async function move(value: number) { offset.value=value; await load() }
onMounted(load)
</script>
<template><section><h2>Persistent tasks</h2><p v-if="error" role="alert">{{ error }}</p><p role="status">{{ message }}</p>
<p>Tasks remain queued until an operator starts a worker. Delivery is at least once. Handlers must use the job ID to make effects idempotent.</p>
<form class="card" @submit.prevent="submit(false)">
<CmField id="task-handler" label="Task handler"><select id="task-handler" v-model="handler"><option v-for="name in handlers" :key="name">{{ name }}</option></select></CmField>
<CmField id="task-payload" label="Task payload JSON"><textarea id="task-payload" v-model="payload" required /></CmField>
<CmField id="task-priority" label="Task priority"><input id="task-priority" v-model.number="priority" type="number" min="-100" max="100" /></CmField>
<CmField id="task-delay" label="Delay seconds"><input id="task-delay" v-model.number="delay" type="number" min="0" /></CmField>
<CmButton type="submit" :disabled="busy">Queue task</CmButton>
<CmField id="task-interval" label="Schedule interval seconds"><input id="task-interval" v-model.number="interval" type="number" min="60" /></CmField>
<CmButton :disabled="busy" @click="submit(true)">Create schedule</CmButton></form>
<div class="card"><h3>Jobs</h3><CmButton @click="load">Refresh tasks</CmButton><div class="table-wrap" style="overflow-x:auto;max-width:100%"><table><thead><tr><th>Handler</th><th>Status</th><th>Attempts</th><th>Action</th></tr></thead><tbody><tr v-for="row in rows" :key="row.id"><td>{{ row.handler }}</td><td>{{ row.status }}</td><td>{{ row.attempts }}/{{ row.max_attempts }}</td><td><CmButton v-if="['queued','running'].includes(row.status)" :aria-label="`Cancel task ${row.id}`" @click="cancel(row.id)">Cancel</CmButton></td></tr></tbody></table></div>
<CmButton :disabled="offset===0" @click="move(Math.max(0,offset-20))">Previous tasks</CmButton><CmButton :disabled="next===null" @click="move(next!)">Next tasks</CmButton></div>
<div class="card"><h3>Schedules</h3><ul><li v-for="row in schedules" :key="row.id">{{ row.handler }} every {{ row.interval_seconds }} seconds — {{ row.enabled ? 'Enabled' : 'Disabled' }} <CmButton v-if="row.enabled" :aria-label="`Disable schedule ${row.id}`" @click="disable(row.id)">Disable</CmButton></li></ul></div>
</section></template>
