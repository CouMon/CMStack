<script setup lang="ts">
import { computed, inject, onMounted, ref, type Ref } from 'vue'
import { RouterLink } from 'vue-router'
import CmBadge from '@cmvue/ui/badge'
import CmCard from '@cmvue/ui/card'
import CmEmpty from '@cmvue/ui/empty'
import CmStatCard from '@cmvue/ui/stat-card'
import { api, userRole } from './api'
import type { loadNavigation } from './generated/navigation'

type NavigationItem = Awaited<ReturnType<typeof loadNavigation>>[number]

const navigation = inject<Ref<NavigationItem[]>>('systemAdminNavigation', ref([]))
const modules = computed(() => navigation.value)
const roleLabel = computed(() => userRole.value || 'Unknown')
const apiHealth = ref('Checking')
const healthTone = computed(() =>
  apiHealth.value === 'Online' ? 'success' : apiHealth.value === 'Checking' ? 'neutral' : 'warning',
)

onMounted(async () => {
  try {
    const result = await api.GET('/health/ready')
    apiHealth.value = result.response.ok ? 'Online' : 'Unavailable'
  } catch {
    apiHealth.value = 'Unavailable'
  }
})

const moduleGroups = computed(() => {
  const categories = [
    {
      title: 'People & access',
      description: 'Manage accounts and role permissions.',
      names: ['users', 'rbac'],
    },
    {
      title: 'Platform',
      description: 'Configure menus, settings, and shared data.',
      names: ['menus', 'configuration', 'dictionaries'],
    },
    {
      title: 'Governance',
      description: 'Review recorded administrative activity.',
      names: ['audit'],
    },
  ]
  const known = new Set(categories.flatMap((category) => category.names))
  const groups = categories
    .map(({ title, description, names }) => ({
      title,
      description,
      items: modules.value.filter((item) => names.includes(item.name)),
    }))
    .filter((group) => group.items.length)
  const other = modules.value.filter((item) => !known.has(item.name))
  if (other.length) {
    groups.push({
      title: 'Other modules',
      description: 'Additional modules enabled for this workspace.',
      items: other,
    })
  }
  return groups
})
</script>

<template>
  <section class="workspace-overview">
    <div class="overview-heading">
      <div class="overview-heading__copy">
        <span class="overview-heading__eyebrow">SYSTEM OVERVIEW</span>
        <h2>Workspace at a glance</h2>
        <p>Your access and the tools available in this session.</p>
      </div>
      <div class="overview-meta" role="group" aria-label="Workspace status">
        <span class="overview-role">
          <span>Signed in as</span>
          <strong>{{ roleLabel }}</strong>
        </span>
        <div class="overview-health" :data-state="apiHealth.toLowerCase()" aria-live="polite">
          <span class="overview-health__dot" aria-hidden="true" />
          <span>API</span>
          <CmBadge :tone="healthTone">{{ apiHealth }}</CmBadge>
        </div>
      </div>
    </div>

    <section class="overview-summary" aria-label="Workspace summary">
      <CmStatCard
        label="Available modules"
        :value="modules.length"
        detail="Visible to your current role"
      />
      <div class="overview-context">
        <span class="overview-context__eyebrow">ACCESS-AWARE WORKSPACE</span>
        <p>Choose a workspace area to continue.</p>
        <span>Only modules returned for your active session appear here.</span>
      </div>
    </section>

    <div class="overview-section-heading">
      <div>
        <h3>Workspace modules</h3>
        <p>Open an area to manage the information available to your role.</p>
      </div>
      <CmBadge tone="accent">{{ modules.length }} {{ modules.length === 1 ? 'module' : 'modules' }}</CmBadge>
    </div>

    <div v-if="moduleGroups.length" class="overview-groups">
      <CmCard
        v-for="group in moduleGroups"
        :key="group.title"
        as="section"
        class="overview-group"
        :aria-label="group.title"
      >
        <div class="overview-group__heading">
          <div class="overview-group__copy">
            <h4>{{ group.title }}</h4>
            <p>{{ group.description }}</p>
          </div>
          <CmBadge>{{ group.items.length }}</CmBadge>
        </div>
        <nav class="overview-links" :aria-label="`${group.title} modules`">
          <RouterLink
            v-for="module in group.items"
            :key="module.name"
            class="overview-link"
            :to="module.path"
          >
            <span class="overview-link__copy">
              <strong>{{ module.label }}</strong>
              <span>{{ module.permission ?? 'Workspace module' }}</span>
            </span>
            <span class="overview-link__action" aria-hidden="true">Open <span>→</span></span>
          </RouterLink>
        </nav>
      </CmCard>
    </div>

    <CmCard v-else class="overview-empty" title="Workspace modules">
      <CmEmpty
        title="No modules are available"
        description="There are no workspace modules available to this session."
      />
    </CmCard>
  </section>
