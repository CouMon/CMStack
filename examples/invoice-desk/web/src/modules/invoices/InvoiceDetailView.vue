<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import CmButton from '@cmvue/ui/button'
import CmCard from '@cmvue/ui/card'
import CmDescriptions from '@cmvue/ui/descriptions'
import CmBadge from '@cmvue/ui/badge'
import CmErrorState from '@cmvue/ui/error-state'
import CmPageHeader from '@cmvue/ui/page-header'
import { api, userRole } from '../../api'
import type { InvoicesRecord } from '../../../../sdk/src/invoices'
import { formatInvoiceCents } from './money'

const route = useRoute()
const router = useRouter()
const record = ref<InvoicesRecord | null>(null)
const loading = ref(false)
const error = ref('')
const deleting = ref(false)
const canWrite = computed(() => userRole.value === 'admin')
const id = computed(() => String(route.params.record_id ?? ''))
const descriptions = computed(() => {
  const row = record.value
  if (!row) return []
  return [
    { key: 'number', label: 'Invoice number', value: row.number },
    { key: 'customer', label: 'Customer', value: row.customer },
    { key: 'amount', label: 'Amount', value: formatInvoiceCents(row.amount_cents) },
    { key: 'due-date', label: 'Due date', value: row.due_date ?? 'No due date' },
    { key: 'memo', label: 'Memo', value: row.memo ?? 'No memo' },
    { key: 'version', label: 'Record version', value: row.version },
    {
      key: 'created',
      label: 'Created',
      value: new Date(row.created_at * 1000).toLocaleString(),
    },
    {
      key: 'updated',
      label: 'Last updated',
      value: new Date(row.updated_at * 1000).toLocaleString(),
    },
  ]
})

async function load() {
  loading.value = true
  error.value = ''
  try {
    const result = await api.GET('/api/v1/invoices/{record_id}', {
      params: { path: { record_id: id.value } },
    })
    if (!result.data) {
      throw new Error(result.error?.detail ?? `Request failed (${result.response.status})`)
    }
    record.value = result.data
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : 'Could not load this invoice'
  } finally {
    loading.value = false
  }
}

async function remove() {
  const row = record.value
  if (!row || !canWrite.value || deleting.value) return
  if (!window.confirm(`Delete invoice ${row.number}? This cannot be undone.`)) return

  deleting.value = true
  error.value = ''
  try {
    const result = await api.DELETE('/api/v1/invoices/{record_id}', {
      params: { path: { record_id: row.id }, query: { version: row.version } },
    })
    if (!result.response.ok) {
      throw new Error(result.error?.detail ?? `Request failed (${result.response.status})`)
    }
    await router.replace('/invoices')
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : 'Could not delete this invoice'
  } finally {
    deleting.value = false
  }
}

onMounted(load)
</script>

<template>
  <section class="invoice-detail" aria-label="Invoice details" :aria-busy="loading">
    <CmPageHeader
      eyebrow="Invoice"
      :title="record?.number ?? 'Invoice details'"
      description="Record details returned by the invoice API."
    >
      <template #actions>
        <RouterLink to="/invoices">Back to register</RouterLink>
        <CmButton
          v-if="record && canWrite"
          type="button"
          variant="primary"
          :disabled="loading || deleting"
          @click="router.push(`/invoices/${record.id}/edit`)"
        >
          Edit invoice
        </CmButton>
      </template>
    </CmPageHeader>

    <CmErrorState
      v-if="error"
      title="Invoice unavailable"
      :description="error"
      :retrying="loading"
      @retry="load"
    />

    <CmCard
      v-else-if="record"
      title="Invoice details"
      description="Read from the current session's API."
    >
      <template #header>
        <div class="invoice-detail__status">
          <span>Status</span>
          <CmBadge :tone="record.paid ? 'success' : 'warning'">
            {{ record.paid ? 'Paid' : 'Unpaid' }}
          </CmBadge>
        </div>
      </template>
      <CmDescriptions :items="descriptions" :columns="2" bordered>
        <template #due-date="{ item }">
          <time v-if="record.due_date" :datetime="record.due_date">{{ record.due_date }}</time>
          <span v-else>{{ item.value }}</span>
        </template>
      </CmDescriptions>
      <template v-if="canWrite" #footer>
        <CmButton type="button" variant="danger" :loading="deleting" @click="remove">
          Delete invoice
        </CmButton>
      </template>
    </CmCard>

    <p v-else-if="loading" role="status">Loading invoice…</p>
  </section>
</template>

<style scoped>
.invoice-detail {
  display: grid;
  gap: var(--cm-space-6, 1.5rem);
}

.invoice-detail__status {
  display: flex;
  align-items: center;
  gap: 0.75rem;
  color: var(--cm-text-secondary, var(--cm-text));
}
</style>
