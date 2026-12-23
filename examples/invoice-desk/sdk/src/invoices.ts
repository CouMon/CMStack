import type { operations } from '../../web/src/generated/schema'

export type InvoicesInput = operations['invoices_create']['requestBody']['content']['application/json']
export type InvoicesUpdate = operations['invoices_update']['requestBody']['content']['application/json']
export type InvoicesRecord = operations['invoices_get']['responses'][200]['content']['application/json']
export type InvoicesPage = operations['invoices_list']['responses'][200]['content']['application/json']
export type InvoicesDelete = operations['invoices_delete']['parameters']

export const invoicesEndpoint = '/api/v1/invoices'
export const invoicesModule = {
  id: 'invoices',
  version: '1.0.0',
  title: "Invoices",
  collection: invoicesEndpoint,
  item: '/api/v1/invoices/{record_id}',
  readPermission: 'invoices.read',
  writePermission: 'invoices.write',
} as const
