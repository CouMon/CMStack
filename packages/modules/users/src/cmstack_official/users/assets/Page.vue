<script setup lang="ts">
import { onMounted, ref } from 'vue'
import CmButton from '@cmvue/ui/button'
import CmField from '@cmvue/ui/field'
import { api } from '../../api'
import type { components } from '../../generated/schema'
type User = components['schemas']['ManagedUser']
const rows = ref<User[]>([]), offset = ref(0), next = ref<number | null>(null)
const selected = ref(''), username = ref(''), displayName = ref(''), password = ref(''), disabled = ref(false)
const error = ref(''), message = ref(''), busy = ref(false)
async function load() {
  const r = await api.GET('/api/v1/system/users', { params: { query: { offset: offset.value } } })
  if (r.data) { rows.value = r.data.items; next.value = r.data.next_offset }
  else error.value = r.error?.detail ?? 'Unable to load users'
}
function edit(row?: User) { selected.value = row?.id ?? ''; username.value = row?.username ?? ''; displayName.value = row?.display_name ?? ''; disabled.value = row?.disabled ?? false; password.value = ''; message.value = '' }
async function save() {
  busy.value = true; error.value = ''; message.value = ''
  try {
    const r = selected.value
      ? await api.PATCH('/api/v1/system/users/{user_id}', { params: { path: { user_id: selected.value } }, body: { username: username.value, display_name: displayName.value, disabled: disabled.value } })
      : await api.POST('/api/v1/system/users', { body: { username: username.value, display_name: displayName.value, password: password.value } })
    if (!r.data) throw new Error(r.error?.detail ?? 'Unable to save user')
    edit(r.data); message.value = 'User saved.'; await load()
  } catch (e) { error.value = e instanceof Error ? e.message : 'Request failed' }
  finally { busy.value = false; password.value = '' }
}
async function resetPassword() {
  busy.value = true; error.value = ''; message.value = ''
  const r = await api.POST('/api/v1/system/users/{user_id}/reset-password', { params: { path: { user_id: selected.value } }, body: { password: password.value } })
  password.value = ''; busy.value = false
  if (r.response.ok) message.value = 'Password reset and sessions revoked.'
  else error.value = r.error?.detail ?? 'Password reset failed'
}
async function revoke() {
  const r = await api.POST('/api/v1/system/users/{user_id}/revoke-sessions', { params: { path: { user_id: selected.value } } })
  if (r.response.ok) message.value = 'Sessions revoked.'
  else error.value = r.error?.detail ?? 'Session revocation failed'
}
async function move(value: number) { offset.value = value; await load() }
onMounted(load)
</script>
<template>
  <section><h2>Users</h2><p v-if="error" role="alert">{{ error }}</p><p role="status">{{ message }}</p>
    <div class="grid"><div class="card"><CmButton @click="edit()">New user</CmButton>
      <table><thead><tr><th>Username</th><th>Name</th><th>Status</th><th>Action</th></tr></thead><tbody>
        <tr v-for="row in rows" :key="row.id"><td>{{ row.username }}<details><summary>User ID</summary><code>{{ row.id }}</code></details></td><td>{{ row.display_name }}</td><td>{{ row.disabled ? 'Disabled' : 'Enabled' }}</td><td><CmButton :disabled="row.bootstrap_admin" :aria-label="`Edit ${row.username}`" @click="edit(row)">{{ row.bootstrap_admin ? 'Protected' : 'Edit' }}</CmButton></td></tr>
      </tbody></table><CmButton :disabled="offset === 0" @click="move(Math.max(0, offset - 20))">Previous</CmButton><CmButton :disabled="next === null" @click="move(next!)">Next</CmButton></div>
      <div class="card"><form @submit.prevent="save"><h3>{{ selected ? 'Edit user' : 'Create user' }}</h3>
        <CmField id="user-name" label="Username"><input id="user-name" v-model="username" required maxlength="64" /></CmField>
        <CmField id="user-display" label="Display name"><input id="user-display" v-model="displayName" maxlength="100" /></CmField>
        <CmField v-if="!selected" id="user-password" label="Initial password"><input id="user-password" v-model="password" type="password" autocomplete="new-password" required minlength="12" maxlength="128" /></CmField>
        <label v-if="selected"><input v-model="disabled" type="checkbox" /> Disabled</label>
        <CmButton type="submit" :loading="busy">Save user</CmButton>
      </form><form v-if="selected" @submit.prevent="resetPassword"><h3>Reset password</h3>
        <CmField id="reset-password" label="New password"><input id="reset-password" v-model="password" type="password" autocomplete="new-password" required minlength="12" maxlength="128" /></CmField>
        <CmButton type="submit" :loading="busy">Reset password</CmButton><CmButton @click="revoke">Revoke sessions</CmButton>
      </form></div></div>
  </section>
</template>
