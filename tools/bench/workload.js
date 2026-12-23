import http from 'k6/http'
import { check, fail } from 'k6'
import { Trend } from 'k6/metrics'
const readLatency = new Trend('read_latency', true)
const writeLatency = new Trend('write_latency', true)
const base = __ENV.CM_BENCH_URL
const secrets = JSON.parse(open(__ENV.CM_BENCH_CREDENTIALS))
const rate = Number(__ENV.CM_BENCH_RATE || 100)
const maxVUs = Math.max(80, rate * 3)
export const options = {
  summaryTrendStats: ['avg', 'min', 'med', 'max', 'p(90)', 'p(95)', 'p(99)'],
  insecureSkipTLSVerify: __ENV.CM_BENCH_SELF_SIGNED === '1',
  scenarios: {
    business: {
      executor: 'constant-arrival-rate',
      rate,
      timeUnit: '1s',
      duration: __ENV.CM_BENCH_DURATION || '600s',
      preAllocatedVUs: 40,
      maxVUs,
    },
  },
  thresholds: {
    http_req_failed: ['rate<0.001'],
    checks: ['rate>0.999'],
    dropped_iterations: ['count==0'],
    read_latency: ['p(95)<100', 'p(99)<500'],
    write_latency: ['p(95)<200', 'p(99)<500'],
  },
}
export function setup() {
  const login = http.post(
    base + '/api/v1/auth/login',
    JSON.stringify({ username: secrets.username, password: secrets.password }),
    { headers: { 'Content-Type': 'application/json', Origin: base } },
  )
  if (login.status !== 200) fail('Login failed: ' + login.status)
  const cookie = Object.entries(login.cookies)
    .map(([key, value]) => key + '=' + value[0].value)
    .join('; ')
  const headers = {
    'Content-Type': 'application/json',
    Origin: base,
    Cookie: cookie,
    'X-CSRF-Token': login.json('csrf_token'),
  }
  const list = http.get(base + '/api/v1/items?limit=100', { headers })
  if (list.status !== 200 || list.json('items').length < 80)
    fail('Requires benchmark seed: 100 users / 10000 items')
  return { headers }
}
let own
export default function (data) {
  if (!own) {
    const response = http.post(
      base + '/api/v1/items',
      JSON.stringify({
        title: 'Benchmark item ' + __VU,
        description: 'x'.repeat(1024),
        status: 'open',
      }),
      { headers: data.headers, tags: { operation: 'create' } },
    )
    writeLatency.add(response.timings.duration)
    check(response, { 'benchmark item creation succeeds': (r) => r.status === 201 })
    if (response.status === 201) own = response.json()
    return
  }
  const operation = __ITER % 10
  let response
  if (operation < 5) {
    response = http.get(base + '/api/v1/items/' + own.id, {
      headers: data.headers,
      tags: { operation: 'detail' },
    })
    readLatency.add(response.timings.duration)
  } else if (operation < 8) {
    response = http.get(base + '/api/v1/items?limit=20', {
      headers: data.headers,
      tags: { operation: 'list' },
    })
    readLatency.add(response.timings.duration)
  } else {
    response = http.patch(
      base + '/api/v1/items/' + own.id,
      JSON.stringify({
        title: own.title,
        description: own.description,
        status: own.status === 'open' ? 'done' : 'open',
        version: own.version,
      }),
      { headers: data.headers, tags: { operation: 'update' } },
    )
    writeLatency.add(response.timings.duration)
    if (response.status === 200) own = response.json()
  }
  check(response, { 'business request succeeds': (r) => r.status === 200 })
}
export function teardown(data) {
  http.post(base + '/api/v1/auth/logout', null, { headers: data.headers })
}
