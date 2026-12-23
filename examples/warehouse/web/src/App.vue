<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { RouterLink, RouterView } from 'vue-router'
import CmButton from '@cmvue/ui/button'
import CmField from '@cmvue/ui/field'
import { api, setCSRF, userRole } from './api'
const username = ref(''), password = ref(''), signedIn = ref(false), busy = ref(false), error = ref('')
async function login() {
  busy.value = true
  error.value = ''
  try {
    const result = await api.POST('/api/v1/auth/login', { body: { username: username.value, password: password.value } })
    if (!result.data) throw new Error(result.error?.detail ?? 'Sign in failed')
    setCSRF(result.data.csrf_token)
    signedIn.value = true
    userRole.value = result.data.user.role
    password.value = ''
  } catch (e) { error.value = e instanceof Error ? e.message : 'Sign in failed' }
  finally { busy.value = false }
}
async function logout() {
  const result = await api.POST('/api/v1/auth/logout')
  if (result.response.ok) { setCSRF(''); signedIn.value = false; userRole.value = '' }
  else error.value = result.error?.detail ?? 'Sign out failed'
}
onMounted(async () => {
  const result = await api.GET('/api/v1/auth/session')
  if (result.data) { setCSRF(result.data.csrf_token); signedIn.value = true; userRole.value = result.data.user.role }
})
</script>
<template>
  <main>
    <header><h1>Workspace</h1><CmButton v-if="signedIn" @click="logout">Sign out</CmButton></header>
    <p v-if="error" role="alert">{{ error }}</p>
    <form v-if="!signedIn" class="card login" @submit.prevent="login">
      <h2>Sign in</h2>
      <CmField id="username" label="Username"><input id="username" v-model="username" autocomplete="username" required /></CmField>
      <CmField id="password" label="Password"><input id="password" v-model="password" type="password" autocomplete="current-password" required /></CmField>
      <CmButton type="submit" :loading="busy">Sign in</CmButton>
    </form>
    <template v-else>
      <nav aria-label="Modules"><RouterLink v-for="route in $router.getRoutes()" :key="route.name" :to="route.path">{{ route.name }}</RouterLink></nav>
      <RouterView />
    </template>
  </main>
</template>
