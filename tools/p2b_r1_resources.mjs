import { createHash } from 'node:crypto'
import { createRequire } from 'node:module'
import { mkdirSync, readFileSync, readdirSync, statSync, writeFileSync } from 'node:fs'
import { gzipSync } from 'node:zlib'
import { dirname, extname, isAbsolute, join, relative, resolve, sep } from 'node:path'
import { fileURLToPath } from 'node:url'
import { homedir } from 'node:os'
const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const budgets = { first_screen_js_gzip_bytes: 122880, first_screen_css_gzip_bytes: 25600 }
const apps = {
  'system-admin': {
    dist: configuredPath('CM_P2B_SYSTEM_ADMIN_DIST', join(root, 'examples/system-admin/web/dist')),
    manifest: configuredPath(
      'CM_P2B_SYSTEM_ADMIN_ARCHIVE_MANIFEST',
      join(root, 'examples/system-admin/.cmstack/build/vite-manifest.json'),
    ),
    route: '/system/users',
    api: '/api/v1/system/users',
    navigationLabel: 'Users',
    selector: 'main h1:has-text("Users"), main h2:has-text("Users")',
    dashboardApi: '/health/ready',
    dashboardSelector:
      'main h1:has-text("Workspace at a glance"), main h2:has-text("Workspace at a glance")',
    prefix: 'CM_P2B_SYSTEM_ADMIN',
  },
  'invoice-desk': {
    dist: configuredPath('CM_P2B_INVOICE_DESK_DIST', join(root, 'examples/invoice-desk/web/dist')),
    manifest: configuredPath(
      'CM_P2B_INVOICE_DESK_ARCHIVE_MANIFEST',
      join(root, 'examples/invoice-desk/.cmstack/build/vite-manifest.json'),
    ),
    route: '/invoices',
    api: '/api/v1/invoices',
    selector: '#invoices-title',
    dashboardApi: '/api/v1/invoices',
    dashboardSelector: '[aria-label="Invoice overview"]',
    prefix: 'CM_P2B_INVOICE_DESK',
  },
}
function configuredPath(key, defaultPath) {
  if (!Object.hasOwn(process.env, key)) return { path: resolve(defaultPath), error: null }
  const value = process.env[key]
  return value?.trim()
    ? { path: resolve(value), error: null }
    : { path: null, error: `${key} is set but empty.` }
}
function describePath(path) {
  if (!path) return null
  const absolute = resolve(path)
  const fromRoot = relative(root, absolute)
  if (
    fromRoot === '' ||
    (!isAbsolute(fromRoot) && fromRoot !== '..' && !fromRoot.startsWith(`..${sep}`))
  )
    return fromRoot.replaceAll('\\', '/') || '.'
  const home = resolve(homedir())
  const fromHome = relative(home, absolute)
  if (
    fromHome === '' ||
    (!isAbsolute(fromHome) && fromHome !== '..' && !fromHome.startsWith(`..${sep}`))
  )
    return `[external]/~/${fromHome.replaceAll('\\', '/') || '.'}`
  return `[external]/${absolute.replaceAll('\\', '/').replace(/(\/(?:Users|home)\/)[^/]+(?=\/|$)/gi, '$1[redacted]')}`
}
const leakRules = [
  ['component source marker', /\bdata-cm-source\b/gi],
  ['hardcoded source path', /(?:packages|src)\/[^\s"'`<>]{1,240}\.(?:vue|tsx?|jsx?)/gi],
  ['Studio metadata', /\b(?:CMStudio|cm-studio|studio[_ -]?metadata|data-cm-studio)\b/gi],
  [
    'debug artifact',
    /(?:\bdebugger\s*;|\bconsole\.debug\s*\(|__VUE_DEVTOOLS|__VUE_HMR_RUNTIME__)/g,
  ],
  ['source-map reference', /[#@]\s*sourceMappingURL\s*=\s*[^\s*]+/g],
]
const hash = (bytes) => createHash('sha256').update(bytes).digest('hex')
function walk(dir) {
  return readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    const p = join(dir, e.name)
    return e.isDirectory() ? walk(p) : e.isFile() ? [p] : []
  })
}
function isFile(path) {
  try {
    return statSync(path).isFile()
  } catch {
    return false
  }
}
function isDirectory(path) {
  try {
    return statSync(path).isDirectory()
  } catch {
    return false
  }
}
function inventory(dist) {
  const paths = walk(dist).sort()
  const assets = paths.map((path) => {
    const b = readFileSync(path)
    return {
      path: relative(dist, path).replaceAll('\\', '/'),
      bytes: b.length,
      gzip_level_9_bytes: gzipSync(b, { level: 9 }).length,
      sha256: hash(b),
    }
  })
  const sum = (selected) => ({
    files: selected.length,
    raw_bytes: selected.reduce((n, f) => n + f.bytes, 0),
    gzip_level_9_bytes: selected.reduce((n, f) => n + f.gzip_level_9_bytes, 0),
  })
  const js = assets.filter((a) => /\.(?:m?js)$/i.test(a.path)),
    css = assets.filter((a) => extname(a.path).toLowerCase() === '.css')
  return {
    files: assets.length,
    raw_bytes: assets.reduce((n, a) => n + a.bytes, 0),
    gzip_level_9_bytes: gzipSync(Buffer.concat(paths.map((path) => readFileSync(path))), {
      level: 9,
    }).length,
    javascript: sum(js),
    css: sum(css),
    assets,
  }
}
function scanLeaks(dist, paths) {
  const out = []
  for (const path of paths) {
    const file = relative(dist, path).replaceAll('\\', '/')
    if (file.endsWith('.map')) out.push({ kind: 'emitted source map', file })
    if (!/\.(?:html|m?js|css|json)$/i.test(file)) continue
    const text = readFileSync(path, 'utf8')
    for (const [kind, re] of leakRules) {
      re.lastIndex = 0
      for (const m of text.matchAll(re)) out.push({ kind, file, match: m[0].slice(0, 180) })
    }
  }
  return out
}
function assetPath(dist, url) {
  const pathname = decodeURIComponent(new URL(url).pathname).replace(/^\/+/, '')
  const target = resolve(dist, pathname)
  return target.startsWith(`${resolve(dist)}${sep}`) && isFile(target) ? target : null
}
function safeUrl(url, origin) {
  try {
    const u = new URL(url)
    return u.origin === origin ? u.origin + u.pathname : u.origin
  } catch {
    return '[invalid-url]'
  }
}
const playwrightModulePath = createRequire(import.meta.url).resolve('@playwright/test')
const nodeModulesRoot = resolve(root, 'node_modules')
const moduleFromNodeModules = relative(nodeModulesRoot, playwrightModulePath)
if (
  isAbsolute(moduleFromNodeModules) ||
  moduleFromNodeModules === '..' ||
  moduleFromNodeModules.startsWith(`..${sep}`)
)
  throw new Error('@playwright/test did not resolve from the repository-root node_modules.')
const playwrightManifest = JSON.parse(
  readFileSync(join(dirname(playwrightModulePath), 'package.json'), 'utf8'),
)
const browserRuntime = {
  playwright_package: '@playwright/test',
  playwright_version: playwrightManifest.version,
  playwright_module: relative(root, playwrightModulePath).replaceAll('\\', '/'),
  browser_channel: 'chromium',
  runner_cwd: '.',
}
async function capture(config, knownFileCount) {
  const env = process.env,
    prefix = config.prefix
  let baseUrl = env[`${prefix}_URL`],
    username = env[`${prefix}_USERNAME`],
    password = env[`${prefix}_PASSWORD`]
  const credPath = env[`${prefix}_CREDENTIALS_FILE`]
  if ((!username || !password) && credPath) {
    const c = JSON.parse(readFileSync(credPath, 'utf8'))
    username = c.username
    password = c.password
  }
  if (!baseUrl || !username || !password)
    return {
      status: 'UNVERIFIED',
      reason: `Missing ${prefix} URL or synthetic credentials.`,
      trace: 'disabled',
    }
  const base = new URL(baseUrl)
  if (!['http:', 'https:'].includes(base.protocol) || base.username || base.password)
    throw new Error('Base URL must be credential-free HTTP(S).')
  const origin = base.origin,
    { chromium } = await import('@playwright/test'),
    browser = await chromium.launch({ headless: true, channel: 'chromium' })
  const browserVersion = browser.version()
  const context = await browser.newContext(),
    page = await context.newPage(),
    failed = [],
    httpErrors = [],
    pageErrors = [],
    crossOrigin = [],
    responseAssets = new Map(),
    pendingAssetBodies = [],
    apiEvents = []
  page.on('requestfailed', (req) =>
    failed.push({ url: safeUrl(req.url(), origin), error: req.failure()?.errorText ?? 'unknown' }),
  )
  page.on('pageerror', (error) => pageErrors.push(error.message))
  page.on('request', (req) => {
    if (new URL(req.url()).origin !== origin) crossOrigin.push(safeUrl(req.url(), origin))
    const u = new URL(req.url())
    if (u.origin === origin && u.pathname === config.api)
      apiEvents.push({ phase: 'request', method: req.method(), path: u.pathname })
  })
  page.on('response', async (response) => {
    const u = new URL(response.url()),
      contentType = response.headers()['content-type'] ?? '',
      type =
        /(?:javascript|ecmascript)/i.test(contentType) || /\.(?:m?js)$/i.test(u.pathname)
          ? 'javascript'
          : /text\/css/i.test(contentType) || /\.css$/i.test(u.pathname)
            ? 'css'
            : null
    if (u.origin !== origin) return
    if (u.pathname === config.api)
      apiEvents.push({
        phase: 'response',
        method: response.request().method(),
        path: u.pathname,
        status: response.status(),
      })
    if (
      response.status() >= 400 &&
      !(response.status() === 401 && u.pathname === '/api/v1/auth/session')
    )
      httpErrors.push({ url: safeUrl(response.url(), origin), status: response.status() })
    if (!type) return
    const key = response.url()
    const bodyTask = (async () => {
      try {
        responseAssets.set(key, { status: response.status(), type, body: await response.body() })
      } catch (error) {
        responseAssets.set(key, { status: response.status(), type, body_error: String(error) })
      }
    })()
    pendingAssetBodies.push(bodyTask)
  })
  try {
    await page.goto(new URL('/dashboard', baseUrl).toString(), { waitUntil: 'domcontentloaded' })
    await page.locator('#username').fill(username)
    await page.locator('#password').fill(password)
    await page.getByRole('button', { name: /sign in|log in/i }).click()
    await page.locator('nav:visible').first().waitFor({ state: 'visible' })
    await page.waitForLoadState('networkidle')
    await Promise.all(pendingAssetBodies)
    failed.length = 0
    httpErrors.length = 0
    pageErrors.length = 0
    crossOrigin.length = 0
    responseAssets.clear()
    pendingAssetBodies.length = 0
    const cdp = await context.newCDPSession(page)
    await cdp.send('Network.setBypassServiceWorker', { bypass: true })
    await cdp.send('Network.enable')
    await cdp.send('Network.clearBrowserCache')
    await cdp.send('Network.setCacheDisabled', { cacheDisabled: true })
    await page.evaluate(() => performance.clearResourceTimings())
    const apiResponsePromise = page.waitForResponse(
      (r) => {
        const u = new URL(r.url())
        return u.origin === origin && u.pathname === config.api && r.request().method() === 'GET'
      },
      { timeout: 20000 },
    )
    const routeNavigation = config.navigationLabel
      ? page.getByRole('link', { name: config.navigationLabel, exact: true }).click()
      : page.goto(new URL(config.route, baseUrl).toString(), { waitUntil: 'domcontentloaded' })
    const [, apiResponse] = await Promise.all([routeNavigation, apiResponsePromise])
    if (!apiResponse.ok()) throw new Error(`Business API returned HTTP ${apiResponse.status()}.`)
    await page.locator(config.selector).first().waitFor({ state: 'visible', timeout: 20000 })
    await page.waitForLoadState('networkidle')
    await Promise.all(pendingAssetBodies)
    const timing = await page.evaluate(() =>
      performance
        .getEntriesByType('resource')
        .filter((e) => /\.(?:m?js|css)(?:[?#]|$)/i.test(e.name))
        .map((e) => ({
          url: e.name,
          encoded: e.encodedBodySize,
          transfer: e.transferSize,
          initiator: e.initiatorType,
        })),
    )
    const assets = [],
      seen = new Set()
    const timingsByUrl = new Map(timing.map((entry) => [entry.url, entry]))
    const observed = new Set([...timingsByUrl.keys(), ...responseAssets.keys()])
    for (const url of observed) {
      const entry = timingsByUrl.get(url) ?? {
        url,
        encoded: null,
        transfer: null,
        initiator: 'response',
      }
      if (seen.has(entry.url)) continue
      seen.add(entry.url)
      const u = new URL(entry.url)
      if (u.origin !== origin) {
        crossOrigin.push(safeUrl(entry.url, origin))
        continue
      }
      const served = responseAssets.get(entry.url),
        path = assetPath(config.dist, entry.url),
        distBytes = path ? readFileSync(path) : null
      const servedHash = served?.body ? hash(served.body) : null,
        distHash = distBytes ? hash(distBytes) : null
      assets.push({
        url: safeUrl(entry.url, origin),
        path: path ? relative(config.dist, path).replaceAll('\\', '/') : null,
        type: served?.type ?? (/\.(?:m?js)$/i.test(u.pathname) ? 'javascript' : 'css'),
        status: served?.status ?? null,
        browser_encoded_body_bytes:
          Number.isFinite(entry.encoded) && entry.encoded > 0 ? entry.encoded : null,
        browser_transfer_bytes:
          Number.isFinite(entry.transfer) && entry.transfer > 0 ? entry.transfer : null,
        gzip_level_9_bytes: distBytes ? gzipSync(distBytes, { level: 9 }).length : null,
        served_sha256: servedHash,
        dist_sha256: distHash,
        matches_dist: Boolean(servedHash && servedHash === distHash),
        response_body_error: served?.body_error ?? null,
        initiator_type: entry.initiator,
      })
    }
    const totals = (type) => {
      const list = assets.filter((a) => a.type === type),
        mapped =
          list.length > 0 &&
          list.every(
            (a) =>
              a.gzip_level_9_bytes !== null &&
              a.matches_dist &&
              a.status !== null &&
              a.status < 400,
          )
      return {
        gzip_level_9_bytes: mapped ? list.reduce((n, a) => n + a.gzip_level_9_bytes, 0) : null,
        browser_encoded_body_bytes:
          list.length && list.every((a) => a.browser_encoded_body_bytes !== null)
            ? list.reduce((n, a) => n + a.browser_encoded_body_bytes, 0)
            : null,
        browser_transfer_bytes:
          list.length && list.every((a) => a.browser_transfer_bytes !== null)
            ? list.reduce((n, a) => n + a.browser_transfer_bytes, 0)
            : null,
      }
    }
    const js = totals('javascript'),
      css = totals('css'),
      unmapped = assets.filter(
        (a) => !a.path || !a.matches_dist || a.status === null || a.status >= 400,
      )
    const budget =
      js.gzip_level_9_bytes !== null &&
      css.gzip_level_9_bytes !== null &&
      js.gzip_level_9_bytes <= budgets.first_screen_js_gzip_bytes &&
      css.gzip_level_9_bytes <= budgets.first_screen_css_gzip_bytes &&
      !unmapped.length
        ? 'PASS'
        : 'FAIL'
    await cdp.detach()
    const status =
      budget === 'PASS' &&
      !failed.length &&
      !httpErrors.length &&
      !pageErrors.length &&
      !crossOrigin.length
        ? 'PASS'
        : 'FAIL'
    return {
      status,
      base_url: origin,
      browser_version: browserVersion,
      trace: 'disabled',
      request_failures: failed,
      http_errors: httpErrors,
      page_errors: pageErrors,
      cross_origin_requests: [...new Set(crossOrigin)],
      route: {
        path: config.route,
        api: { path: config.api, status: apiResponse.status() },
        assets,
        unmapped_or_mismatched_assets: unmapped.map((a) => a.url),
        javascript: js,
        css,
        budget_status: budget,
        build_file_count: knownFileCount,
      },
    }
  } catch (e) {
    let routeDiagnostics = null
    try {
      routeDiagnostics = await page.evaluate(() => ({
        url: `${location.origin}${location.pathname}`,
        title: document.title,
        headings: [...document.querySelectorAll('h1,h2')].map((item) =>
          (item.textContent ?? '').trim().slice(0, 120),
        ),
        navigationLinks: [...document.querySelectorAll('nav a')].map((link) => ({
          label: (link.textContent ?? '').trim().slice(0, 100),
          path: new URL(link.href, location.href).pathname,
        })),
      }))
    } catch {
      routeDiagnostics = { unavailable: true }
    }
    return {
      status: 'FAIL',
      base_url: origin,
      error: e instanceof Error ? e.message : String(e),
      trace: 'disabled',
      request_failures: failed,
      http_errors: httpErrors,
      page_errors: pageErrors,
      cross_origin_requests: [...new Set(crossOrigin)],
      route_diagnostics: routeDiagnostics,
      api_events: apiEvents,
    }
  } finally {
    await context.close()
    await browser.close()
  }
}
const stamp = new Date().toISOString().replaceAll(':', '').replaceAll('.', '-'),
  outDirSetting = configuredPath(
    'CM_P2B_R1_RESOURCES_OUT_DIR',
    join(root, 'reports/p2b-r1/resources'),
  ),
  outDir = outDirSetting.path
if (outDirSetting.error) throw new Error(outDirSetting.error)
mkdirSync(outDir, { recursive: true })
const results = {}
const requestedApps = process.env.CM_P2B_R1_RESOURCE_APPS?.split(',')
  .map((id) => id.trim())
  .filter(Boolean)
const selectedApps = requestedApps
  ? Object.fromEntries(
      requestedApps.filter((id) => Object.hasOwn(apps, id)).map((id) => [id, apps[id]]),
    )
  : apps
if (requestedApps?.some((id) => !Object.hasOwn(apps, id)))
  throw new Error(
    `Unknown app in CM_P2B_R1_RESOURCE_APPS: ${requestedApps.filter((id) => !Object.hasOwn(apps, id)).join(', ')}`,
  )
for (const [id, config] of Object.entries(selectedApps)) {
  const sources = {
    dist: describePath(config.dist.path),
    archive_manifest: describePath(config.manifest.path),
  }
  if (config.dist.error || config.manifest.error) {
    results[id] = {
      status: 'UNVERIFIED',
      reason: config.dist.error ?? config.manifest.error,
      sources,
    }
    continue
  }
  if (!isFile(config.manifest.path)) {
    results[id] = {
      status: 'UNVERIFIED',
      reason: `Missing archive build manifest at ${sources.archive_manifest}.`,
      sources,
    }
    continue
  }
  if (!isDirectory(config.dist.path)) {
    results[id] = {
      status: 'UNVERIFIED',
      reason: `Missing production dist directory at ${sources.dist}.`,
      sources,
    }
    continue
  }
  const paths = walk(config.dist.path),
    build = inventory(config.dist.path),
    distManifestPaths = paths
      .filter((path) => path.split(sep).at(-1) === 'manifest.json')
      .map((path) => relative(config.dist.path, path).replaceAll('\\', '/')),
    leaks = scanLeaks(config.dist.path, paths),
    dashboard = await capture(
      {
        ...config,
        dist: config.dist.path,
        route: '/dashboard',
        navigationLabel: null,
        api: config.dashboardApi,
        selector: config.dashboardSelector,
      },
      paths.length,
    ),
    business = await capture({ ...config, dist: config.dist.path }, paths.length),
    browser = {
      status:
        dashboard.status === 'FAIL' || business.status === 'FAIL'
          ? 'FAIL'
          : dashboard.status === 'UNVERIFIED' || business.status === 'UNVERIFIED'
            ? 'UNVERIFIED'
            : 'PASS',
      base_url: dashboard.base_url ?? business.base_url,
      trace: 'disabled',
      request_failures: [
        ...(dashboard.request_failures ?? []),
        ...(business.request_failures ?? []),
      ],
      http_errors: [...(dashboard.http_errors ?? []), ...(business.http_errors ?? [])],
      page_errors: [...(dashboard.page_errors ?? []), ...(business.page_errors ?? [])],
      cross_origin_requests: [
        ...new Set([
          ...(dashboard.cross_origin_requests ?? []),
          ...(business.cross_origin_requests ?? []),
        ]),
      ],
      capture_diagnostics: [dashboard, business].map((capture) => ({
        path: capture.route?.path ?? null,
        route: capture.route_diagnostics ?? null,
        api_events: capture.api_events ?? [],
      })),
      pages: [dashboard.route, business.route].filter(Boolean),
      errors: [dashboard.error, business.error].filter(Boolean),
    }
  results[id] = {
    status:
      leaks.length || distManifestPaths.length > 0 || browser.status === 'FAIL'
        ? 'FAIL'
        : browser.status === 'PASS'
          ? 'PASS'
          : 'UNVERIFIED',
    sources,
    build_identity: {
      archive_manifest: {
        path: sources.archive_manifest,
        sha256: hash(readFileSync(config.manifest.path)),
        in_published_dist: false,
      },
      published_dist_manifest: {
        present: distManifestPaths.length > 0,
        paths: distManifestPaths,
      },
      inventory_sha256: hash(build.assets.map((a) => `${a.path}\0${a.sha256}`).join('\n')),
    },
    browser,
    build_inventory: build,
    leakage_scan: { status: leaks.length ? 'FAIL' : 'PASS', findings: leaks },
  }
}
const states = Object.values(results).map((r) => r.status),
  overall = states.includes('FAIL') ? 'FAIL' : states.includes('UNVERIFIED') ? 'UNVERIFIED' : 'PASS'
const report = {
  schema_version: 2,
  task: 'P2-B-R1 production resource audit',
  measured_at: new Date().toISOString(),
  browser_runtime: browserRuntime,
  overall_status: overall,
  evidence_stage: overall === 'PASS' ? 'browser-captured' : 'preliminary-or-partial',
  output_directory: describePath(outDir),
  budgets,
  method: {
    first_screen:
      'Synthetic login at Dashboard followed by the business view in separate Chromium contexts with browser cache disabled and Service Workers bypassed. System Admin Users is reached through its authenticated sidebar link; Invoice Desk uses direct route navigation. A successful business GET and route-specific heading gate readiness. First-party loaded JS/CSS are matched by response-body SHA-256 to production dist. Calculated gzip level 9 is budgeted separately from browser encoded-body and transfer bytes. Unavailable or unmapped values remain null and fail the measurement.',
    full_build:
      'Complete emitted dist inventory with no file exclusions, per-file raw bytes, gzip level 9 and SHA-256. Reads the configured archive build manifest (default examples/<app>/.cmstack/build/vite-manifest.json) as build metadata outside the published dist and records its SHA-256. Records the configured source paths, repository-relative where possible and with external home/user segments redacted. Asserts no manifest.json is present in dist. Aggregate gzip uses sorted concatenated file bytes.',
    leakage:
      'Scans built HTML, JS, CSS and JSON for component source markers and paths, Studio metadata, debug artifacts and source-map references, and flags emitted .map files.',
    exclusions:
      'Windows observations do not certify Linux memory/runtime budgets. Tracing is disabled. Credentials, cookies and logs are excluded from evidence.',
  },
  apps: results,
}
const out = join(outDir, `run-${stamp}.json`)
writeFileSync(out, `${JSON.stringify(report, null, 2)}\n`)
console.log(`${overall}: ${describePath(out)}`)
for (const [id, r] of Object.entries(results))
  console.log(
    `${id}: ${r.status}; browser=${r.browser?.status ?? 'UNVERIFIED'}; leakage=${r.leakage_scan?.status ?? 'UNVERIFIED'}`,
  )

if (overall === 'FAIL') process.exitCode = 1
