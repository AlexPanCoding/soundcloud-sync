// The bell and the administrator's panel: each account's messages kept in D1 with an unread count; the panel (only
// ADMIN_EMAIL's account: everyone else 403) with Give $5 more, the limit, pause and resume, and delete (the whole
// account, typed confirm, and the phone edits its Mac hasn't taken typed too, through the account's own delete); every
// action in admin_log.
import {test, before, after} from 'node:test';
import assert from 'node:assert/strict';
import {start, signIn, connectMac, sha} from './harness.mjs';
import {PAUSED, watch} from '../src/spend.js';

let env, boss;
before(async () => { env = await start({ADMIN_EMAIL: 'boss@example.com'}); boss = await account('boss@example.com'); });
after(() => env.stop());

async function account(email) {
  const web = await signIn(env, email), mac = await connectMac(env, web);
  return {web, mac, email, id: (await env.db.prepare('SELECT id FROM users WHERE email = ?').bind(email).first()).id};
}
const put = (mac, data) => sha(data).then(s => mac(`/api/mac/blob?sha=${s}&kind=cover`, {method: 'PUT', raw: data,
  headers: {'Content-Type': 'application/octet-stream', 'Content-Length': String(Buffer.byteLength(data))}}));
const logs = async () => (await env.db.prepare('SELECT admin, action, target, detail FROM admin_log ORDER BY id').all()).results;
const user = id => env.db.prepare('SELECT cap_usd, paused FROM users WHERE id = ?').bind(id).first();
const act = (who, json) => who.web('/api/admin/act', {method: 'POST', json});

test('everyone but the administrator: 403 on every part of the panel, from the phone and the Mac; nothing changes', async () => {
  const jo = await account('jo@example.com'), sam = await account('sam@example.com');
  const was = await logs(), before = await user(sam.id);
  for (const r of [
    await jo.web('/api/admin/users'), await jo.web(`/api/admin/user?id=${sam.id}`),
    await jo.mac('/api/mac/admin/users'), await jo.mac(`/api/mac/admin/user?id=${sam.id}`),
    await jo.web('/api/admin/give', {method: 'POST', json: {id: sam.id}}),
    await jo.mac('/api/mac/admin/give', {method: 'POST', json: {id: sam.id}}),
    ...await Promise.all(['give', 'limit', 'pause', 'resume', 'delete'].flatMap(op => [
      act(jo, {op, id: sam.id, usd: 1, confirm: sam.email}),
      jo.mac('/api/mac/admin/act', {method: 'POST', json: {op, id: sam.id, usd: 1, confirm: sam.email}})])),
  ]) {
    assert.equal(r.status, 403);
    assert.equal(r.data.error, 'Only the administrator can do that.');
  }
  assert.deepEqual(await logs(), was);
  assert.deepEqual(await user(sam.id), before);
  assert.equal((await jo.web('/api/me')).data.admin, undefined);  // (so the page never shows the menu item)
  assert.equal((await jo.mac('/api/mac/state')).data.admin, undefined);
  assert.equal((await boss.web('/api/me')).data.admin, true);
  assert.equal((await boss.mac('/api/mac/state')).data.admin, true);
});

