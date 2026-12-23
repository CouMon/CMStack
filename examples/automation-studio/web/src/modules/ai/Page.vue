<script setup lang="ts">
import { onMounted, ref } from 'vue'
import CmButton from '@cmvue/ui/button'
import CmField from '@cmvue/ui/field'
import { api } from '../../api'
import type { components } from '../../generated/schema'
const providers = ref<components['schemas']['ProviderOut'][]>([]),
  models = ref<components['schemas']['ModelOut'][]>([]),
  calls = ref<components['schemas']['CallOut'][]>([])
const providerName = ref(''),
  adapter = ref<'mock' | 'openai_compatible' | 'gemini'>('mock'),
  baseUrl = ref(''),
  credential = ref(''),
  providerEnabled = ref(true),
  budget = ref<number | ''>(10000),
  money = ref('1'),
  concurrency = ref(1)
const providerId = ref(''),
  modelName = ref('mock-text'),
  inputPrice = ref(''),
  outputPrice = ref(''),
  modelId = ref(''),
  prompt = ref(''),
  schema = ref(''),
  output = ref(''),
  error = ref(''),
  message = ref(''),
  busy = ref(false)
const offset = ref(0),
  next = ref<number | null>(null)
const editingProvider = ref(''),
  editingModel = ref(''),
  timeout = ref(30),
  modelEnabled = ref(true)
