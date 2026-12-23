<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, provide, ref } from 'vue'
import { RouterView, useRouter } from 'vue-router'
import CmAppShell from '@cmvue/ui/app-shell'
import CmButton from '@cmvue/ui/button'
import CmCard from '@cmvue/ui/card'
import CmDrawer from '@cmvue/ui/drawer'
import CmFormItem from '@cmvue/ui/form-item'
import CmInput from '@cmvue/ui/input'
import CmNavigation from '@cmvue/ui/navigation'
import CmPageHeader from '@cmvue/ui/page-header'
import CmSelect from '@cmvue/ui/select'
import CmSidebar from '@cmvue/ui/sidebar'
import CmSkeleton from '@cmvue/ui/skeleton'
import CmToast from '@cmvue/ui/toast'
import CmTopbar from '@cmvue/ui/topbar'
import { CM_DENSITIES, CM_LAYOUTS, CM_MODES, CM_THEMES, createCmThemeController, type CmDensity, type CmLayout, type CmMode, type CmTheme, type CmThemeController, type CmThemePreferences } from '@cmvue/ui/theme'
import { api, setCSRF, userRole } from './api'
import { loadNavigation } from './generated/navigation'

type NavigationItem = Awaited<ReturnType<typeof loadNavigation>>[number]

const router = useRouter()
const navigation = ref<NavigationItem[]>([])
const username = ref('')
const password = ref('')
const signedIn = ref(false)
const starting = ref(true)
const busy = ref(false)
const appearanceOpen = ref(false)
const error = ref('')
const appearance = ref<CmThemePreferences>({
  theme: 'minimal',
  mode: 'system',
  density: 'comfortable',
  layout: 'sidebar',
})
const themeLabels: Record<CmTheme, string> = {
  minimal: 'Minimal', developer: 'Developer', future: 'Future',
  enterprise: 'Enterprise', finance: 'Finance', studio: 'Studio',
}
const modeLabels: Record<CmMode, string> = { system: 'System preference', light: 'Light', dark: 'Dark' }
const densityLabels: Record<CmDensity, string> = { compact: 'Compact', comfortable: 'Comfortable', spacious: 'Spacious' }
const layoutLabels: Record<CmLayout, string> = {
  sidebar: 'Sidebar', topbar: 'Top bar', rail: 'Navigation rail',
  workspace: 'Workspace', focus: 'Focus',
}
let themeController: CmThemeController | undefined
provide('systemAdminNavigation', navigation)
provide('systemAdminRole', userRole)

const navItems = computed(() => [
  { id: 'dashboard', label: 'Dashboard', href: '/dashboard', active: router.currentRoute.value.path === '/dashboard' },
  ...navigation.value.map(item => ({
    id: item.name,
    label: item.label,
    href: item.path,
    active: router.currentRoute.value.path === item.path,
  })),
])
const pageTitle = computed(() => {
  if (router.currentRoute.value.path === '/dashboard') return 'Dashboard'
  return navigation.value.find(item => item.path === router.currentRoute.value.path)?.label ?? 'System Admin'
})
const topbarTitle = computed(() => {
  if (appearance.value.layout === 'focus') return 'System Admin'
  const context = pageTitle.value === 'System Admin' ? 'Overview' : pageTitle.value
  return `Workspace / ${context}`
})
const routeAllowed = computed(() =>
  router.currentRoute.value.path === '/dashboard' ||
  navigation.value.some(item => item.path === router.currentRoute.value.path),
)

async function refreshNavigation() {
  try {
    navigation.value = await loadNavigation()
    const currentPath = router.currentRoute.value.path
    if (currentPath !== '/dashboard' && !navigation.value.some(item => item.path === currentPath)) {
      await router.replace('/dashboard')
    }
  } catch (e) {
    navigation.value = []
    error.value = e instanceof Error ? e.message : 'Navigation unavailable'
  }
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
    userRole.value = result.data.user.role
    await refreshNavigation()
    if (router.currentRoute.value.path !== '/dashboard' && !navigation.value.some(item => item.path === router.currentRoute.value.path)) {
      await router.replace('/dashboard')
    }
    password.value = ''
  } catch (e) {
    error.value = e instanceof Error ? e.message : 'Sign in failed'
  } finally {
    busy.value = false
  }
}

async function logout() {
  busy.value = true
  error.value = ''
  try {
    const result = await api.POST('/api/v1/auth/logout')
    if (!result.response.ok) throw new Error(result.error?.detail ?? 'Sign out failed')
    setCSRF('')
    signedIn.value = false
    userRole.value = ''
    navigation.value = []
    await router.replace('/dashboard')
  } catch (e) {
    error.value = e instanceof Error ? e.message : 'Sign out failed'
  } finally {
    busy.value = false
  }
}

async function selectNavigation(item: { href?: string }) {
  if (item.href) await router.push(item.href)
}

function updateAppearance<Key extends keyof CmThemePreferences>(
  key: Key,
  value: CmThemePreferences[Key],
) {
  if (!themeController) return
  appearance.value = themeController.setPreferences({ [key]: value })
}

