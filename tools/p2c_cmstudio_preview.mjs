import { createRequire } from 'node:module'
import path from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const repository = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const workspace = path.join(repository, 'examples/cmstudio-preview')
const webRoot = path.join(workspace, 'web')
const cmvueRoot = path.join(repository, 'packages/cmvue')
const referenceWeb = path.join(repository, 'apps/reference/web')
const require = createRequire(path.join(referenceWeb, 'package.json'))
const { createServer } = await import(pathToFileURL(require.resolve('vite')).href)
const vue = (await import(pathToFileURL(require.resolve('@vitejs/plugin-vue')).href)).default
const cmvuePackage = require(path.join(cmvueRoot, 'package.json'))
const aliases = Object.entries(cmvuePackage.exports)
  .filter(([, target]) => typeof target === 'string')
  .map(([specifier, target]) => ({
    find: `@cmvue/ui${specifier.slice(1)}`,
    replacement: path.resolve(cmvueRoot, target),
  }))
const { cmStudio } = await import(pathToFileURL(path.join(cmvueRoot, 'studio/vite.mjs')).href)

const server = await createServer({
  configFile: false,
  root: webRoot,
  plugins: [
    cmStudio({
      workspace,
      frontendSource: 'web/src',
      allowedPaths: ['web/src/pages'],
      entryFile: 'web/src/pages/StudioDemo.vue',
      python: path.join(repository, '.venv/Scripts/python.exe'),
      node: process.execPath,
      vueModuleRoot: referenceWeb,
    }),
    vue(),
  ],
  resolve: {
    alias: [
      { find: /^vue$/, replacement: require.resolve('vue') },
      ...aliases,
    ],
    dedupe: ['vue'],
  },
  server: {
    host: '127.0.0.1',
    port: 8313,
    strictPort: true,
    fs: { allow: [workspace, cmvueRoot, referenceWeb] },
  },
  envDir: workspace,
})

await server.listen()
const address = server.httpServer.address()
const url = `http://127.0.0.1:${address.port}`
console.log(JSON.stringify({
  status: 'RUNNING',
  url,
  workbench: `${url}/__cmstudio/`,
  pid: process.pid,
  workspace,
  coreVersion: '0.2.3',
  cmvueVersion: cmvuePackage.version,
}))

let closing = false
async function closeServer() {
  if (closing) return
  closing = true
  await server.close()
  process.exit(0)
}
process.once('SIGINT', closeServer)
process.once('SIGTERM', closeServer)
