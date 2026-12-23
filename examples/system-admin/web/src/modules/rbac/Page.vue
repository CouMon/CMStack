<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import CmButton from '@cmvue/ui/button'
import CmBadge from '@cmvue/ui/badge'
import CmCard from '@cmvue/ui/card'
import CmEmpty from '@cmvue/ui/empty'
import CmCheckbox from '@cmvue/ui/checkbox'
import CmDataTable from '@cmvue/ui/data-table'
import CmForm from '@cmvue/ui/form'
import CmFormItem from '@cmvue/ui/form-item'
import CmInput from '@cmvue/ui/input'
import CmToast from '@cmvue/ui/toast'
import { api } from '../../api'
import type { components } from '../../generated/schema'
type Role = components['schemas']['RoleOut']
const rows = ref<Role[]>([]), offset = ref(0), pageSize = ref(20), next = ref<number | null>(null), permissions = ref<string[]>([])
const page = computed(() => Math.floor(offset.value / pageSize.value) + 1)
const selected = ref(''), name = ref(''), enabled = ref(true), granted = ref<string[]>([]), userId = ref(''), userRoles = ref<string[]>([])
const error = ref(''), loadError = ref(''), message = ref(''), busy = ref(false), loading = ref(false), assignmentLoading = ref(false), assignmentsLoaded = ref(false)
const permissionGroups = computed(() => [...new Set(permissions.value.map(permission => permission.split('.')[0]))].map(group => ({ group, items: permissions.value.filter(permission => permission.startsWith(`${group}.`)) })))
const roleGroups = computed(() => [...new Set(rows.value.map(role => role.name.split(/[._-]/)[0]))].map(group => ({ group, items: rows.value.filter(role => role.name.startsWith(group)) })))
const columns = [
  { key: 'name', label: 'Role name' },
  { key: 'enabled', label: 'Status', value: (row: Role) => row.enabled, format: (value: unknown) => value ? 'Enabled' : 'Disabled' },
  { key: 'actions', label: 'Actions', sortable: false, value: () => '' },
]
let loadSequence = 0
async function load() {
  const sequence = ++loadSequence
  loading.value = true
  try {
    const [roles, catalog] = await Promise.all([
      api.GET('/api/v1/system/rbac/roles', { params: { query: { limit: pageSize.value, offset: offset.value } } }),
      api.GET('/api/v1/system/rbac/permissions'),
    ])
    if (sequence !== loadSequence) return
    if (roles.data) { rows.value = roles.data.items; next.value = roles.data.next_offset } else throw new Error(roles.error?.detail ?? 'Unable to load roles')
    if (catalog.data) { permissions.value = catalog.data.permissions; loadError.value = '' } else throw new Error(catalog.error?.detail ?? 'Unable to load permissions')
  } catch (e) { if (sequence === loadSequence) loadError.value = e instanceof Error ? e.message : 'Unable to load roles and permissions' }
  finally { if (sequence === loadSequence) loading.value = false }
}
async function edit(row?: Role) {
  selected.value = row?.id ?? ''; name.value = row?.name ?? ''; enabled.value = row?.enabled ?? true; granted.value = []
  error.value = ''; message.value = ''
  if (row) {
    try {
      const r = await api.GET('/api/v1/system/rbac/roles/{role_id}/permissions', { params: { path: { role_id: row.id } } })
      if (!r.data) throw new Error(r.error?.detail ?? 'Unable to load grants')
      granted.value = r.data.permissions
    } catch (e) {
      selected.value = ''
      error.value = e instanceof Error ? e.message : 'Unable to load grants'
    }
  }
}
async function save() {
  busy.value = true; error.value = ''; message.value = ''
  try {
    const body = { name: name.value, enabled: enabled.value }
    const r = selected.value ? await api.PATCH('/api/v1/system/rbac/roles/{role_id}', { params: { path: { role_id: selected.value } }, body }) : await api.POST('/api/v1/system/rbac/roles', { body })
    if (!r.data) throw new Error(r.error?.detail ?? 'Unable to save role')
    selected.value = r.data.id; message.value = 'Role saved.'; await load()
  } catch (e) { error.value = e instanceof Error ? e.message : 'Unable to save role' }
  finally { busy.value = false }
}
async function saveGrants() {
  busy.value = true; error.value = ''; message.value = ''
  try {
    const r = await api.PUT('/api/v1/system/rbac/roles/{role_id}/permissions', { params: { path: { role_id: selected.value } }, body: { permissions: granted.value } })
    if (!r.data) throw new Error(r.error?.detail ?? 'Unable to assign permissions')
    message.value = 'Permissions applied.'
  } catch (e) { error.value = e instanceof Error ? e.message : 'Unable to assign permissions' }
  finally { busy.value = false }
}
async function loadUser() {
  assignmentsLoaded.value = false; assignmentLoading.value = true; error.value = ''; message.value = ''
  try {
    const r = await api.GET('/api/v1/system/rbac/users/{user_id}/roles', { params: { path: { user_id: userId.value } } })
    if (!r.data) throw new Error(r.error?.detail ?? 'Unable to load assignments')
    userRoles.value = r.data.role_ids; assignmentsLoaded.value = true
  } catch (e) { error.value = e instanceof Error ? e.message : 'Unable to load assignments' }
  finally { assignmentLoading.value = false }
}
async function saveUser() {
  if (!assignmentsLoaded.value) return
  busy.value = true; error.value = ''; message.value = ''
  try {
    const r = await api.PUT('/api/v1/system/rbac/users/{user_id}/roles', { params: { path: { user_id: userId.value } }, body: { role_ids: userRoles.value } })
    if (!r.data) throw new Error(r.error?.detail ?? 'Unable to assign roles')
    message.value = 'User roles applied.'
  } catch (e) { error.value = e instanceof Error ? e.message : 'Unable to assign roles' }
  finally { busy.value = false }
}
watch(userId, () => { assignmentsLoaded.value = false; userRoles.value = [] })
async function changePage(query: { page: number; pageSize: number }) {
  pageSize.value = query.pageSize
  offset.value = (query.page - 1) * query.pageSize
  await load()
}
onMounted(load)
</script>
<template>
  <section class="module-content">
    <CmToast v-if="error" placement="viewport" tone="error" :message="error" @dismiss="error = ''" />
    <CmToast v-if="message" placement="viewport" tone="success" :message="message" @dismiss="message = ''" />
    <div class="module-listing">
      <CmCard title="Roles" description="Manage role definitions and registered permissions.">
        <template #header><CmButton @click="edit()">New role</CmButton></template>
        <CmDataTable :rows="rows" :columns="columns" pagination="server" server-query-scope="current-page" search-placeholder="Search this loaded page" :page="page" :page-size="pageSize" :has-next-page="next !== null" @query-change="changePage" :loading="loading" :error="loadError" @retry="load" row-key="id" :selectable="false" storage-key="system-admin.rbac.roles" caption="Roles. Search and sorting apply to the currently loaded page.">
          <template #empty><CmEmpty title="No roles found" description="Create a role to define workspace access." /></template>
          <template #cell="{ row, column, value }">
            <CmBadge v-if="column.key === 'enabled'" :tone="row.enabled ? 'success' : 'neutral'">{{ row.enabled ? 'Enabled' : 'Disabled' }}</CmBadge>
            <template v-else-if="column.key === 'actions'"><CmButton :aria-label="`Edit ${row.name}`" :disabled="busy" @click="edit(row)">Edit</CmButton></template>
            <template v-else>{{ value }}</template>
          </template>
        </CmDataTable>
      </CmCard>
      <CmCard :title="selected ? 'Edit role' : 'Create role'">
        <CmForm :loading="busy" @submit.prevent="save">
          <div class="form-stack">
            <CmFormItem id="role-name" label="Role name" required><CmInput id="role-name" v-model="name" required maxlength="80" /></CmFormItem>
            <label class="check-row"><CmCheckbox v-model="enabled" /> Enabled</label>
            <CmButton type="submit" :loading="busy">Save role</CmButton>
          </div>
        </CmForm>
        <CmForm v-if="selected" class="form-stack form-divider" :loading="busy" @submit.prevent="saveGrants">
          <fieldset v-for="group in permissionGroups" :key="group.group" class="option-list permission-group"><legend>{{ group.group }}</legend>
            <label v-for="permission in group.items" :key="permission" class="check-row"><CmCheckbox v-model="granted" :value="permission" /> {{ permission }}</label>
          </fieldset>
          <CmButton type="submit" :disabled="busy" :loading="busy">Apply permissions</CmButton>
        </CmForm>
      </CmCard>
    </div>
    <CmCard title="User role bindings" description="Copy the user ID from the Users list. Multiple roles are supported.">
      <CmForm class="form-stack" @submit.prevent="saveUser">
        <CmFormItem id="binding-user" label="User ID" required><CmInput id="binding-user" v-model="userId" required /></CmFormItem>
        <div class="actions"><CmButton type="button" :disabled="busy || !userId" :loading="assignmentLoading" @click="loadUser">Load bindings</CmButton><CmButton type="submit" :disabled="busy || !assignmentsLoaded" :loading="busy">Apply user roles</CmButton></div>
        <p v-if="!assignmentsLoaded" class="muted" role="status">Load this user’s current role assignments before applying changes.</p>
        <template v-if="assignmentsLoaded">
          <fieldset v-for="group in roleGroups" :key="group.group" class="option-list permission-group"><legend>{{ group.group }} roles</legend>
            <label v-for="role in group.items" :key="role.id" class="check-row"><CmCheckbox v-model="userRoles" :value="role.id" /> {{ role.name }}</label>
          </fieldset>
        </template>
      </CmForm>
    </CmCard>
  </section>
</template>
