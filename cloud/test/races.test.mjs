// Files and their count never part: an upload on its way when gc or the account's delete runs takes its own file out
// again; the cron walks the bucket for files D1 doesn't count and stops uploads past a few hundred MB; the phone's
// media addresses stay the same all day, so its cache keeps them.
import {test, before, after} from 'node:test';
import assert from 'node:assert/strict';
import {start, signIn, connectMac, sha} from './harness.mjs';
import {watch} from '../src/spend.js';

let env;
before(async () => { env = await start({AUDIT_MAX_BYTES: '1000'}); });
after(() => env.stop());

async function user(email) {
  const web = await signIn(env, email), mac = await connectMac(env, web);
  return {web, mac, id: (await env.db.prepare('SELECT id FROM users WHERE email = ?').bind(email).first()).id};
}
const bytes = async id => (await env.db.prepare('SELECT bytes_used n FROM users WHERE id = ?').bind(id).first())?.n;

/** An upload whose body arrives in two halves, the second only when let go: the put is "on its way" until then. */
async function slowUpload(mac, data) {
  const s = await sha(data), buf = Buffer.from(data);
  let go;
  const gate = new Promise(r => { go = r; });
  const body = new ReadableStream({
    async start(c) { c.enqueue(buf.subarray(0, 10)); await gate; c.enqueue(buf.subarray(10)); c.close(); },
  });
  const res = mac(`/api/mac/blob?sha=${s}&kind=cover`, {method: 'PUT', raw: body,
    headers: {'Content-Type': 'application/octet-stream', 'Content-Length': String(buf.length)}});
  for (let i = 0; i < 200; i++) {  // (until its row is there, "on its way")
    if (await env.db.prepare('SELECT 1 FROM blobs WHERE sha = ? AND pending <> 0').bind(s).first()) break;
    await new Promise(r => setTimeout(r, 10));
  }
  return {s, res, go};
}

test('gc while an upload is on its way: left be; a day stale, let go, and the late put takes its file out again', async () => {
  const {mac, id} = await user('gc-race@example.com');
  const was = await bytes(id), x = await slowUpload(mac, 'g'.repeat(500));
  assert.equal((await mac('/api/mac/gc', {method: 'POST', json: {}})).status, 200);
  assert.ok(await env.db.prepare('SELECT 1 FROM blobs WHERE sha = ?').bind(x.s).first(), 'gc leaves a file on its way');
  assert.equal((await mac(`/api/mac/blob?sha=${x.s}&kind=cover`, {method: 'PUT', raw: 'g'.repeat(500),
    headers: {'Content-Type': 'application/octet-stream', 'Content-Length': '500'}})).status, 409);  // (the same file twice)
  assert.ok(!(await mac('/api/mac/state')).data.blobs.includes(x.s));  // (the Mac doesn't count it as there yet)
  // a day later its put still hasn't finished: gc lets the row go and gives the space back
  await env.db.prepare('UPDATE blobs SET created = created - 90000 WHERE sha = ?').bind(x.s).run();
  assert.equal((await mac('/api/mac/gc', {method: 'POST', json: {}})).status, 200);
  assert.equal(await env.db.prepare('SELECT 1 FROM blobs WHERE sha = ?').bind(x.s).first(), null);
  assert.equal(await bytes(id), was);
  // then the put lands: no row for it, so it deletes its own file; nothing in R2 that D1 doesn't count
  x.go();
  const r = await x.res;
  assert.equal(r.status, 409);
  assert.equal(await env.bucket.get(`u/${id}/${x.s}`), null);
  assert.equal(await bytes(id), was);  // (refunded once, not twice)
  // and sent again, it goes up as any other
  const again = await mac(`/api/mac/blob?sha=${x.s}&kind=cover`, {method: 'PUT', raw: 'g'.repeat(500),
    headers: {'Content-Type': 'application/octet-stream', 'Content-Length': '500'}});
  assert.equal(again.status, 200);
  assert.notEqual(await env.bucket.get(`u/${id}/${x.s}`), null);
  assert.equal(await bytes(id), was + 500);
});

const put = (mac, s, data) => mac(`/api/mac/blob?sha=${s}&kind=cover`, {method: 'PUT', raw: data,
  headers: {'Content-Type': 'application/octet-stream', 'Content-Length': String(data.length)}});

test('a put cut short a day ago never blocks the file: its place let go on the next try, counted once', async () => {
  const {mac, id} = await user('stuck@example.com');
  const was = await bytes(id), data = 'k'.repeat(300), s = await sha(data), t = Math.floor(Date.now() / 1000);
  // (a Worker that ended between its row and its put: the row and its bytes left behind)
  await env.db.batch([
    env.db.prepare('INSERT INTO blobs (user_id, sha, kind, size, created, pending) VALUES (?, ?, ?, ?, ?, ?)').bind(id, s, 'cover', 300, t - 90000, 7),
    env.db.prepare('UPDATE users SET bytes_used = bytes_used + 300 WHERE id = ?').bind(id)]);
  assert.equal((await put(mac, s, data)).status, 200);
  assert.equal(await bytes(id), was + 300);
  assert.equal((await env.db.prepare('SELECT pending FROM blobs WHERE sha = ?').bind(s).first()).pending, 0);
});

