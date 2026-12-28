export const PROMPT_VERSION = 'shanghai-ai-v1';
export class AIError extends Error {
  constructor(code, status = 502) { super(code); this.code = code; this.status = status; }
}
export function config(env) {
  return { key: env.DEEPSEEK_API_KEY, model: env.DEEPSEEK_MODEL || 'deepseek-flash' };
}
export async function completeJSON(env, system, payload, fetcher = fetch) {
  const { key, model } = config(env);
  if (!key) throw new AIError('not_configured', 503);
  let response;
  try {
    response = await fetcher('https://api.deepseek.com/chat/completions', {
      method: 'POST', headers: { Authorization: `Bearer ${key}`, 'Content-Type': 'application/json' },
      signal: AbortSignal.timeout(30000),
      body: JSON.stringify({ model, thinking: { type: 'disabled' }, response_format: { type: 'json_object' },
        max_tokens: 4096, stream: false,
        messages: [{ role: 'system', content: system }, { role: 'user', content: JSON.stringify(payload) }] })
    });
  } catch { throw new AIError('provider_unavailable'); }
  if (!response.ok) throw new AIError(response.status === 429 ? 'provider_busy' : 'provider_error');
  let result;
  try { result = await response.json(); } catch { throw new AIError('invalid_model_output'); }
  const choice = result.choices?.[0];
  if (choice?.finish_reason !== 'stop' || !choice.message?.content?.trim()) throw new AIError('invalid_model_output');
  try { return { value: JSON.parse(choice.message.content), model, usage: result.usage || null }; }
  catch { throw new AIError('invalid_model_output'); }
}
