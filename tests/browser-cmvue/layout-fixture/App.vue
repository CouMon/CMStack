<script setup lang="ts">
import { ref } from 'vue'
import CmAppShell from '../../../packages/cmvue/src/CmAppShell.vue'
import CmNavigation from '../../../packages/cmvue/src/CmNavigation.vue'
import CmSidebar from '../../../packages/cmvue/src/CmSidebar.vue'
import CmTopbar from '../../../packages/cmvue/src/CmTopbar.vue'
import CmPageHeader from '../../../packages/cmvue/src/CmPageHeader.vue'
import CmDescriptions from '../../../packages/cmvue/src/CmDescriptions.vue'
import '../../../packages/cmvue/src/theme.css'
import '../../../packages/cmvue/src/styles.css'
import '../../../packages/cmvue/src/feedback.css'

const layout = ref(new URLSearchParams(location.search).get('layout') ?? 'sidebar')
const descriptionsTest = new URLSearchParams(location.search).get('descriptionsTest') === '1'
const descriptionColumns = ref(6)
const descriptionWidth = ref(800)
const descriptionItems = [
  { key: 'wide', label: 'Wide detail', value: 'Spans all configured columns', span: 6 },
  { key: 'medium', label: 'Medium detail', value: 'Spans three configured columns', span: 3 },
  { key: 'item-1', label: 'Field one', value: 'Value one' },
  { key: 'item-2', label: 'Field two', value: 'Value two' },
  { key: 'item-3', label: 'Field three', value: 'Value three' },
  { key: 'item-4', label: 'Field four', value: 'Value four' },
  { key: 'item-5', label: 'Field five', value: 'Value five' },
  { key: 'item-6', label: 'Field six', value: 'Value six' },
]
const layouts = ['sidebar', 'topbar', 'rail', 'workspace', 'focus']
const items = Array.from({ length: 14 }, (_, index) => ({
  label: `Navigation section ${index + 1}`,
  href: `#section-${index + 1}`,
}))
</script>
<template>
  <main v-if="descriptionsTest" class="cm-descriptions-browser-fixture">
    <label>
      Columns
      <select v-model.number="descriptionColumns" aria-label="Descriptions columns">
        <option :value="5">5</option>
        <option :value="6">6</option>
      </select>
    </label>
    <label>
      Container width
      <select v-model.number="descriptionWidth" aria-label="Descriptions container width">
        <option :value="800">800</option>
        <option :value="700">700</option>
        <option :value="500">500</option>
        <option :value="360">360</option>
      </select>
    </label>
    <div data-testid="descriptions-host" :style="{ width: `${descriptionWidth}px` }">
      <CmDescriptions :items="descriptionItems" :columns="descriptionColumns" />
    </div>
  </main>
  <CmAppShell v-else :layout="layout" sidebar-label="Test navigation">
    <template #sidebar
      ><CmSidebar label="Test navigation"
        ><template #header><strong>Test workspace</strong></template
        ><CmNavigation :items="items" label="Sections" /></CmSidebar
    ></template>
    <template #topbar
      ><CmTopbar title="Test app"
        ><template #actions
          ><label
            >Layout
            <select v-model="layout" aria-label="Layout">
              <option v-for="item in layouts" :key="item">{{ item }}</option>
            </select></label
          ><button>Refresh</button><button>Sign out</button></template
        ></CmTopbar
      ></template
    >
    <template #page-header>
      <CmPageHeader title="Workspace content" description="Current workspace and available actions">
        <template #actions><button type="button">Page action</button></template>
      </CmPageHeader>
    </template>
    <section v-for="item in items" :id="item.href.slice(1)" :key="item.href">
      <h2>{{ item.label }}</h2>
      <p>Content used to verify document scrolling.</p>
    </section>
  </CmAppShell>
</template>

<style>
.cm-descriptions-browser-fixture {
  display: grid;
  align-content: start;
  gap: 1rem;
  padding: 1rem;
}
.cm-descriptions-browser-fixture label {
  display: flex;
  align-items: center;
  gap: 0.5rem;
}
.cm-descriptions-browser-fixture select {
  min-height: 2rem;
}
.cm-descriptions-browser-fixture [data-testid='descriptions-host'] {
  max-width: calc(100vw - 2rem);
}
</style>
