// The administrator's panel: every account at a glance, and what he can do to one (Give $5 more, its limit, pause or
// resume, delete its cloud copy). Only the account whose address is ADMIN_EMAIL (spend.js isAdmin, checked here on
// every call); anyone else gets 403. Every action is kept in admin_log, and the account is told in its inbox.
import {json, now} from './util.js';
import {bill, cost, limits, PRICE, WARN} from './limits.js';
import {isAdmin, openAsks, usd as money} from './spend.js';
import {deleteAccount} from './library.js';
import {note} from './inbox.js';
import {counts} from './style.js';

const NO = () => json({error: 'Only the administrator can do that.'}, 403);
const ID = /^[0-9a-f]{32}$/;
export const PAUSED_TEXT = 'Michael paused your cloud for now.';
export const RESUMED_TEXT = 'Your cloud is back on.';
export const gave = v => `Michael gave you ${money(v)} more.`;

/** ok, warned (80% of its limit), limited (at it), paused. */
export function status(r, cap, usd) {
  return r.paused ? 'paused' : usd + PRICE.b > cap ? 'limited' : usd >= WARN * cap ? 'warned' : 'ok';
}

/** The panel's numbers: {month: {usd, ceiling, users, bytes}, styles: {n, genres}, users: [{id, name, email, last, songs, bytes, usd, cap, status}]}. */
async function table(env, at = new Date()) {
  const month = at.toISOString().slice(0, 7), L = limits(env);
  const [rows, tot] = await env.DB.batch([
    env.DB.prepare(`SELECT u.id, u.email, u.bytes_used AS bytes, u.cap_usd, u.paused, u.created, s.peak, s.a, s.b,
          (SELECT label FROM invites WHERE user_id = u.id AND label IS NOT NULL AND label <> '' LIMIT 1) AS label,
          (SELECT max(seen) FROM sessions WHERE user_id = u.id) AS seen,
          (SELECT count(*) FROM songs WHERE user_id = u.id) AS songs
        FROM users u LEFT JOIN spend s ON s.period = ?1 AND s.who = u.id ORDER BY seen IS NULL, seen DESC LIMIT 500`).bind(month),
    env.DB.prepare(`SELECT (SELECT count(*) FROM users) AS n, (SELECT coalesce(sum(bytes_used), 0) FROM users) AS bytes,
          (SELECT coalesce(sum(size), 0) FROM orphans) AS orphans, (SELECT peak FROM spend WHERE period = ?1 AND who = '*') AS peak,
          (SELECT coalesce(sum(a), 0) FROM spend WHERE period = ?1 AND who <> '*') AS a,
          (SELECT coalesce(sum(b), 0) FROM spend WHERE period = ?1 AND who <> '*') AS b`).bind(month),
  ]);
  const t = tot.results[0];
  return {
    month: {usd: Math.round(bill({peak: Math.max(t.peak || 0, t.bytes + t.orphans), a: t.a, b: t.b}, at) * 100) / 100,
      ceiling: L.usd, users: t.n, bytes: t.bytes},
    styles: await counts(env),  // cue styles shared (Options' switch), by genre group: on file, used by nothing
    users: rows.results.map(r => {
      const usd = cost({peak: Math.max(r.peak || 0, r.bytes), a: r.a || 0, b: r.b || 0}, at), cap = r.cap_usd ?? L.perUser;
      return {id: r.id, name: r.label || r.email || r.id, email: r.email || '', last: r.seen || r.created, songs: r.songs,
        bytes: r.bytes, usd: Math.round(usd * 100) / 100, cap, status: status(r, cap, usd)};
    }),
  };
}

/** GET: the panel. */
export async function users(env, user) {
  return isAdmin(env, user) ? json(await table(env)) : NO();
}

/** GET ?id=: what deleting this account's cloud copy takes away (its songs, files, bytes), and the word to type. */
export async function preview(env, user, id) {
  if (!isAdmin(env, user)) return NO();
  const r = ID.test(id || '') && await env.DB.prepare(`SELECT id, email, bytes_used AS bytes, lists_bytes,
      (SELECT count(*) FROM songs WHERE user_id = ?1) AS songs, (SELECT count(*) FROM blobs WHERE user_id = ?1) AS files
      FROM users WHERE id = ?1`).bind(id).first();
  if (!r) return json({error: 'That account is gone.'}, 404);
  return json({id: r.id, email: r.email || '', songs: r.songs, files: r.files + (r.lists_bytes ? 1 : 0), bytes: r.bytes,
    confirm: r.email || r.id});
}

