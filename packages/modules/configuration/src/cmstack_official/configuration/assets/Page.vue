<script setup lang="ts">
import { onMounted, ref } from 'vue'
import CmButton from '@cmvue/ui/button'
import CmField from '@cmvue/ui/field'
import { api } from '../../api'
import type { components } from '../../generated/schema'
type Setting = components['schemas']['SettingOut']
type Kind = components['schemas']['SettingCreate']['kind']
const rows = ref<Setting[]>([]), offset = ref(0), next = ref<number | null>(null), filter = ref('')
const selected = ref(''), key = ref(''), category = ref('general'), kind = ref<Kind>('string'), sensitive = ref(false), value = ref('')
const error = ref(''), message = ref('')
async function load() { const r = await api.GET('/api/v1/system/configuration', { params: { query: { offset: offset.value, category: filter.value || undefined } } }); if (r.data) { rows.value = r.data.items; next.value = r.data.next_offset } else error.value = r.error?.detail ?? 'Unable to load configuration' }
function edit(row?: Setting) { selected.value = row?.key ?? ''; key.value = row?.key ?? ''; category.value = row?.category ?? 'general'; kind.value = (row?.kind ?? 'string') as Kind; sensitive.value = row?.sensitive ?? false; value.value = row?.sensitive ? '' : typeof row?.value === 'string' ? row.value : row ? JSON.stringify(row.value) : '' }
function parsed(): components['schemas']['SettingUpdate']['value'] { return sensitive.value ? { env: value.value } : kind.value === 'string' ? value.value : JSON.parse(value.value) }
async function save() {
  error.value = ''; message.value = ''
  try {
    const data = parsed()
    const r = selected.value ? await api.PUT('/api/v1/system/configuration/{key}', { params: { path: { key: selected.value } }, body: { value: data } }) : await api.POST('/api/v1/system/configuration', { body: { key: key.value, category: category.value, kind: kind.value, sensitive: sensitive.value, default_value: data } })
    if (!r.data) throw new Error(r.error?.detail ?? 'Unable to save configuration')
    edit(r.data); message.value = 'Configuration saved.'; await load()
  } catch (e) { error.value = e instanceof Error ? e.message : 'Invalid value' }
}
async function reset() { const r = await api.POST('/api/v1/system/configuration/{key}/reset', { params: { path: { key: selected.value } } }); if (r.data) { edit(r.data); message.value = 'Default restored.'; await load() } else error.value = r.error?.detail ?? 'Unable to restore default' }
async function move(value: number) { offset.value = value; await load() }
onMounted(load)
</script>
<template><section><h2>System configuration</h2><p v-if="error" role="alert">{{ error }}</p><p role="status">{{ message }}</p>
  <form @submit.prevent="move(0)"><CmField id="config-filter" label="Filter category"><input id="config-filter" v-model="filter" /></CmField><CmButton type="submit">Filter</CmButton></form>
  <div class="grid"><div class="card"><CmButton @click="edit()">New setting</CmButton><table><thead><tr><th>Key</th><th>Category</th><th>Value</th><th>Action</th></tr></thead><tbody><tr v-for="row in rows" :key="row.key"><td>{{ row.key }}</td><td>{{ row.category }}</td><td>{{ row.protected ? 'Protected' : row.value }}</td><td><CmButton :aria-label="`Edit ${row.key}`" @click="edit(row)">Edit</CmButton></td></tr></tbody></table><CmButton :disabled="offset === 0" @click="move(Math.max(0, offset-20))">Previous</CmButton><CmButton :disabled="next === null" @click="move(next!)">Next</CmButton></div>
  <form class="card" @submit.prevent="save"><h3>{{ selected ? 'Edit setting' : 'Create setting' }}</h3><CmField id="config-key" label="Setting key"><input id="config-key" v-model="key" :disabled="!!selected" required /></CmField><CmField id="config-category" label="Category"><input id="config-category" v-model="category" :disabled="!!selected" required /></CmField><CmField id="config-kind" label="Value type"><select id="config-kind" v-model="kind" :disabled="!!selected"><option>string</option><option>integer</option><option>boolean</option><option>json</option></select></CmField><label><input v-model="sensitive" type="checkbox" :disabled="!!selected" /> Sensitive environment reference</label><p v-if="sensitive">Enter an APP_SECRET_* variable name. Configure its secret value on the server.</p><CmField id="config-value" :label="sensitive ? 'Environment reference' : 'Setting value'"><textarea id="config-value" v-model="value" required /></CmField><CmButton type="submit">Save setting</CmButton><CmButton v-if="selected" @click="reset">Restore default</CmButton></form></div>
</section></template>
