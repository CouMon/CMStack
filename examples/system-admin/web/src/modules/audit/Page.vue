<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import CmBadge from '@cmvue/ui/badge'
import CmButton from '@cmvue/ui/button'
import CmCard from '@cmvue/ui/card'
import CmCheckbox from '@cmvue/ui/checkbox'
import CmEmpty from '@cmvue/ui/empty'
import CmDataTable from '@cmvue/ui/data-table'
import CmForm from '@cmvue/ui/form'
import CmFormItem from '@cmvue/ui/form-item'
import CmInput from '@cmvue/ui/input'
import CmToast from '@cmvue/ui/toast'
import { api } from '../../api'
import type { components } from '../../generated/schema'

type AuditEvent = components['schemas']['EventOut']
const rows = ref<AuditEvent[]>([])
const offset = ref(0)
const pageSize = ref(20)
const page = computed(() => Math.floor(offset.value / pageSize.value) + 1)
const next = ref<number | null>(null)
const action = ref('')
const days = ref(90)
const confirmed = ref(false)
const busy = ref(false), loading = ref(false)
const error = ref(''), loadError = ref('')
const message = ref('')
const dateFormat = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' })
const columns = [
  { key: 'created_at', label: 'Time', value: (row: AuditEvent) => row.created_at, format: (value: unknown) => formatTime(value) },
  { key: 'actor_id', label: 'Actor' },
  { key: 'action', label: 'Action' },
  { key: 'target', label: 'Target' },
  { key: 'changes', label: 'Changes', value: (row: AuditEvent) => JSON.stringify(row.changes), sortable: false },
]

function formatTime(value: unknown) {
  const timestamp = Number(value)
  if (!Number.isFinite(timestamp)) return 'Unknown time'
  const date = new Date(timestamp * 1000)
  return Number.isNaN(date.getTime()) ? 'Unknown time' : dateFormat.format(date)
}

let loadSequence = 0
async function load() {
  const sequence = ++loadSequence
  loading.value = true
  try {
    const result = await api.GET('/api/v1/system/audit', { params: { query: { limit: pageSize.value, offset: offset.value, action: action.value || undefined } } })
    if (sequence !== loadSequence) return
    if (result.data) { rows.value = result.data.items; next.value = result.data.next_offset; loadError.value = '' }
    else loadError.value = result.error?.detail ?? 'Unable to load audit events'
  } catch (e) { if (sequence === loadSequence) loadError.value = e instanceof Error ? e.message : 'Unable to load audit events' }
  finally { if (sequence === loadSequence) loading.value = false }
}

async function move(value: number) {
  offset.value = value
  await load()
}

async function changePage(query: { page: number; pageSize: number }) {
  pageSize.value = query.pageSize
  await move((query.page - 1) * query.pageSize)
}

async function retain() {
  busy.value = true
  error.value = ''
  message.value = ''
  try {
    const result = await api.POST('/api/v1/system/audit/retention', {
      body: { days: days.value, batch_size: 500 },
    })
    if (!result.data) throw new Error(result.error?.detail ?? 'Unable to apply retention')
    message.value = `Removed ${result.data.deleted} expired events.${result.data.more ? ' More remain; repeat to continue.' : ''}`
    confirmed.value = false
    await move(0)
  } catch (e) {
    error.value = e instanceof Error ? e.message : 'Unable to apply retention'
  } finally {
    busy.value = false
  }
}

onMounted(load)
</script>

<template>
  <section class="module-content">
    <CmToast v-if="error" placement="viewport" tone="error" :message="error" @dismiss="error = ''" />
    <CmToast v-if="message" placement="viewport" tone="success" :message="message" @dismiss="message = ''" />
    <div class="module-listing">
      <CmCard title="Operation audit" description="Filter and review recorded system events.">
        <CmForm class="filter-form" @submit.prevent="move(0)">
          <CmFormItem id="audit-filter" label="Filter action">
            <CmInput id="audit-filter" v-model="action" />
          </CmFormItem>
          <CmButton type="submit">Filter events</CmButton>
        </CmForm>
        <CmDataTable
          :rows="rows"
          :columns="columns"
          pagination="server"
          server-query-scope="current-page"
          search-placeholder="Search this loaded page"
          :page="page"
          :page-size="pageSize"
          :has-next-page="next !== null"
          @query-change="changePage"
          :loading="loading"
          :error="loadError"
          @retry="load"
          row-key="id"
          :selectable="false"
          storage-key="system-admin.audit.events"
          caption="Operation audit events. Search and sorting apply to the currently loaded page."
        >
          <template #empty><CmEmpty title="No audit events found" description="Recorded system activity will appear here." /></template>
        </CmDataTable>
      </CmCard>
      <CmCard title="Retention" description="Retention removes old audit events in bounded batches.">
        <CmBadge tone="warning">This operation cannot be undone</CmBadge>
        <p>Delete up to 500 events older than the selected retention period. Repeat the operation if more batches remain.</p>
        <CmForm :loading="busy" @submit.prevent="retain">
          <div class="form-stack">
            <CmFormItem id="audit-days" label="Retention days" required>
              <CmInput id="audit-days" v-model.number="days" type="number" min="7" max="3650" required />
            </CmFormItem>
            <label class="check-row"><CmCheckbox id="audit-retention-confirm" v-model="confirmed" :disabled="busy" /> I understand that expired events will be permanently deleted.</label>
            <CmButton type="submit" :disabled="!confirmed" :loading="busy">Apply retention</CmButton>
          </div>
        </CmForm>
      </CmCard>
    </div>
  </section>
</template>
