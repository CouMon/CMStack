import type { operations } from '../../web/src/generated/schema'

export type {{TYPE_NAME}}Input = operations['{{MODULE_ID}}_create']['requestBody']['content']['application/json']
export type {{TYPE_NAME}}Update = operations['{{MODULE_ID}}_update']['requestBody']['content']['application/json']
export type {{TYPE_NAME}}Record = operations['{{MODULE_ID}}_get']['responses'][200]['content']['application/json']
export type {{TYPE_NAME}}Page = operations['{{MODULE_ID}}_list']['responses'][200]['content']['application/json']
export type {{TYPE_NAME}}Delete = operations['{{MODULE_ID}}_delete']['parameters']

export const {{MODULE_ID}}Endpoint = '{{ENDPOINT}}'
export const {{MODULE_ID}}Module = {
  id: '{{MODULE_ID}}',
  version: '{{VERSION}}',
  title: {{TITLE_JSON}},
  collection: {{MODULE_ID}}Endpoint,
  item: '{{ENDPOINT}}/{record_id}',
  readPermission: '{{READ_PERMISSION}}',
  writePermission: '{{WRITE_PERMISSION}}',
} as const
