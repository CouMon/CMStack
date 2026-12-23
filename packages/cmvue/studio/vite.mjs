import { randomBytes, timingSafeEqual } from 'node:crypto'
import { readFile } from 'node:fs/promises'
import { isIP } from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { spawn } from 'node:child_process'

const studioDirectory = path.dirname(fileURLToPath(import.meta.url))
const clientPath = path.join(studioDirectory, 'client.mjs')
const sfcPath = path.join(studioDirectory, 'sfc.mjs')
const workbenchPath = path.join(studioDirectory, 'workbench.html')
const workbenchScriptPath = path.join(studioDirectory, 'workbench.mjs')
const workbenchStylePath = path.join(studioDirectory, 'workbench.css')
// Keep the workbench self-contained when @cmvue/ui is consumed from its npm
// tarball. These files are the approved R2 proposal styles mirrored into the
// package at build time, so an installed developer preview never reaches back
// into the source checkout.
const proposalStylesPath = path.join(studioDirectory, 'styles')
const maxRequestBytes = 1_048_576

class PayloadTooLargeError extends Error {
  constructor() {
    super('Request exceeds the 1 MiB limit')
    this.name = 'PayloadTooLargeError'
  }
}

function loopbackAddress(server) {
  const address = server.httpServer?.address()
  const host = typeof address === 'object' && address
    ? address.address
    : (address ? null : (server.config.server.host ?? 'localhost'))
  if (host === 'localhost' || host === '::1' || host === '127.0.0.1') return true
  if (typeof host === 'string' && isIP(host) === 4) return host.startsWith('127.')
  return false
}

function send(response, status, value, extraHeaders = {}) {
  response.statusCode = status
  response.setHeader('content-type', 'application/json; charset=utf-8')
  response.setHeader('cache-control', 'no-store')
  for (const [name, content] of Object.entries(extraHeaders)) response.setHeader(name, content)
  response.end(JSON.stringify(value))
}

async function readJson(request) {
  const chunks = []
  let length = 0
  for await (const chunk of request) {
    length += chunk.length
    if (length > maxRequestBytes) throw new PayloadTooLargeError()
    chunks.push(chunk)
  }
  const value = JSON.parse(Buffer.concat(chunks).toString('utf8'))
  if (!value || typeof value !== 'object' || Array.isArray(value)) {
    throw new Error('Expected a JSON object')
  }
  return value
}

function callPython(python, workspace, allowedPaths, vueModuleRoot, request) {
  return new Promise((resolve, reject) => {
    const child = spawn(
      python,
      [
        '-m',
        'cmstack.studio_engine',
        '--workspace',
        workspace,
        ...allowedPaths.flatMap((scope) => ['--scope', scope]),
        '--sfc-tool',
        sfcPath,
        '--vue-module-root',
        vueModuleRoot,
      ],
      { cwd: workspace, stdio: ['pipe', 'pipe', 'pipe'], windowsHide: true },
    )
    const stdout = []
    let stderr = ''
    child.stdout.on('data', (chunk) => stdout.push(chunk))
    child.stderr.on('data', (chunk) => {
      stderr = `${stderr}${chunk}`.slice(-2000)
    })
    child.once('error', reject)
    child.once('close', (code) => {
      try {
        const result = JSON.parse(Buffer.concat(stdout).toString('utf8'))
        if (code !== 0 || result.error) reject(new Error(result.error || 'Studio engine failed'))
        else resolve(result.result)
      } catch (error) {
        reject(new Error(stderr || error.message))
      }
    })
    child.stdin.end(JSON.stringify(request))
  })
}

