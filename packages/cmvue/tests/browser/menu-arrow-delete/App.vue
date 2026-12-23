<script setup lang="ts">
import { ref } from 'vue'
import CmDataTable from '../../../src/CmDataTable.vue'

const rows = ref(
  Array.from({ length: 24 }, (_, index) => ({ id: index + 1, name: `Sample row ${index + 1}` })),
)
const columns = [{ key: 'name', label: 'Name' }]
const actions = [
  { id: 'edit', label: 'Edit' },
  { id: 'delete', label: 'Delete', danger: true },
]
const lastAction = ref('none')
function onRowAction(action: string, row: { id: number }) {
  lastAction.value = `${action}:${row.id}`
  if (action === 'delete') rows.value = rows.value.filter((item) => item.id !== row.id)
}
</script>

<template>
  <main>
    <div class="app-shell-content" data-testid="app-shell-content">
      <h1>Row action menu keyboard regression</h1>
      <div class="table-viewport" data-testid="table-viewport">
        <CmDataTable
          :rows="rows"
          :columns="columns"
          :row-actions="actions"
          :page-size="50"
          row-key="id"
          caption="Keyboard menu regression"
          @row-action="onRowAction"
        />
      </div>
      <output data-testid="last-action">{{ lastAction }}</output>
    </div>
  </main>
</template>

<style>
.app-shell-content {
  height: 380px;
  overflow-y: auto;
  padding-top: 360px;
}
.table-viewport {
  min-height: 380px;
}
</style>
