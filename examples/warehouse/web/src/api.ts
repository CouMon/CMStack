import { ref } from 'vue'
export const userRole = ref('')
import { createCMClient } from '@cmstack/sdk'
import type { paths } from './generated/schema'
let csrf = ''
export function setCSRF(value: string) { csrf = value }
export const api = createCMClient<paths>({ csrfToken: () => csrf })