onMounted(async () => {
  themeController = createCmThemeController()
  appearance.value = themeController.getPreferences()
  try {
    const result = await api.GET('/api/v1/auth/session')
    if (result.data) {
      setCSRF(result.data.csrf_token)
      signedIn.value = true
      userRole.value = result.data.user.role
      await refreshNavigation()
    }
  } catch (e) {
    error.value = e instanceof Error ? e.message : 'Session could not be checked'
  } finally {
    starting.value = false
  }
})

onBeforeUnmount(() => themeController?.dispose())
</script>

<template>
  <CmAppShell v-if="signedIn" :layout="appearance.layout" sidebar-label="System administration navigation">
    <template #sidebar>
      <CmSidebar label="System administration navigation">
        <template #header>
          <strong>System Admin</strong>
          <p class="muted">Operations workspace</p>
        </template>
        <CmNavigation :items="navItems" label="System administration" @click.prevent @select="selectNavigation" />
      </CmSidebar>
    </template>

    <template #topbar>
      <CmTopbar :title="topbarTitle">
        <template #brand><span class="brand">System Admin</span></template>
        <span class="muted" aria-label="Current workspace location">{{ topbarTitle }}</span>
        <template #actions>
          <span class="role-label">{{ userRole }}</span>
          <CmButton :disabled="busy" @click="refreshNavigation">Refresh navigation</CmButton>
          <CmButton type="button" @click="appearanceOpen = true">Appearance</CmButton>
          <CmButton :loading="busy" @click="logout">Sign out</CmButton>
        </template>
      </CmTopbar>
    </template>

    <template #page-header>
      <CmPageHeader :title="pageTitle" description="Manage access, configuration, and operational data." />
    </template>

    <CmDrawer v-model="appearanceOpen" title="Appearance" description="Choose how this workspace looks and feels.">
      <div class="appearance-controls">
        <CmFormItem id="appearance-theme" label="Theme">
          <CmSelect id="appearance-theme" :model-value="appearance.theme" @update:model-value="updateAppearance('theme', $event as CmTheme)">
            <option v-for="theme in CM_THEMES" :key="theme" :value="theme">{{ themeLabels[theme] }}</option>
          </CmSelect>
        </CmFormItem>
        <CmFormItem id="appearance-mode" label="Color mode">
          <CmSelect id="appearance-mode" :model-value="appearance.mode" @update:model-value="updateAppearance('mode', $event as CmMode)">
            <option v-for="mode in CM_MODES" :key="mode" :value="mode">{{ modeLabels[mode] }}</option>
          </CmSelect>
        </CmFormItem>
        <CmFormItem id="appearance-density" label="Density">
          <CmSelect id="appearance-density" :model-value="appearance.density" @update:model-value="updateAppearance('density', $event as CmDensity)">
            <option v-for="density in CM_DENSITIES" :key="density" :value="density">{{ densityLabels[density] }}</option>
          </CmSelect>
        </CmFormItem>
        <CmFormItem id="appearance-layout" label="Layout">
          <CmSelect id="appearance-layout" :model-value="appearance.layout" @update:model-value="updateAppearance('layout', $event as CmLayout)">
            <option v-for="layout in CM_LAYOUTS" :key="layout" :value="layout">{{ layoutLabels[layout] }}</option>
          </CmSelect>
        </CmFormItem>
      </div>
      <template #footer><CmButton type="button" @click="appearanceOpen = false">Done</CmButton></template>
    </CmDrawer>
    <CmToast v-if="error" tone="error" placement="viewport" :message="error" @dismiss="error = ''" />
    <CmSkeleton v-if="starting" :lines="4" label="Loading your workspace" />
    <RouterView v-else-if="routeAllowed" v-slot="{ Component }">
      <component :is="Component" />
    </RouterView>
    <CmToast v-else tone="warning" :dismissible="false" message="No authorized module page is available for this route." />
  </CmAppShell>

  <CmAppShell v-else layout="focus" main-label="Sign in">
    <template #topbar>
      <CmTopbar title="System Admin">
        <template #brand><span class="brand">System Admin</span></template>
      </CmTopbar>
    </template>
    <template #page-header>
      <CmPageHeader title="Sign in" description="Sign in to manage your system workspace." />
    </template>
    <CmSkeleton v-if="starting" :lines="3" label="Checking your session" />
    <CmToast v-if="error" tone="error" placement="viewport" :message="error" @dismiss="error = ''" />
    <CmCard class="login-card" title="Welcome back" v-if="!starting">
      <form class="form-stack" @submit.prevent="login">
        <CmFormItem id="username" label="Username" required>
          <CmInput id="username" v-model="username" autocomplete="username" required />
        </CmFormItem>
        <CmFormItem id="password" label="Password" required>
          <CmInput
            id="password"
            v-model="password"
            type="password"
            autocomplete="current-password"
            required
          />
        </CmFormItem>
        <CmButton type="submit" :loading="busy">Sign in</CmButton>
      </form>
    </CmCard>
  </CmAppShell>
</template>
