<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import CmButton from '@cmvue/ui/button'
import CmBadge from '@cmvue/ui/badge'
import CmCard from '@cmvue/ui/card'
import CmEmpty from '@cmvue/ui/empty'
import CmDataTable from '@cmvue/ui/data-table'
import CmForm from '@cmvue/ui/form'
import CmFormItem from '@cmvue/ui/form-item'
import CmInput from '@cmvue/ui/input'
import CmSelect from '@cmvue/ui/select'
import CmSwitch from '@cmvue/ui/switch'
import CmToast from '@cmvue/ui/toast'
import { api } from '../../api'
import type { components } from '../../generated/schema'
type Setting = components['schemas']['SettingOut']
type Kind = components['schemas']['SettingCreate']['kind']
const rows = ref<Setting[]>([]), offset = ref(0), pageSize = ref(20), next = ref<number | null>(null), filter = ref('')
const page = computed(() => Math.floor(offset.value / pageSize.value) + 1)
const selected = ref(''), key = ref(''), category = ref('general'), kind = ref<Kind>('string'), sensitive = ref(false), value = ref('')
const error = ref(''), loadError = ref(''), message = ref(''), busy = ref(false), loading = ref(false)
const columns = [
  { key: 'key', label: 'Key' },
  { key: 'category', label: 'Category' },
  { key: 'kind', label: 'Type' },
  { key: 'sensitive', label: 'Storage', value: (row: Setting) => row.sensitive ? 'Secret reference' : 'Plain value', sortable: false },
  { key: 'value', label: 'Value', value: (row: Setting) => row.protected ? 'Protected' : row.value, sortable: false },
  { key: 'actions', label: 'Actions', sortable: false, value: () => '' },
]
let loadSequence = 0
async function load() {
  const sequence = ++loadSequence
  loading.value = true
  try {
    const r = await api.GET('/api/v1/system/configuration', { params: { query: { limit: pageSize.value, offset: offset.value, category: filter.value || undefined } } })
    if (sequence !== loadSequence) return
    if (!r.data) throw new Error(r.error?.detail ?? 'Unable to load configuration')
    rows.value = r.data.items; next.value = r.data.next_offset; loadError.value = ''
  } catch (e) { if (sequence === loadSequence) loadError.value = e instanceof Error ? e.message : 'Unable to load configuration' }
  finally { if (sequence === loadSequence) loading.value = false }
}
function edit(row?: Setting) { selected.value = row?.key ?? ''; key.value = row?.key ?? ''; category.value = row?.category ?? 'general'; kind.value = (row?.kind ?? 'string') as Kind; sensitive.value = row?.sensitive ?? false; value.value = row?.sensitive ? '' : typeof row?.value === 'string' ? row.value : row ? JSON.stringify(row.value) : '' }
function parsed(): components['schemas']['SettingUpdate']['value'] { return sensitive.value ? { env: value.value } : kind.value === 'string' ? value.value : JSON.parse(value.value) }
async function save() {
  busy.value = true
  error.value = ''; message.value = ''
  try {
    const data = parsed()
    const r = selected.value ? await api.PUT('/api/v1/system/configuration/{key}', { params: { path: { key: selected.value } }, body: { value: data } }) : await api.POST('/api/v1/system/configuration', { body: { key: key.value, category: category.value, kind: kind.value, sensitive: sensitive.value, default_value: data } })
    if (!r.data) throw new Error(r.error?.detail ?? 'Unable to save configuration')
    edit(r.data); message.value = 'Configuration saved.'; await load()
  } catch (e) { error.value = e instanceof Error ? e.message : 'Invalid value' }
  finally { busy.value = false }
}
async function reset() { busy.value = true; error.value = ''; message.value = ''; try { const r = await api.POST('/api/v1/system/configuration/{key}/reset', { params: { path: { key: selected.value } } }); if (!r.data) throw new Error(r.error?.detail ?? 'Unable to restore default'); edit(r.data); message.value = 'Default restored.'; await load() } catch (e) { error.value = e instanceof Error ? e.message : 'Unable to restore default' } finally { busy.value = false } }
async function move(value: number) { offset.value = value; await load() }
async function changePage(query: { page: number; pageSize: number }) {
  pageSize.value = query.pageSize
  await move((query.page - 1) * query.pageSize)
}
onMounted(load)
</script>
<template><section class="module-content">
  <CmToast v-if="error" placement="viewport" tone="error" :message="error" @dismiss="error = ''" />
  <CmToast v-if="message" placement="viewport" tone="success" :message="message" @dismiss="message = ''" />
  <div class="module-listing">
    <CmCard title="Settings" description="Sensitive values remain protected by server-side references.">
      <template #header><CmButton @click="edit()">New setting</CmButton></template>
      <CmForm class="filter-form" @submit.prevent="move(0)">
        <CmFormItem id="config-filter" label="Filter category"><CmInput id="config-filter" v-model="filter" /></CmFormItem>
        <CmButton type="submit">Filter</CmButton>
      </CmForm>
      <CmDataTable :rows="rows" :columns="columns" pagination="server" server-query-scope="current-page" search-placeholder="Search this loaded page" :page="page" :page-size="pageSize" :has-next-page="next !== null" @query-change="changePage" :loading="loading" :error="loadError" @retry="load" row-key="key" :selectable="false" storage-key="system-admin.configuration.table" caption="System configuration. Search and sorting apply to the currently loaded page.">
        <template #empty><CmEmpty title="No settings found" description="Add a setting or adjust the category filter." /></template>
        <template #cell="{ row, column, value }">
          <CmBadge v-if="column.key === 'value' && row.protected" tone="warning">Protected</CmBadge>
          <template v-else-if="column.key === 'actions'"><CmButton :aria-label="`Edit ${row.key}`" :disabled="busy" @click="edit(row)">Edit</CmButton></template>
          <template v-else>{{ value }}</template>
        </template>
      </CmDataTable>
    </CmCard>
    <CmCard class="editor-card" :title="selected ? 'Edit setting' : 'Create setting'">
      <CmForm :loading="busy" @submit.prevent="save">
        <div class="form-stack">
          <CmFormItem id="config-key" label="Setting key" required><CmInput id="config-key" v-model="key" :disabled="!!selected" required /></CmFormItem>
          <CmFormItem id="config-category" label="Category" required><CmInput id="config-category" v-model="category" :disabled="!!selected" required /></CmFormItem>
          <CmFormItem id="config-kind" label="Value type" required>
            <CmSelect id="config-kind" v-model="kind" :disabled="!!selected">
              <option value="string">String</option><option value="integer">Integer</option><option value="boolean">Boolean</option><option value="json">JSON</option>
            </CmSelect>
          </CmFormItem>
          <label class="check-row"><CmSwitch v-model="sensitive" :disabled="!!selected" /> Sensitive environment reference</label>
          <p v-if="sensitive" class="muted">Enter an APP_SECRET_* variable name. Configure its secret value on the server.</p>
          <CmFormItem id="config-value" :label="sensitive ? 'Environment reference' : 'Setting value'" required>
            <textarea id="config-value" v-model="value" required />
          </CmFormItem>
          <div class="actions"><CmButton type="submit" :loading="busy">Save setting</CmButton><CmButton v-if="selected" type="button" :loading="busy" @click="reset">Restore default</CmButton></div>
        </div>
      </CmForm>
    </CmCard>
  </div>
</section></template>
