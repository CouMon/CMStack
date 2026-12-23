<script setup lang="ts">
import { ref } from 'vue'
import CmDrawer from '../../../packages/cmvue/src/CmDrawer.vue'
import CmModal from '../../../packages/cmvue/src/CmModal.vue'
import CmToast from '../../../packages/cmvue/src/CmToast.vue'
import CmTooltip from '../../../packages/cmvue/src/CmTooltip.vue'

const modalOpen = ref(false)
const drawerOpen = ref(false)
const escapeEnabled = ref(true)
const viewportToastVisible = ref(false)
const viewportToastTwoVisible = ref(false)
const lastCloseReason = ref('')
</script>

<template>
  <main>
    <button id="open-modal" type="button" @click="modalOpen = true">Open modal</button>
    <button id="open-drawer" type="button" @click="drawerOpen = true">Open drawer</button>
    <button id="toggle-escape" type="button" @click="escapeEnabled = !escapeEnabled">
      Toggle Escape
    </button>
    <button id="show-toast" type="button" @click="viewportToastVisible = true">
      Show viewport toast
    </button>
    <button id="show-second-toast" type="button" @click="viewportToastTwoVisible = true">
      Show second viewport toast
    </button>

    <CmToast data-testid="inline-toast" message="Inline notification stays in flow." />
    <CmToast
      v-if="viewportToastVisible"
      data-testid="viewport-toast"
      placement="viewport"
      tone="success"
      message="Viewport notification."
      @dismiss="viewportToastVisible = false"
    />
    <CmToast
      v-if="viewportToastTwoVisible"
      data-testid="viewport-toast-two"
      placement="viewport"
      tone="warning"
      message="Second viewport notification."
      @dismiss="viewportToastTwoVisible = false"
    />

    <CmModal
      v-model="modalOpen"
      data-testid="feedback-modal"
      title="Feedback modal"
      :close-on-escape="escapeEnabled"
      :close-on-backdrop="true"
      @close="lastCloseReason = $event"
    >
      <CmTooltip text="Tooltip inside modal" :delay-duration="0">
        <template #trigger>
          <button id="modal-tooltip-trigger" type="button">Tooltip trigger</button>
        </template>
      </CmTooltip>
      <button id="modal-content-button" type="button">Modal content</button>
      <div style="block-size: 180vh">Long modal content</div>
      <template #footer>
        <button id="modal-footer-button" type="button">Modal footer</button>
      </template>
    </CmModal>

    <CmDrawer
      v-model="drawerOpen"
      data-testid="feedback-drawer"
      title="Feedback drawer"
      side="right"
      @close="lastCloseReason = $event"
    >
      <button id="drawer-content-button" type="button">Drawer content</button>
      <template #footer>
        <button id="drawer-footer-button" type="button">Drawer footer</button>
      </template>
    </CmDrawer>

    <output data-testid="close-reason">{{ lastCloseReason }}</output>
    <div style="block-size: 200vh">Page scroll content</div>
  </main>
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

main {
  min-height: 220vh;
  padding: 2rem;
}

button {
  min-height: 2.75rem;
  margin-inline-end: 0.5rem;
}
</style>