</template>

<style scoped>
.workspace-overview {
  display: grid;
  gap: clamp(1.25rem, 2.4vw, 2rem);
  min-inline-size: 0;
}

.overview-heading {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 0.75rem 1.5rem;
  min-inline-size: 0;
}

.overview-heading__copy {
  display: grid;
  gap: 0.25rem;
  min-inline-size: 0;
}

.overview-heading__eyebrow {
  color: var(--cm-text-secondary, var(--cm-muted, #5f6b7a));
  font-size: 0.72rem;
  font-weight: 700;
  letter-spacing: 0.09em;
}

.overview-heading h2,
.overview-heading p {
  margin: 0;
}

.overview-heading h2 {
  color: var(--cm-text-primary, var(--cm-text, CanvasText));
  font-family: var(--cm-font-heading, inherit);
  font-size: 1.25rem;
  letter-spacing: -0.015em;
  line-height: 1.3;
}

.overview-heading p {
  color: var(--cm-text-secondary, var(--cm-muted, #5f6b7a));
  font-size: 0.875rem;
}

.overview-meta {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  flex-wrap: wrap;
  gap: 0.5rem 1rem;
  min-inline-size: 0;
}

.overview-role,
.overview-health {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 0.5rem;
  min-block-size: 2.25rem;
}

.overview-role {
  color: var(--cm-text-secondary, var(--cm-muted, #5f6b7a));
}

.overview-role strong {
  color: var(--cm-text-primary, var(--cm-text, CanvasText));
  font-weight: 650;
  text-transform: capitalize;
}

.overview-health {
  gap: 0.55rem;
  color: var(--cm-text-secondary, var(--cm-muted, #5f6b7a));
  font-size: 0.9rem;
}

.overview-health__dot {
  inline-size: 0.55rem;
  block-size: 0.55rem;
  border-radius: 50%;
  background: var(--cm-text-muted, #7a8492);
}

.overview-health[data-state='online'] .overview-health__dot {
  background: var(--cm-success, #16834a);
}

.overview-health[data-state='unavailable'] .overview-health__dot {
  background: var(--cm-warning, #9a6700);
}

.overview-summary {
  display: grid;
  grid-template-columns: minmax(13rem, 0.75fr) minmax(0, 1.65fr);
  gap: 1rem;
  min-inline-size: 0;
}

.overview-context {
  display: grid;
  align-content: center;
  gap: 0.35rem;
  min-inline-size: 0;
  padding: clamp(1rem, 2vw, 1.5rem);
  border: 1px solid var(--cm-border, #d7dee7);
  border-radius: var(--cm-radius-md, 0.75rem);
  background: var(--cm-bg-subtle, var(--cm-bg-surface, Canvas));
}

.overview-context__eyebrow {
  color: var(--cm-text-secondary, var(--cm-muted, #5f6b7a));
  font-size: 0.72rem;
  font-weight: 700;
  letter-spacing: 0.09em;
}

.overview-context p,
.overview-context span:last-child {
  margin: 0;
}

.overview-context p {
  color: var(--cm-text-primary, var(--cm-text, CanvasText));
  font-size: 1.05rem;
  font-weight: 650;
}

.overview-context span:last-child,
.overview-section-heading p,
.overview-group__heading p,
.overview-link__copy > span {
  color: var(--cm-text-secondary, var(--cm-muted, #5f6b7a));
}

.overview-context span:last-child {
  font-size: 0.875rem;
}

.overview-section-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 1rem;
  min-inline-size: 0;
  padding-block-start: 0.25rem;
}

.overview-section-heading h3,
.overview-section-heading p,
.overview-group__heading h4,
.overview-group__heading p {
  margin: 0;
}

.overview-section-heading h3 {
  font-family: var(--cm-font-heading, inherit);
  color: var(--cm-text-primary, var(--cm-text, CanvasText));
  font-size: 1.15rem;
  letter-spacing: -0.015em;
}

.overview-section-heading p {
  margin-block-start: 0.2rem;
  font-size: 0.875rem;
}

.overview-groups {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  align-items: start;
  gap: 1rem;
}

.overview-group {
  min-inline-size: 0;
  block-size: 100%;
}

.overview-group__heading {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 0.65rem;
  min-block-size: 3.5rem;
  margin-block-end: 0.85rem;
}

.overview-group__copy {
  min-inline-size: 0;
}

.overview-group__heading h4 {
  color: var(--cm-text-primary, var(--cm-text, CanvasText));
  font-family: var(--cm-font-heading, inherit);
  font-size: 1rem;
  line-height: 1.35;
}

.overview-group__heading p {
  margin-block-start: 0.25rem;
  font-size: 0.82rem;
  line-height: 1.45;
}

.overview-links {
  display: grid;
  gap: 0.55rem;
}

.overview-link {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.75rem;
  min-inline-size: 0;
  min-block-size: 3.5rem;
  padding: 0.7rem 0.75rem;
  border: 1px solid var(--cm-border, #d7dee7);
  border-radius: var(--cm-radius-sm, 0.5rem);
  color: inherit;
  background: var(--cm-bg-surface, var(--cm-surface, Canvas));
  text-decoration: none;
  transition: border-color 120ms ease, background-color 120ms ease, transform 120ms ease;
}

.overview-link:hover {
  border-color: var(--cm-accent, LinkText);
  background: var(--cm-bg-subtle, var(--cm-bg-surface, Canvas));
  transform: translateY(-1px);
}

.overview-link:focus-visible {
  outline: 3px solid var(--cm-focus, Highlight);
  outline-offset: 2px;
}

.overview-link__copy {
  display: grid;
  gap: 0.15rem;
  min-inline-size: 0;
}

.overview-link__copy strong,
.overview-link__copy > span {
  overflow-wrap: anywhere;
}

.overview-link__copy strong {
  color: var(--cm-text-primary, var(--cm-text, CanvasText));
  font-size: 0.92rem;
  font-weight: 650;
}

.overview-link__copy > span {
  font-size: 0.76rem;
}

.overview-link__action {
  display: inline-flex;
  align-items: center;
  gap: 0.35rem;
  flex: none;
  color: var(--cm-accent, LinkText);
  font-size: 0.78rem;
  font-weight: 650;
}

.overview-link__action span {
  font-size: 1rem;
  line-height: 1;
}

@media (max-width: 72rem) {
  .overview-groups {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 48rem) {
  .overview-summary {
    grid-template-columns: minmax(0, 1fr);
  }

  .overview-groups {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (max-width: 30rem) {
  .overview-heading {
    align-items: flex-start;
    flex-direction: column;
  }

  .overview-meta {
    justify-content: flex-start;
  }

  .overview-section-heading {
    align-items: flex-start;
    flex-direction: column;
  }

  .overview-group__heading {
    min-block-size: auto;
  }
}

@media (prefers-reduced-motion: reduce) {
  .overview-link {
    transition: none;
  }
}
</style>
