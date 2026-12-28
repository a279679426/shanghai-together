// Operator-only offline tool: never exposed as a public paid extraction API.
import { readFile,writeFile,mkdir } from 'node:fs/promises';
import { createHash } from 'node:crypto';
import { extract } from '../ai/extract.mjs';
const [file,sourceUrl,out='.local/ai-review.json']=process.argv.slice(2);
if(!file||!sourceUrl){console.error('Usage: node collector/ai-extract.mjs <public-page-text.txt> <https-source-url> [review-output.json]');process.exit(1)}
try{
 const text=await readFile(file,'utf8');
 const result=await extract(process.env,text,sourceUrl);
 await mkdir(new URL('../.local/',import.meta.url),{recursive:true});
 await writeFile(out,JSON.stringify({...result,contentHash:createHash('sha256').update(text).digest('hex'),processedAt:new Date().toISOString()},null,2));
 console.log(`${result.candidates.length} candidates saved for manual review. Public catalog unchanged.`);
}catch(error){console.error(error.code||'Extraction failed; check input and server environment.');process.exit(1)}
