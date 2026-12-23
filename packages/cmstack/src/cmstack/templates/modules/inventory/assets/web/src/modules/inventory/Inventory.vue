<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import CmButton from '@cmvue/ui/button'
import CmField from '@cmvue/ui/field'
import { api, userRole } from '../../api'
import type { components } from '../../generated/schema'
type Stock = components['schemas']['StockOut']
const items = ref<Stock[]>([]), selected = ref<Stock | null>(null), busy = ref(false)
const offset = ref(0), next = ref<number | null>(null), message = ref(''), error = ref('')
const form = reactive({ sku: '', name: '', quantity: 0 })
function requireData<T>(result: { data?: T; error?: { detail?: string }; response: Response }): T {
  if (!result.response.ok) throw new Error(result.error?.detail ?? `Request failed (${result.response.status})`)
  return result.data as T
}
async function load() {
  const page = requireData(await api.GET('/api/v1/inventory', { params: { query: { limit: 20, offset: offset.value } } }))
  items.value = page.items
  next.value = page.next_offset
}
async function action(fn: () => Promise<void>) {
  busy.value = true
  error.value = ''
  message.value = ''
  try { await fn() } catch (e) { error.value = e instanceof Error ? e.message : 'Request failed' }
  finally { busy.value = false }
}
function reset() { selected.value = null; Object.assign(form, { sku: '', name: '', quantity: 0 }) }
async function edit(item: Stock) {
  await action(async () => {
    const row = requireData(await api.GET('/api/v1/inventory/{item_id}', { params: { path: { item_id: item.id } } }))
    selected.value = row
    Object.assign(form, { sku: row.sku, name: row.name, quantity: row.quantity })
  })
}
async function save() {
  await action(async () => {
    if (selected.value) requireData(await api.PATCH('/api/v1/inventory/{item_id}', {
      params: { path: { item_id: selected.value.id } }, body: { ...form, version: selected.value.version } }))
    else requireData(await api.POST('/api/v1/inventory', { body: { ...form } }))
    reset()
    await load()
    message.value = 'Stock saved.'
  })
}
async function remove() {
  const row = selected.value
  if (!row || !window.confirm(`Delete ${row.sku}?`)) return
  await action(async () => {
    requireData(await api.DELETE('/api/v1/inventory/{item_id}', { params: { path: { item_id: row.id }, query: { version: row.version } } }))
    reset()
    await load()
    message.value = 'Stock deleted.'
  })
}
async function page(value: number) { await action(async () => { offset.value = value; await load() }) }
onMounted(() => action(load))
</script>
<template>
  <section aria-labelledby="inventory-title">
    <h2 id="inventory-title">Inventory</h2>
    <p v-if="message" role="status">{{ message }}</p><p v-if="error" role="alert">{{ error }}</p>
    <div class="grid">
      <section class="card" aria-label="Stock list">
        <CmButton v-if="userRole === 'admin'" :disabled="busy" @click="reset">New stock</CmButton>
        <div class="table-wrap"><table>
          <thead><tr><th scope="col">SKU</th><th scope="col">Name</th><th scope="col">Quantity</th><th scope="col">Action</th></tr></thead>
          <tbody><tr v-for="item in items" :key="item.id"><td>{{ item.sku }}</td><td>{{ item.name }}</td><td>{{ item.quantity }}</td><td><CmButton :disabled="busy" :aria-label="`Edit ${item.sku}`" @click="edit(item)">Edit</CmButton></td></tr></tbody>
        </table></div>
        <p v-if="!items.length && !busy">No stock items.</p>
        <div class="actions"><CmButton :disabled="busy || offset === 0" @click="page(Math.max(0, offset - 20))">Previous</CmButton><span>Page {{ offset / 20 + 1 }}</span><CmButton :disabled="busy || next === null" @click="page(next!)">Next</CmButton></div>
      </section>
      <form v-if="userRole === 'admin'" class="card" @submit.prevent="save" :aria-busy="busy">
        <h3>{{ selected ? 'Edit stock' : 'Create stock' }}</h3>
        <CmField id="sku" label="SKU"><input id="sku" v-model="form.sku" required maxlength="64" pattern="[A-Za-z0-9_.-]+" /></CmField>
        <CmField id="stock-name" label="Name"><input id="stock-name" v-model="form.name" required maxlength="120" /></CmField>
        <CmField id="quantity" label="Quantity"><input id="quantity" v-model.number="form.quantity" type="number" min="0" max="2147483647" step="1" required /></CmField>
        <div class="actions"><CmButton type="submit" :loading="busy">Save stock</CmButton><CmButton v-if="selected" :disabled="busy" @click="remove">Delete stock</CmButton></div>
      </form>
    </div>
  </section>
</template>
