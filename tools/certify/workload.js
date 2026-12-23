// Production HTTP through Nginx/TLS. Executed ONLY on the external load generator.
import http from 'k6/http'
import { check, fail } from 'k6'
import exec from 'k6/execution'
import { Counter, Trend } from 'k6/metrics'
const settings = JSON.parse(open(__ENV.CM_CERT_SETTINGS))
const base = settings.url
const phase = __ENV.CM_CERT_PHASE
const duration = Number(__ENV.CM_CERT_SECONDS)
const rate = Number(__ENV.CM_CERT_RATE)
const reads = new Trend('cm_read_ms', true)
const writes = new Trend('cm_write_ms', true)
const logins = new Trend('cm_login_ms', true)
const calls = new Counter('cm_business_requests')
const loginOk = new Counter('cm_login_success')
const loginLimited = new Counter('cm_login_limited')
const loginUnexpected = new Counter('cm_login_unexpected')
const statuses = new Counter('cm_status')
const isLogin = phase === 'login_burst' || phase === 'login_recovery'
export const options = {
  // The external runner pins the run certificate via Go's SSL_CERT_FILE.
  insecureSkipTLSVerify: false,
  summaryTrendStats: ['avg', 'min', 'med', 'max', 'p(95)', 'p(99)'],
  scenarios: {
    workload: {
      executor: 'constant-arrival-rate',
      rate: isLogin ? (phase === 'login_burst' ? 20 : 1) : rate,
      timeUnit: isLogin && phase === 'login_recovery' ? '5s' : '1s',
      duration: duration + 's',
      preAllocatedVUs: 40,
      maxVUs: 120,
      gracefulStop: '15s',
    },
  },
  thresholds: isLogin
    ? {
        checks: ['rate==1'],
        dropped_iterations: ['count==0'],
        cm_login_ms: ['p(99)<5000'],
        cm_login_success: ['count>0'],
      }
    : {
        checks: ['rate>0.999'],
        http_req_failed: ['rate<0.001'],
        dropped_iterations: ['count==0'],
        cm_read_ms: ['p(95)<100', 'p(99)<500'],
        cm_write_ms: ['p(95)<200', 'p(99)<500'],
      },
}
export function handleSummary(data) {
  return { [__ENV.CM_CERT_SUMMARY]: JSON.stringify(data) }
}
export function setup() {
  if (isLogin) return {}
  const response = http.post(
    base + '/api/v1/auth/login',
    JSON.stringify({ username: settings.username, password: settings.password }),
    { headers: { Origin: base, 'Content-Type': 'application/json' }, tags: { operation: 'setup' } },
  )
  if (response.status !== 200) fail('Setup login failed with ' + response.status)
  const cookie = Object.entries(response.cookies)
    .map(([name, value]) => name + '=' + value[0].value)
    .join('; ')
  const headers = {
    Origin: base,
    Cookie: cookie,
    'Content-Type': 'application/json',
    'X-CSRF-Token': response.json('csrf_token'),
  }
  const list = http.get(base + '/api/v1/items?limit=100', { headers })
  if (list.status !== 200 || list.json('items').length !== 100) fail('Benchmark fixture incomplete')
  return { headers, records: list.json('items') }
}
let item
export default function (data) {
  if (isLogin) {
    // All credentials are real; rotate accounts and revoke successful sessions.
    const n = exec.scenario.iterationInTest % 100
    const response = http.post(
      base + '/api/v1/auth/login',
      JSON.stringify({
        username: n === 0 ? settings.username : 'bench' + n,
        password: settings.password,
      }),
      { headers: { Origin: base, 'Content-Type': 'application/json' }, tags: { operation: phase }, timeout: '10s' },
    )
    statuses.add(1, { status: String(response.status), operation: phase })
    logins.add(response.timings.duration)
    loginOk.add(response.status === 200 ? 1 : 0)
    loginLimited.add(response.status === 429 ? 1 : 0)
    loginUnexpected.add(response.status !== 200 && response.status !== 429 ? 1 : 0)
    check(response, {
      'login outcome is correct': r => phase === 'login_burst' ? [200, 429].includes(r.status) : r.status === 200,
    })
    if (response.status === 200) {
      const out = http.post(base + '/api/v1/auth/logout', null, {
        headers: { Origin: base, 'X-CSRF-Token': response.json('csrf_token') },
        tags: { operation: 'logout' },
      })
      check(out, { 'login session revoked': r => r.status === 204 })
    }
    return
  }
  if (!item) item = { ...data.records[(__VU - 1) % data.records.length] }
  const operation = exec.scenario.iterationInTest % 10
  let response
  if (operation < 5) {
    response = http.get(base + '/api/v1/items/' + item.id, { headers: data.headers, timeout: '10s', tags: { operation: 'detail' } })
    reads.add(response.timings.duration)
  } else if (operation < 8) {
    response = http.get(base + '/api/v1/items?limit=20', { headers: data.headers, timeout: '10s', tags: { operation: 'list' } })
    reads.add(response.timings.duration)
  } else {
    response = http.patch(base + '/api/v1/items/' + item.id, JSON.stringify({
      title: item.title, description: item.description,
      status: item.status === 'open' ? 'done' : 'open', version: item.version,
    }), { headers: data.headers, timeout: '10s', tags: { operation: 'update' } })
    writes.add(response.timings.duration)
    if (response.status === 200) item = response.json()
  }
  calls.add(1)
  statuses.add(1, { status: String(response.status), operation: operation < 5 ? 'detail' : operation < 8 ? 'list' : 'update' })
  check(response, { 'business operation completed': r => r.status === 200 })
}
export function teardown(data) {
  if (!isLogin) {
    const response = http.post(base + '/api/v1/auth/logout', null, { headers: data.headers })
    check(response, { 'session revoked': r => r.status === 204 })
  }
}