test('the bell: a request lands in the administrator\'s inbox once a day; opening it marks it read; Give tells the account', async () => {
  const kim = await account('kim@example.com');
  assert.equal((await boss.web('/api/me')).data.unread, 0);
  assert.equal((await kim.web('/api/ask', {method: 'POST', json: {}})).data.sent, true);
  assert.equal((await kim.mac('/api/mac/ask', {method: 'POST', json: {}})).data.sent, false);  // (one a day)
  assert.equal((await boss.web('/api/me')).data.unread, 1);
  assert.equal((await boss.mac('/api/mac/state')).data.unread, 1);
  const box = (await boss.web('/api/inbox')).data, m = box.messages[0];
  assert.equal(box.unread, 1);
  assert.deepEqual({kind: m.kind, from: m.from, read: m.read}, {kind: 'ask', from: kim.id, read: false});
  assert.match(m.text, /^kim@example\.com asked for more · \$0 of \$5 · 0\.0 GB · 0 songs$/);
  // nobody else can mark it, and odd input is refused
  assert.equal((await kim.web('/api/inbox/read', {method: 'POST', json: {id: m.id}})).data.unread, 0);
  assert.equal((await boss.web('/api/me')).data.unread, 1);
  assert.equal((await boss.web('/api/inbox/read', {method: 'POST', json: {id: 'x'}})).status, 400);
  // opened: read
  assert.equal((await boss.mac('/api/mac/inbox/read', {method: 'POST', json: {id: m.id}})).data.unread, 0);
  assert.equal((await boss.mac('/api/mac/inbox')).data.messages[0].read, true);
  // Give $5 more: kim is told, and the request is answered
  const g = await act(boss, {op: 'give', id: kim.id});
  assert.equal(g.data.cap, 10);
  assert.deepEqual(g.data.asks, []);
  const k = (await kim.web('/api/inbox')).data;
  assert.equal(k.unread, 1);
  assert.equal(k.messages[0].text, 'Michael gave you $5 more.');
  assert.equal((await kim.web('/api/me')).data.unread, 1);
  assert.equal((await kim.web('/api/inbox/read', {method: 'POST', json: {all: true}})).data.unread, 0);
  // answered: its Give $5 more is gone from the administrator's bell; at the ceiling, Give is refused, never said
  const after = (await boss.web('/api/inbox')).data.messages.find(x => x.id === m.id);
  assert.equal(after.from, undefined);
  assert.equal((await act(boss, {op: 'give', id: kim.id, ask: true})).status, 409);  // (answered: a second click gives nothing)
  assert.equal((await act(boss, {op: 'give', id: kim.id})).status, 400);
  await act(boss, {op: 'limit', id: kim.id, usd: 8});
  assert.equal((await act(boss, {op: 'give', id: kim.id})).data.cap, 10);
  assert.equal((await kim.web('/api/inbox')).data.messages[0].text, 'Michael gave you $2 more.');
  // only a number: "$5", nothing or null never becomes a $0 limit
  for (const usd of ['$5', null, undefined, '3']) assert.equal((await act(boss, {op: 'limit', id: kim.id, usd})).status, 400);
  assert.equal((await act(boss, {op: 'give', id: kim.id, usd: null})).status, 400);
  assert.equal((await boss.web('/api/admin/users')).data.users.find(u => u.id === kim.id).cap, 10);
});

test("80% and the limit: each account told once a month for each limit, by the cron's watch", async () => {
  const lee = await account('lee@example.com'), month = new Date().toISOString().slice(0, 7);
  assert.equal((await act(boss, {op: 'limit', id: lee.id, usd: 0.1})).data.cap, 0.1);
  await kim(lee);  // (the limit's own message read)
  const w = () => watch({DB: env.db, BUCKET: env.bucket, ADMIN_EMAIL: 'boss@example.com'});
  const ops = a => env.db.prepare(`INSERT INTO spend (period, who, a) VALUES (?1, ?2, ?3)
      ON CONFLICT (period, who) DO UPDATE SET a = ?3`).bind(month, lee.id, a).run();
  await ops(20000);  // ($0.09 of $0.10)
  await w(); await w();
  let box = (await lee.web('/api/inbox')).data;
  assert.equal(box.unread, 1);
  assert.equal(box.messages[0].text, "You've used 80% of this month's $0.1.");
  await ops(30000);  // ($0.135: over)
  await w(); await w();
  box = (await lee.web('/api/inbox')).data;
  assert.equal(box.unread, 2);
  assert.equal(box.messages[0].text, "You've reached this month's $0.1 limit.");
  // a new limit: told again at its 80%
  await act(boss, {op: 'limit', id: lee.id, usd: 0.15});
  await w();
  box = (await lee.web('/api/inbox')).data;
  assert.equal(box.messages[0].text, "You've used 80% of this month's $0.15.");
  assert.equal(box.messages.filter(m => m.kind === 'warn').length, 2);
});
async function kim(who) { await who.web('/api/inbox/read', {method: 'POST', json: {all: true}}); }

