// Songs off (TOTAL_GB = 0, the default): the sound and covers stay on the Mac, no R2 call for them; and uploads at the
// same moment can't pass the cloud's ceiling together (each reserves its bytes in D1 before R2 sees it).
import {test, after} from 'node:test';
import assert from 'node:assert/strict';
import {start, signIn, connectMac, sha} from './harness.mjs';

const envs = [];
after(() => Promise.all(envs.map(e => e.stop())));
async function account(env, email) {
  const web = await signIn(env, email), mac = await connectMac(env, web);
  return {web, mac, id: (await env.db.prepare('SELECT id FROM users WHERE email = ?').bind(email).first()).id};
}
async function upload(mac, data, kind) {
  const s = await sha(data);
  const r = await mac(`/api/mac/blob?sha=${s}&kind=${kind}`, {method: 'PUT', raw: data,
    headers: {'Content-Type': 'application/octet-stream', 'Content-Length': String(Buffer.byteLength(data))}});
  return {s, r};
}

test('songs off: sound and covers refused before R2 in plain words; waveforms and playlists still go up', async () => {
  const env = await start({TOTAL_GB: '0'});
  envs.push(env);
  const {mac, id} = await account(env, 'off@example.com');
  const state = await mac('/api/mac/state');
  assert.equal(state.data.audio, false);
  assert.equal(state.data.quota, 1e9);
  for (const kind of ['aac', 'cover']) {
    const {s, r} = await upload(mac, `sound-${kind}`, kind);
    assert.equal(r.status, 413);
    assert.equal(r.data.error, 'Songs stay on your own Mac and iCloud.');
    assert.equal(await env.bucket.get(`u/${id}/${s}`), null);
  }
  assert.equal(await env.db.prepare("SELECT count(*) n FROM spend WHERE who = '*'").first().then(r => r.n), 0);  // (nothing counted)
  const w = await upload(mac, JSON.stringify([1, 2, 3]), 'wave');
  assert.equal(w.r.status, 200);
  assert.notEqual(await env.bucket.get(`u/${id}/${w.s}`), null);
  assert.equal((await mac('/api/mac/lists', {method: 'POST', json: {hash: 'b'.repeat(64), lists: [{name: 'A', files: ['a.mp3']}]}})).status, 200);
});

test('uploads at the same moment never pass the ceiling together', async () => {
  const env = await start({TOTAL_GB: '0.000005', MAX_GB: '1'});  // (5,000 bytes for everyone)
  envs.push(env);
  const a = await account(env, 'p1@example.com'), b = await account(env, 'p2@example.com');
  const all = await Promise.all(Array.from({length: 12}, (_, i) =>
    upload(i % 2 ? a.mac : b.mac, `${String(i).padStart(2, '0')}${'z'.repeat(998)}`, 'aac')));
  const ok = all.filter(x => x.r.status === 200);
  assert.equal(ok.length, 5);
  assert.ok(all.every(x => x.r.status === 200 || x.r.data.error === 'Your cloud space is full.'));
  const kept = (await env.db.prepare('SELECT sum(bytes_used) n FROM users').first()).n;
  assert.equal(kept, 5000);
  let stored = 0;
  for (const p of [a, b]) for (const o of (await env.bucket.list({prefix: `u/${p.id}/`})).objects) stored += o.size;
  assert.equal(stored, 5000);
});
