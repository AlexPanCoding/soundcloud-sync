// Each account's month: its estimated R2 cost metered in D1 before every R2 call; at 80% a warning, at its limit
// (PER_USER_USD) no more uploads or reads, in the administrator's words with one button; ./deploy.sh extend lifts it.
import {test, before, after} from 'node:test';
import assert from 'node:assert/strict';
import {start, signIn, connectMac, sha} from './harness.mjs';
import {cost, PRICE} from '../src/limits.js';
import {limitText} from '../src/spend.js';

const TEXT = "You've reached this month's limit. The app's administrator is covering your costs for now. To extend it, email admin@example.com.";
let env;
before(async () => { env = await start({PER_USER_USD: '0.00002', ADMIN_EMAIL: 'admin@example.com'}); });
after(() => env.stop());

async function account(email) {
  const web = await signIn(env, email), mac = await connectMac(env, web);
  return {web, mac, id: (await env.db.prepare('SELECT id FROM users WHERE email = ?').bind(email).first()).id};
}
async function upload(mac, data, kind = 'cover') {
  const s = await sha(data);
  const r = await mac(`/api/mac/blob?sha=${s}&kind=${kind}`, {method: 'PUT', raw: data,
    headers: {'Content-Type': 'application/octet-stream', 'Content-Length': String(Buffer.byteLength(data))}});
  return {s, r};
}
const month = () => new Date().toISOString().slice(0, 7);
const all = async () => (await env.db.prepare("SELECT a, b FROM spend WHERE who = '*' AND period = ?").bind(month()).first()) || {a: 0, b: 0};

test('the words: exact, with the address from ADMIN_EMAIL (never one in the code)', () => {
  assert.equal(limitText({ADMIN_EMAIL: 'admin@example.com'}), TEXT);
  assert.equal(limitText({}), "You've reached this month's limit. The app's administrator is covering your costs for now. To extend it, ask the app's administrator.");
  assert.equal(limitText({ADMIN_EMAIL: 'not an address'}), limitText({}));
});

test('at its limit an account takes no more uploads or reads, before R2; nobody else pays; extend lifts it', async () => {
  const {web, mac, id} = await account('spender@example.com');
  const up = [];
  for (let i = 0; i < 4; i++) { const x = await upload(mac, `art-${i}`); assert.equal(x.r.status, 200); up.push(x.s); }
  const used = (await env.db.prepare('SELECT bytes_used n FROM users WHERE id = ?').bind(id).first()).n;
  const before = await all();
  const {s, r} = await upload(mac, 'art-4');  // (a 5th put: $0.0000225, over its $0.00002)
  assert.equal(r.status, 429);
  assert.equal(r.data.error, TEXT);
  assert.equal(r.data.limit, true);
  assert.match(r.data.mailto, /^mailto:admin@example\.com\?subject=/);
  assert.ok(Number(r.headers.get('Retry-After')) > 0);
  assert.equal(await env.bucket.get(`u/${id}/${s}`), null);
  assert.equal((await env.db.prepare('SELECT bytes_used n FROM users WHERE id = ?').bind(id).first()).n, used);
  assert.deepEqual(await all(), before);
  // its page: "$0 of $0.00002", limited, the words and the address for its one button
  const me = (await web('/api/me')).data.cost;
  assert.deepEqual({...me, usd: undefined}, {usd: undefined, cap: 0.00002, warn: true, limited: true, text: TEXT, mailto: 'admin@example.com'});
  assert.deepEqual((await mac('/api/mac/state')).data.cost, me);
  const page = (await web('/link')).data.replace(/&#39;/g, "'");
  assert.ok(page.includes(TEXT), 'the account page says it');
  assert.equal(page.match(/<a class="btn" href="mailto:admin@example\.com\?subject=[^"]+">Email<\/a>/g).length, 1);
  // reads (Class B) count too: a few more go, then the same words, with no R2 call
  await mac('/api/mac/songs', {method: 'POST', json: {songs: [{f: 'S.mp3', hash: 'h', cover: up[0]}]}});
  let last, n = 0;
  for (; n < 10; n++) {
    const art = await web('/art?f=S.mp3');
    last = await web(art.headers.get('Location'));
    if (last.status !== 200) break;
  }
  assert.ok(n >= 1 && n <= 6, `${n} reads`);
  assert.equal(last.status, 429);
  assert.equal(last.data.error, TEXT);
  const row = await env.db.prepare('SELECT peak, a, b FROM spend WHERE period = ? AND who = ?').bind(month(), id).first();
  assert.deepEqual([row.a, row.b], [4, n]);
  assert.ok(cost(row) <= 0.00002 && cost(row) + PRICE.b > 0.00002);
  assert.equal((await all()).b, before.b + n);
  // ./deploy.sh extend spender@example.com 1: its own limit, uploads and reads go again
  await env.db.prepare('UPDATE users SET cap_usd = 1 WHERE id = ?').bind(id).run();
  assert.equal((await upload(mac, 'art-4')).r.status, 200);
  assert.deepEqual((await web('/api/me')).data.cost, {usd: 0, cap: 1, warn: false, limited: false});
});

test('at 80% of its limit the account is warned; deleting is never refused', async () => {
  const e = await start({ADMIN_EMAIL: 'admin@example.com'});  // ($5, the setting's default)
  try {
    const web = await signIn(e, 'warned@example.com');
    const id = (await e.db.prepare('SELECT id FROM users WHERE email = ?').bind('warned@example.com').first()).id;
    assert.deepEqual((await web('/api/me')).data.cost, {usd: 0, cap: 5, warn: false, limited: false});
    assert.match((await web('/link')).data, /<p class="small" id="cost">\$0 of \$5 this month<\/p>/);
    // $4.25 of operations this month (as a hacked Mac uploading all day would make)
    await e.db.prepare('INSERT INTO spend (period, who, a, b) VALUES (?, ?, ?, 0)').bind(month(), id, Math.round(4.25 / PRICE.a)).run();
    assert.deepEqual((await web('/api/me')).data.cost, {usd: 4.25, cap: 5, warn: true, limited: false});
    assert.match((await web('/link')).data.replace(/&#39;/g, "'"), /<p class="warn" id="cost">You've used \$4\.25 of your \$5 this month\.<\/p>/);
    await e.db.prepare('UPDATE spend SET a = ? WHERE who = ?').bind(Math.round(5 / PRICE.a), id).run();
    assert.equal((await web('/api/me')).data.cost.limited, true);
    assert.equal((await web('/api/account/delete', {method: 'POST'})).status, 200);
  } finally { await e.stop(); }
});
