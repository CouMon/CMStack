import http from 'k6/http'
import { check, fail } from 'k6'
import { Trend } from 'k6/metrics'
const readLatency = new Trend('read_latency', true)
const writeLatency = new Trend('write_latency', true)
const base = __ENV.CM_BENCH_URL
const credentials = JSON.parse(open(__ENV.CM_BENCH_CREDENTIALS))
const modules = credentials.modules
const rate = Number(__ENV.CM_BENCH_RATE || 100)
const thresholds = { http_req_failed: ['rate<0.001'], checks: ['rate>0.999'], dropped_iterations: ['count==0'], read_latency: ['p(95)<100','p(99)<500'] }
if (modules.length) thresholds.write_latency = ['p(95)<200','p(99)<500']
export const options = { summaryTrendStats: ['avg','min','med','max','p(90)','p(95)','p(99)'], insecureSkipTLSVerify: __ENV.CM_BENCH_SELF_SIGNED === '1', scenarios: { business: { executor: 'constant-arrival-rate', rate, timeUnit: '1s', duration: __ENV.CM_BENCH_DURATION || '60s', preAllocatedVUs: 40, maxVUs: rate*3 } }, thresholds }
export function setup() {
  const login = http.post(base+'/api/v1/auth/login', JSON.stringify({username:credentials.username,password:credentials.password}), {headers:{'Content-Type':'application/json',Origin:base}})
  if (login.status !== 200) fail('Login failed '+login.status)
  const headers = {'Content-Type':'application/json',Origin:base,Cookie:Object.entries(login.cookies).map(([k,v])=>k+'='+v[0].value).join('; '),'X-CSRF-Token':login.json('csrf_token')}
  let target
  if (modules.includes('users')) target = http.get(base+'/api/v1/system/users?limit=100',{headers}).json('items').find(u=>u.username==='fixture0').id
  if (modules.length === 1 && modules[0] === 'rbac') target = http.get(base+'/api/v1/system/rbac/roles',{headers}).json('items')[0].id
  return {headers,target}
}
let own
export default function(data) {
  const write = __ITER % 10 >= 8 && modules.length > 0
  let path = '/api/v1/auth/session', body, method = 'GET'
  if (!write) {
    const reads = { users:'/api/v1/system/users', rbac:'/api/v1/system/rbac/effective', menus:'/api/v1/system/menus', configuration:'/api/v1/system/configuration', dictionaries:'/api/v1/system/dictionaries/entries?limit=20', audit:'/api/v1/system/audit?limit=20' }
    if (modules.length) path = reads[modules[__ITER % modules.length]]
  } else if (modules.includes('dictionaries')) {
    if (!own) {
      const response=http.post(base+'/api/v1/system/dictionaries/entries',JSON.stringify({category:'benchmark',value:'vu-'+__VU,label:'Workload',order:-10000+__VU,enabled:true}),{headers:data.headers})
      writeLatency.add(response.timings.duration);check(response,{'create succeeds':r=>r.status===201});if(response.status===201)own=response.json('id');return
    }
    path='/api/v1/system/dictionaries/entries/'+own;method='PUT';body={category:'benchmark',value:'vu-'+__VU,label:'Iteration '+__ITER,order:-10000+__VU,enabled:true}
  } else if (modules.includes('configuration')) {path='/api/v1/system/configuration/benchmark.count';method='PUT';body={value:__ITER}}
  else if (modules.includes('users')) {path='/api/v1/system/users/'+data.target;method='PATCH';body={username:'fixture0',display_name:'Workload',disabled:false}}
  else if (modules.includes('menus')) {path='/api/v1/system/menus/menus';method='PUT';body={label:'Menus',order:0,enabled:true}}
  else if (modules.includes('rbac')) {path='/api/v1/system/rbac/roles/'+data.target;method='PATCH';body={name:'Benchmark operator',enabled:true}}
  else if (modules.includes('audit')) {path='/api/v1/system/audit/retention';method='POST';body={days:90,batch_size:1}}
  const response=http.request(method,base+path,body===undefined?null:JSON.stringify(body),{headers:data.headers,tags:{operation:write?'write':'read'}})
  ;(write?writeLatency:readLatency).add(response.timings.duration)
  check(response,{'business request succeeds':r=>r.status===200})
}
export function teardown(data){http.post(base+'/api/v1/auth/logout',null,{headers:data.headers})}
