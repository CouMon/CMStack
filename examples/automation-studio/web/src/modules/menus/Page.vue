<script setup lang="ts">
import { onMounted, ref } from 'vue'
import CmButton from '@cmvue/ui/button'
import CmField from '@cmvue/ui/field'
import { api } from '../../api'
import type { components } from '../../generated/schema'
type Menu = components['schemas']['MenuOut']
const rows = ref<Menu[]>([]), selected = ref<Menu | null>(null), error = ref(''), message = ref('')
async function load() { const r = await api.GET('/api/v1/system/menus/manage'); if (r.data) rows.value = r.data; else error.value = r.error?.detail ?? 'Unable to load menus' }
async function save() {
  if (!selected.value) return
  const m = selected.value
  const r = await api.PUT('/api/v1/system/menus/{name}', { params: { path: { name: m.name } }, body: { label: m.label, order: m.order, enabled: m.enabled } })
  if (r.data) { message.value = 'Menu saved. Refresh navigation to see changes.'; await load() } else error.value = r.error?.detail ?? 'Unable to save menu'
}
onMounted(load)
</script>
<template><section><h2>Menus</h2><p v-if="error" role="alert">{{ error }}</p><p role="status">{{ message }}</p>
  <div class="grid"><div class="card"><table><thead><tr><th>Menu</th><th>Route</th><th>Permission</th><th>Action</th></tr></thead><tbody><tr v-for="row in rows" :key="row.name"><td>{{ row.label }}</td><td>{{ row.path }}</td><td>{{ row.permission }}</td><td><CmButton :aria-label="`Edit ${row.name}`" @click="selected = { ...row }">Edit</CmButton></td></tr></tbody></table></div>
  <form v-if="selected" class="card" @submit.prevent="save"><h3>Edit menu</h3><CmField id="menu-label" label="Menu label"><input id="menu-label" v-model="selected.label" required maxlength="80" /></CmField><CmField id="menu-order" label="Menu order"><input id="menu-order" v-model.number="selected.order" type="number" min="-10000" max="10000" required /></CmField><label><input v-model="selected.enabled" type="checkbox" /> Visible</label><CmButton type="submit">Save menu</CmButton></form></div>
</section></template>
