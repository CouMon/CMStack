<script setup lang="ts">
import { onMounted, ref } from 'vue'
import CmButton from '@cmvue/ui/button'
import CmField from '@cmvue/ui/field'
import { api } from '../../api'
import type { components } from '../../generated/schema'
const rows = ref<components['schemas']['FileOut'][]>([]), selected = ref<File | null>(null), error = ref(''), message = ref(''), busy = ref(false)
const offset = ref(0), next = ref<number | null>(null)
async function load() {
  const result = await api.GET('/api/v1/automation/files', {params:{query:{offset:offset.value}}})
  if(result.data) { rows.value=result.data.items; next.value=result.data.next_offset } else error.value=result.error?.detail ?? 'Unable to load files'
}
async function upload() {
  if(!selected.value) return
  busy.value=true; error.value=''; message.value=''
  try {
    const session=await api.GET('/api/v1/auth/session')
    if(!session.data) throw new Error('Sign in required')
    const response=await fetch('/api/v1/automation/files/upload',{method:'POST',credentials:'same-origin',headers:{'X-CSRF-Token':session.data.csrf_token,'X-Filename':selected.value.name,'Content-Type':selected.value.type || 'text/plain'},body:selected.value})
    if(!response.ok) {const problem=await response.json();throw new Error(problem.detail ?? 'Upload failed')}
    message.value='File uploaded.';await load()
  } catch(e) {error.value=e instanceof Error ? e.message : 'Upload failed'} finally {busy.value=false}
}
async function remove(id:string) {
  const response=await api.DELETE('/api/v1/automation/files/{file_id}',{params:{path:{file_id:id}}})
  if(response.response.ok) {message.value='File deleted.';await load()} else error.value=response.error?.detail ?? 'Delete failed'
}
async function move(value:number) {offset.value=value;await load()}
onMounted(load)
</script>
<template><section><h2>Files</h2><p v-if="error" role="alert">{{error}}</p><p role="status">{{message}}</p>
<form class="card" @submit.prevent="upload"><p>Upload UTF-8 text, CSV, PDF, PNG or JPEG, up to 10 MiB. Downloads are attachments.</p><CmField id="file-upload" label="Choose file"><input id="file-upload" type="file" accept=".txt,.csv,.pdf,.png,.jpg,.jpeg" @change="selected=($event.target as HTMLInputElement).files?.[0] ?? null" /></CmField><CmButton type="submit" :disabled="busy || !selected">Upload file</CmButton></form>
<div class="card"><CmButton @click="load">Refresh files</CmButton><div class="table-wrap" style="overflow-x:auto;max-width:100%"><table><thead><tr><th>Name</th><th>Bytes</th><th>SHA-256</th><th>Actions</th></tr></thead><tbody><tr v-for="row in rows" :key="row.id"><td>{{row.name}}</td><td>{{row.size}}</td><td style="overflow-wrap:anywhere">{{row.sha256}}</td><td><a :href="`/api/v1/automation/files/${row.id}/download`" :aria-label="`Download ${row.name}`">Download</a><CmButton :aria-label="`Delete ${row.name}`" @click="remove(row.id)">Delete</CmButton></td></tr></tbody></table></div><CmButton :disabled="offset===0" @click="move(Math.max(0,offset-20))">Previous files</CmButton><CmButton :disabled="next===null" @click="move(next!)">Next files</CmButton></div></section></template>
