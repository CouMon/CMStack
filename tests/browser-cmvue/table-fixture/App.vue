<script setup lang="ts">
import { onMounted, ref } from 'vue'
import CmDataTable from '../../../packages/cmvue/src/CmDataTable.vue'

type Row = { id: number; name: string; amount: number }
type Query = {
  page: number
  pageSize: number
  search: string
  filters: Record<string, string>
  sort: { key: string; direction: 'asc' | 'desc' } | null
}

const rows = ref<Row[]>([])
const page = ref(2)
const pageSize = ref(10)
const total = ref<number>()
const sort = ref<{ key: string; direction: 'asc' | 'desc' } | null>(null)
const summaryData = ref<{ amountTotal: number } | null>()
const loading = ref(false)
const error = ref('')
const requestCount = ref(0)
const lastQuery = ref<Query | null>(null)
let latestRequest = 0

const columns = [
  { key: 'name', label: 'Name', sortable: true, filterable: true },
  { key: 'amount', label: 'Amount', sortable: true },
]

async function load(query: Query) {
  const requestId = ++latestRequest
  requestCount.value += 1
  lastQuery.value = query
  loading.value = true
  error.value = ''
  total.value = undefined
  summaryData.value = undefined

  const delay = query.search === 'slow' ? 280 : query.search === 'fast' ? 15 : 100
  await new Promise((resolve) => setTimeout(resolve, delay))
  if (requestId !== latestRequest) return

  if (query.search === 'failure') {
    rows.value = []
    error.value = 'Synthetic query failure'
    loading.value = false
    return
  }

  rows.value = [{ id: requestId, name: `result-${query.search || query.page}`, amount: 10 }]
  total.value = 101
  summaryData.value = { amountTotal: 777 }
  loading.value = false
}

function loadInitial() {
  return load({ page: page.value, pageSize: pageSize.value, search: '', filters: {}, sort: null })
}

onMounted(loadInitial)
</script>

<template>
  <main>
    <h1>Server data table test</h1>
    <button type="button" @click="total = undefined">Remove server total</button>
    <button type="button" @click="summaryData = null">Clear server summary</button>
    <output data-testid="request-count">{{ requestCount }}</output>
    <output data-testid="last-query">{{ JSON.stringify(lastQuery) }}</output>
    <output data-testid="request-state">{{
      loading ? 'loading' : error ? 'error' : 'ready'
    }}</output>
    <CmDataTable
      :rows="rows"
      :columns="columns"
      row-key="id"
      pagination="server"
      :page="page"
      :page-size="pageSize"
      :total="total"
      total-scope="all-matching"
      :summary-data="summaryData"
      :sort="sort"
      :loading="loading"
      :error="error"
      @update:page="page = $event"
      @update:page-size="pageSize = $event"
      @update:sort="sort = $event"
      @query-change="load"
    >
      <template #summary="{ scope, total: summaryTotal, summaryData: aggregate }">
        <output data-testid="summary-value">
          {{
            scope === 'all-matching' ? `${summaryTotal}|${aggregate?.amountTotal}` : 'current-page'
          }}
        </output>
      </template>
    </CmDataTable>
  </main>
</template>
