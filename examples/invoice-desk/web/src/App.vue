<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { RouterView, useRoute, useRouter } from 'vue-router'
import CmAppShell from '@cmvue/ui/app-shell'
import CmSidebar from '@cmvue/ui/sidebar'
import CmDrawer from '@cmvue/ui/drawer'
import CmTopbar from '@cmvue/ui/topbar'
import CmNavigation from '@cmvue/ui/navigation'
import CmCard from '@cmvue/ui/card'
import CmForm from '@cmvue/ui/form'
import CmFormItem from '@cmvue/ui/form-item'
import CmInput from '@cmvue/ui/input'
import CmSelect from '@cmvue/ui/select'
import CmButton from '@cmvue/ui/button'
import {
  CM_DENSITIES,
  CM_LAYOUTS,
  CM_MODES,
  CM_THEMES,
  createCmThemeController,
  type CmDensity,
  type CmLayout,
  type CmMode,
  type CmTheme,
  type CmThemeController,
} from '@cmvue/ui/theme'
import { api, setCSRF, userRole } from './api'
import { loadNavigation } from './generated/navigation'

const route = useRoute()
const router = useRouter()
const navigation = ref<Awaited<ReturnType<typeof loadNavigation>>>([])
const username = ref('')
const password = ref('')
const sessionName = ref('')
const signedIn = ref(false)
const busy = ref(false)
const appearanceOpen = ref(false)
const error = ref('')
const themeController = ref<CmThemeController | null>(null)
const theme = ref<CmTheme>('minimal')
const mode = ref<CmMode>('system')
const density = ref<CmDensity>('comfortable')
const layout = ref<CmLayout>('sidebar')

const activeSection = computed(() => {
  if (route.path === '/dashboard') return 'Overview'
  return (
    navigation.value.find(
      (item) => route.path === item.path || route.path.startsWith(`${item.path}/`),
    )?.label ?? 'Workspace'
  )
})
const topbarTitle = computed(() =>
  layout.value === 'focus' ? 'Invoice Desk' : `Workspace / ${activeSection.value}`,
)

const navigationItems = computed(() => [
  {
    id: 'overview',
    label: 'Overview',
    href: '/dashboard',
    active: route.path === '/dashboard',
  },
  ...navigation.value.map((item) => ({
    id: item.name,
    label: item.label,
    href: item.path,
    active: route.path === item.path || route.path.startsWith(`${item.path}/`),
  })),
])

async function refreshNavigation() {
  try {
    navigation.value = await loadNavigation()
    await router.isReady()
    if (route.path === '/') {
      await router.replace('/dashboard')
    }
  } catch (cause) {
    navigation.value = []
    error.value = cause instanceof Error ? cause.message : 'Navigation unavailable'
  }
}

function navigate(item: { href?: string; external?: boolean }) {
  if (item.href && !item.external) void router.push(item.href)
}

async function login() {
  busy.value = true
  error.value = ''
  try {
    const result = await api.POST('/api/v1/auth/login', {
      body: { username: username.value, password: password.value },
    })
    if (!result.data) throw new Error(result.error?.detail ?? 'Sign in failed')
    setCSRF(result.data.csrf_token)
    signedIn.value = true
    sessionName.value = result.data.user.username
    userRole.value = result.data.user.role
    await refreshNavigation()
    password.value = ''
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : 'Sign in failed'
  } finally {
    busy.value = false
  }
}

async function logout() {
  busy.value = true
  error.value = ''
  try {
    const result = await api.POST('/api/v1/auth/logout')
    if (!result.response.ok) {
      throw new Error(result.error?.detail ?? `Sign out failed (${result.response.status})`)
    }
    setCSRF('')
    signedIn.value = false
    sessionName.value = ''
    userRole.value = ''
    navigation.value = []
    await router.replace('/')
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : 'Sign out failed'
  } finally {
    busy.value = false
  }
}

function applyTheme(update: {
  theme?: CmTheme
  mode?: CmMode
  density?: CmDensity
  layout?: CmLayout
}) {
  const controller = themeController.value
  if (!controller) return
  const preferences = controller.setPreferences(update)
  theme.value = preferences.theme
  mode.value = preferences.mode
  density.value = preferences.density
  layout.value = preferences.layout
}

function setTheme(value: string | number | null | undefined) {
  if (typeof value === 'string' && CM_THEMES.includes(value as CmTheme)) {
    applyTheme({ theme: value as CmTheme })
  }
}

function setMode(value: string | number | null | undefined) {
  if (typeof value === 'string' && CM_MODES.includes(value as CmMode)) {
    applyTheme({ mode: value as CmMode })
  }
}

function setDensity(value: string | number | null | undefined) {
  if (typeof value === 'string' && CM_DENSITIES.includes(value as CmDensity)) {
    applyTheme({ density: value as CmDensity })
  }
}

function setLayout(value: string | number | null | undefined) {
  if (typeof value === 'string' && CM_LAYOUTS.includes(value as CmLayout)) {
    applyTheme({ layout: value as CmLayout })
  }
}