/**
 * POST {op, id, usd?, confirm?}: give (usd more a month, default 5, as ./deploy.sh extend), limit (its limit set to
 * usd), pause, resume, delete (confirm: its address typed; its cloud copy only, through the same path as the account's
 * own delete: library.js deleteAccount). Each is logged in admin_log in the same batch as the change itself.
 * {ok, cap, asks, month, users} back.
 */
export async function act(req, env, user, fixed) {
  if (!isAdmin(env, user)) return NO();
  const b = await req.json().catch(() => ({})), op = fixed || b.op, L = limits(env), t = now();
  if (!['give', 'limit', 'pause', 'resume', 'delete'].includes(op)) return json({error: 'Which action?'}, 400);
  if (typeof b.id !== 'string' || !ID.test(b.id)) return json({error: 'Which account?'}, 400);
  const u = await env.DB.prepare('SELECT id, email, bytes_used, cap_usd FROM users WHERE id = ?').bind(b.id).first();
  if (!u) return json({error: 'That account is gone.'}, 404);
  const log = (detail, after = '') => env.DB.prepare(`INSERT INTO admin_log (at, admin, action, target, detail)
      SELECT ?1, ?2, ?3, ?4, json_patch(?5, ${after ? `json_object(${after})` : "'{}'"}) FROM users WHERE id = ?4`)
    .bind(t, user.id, op, u.id, JSON.stringify(detail));
  const closeAsks = env.DB.prepare('UPDATE asks SET closed = ? WHERE user_id = ? AND closed IS NULL').bind(t, u.id);
  // (a Give from a request (ask: true: the bell or the requests list) only while that request is still open: answered
  // anywhere else meanwhile, a second click gives nothing)
  if (op === 'give' && b.ask === true && !await env.DB.prepare('SELECT 1 FROM asks WHERE user_id = ? AND closed IS NULL')
    .bind(u.id).first()) return json({error: 'Already answered.'}, 409);
  if (op === 'give' || op === 'limit') {
    // (a number only: "$5" or nothing is refused, never read as 0)
    const v = op === 'give' && b.usd === undefined ? 5 : b.usd, was = u.cap_usd ?? L.perUser;
    if (!(typeof v === 'number' && Number.isFinite(v) && (op === 'give' ? v > 0 : v >= 0) && v <= L.usd)) return json({error: `An amount up to ${money(L.usd)}.`}, 400);
    const to = Math.min(L.usd, Math.round((op === 'give' ? was + v : v) * 100) / 100);
    if (op === 'give' && to <= was) return json({error: `Already at ${money(L.usd)}, the most there is.`}, 400);
    const set = op === 'give' ? 'min(?3, round(coalesce(cap_usd, ?2) + ?1, 2))' : 'min(?3, round(?1, 2))';
    await env.DB.batch([
      env.DB.prepare(`UPDATE users SET cap_usd = ${set} WHERE id = ?4`).bind(v, L.perUser, L.usd, u.id),
      closeAsks,
      note(env, u.id, op, op === 'give' ? gave(Math.round((to - was) * 100) / 100) : `Your limit is now ${money(v)} a month.`),
      log({usd: v, was: u.cap_usd ?? L.perUser}, "'cap', cap_usd"),
    ]);
  } else if (op === 'pause' || op === 'resume') {
    await env.DB.batch([
      env.DB.prepare('UPDATE users SET paused = ? WHERE id = ?').bind(op === 'pause' ? 1 : 0, u.id),
      note(env, u.id, op, op === 'pause' ? PAUSED_TEXT : RESUMED_TEXT),
      log({}),
    ]);
  } else {
    if (u.id === user.id) return json({error: "That's your own account: delete it from your own Options."}, 400);
    const want = (u.email || u.id).toLowerCase();
    if (String(b.confirm ?? '').trim().toLowerCase() !== want) return json({error: `Type ${u.email || u.id} to delete it.`}, 400);
    const r = await env.DB.prepare(`SELECT (SELECT count(*) FROM songs WHERE user_id = ?1) AS songs,
        (SELECT count(*) FROM blobs WHERE user_id = ?1) AS files`).bind(u.id).first();
    // (logged in the same batch as the rows going: the delete itself is the account's own, rows then files, and safe
    // against uploads on their way; its requests go with its rows)
    await deleteAccount(env, {id: u.id}, [log({email: u.email || '', songs: r.songs, files: r.files, bytes: u.bytes_used})]);
  }
  const cap = await env.DB.prepare('SELECT cap_usd FROM users WHERE id = ?').bind(u.id).first();
  return json({ok: true, cap: cap ? cap.cap_usd ?? L.perUser : null, asks: await openAsks(env), ...await table(env)});
}
