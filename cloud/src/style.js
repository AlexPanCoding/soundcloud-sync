// The account's learnt cue style (the Mac's Learn from my cues: its settings and how it names cues; never a song's
// name, path or sound), kept with the account so it survives a reinstall and reaches its other Macs and the phone.
// The newest wins. And, only when someone switches it on in Options, a copy of it shared for improving auto cues:
// each kept as its own record (one per install and genre group), never merged with another, never read back by
// anything that sets cues; on file for the administrator's export until he decides how to use them.
import {json, now} from './util.js';
import {isAdmin} from './spend.js';

export const MAX = 16 * 1024;             // bytes a style may take
export const EVERY = 60;                  // seconds between two saves (or two shares) of one account
export const GENRES = ['house', 'techno', 'trance', 'dnb', 'dubstep', 'bass', 'trap', 'hiphop', 'pop', 'latin', 'afro', 'other'];
const INSTALL = /^[0-9a-f]{32}$/;
const NO = () => json({error: 'Only the administrator can do that.'}, 403);
const NOT_YOURS = () => json({error: 'That install shares for another account.'}, 403);

/** This install for this account: claimed by the first account to share from it; true when it is this account's. */
async function mine(env, user, install) {
  await env.DB.prepare('INSERT INTO style_installs (install, user_id) VALUES (?, ?) ON CONFLICT (install) DO NOTHING')
    .bind(install, user.id).run();
  const r = await env.DB.prepare('SELECT user_id FROM style_installs WHERE install = ?').bind(install).first();
  return !!r && r.user_id === user.id;
}

/** The account's delete (library.js deleteAccount): its installs' shared records and their claims, in its batch. */
export const forget = (env, id) => [
  env.DB.prepare('DELETE FROM style_pool WHERE install IN (SELECT install FROM style_installs WHERE user_id = ?)').bind(id),
  env.DB.prepare('DELETE FROM style_installs WHERE user_id = ?').bind(id),
];

/** The request's JSON, read with the size cap: null when larger, undefined when not JSON. */
async function read(req) {
  const n = Number(req.headers.get('Content-Length') || 0);
  if (n > MAX + 1024) return null;
  const text = await req.text();
  if (new TextEncoder().encode(text).byteLength > MAX + 1024) return null;
  try { return JSON.parse(text); } catch { return undefined; }
}

const plain = v => typeof v === 'boolean' || (typeof v === 'number' && Number.isFinite(v)) ||
  (typeof v === 'string' && v.length <= 40);

/** {step, style} only: two flat objects of short keys and plain values (a setting, a number, a yes/no). Else null. */
export function clean(s) {
  if (!s || typeof s !== 'object' || Array.isArray(s)) return null;
  const out = {};
  for (const [k, v] of Object.entries(s)) {
    if (k !== 'step' && k !== 'style') return null;
    if (!v || typeof v !== 'object' || Array.isArray(v)) return null;
    const e = Object.entries(v);
    if (e.length > 60 || e.some(([a, b]) => a.length > 40 || !plain(b))) return null;
    out[k] = v;
  }
  const text = JSON.stringify(out);
  return new TextEncoder().encode(text).byteLength <= MAX ? text : null;
}

const tooBig = () => json({error: 'That cue style is too large.'}, 413);
const soon = () => json({error: 'Saved a moment ago. Try again in a minute.'}, 429, {'Retry-After': String(EVERY)});

/** GET: {style, at} (null when none saved yet). */
export async function get(env, user) {
  const r = await env.DB.prepare('SELECT style, style_at FROM users WHERE id = ?').bind(user.id).first();
  return json({style: r && r.style ? JSON.parse(r.style) : null, at: (r && r.style_at) || 0});
}

/**
 * POST {style: {step, style}, at}: kept when newer than the one saved (at: when it was learnt, by the Mac's clock);
 * an older one changes nothing. One save a minute. {ok, kept, style, at}: what the account has now.
 */
