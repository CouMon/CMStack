import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { cmstackViteManifestRelocation } from '../../../tools/cmstack_vite_manifest.mjs'
export default defineConfig({
  plugins: [vue(), cmstackViteManifestRelocation()],
  build: { manifest: true },
  server: { proxy: { '/api': 'http://127.0.0.1:8000' } },
})
