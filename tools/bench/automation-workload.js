import http from 'k6/http'
import { check, fail, sleep } from 'k6'
import { Trend, Counter } from 'k6/metrics'
const readLatency = new Trend('read_latency', true)
const writeLatency = new Trend('write_latency', true)
const taskLatency = new Trend('task_completion_latency', true)
const completed = new Counter('completed_durable_tasks')
const base=__ENV.CM_BENCH_URL, credentials=JSON.parse(open(__ENV.CM_BENCH_CREDENTIALS))
const enabled=credentials.topology!=='disabled', active=credentials.topology==='worker_active'
const rate=Number(__ENV.CM_BENCH_RATE||100)
const scenarios={api:{executor:'constant-arrival-rate',rate,timeUnit:'1s',duration:__ENV.CM_BENCH_DURATION||'60s',preAllocatedVUs:40,maxVUs:rate*3,exec:'api'}}
if(active)scenarios.worker={executor:'constant-vus',vus:1,duration:__ENV.CM_BENCH_DURATION||'60s',exec:'work',gracefulStop:'30s'}
const thresholds={http_req_failed:['rate<0.001'],checks:['rate>0.999'],dropped_iterations:['count==0'],read_latency:['p(95)<100','p(99)<500'],write_latency:['p(95)<200','p(99)<500']}
if(active){thresholds.completed_durable_tasks=['count>5'];thresholds.task_completion_latency=['p(95)<10000']}
export const options={summaryTrendStats:['avg','min','med','max','p(90)','p(95)','p(99)'],insecureSkipTLSVerify:__ENV.CM_BENCH_SELF_SIGNED==='1',scenarios,thresholds}
export function setup(){
 const r=http.post(base+'/api/v1/auth/login',JSON.stringify({username:credentials.username,password:credentials.password}),{headers:{'Content-Type':'application/json',Origin:base}})
 if(r.status!==200)fail('Login failed '+r.status)
 return {headers:{'Content-Type':'application/json',Origin:base,Cookie:Object.entries(r.cookies).map(([k,v])=>k+'='+v[0].value).join('; '),'X-CSRF-Token':r.json('csrf_token')},owner:r.json('user.id')}
}
export function api(data){
 const write=__ITER%10>=8
 const reads=enabled?['/api/v1/automation/tasks/jobs','/api/v1/automation/files','/api/v1/automation/notify/messages','/api/v1/automation/ai/calls','/api/v1/system/dictionaries/entries?limit=20']:['/api/v1/system/users','/api/v1/system/rbac/effective','/api/v1/system/dictionaries/entries?limit=20']
 let r
 if(write){
  // Persistent notification writes also exercise the shared transactional audit sink.
  r=enabled?http.post(base+'/api/v1/automation/notify/messages',JSON.stringify({recipient_id:data.owner,title:'Load',body:'Durable notification'}),{headers:data.headers}):http.put(base+'/api/v1/system/configuration/benchmark.count',JSON.stringify({value:__ITER}),{headers:data.headers})
 }else r=http.get(base+reads[__ITER%reads.length],{headers:data.headers})
 ;(write?writeLatency:readLatency).add(r.timings.duration)
 check(r,{'API succeeds':r=>r.status===200||r.status===201})
}
export function work(data){
 const start=Date.now()
 const r=http.post(base+'/api/v1/automation/tasks/jobs',JSON.stringify({handler:'tasks.echo',payload:{source:'benchmark'},idempotency_key:'bench-'+__VU+'-'+__ITER}),{headers:data.headers})
 if(!check(r,{'task accepted':r=>r.status===201}))return
 const id=r.json('id')
 while(Date.now()-start<15000){
  sleep(0.2)
  const state=http.get(base+'/api/v1/automation/tasks/jobs/'+id,{headers:data.headers})
  if(state.status!==200){check(state,{'task state readable':r=>r.status===200});return}
  const status=state.json('status')
  if(status==='succeeded'){completed.add(1);taskLatency.add(Date.now()-start);return}
  if(['failed','cancelled'].includes(status)){check(false,{'task succeeds':v=>v});return}
 }
 check(false,{'task completes before deadline':v=>v})
}
export function teardown(data){http.post(base+'/api/v1/auth/logout',null,{headers:data.headers})}
