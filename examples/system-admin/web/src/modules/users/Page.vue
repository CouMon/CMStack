<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import CmDrawer from '@cmvue/ui/drawer'
import CmEmpty from '@cmvue/ui/empty'
import CmButton from '@cmvue/ui/button'
import CmBadge from '@cmvue/ui/badge'
import CmCard from '@cmvue/ui/card'
import CmCheckbox from '@cmvue/ui/checkbox'
import CmDataTable from '@cmvue/ui/data-table'
import CmForm from '@cmvue/ui/form'
import CmFormItem from '@cmvue/ui/form-item'
import CmInput from '@cmvue/ui/input'
import CmToast from '@cmvue/ui/toast'
import { api } from '../../api'
import type { components } from '../../generated/schema'
type User = components['schemas']['ManagedUser']
const rows = ref<User[]>([]),
  offset = ref(0),
  pageSize = ref(20),
  next = ref<number | null>(null)
const page = computed(() => Math.floor(offset.value / pageSize.value) + 1)
const selected = ref(''),
  username = ref(''),
  displayName = ref(''),
  password = ref(''),
  disabled = ref(false)
const error = ref(''),
  loadError = ref(''),
  message = ref(''),
  busy = ref(false),
  loading = ref(false),
  drawerOpen = ref(false)
