<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { api, userRole } from '../../api'
import type { InvoicesInput, InvoicesRecord } from '../../../../sdk/src/invoices'
import InvoicesForm from './InvoicesForm.vue'
import CmDataTable from '@cmvue/ui/data-table'
import CmFilterBar from '@cmvue/ui/filter-bar'
import CmCheckbox from '@cmvue/ui/checkbox'
import CmButton from '@cmvue/ui/button'
import CmCard from '@cmvue/ui/card'
import CmBadge from '@cmvue/ui/badge'
import CmEmpty from '@cmvue/ui/empty'; import CmDrawer from '@cmvue/ui/drawer'; import { formatInvoiceCents } from './money'
const route = useRoute(), router = useRouter(), canWrite = computed(() => userRole.value === 'admin')
const page = ref({ items: [] as InvoicesRecord[], offset: 0, limit: 20, overdue: false, next: null as number | null })
const selected = ref<InvoicesRecord | null>(null), editorOpen = ref(false)
const formKey = ref(0)
const busy = ref(false)
const loading = ref(false)
const error = ref('')
const message = ref('')
const rows = computed(() => page.value.items)
const limit = computed(() => page.value.limit)
const apiPage = computed(() => page.value.offset / limit.value + 1)
function edit(row: InvoicesRecord | null) { selected.value = row; editorOpen.value = true; formKey.value++; error.value = ''; message.value = ''; if (!row && route.query.edit) void router.replace('/invoices') }; function closeEditor() { editorOpen.value = false; selected.value = null; if (route.query.edit) void router.replace('/invoices') }
async function run(action: () => Promise<void>) {
  if (busy.value) return
  busy.value = true; error.value = ''; message.value = ''
  try {
    await action()
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : 'Request failed'
  } finally {
    busy.value = false
  }
}
async function load(start: number, overdue = page.value.overdue, pageSize = limit.value): Promise<void> {
  loading.value = true
  try {
    const result = await api.GET('/api/v1/invoices', { params: { query: { limit: pageSize, offset: start, overdue } } })
    if (!result.data) throw new Error(result.error?.detail ?? `Request failed (${result.response.status})`)
    const { items, next_offset: next } = result.data
    if (start && !items.length) return await load(0, overdue, pageSize)
    page.value = { items, offset: start, limit: pageSize, overdue, next }
  } finally {
    loading.value = false
  }
}
function refresh(start: number, overdue = page.value.overdue, pageSize = limit.value) {
  return run(async () => {
    await load(start, overdue, pageSize)
    // Creating an invoice is an explicit action from the Create invoice button.
  })
}
function save(body: InvoicesInput) {
  if (!canWrite.value) return
  return run(async () => {
    const row = selected.value
    const result = row
      ? await api.PATCH('/api/v1/invoices/{record_id}', {
          params: { path: { record_id: row.id } }, body: { ...body, version: row.version },
        })
      : await api.POST('/api/v1/invoices', { body })
    if (!result.response.ok) throw new Error(result.error?.detail ?? `Request failed (${result.response.status})`)
    closeEditor()
    message.value = 'Record saved.'
    await load(row ? page.value.offset : 0)
  })
}
function remove(row: InvoicesRecord) {
  if (!canWrite.value || busy.value || !window.confirm('Delete this record?')) return
  return run(async () => {
    const result = await api.DELETE('/api/v1/invoices/{record_id}', {
      params: { path: { record_id: row.id }, query: { version: row.version } },
    })
    if (!result.response.ok) throw new Error(result.error?.detail ?? `Request failed (${result.response.status})`)
    if (selected.value?.id === row.id) closeEditor()
    message.value = 'Record deleted.'
    await load(rows.value.length === 1 ? Math.max(0, page.value.offset - limit.value) : page.value.offset)
  })
}
watch(() => route.query.edit, id => { if (typeof id === 'string' && canWrite.value) void api.GET('/api/v1/invoices/{record_id}', { params: { path: { record_id: id } } }).then(result => { if (result.data && route.query.edit === id) edit(result.data); else if (route.query.edit === id) error.value = result.error?.detail ?? `Request failed (${result.response.status})` }).catch(cause => { error.value = cause instanceof Error ? cause.message : 'Could not load this invoice' }) }, { immediate: true })
onMounted(() => refresh(0))
</script>