export async function put(req, env, user) {
  const b = await read(req);
  if (b === null) return tooBig();
  const at = Math.floor(Number(b && b.at)), text = clean(b && b.style);
  if (!text) return b && b.style && JSON.stringify(b.style).length > MAX ? tooBig() : json({error: 'Not a cue style.'}, 400);
  if (!(at > 0) || at > now() + 86400) return json({error: 'When was it learnt?'}, 400);
  const t = now();
  // (one statement: newer than the saved one and not saved in the last minute, or nothing changes)
  const r = await env.DB.prepare(`UPDATE users SET style = ?1, style_at = ?2, style_saved = ?3
      WHERE id = ?4 AND coalesce(style_at, 0) < ?2 AND style_saved <= ?3 - ?5`).bind(text, at, t, user.id, EVERY).run();
  if (!r.meta.changes) {
    const u = await env.DB.prepare('SELECT style_at, style_saved FROM users WHERE id = ?').bind(user.id).first();
    if (u && (u.style_at || 0) < at) return soon();
  }
  const now_ = await env.DB.prepare('SELECT style, style_at FROM users WHERE id = ?').bind(user.id).first();
  return json({ok: true, kept: !!r.meta.changes, style: now_.style ? JSON.parse(now_.style) : null, at: now_.style_at || 0});
}

/**
 * POST {install, genre, songs, version, style}: shared (Options' switch on). Kept as its own record: this install's
 * record for that genre group is replaced, every other record stays as it is. No account is written with it.
 */
export async function share(req, env, user) {
  const b = await read(req);
  if (b === null) return tooBig();
  if (!b || typeof b !== 'object') return json({error: 'Not a cue style.'}, 400);
  const text = clean(b.style), songs = Math.floor(Number(b.songs)), version = String(b.version || '').slice(0, 40);
  if (!text) return json({error: 'Not a cue style.'}, 400);
  if (typeof b.install !== 'string' || !INSTALL.test(b.install)) return json({error: 'Which install?'}, 400);
  if (!GENRES.includes(b.genre)) return json({error: 'Which genre group?'}, 400);
  if (!(songs > 0) || songs > 100000) return json({error: 'From how many songs?'}, 400);
  if (!await mine(env, user, b.install)) return NOT_YOURS();  // (only the account that shares from this install)
  const t = now();
  // the account's own clock for the rate limit (one share a minute); the record itself carries no account
  const r = await env.DB.prepare('UPDATE users SET style_shared = ?1 WHERE id = ?2 AND style_shared <= ?1 - ?3')
    .bind(t, user.id, EVERY).run();
  if (!r.meta.changes) return soon();
  await env.DB.prepare(`INSERT INTO style_pool (install, genre, songs, version, at, style) VALUES (?1, ?2, ?3, ?4, ?5, ?6)
      ON CONFLICT (install, genre) DO UPDATE SET songs = ?3, version = ?4, at = ?5, style = ?6`)
    .bind(b.install, b.genre, songs, version, t, text).run();
  return json({ok: true});
}

/** POST {install}: sharing switched off; every record of that install taken out (only by the account it shares for). */
export async function unshare(req, env, user) {
  const b = await read(req);
  if (!b || typeof b.install !== 'string' || !INSTALL.test(b.install)) return json({error: 'Which install?'}, 400);
  if (!await mine(env, user, b.install)) return NOT_YOURS();
  const r = await env.DB.prepare(`DELETE FROM style_pool WHERE install = ?1
      AND EXISTS (SELECT 1 FROM style_installs WHERE install = ?1 AND user_id = ?2)`).bind(b.install, user.id).run();
  return json({ok: true, removed: r.meta.changes});
}

/** How many shared, by genre group: {n, genres: {house: 3, ...}} (the admin panel's line). */
export async function counts(env) {
  const {results} = await env.DB.prepare('SELECT genre, count(*) AS n FROM style_pool GROUP BY genre ORDER BY genre').all();
  return {n: results.reduce((a, r) => a + r.n, 0), genres: Object.fromEntries(results.map(r => [r.genre, r.n]))};
}

/** GET: the administrator's export, every record on its own (no install id: nothing that points back to anyone). */
export async function exportAll(env, user) {
  if (!isAdmin(env, user)) return NO();
  const {results} = await env.DB.prepare('SELECT genre, songs, version, at, style FROM style_pool ORDER BY genre, at').all();
  return json({at: now(), ...(await counts(env)),
    records: results.map(r => ({genre: r.genre, songs: r.songs, version: r.version, at: r.at, style: JSON.parse(r.style)}))},
  200, {'Content-Disposition': 'attachment; filename="cue-styles.json"'});
}
