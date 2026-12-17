import assert from 'node:assert/strict';
import { createHash, randomBytes } from 'node:crypto';
const secret = randomBytes(32).toString('base64url');
assert.equal(Buffer.from(secret, 'base64url').length, 32);
const hash = createHash('sha256').update(secret).digest('hex');
assert.equal(hash.length, 64);
assert.notEqual(hash, secret);
assert.equal(hash, createHash('sha256').update(secret).digest('hex'));
console.log('phase1 guest-session crypto checks: 4 passed');
