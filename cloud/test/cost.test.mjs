// Each account's month: its estimated R2 cost metered in D1 before every R2 call; at 80% a warning, at its limit
// (PER_USER_USD) no more uploads or reads, in the administrator's words with one button (Ask for more: a request kept
// in D1, one a day, nothing sent anywhere); the administrator's Give $5 more, or ./deploy.sh extend, lifts it.
import {test, before, after} from 'node:test';
import assert from 'node:assert/strict';
import {start, signIn, connectMac, sha} from './harness.mjs';
import {cost, PRICE} from '../src/limits.js';
import {ASKED, askLine, isAdmin, limitText} from '../src/spend.js';

const TEXT = "You've reached this month's limit. The app's administrator is covering your costs for now.";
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
const all = async () => await env.db.prepare(`SELECT coalesce(sum(a), 0) a, coalesce(sum(b), 0) b FROM spend
    WHERE who <> '*' AND period = ?`).bind(month()).first();

test('the words: exact, and no address to email beside the Ask for more button (the button is the way)', () => {
  assert.equal(limitText({ADMIN_EMAIL: 'admin@example.com'}), TEXT);
  assert.equal(limitText({}), TEXT);
  assert.doesNotMatch(limitText({ADMIN_EMAIL: 'admin@example.com'}), /email|@/);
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
  assert.ok(Number(r.headers.get('Retry-After')) > 0);
  assert.equal(await env.bucket.get(`u/${id}/${s}`), null);
  assert.equal((await env.db.prepare('SELECT bytes_used n FROM users WHERE id = ?').bind(id).first()).n, used);
  assert.deepEqual(await all(), before);
  // uploads wait now (the Mac sends none: hold), and the account is warned; reads still go, so not yet "limited"
  let me = (await web('/api/me')).data.cost;
  assert.deepEqual({...me, usd: undefined}, {usd: undefined, cap: 0.00002, warn: true, limited: false, asked: false});
  const st = (await mac('/api/mac/state')).data;
  assert.deepEqual(st.cost, me);
  assert.equal(st.hold, TEXT);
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
  // its page: limited now (no read left either), the words, and its one button
  me = (await web('/api/me')).data.cost;
  assert.deepEqual({...me, usd: undefined}, {usd: undefined, cap: 0.00002, warn: true, limited: true, asked: false, text: TEXT});
  assert.deepEqual((await mac('/api/mac/state')).data.cost, me);
  const page = (await web('/link')).data.replace(/&#39;/g, "'");
  assert.ok(page.includes(TEXT), 'the account page says it');
  assert.equal(page.match(/<button class="btn" id="ask" type="button">Ask for more<\/button>/g).length, 1);
  assert.doesNotMatch(page, /mailto:/);  // (the address comes only with the press: /api/ask)
  const row = await env.db.prepare('SELECT peak, a, b FROM spend WHERE period = ? AND who = ?').bind(month(), id).first();
  assert.deepEqual([row.a, row.b], [4, n]);
  assert.ok(cost(row) <= 0.00002 && cost(row) + PRICE.b > 0.00002);
  assert.equal((await all()).b, before.b + n);
  // ./deploy.sh extend spender@example.com 1: its own limit, uploads and reads go again
  await env.db.prepare('UPDATE users SET cap_usd = 1 WHERE id = ?').bind(id).run();
  assert.equal((await upload(mac, 'art-4')).r.status, 200);
  assert.deepEqual((await web('/api/me')).data.cost, {usd: 0, cap: 1, warn: false, limited: false, asked: false});
});

test('Ask for more: the request kept in D1, one a day, nothing sent anywhere', async () => {
  const {web, mac, id} = await account('asker@example.com');
  const x = await upload(mac, 'ask-1');
  await mac('/api/mac/songs', {method: 'POST', json: {songs: [{f: 'A.mp3', hash: 'h', cover: x.s}]}});
  await env.db.prepare('UPDATE users SET cap_usd = 1 WHERE id = ?').bind(id).run();
  const r = await web('/api/ask', {method: 'POST'});
  assert.equal(r.status, 200);
  assert.deepEqual(r.data, {ok: true, sent: true, text: 'Sent. Michael will get back to you.'});
  assert.equal(ASKED, r.data.text);
  assert.doesNotMatch(JSON.stringify(r.data), /mailto|@/);
  const bytes = (await env.db.prepare('SELECT bytes_used n FROM users WHERE id = ?').bind(id).first()).n;
  const row = await env.db.prepare('SELECT * FROM asks WHERE user_id = ?').bind(id).first();
  assert.deepEqual({...row, at: 0}, {user_id: id, day: new Date().toISOString().slice(0, 10), at: 0, who: 'asker@example.com',
    usd: 0, cap: 1, bytes, songs: 1, limited: 0, closed: null});
  assert.ok(Math.abs(row.at - Date.now() / 1000) < 60);
  // a second press today (from the Mac too): no second request, the same words
  const again = await mac('/api/mac/ask', {method: 'POST'});
  assert.deepEqual(again.data, {ok: true, sent: false, text: ASKED});
  assert.equal(await env.db.prepare('SELECT count(*) n FROM asks WHERE user_id = ?').bind(id).first().then(r => r.n), 1);
  assert.equal((await web('/api/me')).data.cost.asked, true);
  assert.match((await web('/link')).data, /id="ask" type="button" disabled>Sent\. Michael will get back to you\.</);
  // the next day: a new request
  await env.db.prepare("UPDATE asks SET day = '2000-01-01' WHERE user_id = ?").bind(id).run();
  assert.equal((await web('/api/ask', {method: 'POST'})).data.sent, true);
  // signed out: nothing kept
  assert.equal((await env.client()('/api/ask', {method: 'POST'})).status, 401);
  // deleting the account takes its requests with it
  assert.equal((await web('/api/account/delete', {method: 'POST'})).status, 200);
  assert.equal(await env.db.prepare('SELECT count(*) n FROM asks WHERE user_id = ?').bind(id).first().then(r => r.n), 0);
});

test("the administrator's view: each request in one line with Give $5 more; only ADMIN_EMAIL's account; extend closes it", async () => {
  const boss = await account('admin@example.com'), jo = await account('jordan@example.com');
  const label = 'Jordan';  // (an invite's name is the name shown)
  await env.db.prepare("INSERT INTO invites (hash, label, created, expires, user_id) VALUES ('h-jordan', ?, 0, 0, ?)").bind(label, jo.id).run();
  await env.db.prepare('UPDATE users SET bytes_used = 31.2e9 WHERE id = ?').bind(jo.id).run();
  await env.db.prepare(`INSERT INTO songs (user_id, f, hash, meta, updated) SELECT ?, 'J' || value || '.mp3', 'h', '{}', 0 FROM json_each(?)`)
    .bind(jo.id, JSON.stringify(Array.from({length: 1240}, (_, i) => i))).run();
  const at = new Date();
  await env.db.prepare('INSERT INTO spend (period, who, a, b, day, da, db, peak) VALUES (?, ?, ?, 0, ?, 0, 0, 0)')
    .bind(at.toISOString().slice(0, 7), jo.id, Math.round(4.9 / PRICE.a), at.toISOString().slice(0, 10)).run();
  await env.db.prepare('UPDATE users SET cap_usd = 5 WHERE id = ?').bind(jo.id).run();
  assert.equal((await jo.web('/api/ask', {method: 'POST'})).data.sent, true);
  // nobody else sees the requests or can answer them
  for (const who of [jo]) {
    assert.equal((await who.web('/api/admin/asks')).status, 403);
    assert.equal((await who.web('/api/admin/give', {method: 'POST', json: {id: jo.id}})).status, 403);
    assert.equal((await who.mac('/api/mac/admin/give', {method: 'POST', json: {id: jo.id}})).status, 403);
    assert.equal((await who.web('/api/me')).data.asks, undefined);
    assert.equal((await who.mac('/api/mac/state')).data.asks, undefined);
    assert.doesNotMatch((await who.web("/link")).data, /data-give="/);
  }
  assert.equal(await env.db.prepare('SELECT cap_usd FROM users WHERE id = ?').bind(jo.id).first().then(r => r.cap_usd), 5);
  // the administrator: on the phone (/api/me, the account page) and the Mac (its state, for the notification too)
  const row = await env.db.prepare('SELECT usd, bytes, songs, limited FROM asks WHERE user_id = ?').bind(jo.id).first();
  const line = `Jordan asked for more · $${row.usd.toFixed(2)} of $5 · 31.2 GB · 1,240 songs · ${row.limited ? 'limit reached' : ''}`.replace(/ · $/, '');
  assert.equal(row.songs, 1240);
  const me = (await boss.web('/api/me')).data;
  assert.equal(me.admin, true);
  assert.deepEqual(me.asks.map(a => [a.id, a.line]), [[jo.id, line]]);
  assert.deepEqual((await boss.mac('/api/mac/state')).data.asks, me.asks);
  assert.deepEqual((await boss.web('/api/admin/asks')).data.asks, me.asks);
  const page = (await boss.web('/link')).data;
  assert.ok(page.includes(`data-give="${jo.id}">Give $5 more</button>`));
  // Give $5 more (from the Mac here): as ./deploy.sh extend, and the request is answered
  const g = await boss.mac('/api/mac/admin/give', {method: 'POST', json: {id: jo.id}});
  assert.deepEqual({ok: g.data.ok, cap: g.data.cap, asks: g.data.asks}, {ok: true, cap: 10, asks: []});
  assert.equal(await env.db.prepare('SELECT cap_usd FROM users WHERE id = ?').bind(jo.id).first().then(r => r.cap_usd), 10);
  assert.ok(await env.db.prepare('SELECT closed FROM asks WHERE user_id = ?').bind(jo.id).first().then(r => r.closed > 0));
  assert.deepEqual((await jo.web('/api/me')).data.cost.cap, 10);
  // never past ACCOUNT_USD ($10), whatever is asked; odd input refused
  assert.equal((await boss.web('/api/admin/give', {method: 'POST', json: {id: jo.id}})).status, 400);  // (at it: nothing to give, never said)
  assert.equal((await boss.web('/api/admin/users')).data.users.find(u => u.id === jo.id).cap, 10);
  assert.equal((await boss.web('/api/admin/give', {method: 'POST', json: {id: jo.id, usd: 50}})).status, 400);
  assert.equal((await boss.web('/api/admin/give', {method: 'POST', json: {id: 'x'}})).status, 400);
  assert.equal((await boss.web('/api/admin/give', {method: 'POST', json: {id: 'f'.repeat(32)}})).status, 404);
});

test('Give $5 more under a lower ACCOUNT_USD gives what the ceiling leaves, never refused and never past it', async () => {
  const e = await start({ACCOUNT_USD: '3', PER_USER_USD: '1', ADMIN_EMAIL: 'admin3@example.com'});
  try {
    const boss = await signIn(e, 'admin3@example.com');
    await signIn(e, 'pat3@example.com');
    const id = (await e.db.prepare('SELECT id FROM users WHERE email = ?').bind('pat3@example.com').first()).id;
    const g = await boss('/api/admin/give', {method: 'POST', json: {id}});
    assert.equal(g.status, 200);
    assert.equal(g.data.cap, 3);
    assert.equal((await boss('/api/admin/give', {method: 'POST', json: {id}})).status, 400);  // (at the ceiling)
    assert.equal((await e.db.prepare('SELECT cap_usd FROM users WHERE id = ?').bind(id).first()).cap_usd, 3);
  } finally { await e.stop(); }
});

test('without ADMIN_EMAIL nobody is the administrator; the words and the line', async () => {
  const e = await start({});
  try {
    const web = await signIn(e, 'admin@example.com');
    assert.equal((await web('/api/admin/asks')).status, 403);
    assert.equal((await web('/api/me')).data.admin, undefined);
  } finally { await e.stop(); }
  assert.equal(isAdmin({ADMIN_EMAIL: 'Admin@Example.com'}, {email: 'admin@example.com'}), true);
  assert.equal(isAdmin({ADMIN_EMAIL: 'admin@example.com'}, {email: null}), false);
  assert.equal(askLine({who: 'Ana', usd: 5, cap: 5, bytes: 123.45e9, songs: 1, limited: 1}),
    'Ana asked for more · $5 of $5 · 123.5 GB · 1 song · limit reached');
});

test('at 80% of its limit the account is warned; deleting is never refused', async () => {
  const e = await start({ADMIN_EMAIL: 'admin@example.com'});  // ($5, the setting's default)
  try {
    const web = await signIn(e, 'warned@example.com');
    const id = (await e.db.prepare('SELECT id FROM users WHERE email = ?').bind('warned@example.com').first()).id;
    assert.deepEqual((await web('/api/me')).data.cost, {usd: 0, cap: 5, warn: false, limited: false, asked: false});
    assert.match((await web('/link')).data, /<p class="small" id="cost">\$0 of \$5 this month<\/p>/);
    // $4.25 of operations this month (as a hacked Mac uploading all day would make)
    await e.db.prepare('INSERT INTO spend (period, who, a, b) VALUES (?, ?, ?, 0)').bind(month(), id, Math.round(4.25 / PRICE.a)).run();
    assert.deepEqual((await web('/api/me')).data.cost, {usd: 4.25, cap: 5, warn: true, limited: false, asked: false});
    assert.match((await web('/link')).data.replace(/&#39;/g, "'"), /<p class="warn" id="cost">You've used \$4\.25 of your \$5 this month\.<\/p>/);
    await e.db.prepare('UPDATE spend SET a = ? WHERE who = ?').bind(Math.round(5 / PRICE.a) + 1, id).run();  // (not one more read)
    assert.equal((await web('/api/me')).data.cost.limited, true);
    assert.equal((await web('/api/account/delete', {method: 'POST'})).status, 200);
  } finally { await e.stop(); }
});
