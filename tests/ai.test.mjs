import test from 'node:test';
import assert from 'node:assert/strict';
import { DatabaseSync } from 'node:sqlite';
import { completeJSON } from '../ai/deepseek.mjs';
import { verifyRecommendations, activeEvents, recommend } from '../ai/recommend.mjs';
import { verifyExtraction } from '../ai/extract.mjs';
import { handleRecommendation } from '../ai/http.mjs';
const now=new Date('2026-11-01T07:00:00Z');
const event={id:'real1',name:'读书会',start:'2026-11-07T14:00:00+08:00',end:null,district:'徐汇区',price:'50元',category:'读书',note:'公开读书活动',url:'https://example.org/event',precision:'minute'};
const plan={dateFrom:'2026-11-07',dateTo:'2026-11-08',maxPrice:100,districts:['徐汇区'],requirements:['读书']};
const match={id:'real1',evidence:[{field:'name',quote:'读书会'}],unknown:['独自参加要求']};
const payload={plan,matches:[match]};
const modelFetch=async()=>Response.json({choices:[{finish_reason:'stop',message:{content:JSON.stringify(payload)}}]});
function database(){const sql=new DatabaseSync(':memory:');sql.exec('CREATE TABLE ai_rate_buckets(bucket TEXT PRIMARY KEY,count INTEGER NOT NULL,expires INTEGER NOT NULL)');return {prepare(q){let args=[];return {bind(...v){args=v;return this},async first(){return sql.prepare(q).get(...args)},async run(){return sql.prepare(q).run(...args)}}}}}
function req(query='读书'){return new Request('https://site.test/api/ai/recommend',{method:'POST',headers:{'Content-Type':'application/json','Origin':'https://site.test','cf-connecting-ip':'1.2.3.4'},body:JSON.stringify({query})})}
test('missing key is explicit and never calls a model',async()=>{let called=false;await assert.rejects(completeJSON({},'',{},()=>{called=true}),{code:'not_configured'});assert.equal(called,false)});
test('request really targets DeepSeek with JSON mode and server bearer',async()=>{await completeJSON({DEEPSEEK_API_KEY:'test-only'},'json',{},async(url,init)=>{assert.equal(url,'https://api.deepseek.com/chat/completions');assert.equal(init.headers.Authorization,'Bearer test-only');const body=JSON.parse(init.body);assert.equal(body.response_format.type,'json_object');assert.equal(body.thinking.type,'disabled');return modelFetch()})});
test('reject empty and truncated model JSON',async()=>{for(const choice of [{finish_reason:'stop',message:{content:'   '}},{finish_reason:'length',message:{content:'{}'}}])await assert.rejects(completeJSON({DEEPSEEK_API_KEY:'x'},'',{},async()=>Response.json({choices:[choice]})),{code:'invalid_model_output'})});
test('unknown IDs, duplicate IDs and invented quotations are removed',()=>{const result=verifyRecommendations({plan,matches:[{...match,id:'invented'},match,match,{...match,id:'real2',evidence:[{field:'name',quote:'免费'}]}]},[event,{...event,id:'real2'}]);assert.equal(result.matches.length,1)});
test('budget, district and dates are enforced outside the model',()=>{for(const delta of [{price:'未知'},{price:'101元'},{district:'浦东新区'},{start:'2026-11-10'}])assert.equal(verifyRecommendations(payload,[{...event,...delta}]).matches.length,0)});
test('date ranges and exact expiration use Shanghai time',()=>{assert.equal(activeEvents([{...event,start:'2026-11-01T14:00:00+08:00'},{...event,id:'range',start:'2026-10-01',end:'2026-11-01'}],now).length,1)});
test('malformed model plan fails closed',()=>{assert.throws(()=>verifyRecommendations({plan:{...plan,maxPrice:'100'},matches:[]},[event]),{code:'invalid_model_output'})});
test('grounded response retains canonical source and metadata',async()=>{const r=await recommend({DEEPSEEK_API_KEY:'x'},'读书',{events:[event],checkedAt:'2026-11-01'},now,modelFetch);assert.equal(r.matches[0].event.url,event.url);assert.equal(r.model,'deepseek-flash');assert.equal(r.checkedAt,'2026-11-01')});
test('extraction requires exact original quotes and never publishes',()=>{const r=verifyExtraction({events:[{fields:{name:{value:'读书会',quote:'读书会'}}},{fields:{name:{value:'桌游',quote:'虚构'}}}]},'上海本周六有读书会。','https://example.org');assert.equal(r.length,1);assert.equal(r[0].status,'review_required');assert.equal(r[0].fields.price,null)});
test('public endpoint reports missing configuration',async()=>{const r=await handleRecommendation(req(),{}, {events:[event]});assert.equal(r.status,503);assert.equal((await r.json()).code,'not_configured')});
test('public endpoint enforces hourly quota atomically in SQLite',async()=>{const env={DEEPSEEK_API_KEY:'test-only',DB:database()};for(let i=0;i<5;i++)assert.equal((await handleRecommendation(req(),env,{events:[event]},modelFetch,now)).status,200);assert.equal((await handleRecommendation(req(),env,{events:[event]},modelFetch,now)).status,429)});
test('cross-origin and oversized input blocked before model call',async()=>{const env={DEEPSEEK_API_KEY:'x',DB:database()};const r=req();r.headers.set('Origin','https://attacker.test');assert.equal((await handleRecommendation(r,env,{},modelFetch)).status,403);assert.equal((await handleRecommendation(req('x'.repeat(5000)),env,{},modelFetch)).status,413)});