export function cmStudio(options = {}) {
  if (!options.workspace || !Array.isArray(options.allowedPaths) || !options.allowedPaths.length) {
    throw new TypeError('cmStudio requires workspace and allowedPaths')
  }
  const workspace = path.resolve(options.workspace)
  const allowedPaths = options.allowedPaths.map((scope) => {
    if (typeof scope !== 'string' || !scope || path.isAbsolute(scope) || scope.split(/[\\/]/).includes('..')) {
      throw new TypeError('allowedPaths must contain workspace-relative paths')
    }
    return scope
  })
  const python = options.python || 'python'
  const frontendSource = path.resolve(workspace, options.frontendSource || allowedPaths[0])
  const vueModuleRoot = path.resolve(
    workspace,
    options.vueModuleRoot || path.dirname(frontendSource),
  )
  const token = randomBytes(32).toString('hex')
  const tokenBuffer = Buffer.from(token)
  const defaultPath = options.entryFile || ''
  let viteServer
  let studioAvailable = false

  return {
    name: 'cmstack-studio-development-engine',
    apply: 'serve',
    enforce: 'pre',
    async transform(source, id) {
      const [filePath] = id.split('?', 1)
      if (!filePath.endsWith('.vue') || !viteServer || !studioAvailable) return null
      const absolute = path.resolve(filePath)
      const relative = path.relative(workspace, absolute).split(path.sep).join('/')
      if (
        relative.startsWith('../') ||
        path.isAbsolute(relative) ||
        !allowedPaths.some((scope) => relative === scope || relative.startsWith(`${scope}/`))
      ) {
        return null
      }
      const result = await new Promise((resolve, reject) => {
        const child = spawn(
          options.node || 'node',
          [sfcPath, workspace],
          { cwd: workspace, stdio: ['pipe', 'pipe', 'pipe'], windowsHide: true },
        )
        const output = []
        let errorText = ''
        child.stdout.on('data', (chunk) => output.push(chunk))
        child.stderr.on('data', (chunk) => {
          errorText += chunk
        })
        child.once('error', reject)
        child.once('close', (code) => {
          if (code !== 0) return reject(new Error(errorText || 'Cannot annotate Vue source'))
          try {
            resolve(JSON.parse(Buffer.concat(output).toString('utf8')))
          } catch (error) {
            reject(error)
          }
        })
        child.stdin.end(
          JSON.stringify({
            action: 'annotate',
            path: relative,
            text: source,
            vue_module_root: vueModuleRoot,
          }),
        )
      })
      return { code: result.text, map: null }
    },
    transformIndexHtml: {
      order: 'post',
      handler(html) {
        if (!studioAvailable) return html
        return html.replace(
          '</body>',
          '<script type="module" src="/__cmstudio/canvas.mjs"></script></body>',
        )
      },
    },
    configureServer(server) {
      viteServer = server
      if (!loopbackAddress(server)) {
        server.config.logger.warn(
          '[cmStudio] Disabled because the Vite server is not bound to a loopback address.',
        )
        return
      }
      studioAvailable = true
      server.middlewares.use(async (request, response, next) => {
        const requestUrl = new URL(request.url || '/', 'http://localhost')
        if (requestUrl.pathname === '/__cmstudio/' && request.method === 'GET') {
          response.statusCode = 200
          response.setHeader('content-type', 'text/html; charset=utf-8')
          response.setHeader('cache-control', 'no-store')
          response.end(await readFile(workbenchPath, 'utf8'))
          return
        }
        if (requestUrl.pathname === '/__cmstudio/workbench.mjs' && request.method === 'GET') {
          response.statusCode = 200
          response.setHeader('content-type', 'text/javascript; charset=utf-8')
          response.setHeader('cache-control', 'no-store')
          response.end(await readFile(workbenchScriptPath, 'utf8'))
          return
        }
        if (requestUrl.pathname === '/__cmstudio/workbench.css' && request.method === 'GET') {
          response.statusCode = 200
          response.setHeader('content-type', 'text/css; charset=utf-8')
          response.setHeader('cache-control', 'no-store')
          response.end(await readFile(workbenchStylePath, 'utf8'))
          return
        }
        if (requestUrl.pathname.startsWith('/__cmstudio/proposal/')) {
          const name = requestUrl.pathname.slice('/__cmstudio/proposal/'.length)
          if (!['tokens.css', 'base.css', 'studio.css'].includes(name)) {
            send(response, 404, { error: 'Proposal asset not found' })
            return
          }
          response.statusCode = 200
          response.setHeader('content-type', 'text/css; charset=utf-8')
          response.setHeader('cache-control', 'no-store')
          response.end(await readFile(path.join(proposalStylesPath, name), 'utf8'))
          return
        }
        if (requestUrl.pathname === '/__cmstudio/canvas.mjs' && request.method === 'GET') {
          response.statusCode = 200
          response.setHeader('content-type', 'text/javascript; charset=utf-8')
          response.setHeader('cache-control', 'no-store')
          response.end(await readFile(path.join(studioDirectory, 'canvas.mjs'), 'utf8'))
          return
        }
        if (requestUrl.pathname === '/__cmstudio/bootstrap.mjs' && request.method === 'GET') {
          response.statusCode = 200
          response.setHeader('content-type', 'text/javascript; charset=utf-8')
          response.setHeader('cache-control', 'no-store')
          response.end([
            `export { createCMStudioClient } from ${JSON.stringify('/__cmstudio/client-source.mjs')};`,
            `export const token = ${JSON.stringify(token)};`,
            `export const defaultPath = ${JSON.stringify(defaultPath)};`,
          ].join('\n'))
          return
        }
        if (requestUrl.pathname === '/__cmstudio/client.mjs' && request.method === 'GET') {
          response.statusCode = 200
          response.setHeader('content-type', 'text/javascript; charset=utf-8')
          response.setHeader('cache-control', 'no-store')
          response.end(`export { createCMStudioClient } from ${JSON.stringify('/__cmstudio/client-source.mjs')};\nexport const token = ${JSON.stringify(token)};\n`)
          return
        }
        if (requestUrl.pathname === '/__cmstudio/client-source.mjs' && request.method === 'GET') {
          response.statusCode = 200
          response.setHeader('content-type', 'text/javascript; charset=utf-8')
          response.setHeader('cache-control', 'no-store')
          response.end(await readFile(clientPath, 'utf8'))
          return
        }
        if (requestUrl.pathname !== '/__cmstudio/api') return next()
        if (request.method !== 'POST') {
          send(response, 405, { error: 'Method not allowed' }, { allow: 'POST' })
          return
        }
        const expectedOrigin = `${request.socket.encrypted ? 'https' : 'http'}://${request.headers.host}`
        if (request.headers.origin !== expectedOrigin) {
          send(response, 403, { error: 'Same-origin request required' })
          return
        }
        const supplied = Buffer.from(String(request.headers['x-cmstudio-token'] || ''))
        if (supplied.length !== tokenBuffer.length || !timingSafeEqual(supplied, tokenBuffer)) {
          send(response, 403, { error: 'Invalid Studio request token' })
          return
        }
        try {
          const body = await readJson(request)
          const result = await callPython(python, workspace, allowedPaths, vueModuleRoot, body)
          if (result?.written && typeof result.path === 'string') {
            const file = path.resolve(workspace, result.path)
            server.watcher.emit('change', file)
          }
          send(response, 200, { result })
        } catch (error) {
          const message = String(error?.message || 'Studio request failed').slice(0, 1000)
          send(response, error instanceof PayloadTooLargeError ? 413 : 400, { error: message })
        }
      })
    },
  }
}

export function sourceMappingBuildCheck(plugins) {
  return plugins.every((plugin) => plugin.apply === 'serve')
}

