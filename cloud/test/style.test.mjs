// The cue style: kept with the account (newest wins, 16 KB at most, one save a minute), and shared only by choice:
// each shared style its own record (install and genre group), no account in it, taken out when sharing is switched
// off, never merged and never read back by anything that sets cues; the administrator's export only (403 for others).
import {test, before, after} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync, readdirSync} from 'node:fs';
import {start, signIn, connectMac} from './harness.mjs';

let env, boss;
before(async () => { env = await start({ADMIN_EMAIL: 'boss@example.com'}); boss = await account('boss@example.com'); });
after(() => env.stop());

async function account(email) {
  const web = await signIn(env, email), mac = await connectMac(env, web);
  return {web, mac, email, id: (await env.db.prepare('SELECT id FROM users WHERE email = ?').bind(email).first()).id};
}
const STYLE = {step: {names: 'bars', snap: true, gap: 8}, style: {number: true, bars: false, start: true}};
const install = c => c.repeat(32);
const post = (who, path, json) => who.mac(path, {method: 'POST', json});
const pool = async () => (await env.db.prepare('SELECT * FROM style_pool ORDER BY install, genre').all()).results;
const rewind = id => env.db.prepare('UPDATE users SET style_saved = 0, style_shared = 0 WHERE id = ?').bind(id).run();

test('saved with the account: a second Mac and the phone get it; the newest wins; one save a minute', async () => {
  const kim = await account('kim@example.com');
  assert.deepEqual((await kim.mac('/api/mac/style')).data, {style: null, at: 0});
  let r = await post(kim, '/api/mac/style', {style: STYLE, at: 1000});
  assert.equal(r.status, 200);
  assert.equal(r.data.kept, true);
  const other = await connectMac(env, kim.web);  // (her other Mac, or this one after a reinstall)
  assert.deepEqual((await other('/api/mac/style')).data, {style: STYLE, at: 1000});
  assert.deepEqual((await kim.web('/api/style')).data, {style: STYLE, at: 1000});

  const newer = {...STYLE, style: {...STYLE.style, bars: true}};
  assert.equal((await other('/api/mac/style', {method: 'POST', json: {style: newer, at: 2000}})).status, 429);
  await rewind(kim.id);
  assert.equal((await other('/api/mac/style', {method: 'POST', json: {style: newer, at: 2000}})).data.kept, true);
  await rewind(kim.id);
  r = await post(kim, '/api/mac/style', {style: STYLE, at: 1500});  // an older one from the first Mac changes nothing
  assert.deepEqual([r.status, r.data.kept, r.data.style, r.data.at], [200, false, newer, 2000]);
});

test('only a style: 16 KB at most, and nothing but its settings (no song names, paths or anything nested)', async () => {
  const jo = await account('jo@example.com');
  const big = {step: Object.fromEntries([...Array(60)].map((_, i) => [`k${i}`, 'x'.repeat(40)])),
    style: Object.fromEntries([...Array(60)].map((_, i) => [`s${i}`, 'y'.repeat(40) + 'z'.repeat(400)]))};
  assert.equal((await post(jo, '/api/mac/style', {style: big, at: 10})).status, 413);
  for (const bad of [{last: {from: ['Music/a.mp3']}}, {step: {from: ['a.mp3']}}, {style: {x: {y: 1}}}, {step: 'a'}, [], null]) {
    assert.equal((await post(jo, '/api/mac/style', {style: bad, at: 10})).status, 400, JSON.stringify(bad));
  }
  assert.equal((await post(jo, '/api/mac/style', {style: STYLE, at: 0})).status, 400);
  assert.equal((await jo.mac('/api/mac/style')).data.style, null);
});

test('off unless switched on: saving a style shares nothing', async () => {
  const ann = await account('ann@example.com'), was = await pool();
  await post(ann, '/api/mac/style', {style: STYLE, at: 5000});
  assert.deepEqual(await pool(), was);
});

