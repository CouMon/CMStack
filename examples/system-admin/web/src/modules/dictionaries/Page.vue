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
import CmSwitch from '@cmvue/ui/switch'
import CmToast from '@cmvue/ui/toast'
import { api } from '../../api'
import type { components } from '../../generated/schema'
type Category = components['schemas']['CategoryOut']
type Entry = components['schemas']['EntryOut']
const categories = ref<Category[]>([]), rows = ref<Entry[]>([]), offset = ref(0), pageSize = ref(20), next = ref<number | null>(null)
const categoryOffset = ref(0), categoryPageSize = ref(20), categoryNext = ref<number | null>(null)
const page = computed(() => Math.floor(offset.value / pageSize.value) + 1)
const categoryPage = computed(() => Math.floor(categoryOffset.value / categoryPageSize.value) + 1)
const code = ref(''), categoryLabel = ref(''), categoryEnabled = ref(true), editingCategory = ref(false)
const selected = ref(''), category = ref(''), value = ref(''), label = ref(''), order = ref(0), enabled = ref(true)
const error = ref(''), loadErrorCategories = ref(''), loadErrorEntries = ref(''), message = ref(''), loadingCategories = ref(false), loadingEntries = ref(false), busyCategory = ref(false), busyEntry = ref(false)
const categoryColumns = [
  { key: 'code', label: 'Code' },
  { key: 'label', label: 'Label' },
  { key: 'enabled', label: 'Status', value: (row: Category) => row.enabled, format: (value: unknown) => value ? 'Enabled' : 'Disabled' },
  { key: 'actions', label: 'Actions', sortable: false, value: () => '' },
]
const entryColumns = [
  { key: 'category', label: 'Category' },
  { key: 'value', label: 'Value' },
  { key: 'label', label: 'Label' },
  { key: 'order', label: 'Order', align: 'end' as const },
  { key: 'enabled', label: 'Status', value: (row: Entry) => row.enabled, format: (value: unknown) => value ? 'Enabled' : 'Disabled' },
  { key: 'actions', label: 'Actions', sortable: false, value: () => '' },
]
let categoryLoadSequence = 0
let entryLoadSequence = 0
async function loadCategories() {
  const sequence = ++categoryLoadSequence
  loadingCategories.value = true
  try {
    const result = await api.GET('/api/v1/system/dictionaries/categories', { params: { query: { limit: categoryPageSize.value, offset: categoryOffset.value } } })
    if (sequence !== categoryLoadSequence) return
    if (!result.data) throw new Error(result.error?.detail ?? 'Unable to load categories')
    categories.value = result.data.items; categoryNext.value = result.data.next_offset; loadErrorCategories.value = ''
  } catch (e) { if (sequence === categoryLoadSequence) loadErrorCategories.value = e instanceof Error ? e.message : 'Unable to load categories' }
  finally { if (sequence === categoryLoadSequence) loadingCategories.value = false }
}
async function loadEntries() {
  const sequence = ++entryLoadSequence
  loadingEntries.value = true
  try {
    const result = await api.GET('/api/v1/system/dictionaries/entries', { params: { query: { limit: pageSize.value, offset: offset.value, active_only: false } } })
    if (sequence !== entryLoadSequence) return
    if (!result.data) throw new Error(result.error?.detail ?? 'Unable to load entries')
    rows.value = result.data.items; next.value = result.data.next_offset; loadErrorEntries.value = ''
  } catch (e) { if (sequence === entryLoadSequence) loadErrorEntries.value = e instanceof Error ? e.message : 'Unable to load entries' }
  finally { if (sequence === entryLoadSequence) loadingEntries.value = false }
}
async function load() { await Promise.all([loadCategories(), loadEntries()]) }
function editCategory(row?: Category) { editingCategory.value = !!row; code.value = row?.code ?? ''; categoryLabel.value = row?.label ?? ''; categoryEnabled.value = row?.enabled ?? true }
function edit(row?: Entry) { selected.value = row?.id ?? ''; category.value = row?.category ?? ''; value.value = row?.value ?? ''; label.value = row?.label ?? ''; order.value = row?.order ?? 0; enabled.value = row?.enabled ?? true }
async function saveCategory() {
  busyCategory.value = true; error.value = ''; message.value = ''
  try {
    const body = { code: code.value, label: categoryLabel.value, enabled: categoryEnabled.value }
    const r = editingCategory.value ? await api.PUT('/api/v1/system/dictionaries/categories/{code}', { params: { path: { code: code.value } }, body }) : await api.POST('/api/v1/system/dictionaries/categories', { body })
    if (!r.data) throw new Error(r.error?.detail ?? 'Unable to save category')
    editCategory(r.data); message.value = 'Category saved.'; await Promise.all([loadCategories(), loadEntries()])
  } catch (e) { error.value = e instanceof Error ? e.message : 'Unable to save category' }
  finally { busyCategory.value = false }
}
async function save() {
  busyEntry.value = true; error.value = ''; message.value = ''
  try {
    const body = { category: category.value, value: value.value, label: label.value, order: order.value, enabled: enabled.value }
    const r = selected.value ? await api.PUT('/api/v1/system/dictionaries/entries/{entry_id}', { params: { path: { entry_id: selected.value } }, body }) : await api.POST('/api/v1/system/dictionaries/entries', { body })
    if (!r.data) throw new Error(r.error?.detail ?? 'Unable to save entry')
    edit(r.data); message.value = 'Dictionary entry saved.'; await loadEntries()
  } catch (e) { error.value = e instanceof Error ? e.message : 'Unable to save entry' }
  finally { busyEntry.value = false }
}
async function changePage(query: { page: number; pageSize: number }) {
  pageSize.value = query.pageSize
  offset.value = (query.page - 1) * query.pageSize
  await loadEntries()
}
async function changeCategoryPage(query: { page: number; pageSize: number }) {
  categoryPageSize.value = query.pageSize
  categoryOffset.value = (query.page - 1) * query.pageSize
  await loadCategories()
}
onMounted(load)
</script>
<template><section class="module-content">
  <CmToast v-if="error" placement="viewport" tone="error" :message="error" @dismiss="error = ''" />
  <CmToast v-if="message" placement="viewport" tone="success" :message="message" @dismiss="message = ''" />
  <div class="module-listing">
    <CmCard title="Categories" description="Maintain dictionary categories and their availability.">
      <template #header><CmButton @click="editCategory()">New category</CmButton></template>
      <CmDataTable :rows="categories" :columns="categoryColumns" pagination="server" server-query-scope="current-page" search-placeholder="Search this loaded page" :page="categoryPage" :page-size="categoryPageSize" :has-next-page="categoryNext !== null" @query-change="changeCategoryPage" :loading="loadingCategories" :error="loadErrorCategories" @retry="loadCategories" row-key="code" :selectable="false" storage-key="system-admin.dictionaries.categories" caption="Dictionary categories. Search and sorting apply to the currently loaded page.">
        <template #empty><CmEmpty title="No categories found" description="Create a category to organize dictionary entries." /></template>
        <template #cell="{ row, column, value }">
          <CmBadge v-if="column.key === 'enabled'" :tone="row.enabled ? 'success' : 'neutral'">{{ row.enabled ? 'Enabled' : 'Disabled' }}</CmBadge>
          <template v-else-if="column.key === 'actions'"><CmButton :aria-label="`Edit category ${row.code}`" :disabled="busyCategory" @click="editCategory(row)">Edit</CmButton></template>
          <template v-else>{{ value }}</template>
        </template>
      </CmDataTable>
    </CmCard>
    <CmCard :title="editingCategory ? 'Edit category' : 'Create category'">
      <CmForm :loading="busyCategory" @submit.prevent="saveCategory">
        <div class="form-stack">
          <CmFormItem id="dictionary-code" label="Category code" required><CmInput id="dictionary-code" v-model="code" :disabled="editingCategory" required maxlength="64" /></CmFormItem>
          <CmFormItem id="dictionary-label" label="Category label" required><CmInput id="dictionary-label" v-model="categoryLabel" required maxlength="100" /></CmFormItem>
          <label class="check-row"><CmSwitch v-model="categoryEnabled" /> Category enabled</label>
          <CmButton type="submit" :loading="busyCategory">Save category</CmButton>
        </div>
      </CmForm>
    </CmCard>
  </div>
  <div class="module-listing">
    <CmCard title="Entries" description="Edit dictionary values and display order.">
      <template #header><CmButton @click="edit()">New entry</CmButton></template>
      <CmDataTable :rows="rows" :columns="entryColumns" pagination="server" server-query-scope="current-page" search-placeholder="Search this loaded page" :page="page" :page-size="pageSize" :has-next-page="next !== null" @query-change="changePage" :loading="loadingEntries" :error="loadErrorEntries" @retry="loadEntries" row-key="id" :selectable="false" storage-key="system-admin.dictionaries.entries" caption="Dictionary entries. Search and sorting apply to the currently loaded page.">
        <template #empty><CmEmpty title="No entries found" description="Create an entry in one of the dictionary categories." /></template>
        <template #cell="{ row, column, value }">
          <CmBadge v-if="column.key === 'enabled'" :tone="row.enabled ? 'success' : 'neutral'">{{ row.enabled ? 'Enabled' : 'Disabled' }}</CmBadge>
          <template v-else-if="column.key === 'actions'"><CmButton :aria-label="`Edit entry ${row.value}`" :disabled="busyEntry" @click="edit(row)">Edit</CmButton></template>
          <template v-else>{{ value }}</template>
        </template>
      </CmDataTable>
    </CmCard>
    <CmCard :title="selected ? 'Edit entry' : 'Create entry'">
      <CmForm :loading="busyEntry" @submit.prevent="save">
        <div class="form-stack">
          <CmFormItem id="entry-category" label="Entry category code" required><CmInput id="entry-category" v-model="category" required /></CmFormItem>
          <CmFormItem id="entry-value" label="Entry value" required><CmInput id="entry-value" v-model="value" required /></CmFormItem>
          <CmFormItem id="entry-label" label="Entry label" required><CmInput id="entry-label" v-model="label" required /></CmFormItem>
          <CmFormItem id="entry-order" label="Entry order" required><CmInput id="entry-order" v-model.number="order" type="number" required /></CmFormItem>
          <label class="check-row"><CmSwitch v-model="enabled" /> Entry enabled</label>
          <CmButton type="submit" :loading="busyEntry">Save entry</CmButton>
        </div>
      </CmForm>
    </CmCard>
  </div>
</section></template>
