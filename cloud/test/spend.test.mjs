// The cloud's bill has a ceiling: the storage ACCOUNT_USD buys, the monthly R2 operations budget inside the free
// amounts, each account's daily cap, the month rolling over, the watch, and no R2 call that isn't counted first.
import {test, before, after} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync, readdirSync} from 'node:fs';
import {start, signIn, connectMac, sha} from './harness.mjs';
import {limits, budget, bill, storageGb, CEILING, SMALL, GB} from '../src/limits.js';
import {spend, watch, restingUntil} from '../src/spend.js';

let env;
before(async () => {
  env = await start({MAX_GB: '0.001', OPS_A_DAY: '3', OPS_A_MONTH: '7', OPS_B_DAY: '2', OPS_B_MONTH: '1000'});
});
after(() => env.stop());

async function user(email) {
  const web = await signIn(env, email), mac = await connectMac(env, web);
  const id = (await env.db.prepare('SELECT id FROM users WHERE email = ?').bind(email).first()).id;
  return {web, mac, id};
}
async function upload(mac, data, kind = 'cover') {
  const s = await sha(data);
  const r = await mac(`/api/mac/blob?sha=${s}&kind=${kind}`, {method: 'PUT', raw: data,
    headers: {'Content-Type': 'application/octet-stream', 'Content-Length': String(Buffer.byteLength(data))}});
  return {s, r};
}
const bytes = async id => (await env.db.prepare('SELECT bytes_used n FROM users WHERE id = ?').bind(id).first()).n;
const month = async () => await env.db.prepare("SELECT a, b FROM spend WHERE who = '*' AND period = ?")
  .bind(new Date().toISOString().slice(0, 7)).first();

