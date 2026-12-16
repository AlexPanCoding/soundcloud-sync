import {test} from 'node:test';
import assert from 'node:assert/strict';
import {start, signIn} from './harness.mjs';

test('boots, email sign-in works', async () => {
  const env = await start();
  try {
    const c = await signIn(env, 'a@example.com');
    const r = await c('/api/me');
    assert.equal(r.status, 200);
    assert.equal(r.data.email, 'a@example.com');
  } finally { await env.stop(); }
});

test('our own pages may post to us: never no-referrer (Chrome then sends Origin: null)', async () => {
  const env = await start();
  try {
    const r = await env.client()('/signin');
    assert.equal(r.headers.get('Referrer-Policy'), 'same-origin');
  } finally { await env.stop(); }
});
