<script setup lang="ts">
import { onMounted, ref } from 'vue'
import CmButton from '@cmvue/ui/button'
import CmCard from '@cmvue/ui/card'
import CmEmpty from '@cmvue/ui/empty'
import CmDataTable from '@cmvue/ui/data-table'
import CmForm from '@cmvue/ui/form'
import CmFormItem from '@cmvue/ui/form-item'
import CmInput from '@cmvue/ui/input'
import CmSwitch from '@cmvue/ui/switch'
import CmBadge from '@cmvue/ui/badge'
import CmToast from '@cmvue/ui/toast'
import { api } from '../../api'
import type { components } from '../../generated/schema'
type Menu = components['schemas']['MenuOut']
const rows = ref<Menu[]>([]), loading = ref(false), busy = ref(false), selected = ref<Menu | null>(null), error = ref(''), loadError = ref(''), message = ref('')
const columns = [
  { key: 'label', label: 'Menu label' },
  { key: 'path', label: 'Route' },
  { key: 'permission', label: 'Permission' },
  { key: 'order', label: 'Order', align: 'end' as const },
  { key: 'enabled', label: 'Visibility', value: (row: Menu) => row.enabled, format: (value: unknown) => value ? 'Visible' : 'Hidden' },
  { key: 'actions', label: 'Actions', sortable: false, value: () => '' },
]
async function load() { loading.value = true; try { const r = await api.GET('/api/v1/system/menus/manage'); if (r.data) { rows.value = r.data; loadError.value = '' } else loadError.value = r.error?.detail ?? 'Unable to load menus' } catch (e) { loadError.value = e instanceof Error ? e.message : 'Unable to load menus' } finally { loading.value = false } }
async function save() {
  if (!selected.value) return
  busy.value = true; error.value = ''; message.value = ''
  try {
    const m = selected.value
    const r = await api.PUT('/api/v1/system/menus/{name}', { params: { path: { name: m.name } }, body: { label: m.label, order: m.order, enabled: m.enabled } })
    if (!r.data) throw new Error(r.error?.detail ?? 'Unable to save menu')
    message.value = 'Menu saved. Refresh navigation to see changes.'; selected.value = null; await load()
  } catch (e) { error.value = e instanceof Error ? e.message : 'Unable to save menu' }
  finally { busy.value = false }
}

onMounted(load)
</script>
<template><section class="module-content">
  <CmToast v-if="error" placement="viewport" tone="error" :message="error" @dismiss="error = ''" />
  <CmToast v-if="message" placement="viewport" tone="success" :message="message" @dismiss="message = ''" />
  <div class="module-listing">
    <CmCard title="Navigation menus" description="Visibility and required permissions remain enforced by the server.">
      <CmDataTable :rows="rows" :columns="columns" :loading="loading" :error="loadError" @retry="load" row-key="name" :selectable="false" storage-key="system-admin.menus.table" caption="Configured menus">
        <template #empty><CmEmpty title="No navigation menus found" description="Menus available to this application appear here." /></template>
        <template #cell="{ row, column, value }">
          <CmBadge v-if="column.key === 'enabled'" :tone="row.enabled ? 'success' : 'neutral'">{{ row.enabled ? 'Visible' : 'Hidden' }}</CmBadge>
          <template v-else-if="column.key === 'actions'"><CmButton :aria-label="`Edit ${row.name}`" :disabled="busy" @click="selected = { ...row }">Edit</CmButton></template>
          <template v-else>{{ value }}</template>
        </template>
      </CmDataTable>
    </CmCard>
    <CmCard v-if="selected" class="editor-card" title="Edit menu" description="Refresh navigation to apply menu changes.">
      <CmForm :loading="busy" @submit.prevent="save">
        <div class="form-stack">
          <CmFormItem id="menu-label" label="Menu label" required><CmInput id="menu-label" v-model="selected.label" required maxlength="80" /></CmFormItem>
          <CmFormItem id="menu-order" label="Menu order" required><CmInput id="menu-order" v-model.number="selected.order" type="number" min="-10000" max="10000" required /></CmFormItem>
          <label class="check-row"><CmSwitch v-model="selected.enabled" /> Visible</label>
          <div class="actions"><CmButton type="submit" :loading="busy">Save menu</CmButton><CmButton v-if="selected" type="button" :disabled="busy" variant="secondary" @click="selected = null">Cancel</CmButton></div>
        </div>
      </CmForm>
    </CmCard>
  </div>
</section></template>
