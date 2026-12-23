<script setup lang="ts">
import { onMounted, ref } from 'vue'
import CmButton from '@cmvue/ui/button'
import CmField from '@cmvue/ui/field'
import { api } from '../../api'
import type { components } from '../../generated/schema'
const messages = ref<components['schemas']['MessageOut'][]>([]),
  channels = ref<components['schemas']['ChannelOut'][]>([]),
  deliveries = ref<components['schemas']['DeliveryOut'][]>([])
const recipient = ref(''),
  title = ref(''),
  body = ref(''),
  name = ref(''),
  adapter = ref<'webhook' | 'feishu'>('webhook'),
  urlReference = ref(''),
  tokenReference = ref(''),
  enabled = ref(false),
  channel = ref('')
const error = ref(''),
  message = ref(''),
  unread = ref(false),
  offset = ref(0),
  next = ref<number | null>(null)
async function load() {
  const inbox = await api.GET('/api/v1/automation/notify/messages', {
    params: { query: { unread_only: unread.value, offset: offset.value } },
  })
  if (inbox.data) {
    messages.value = inbox.data.items
    next.value = inbox.data.next_offset
  } else error.value = inbox.error?.detail ?? 'Unable to load messages'
  const targets = await api.GET('/api/v1/automation/notify/channels')
  if (targets.data) channels.value = targets.data.items
  const logs = await api.GET('/api/v1/automation/notify/deliveries')
  if (logs.data) deliveries.value = logs.data.items
}
async function sendMessage() {
  const result = await api.POST('/api/v1/automation/notify/messages', {
    body: { recipient_id: recipient.value, title: title.value, body: body.value },
  })
  if (result.data) {
    message.value = 'Message created.'
    await load()
  } else error.value = result.error?.detail ?? 'Unable to create message'
}
async function markRead(id: string) {
  const result = await api.POST('/api/v1/automation/notify/messages/{message_id}/read', {
    params: { path: { message_id: id } },
  })
  if (result.data) {
    message.value = 'Message marked read.'
    await load()
  } else error.value = result.error?.detail ?? 'Unable to mark read'
}
async function saveChannel() {
  const result = await api.POST('/api/v1/automation/notify/channels', {
    body: {
      name: name.value,
      adapter: adapter.value,
      url_reference: urlReference.value,
      token_reference: tokenReference.value || null,
      enabled: enabled.value,
    },
  })
  if (result.data) {
    channel.value = result.data.id
    message.value = 'Channel created.'
    await load()
  } else error.value = result.error?.detail ?? 'Unable to create channel'
}
async function sendExternal() {
  const result = await api.POST('/api/v1/automation/notify/send', {
    body: {
      channel_id: channel.value,
      title: title.value,
      body: body.value,
      idempotency_key: crypto.randomUUID(),
    },
  })
  if (result.data) {
    message.value = 'Delivery queued.'
    await load()
  } else error.value = result.error?.detail ?? 'External sending unavailable'
}
async function enable(id: string) {
  error.value = ''
  const result = await api.POST('/api/v1/automation/notify/channels/{channel_id}/enable', {
    params: { path: { channel_id: id } },
  })
  if (result.data) {
    message.value = 'Channel enabled.'
    await load()
  } else error.value = result.error?.detail ?? 'Unable to enable channel'
}
async function disable(id: string) {
  error.value = ''
  const result = await api.DELETE('/api/v1/automation/notify/channels/{channel_id}', {
    params: { path: { channel_id: id } },
  })
  if (result.response.ok) {
    message.value = 'Channel disabled.'
    await load()
  } else error.value = result.error?.detail ?? 'Unable to disable channel'
}
async function move(value: number) {
  offset.value = value
  await load()
}
onMounted(load)
</script>
<template>
  <section>
    <h2>Notifications</h2>
    <p v-if="error" role="alert">{{ error }}</p>
    <p role="status">{{ message }}</p>
    <div class="grid">
      <form class="card" @submit.prevent="sendMessage">
        <h3>Create message</h3>
        <CmField id="notify-recipient" label="Recipient user ID"
          ><input id="notify-recipient" v-model="recipient" required /></CmField
        ><CmField id="notify-title" label="Message title"
          ><input id="notify-title" v-model="title" maxlength="160" required /></CmField
        ><CmField id="notify-body" label="Message body">
          <textarea id="notify-body" v-model="body" maxlength="8000" required /></CmField
        ><CmButton type="submit">Create inbox message</CmButton
        ><CmField id="notify-channel" label="Delivery channel"
          ><select id="notify-channel" v-model="channel">
            <option value="">Select channel</option>
            <option v-for="item in channels" :key="item.id" :value="item.id">
              {{ item.name }}
            </option>
          </select></CmField
        ><CmButton :disabled="!channel || !title || !body" @click="sendExternal"
          >Queue external delivery</CmButton
        >
        <p>
          External sending requires operator configuration and an explicit worker. It is disabled by
          default.
        </p>
      </form>
      <form class="card" @submit.prevent="saveChannel">
        <h3>Notification channel</h3>
        <CmField id="channel-name" label="Channel name"
          ><input id="channel-name" v-model="name" required /></CmField
        ><CmField id="channel-adapter" label="Channel adapter"
          ><select id="channel-adapter" v-model="adapter">
            <option value="webhook">Webhook</option>
            <option value="feishu">Feishu</option>
          </select></CmField
        ><CmField id="channel-url" label="URL environment reference"
          ><input
            id="channel-url"
            v-model="urlReference"
            pattern="[A-Z][A-Z0-9_]*"
            required /></CmField
        ><CmField id="channel-token" label="Token environment reference"
          ><input id="channel-token" v-model="tokenReference" pattern="[A-Z][A-Z0-9_]*" /></CmField
        ><label><input v-model="enabled" type="checkbox" /> Channel enabled</label
        ><CmButton type="submit">Save channel</CmButton>
      </form>
    </div>
    <div class="card">
      <h3>Inbox</h3>
      <label><input v-model="unread" type="checkbox" @change="move(0)" /> Unread only</label
      ><CmButton @click="load">Refresh notifications</CmButton>
      <ul>
        <li v-for="item in messages" :key="item.id">
          <strong>{{ item.title }}</strong>
          <p>{{ item.body }}</p>
          <CmButton
            v-if="!item.read_at"
            :aria-label="`Mark ${item.title} read`"
            @click="markRead(item.id)"
            >Mark read</CmButton
          ><span v-else>Read</span>
        </li>
      </ul>
      <CmButton :disabled="offset === 0" @click="move(Math.max(0, offset - 20))"
        >Previous messages</CmButton
      ><CmButton :disabled="next === null" @click="move(next!)">Next messages</CmButton>
    </div>
    <div class="card">
      <h3>Channels</h3>
      <ul>
        <li v-for="item in channels" :key="item.id">
          {{ item.name }} — {{ item.enabled ? 'Enabled' : 'Disabled' }}
          <CmButton
            v-if="item.enabled"
            :aria-label="`Disable ${item.name}`"
            @click="disable(item.id)"
            >Disable</CmButton
          ><CmButton v-else :aria-label="`Enable ${item.name}`" @click="enable(item.id)"
            >Enable</CmButton
          >
        </li>
      </ul>
      <h3>Delivery records</h3>
      <div class="table-wrap" style="overflow-x: auto; max-width: 100%">
        <table>
          <thead>
            <tr>
              <th>Delivery</th>
              <th>Status</th>
              <th>Attempts</th>
              <th>Error</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in deliveries" :key="item.id">
              <td style="overflow-wrap: anywhere">{{ item.id }}</td>
              <td>{{ item.status }}</td>
              <td>{{ item.attempts }}</td>
              <td>{{ item.error_code }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </section>
</template>
