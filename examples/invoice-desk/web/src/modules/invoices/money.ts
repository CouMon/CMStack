const DEFAULT_CURRENCY = 'USD'

/** Validate the configured currency without silently masking configuration errors. */
export function resolveInvoiceCurrency(configuredCurrency?: string | null) {
  const normalized = configuredCurrency?.trim().toUpperCase() || DEFAULT_CURRENCY
  if (!/^[A-Z]{3}$/.test(normalized)) {
    throw new Error(`Invalid invoice currency code: ${normalized}`)
  }

  const supportedValuesOf = (Intl as typeof Intl & {
    supportedValuesOf?: (key: 'currency') => string[]
  }).supportedValuesOf
  if (supportedValuesOf && !supportedValuesOf('currency').includes(normalized)) {
    throw new Error(`Unsupported invoice currency code: ${normalized}`)
  }

  let currencyOptions: Intl.ResolvedNumberFormatOptions
  try {
    currencyOptions = new Intl.NumberFormat(undefined, {
      style: 'currency',
      currency: normalized,
    }).resolvedOptions()
  } catch {
    throw new Error(`Unsupported invoice currency code: ${normalized}`)
  }
  if (currencyOptions.minimumFractionDigits !== 2 || currencyOptions.maximumFractionDigits !== 2) {
    throw new Error(`Invoice currency ${normalized} must use exactly two minor-unit digits`)
  }
  return normalized
}

const currencyCode = resolveInvoiceCurrency(import.meta.env?.VITE_INVOICE_CURRENCY)
const formatter = new Intl.NumberFormat(undefined, {
  style: 'currency',
  currency: currencyCode,
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
})

export const invoiceCurrency = currencyCode
export const formatInvoiceCents = (amountCents: number) => formatter.format(amountCents / 100)
