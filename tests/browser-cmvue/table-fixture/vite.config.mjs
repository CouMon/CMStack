import { fileURLToPath } from 'node:url'
import vue from '../../../apps/reference/web/node_modules/@vitejs/plugin-vue/dist/index.mjs'

const root = fileURLToPath(new URL('.', import.meta.url))
const vueRuntime = fileURLToPath(
  new URL(
    '../../../apps/reference/web/node_modules/vue/dist/vue.runtime.esm-bundler.js',
    import.meta.url,
  ),
)

export default {
  root,
  plugins: [vue()],
  resolve: {
    alias: [{ find: 'vue', replacement: vueRuntime }],
  },
  server: {
    host: '127.0.0.1',
    strictPort: true,
  },
}
