import { env } from 'cloudflare:workers';
import { status } from '../../../../ai/http.mjs';
export const dynamic = 'force-dynamic';
export function GET() { return status(env); }
