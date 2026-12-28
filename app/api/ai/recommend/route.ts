import { env } from 'cloudflare:workers';
import { handleRecommendation } from '../../../../ai/http.mjs';
import catalog from '../../../../public/catalog.json';
export const dynamic = 'force-dynamic';
export function POST(request: Request) { return handleRecommendation(request, env, catalog); }
