import assert from 'node:assert/strict';
const source = await (await import('node:fs/promises')).readFile('src/server/handlers/ai/chat.ts', 'utf8');
assert.match(source, /operation,\n        code:/);
assert.match(source, /'ai_jobs\.insert'/);
assert.doesNotMatch(source, /return res\.status\(500\)\.json\(\{[^}]*error: error\.message/);
assert.doesNotMatch(source, /console\.(log|error).*accessToken|console\.(log|error).*messagePayload/);
console.log('ai-jobs diagnostics safeguards: PASS');
