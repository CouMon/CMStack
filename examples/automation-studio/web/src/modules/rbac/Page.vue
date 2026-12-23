<script setup lang="ts">
import { onMounted, ref } from 'vue'
import CmButton from '@cmvue/ui/button'
import CmField from '@cmvue/ui/field'
import { api } from '../../api'
import type { components } from '../../generated/schema'
type Role = components['schemas']['RoleOut']
const rows = ref<Role[]>([]), offset = ref(0), next = ref<number | null>(null), permissions = ref<string[]>([])
const selected = ref(''), name = ref(''), enabled = ref(true), granted = ref<string[]>([]), userId = ref(''), userRoles = ref<string[]>([])
const error = ref(''), message = ref(''), busy = ref(false)
async function load() {
  const r = await api.GET('/api/v1/system/rbac/roles', { params: { query: { offset: offset.value } } })
  if (r.data) { rows.value = r.data.items; next.value = r.data.next_offset } else error.value = r.error?.detail ?? 'Unable to load roles'
  const p = await api.GET('/api/v1/system/rbac/permissions')
  if (p.data) permissions.value = p.data.permissions
}
async function edit(row?: Role) {
  selected.value = row?.id ?? ''; name.value = row?.name ?? ''; enabled.value = row?.enabled ?? true; granted.value = []
  if (row) { const r = await api.GET('/api/v1/system/rbac/roles/{role_id}/permissions', { params: { path: { role_id: row.id } } }); if (r.data) granted.value = r.data.permissions; else error.value = r.error?.detail ?? 'Unable to load grants' }
}
async function save() {
  busy.value = true; error.value = ''; message.value = ''
  const body = { name: name.value, enabled: enabled.value }
  const r = selected.value ? await api.PATCH('/api/v1/system/rbac/roles/{role_id}', { params: { path: { role_id: selected.value } }, body }) : await api.POST('/api/v1/system/rbac/roles', { body })
  if (r.data) { selected.value = r.data.id; message.value = 'Role saved.'; await load() } else error.value = r.error?.detail ?? 'Unable to save role'
  busy.value = false
}
async function saveGrants() {
  const r = await api.PUT('/api/v1/system/rbac/roles/{role_id}/permissions', { params: { path: { role_id: selected.value } }, body: { permissions: granted.value } })
  if (r.data) message.value = 'Permissions applied.'; else error.value = r.error?.detail ?? 'Unable to assign permissions'
}
async function loadUser() {
  const r = await api.GET('/api/v1/system/rbac/users/{user_id}/roles', { params: { path: { user_id: userId.value } } })
  if (r.data) userRoles.value = r.data.role_ids; else error.value = r.error?.detail ?? 'Unable to load assignments'
}
async function saveUser() {
  const r = await api.PUT('/api/v1/system/rbac/users/{user_id}/roles', { params: { path: { user_id: userId.value } }, body: { role_ids: userRoles.value } })
  if (r.data) message.value = 'User roles applied.'; else error.value = r.error?.detail ?? 'Unable to assign roles'
}
async function move(value: number) { offset.value = value; await load() }
onMounted(load)
</script>
<template>
  <section><h2>Roles and permissions</h2><p v-if="error" role="alert">{{ error }}</p><p role="status">{{ message }}</p>
    <div class="grid"><div class="card"><CmButton @click="edit()">New role</CmButton>
      <table><thead><tr><th>Role</th><th>Status</th><th>Action</th></tr></thead><tbody><tr v-for="row in rows" :key="row.id"><td>{{ row.name }}</td><td>{{ row.enabled ? 'Enabled' : 'Disabled' }}</td><td><CmButton :aria-label="`Edit ${row.name}`" @click="edit(row)">Edit</CmButton></td></tr></tbody></table>
      <CmButton :disabled="offset === 0" @click="move(Math.max(0, offset-20))">Previous</CmButton><CmButton :disabled="next === null" @click="move(next!)">Next</CmButton>
    </div><div class="card"><form @submit.prevent="save"><h3>{{ selected ? 'Edit role' : 'Create role' }}</h3>
      <CmField id="role-name" label="Role name"><input id="role-name" v-model="name" required maxlength="80" /></CmField><label><input v-model="enabled" type="checkbox" /> Enabled</label><CmButton type="submit" :loading="busy">Save role</CmButton>
    </form><form v-if="selected" @submit.prevent="saveGrants"><fieldset><legend>Registered permissions</legend><label v-for="permission in permissions" :key="permission"><input v-model="granted" type="checkbox" :value="permission" /> {{ permission }}</label></fieldset><CmButton type="submit">Apply permissions</CmButton></form></div></div>
    <form class="card" @submit.prevent="saveUser"><h3>User role bindings</h3><p>Copy the user ID from the Users list. Multiple roles are supported.</p>
      <CmField id="binding-user" label="User ID"><input id="binding-user" v-model="userId" required /></CmField><CmButton @click="loadUser">Load bindings</CmButton>
      <fieldset><legend>Roles on this page</legend><label v-for="role in rows" :key="role.id"><input v-model="userRoles" type="checkbox" :value="role.id" /> {{ role.name }}</label></fieldset><CmButton type="submit">Apply user roles</CmButton>
    </form>
  </section>
</template>