test('the panel: the month against the ceiling, a row an account; limit, pause and resume work and are logged', async () => {
  const max = await account('max@example.com');
  assert.equal((await put(max.mac, 'cover-of-max')).status, 200);
  let p = (await boss.web('/api/admin/users')).data;
  assert.deepEqual(Object.keys(p.month).sort(), ['bytes', 'ceiling', 'usd', 'users']);
  assert.equal(p.month.ceiling, 10);
  assert.equal(p.month.users, (await env.db.prepare('SELECT count(*) n FROM users').first()).n);
  let row = p.users.find(u => u.id === max.id);
  assert.deepEqual({...row, last: typeof row.last, usd: row.usd >= 0},
    {id: max.id, name: 'max@example.com', email: 'max@example.com', last: 'number', songs: 0, bytes: 12, usd: true, cap: 5, status: 'ok'});
  assert.deepEqual((await boss.mac('/api/mac/admin/users')).data, p);
  // its limit
  const n = (await logs()).length;
  p = (await act(boss, {op: 'limit', id: max.id, usd: 3})).data;
  assert.equal(p.users.find(u => u.id === max.id).cap, 3);
  assert.equal((await act(boss, {op: 'limit', id: max.id, usd: 11})).status, 400);  // (never past ACCOUNT_USD)
  assert.equal((await act(boss, {op: 'limit', id: max.id, usd: -1})).status, 400);
  assert.equal((await act(boss, {op: 'nope', id: max.id})).status, 400);
  // paused: nothing goes to R2 for it, in its own words; the Mac waits; the panel says so
  p = (await boss.mac('/api/mac/admin/act', {method: 'POST', json: {op: 'pause', id: max.id}})).data;
  assert.equal(p.users.find(u => u.id === max.id).status, 'paused');
  const r = await put(max.mac, 'cover-two');
  assert.equal(r.status, 503);
  assert.equal(r.data.error, PAUSED);
  assert.equal((await max.mac('/api/mac/state')).data.hold, PAUSED);
  const me = (await max.web('/api/me')).data.cost;
  assert.equal(me.paused, true);
  assert.equal(me.limited, true);
  assert.equal(me.text, PAUSED);
  assert.equal((await max.web('/art?f=x')).status === 200, false);
  // resumed
  await act(boss, {op: 'resume', id: max.id});
  assert.equal((await put(max.mac, 'cover-two')).status, 200);
  assert.equal((await max.mac('/api/mac/state')).data.hold, null);
  assert.deepEqual((await max.web('/api/inbox')).data.messages.map(m => m.text),
    ['Your cloud is back on.', 'Michael paused your cloud for now.', 'Your limit is now $3 a month.']);
  // every action logged: who, what, to whom (the refused ones not)
  const l = (await logs()).slice(n);
  assert.deepEqual(l.map(x => [x.admin, x.action, x.target]),
    [[boss.id, 'limit', max.id], [boss.id, 'pause', max.id], [boss.id, 'resume', max.id]]);
  assert.deepEqual(JSON.parse(l[0].detail), {usd: 3, was: 5, cap: 3});
});

test('delete: shows what goes, needs the address typed, takes the whole account through the safe path, logged', async () => {
  const ann = await account('ann@example.com');
  assert.equal((await put(ann.mac, 'ann-cover')).status, 200);
  await ann.mac('/api/mac/songs', {method: 'POST', json: {songs: [{f: 'A.mp3', hash: 'h'}]}});
  const pv = (await boss.web(`/api/admin/user?id=${ann.id}`)).data;
  assert.deepEqual(pv, {id: ann.id, email: 'ann@example.com', songs: 1, files: 1, bytes: 9, edits: 0, confirm: 'ann@example.com',
    text: 'Deletes ann@example.com account: its sign-in, invite, 1 songs, 1 files (0.0 GB), requests, messages and shared ' +
      'cue styles. Nothing on their Mac. They need a new invite to come back.'});
  assert.deepEqual((await boss.mac(`/api/mac/admin/user?id=${ann.id}`)).data, pv);
  assert.equal((await boss.web('/api/admin/user?id=nope')).status, 404);
  // a file on its way when the account goes (as the race fix: kept counted a day, and its late put takes it out)
  const data = 'z'.repeat(600), s = await sha(data), buf = Buffer.from(data);
  let go;
  const gate = new Promise(r => { go = r; });
  const late = ann.mac(`/api/mac/blob?sha=${s}&kind=cover`, {method: 'PUT', headers: {'Content-Type': 'application/octet-stream',
    'Content-Length': '600'}, raw: new ReadableStream({async start(c) { c.enqueue(buf.subarray(0, 10)); await gate; c.enqueue(buf.subarray(10)); c.close(); }})});
  for (let i = 0; i < 200 && !await env.db.prepare('SELECT 1 FROM blobs WHERE sha = ? AND pending <> 0').bind(s).first(); i++)
    await new Promise(r => setTimeout(r, 10));
  const n = (await logs()).length;
  assert.equal((await act(boss, {op: 'delete', id: ann.id, confirm: 'ann'})).status, 400);
  assert.equal((await act(boss, {op: 'delete', id: ann.id})).status, 400);
  assert.equal((await act(boss, {op: 'delete', id: boss.id, confirm: 'boss@example.com'})).status, 400);  // (not his own here)
  assert.equal((await logs()).length, n);
  const d = await act(boss, {op: 'delete', id: ann.id, confirm: ' ANN@example.com '});
  assert.equal(d.status, 200);
  assert.equal(d.data.users.some(u => u.id === ann.id), false);
  assert.equal(await env.db.prepare('SELECT 1 FROM users WHERE id = ?').bind(ann.id).first(), null);
  for (const t of ['songs', 'blobs', 'sessions', 'inbox', 'asks'])
    assert.equal((await env.db.prepare(`SELECT count(*) n FROM ${t} WHERE user_id = ?`).bind(ann.id).first()).n, 0, t);
  const o = await env.db.prepare('SELECT size, until FROM orphans WHERE key = ?').bind(`u/${ann.id}/${s}`).first();
  assert.equal(o.size, 600);
  assert.ok(o.until > Date.now() / 1000 + 86000);
  go();
  assert.notEqual((await late).status, 200);
  const {objects} = await env.bucket.list({prefix: `u/${ann.id}/`});
  assert.deepEqual(objects, []);
  // her Mac is signed out of the cloud (it keeps everything of its own), and the delete is logged
  assert.equal((await ann.mac('/api/mac/state')).status, 401);
  const l = (await logs()).slice(n);
  assert.deepEqual(l.map(x => [x.admin, x.action, x.target]), [[boss.id, 'delete', ann.id]]);
  assert.deepEqual(JSON.parse(l[0].detail), {email: 'ann@example.com', songs: 1, files: 2, bytes: 609});
  assert.equal((await act(boss, {op: 'delete', id: ann.id, confirm: 'ann@example.com'})).status, 404);
});