onMounted(async () => {
  themeController.value = createCmThemeController()
  const preferences = themeController.value.getPreferences()
  theme.value = preferences.theme
  mode.value = preferences.mode
  density.value = preferences.density
  layout.value = preferences.layout
  try {
    const result = await api.GET('/api/v1/auth/session')
    if (!result.data) return
    setCSRF(result.data.csrf_token)
    signedIn.value = true
    sessionName.value = result.data.user.username
    userRole.value = result.data.user.role
    await refreshNavigation()
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : 'Session check failed'
  }
})

onBeforeUnmount(() => themeController.value?.dispose())
</script>

<template>
  <div v-if="!signedIn" class="login-screen">
    <CmCard
      class="login-card"
      title="Invoice Desk"
      description="Sign in to review and manage your invoices."
    >
      <CmForm :loading="busy" @submit.prevent="login">
        <CmFormItem id="username" label="Username" :required="true">
          <CmInput id="username" v-model="username" autocomplete="username" required />
        </CmFormItem>
        <CmFormItem id="password" label="Password" :required="true">
          <CmInput
            id="password"
            v-model="password"
            type="password"
            autocomplete="current-password"
            required
          />
        </CmFormItem>
        <p v-if="error" class="error-message" role="alert">{{ error }}</p>
        <CmButton type="submit" variant="primary" :loading="busy">Sign in</CmButton>
      </CmForm>
    </CmCard>
  </div>

  <CmAppShell
    v-else
    class="invoice-shell"
    :layout="layout"
    sidebar-label="Invoice navigation"
    main-label="Invoice workspace"
  >
    <template #topbar>
      <CmTopbar :title="topbarTitle" label="Workspace toolbar">
        <template v-if="layout === 'topbar'" #brand>
          <span>Invoice Desk</span>
        </template>
        <template v-if="layout === 'topbar'">
          <span>{{ topbarTitle }}</span>
        </template>
        <template #actions>
          <span class="session-user">{{ sessionName }} · {{ userRole }}</span>
          <CmButton type="button" @click="appearanceOpen = true">Appearance</CmButton>
          <CmButton type="button" :loading="busy" @click="logout">Sign out</CmButton>
        </template>
      </CmTopbar>
    </template>

    <template #sidebar>
      <CmSidebar label="Invoice navigation">
        <template #header>
          <div class="brand-mark" aria-hidden="true">ID</div>
          <div class="sidebar-brand">
            <strong>Invoice Desk</strong>
            <span>Workspace</span>
          </div>
        </template>
        <CmNavigation
          :items="navigationItems"
          label="Workspace sections"
          @click.prevent
          @select="navigate"
        />
        <template #footer>
          <span class="sidebar-role">Signed in as {{ userRole }}</span>
        </template>
      </CmSidebar>
    </template>

    <CmDrawer
      v-model="appearanceOpen"
      title="Appearance"
      description="Choose how this workspace looks and feels."
    >
      <div class="appearance-controls">
        <CmFormItem id="theme-choice" label="Theme">
          <CmSelect id="theme-choice" :model-value="theme" @update:model-value="setTheme">
            <option v-for="choice in CM_THEMES" :key="choice" :value="choice">{{ choice }}</option>
          </CmSelect>
        </CmFormItem>
        <CmFormItem id="mode-choice" label="Color mode">
          <CmSelect id="mode-choice" :model-value="mode" @update:model-value="setMode">
            <option v-for="choice in CM_MODES" :key="choice" :value="choice">{{ choice }}</option>
          </CmSelect>
        </CmFormItem>
        <CmFormItem id="density-choice" label="Density">
          <CmSelect id="density-choice" :model-value="density" @update:model-value="setDensity">
            <option v-for="choice in CM_DENSITIES" :key="choice" :value="choice">
              {{ choice }}
            </option>
          </CmSelect>
        </CmFormItem>
        <CmFormItem id="layout-choice" label="Layout">
          <CmSelect id="layout-choice" :model-value="layout" @update:model-value="setLayout">
            <option v-for="choice in CM_LAYOUTS" :key="choice" :value="choice">{{ choice }}</option>
          </CmSelect>
        </CmFormItem>
      </div>
      <template #footer
        ><CmButton type="button" @click="appearanceOpen = false">Done</CmButton></template
      >
    </CmDrawer>
    <p v-if="error" class="error-message" role="alert">{{ error }}</p>
    <RouterView />
  </CmAppShell>
</template>

<style scoped>
.login-screen {
  display: grid;
  min-height: 100vh;
  place-items: center;
  padding: var(--cm-space-6, 1.5rem);
}

.login-card {
  width: min(28rem, 100%);
}

.login-card :deep(.cm-form) {
  display: grid;
  gap: var(--cm-space-4, 1rem);
}

.session-user,
.sidebar-role,
.sidebar-brand span {
  color: var(--cm-text-muted, var(--cm-text));
  font-size: 0.875rem;
}

.appearance-controls {
  display: grid;
  gap: var(--cm-space-3, 0.75rem);
}

.sidebar-brand {
  display: grid;
  gap: 0.15rem;
}

.brand-mark {
  display: grid;
  width: 2.25rem;
  aspect-ratio: 1;
  place-items: center;
  border-radius: var(--cm-radius, 0.5rem);
  background: var(--cm-accent);
  color: var(--cm-on-accent);
  font-weight: 700;
}

.error-message {
  color: var(--cm-danger);
}
</style>
