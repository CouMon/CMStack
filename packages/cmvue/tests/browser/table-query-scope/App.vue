<script setup lang="ts">
import { ref } from 'vue'
import CmDataTable, { type CmDataTableQuery } from '../../../src/CmDataTable.vue'

const rows = [
  { id: 21, name: 'Gamma', status: 'Open' },
  { id: 22, name: 'Alpha', status: 'Closed' },
  { id: 23, name: 'Beta', status: 'Open' },
]
const columns = [
  { key: 'name', label: 'Name', sortable: true, filterable: true },
  { key: 'status', label: 'Status', sortable: true, filterable: true },
]
const overflowRows = [{ id: 31, first: 'North', second: 'East', third: 'West' }]
const overflowColumns = [
  { key: 'first', label: 'First', width: 260, minWidth: 260 },
  { key: 'second', label: 'Second', width: 260, minWidth: 260 },
  { key: 'third', label: 'Third', width: 260, minWidth: 260 },
]
const page = ref(2)
const pageSize = ref(3)
const latestQuery = ref<CmDataTableQuery | null>(null)
const queryCount = ref(0)
const latestSearch = ref('')
const latestFilters = ref('{}')
const latestSort = ref('null')
function onQueryChange(query: CmDataTableQuery) {
  latestQuery.value = query
  queryCount.value += 1
}
function onFiltersChange(filters: Record<string, string>) {
  latestFilters.value = JSON.stringify(filters)
}
function onSortChange(sort: { key: string; direction: 'asc' | 'desc' } | null) {
  latestSort.value = JSON.stringify(sort)
}
</script>

<template>
  <main>
    <h1>Data table query scope regression</h1>
    <output data-testid="query-count">{{ queryCount }}</output>
    <output data-testid="latest-query">{{ JSON.stringify(latestQuery) }}</output>
    <output data-testid="latest-search">{{ latestSearch }}</output>
    <output data-testid="latest-filters">{{ latestFilters }}</output>
    <output data-testid="latest-sort">{{ latestSort }}</output>
    <CmDataTable
      :rows="rows"
      :columns="columns"
      row-key="id"
      caption="Current API page"
      pagination="server"
      server-query-scope="current-page"
      :page="page"
      :page-size="pageSize"
      :has-next-page="false"
      :total="30"
      total-scope="all-matching"
      :summary-data="{ amount: 123 }"
      @update:page="page = $event"
      @update:page-size="pageSize = $event"
      @update:search="latestSearch = $event"
      @update:filters="onFiltersChange"
      @update:sort="onSortChange"
      @query-change="onQueryChange"
    >
      <template #summary="{ scope }">
        <output data-testid="current-page-summary-scope">{{ scope }}</output>
      </template>
    </CmDataTable>
    <div data-testid="remote-default">
      <CmDataTable
        :rows="rows"
        :columns="columns"
        row-key="id"
        pagination="server"
        @query-change="onQueryChange"
      />
    </div>
    <CmDataTable
      :rows="overflowRows"
      :columns="overflowColumns"
      row-key="id"
      caption="Overflow test table"
      :searchable="false"
      :selectable="false"
    />
  </main>
</template>
