import { createServer } from '../../../../../apps/reference/web/node_modules/vite/dist/node/index.js'
import config from './vite.config.mjs'

const server = await createServer({
  ...config,
  configFile: false,
  server: { ...config.server, host: '127.0.0.1', port: 8138, strictPort: true },
})

await server.listen()
server.printUrls()