test('delete: phone edits the Mac has not taken yet are refused unless their number is typed too', async () => {
  const pat = await account('pat@example.com'), pad = ms => ({ms, name: '', color: '#28e214'});
  const pads = (...x) => [...x, ...Array(8 - x.length).fill(null)];
  await pat.mac('/api/mac/songs', {method: 'POST', json: {songs: [{f: 'P.mp3', hash: 'h', cues: {'hot:A': pad(1000)}}]}});
  const edit = (id, ms) => pat.web('/m/api/sync', {method: 'POST', json: {edits: [{id, f: 'P.mp3', t: Date.now() / 1000,
    base: {pads: pads(pad(1000)), mem: []}, pads: pads(pad(1000), pad(ms)), mem: []}]}});
  assert.deepEqual((await edit('p1', 2000)).data.done, ['p1']);
  let pv = (await boss.web(`/api/admin/user?id=${pat.id}`)).data;
  assert.equal(pv.edits, 1);
  assert.match(pv.text, /, and 1 phone edit their Mac hasn't taken yet\. Nothing on their Mac\./);
  // the Mac takes it (asks for the ones after it): none left
  const seq = (await pat.mac('/api/mac/edits?since=0')).data.edits[0].seq;
  await pat.mac(`/api/mac/edits?since=${seq}`);
  assert.equal((await boss.web(`/api/admin/user?id=${pat.id}`)).data.edits, 0);
  await pat.mac('/api/mac/edits?since=999999');  // (a Mac can't claim edits that aren't there)
  assert.deepEqual([(await edit('p2', 3000)).data.done, (await edit('p3', 4000)).data.done], [['p2'], ['p3']]);
  pv = (await boss.web(`/api/admin/user?id=${pat.id}`)).data;
  assert.equal(pv.edits, 2);
  const n = (await logs()).length;
  for (const edits of [undefined, '', '1', 'two']) {
    const r = await act(boss, {op: 'delete', id: pat.id, confirm: 'pat@example.com', edits});
    assert.equal(r.status, 409);
    assert.equal(r.data.error, "Their Mac hasn't taken 2 phone edits yet: they would be lost. Type 2 to delete them too.");
  }
  assert.equal((await logs()).length, n);
  assert.ok(await env.db.prepare('SELECT 1 FROM users WHERE id = ?').bind(pat.id).first());
  assert.equal((await env.db.prepare('SELECT count(*) n FROM edits WHERE user_id = ?').bind(pat.id).first()).n, 3);
  // the Mac's ack on its songs counts too: one taken, one left
  await pat.mac('/api/mac/songs', {method: 'POST', json: {ack: seq + 1, songs: []}});
  assert.equal((await boss.web(`/api/admin/user?id=${pat.id}`)).data.edits, 1);
  assert.equal((await act(boss, {op: 'delete', id: pat.id, confirm: 'pat@example.com', edits: '2'})).status, 409);
  const d = await act(boss, {op: 'delete', id: pat.id, confirm: 'pat@example.com', edits: ' 1 '});
  assert.equal(d.status, 200);
  assert.equal(await env.db.prepare('SELECT 1 FROM users WHERE id = ?').bind(pat.id).first(), null);
  assert.equal((await env.db.prepare('SELECT count(*) n FROM edits WHERE user_id = ?').bind(pat.id).first()).n, 0);
  assert.equal(JSON.parse((await logs()).at(-1).detail).edits, 1);
});
