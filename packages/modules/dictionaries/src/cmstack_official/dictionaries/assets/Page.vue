<script setup lang="ts">
import { onMounted, ref } from 'vue'
import CmButton from '@cmvue/ui/button'
import CmField from '@cmvue/ui/field'
import { api } from '../../api'
import type { components } from '../../generated/schema'
type Category = components['schemas']['CategoryOut']
type Entry = components['schemas']['EntryOut']
const categories = ref<Category[]>([]), rows = ref<Entry[]>([]), offset = ref(0), next = ref<number | null>(null)
const categoryOffset = ref(0), categoryNext = ref<number | null>(null)
const code = ref(''), categoryLabel = ref(''), categoryEnabled = ref(true), editingCategory = ref(false)
const selected = ref(''), category = ref(''), value = ref(''), label = ref(''), order = ref(0), enabled = ref(true)
const error = ref(''), message = ref('')
async function load() {
  const c = await api.GET('/api/v1/system/dictionaries/categories', { params: { query: { offset: categoryOffset.value } } }); if (c.data) { categories.value = c.data.items; categoryNext.value = c.data.next_offset } else error.value = c.error?.detail ?? 'Unable to load categories'
  const r = await api.GET('/api/v1/system/dictionaries/entries', { params: { query: { offset: offset.value, active_only: false } } }); if (r.data) { rows.value = r.data.items; next.value = r.data.next_offset } else error.value = r.error?.detail ?? 'Unable to load entries'
}
function editCategory(row?: Category) { editingCategory.value = !!row; code.value = row?.code ?? ''; categoryLabel.value = row?.label ?? ''; categoryEnabled.value = row?.enabled ?? true }
function edit(row?: Entry) { selected.value = row?.id ?? ''; category.value = row?.category ?? ''; value.value = row?.value ?? ''; label.value = row?.label ?? ''; order.value = row?.order ?? 0; enabled.value = row?.enabled ?? true }
async function saveCategory() {
  const body = { code: code.value, label: categoryLabel.value, enabled: categoryEnabled.value }
  const r = editingCategory.value ? await api.PUT('/api/v1/system/dictionaries/categories/{code}', { params: { path: { code: code.value } }, body }) : await api.POST('/api/v1/system/dictionaries/categories', { body })
  if (r.data) { editCategory(r.data); message.value = 'Category saved.'; await load() } else error.value = r.error?.detail ?? 'Unable to save category'
}
async function save() {
  const body = { category: category.value, value: value.value, label: label.value, order: order.value, enabled: enabled.value }
  const r = selected.value ? await api.PUT('/api/v1/system/dictionaries/entries/{entry_id}', { params: { path: { entry_id: selected.value } }, body }) : await api.POST('/api/v1/system/dictionaries/entries', { body })
  if (r.data) { edit(r.data); message.value = 'Dictionary entry saved.'; await load() } else error.value = r.error?.detail ?? 'Unable to save entry'
}
async function move(n: number) { offset.value = n; await load() }
async function moveCategories(n: number) { categoryOffset.value = n; await load() }
onMounted(load)
</script>
<template><section><h2>Data dictionaries</h2><p v-if="error" role="alert">{{ error }}</p><p role="status">{{ message }}</p>
  <div class="grid"><div class="card"><h3>Categories</h3><CmButton @click="editCategory()">New category</CmButton><table><thead><tr><th>Code</th><th>Label</th><th>Status</th><th>Action</th></tr></thead><tbody><tr v-for="row in categories" :key="row.code"><td>{{ row.code }}</td><td>{{ row.label }}</td><td>{{ row.enabled ? 'Enabled' : 'Disabled' }}</td><td><CmButton :aria-label="`Edit category ${row.code}`" @click="editCategory(row)">Edit</CmButton></td></tr></tbody></table><CmButton :disabled="categoryOffset === 0" @click="moveCategories(Math.max(0, categoryOffset-20))">Previous categories</CmButton><CmButton :disabled="categoryNext === null" @click="moveCategories(categoryNext!)">Next categories</CmButton></div>
  <form class="card" @submit.prevent="saveCategory"><h3>{{ editingCategory ? 'Edit category' : 'Create category' }}</h3><CmField id="dictionary-code" label="Category code"><input id="dictionary-code" v-model="code" :disabled="editingCategory" required /></CmField><CmField id="dictionary-label" label="Category label"><input id="dictionary-label" v-model="categoryLabel" required /></CmField><label><input v-model="categoryEnabled" type="checkbox" /> Category enabled</label><CmButton type="submit">Save category</CmButton></form></div>
  <div class="grid"><div class="card"><h3>Entries</h3><CmButton @click="edit()">New entry</CmButton><table><thead><tr><th>Category</th><th>Value</th><th>Label</th><th>Order</th><th>Action</th></tr></thead><tbody><tr v-for="row in rows" :key="row.id"><td>{{ row.category }}</td><td>{{ row.value }}</td><td>{{ row.label }} {{ row.enabled ? '' : '(disabled)' }}</td><td>{{ row.order }}</td><td><CmButton :aria-label="`Edit entry ${row.value}`" @click="edit(row)">Edit</CmButton></td></tr></tbody></table><CmButton :disabled="offset === 0" @click="move(Math.max(0, offset-20))">Previous entries</CmButton><CmButton :disabled="next === null" @click="move(next!)">Next entries</CmButton></div>
  <form class="card" @submit.prevent="save"><h3>{{ selected ? 'Edit entry' : 'Create entry' }}</h3><CmField id="entry-category" label="Entry category code"><input id="entry-category" v-model="category" required /></CmField><CmField id="entry-value" label="Entry value"><input id="entry-value" v-model="value" required /></CmField><CmField id="entry-label" label="Entry label"><input id="entry-label" v-model="label" required /></CmField><CmField id="entry-order" label="Entry order"><input id="entry-order" v-model.number="order" type="number" required /></CmField><label><input v-model="enabled" type="checkbox" /> Entry enabled</label><CmButton type="submit">Save entry</CmButton></form></div>
</section></template>