test('a stale place taken over starts its own lease: a second sender or gc never takes it again mid-put', async () => {
  const {mac, id} = await user('lease@example.com');
  const data = 'L'.repeat(300), s = await sha(data), buf = Buffer.from(data), t = Math.floor(Date.now() / 1000);
  await env.db.batch([
    env.db.prepare('INSERT INTO blobs (user_id, sha, kind, size, created, pending) VALUES (?, ?, ?, ?, ?, ?)').bind(id, s, 'cover', 300, t - 90000, 7),
    env.db.prepare('UPDATE users SET bytes_used = bytes_used + 300 WHERE id = ?').bind(id)]);
  const was = await bytes(id);
  let go;
  const gate = new Promise(r => { go = r; });
  const res = mac(`/api/mac/blob?sha=${s}&kind=cover`, {method: 'PUT', headers: {'Content-Type': 'application/octet-stream',
    'Content-Length': '300'}, raw: new ReadableStream({async start(c) { c.enqueue(buf.subarray(0, 10)); await gate; c.enqueue(buf.subarray(10)); c.close(); }})});
  let row;
  for (let i = 0; i < 200; i++) {  // (until this put has taken the stale place over)
    row = await env.db.prepare('SELECT pending, created FROM blobs WHERE sha = ?').bind(s).first();
    if (row && row.pending !== 7) break;
    await new Promise(r => setTimeout(r, 10));
  }
  assert.notEqual(row.pending, 7);
  assert.ok(row.created >= t - 5, 'its lease starts now, not a day ago');
  // (meanwhile: the same file sent again is told it's on its way, and gc leaves it be)
  assert.equal((await put(mac, s, data)).status, 409);
  assert.equal((await mac('/api/mac/gc', {method: 'POST', json: {}})).status, 200);
  assert.ok(await env.db.prepare('SELECT 1 FROM blobs WHERE sha = ? AND pending = ?').bind(s, row.pending).first());
  go();
  assert.equal((await res).status, 200);
  assert.equal(await bytes(id), was);  // (counted once)
});

test("a put cut short a day ago whose file R2 did keep: the file goes with its row, so nothing is left uncounted", async () => {
  const {mac, id} = await user('stuck-kept@example.com');
  const was = await bytes(id), data = 'q'.repeat(400), s = await sha(data), t = Math.floor(Date.now() / 1000);
  // (a Worker that ended after its put but before its row was marked: the file in R2, its row still "on its way")
  await env.db.batch([
    env.db.prepare('INSERT INTO blobs (user_id, sha, kind, size, created, pending) VALUES (?, ?, ?, ?, ?, ?)').bind(id, s, 'cover', 400, t - 90000, 9),
    env.db.prepare('UPDATE users SET bytes_used = bytes_used + 400 WHERE id = ?').bind(id)]);
  await env.bucket.put(`u/${id}/${s}`, data);
  // (sent again while the cloud is stopped: the stale row is let go first, then the new put refused)
  await env.db.prepare("INSERT INTO halt (id, mode, why, at) VALUES (1, 'stopped', 'by hand', 0)").run();
  try {
    assert.equal((await put(mac, s, data)).status, 503);
  } finally { await env.db.prepare('DELETE FROM halt').run(); }
  // (its row and its file both gone, its bytes given back: nothing in R2 that D1 doesn't count)
  assert.equal(await env.bucket.get(`u/${id}/${s}`), null);
  assert.equal(await env.db.prepare('SELECT 1 FROM blobs WHERE sha = ?').bind(s).first(), null);
  assert.equal(await bytes(id), was);
});

test('refused by a stop: nothing written for the upload at all', async () => {
  const {mac, id} = await user('stopped-put@example.com');
  const was = await bytes(id), data = 'z'.repeat(200), s = await sha(data);
  await env.db.prepare("INSERT INTO halt (id, mode, why, at) VALUES (1, 'stopped', 'by hand', 0)").run();
  try {
    const before = (await env.db.prepare('SELECT count(*) n FROM blobs').first()).n;
    const r = await put(mac, s, data);
    assert.equal(r.status, 503);
    assert.equal((await env.db.prepare('SELECT count(*) n FROM blobs').first()).n, before);
    assert.equal(await bytes(id), was);
  } finally { await env.db.prepare('DELETE FROM halt').run(); }
});

