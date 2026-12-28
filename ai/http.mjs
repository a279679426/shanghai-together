import { config, AIError } from './deepseek.mjs';
import { recommend } from './recommend.mjs';
export const json = (value, status=200) => Response.json(value, { status, headers: { 'Cache-Control':'no-store','X-Content-Type-Options':'nosniff' } });
export function status(env) { return json({ configured: !!config(env).key && !!env.DB, provider: 'DeepSeek', model: config(env).model }); }
async function quota(db, key, limit, expires) {
  const row = await db.prepare(`INSERT INTO ai_rate_buckets (bucket, count, expires) VALUES (?,1,?) ON CONFLICT(bucket) DO UPDATE SET count=count+1 WHERE count < ? RETURNING count`).bind(key, expires, limit).first();
  return !!row;
}
export async function handleRecommendation(request, env, catalog, fetcher = fetch, now = new Date()) {
  if (!config(env).key || !env.DB) return json({ code:'not_configured', message:'AI 尚未接通：站点维护者需要配置服务端 DeepSeek 密钥。普通活动搜索可以继续使用。' },503);
  const origin = request.headers.get('Origin');
  if (origin && origin !== new URL(request.url).origin) return json({ code:'forbidden' },403);
  if (!request.headers.get('content-type')?.startsWith('application/json')) return json({code:'json_required'},415);
  let reader;
  try {
    reader = request.body?.getReader(); if(!reader) return json({code:'invalid_query'},400);
    let size=0;const chunks=[];
    for (;;) { const {value,done}=await reader.read(); if(done)break; size+=value.byteLength; if(size>4096){await reader.cancel();return json({code:'too_large'},413)} chunks.push(value); }
    const joined=new Uint8Array(size); let offset=0;for(const c of chunks){joined.set(c,offset);offset+=c.length}
    const input=JSON.parse(new TextDecoder().decode(joined));
    if(typeof input.query!=='string'||!input.query.trim()||input.query.length>500)return json({code:'invalid_query'},400);
    const hour=now.toISOString().slice(0,13), day=now.toISOString().slice(0,10);
    const ip=request.headers.get('cf-connecting-ip')||'local-shared';
    const digest=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(config(env).key+day+ip));
    const hash=Array.from(new Uint8Array(digest)).map(x=>x.toString(16).padStart(2,'0')).join('');
    if(!await quota(env.DB,`ip:${hour}:${hash}`,5,now.getTime()+86400000) || !await quota(env.DB,`all:${day}`,100,now.getTime()+172800000))return json({code:'rate_limited',message:'AI 今日或本小时使用次数已达上限，请稍后再试。普通搜索不受影响。'},429);
    await env.DB.prepare('DELETE FROM ai_rate_buckets WHERE expires < ?').bind(now.getTime()).run();
    return json(await recommend(env,input.query.trim(),catalog,now,fetcher));
  } catch(error) {
    if(error instanceof SyntaxError)return json({code:'invalid_json'},400);
    if(error instanceof AIError)return json({code:error.code,message:'模型暂时未能给出可核验的结果，请稍后再试或使用普通搜索。'},error.status);
    return json({code:'service_unavailable',message:'AI 服务暂时不可用，普通搜索可以继续使用。'},503);
  } finally {reader?.releaseLock();}
}
