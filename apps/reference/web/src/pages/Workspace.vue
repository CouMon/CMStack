<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import CmButton from '@cmvue/ui/button'
import CmField from '@cmvue/ui/field'
import { api, setCSRF } from '../api'
import type { components } from '../generated/schema'
type User = components['schemas']['UserOut']
type Item = components['schemas']['ItemOut']
const user = ref<User | null>(null),
  items = ref<Item[]>([]),
  selected = ref<Item | null>(null)
const busy = ref(false),
  initializing = ref(true),
  message = ref(''),
  error = ref('')
const username = ref(''),
  password = ref(''),
  offset = ref(0),
  next = ref<number | null>(null)
const form = reactive({ title: '', description: '', status: 'open' as 'open' | 'done' })
function fail(e: unknown) {
  error.value = e instanceof Error ? e.message : 'Request failed. Please retry.'
}
function requireResult<T>(result: {
  data?: T
  error?: { detail?: string }
  response: Response
}): T {
  if (!result.response.ok) {
    if (result.response.status === 401) user.value = null
    throw new Error(result.error?.detail ?? `Request failed (${result.response.status})`)
  }
  return result.data as T
}
async function load() {
  const data = requireResult(
    await api.GET('/api/v1/items', { params: { query: { limit: 20, offset: offset.value } } }),
  )
  items.value = data.items
  next.value = data.next_offset
}
async function action(fn: () => Promise<void>) {
  busy.value = true
  error.value = ''
  message.value = ''
  try {
    await fn()
  } catch (e) {
    fail(e)
  } finally {
    busy.value = false
  }
}
async function login() {
  await action(async () => {
    const data = requireResult(
      await api.POST('/api/v1/auth/login', {
        body: { username: username.value, password: password.value },
      }),
    )
    password.value = ''
    user.value = data.user
    setCSRF(data.csrf_token)
    await load()
  })
}
async function logout() {
  await action(async () => {
    requireResult(await api.POST('/api/v1/auth/logout'))
    user.value = null
    items.value = []
    selected.value = null
    setCSRF('')
  })
}
function reset() {
  selected.value = null
  form.title = ''
  form.description = ''
  form.status = 'open'
}
async function edit(id: string) {
  await action(async () => {
    const data = requireResult(
      await api.GET('/api/v1/items/{item_id}', { params: { path: { item_id: id } } }),
    )
    selected.value = data
    Object.assign(form, { title: data.title, description: data.description, status: data.status })
  })
}
async function save() {
  await action(async () => {
    if (selected.value)
      requireResult(
        await api.PATCH('/api/v1/items/{item_id}', {
          params: { path: { item_id: selected.value.id } },
          body: { ...form, version: selected.value.version },
        }),
      )
    else requireResult(await api.POST('/api/v1/items', { body: form }))
    reset()
    await load()
    message.value = 'Item saved.'
  })
}
async function remove() {
  if (!selected.value || !window.confirm(`Delete “${selected.value.title}”?`)) return
  await action(async () => {
    requireResult(
      await api.DELETE('/api/v1/items/{item_id}', {
        params: {
          path: { item_id: selected.value!.id },
          query: { version: selected.value!.version },
        },
      }),
    )
    reset()
    await load()
    message.value = 'Item deleted.'
  })
}
async function page(value: number) {
  await action(async () => {
    offset.value = value
    await load()
  })
}
onMounted(async () => {
  try {
    const response = await api.GET('/api/v1/auth/session')
    if (response.response.ok && response.data) {
      user.value = response.data.user
      setCSRF(response.data.csrf_token)
      await load()
    }
  } catch (e) {
    fail(e)
  } finally {
    initializing.value = false
  }
})
</script>
<template>
  <main>
    <header>
      <div>
        <p class="muted">CMStack / CMVue</p>
        <h1>Reference workspace</h1>
      </div>
      <div v-if="user" class="actions">
        <span>{{ user.username }} · {{ user.role }}</span
        ><CmButton :disabled="busy" @click="logout">Sign out</CmButton>
      </div>
    </header>
    <p class="muted">
      A minimal workspace for validating sign-in, ownership, and persistent records.
    </p>
    <p v-if="error" class="notice error" role="alert">{{ error }}</p>
    <p v-if="message" class="notice" role="status">{{ message }}</p>
    <p v-if="initializing" role="status">Loading workspace…</p>
    <form v-else-if="!user" class="card login" @submit.prevent="login">
      <h2>Sign in</h2>
      <p class="muted">Use the account created by the local setup command.</p>
      <CmField id="username" label="Username"
        ><input id="username" v-model="username" autocomplete="username" required maxlength="64"
      /></CmField>
      <CmField id="password" label="Password"
        ><input
          id="password"
          v-model="password"
          type="password"
          autocomplete="current-password"
          required
          maxlength="128"
      /></CmField>
      <CmButton type="submit" variant="primary" :loading="busy">{{
        busy ? 'Signing in…' : 'Sign in'
      }}</CmButton>
    </form>
    <div v-else class="grid">
      <section class="card">
        <div class="toolbar">
          <h2>Your items</h2>
          <CmButton :disabled="busy" @click="reset">New item</CmButton>
        </div>
        <p v-if="!items.length" class="muted">No items yet. Create your first record.</p>
        <div v-else class="table-wrap">
          <table>
            <thead>
              <tr>
                <th scope="col">Title</th>
                <th scope="col">Status</th>
                <th scope="col">Action</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="item in items" :key="item.id">
                <td>{{ item.title }}</td>
                <td>{{ item.status }}</td>
                <td>
                  <CmButton
                    :disabled="busy"
                    :aria-label="`Edit ${item.title}`"
                    @click="edit(item.id)"
                    >Edit</CmButton
                  >
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="actions">
          <CmButton :disabled="busy || offset === 0" @click="page(Math.max(0, offset - 20))"
            >Previous</CmButton
          ><span>Page {{ offset / 20 + 1 }}</span
          ><CmButton :disabled="busy || next === null" @click="page(next!)">Next</CmButton>
        </div>
      </section>
      <form class="card" @submit.prevent="save">
        <h2>{{ selected ? 'Edit item' : 'Create item' }}</h2>
        <CmField id="title" label="Title"
          ><input id="title" v-model="form.title" required maxlength="120"
        /></CmField>
        <CmField id="description" label="Description">
          <textarea id="description" v-model="form.description" maxlength="4096" />
        </CmField>
        <CmField id="status" label="Status"
          ><select id="status" v-model="form.status">
            <option value="open">Open</option>
            <option value="done">Done</option>
          </select></CmField
        >
        <div class="actions">
          <CmButton type="submit" variant="primary" :loading="busy">Save item</CmButton
          ><CmButton v-if="selected" variant="danger" :disabled="busy" @click="remove"
            >Delete item</CmButton
          >
        </div>
      </form>
    </div>
  </main>
</template>
