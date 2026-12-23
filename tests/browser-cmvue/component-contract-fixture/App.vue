<script setup lang="ts">
import { ref } from 'vue'
import CmAppShell from '../../../packages/cmvue/src/CmAppShell.vue'
import CmDescriptions from '../../../packages/cmvue/src/CmDescriptions.vue'
import CmDrawer from '../../../packages/cmvue/src/CmDrawer.vue'
import CmEmpty from '../../../packages/cmvue/src/CmEmpty.vue'
import CmNavigation from '../../../packages/cmvue/src/CmNavigation.vue'
import CmSidebar from '../../../packages/cmvue/src/CmSidebar.vue'
import CmToast from '../../../packages/cmvue/src/CmToast.vue'
import CmTopbar from '../../../packages/cmvue/src/CmTopbar.vue'

const columns = ref(6)
const detailsWidth = ref(700)
const descriptionsState = ref<'ready' | 'loading' | 'error' | 'empty'>('ready')
const emptyHeadingLevel = ref<2 | 3 | 4 | 5 | 6>(3)
const drawerOpen = ref(false)
const drawerCloseOnEscape = ref(false)
const drawerSide = ref<'left' | 'right'>('left')
const lastDrawerClose = ref('')

const navigation = [
  { label: 'Overview', href: '#overview', active: true },
  { label: 'Invoices', href: '#invoices' },
]
const details = [
  { key: 'reference', label: 'Reference', value: 'INV-2048', span: 2 },
  { key: 'customer', label: 'Customer', value: 'Northwind Studio' },
  { key: 'amount', label: 'Amount', value: '$1,234.56' },
  { key: 'status', label: 'Status', value: 'Awaiting payment' },
  { key: 'date', label: 'Due date', value: '2026-12-31' },
  { key: 'memo', label: 'Memo', value: 'Quarterly design services' },
]
</script>

<template>
  <CmAppShell layout="sidebar" sidebar-label="Test navigation">
    <template #sidebar>
      <CmSidebar label="Test navigation">
        <template #header><strong>CMStack test workspace</strong></template>
        <CmNavigation :items="navigation" label="Business sections" />
      </CmSidebar>
    </template>
    <template #topbar>
      <CmTopbar title="Component contract">
        <template #actions><span>Test account</span></template>
      </CmTopbar>
    </template>
    <template #page-header>
      <h1>Component contract checks</h1>
    </template>

    <section id="overview" aria-label="Details behavior">
      <h2>Descriptions</h2>
      <label>
        Columns
        <select v-model.number="columns" aria-label="Column count">
          <option :value="5">5</option>
          <option :value="6">6</option>
        </select>
      </label>
      <label>
        State
        <select v-model="descriptionsState" aria-label="Descriptions state">
          <option value="ready">Ready</option>
          <option value="loading">Loading</option>
          <option value="error">Error</option>
          <option value="empty">Empty</option>
        </select>
      </label>
      <label>
        Detail width
        <select v-model.number="detailsWidth" aria-label="Detail width">
          <option :value="700">700</option>
          <option :value="500">500</option>
          <option :value="360">360</option>
        </select>
      </label>
      <div data-testid="details-host" :style="{ width: `${detailsWidth}px` }">
        <CmDescriptions
          :items="descriptionsState === 'empty' ? [] : details"
          :columns="columns"
          :loading="descriptionsState === 'loading'"
          :error="descriptionsState === 'error' ? 'Unable to load invoice details.' : undefined"
          bordered
        >
          <template #label-reference>Invoice reference</template>
          <template #amount="{ item }"
            ><strong>{{ item.value }}</strong></template
          >
          <template #loading>Loading invoice…</template>
          <template #empty>No invoice details.</template>
        </CmDescriptions>
      </div>
    </section>

    <section id="empty-state" aria-label="Empty state heading behavior">
      <h2>Empty state headings</h2>
      <label>
        Heading level
        <select v-model.number="emptyHeadingLevel" aria-label="Empty heading level">
          <option :value="2">2</option>
          <option :value="3">3</option>
          <option :value="4">4</option>
          <option :value="5">5</option>
          <option :value="6">6</option>
        </select>
      </label>
      <CmEmpty title="Default empty state" />
      <CmEmpty :heading-level="emptyHeadingLevel" title="Nested empty state" />
    </section>

    <section id="invoices" aria-label="Feedback behavior">
      <h2>Feedback and drawer</h2>
      <CmToast title="Saved" message="Invoice changes saved." tone="success" :dismissible="false" />
      <CmToast message="Payment needs review." tone="error" />
      <button type="button" @click="drawerOpen = true">Open test drawer</button>
      <label>
        Close on Escape
        <input v-model="drawerCloseOnEscape" type="checkbox" aria-label="Drawer Escape setting" />
      </label>
      <label>
        Drawer side
        <select v-model="drawerSide" aria-label="Drawer side">
          <option value="left">Left</option>
          <option value="right">Right</option>
        </select>
      </label>
      <CmDrawer
        v-model="drawerOpen"
        title="Invoice actions"
        description="Actions for the selected invoice."
        :side="drawerSide"
        :close-on-escape="drawerCloseOnEscape"
        @close="lastDrawerClose = $event"
      >
        <button type="button">Edit invoice</button>
        <template #footer><button type="button">Save changes</button></template>
      </CmDrawer>
      <output data-testid="drawer-close-reason">{{ lastDrawerClose }}</output>
    </section>
  </CmAppShell>
</template>

<style>
html {
  --cm-accent: #24588a;
  --cm-border: #a9b2bc;
  --cm-danger: #a11b28;
  --cm-focus: #1567aa;
  --cm-radius: 6px;
  --cm-surface: #fff;
  --cm-text: #20262d;
}

body {
  margin: 0;
}

section {
  display: grid;
  gap: 0.75rem;
  margin-block-end: 2rem;
}

[data-testid='details-host'] {
  container: test-details / inline-size;
  max-width: calc(100vw - 2rem);
}

select,
button {
  min-height: 2.5rem;
}
</style>
