// The cloud's bill has a ceiling: the storage ACCOUNT_USD buys, the monthly R2 operations budget inside the free
// amounts, each account's daily cap, the month rolling over, the watch, and no R2 call that isn't counted first.
import {test, before, after} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync, readdirSync} from 'node:fs';
import {execFileSync} from 'node:child_process';
import {start, signIn, connectMac, sha} from './harness.mjs';
import {limits, budget, bill, storageGb, CEILING, SMALL, GB, D1_FREE, WORKERS_FREE, WRITES, REQUESTS} from '../src/limits.js';
import {spend, watch, restingUntil, AUDIT_MAX, STEP, PEAK_STEP} from '../src/spend.js';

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
const month = async () => await env.db.prepare(`SELECT coalesce(sum(a), 0) a, coalesce(sum(b), 0) b FROM spend
    WHERE who <> '*' AND period = ?`).bind(new Date().toISOString().slice(0, 7)).first();

test('the ceilings: songs on by default, every account together under $10 a month; vars lower but never raise', () => {
  const on = limits({});
  assert.deepEqual(on, {audio: true, bytes: 200 * GB, songs: 20000, total: 531 * GB, usd: 10, perUser: 5});
  assert.ok(on.bytes >= 128 * GB);  // (a friend's 128 GB USB fits)
  assert.deepEqual(limits({TOTAL_GB: 'lots'}), on);  // (an odd value: the ceiling, never past it)
  assert.equal(limits({TOTAL_GB: '9000'}).total, 531 * GB);
  assert.equal(limits({TOTAL_GB: '50'}).bytes, 50 * GB);
  assert.equal(limits({ACCOUNT_USD: '50'}).total, 531 * GB);  // (a var can't raise the $10)
  assert.equal(limits({ACCOUNT_USD: '2'}).total, storageGb(2) * GB);
  assert.equal(limits({PER_USER_USD: '3'}).perUser, 3);
  const off = limits({TOTAL_GB: '0', MAX_GB: '150'});
  assert.deepEqual(off, {audio: false, bytes: SMALL.account * GB, songs: 20000, total: SMALL.gb * GB, usd: 10, perUser: 5});
  const day = {dayA: 6_000, dayB: 15_000, allA: 8_000, allB: 20_000};
  assert.deepEqual(budget({}), {a: 800_000, b: 8_000_000, ...day});
  assert.deepEqual(budget({TOTAL_GB: '0'}), {a: 300_000, b: 3_000_000, ...day});
  assert.deepEqual(budget({OPS_A_MONTH: '9000000', OPS_B_DAY: '10', OPS_A_ALL_DAY: '1e9'}), {a: 800_000, b: 8_000_000, ...day, dayB: 10});
  // the worst month (DEPLOY.md): every account full all of a 31-day month (R2 bills the daily peak averaged over 30
  // days), at $0.0185 (the dearest rate, from Jan 1 2027), and the operations' whole budget, inside the free amounts
  const at = new Date('2027-01-15T00:00:00Z'), worst = bill({peak: on.total, a: CEILING.a, b: CEILING.b}, at);
  assert.equal(worst.toFixed(2), '9.97');
  assert.ok(worst < CEILING.usd);
  assert.equal(bill({peak: SMALL.gb * GB, a: SMALL.a, b: SMALL.b}, at), 0);  // (songs off: $0)
  for (const usd of [1, 2.5, 5, 10]) assert.ok(bill({peak: storageGb(usd) * GB}, at) <= usd, `$${usd}`);
  // the very worst: every byte the cloud counts, plus the most the audit lets R2 hold that D1 doesn't count (a put
  // cut short, a bug) before it stops uploads, all of a 31-day month, with the operations' whole budget
  for (const usd of [1, 2.5, 5, 7.5, 10]) {
    const most = bill({peak: limits({ACCOUNT_USD: String(usd)}).total + AUDIT_MAX, a: CEILING.a, b: CEILING.b}, at);
    assert.ok(most <= usd, `$${usd}: ${most}`);
  }
  assert.ok(bill({peak: on.total + AUDIT_MAX, a: CEILING.a, b: CEILING.b}, at) <= 10);
  assert.ok(CEILING.a < 1_000_000 && CEILING.b < 10_000_000);
  // every account together maxing out every day of a 31-day month still stays inside the month's budget, and one
  // account's day inside everyone's
  assert.ok(CEILING.allA * 31 <= CEILING.a && CEILING.allB * 31 <= CEILING.b);
  assert.ok(CEILING.dayA <= CEILING.allA && CEILING.dayB <= CEILING.allB);
  // the day's R2 budget used up in full stays well inside D1 Free's rows written and Workers Free's requests a day
  // (both refuse past them: one busy day must not take the cloud down for everyone)
  // (with spend_all's one more row each time an account's month or day count passes a multiple of STEP: a and da
  // each, b and db each)
  assert.ok(CEILING.allA * WRITES.upload + CEILING.allB * WRITES.read + 2 * (CEILING.allA + CEILING.allB) / STEP
    <= 0.7 * D1_FREE.writes);
  const steps = readFileSync(new URL('../migrations/0005_spend_all.sql', import.meta.url), 'utf8').match(/ \/ (\d+) \* \1/g);
  assert.ok(steps.length >= 8 && steps.every(x => x === ` / ${STEP} * ${STEP}`));
  assert.ok(CEILING.allA * REQUESTS.upload + CEILING.allB * REQUESTS.read <= 0.5 * WORKERS_FREE.requests);
  const toml = readFileSync(new URL('../wrangler.toml', import.meta.url), 'utf8');
  assert.doesNotMatch(toml, /^TOTAL_GB = /m);  // (songs on: bounded by ACCOUNT_USD)
  assert.equal(/^MAX_GB = "([\d.]+)"/m.exec(toml)[1], '200');
  assert.equal(/^PER_USER_USD = "([\d.]+)"/m.exec(toml)[1], '5');
  assert.equal(/^ACCOUNT_USD = "([\d.]+)"/m.exec(toml)[1], '10');
  assert.doesNotMatch(toml, /ADMIN_EMAIL = "|@gmail/);  // (the address is deploy.sh's, from admin.txt: the repo is public)
  assert.match(toml, /^crons = \["\*\/5 \* \* \* \*"\]/m);
  assert.match(readFileSync(new URL('../src/index.js', import.meta.url), 'utf8'), /async scheduled\(controller, env, ctx\) \{\s+ctx\.waitUntil\(watch\(env\)/);
});

test("deploy.sh refuses when the account holds other R2 buckets (the free amounts and the bill are the account's)", () => {
  const sh = readFileSync(new URL('../deploy.sh', import.meta.url), 'utf8');
  const line = sh.split('\n').find(l => l.trim().startsWith('names=$(sed -n'));
  assert.ok(line, 'the bucket names line');
  // (with deploy.sh's own shell options: a step that fails on an empty result ends the whole script)
  const run = out => execFileSync('bash', ['-c', `set -euo pipefail; BUCKET=crate-media; out="$1"; ${line.trim()}; printf '%s' "$names"`, '-', out]).toString().trim();
  const list = (...n) => 'Listing buckets...\n' + n.map(x => `name:           ${x}\ncreation_date:  2026-12-01T00:00:00.000Z\n`).join('\n');
  assert.equal(run(list('crate-media')), '');
  assert.equal(run(list('crate-media', 'photos', 'crate-media-old')), 'photos crate-media-old');
  assert.match(sh, /bad\+=\("other R2 buckets share this account's free amounts and bill/);
  // (and a deploy whose output has no workers.dev address reaches its own message, not a silent stop)
  const url = sh.split('\n').find(l => l.startsWith('url=$(printf'));
  assert.ok(url, 'the address line');
  const addr = out => execFileSync('bash', ['-c', `set -euo pipefail; out="$1"; ${url}; printf '[%s]' "$url"`, '-', out]).toString();
  assert.equal(addr('Uploaded crate-cloud\n  https://crate-cloud.someone.workers.dev\n'), '[https://crate-cloud.someone.workers.dev]');
  assert.equal(addr('Uploaded crate-cloud\nNo routes\n'), '[]');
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

test('a bigger playlists file refused by the R2 budget is not counted at its new size', async () => {
  const e = await start({MAX_GB: '0.001', OPS_A_DAY: '3'});
  try {
    const web = await signIn(e, 'lists-refused@example.com'), mac = await connectMac(e, web);
    const id = (await e.db.prepare('SELECT id FROM users WHERE email = ?').bind('lists-refused@example.com').first()).id;
    const used = async () => (await e.db.prepare('SELECT bytes_used n, lists_busy FROM users WHERE id = ?').bind(id).first());
    const lists = n => ({hash: String(n % 10).repeat(64), lists: [{name: 'L', files: Array.from({length: n}, (_, i) => `s-${i}.mp3`)}]});
    assert.equal((await mac('/api/mac/lists', {method: 'POST', json: lists(10)})).status, 200);
    for (const d of ['r1', 'r2']) {  // (the day's 3 Class A used)
      const s = await sha(d.repeat(50));
      assert.equal((await mac(`/api/mac/blob?sha=${s}&kind=cover`, {method: 'PUT', raw: d.repeat(50),
        headers: {'Content-Type': 'application/octet-stream', 'Content-Length': '100'}})).status, 200);
    }
    const was = await used();
    assert.notEqual((await mac('/api/mac/lists', {method: 'POST', json: lists(500)})).status, 200);
    assert.deepEqual(await used(), {...was, lists_busy: 0});  // (the old copy is still the one in R2, at its own size)
  } finally { await e.stop(); }
});

test('space reserved for an upload raises the month\'s whole-cloud peak at once (not only at the next watch)', async () => {
  const e = await start({});
  try {
    const web = await signIn(e, 'peak@example.com'), mac = await connectMac(e, web);
    const m = new Date().toISOString().slice(0, 7), peak = async () =>
      (await e.db.prepare("SELECT peak FROM spend WHERE period = ? AND who = '*'").bind(m).first())?.peak ?? 0;
    const up = async d => { const s = await sha(d); return (await mac(`/api/mac/blob?sha=${s}&kind=cover`, {method: 'PUT', raw: d,
      headers: {'Content-Type': 'application/octet-stream', 'Content-Length': String(d.length)}})).status; };
    assert.equal(await peak(), 0);
    assert.equal(await up('pk'.repeat(100)), 200);
    assert.equal(await peak(), PEAK_STEP);  // (rounded up)
    assert.equal(await up('pq'.repeat(100)), 200);  // (more under the same step: nothing more written)
    assert.equal(await peak(), PEAK_STEP);
    // (a lot more later: the peak follows it up)
    await e.db.prepare('UPDATE users SET bytes_used = bytes_used + ?').bind(PEAK_STEP * 2).run();
    assert.equal(await up('pr'.repeat(100)), 200);
    assert.equal(await peak(), PEAK_STEP * 3);
  } finally { await e.stop(); }
});

test('the peak not noted (the database refusing it): the space reserved for an upload or a playlists file is given back', async () => {
  const e = await start({});
  try {
    const web = await signIn(e, 'nopeak@example.com'), mac = await connectMac(e, web);
    const u = async () => e.db.prepare("SELECT bytes_used b, lists_bytes l, lists_busy y FROM users WHERE email = 'nopeak@example.com'").first();
    const was = await u();
    for (const when of ['INSERT', 'UPDATE'])
      await e.db.prepare(`CREATE TRIGGER no_peak_${when} BEFORE ${when} ON spend WHEN NEW.who = '*' BEGIN SELECT RAISE(ABORT, 'no'); END`).run();
    const d = 'np'.repeat(100), s = await sha(d);
    const r = await mac(`/api/mac/blob?sha=${s}&kind=cover`, {method: 'PUT', raw: d,
      headers: {'Content-Type': 'application/octet-stream', 'Content-Length': String(d.length)}});
    assert.ok(r.status >= 500, String(r.status));
    assert.deepEqual(await u(), was);
    const l = await mac('/api/mac/lists', {method: 'POST', json: {hash: 'b'.repeat(64), lists: [{name: 'A', files: ['a.mp3']}]}});
    assert.ok(l.status >= 500, String(l.status));
    assert.deepEqual(await u(), was);  // (its size and the lock both put back: the Mac sends it again)
  } finally { await e.stop(); }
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

test('the month rolls over at UTC midnight on the 1st; the day caps at UTC midnight; old rows go', async () => {
  const e = {DB: env.db, BUCKET: env.bucket, OPS_A_MONTH: '2', OPS_A_DAY: '5', OPS_B_MONTH: '100', OPS_B_DAY: '100'};
  const dec31 = new Date('2031-12-31T23:59:00Z'), jan1 = new Date('2032-01-01T00:00:30Z');
  await env.db.prepare("INSERT INTO spend (period, who, a, b) VALUES ('2031-10', '*', 0, 0), ('2031-10', 'u1', 9, 9)").run();
  assert.equal(await spend(e, 'u1', 1, 0, new Date('2031-12-01T00:00:00Z')), null);
  await watch(e, new Date('2031-12-01T00:00:00Z'));  // (the cron lets rows older than last month go)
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
  const tired = await spend(f, 'u4', 1, 0, jan1);
  assert.equal(tired.status, 429);
  assert.match((await tired.json()).error, /share of the cloud for today/);
  assert.equal(await spend(f, 'u4', 1, 0, new Date('2032-01-02T00:00:01Z')), null);
  assert.deepEqual({...(await env.db.prepare("SELECT a, day, da FROM spend WHERE period = '2032-01' AND who = 'u4'").first())},
    {a: 3, day: '2032-01-02', da: 1});
  // every account together: the day's budget (allA), whoever's it is, then the next day
  const g = {...e, OPS_A_MONTH: '100', OPS_A_ALL_DAY: '4'};
  const jan3 = new Date('2032-01-03T10:00:00Z');
  for (const who of ['v1', 'v2', 'v3', 'v4']) assert.equal(await spend(g, who, 1, 0, jan3), null);
  const spent = await spend(g, 'v5', 1, 0, jan3);
  assert.equal(spent.status, 503);
  assert.equal((await spent.json()).error, "The Crate's cloud has done all it can for today. It is back tomorrow.");
  assert.equal(Number(spent.headers.get('Retry-After')), 14 * 3600);
  assert.equal(await spend(g, 'v5', 1, 0, new Date('2032-01-04T00:00:01Z')), null);
  assert.equal((await env.db.prepare("SELECT sum(a) a FROM spend WHERE period = '2032-01' AND who <> '*'").first()).a, 10);
  assert.equal(await spend(e, 'u5', 0, 0, jan1), null);  // (nothing counted: no write)
  assert.equal(await env.db.prepare("SELECT count(*) n FROM spend WHERE who = 'u5'").first().then(r => r.n), 0);
});

test('one row written per counted call (D1 Free: 100,000 a day), and an upload within WRITES.upload', async () => {
  const at = new Date('2034-05-05T05:00:00Z'), e = {DB: counting(env.db)};
  assert.equal(await spend(e, 'r1', 1, 0, at), null);
  assert.equal(await spend(e, 'r1', 0, 1, at), null);
  assert.equal(await spend(e, 'r2', 1, 0, at), null);
  // (+2 for an account's first count of the month, spend_all's row and its count; +1 more for the month's first)
  assert.equal(e.DB.written, 3 + 2 + 1);
  const was = e.DB.written;
  for (let i = 0; i < STEP; i++) assert.equal(await spend(e, 'r1', 1, 0, at), null);
  // (its month and its day each passed a multiple of STEP once: one write, or two when they don't pass it together)
  assert.ok(e.DB.written - was >= STEP + 1 && e.DB.written - was <= STEP + 2, `${e.DB.written - was}`);
  // a whole upload (its space, its row, its count, its row marked there): the rows D1 wrote for it
  const {mac} = await user('rows@example.com');
  const w = await env.db.prepare('SELECT 1').run();
  const before = await rowsWritten(), x = await upload(mac, 'rows-1');
  assert.equal(x.r.status, 200);
  assert.ok(await rowsWritten() - before <= WRITES.upload + 1, `${await rowsWritten() - before} rows`);  // (+1: its session seen)
  assert.ok(w);
});
test('the budget check reads a few rows, however many accounts: every account together is one row (spend_all)', async () => {
  const at = new Date('2035-06-06T06:00:00Z'), e = {DB: counting(env.db)};
  const reads = async who => { const r = e.DB.read; assert.equal(await spend(e, who, 1, 0, at), null); return e.DB.read - r; };
  await reads('k0');
  const few = await reads('k0');
  // 300 more accounts this month, 20 of them today: not 300 more rows read a call
  for (let i = 1; i <= 300; i++) {
    await env.db.prepare("INSERT INTO spend (period, who, a, b, day, da, db) VALUES ('2035-06', ?1, 1, 1, ?2, 1, 1)")
      .bind('k' + i, i <= 20 ? '2035-06-06' : '2035-06-05').run();
  }
  assert.ok(await reads('k0') <= few + 2, `${few}`);
  assert.ok(few < 20, `${few}`);
  // near a limit the rows themselves are added up, so nothing past it goes ahead; past it, once, then one row again
  const g = {DB: e.DB, OPS_A_ALL_DAY: '400'};  // (true today: 20 + 3; spend_all's range is wider than what's left)
  let n = 0;
  while (!(await spend(g, 'k0', 1, 0, at))) n++;
  const total = await env.db.prepare("SELECT sum(da) n FROM spend WHERE period = '2035-06' AND day = '2035-06-06' AND who <> '*'").first();
  assert.equal(total.n, 400);  // (exactly the day's budget: not one over)
  assert.equal(n, 400 - 23);
  const r = e.DB.read;
  assert.ok(await spend(g, 'k0', 1, 0, at));
  assert.ok(e.DB.read - r < 50, `${e.DB.read - r}`);  // (refused from the one row, settled: not the 321 account rows)
});

test("a read never adds up every account's rows for the writes' budget (D1 Free's rows read a day)", async () => {
  const at = new Date('2035-07-07T07:00:00Z'), e = {DB: counting(env.db)};
  // 300 accounts with one write each today: the day's writes all used, and spend_all's range wider than what's left
  for (let i = 1; i <= 300; i++) {
    await env.db.prepare("INSERT INTO spend (period, who, a, b, day, da, db) VALUES ('2035-07', ?1, 1, 0, '2035-07-07', 1, 0)")
      .bind('w' + i).run();
  }
  const g = {DB: e.DB, OPS_A_ALL_DAY: '300'};
  const r = e.DB.read;
  for (let i = 0; i < 5; i++) assert.equal(await spend(g, 'reader', 0, 1, at), null);  // (reads go on)
  assert.ok(e.DB.read - r < 100, `${e.DB.read - r}`);  // (not 300 account rows each)
  assert.ok(await spend(g, 'reader', 1, 0, at));  // (a write: refused, from the rows added up)
});

test("the writes' day used up doesn't count the reads' day over: playback goes on to its own budget", async () => {
  const at = new Date('2035-08-08T08:00:00Z'), g = {DB: env.db, OPS_A_ALL_DAY: '1', OPS_B_ALL_DAY: '60'};
  assert.equal(await spend(g, 'player', 1, 0, at), null);
  for (let i = 0; i < 39; i++) assert.equal(await spend(g, 'player', 0, 1, at), null);
  assert.ok(await spend(g, 'player', 1, 0, at));  // (the day's one write is used: refused, and settled)
  let n = 39;
  while (!(await spend(g, 'player', 0, 1, at))) n++;
  assert.equal(n, 60);  // (every read of the day's 60, not one fewer)
});

// a D1 that adds up the rows each statement wrote (meta.rows_written), as D1's daily limit counts them
function counting(db) {
  const c = {written: 0, read: 0};
  const wrap = st => new Proxy(st, {get(t, k) {
    if (k === 'bind') return (...a) => wrap(t.bind(...a));
    if (k === 'run' || k === 'first' || k === 'all') return async (...a) => {
      const r = await (k === 'first' ? t.run() : t[k](...a));
      c.written += r.meta.rows_written || 0;
      c.read += r.meta.rows_read || 0;
      return k === 'first' ? (r.results[0] ?? null) : r;
    };
    return t[k];
  }});
  return new Proxy(db, {get(t, k) {
    if (k === 'written') return c.written;
    if (k === 'read') return c.read;
    if (k === 'prepare') return sql => wrap(t.prepare(sql));
    return t[k];
  }});
}
// every row D1 wrote since the test began: sqlite counts them for us (total_changes) only per connection, so the
// spend rows the upload made are read back instead: the users, blobs and spend rows it touched
const rowsWritten = async () => (await env.db.prepare(`SELECT (SELECT coalesce(sum(a + b), 0) FROM spend WHERE who <> '*')
    + (SELECT count(*) FROM blobs) * 3 AS n`).first()).n;

test('the watch: at 90% of reads the cloud rests, of writes or space it takes nothing new; a stop by hand stays', async () => {
  const at = new Date('2033-03-10T12:00:00Z'), e = {DB: env.db, BUCKET: env.bucket, TOTAL_GB: '500', OPS_A_MONTH: '100', OPS_B_MONTH: '100'};
  await env.db.prepare("DELETE FROM spend WHERE period = '2033-03'").run();
  const set = (a, b) => env.db.batch([env.db.prepare("DELETE FROM spend WHERE period = '2033-03' AND who <> '*'"),
    env.db.prepare("INSERT INTO spend (period, who, a, b) VALUES ('2033-03', 'x', ?1, ?2)").bind(a, b)]);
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
  assert.deepEqual({...(await env.db.prepare("SELECT a, b FROM spend WHERE period = '2033-03' AND who = 'w1'").first())}, {a: 0, b: 1});
  await set(0, 95);
  assert.equal((await watch(e, at)).mode, 'resting');
  assert.equal((await spend(g, 'w1', 0, 1, at)).status, 503);
  // space: 90% of every account's files together, the deleted accounts' not yet let go included
  await set(0, 0);
  await env.db.prepare("INSERT INTO orphans (key, size) VALUES ('gone/x', ?)").bind(0.9 * 500e9).run();
  const n = 0.9 * 500e9 + await kept();
  const w = await watch(e, at);
  assert.deepEqual({...w, audit: undefined}, {mode: 'readonly', a: 0, b: 0, bytes: n, peak: n, usd: 8.44, orphans: 1, audit: undefined});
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
  await env.db.prepare('DELETE FROM spend').run();  // (the month's budget fresh again)
  await env.db.prepare("INSERT INTO orphans (key, size) VALUES ('u/someone/big', 531e9 - 1000 - ?)").bind(await kept()).run();
  const big = await upload(mac, 'x'.repeat(2000));  // (the cloud's 531 GB, with the orphan in it)
  assert.equal(big.r.status, 413);
  assert.equal(big.r.data.error, 'Your cloud space is full.');
  await env.db.prepare('DELETE FROM orphans').run();
  const {s, r} = await upload(mac, 'fits');
  assert.equal(r.status, 200, JSON.stringify(r.data));
  assert.notEqual(await env.bucket.get(`u/${id}/${s}`), null);
  assert.equal((await web('/api/account/delete', {method: 'POST'})).status, 200);
  assert.equal(await env.bucket.get(`u/${id}/${s}`), null);
  assert.equal(await env.db.prepare('SELECT count(*) n FROM orphans').first().then(r => r.n), 0);
});