test('the ceilings: songs on by default, every account together under $10 a month; vars lower but never raise', () => {
  const on = limits({});
  assert.deepEqual(on, {audio: true, bytes: 200 * GB, songs: 20000, total: 532 * GB, usd: 10, perUser: 5});
  assert.ok(on.bytes >= 128 * GB);  // (a friend's 128 GB USB fits)
  assert.deepEqual(limits({TOTAL_GB: 'lots'}), on);  // (an odd value: the ceiling, never past it)
  assert.equal(limits({TOTAL_GB: '9000'}).total, 532 * GB);
  assert.equal(limits({TOTAL_GB: '50'}).bytes, 50 * GB);
  assert.equal(limits({ACCOUNT_USD: '50'}).total, 532 * GB);  // (a var can't raise the $10)
  assert.equal(limits({ACCOUNT_USD: '2'}).total, storageGb(2) * GB);
  assert.equal(limits({PER_USER_USD: '3'}).perUser, 3);
  const off = limits({TOTAL_GB: '0', MAX_GB: '150'});
  assert.deepEqual(off, {audio: false, bytes: SMALL.account * GB, songs: 20000, total: SMALL.gb * GB, usd: 10, perUser: 5});
  assert.deepEqual(budget({}), {a: 800_000, b: 8_000_000, dayA: 25_000, dayB: 250_000});
  assert.deepEqual(budget({TOTAL_GB: '0'}), {a: 300_000, b: 3_000_000, dayA: 25_000, dayB: 250_000});
  assert.deepEqual(budget({OPS_A_MONTH: '9000000', OPS_B_DAY: '10'}), {a: 800_000, b: 8_000_000, dayA: 25_000, dayB: 10});
  // the worst month (DEPLOY.md): every account full all of a 31-day month (R2 bills the daily peak averaged over 30
  // days), at $0.0185 (the dearest rate, from Jan 1 2027), and the operations' whole budget, inside the free amounts
  const at = new Date('2027-01-15T00:00:00Z'), worst = bill({peak: on.total, a: CEILING.a, b: CEILING.b}, at);
  assert.equal(worst.toFixed(2), '9.99');
  assert.ok(worst < CEILING.usd);
  assert.equal(bill({peak: SMALL.gb * GB, a: SMALL.a, b: SMALL.b}, at), 0);  // (songs off: $0)
  for (const usd of [1, 2.5, 5, 10]) assert.ok(bill({peak: storageGb(usd) * GB}, at) <= usd, `$${usd}`);
  assert.ok(CEILING.a < 1_000_000 && CEILING.b < 10_000_000);
  // one account maxing out every day of a 31-day month still stays inside the month's budget
  assert.ok(CEILING.dayA * 31 <= CEILING.a && CEILING.dayB * 31 <= CEILING.b);
  const toml = readFileSync(new URL('../wrangler.toml', import.meta.url), 'utf8');
  assert.doesNotMatch(toml, /^TOTAL_GB = /m);  // (songs on: bounded by ACCOUNT_USD)
  assert.equal(/^MAX_GB = "([\d.]+)"/m.exec(toml)[1], '200');
  assert.equal(/^PER_USER_USD = "([\d.]+)"/m.exec(toml)[1], '5');
  assert.equal(/^ACCOUNT_USD = "([\d.]+)"/m.exec(toml)[1], '10');
  assert.doesNotMatch(toml, /ADMIN_EMAIL = "|@gmail/);  // (the address is deploy.sh's, from admin.txt: the repo is public)
  assert.match(toml, /^crons = \["\*\/5 \* \* \* \*"\]/m);
  assert.match(readFileSync(new URL('../src/index.js', import.meta.url), 'utf8'), /async scheduled\(controller, env, ctx\) \{\s+ctx\.waitUntil\(watch\(env\)/);
});

test('every R2 call in src/ goes through the counted bucket (spend.js), and nothing lists in a hot path', () => {
  const dir = new URL('../src/', import.meta.url);
  for (const f of readdirSync(dir).filter(n => n.endsWith('.js') && n !== 'spend.js')) {
    const s = readFileSync(new URL(f, dir), 'utf8');
    assert.doesNotMatch(s, /\bBUCKET\b/, `${f} calls R2 without counting`);
    assert.doesNotMatch(s, /createMultipartUpload|resumeMultipartUpload/, `${f}: multipart isn't counted`);
    if (f !== 'library.js') assert.doesNotMatch(s, /\.list\(/, `${f} lists R2`);
  }
  const lib = readFileSync(new URL('library.js', dir), 'utf8');
  assert.equal(lib.match(/\.list\(/g).length, 1);  // (only account delete)
});

test('the playlists file counts against the space too, and a full space refuses it before R2', async () => {
  const {mac, id} = await user('lists@example.com');
  const lists = n => ({hash: 'a'.repeat(64), lists: [{name: 'Big', files: Array.from({length: n}, (_, i) => `song-${i}-${'x'.repeat(40)}.mp3`)}]});
  assert.equal((await mac('/api/mac/lists', {method: 'POST', json: lists(10)})).status, 200);
  const small = await bytes(id);
  assert.ok(small > 0);
  const r = await mac('/api/mac/lists', {method: 'POST', json: lists(25_000)});  // (about 1.3 MB, over 0.001 GB)
  assert.equal(r.status, 413);
  assert.equal(await bytes(id), small);
  assert.equal((await mac('/api/mac/lists', {method: 'POST', json: lists(5)})).status, 200);  // (smaller: fits)
  assert.ok(await bytes(id) < small);
});

test("one account's daily cap: refused before R2, the space given back, and nobody else's month used", async () => {
  const {mac, id} = await user('busy@example.com');
  const before = await month();
  for (let i = 0; i < 3; i++) assert.equal((await upload(mac, `busy-${i}`)).r.status, 200);
  const used = await bytes(id);
  const {s, r} = await upload(mac, 'busy-3');
  assert.equal(r.status, 429);
  assert.match(r.data.error, /share of the cloud for today/);
  assert.ok(Number(r.headers.get('Retry-After')) <= 86400);
  assert.equal(await env.bucket.get(`u/${id}/${s}`), null);
  assert.equal(await bytes(id), used);
  for (let i = 0; i < 5; i++) await upload(mac, 'busy-again');  // (a hacked account hammering away)
  assert.equal((await month()).a, (before?.a || 0) + 3);
});

test('past the month budget: "resting until the 1st", no R2 call; reads, cues and deletes still behave', async () => {
  const {web, mac, id} = await user('late@example.com');
  const left = 7 - ((await month())?.a || 0);
  assert.equal(left, 2);
  const up = [];
  for (let i = 0; i < left; i++) { const x = await upload(mac, JSON.stringify(['late', i]), i ? 'cover' : 'wave'); assert.equal(x.r.status, 200); up.push(x.s); }
  const {s, r} = await upload(mac, 'late-x');
  assert.equal(r.status, 503);
  assert.equal(r.data.error, `The Crate's cloud is resting until ${restingUntil(new Date())}.`);
  assert.match(r.data.error, /until [A-Z][a-z]+ 1\.$/);
  assert.ok(Number(r.headers.get('Retry-After')) > 0);
  assert.equal(await env.bucket.get(`u/${id}/${s}`), null);
  assert.equal((await month()).a, 7);
  // Class B has its own budget: the phone still gets its waveform and pictures, up to the account's 2 a day
  await mac('/api/mac/songs', {method: 'POST', json: {songs: [{f: 'L.mp3', hash: 'h', wave: up[0], cover: up[1]}]}});
  assert.notEqual((await web('/m/api/pack?f=L.mp3')).data.wave, null);
  const art = await web('/art?f=L.mp3');
  assert.equal((await web(art.headers.get('Location'))).status, 200);
  const third = await web('/m/api/pack?f=L.mp3');  // (over the day's reads: the cues still come, from D1)
  assert.equal(third.status, 200);
  assert.equal(third.data.wave, null);
  assert.match(third.data.cloud, /for today/);
  assert.equal((await web(art.headers.get('Location'))).status, 429);
  // deleting is free at R2: an account can always be deleted, and its files go
  assert.equal((await web('/api/account/delete', {method: 'POST'})).status, 200);
  for (const k of up) assert.equal(await env.bucket.get(`u/${id}/${k}`), null);
});

test('the month rolls over at UTC midnight on the 1st; the day cap at UTC midnight; old rows go', async () => {
  const e = {DB: env.db, OPS_A_MONTH: '2', OPS_A_DAY: '5', OPS_B_MONTH: '100', OPS_B_DAY: '100'};
  const dec31 = new Date('2031-12-31T23:59:00Z'), jan1 = new Date('2032-01-01T00:00:30Z');
  await env.db.prepare("INSERT INTO spend (period, who, a, b) VALUES ('2031-10', '*', 9, 9), ('2031-10-04', 'u1', 9, 9)").run();
  assert.equal(await spend(e, 'u1', 1, 0, new Date('2031-12-01T00:00:00Z')), null);
  assert.equal(await env.db.prepare("SELECT count(*) n FROM spend WHERE period LIKE '2031-10%'").first().then(r => r.n), 0);
  assert.equal(await spend(e, 'u2', 1, 0, dec31), null);
  const full = await spend(e, 'u3', 1, 0, dec31);
  assert.equal(full.status, 503);
  assert.equal(restingUntil(dec31), 'January 1');
  assert.equal((await full.json()).error, "The Crate's cloud is resting until January 1.");
  assert.equal(Number(full.headers.get('Retry-After')), 60);
  assert.equal(await spend(e, 'u3', 1, 0, jan1), null);  // (a new month)
  assert.equal(await spend(e, 'u3', 1, 0, jan1), null);
  assert.equal((await spend(e, 'u3', 1, 0, jan1)).status, 503);
  // the account's own cap, then the next day
  const f = {...e, OPS_A_MONTH: '100', OPS_A_DAY: '2'};
  assert.equal(await spend(f, 'u4', 2, 0, jan1), null);
  assert.equal((await spend(f, 'u4', 1, 0, jan1)).status, 429);
  assert.equal(await spend(f, 'u4', 1, 0, new Date('2032-01-02T00:00:01Z')), null);
  assert.equal((await env.db.prepare("SELECT a FROM spend WHERE period = '2032-01' AND who = '*'").first()).a, 5);
  assert.equal(await spend(e, 'u5', 0, 0, jan1), null);  // (nothing counted: no write)
});

test('the watch: at 90% of reads the cloud rests, of writes or space it takes nothing new; a stop by hand stays', async () => {
  const at = new Date('2033-03-10T12:00:00Z'), e = {DB: env.db, BUCKET: env.bucket, TOTAL_GB: '500', OPS_A_MONTH: '100', OPS_B_MONTH: '100'};
  await env.db.prepare("DELETE FROM spend WHERE period = '2033-03'").run();
  const set = (a, b) => env.db.prepare(`INSERT INTO spend (period, who, a, b) VALUES ('2033-03', '*', ?1, ?2)
      ON CONFLICT (period, who) DO UPDATE SET a = ?1, b = ?2`).bind(a, b).run();
  const halt = () => env.db.prepare('SELECT mode, why FROM halt').first();
  await set(89, 89);
  assert.equal((await watch(e, at)).mode, null);
  assert.equal(await halt(), null);
  await set(90, 0);
  assert.equal((await watch(e, at)).mode, 'readonly');
  assert.deepEqual(await halt(), {mode: 'readonly', why: 'writes'});
  // read-only: no put (Class A), gets still go, with nothing counted for the refused one
  const g = {...e, OPS_A_MONTH: '1000', OPS_B_MONTH: '1000'};
  const no = await spend(g, 'w1', 1, 0, at);
  assert.equal(no.status, 503);
  assert.match((await no.json()).error, /takes nothing new until April 1: what's already there still plays/);
  assert.equal(await spend(g, 'w1', 0, 1, at), null);
  assert.equal((await env.db.prepare("SELECT a, b FROM spend WHERE period = '2033-03-10' AND who = 'w1'").first()).a, 0);
  await set(0, 95);
  assert.equal((await watch(e, at)).mode, 'resting');
  assert.equal((await spend(g, 'w1', 0, 1, at)).status, 503);
  // space: 90% of every account's files together, the deleted accounts' not yet let go included
  await set(0, 0);
  await env.db.prepare("INSERT INTO orphans (key, size) VALUES ('gone/x', ?)").bind(0.9 * 500e9).run();
  const n = 0.9 * 500e9 + await kept();
  assert.deepEqual(await watch(e, at), {mode: 'readonly', a: 0, b: 0, bytes: n, peak: n, usd: 8.44, orphans: 1});
  assert.deepEqual(await halt(), {mode: 'readonly', why: 'space'});
  assert.equal(await env.db.prepare('SELECT count(*) n FROM orphans').first().then(r => r.n), 0);  // (let go: deletes are free)
  assert.equal((await watch(e, at)).mode, null);  // (and the space is back)
  // by hand: ./deploy.sh stop; the watch never lifts it, even with nothing used
  await env.db.prepare("INSERT INTO halt (id, mode, why, at) VALUES (1, 'stopped', 'by hand', 0)").run();
  assert.equal((await watch(e, at)).mode, 'stopped');
  const r = await upload((await user('stopped@example.com')).mac, 'while-stopped');
  assert.equal(r.r.status, 503);
  assert.equal(r.r.data.error, "The Crate's cloud is resting for now.");
  await env.db.prepare('DELETE FROM halt').run();  // (./deploy.sh start)
  assert.equal((await watch(e, at)).mode, null);
  // cost: the month's R2 bill, with the most held this month, past 90% of ACCOUNT_USD: nothing new for anyone
  const c = {...e, ACCOUNT_USD: '1'};  // ($1: 61 GB; 60 GB held all March is 62 GB-months, $0.96 past the free 10)
  await env.db.prepare("UPDATE spend SET peak = 60e9 WHERE period = '2033-03' AND who = '*'").run();
  assert.deepEqual(await watch(c, at).then(w => [w.mode, w.usd]), ['readonly', 0.96]);
  assert.deepEqual(await halt(), {mode: 'readonly', why: 'cost'});
  const full = await spend({...g, ACCOUNT_USD: '1'}, 'w2', 1, 0, at);
  assert.equal(full.status, 503);
  assert.equal((await full.json()).error, "The Crate's cloud is full for now: what's already there still plays.");
  assert.equal((await watch(e, at)).mode, null);  // (ACCOUNT_USD back at $10: open again)
});
const kept = async () => (await env.db.prepare('SELECT coalesce(sum(bytes_used), 0) n FROM users').first()).n;

test("a deleted account's files stay counted until R2 has let them go", async () => {
  const {mac, id, web} = await user('orphan@example.com');
  await env.db.prepare("DELETE FROM spend WHERE who = '*'").run();  // (the month's budget fresh again)
  await env.db.prepare("INSERT INTO orphans (key, size) VALUES ('u/someone/big', 532e9 - 1000 - ?)").bind(await kept()).run();
  const big = await upload(mac, 'x'.repeat(2000));  // (the cloud's 532 GB, with the orphan in it)
  assert.equal(big.r.status, 413);
  assert.equal(big.r.data.error, 'Your cloud space is full.');
  await env.db.prepare('DELETE FROM orphans').run();
  const {s, r} = await upload(mac, 'fits');
  assert.equal(r.status, 200);
  assert.notEqual(await env.bucket.get(`u/${id}/${s}`), null);
  assert.equal((await web('/api/account/delete', {method: 'POST'})).status, 200);
  assert.equal(await env.bucket.get(`u/${id}/${s}`), null);
  assert.equal(await env.db.prepare('SELECT count(*) n FROM orphans').first().then(r => r.n), 0);
});
