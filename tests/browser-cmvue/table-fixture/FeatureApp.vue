<script setup lang="ts">
import { computed, ref } from 'vue'
import CmDataTable from '../../../packages/cmvue/src/CmDataTable.vue'

type Row = { id: number; name: string; team: string; amount: number }

const virtualMode = window.location.search.includes('virtual=1')
const rows = ref<Row[]>(
  Array.from({ length: 60 }, (_, index) => ({
    id: index + 1,
    name: `Person ${String(index + 1).padStart(2, '0')}`,
    team: index % 2 ? 'Design' : 'Engineering',
    amount: (index + 1) * 100,
  })),
)
const page = ref(1)
const pageSize = ref(virtualMode ? 100 : 10)
const loading = ref(false)
const error = ref('')
const selected = ref<number[]>([])
const actionResult = ref('')
const columns = [
  { key: 'name', label: 'Name', sortable: true, filterable: true, width: 180 },
  { key: 'team', label: 'Team', sortable: true, filterable: true, width: 140 },
  { key: 'amount', label: 'Amount', sortable: true, width: 120 },
]
const visibleNames = computed(() => rows.value.map((row) => row.name).join('|'))

function setLoading() {
  loading.value = !loading.value
  if (loading.value) error.value = ''
}
function setError() {
  error.value = error.value ? '' : 'Synthetic table error'
  if (error.value) loading.value = false
}
</script>

<template>
  <main>
    <h1>Data table feature test</h1>
    <button type="button" @click="setLoading">Toggle loading</button>
    <button type="button" @click="setError">Toggle error</button>
    <output data-testid="selected-keys">{{ selected.join(',') }}</output>
    <output data-testid="action-result">{{ actionResult }}</output>
    <output data-testid="visible-names">{{ visibleNames }}</output>
    <CmDataTable
      :rows="rows"
      :columns="columns"
      row-key="id"
      caption="People"
      :page="page"
      :page-size="pageSize"
      :page-size-options="[10, 20]"
      :loading="loading"
      :error="error"
      :virtual="virtualMode"
      storage-key="cmvue-table-feature-test"
      :row-actions="[
        { id: 'open', label: 'Open record' },
        { id: 'archive', label: 'Archive', danger: true },
      ]"
      @update:page="page = $event"
      @update:page-size="pageSize = $event"
      @selection-change="(keys) => (selected = keys as number[])"
      @row-action="(action, row) => (actionResult = `${action}:${row.id}`)"
      @retry="setError"
    >
      <template #actions>
        <button type="button" data-testid="toolbar-action">Create record</button>
      </template>
      <template #batch-actions="{ clear }">
        <button type="button" data-testid="clear-selection" @click="clear">Clear selection</button>
      </template>
    </CmDataTable>
  </main>
</template>