<template>
  <section class="invoice-register" aria-labelledby="invoices-title" :aria-busy="busy || loading">
    <h2 id="invoices-title">Invoice register</h2>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <p v-if="message" class="success" role="status">{{ message }}</p>
    <CmFilterBar label="Invoice filters" :loading="busy">
      <label class="overdue-filter">
        <CmCheckbox
          :model-value="page.overdue"
          :disabled="busy"
          @update:model-value="value => refresh(0, Boolean(value))"
        />
        <span>Overdue only</span>
      </label>
      <template #actions>
        <CmButton type="button" :disabled="busy" @click="refresh(page.offset)">Reload page</CmButton>
      </template>
    </CmFilterBar>
    <p class="scope-note">
      Showing API page {{ apiPage }} with {{ rows.length }} loaded records. Search, sorting, column
      filters and the subtotal apply to this page. The API does not provide an all-results total.
    </p>
    <CmCard class="register-card" title="Invoice records" description="Search and organize the current API page.">
      <template #header>
        <div class="card-actions">
          <CmButton v-if="canWrite" type="button" variant="primary" :disabled="busy" @click="edit(null)">
            Create invoice
          </CmButton>
        </div>
      </template>
      <CmDataTable
        :rows="rows"
        :columns="[
          { key: 'number', label: 'Invoice number', sortable: true, filterable: true, fixed: 'start' },
          { key: 'customer', label: 'Customer', sortable: true, filterable: true },
          { key: 'amount_cents', label: 'Amount', sortable: true, align: 'end',
            format: value => formatInvoiceCents(Number(value)) },
          { key: 'due_date', label: 'Due date', sortable: true, filterable: true },
          { key: 'paid', label: 'Payment status', sortable: true, filterable: true,
            format: value => value ? 'Paid' : 'Unpaid' },
          { key: 'memo', label: 'Memo', filterable: true },
        ]"
        row-key="id"
        :row-actions="canWrite ? [
          { id: 'edit', label: 'Edit' },
          { id: 'delete', label: 'Delete', danger: true },
        ] : []"
        :loading="loading"
        :error="error"
        empty-text="No invoices match this page and filter."
        pagination="server"
        server-query-scope="current-page"
        :page="apiPage"
        :page-size="limit"
        :has-next-page="page.next !== null"
        total-scope="current-page"
        :selectable="false"
        searchable
        search-placeholder="Search this loaded page"
        density="comfortable"
        storage-key="invoice-desk-register"
        caption="Invoice register. Search and sorting are limited to the currently loaded API page."
        @row-action="(action, row) => action === 'edit' ? edit(row) : action === 'delete' ? remove(row) : undefined"
        @query-change="({ page: target, pageSize }) => {
          if (target !== apiPage || pageSize !== limit)
            refresh((target - 1) * pageSize, page.overdue, pageSize)
        }"
        @retry="refresh(page.offset)"
      >
        <template #cell="{ row, column, value }">
          <RouterLink v-if="column.key === 'number'" :to="`/invoices/${row.id}`">
            {{ value ?? '—' }}
          </RouterLink>
          <time v-else-if="column.key === 'due_date' && value" :datetime="String(value)">
            {{ value }}
          </time>
          <CmBadge v-else-if="column.key === 'paid'" :tone="row.paid ? 'success' : 'warning'">
            {{ row.paid ? 'Paid' : 'Unpaid' }}
          </CmBadge>
          <span v-else>{{ column.format ? column.format(value, row) : value ?? '—' }}</span>
        </template>
        <template #empty>
          <CmEmpty
            :title="page.overdue ? 'No overdue invoices on this page' : 'No invoices on this page'"
            description="Try another server filter or create a new invoice."
          />
        </template>
        <template #summary="{ rows: visibleRows }">
          <strong>Visible current-page subtotal</strong>
          {{ formatInvoiceCents(visibleRows.reduce((sum, row) => sum + row.amount_cents, 0)) }}
          <span class="muted">All-results total unavailable</span>
        </template>
      </CmDataTable>
    </CmCard>
    <CmDrawer
      v-if="canWrite"
      v-model="editorOpen"
      :title="selected ? 'Edit invoice' : 'Create invoice'"
      :description="selected ? 'Update this invoice record.' : 'Add an invoice to the current account.'"
      @close="closeEditor"
    >
      <InvoicesForm
        :key="formKey"
        :row="selected"
        :busy="busy"
        @save="save"
        @cancel="closeEditor"
      />
    </CmDrawer>
  </section>
</template>

<style scoped>
.scope-note {
  margin-block: 0.75rem;
  color: var(--cm-text-muted, var(--cm-text));
  font-size: 0.9rem;
}

.invoice-register,
.register-card {
  min-width: 0;
}

.register-card {
  margin-block-start: var(--cm-space-5, 1.25rem);
}

.card-actions {
  display: flex;
  justify-content: flex-end;
}

.invoice-register > h2 {
  margin: 0;
  font-family: var(--cm-font-heading, var(--cm-font-body, inherit));
  font-size: clamp(1.4rem, 2vw, 1.8rem);
  letter-spacing: -0.025em;
  color: var(--cm-text-primary, var(--cm-text));
}

.overdue-filter {
  display: inline-flex;
  gap: 0.5rem;
  align-items: center;
  min-height: var(--cm-control-height);
}

.muted {
  display: block;
  color: var(--cm-text-muted, var(--cm-text));
  font-size: 0.875rem;
}

.error {
  color: var(--cm-danger);
}

.success {
  color: var(--cm-success, var(--cm-accent));
}
</style>
