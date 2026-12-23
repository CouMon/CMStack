<script setup lang="ts">
import { reactive } from 'vue'
import CmForm from '@cmvue/ui/form'
import CmFormItem from '@cmvue/ui/form-item'
import CmInput from '@cmvue/ui/input'
import CmDatePicker from '@cmvue/ui/date-picker'
import CmCheckbox from '@cmvue/ui/checkbox'
import CmButton from '@cmvue/ui/button'
import type { InvoicesInput, InvoicesRecord } from '../../../../sdk/src/invoices'
import { invoiceCurrency } from './money'

const props = defineProps<{ row: InvoicesRecord | null; busy: boolean }>()
const emit = defineEmits<{ save: [body: InvoicesInput]; cancel: [] }>()

function initialValues(row: InvoicesRecord | null) {
  return {
    number: row?.number ?? '',
    customer: row?.customer ?? '',
    amount_cents: row?.amount_cents ?? '',
    due_date: row?.due_date ?? null,
    paid: row?.paid ?? false,
    memo: row?.memo ?? '',
  }
}

const form = reactive(initialValues(props.row))

function save() {
  if (props.busy) return
  const body: InvoicesInput = {
    number: form.number,
    customer: form.customer,
    amount_cents: Number(form.amount_cents),
    due_date: form.due_date || null,
    paid: form.paid,
    memo: form.memo || null,
  }
  emit('save', body)
}
</script>

<template>
  <CmForm class="invoice-form" :loading="busy" @submit.prevent="save">
    <fieldset class="invoice-form__fields" :disabled="busy">
      <legend>{{ row ? 'Edit invoice' : 'Create invoice' }}</legend>
      <CmFormItem id="invoices-number" label="Invoice number" :required="true">
        <CmInput id="invoices-number" v-model="form.number" required maxlength="32" />
      </CmFormItem>
      <CmFormItem id="invoices-customer" label="Customer" :required="true">
        <CmInput id="invoices-customer" v-model="form.customer" required maxlength="96" />
      </CmFormItem>
      <CmFormItem
        id="invoices-amount_cents"
        :label="`Amount (${invoiceCurrency})`"
        :hint="`Enter whole cents. Currency display uses ${invoiceCurrency}.`"
        :required="true"
      >
        <CmInput
          id="invoices-amount_cents"
          v-model="form.amount_cents"
          type="number"
          required
          min="-2147483648"
          max="2147483647"
          inputmode="numeric"
          autocomplete="off"
          step="1"
        />
      </CmFormItem>
      <CmFormItem
        id="invoices-due_date"
        label="Due date"
        hint="Optional. Clearing this field removes the saved due date."
      >
        <CmDatePicker
          id="invoices-due_date"
          v-model="form.due_date"
          min="0001-01-01"
          max="9999-12-31"
        />
      </CmFormItem>
      <CmFormItem id="invoices-paid" label="Payment status">
        <label class="invoice-form__checkbox">
          <CmCheckbox id="invoices-paid" v-model="form.paid" />
          Mark as paid
        </label>
      </CmFormItem>
      <CmFormItem id="invoices-memo" label="Memo" :optional-text="'Optional'">
        <CmInput id="invoices-memo" v-model="form.memo" maxlength="240" />
      </CmFormItem>
      <div class="actions">
        <CmButton type="submit" variant="primary" :loading="busy">Save invoice</CmButton>
        <CmButton v-if="row" type="button" @click="emit('cancel')">Cancel</CmButton>
      </div>
    </fieldset>
  </CmForm>
</template>

<style scoped>
.invoice-form,
.invoice-form__fields {
  display: grid;
  gap: var(--cm-space-4, 1rem);
}

.invoice-form__fields {
  grid-template-columns: repeat(2, minmax(0, 1fr));
  min-width: 0;
  border: 0;
  margin: 0;
  padding: 0;
}

.invoice-form__fields legend {
  grid-column: 1 / -1;
}

.invoice-form__fields legend {
  margin-bottom: 0.25rem;
  font-size: 1.125rem;
  font-weight: 650;
}

.invoice-form__fields > :last-child {
  grid-column: 1 / -1;
}

.invoice-form__checkbox {
  display: inline-flex;
  align-items: center;
  gap: 0.6rem;
  min-height: var(--cm-control-height, 2.5rem);
}

.actions {
  display: flex;
  flex-wrap: wrap;
  gap: 0.65rem;
}

@media (max-width: 42rem) {
  .invoice-form__fields {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