test("the account deleted while an upload is on its way: the late file goes, and stays counted until it can't land", async () => {
  const {web, mac, id} = await user('delete-race@example.com');
  const x = await slowUpload(mac, 'd'.repeat(700));
  assert.equal((await web('/api/account/delete', {method: 'POST'})).status, 200);
  assert.equal(await bytes(id), undefined);
  const o = await env.db.prepare('SELECT size, until FROM orphans WHERE key = ?').bind(`u/${id}/${x.s}`).first();
  assert.equal(o.size, 700);
  assert.ok(o.until > Date.now() / 1000 + 86000);  // (counted in the cloud's total for a day)
  x.go();
  const r = await x.res;
  assert.ok([409, 410, 401].includes(r.status), String(r.status));
  assert.equal(await env.bucket.get(`u/${id}/${x.s}`), null);
  // the watch deletes it again each run until then, and only then lets the row go
  assert.ok((await watch({DB: env.db, BUCKET: env.bucket})).orphans >= 1);
  assert.ok(await env.db.prepare('SELECT 1 FROM orphans WHERE key = ?').bind(`u/${id}/${x.s}`).first());
  await watch({DB: env.db, BUCKET: env.bucket}, new Date(Date.now() + 2 * 86400e3));
  assert.equal(await env.db.prepare('SELECT 1 FROM orphans WHERE key = ?').bind(`u/${id}/${x.s}`).first(), null);
});

test('the watch walks the bucket: files D1 doesn\'t count, past the most, stop uploads for everyone until start', async () => {
  const {mac, id} = await user('audit@example.com');
  const e = {DB: env.db, BUCKET: env.bucket, AUDIT_MAX_BYTES: '1000'};
  await env.db.prepare('DELETE FROM audit').run();
  assert.equal((await mac(`/api/mac/blob?sha=${await sha('ok')}&kind=cover`, {method: 'PUT', raw: 'ok',
    headers: {'Content-Type': 'application/octet-stream', 'Content-Length': '2'}})).status, 200);
  // a file nobody counts (as a put that raced a delete would leave without the fixes above)
  await env.bucket.put(`u/${'0'.repeat(32)}/${'a'.repeat(64)}`, 'x'.repeat(1500));
  const now = new Date();
  let w = await watch(e, now);  // (just put: it may still be on its way, so not counted yet)
  assert.equal(w.audit.found, 0);
  assert.equal(await env.db.prepare('SELECT 1 FROM halt').first(), null);
  w = await watch(e, new Date(now.getTime() + 2 * 3600e3));
  assert.equal(w.audit.found, 1500);
  assert.deepEqual({...(await env.db.prepare('SELECT mode, why FROM halt').first())}, {mode: 'readonly', why: 'mismatch'});
  const up = await mac(`/api/mac/blob?sha=${await sha('no')}&kind=cover`, {method: 'PUT', raw: 'no',
    headers: {'Content-Type': 'application/octet-stream', 'Content-Length': '2'}});
  assert.equal(up.status, 503);
  assert.equal(up.data.error, "The Crate's cloud is full for now: what's already there still plays.");
  assert.equal((await mac('/api/mac/state')).data.hold, up.data.error);  // (the Mac sends nothing until it's gone)
  // never deleted by the watch, and never lifted by it: ./deploy.sh start, once looked at
  assert.notEqual(await env.bucket.get(`u/${'0'.repeat(32)}/${'a'.repeat(64)}`), null);
  assert.equal((await watch(e, new Date(now.getTime() + 3 * 3600e3))).mode, 'readonly');
  await env.bucket.delete(`u/${'0'.repeat(32)}/${'a'.repeat(64)}`);
  await env.db.prepare("DELETE FROM halt WHERE mode = 'stopped' OR why = 'mismatch'").run();  // (./deploy.sh start)
  w = await watch(e, new Date(now.getTime() + 4 * 3600e3));
  assert.equal(w.mode, null);
  assert.equal(w.audit.found, 0);
  assert.ok(id);
});

test("the phone's media addresses are the same all day, so the browser keeps the file", async () => {
  const {web, mac} = await user('cache@example.com');
  const s = await sha('cover-bytes');
  await mac(`/api/mac/blob?sha=${s}&kind=cover`, {method: 'PUT', raw: 'cover-bytes',
    headers: {'Content-Type': 'application/octet-stream', 'Content-Length': '11'}});
  await mac('/api/mac/songs', {method: 'POST', json: {songs: [{f: 'C.mp3', hash: 'h', cover: s}]}});
  const a = (await web('/art?f=C.mp3')).headers.get('Location');
  await new Promise(r => setTimeout(r, 1100));
  const b = (await web('/art?f=C.mp3')).headers.get('Location');
  assert.equal(a, b);
  const e = Number(new URL(a, 'https://x').searchParams.get('e')), day = 86400, t = Date.now() / 1000;
  assert.equal(e % day, 0);
  assert.ok(e > t + day && e <= t + 2 * day);
  const r = await web(a);
  assert.equal(r.status, 200);
  assert.match(r.headers.get('Cache-Control'), /^private, max-age=\d+, immutable$/);
  assert.ok(Number(/max-age=(\d+)/.exec(r.headers.get('Cache-Control'))[1]) <= e - t + 1);
  // a forged or out-of-range one: refused
  const u = new URL(a, 'https://x');
  u.searchParams.set('e', String(e + day));
  assert.equal((await web(u.pathname + u.search)).status, 403);
});
