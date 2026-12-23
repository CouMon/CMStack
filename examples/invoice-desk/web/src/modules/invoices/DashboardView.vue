<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { RouterLink } from 'vue-router'
import CmStatCard from '@cmvue/ui/stat-card'
import CmCard from '@cmvue/ui/card'
import CmErrorState from '@cmvue/ui/error-state'
import CmButton from '@cmvue/ui/button'
import CmPageHeader from '@cmvue/ui/page-header'
import { api } from '../../api'
import type { InvoicesRecord } from '../../../../sdk/src/invoices'
import { formatInvoiceCents } from './money'

const records = ref<InvoicesRecord[]>([])
const nextOffset = ref<number | null>(null)
const loading = ref(false)
const error = ref('')

const loadedSubtotal = computed(
  () => records.value.reduce((total, record) => total + record.amount_cents, 0),
)
const paidOnPage = computed(() => records.value.filter(record => record.paid).length)
const overdueOnPage = computed(() => {
  const today = new Date().toISOString().slice(0, 10)
  return records.value.filter(
    record => !record.paid && record.due_date !== null && record.due_date < today,
  ).length
})

async function load() {
  loading.value = true
  error.value = ''
  try {
    const result = await api.GET('/api/v1/invoices', {
      params: { query: { limit: 20, offset: 0, overdue: false } },
    })
    if (!result.data) {
      throw new Error(result.error?.detail ?? `Request failed (${result.response.status})`)
    }
    records.value = result.data.items
    nextOffset.value = result.data.next_offset
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : 'Could not load invoices'
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <section class="dashboard" aria-label="Invoice overview" :aria-busy="loading">
    <CmPageHeader
      eyebrow="Overview"
      title="Invoice workspace"
      description="A quick view of the invoices returned on the first page."
    />

    <CmErrorState
      v-if="error"
      title="Invoice overview unavailable"
      :description="error"
      :retrying="loading"
      @retry="load"
    />

    <div v-else class="dashboard__stats">
      <CmStatCard
        label="Invoices on this page"
        :value="String(records.length)"
        detail="First page returned by the API"
      />
      <CmStatCard
        label="Paid on this page"
        :value="String(paidOnPage)"
        detail="Among the invoices shown here"
      />
      <CmStatCard
        label="Current-page subtotal"
        :value="formatInvoiceCents(loadedSubtotal)"
        detail="Displayed using the configured currency. All-results total is unavailable."
      />
    </div>

    <CmCard class="dashboard__note" title="Data scope">
      <p>
        This overview summarizes at most 20 API results. It does not represent a total across
        all invoices or all filtered results.
      </p>
      <p v-if="nextOffset !== null">
        More records are available in the invoice register.
        <RouterLink to="/invoices">Open the register</RouterLink>.
      </p>
      <p v-else>
        {{ overdueOnPage }} overdue invoice{{ overdueOnPage === 1 ? '' : 's' }} appear on this
        page, based on the dates returned by the API.
      </p>
      <CmButton type="button" :loading="loading" @click="load">Refresh overview</CmButton>
    </CmCard>
  </section>
</template>

<style scoped>
.dashboard {
  display: grid;
  gap: var(--cm-space-6, 1.5rem);
}

.dashboard__stats {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: var(--cm-space-4, 1rem);
}

.dashboard__note p {
  margin-block: 0 0.85rem;
}

@media (max-width: 48rem) {
  .dashboard__stats {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
