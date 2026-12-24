import fs from 'node:fs';
import assert from 'node:assert/strict';

const local = fs.readFileSync('ai_worker.py', 'utf8');
const compose = fs.readFileSync('compose.worker.yaml', 'utf8');

assert.match(local, /WORKER_TARGET:\s*str\s*=\s*os\.environ\.get\("WORKER_TARGET",\s*"vps"\)/);
assert.match(local, /WORKER_TARGET not in \{"local", "vps"\}/);
assert.match(local, /supabase\.rpc\(\s*"claim_ai_job",\s*\{\s*"p_worker_target"\s*:\s*WORKER_TARGET\s*\}\s*\)\.execute\(\)/);
assert.match(compose, /WORKER_TARGET:\s*(?:["']local["']|local)/);

console.log('worker routing contract: PASS');
console.log('local worker target is explicit; claim_ai_job receives p_worker_target');