async function load() {
  const p = await api.GET('/api/v1/automation/ai/providers')
  if (p.data) providers.value = p.data.items
  const m = await api.GET('/api/v1/automation/ai/models')
  if (m.data) models.value = m.data.items
  else error.value = m.error?.detail ?? 'Unable to load models'
  const c = await api.GET('/api/v1/automation/ai/calls', {
    params: { query: { offset: offset.value } },
  })
  if (c.data) {
    calls.value = c.data.items
    next.value = c.data.next_offset
  }
}
async function saveProvider() {
  const body = {
    name: providerName.value,
    adapter: adapter.value,
    base_url: baseUrl.value,
    credential_reference: credential.value || null,
    enabled: providerEnabled.value,
    token_budget: budget.value === '' ? null : budget.value,
    money_budget: money.value === '' ? null : String(money.value),
    max_concurrency: concurrency.value,
    timeout_seconds: timeout.value,
  }
  const result = editingProvider.value
    ? await api.PUT('/api/v1/automation/ai/providers/{provider_id}', {
        params: { path: { provider_id: editingProvider.value } },
        body,
      })
    : await api.POST('/api/v1/automation/ai/providers', { body })
  if (result.data) {
    providerId.value = result.data.id
    message.value = editingProvider.value ? 'Provider updated.' : 'Provider created.'
    await load()
  } else error.value = result.error?.detail ?? 'Unable to save provider'
}
async function saveModel() {
  const body = {
    provider_id: providerId.value,
    name: modelName.value,
    enabled: modelEnabled.value,
    input_price_per_million: inputPrice.value === '' ? null : String(inputPrice.value),
    output_price_per_million: outputPrice.value === '' ? null : String(outputPrice.value),
  }
  const result = editingModel.value
    ? await api.PUT('/api/v1/automation/ai/models/{model_id}', {
        params: { path: { model_id: editingModel.value } },
        body,
      })
    : await api.POST('/api/v1/automation/ai/models', { body })
  if (result.data) {
    modelId.value = result.data.id
    message.value = editingModel.value ? 'Model updated.' : 'Model created.'
    await load()
  } else error.value = result.error?.detail ?? 'Unable to save model'
}
async function call() {
  busy.value = true
  error.value = ''
  message.value = ''
  output.value = ''
  try {
    const parsed = schema.value.trim() ? JSON.parse(schema.value) : null
    const result = await api.POST('/api/v1/automation/ai/calls', {
      body: {
        model_id: modelId.value,
        prompt: prompt.value,
        output_schema: parsed,
        max_output_tokens: 128,
      },
    })
    if (!result.data) throw new Error(result.error?.detail ?? 'AI call failed')
    output.value = result.data.text
    message.value = 'Call completed.'
    await load()
  } catch (e) {
    error.value = e instanceof Error ? e.message : 'AI call failed'
  } finally {
    busy.value = false
  }
}
async function move(value: number) {
  offset.value = value
  await load()
}
function editProvider(item: components['schemas']['ProviderOut']) {
  editingProvider.value = item.id
  providerName.value = item.name
  adapter.value = item.adapter
  baseUrl.value = item.base_url
  credential.value = item.credential_reference ?? ''
  providerEnabled.value = item.enabled
  budget.value = item.token_budget ?? ''
  money.value = item.money_budget == null ? '' : String(item.money_budget)
  concurrency.value = item.max_concurrency
  timeout.value = item.timeout_seconds
}
function editModel(item: components['schemas']['ModelOut']) {
  editingModel.value = item.id
  providerId.value = item.provider_id
  modelName.value = item.name
  modelEnabled.value = item.enabled
  inputPrice.value =
    item.input_price_per_million == null ? '' : String(item.input_price_per_million)
  outputPrice.value =
    item.output_price_per_million == null ? '' : String(item.output_price_per_million)
}
onMounted(load)
</script>
<template>
  <section>
    <h2>AI providers</h2>
    <p v-if="error" role="alert">{{ error }}</p>
    <p role="status">{{ message }}</p>
    <p>
      Mock runs locally without a model service. External providers require explicit operator
      enablement. Unknown usage or pricing remains unknown.
    </p>
    <div class="grid">
      <form class="card" @submit.prevent="saveProvider">
        <h3>Provider configuration</h3>
        <CmField id="ai-provider-name" label="Provider name"
          ><input id="ai-provider-name" v-model="providerName" required /></CmField
        ><CmField id="ai-adapter" label="Provider adapter"
          ><select id="ai-adapter" v-model="adapter">
            <option value="mock">Mock</option>
            <option value="openai_compatible">OpenAI Compatible</option>
            <option value="gemini">Gemini</option>
          </select></CmField
        ><CmField id="ai-url" label="Provider base URL"
          ><input id="ai-url" v-model="baseUrl" /></CmField
        ><CmField id="ai-key" label="Credential environment reference"
          ><input id="ai-key" v-model="credential" /></CmField
        ><CmField id="ai-token-budget" label="Token budget"
          ><input id="ai-token-budget" v-model.number="budget" type="number" min="0" /></CmField
        ><CmField id="ai-money-budget" label="Cost budget"
          ><input id="ai-money-budget" v-model="money" type="number" min="0" step="any" /></CmField
        ><CmField id="ai-timeout" label="Timeout in seconds"
          ><input
            id="ai-timeout"
            v-model.number="timeout"
            type="number"
            min="1"
            max="120"
            required /></CmField
        ><CmField id="ai-concurrency" label="Concurrency limit"
          ><input
            id="ai-concurrency"
            v-model.number="concurrency"
            type="number"
            min="1"
            max="8"
            required /></CmField
        ><label><input v-model="providerEnabled" type="checkbox" /> Provider enabled</label
        ><CmButton type="submit">Save provider</CmButton>
      </form>
      <form class="card" @submit.prevent="saveModel">
        <h3>Model configuration</h3>
        <CmField id="ai-provider" label="Model provider"
          ><select id="ai-provider" v-model="providerId" required>
            <option value="">Select provider</option>
            <option v-for="item in providers" :key="item.id" :value="item.id">
              {{ item.name }}
            </option>
          </select></CmField
        ><CmField id="ai-model-name" label="Model name"
          ><input id="ai-model-name" v-model="modelName" required /></CmField
        ><CmField id="ai-input-price" label="Input price per million tokens"
          ><input
            id="ai-input-price"
            v-model="inputPrice"
            type="number"
            min="0"
            step="any" /></CmField
        ><CmField id="ai-output-price" label="Output price per million tokens"
          ><input id="ai-output-price" v-model="outputPrice" type="number" min="0" step="any"
        /></CmField>
        <p>Leave prices blank when unknown. A configured cost budget requires known prices.</p>
        <CmButton type="submit">Save model</CmButton>
      </form>
    </div>
    <form class="card" @submit.prevent="call">
      <h3>Text and structured output</h3>
      <CmField id="ai-model" label="Call model"
        ><select id="ai-model" v-model="modelId" required>
          <option value="">Select model</option>
          <option v-for="item in models" :key="item.id" :value="item.id">{{ item.name }}</option>
        </select></CmField
      ><CmField id="ai-prompt" label="Prompt">
        <textarea id="ai-prompt" v-model="prompt" maxlength="8000" required /></CmField
      ><CmField id="ai-schema" label="Optional JSON output schema">
        <textarea id="ai-schema" v-model="schema" /></CmField
      ><CmButton type="submit" :disabled="busy">Run text call</CmButton>
      <pre v-if="output" style="white-space: pre-wrap; overflow-wrap: anywhere">{{ output }}</pre>
    </form>
    <div class="card">
      <h3>Manage configurations</h3>
      <p v-if="editingProvider">
        Editing provider {{ providerName }}. Change its enabled checkbox above to disable it.
      </p>
      <CmButton @click="editingProvider = ''">Create another provider</CmButton>
      <ul>
        <li v-for="item in providers" :key="item.id">
          {{ item.name }} — {{ item.enabled ? 'Enabled' : 'Disabled' }}
          <CmButton :aria-label="`Edit provider ${item.name}`" @click="editProvider(item)"
            >Edit provider</CmButton
          >
        </li>
      </ul>
      <label><input v-model="modelEnabled" type="checkbox" /> Model enabled</label
      ><CmButton @click="editingModel = ''">Create another model</CmButton>
      <ul>
        <li v-for="item in models" :key="item.id">
          {{ item.name }} — {{ item.enabled ? 'Enabled' : 'Disabled' }}
          <CmButton :aria-label="`Edit model ${item.name}`" @click="editModel(item)"
            >Edit model</CmButton
          >
        </li>
      </ul>
    </div>
    <div class="card">
      <h3>Usage and budget</h3>
      <CmButton @click="load">Refresh usage</CmButton>
      <ul>
        <li v-for="item in providers" :key="item.id">
          {{ item.name }} — {{ item.consumed_tokens }} recorded tokens, recorded estimated cost
          {{ item.consumed_money }}, {{ item.active_calls }} active
          <strong v-if="item.accounting_unknown">Accounting unknown</strong>
        </li>
      </ul>
      <div class="table-wrap" style="overflow-x: auto; max-width: 100%">
        <table>
          <thead>
            <tr>
              <th>Status</th>
              <th>Tokens</th>
              <th>Estimated cost</th>
              <th>Error</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in calls" :key="item.id">
              <td>{{ item.status }}</td>
              <td>
                {{ item.total_tokens ?? 'Unknown' }}
                <span v-if="item.actual_usage?.simulated">(simulated)</span>
              </td>
              <td>{{ item.estimated_cost ?? 'Unknown' }}</td>
              <td>{{ item.error_code }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <CmButton :disabled="offset === 0" @click="move(Math.max(0, offset - 20))"
        >Previous calls</CmButton
      ><CmButton :disabled="next === null" @click="move(next!)">Next calls</CmButton>
    </div>
  </section>
</template>