const columns = [
  { key: 'username', label: 'Username' },
  { key: 'display_name', label: 'Name' },
  {
    key: 'disabled',
    label: 'Status',
    value: (row: User) => row.disabled,
    format: (value: unknown) => (value ? 'Disabled' : 'Active'),
  },
  { key: 'id', label: 'User ID', sortable: false },
  { key: 'actions', label: 'Actions', sortable: false, value: () => '' },
]
let loadSequence = 0
async function load() {
  const sequence = ++loadSequence
  loading.value = true
  try {
    const r = await api.GET('/api/v1/system/users', {
      params: { query: { limit: pageSize.value, offset: offset.value } },
    })
    if (sequence !== loadSequence) return
    if (!r.data) throw new Error(r.error?.detail ?? `Unable to load users (${r.response.status})`)
    rows.value = r.data.items
    next.value = r.data.next_offset
    loadError.value = ''
  } catch (e) {
    if (sequence === loadSequence)
      loadError.value = e instanceof Error ? e.message : 'Unable to load users'
  } finally {
    if (sequence === loadSequence) loading.value = false
  }
}
function edit(row?: User) {
  selected.value = row?.id ?? ''
  username.value = row?.username ?? ''
  displayName.value = row?.display_name ?? ''
  disabled.value = row?.disabled ?? false
  password.value = ''
  message.value = ''
  drawerOpen.value = true
}
async function save() {
  busy.value = true
  error.value = ''
  message.value = ''
  try {
    const r = selected.value
      ? await api.PATCH('/api/v1/system/users/{user_id}', {
          params: { path: { user_id: selected.value } },
          body: {
            username: username.value,
            display_name: displayName.value,
            disabled: disabled.value,
          },
        })
      : await api.POST('/api/v1/system/users', {
          body: {
            username: username.value,
            display_name: displayName.value,
            password: password.value,
          },
        })
    if (!r.data) throw new Error(r.error?.detail ?? 'Unable to save user')
    edit(r.data)
    message.value = 'User saved.'
    drawerOpen.value = false
    await load()
  } catch (e) {
    error.value = e instanceof Error ? e.message : 'Request failed'
  } finally {
    busy.value = false
    password.value = ''
  }
}
async function resetPassword() {
  busy.value = true
  error.value = ''
  message.value = ''
  try {
    const r = await api.POST('/api/v1/system/users/{user_id}/reset-password', {
      params: { path: { user_id: selected.value } },
      body: { password: password.value },
    })
    if (!r.response.ok) throw new Error(r.error?.detail ?? 'Password reset failed')
    message.value = 'Password reset and sessions revoked.'
  } catch (e) {
    error.value = e instanceof Error ? e.message : 'Password reset failed'
  } finally {
    password.value = ''
    busy.value = false
  }
}
async function revoke() {
  busy.value = true
  error.value = ''
  message.value = ''
  try {
    const r = await api.POST('/api/v1/system/users/{user_id}/revoke-sessions', {
      params: { path: { user_id: selected.value } },
    })
    if (!r.response.ok) throw new Error(r.error?.detail ?? 'Session revocation failed')
    message.value = 'Sessions revoked.'
  } catch (e) {
    error.value = e instanceof Error ? e.message : 'Session revocation failed'
  } finally {
    busy.value = false
  }
}
async function changePage(query: { page: number; pageSize: number }) {
  pageSize.value = query.pageSize
  offset.value = (query.page - 1) * query.pageSize
  await load()
}
onMounted(load)
</script>
<template>
  <section class="module-content">
    <CmToast
      v-if="error"
      placement="viewport"
      tone="error"
      :message="error"
      @dismiss="error = ''"
    />
    <CmToast
      v-if="message"
      placement="viewport"
      tone="success"
      :message="message"
      @dismiss="message = ''"
    />
    <div class="module-listing">
      <CmCard title="Users" description="Create accounts and manage active sessions.">
        <template #header><CmButton @click="edit()">New user</CmButton></template>
        <CmDataTable
          :rows="rows"
          :columns="columns"
          pagination="server"
          server-query-scope="current-page"
          search-placeholder="Search this loaded page"
          :page="page"
          :page-size="pageSize"
          :page-size-options="[10, 20, 50, 100]"
          :has-next-page="next !== null"
          @query-change="changePage"
          :error="loadError"
          @retry="load"
          row-key="id"
          :loading="loading"
          :selectable="false"
          storage-key="system-admin.users.table"
          caption="System users. Search and sorting apply to the currently loaded page."
        >
          <template #empty
            ><CmEmpty
              title="No users found"
              description="Create an account to give someone access to this workspace."
          /></template>
          <template #cell="{ row, column, value }">
            <CmBadge
              v-if="column.key === 'disabled'"
              :tone="row.disabled ? 'neutral' : 'success'"
              >{{ row.disabled ? 'Disabled' : 'Active' }}</CmBadge
            >
            <details v-else-if="column.key === 'id'">
              <summary>View ID</summary>
              <code>{{ row.id }}</code>
            </details>
            <template v-else-if="column.key === 'actions'"
              ><CmButton
                :disabled="busy || row.bootstrap_admin"
                :aria-label="`Edit ${row.username}`"
                @click="edit(row)"
                >{{ row.bootstrap_admin ? 'Protected' : 'Edit' }}</CmButton
              ></template
            >
            <template v-else>{{ value }}</template>
          </template>
        </CmDataTable>
      </CmCard>

      <CmDrawer
        v-model="drawerOpen"
        :title="selected ? 'Edit user' : 'Create user'"
        description="User changes are checked by the server."
      >
        <CmCard :title="selected ? 'Edit user' : 'Create user'">
          <CmForm :loading="busy" @submit.prevent="save">
            <div class="form-stack">
              <CmFormItem id="user-name" label="Username" required
                ><CmInput
                  id="user-name"
                  v-model="username"
                  required
                  maxlength="64"
                  autocapitalize="none"
              /></CmFormItem>
              <CmFormItem id="user-display" label="Display name"
                ><CmInput id="user-display" v-model="displayName" maxlength="100"
              /></CmFormItem>
              <CmFormItem
                v-if="!selected"
                id="user-password"
                label="Initial password"
                required
                hint="Use at least 12 characters."
                ><CmInput
                  id="user-password"
                  v-model="password"
                  type="password"
                  autocomplete="new-password"
                  required
                  minlength="12"
                  maxlength="128"
              /></CmFormItem>
              <label v-if="selected" class="check-row"
                ><CmCheckbox v-model="disabled" /> Disabled</label
              >
              <CmButton type="submit" :loading="busy">Save user</CmButton>
            </div>
          </CmForm>
          <CmForm
            v-if="selected"
            class="form-stack form-divider"
            :loading="busy"
            @submit.prevent="resetPassword"
          >
            <h3>Reset password</h3>
            <CmFormItem
              id="reset-password"
              label="New password"
              required
              hint="Use at least 12 characters."
              ><CmInput
                id="reset-password"
                v-model="password"
                type="password"
                autocomplete="new-password"
                required
                minlength="12"
                maxlength="128"
            /></CmFormItem>
            <div class="actions">
              <CmButton type="submit" :loading="busy">Reset password</CmButton
              ><CmButton type="button" :disabled="busy" @click="revoke">Revoke sessions</CmButton>
            </div>
          </CmForm>
        </CmCard>
      </CmDrawer>
    </div>
  </section>
</template>