test('shared: each its own record, no account in it; replaced only by the same install and genre; off takes it out', async () => {
  const lee = await account('lee@example.com'), max = await account('max@example.com');
  const cols = (await env.db.prepare("SELECT name FROM pragma_table_info('style_pool')").all()).results.map(c => c.name);
  assert.deepEqual(cols.sort(), ['at', 'genre', 'install', 'songs', 'style', 'version']);  // (no user id column)

  const a = {step: {names: 'bars'}, style: {number: true}}, b = {step: {names: 'plain'}, style: {number: false}};
  const share = (who, body) => post(who, '/api/mac/style/share', {version: '1.4.2', songs: 12, ...body});
  assert.equal((await share(lee, {install: install('a'), genre: 'house', style: a})).status, 200);
  assert.equal((await share(lee, {install: install('a'), genre: 'techno', style: b})).status, 429);  // one a minute
  await rewind(lee.id);
  assert.equal((await share(lee, {install: install('a'), genre: 'techno', style: b})).status, 200);
  assert.equal((await share(max, {install: install('b'), genre: 'house', style: b, songs: 30})).status, 200);
  let rows = await pool();
  assert.equal(rows.length, 3);  // two different styles in house: two records, side by side, never combined
  assert.deepEqual(rows.filter(r => r.genre === 'house').map(r => [r.install, r.songs, JSON.parse(r.style)]),
    [[install('a'), 12, a], [install('b'), 30, b]]);
  for (const r of rows) {
    assert.equal(r.version, '1.4.2');
    for (const v of Object.values(r)) for (const who of [lee, max]) {
      assert.ok(!String(v).includes(who.id) && !String(v).includes(who.email), 'no account in a pooled record');
    }
  }
  await rewind(lee.id);
  await share(lee, {install: install('a'), genre: 'house', style: b, songs: 40});  // her house record, replaced
  rows = await pool();
  assert.deepEqual(rows.filter(r => r.install === install('a')).map(r => [r.genre, r.songs]), [['house', 40], ['techno', 12]]);

  for (const bad of [{install: 'short', genre: 'house'}, {install: install('c'), genre: 'polka'}, {install: install('c'), genre: 'house', songs: 0}]) {
    await rewind(lee.id);
    assert.equal((await share(lee, {style: a, ...bad})).status, 400);
  }

  const off = await post(lee, '/api/mac/style/unshare', {install: install('a')});
  assert.deepEqual(off.data, {ok: true, removed: 2});
  assert.deepEqual((await pool()).map(r => r.install), [install('b')]);
  assert.equal((await post(lee, '/api/mac/style/unshare', {install: 'x'})).status, 400);
});

test('the administrator: the count per genre group and every record in the export; 403 for everyone else', async () => {
  const sue = await account('sue@example.com');
  for (const r of [await sue.web('/api/admin/styles'), await sue.mac('/api/mac/admin/styles')]) {
    assert.equal(r.status, 403);
    assert.equal(r.data.records, undefined);
  }
  await rewind(sue.id);
  await post(sue, '/api/mac/style/share', {install: install('d'), genre: 'dnb', songs: 3, version: '1', style: STYLE});
  const panel = (await boss.web('/api/admin/users')).data.styles;
  const rows = await pool(), by = {};
  for (const r of rows) by[r.genre] = (by[r.genre] || 0) + 1;
  assert.deepEqual(panel, {n: rows.length, genres: by});
  for (const r of [await boss.web('/api/admin/styles'), await boss.mac('/api/mac/admin/styles')]) {
    assert.equal(r.status, 200);
    assert.equal(r.data.records.length, rows.length);  // one per record, as kept
    assert.ok(r.data.records.every(x => !('install' in x) && !('user_id' in x)));
    assert.deepEqual(r.data.records.find(x => x.genre === 'dnb'), {genre: 'dnb', songs: 3, version: '1', at: r.data.records.find(x => x.genre === 'dnb').at, style: STYLE});
  }
});

test('nothing reads the pool back: only the share, switch-off, count and export touch it', () => {
  const dir = new URL('../src/', import.meta.url);
  for (const f of readdirSync(dir)) {
    const src = readFileSync(new URL(f, dir), 'utf8');
    if (f === 'style.js') {
      const uses = src.split('\n').filter(l => l.includes('style_pool'));
      assert.ok(uses.every(l => /INSERT INTO style_pool|DELETE FROM style_pool|FROM style_pool (GROUP BY|ORDER BY)/.test(l)), uses.join('\n'));
    } else {
      assert.ok(!src.includes('style_pool'), `${f} reads the pool`);
    }
  }
  const idx = readFileSync(new URL('index.js', dir), 'utf8');
  assert.deepEqual(idx.match(/style\.exportAll/g).length, 2);  // (both behind isAdmin, tested above)
});

test('an install shares for one account: another account can neither replace nor take out its records', async () => {
  const ivy = await account('ivy@example.com'), rex = await account('rex@example.com');
  const share = (who, body) => post(who, '/api/mac/style/share', {version: '1', songs: 5, style: STYLE, ...body});
  assert.equal((await share(ivy, {install: install('e'), genre: 'house'})).status, 200);
  const was = await pool();
  await rewind(rex.id);
  const r = await share(rex, {install: install('e'), genre: 'house', songs: 99});
  assert.equal(r.status, 403);
  assert.equal(r.data.error, 'That install shares for another account.');
  assert.equal((await share(rex, {install: install('e'), genre: 'techno'})).status, 403);
  const off = await post(rex, '/api/mac/style/unshare', {install: install('e')});
  assert.equal(off.status, 403);
  assert.deepEqual(await pool(), was);
  // ivy's own switch-off still works; her account's delete takes her records and her install's claim with it
  assert.deepEqual((await post(ivy, '/api/mac/style/unshare', {install: install('e')})).data, {ok: true, removed: 1});
  await rewind(ivy.id);
  assert.equal((await share(ivy, {install: install('e'), genre: 'house'})).status, 200);
  assert.equal((await ivy.web('/api/account/delete', {method: 'POST', json: {confirm: 'ivy@example.com'}})).status, 200);
  assert.equal((await pool()).some(x => x.install === install('e')), false);
  assert.equal(await env.db.prepare('SELECT 1 FROM style_installs WHERE install = ?').bind(install('e')).first(), null);
  await rewind(rex.id);
  assert.equal((await share(rex, {install: install('e'), genre: 'house'})).status, 200);  // (free again once she's gone)
});
