// Every R2 call goes through here. R2 is the one part of the cloud Cloudflare bills past its free amounts, and it has no
// spending cap of its own, so each call is counted in D1 first (limits.js budget) and refused, with no R2 call at all,
// once the month's budget for every account together, or the day's for one account, is used up.
// In the same count, each account's estimated cost this month (limits.js cost: its peak storage and its operations at
// list price) is held under its own limit (PER_USER_USD, or its own from ./deploy.sh extend): past it, nothing more.
// The count is one D1 batch (one round trip, three rows written) per R2 call; a request that makes no R2 call writes none.
// Apart from that counting, a cron (watch, every 5 minutes) reads the month's totals and stops the whole cloud at 90% of
// any of them or of ACCOUNT_USD (the halt row, read in the same batch), and ./deploy.sh stop stops it by hand.
import {json, random} from './util.js';
import {bill, budget, cost, costSql, limits, PRICE, WARN, WATCH} from './limits.js';

/** An R2 call that wasn't made: `response` is the answer to give (index.js sends it). */
export class Refused extends Error {
  constructor(response) { super('over the R2 budget'); this.response = response; }
}

const DAY = 86400_000;
const firstOfNextMonth = at => new Date(Date.UTC(at.getUTCFullYear(), at.getUTCMonth() + 1, 1));
const wait = (at, until) => ({'Retry-After': String(Math.max(1, Math.ceil((until - at) / 1000)))});

/** "January 1": when the month's budget starts again (UTC). */
export const restingUntil = at => firstOfNextMonth(at).toLocaleDateString('en-US', {month: 'long', day: 'numeric', timeZone: 'UTC'});

export const resting = (at = new Date()) =>
  json({error: `The Crate's cloud is resting until ${restingUntil(at)}.`}, 503, wait(at, firstOfNextMonth(at)));

const tired = (at = new Date()) =>
  json({error: 'This account has used its share of the cloud for today. It is back tomorrow.'}, 429,
    wait(at, Date.UTC(at.getUTCFullYear(), at.getUTCMonth(), at.getUTCDate()) + DAY));

/** An account past its month's limit: the words the app shows, and the address its one button writes to. */
export const limitText = env => `You've reached this month's limit. The app's administrator is covering your costs for now. ${
  admin(env) ? `To extend it, email ${admin(env)}.` : 'To extend it, ask the app\'s administrator.'}`;
const admin = env => /^[^\s@<>"]+@[^\s@<>"]+\.[a-z]{2,}$/i.test(env.ADMIN_EMAIL || '') ? env.ADMIN_EMAIL : '';
export const limited = (env, at = new Date()) => json({error: limitText(env), limit: true,
  mailto: admin(env) ? `mailto:${admin(env)}?subject=${encodeURIComponent('The Crate: my monthly limit')}` : null},
  429, wait(at, firstOfNextMonth(at)));

/** The account's own SQL check: its month's cost, with its stored bytes at `bytes` and `a`, `b` more operations, still
 * within its limit. `id`, `bytes`: SQL (a bound parameter, a column); the rest are numbers. */
export function withinLimit(env, at, id, bytes, a = 0, b = 0) {
  const month = at.toISOString().slice(0, 7), mine = c => `coalesce((SELECT ${c} FROM spend WHERE period = '${month}' AND who = ${id}), 0)`;
  return `${costSql(`max(${mine('peak')}, ${bytes})`, `${mine('a')} + ${Number(a)}`, `${mine('b')} + ${Number(b)}`, at)}
    <= coalesce((SELECT cap_usd FROM users WHERE id = ${id}), ${limits(env).perUser})`;
}

/** "$4" or "$4.25". */
export const usd = v => '$' + (Number.isInteger(v) ? v : v.toFixed(2));
/** The account's month in words: "$0.12 of $5 this month", the 80% warning, or the limit's words. */
export const meterWords = m => m.limited ? m.text : m.warn ? `You've used ${usd(m.usd)} of your ${usd(m.cap)} this month.`
  : `${usd(m.usd)} of ${usd(m.cap)} this month`;

/** This account's month so far, for its page: {usd, cap, warn, limited} (dollars). */
export async function meter(env, id, at = new Date()) {
  const r = await env.DB.prepare(`SELECT u.bytes_used, u.cap_usd, s.peak, s.a, s.b FROM users u
      LEFT JOIN spend s ON s.period = ? AND s.who = u.id WHERE u.id = ?`).bind(at.toISOString().slice(0, 7), id).first() || {};
  const usd = cost({peak: Math.max(r.peak || 0, r.bytes_used || 0), a: r.a || 0, b: r.b || 0}, at);
  const cap = r.cap_usd ?? limits(env).perUser;
  const full = usd + PRICE.a > cap;  // (no room for one more upload)
  return {usd: Math.round(usd * 100) / 100, cap, warn: usd >= WARN * cap, limited: full,
    ...(full ? {text: limitText(env), mailto: admin(env) || null} : {})};
}

const halted = (h, at) => h.mode === 'resting' ? resting(at)
  : h.mode === 'stopped' ? json({error: "The Crate's cloud is resting for now."}, 503, {'Retry-After': '3600'})
  : h.why === 'space' || h.why === 'cost' ? json({error: "The Crate's cloud is full for now: what's already there still plays."}, 503, {'Retry-After': '3600'})
  : json({error: `The Crate's cloud takes nothing new until ${restingUntil(at)}: what's already there still plays.`}, 503,
    wait(at, firstOfNextMonth(at)));

/**
 * Counts `a` Class A and `b` Class B operations for this account: null when they may go ahead, else the answer to give.
 * Three rows, each added to only when the one before took this very request (its tag): the account's day (under its
 * daily cap, and the cloud not stopped for this kind of call), then its month (its cost, with its stored bytes as they
 * are now, within its limit), then every account's month (under the budget). So an account past its own cap or limit
 * never uses up anyone else's month. Any D1 error throws: no count, no R2 call.
 */
export async function spend(env, who, a, b, at = new Date()) {
  if (!a && !b) return null;
  const B = budget(env), iso = at.toISOString(), month = iso.slice(0, 7), day = iso.slice(0, 10);
  if (a > B.dayA || b > B.dayB) return tired(at);
  if (a > B.a || b > B.b) return resting(at);
  const tag = random(9), open = `NOT EXISTS (SELECT 1 FROM halt WHERE mode <> 'readonly' OR ${a > 0 ? 1 : 0})`;
  const took = p => `(SELECT tag FROM spend WHERE period = ${p} AND who = ?2) = ?5`;
  const cap = 'coalesce((SELECT cap_usd FROM users WHERE id = ?2), ?7)';
  const [halt, mine, mon, all] = await env.DB.batch([
    env.DB.prepare('SELECT mode, why FROM halt WHERE id = 1'),
    env.DB.prepare(`INSERT INTO spend (period, who, a, b, tag) SELECT ?1, ?2, ?3, ?4, ?5 WHERE ${open}
        ON CONFLICT (period, who) DO UPDATE SET a = a + excluded.a, b = b + excluded.b, tag = excluded.tag
        WHERE a + excluded.a <= ?6 AND b + excluded.b <= ?7 AND ${open} RETURNING a`).bind(day, who, a, b, tag, B.dayA, B.dayB),
    env.DB.prepare(`INSERT INTO spend (period, who, a, b, tag, peak)
          SELECT ?1, ?2, ?3, ?4, ?5, coalesce((SELECT bytes_used FROM users WHERE id = ?2), 0) WHERE ${took('?6')}
            AND ${costSql('coalesce((SELECT bytes_used FROM users WHERE id = ?2), 0)', '?3', '?4', at)} <= ${cap}
        ON CONFLICT (period, who) DO UPDATE SET a = a + excluded.a, b = b + excluded.b, tag = excluded.tag,
          peak = max(peak, excluded.peak)
        WHERE ${costSql('max(peak, excluded.peak)', 'a + excluded.a', 'b + excluded.b', at)}
          <= ${cap} RETURNING peak, a, b`)
      .bind(month, who, a, b, tag, day, limits(env).perUser),
    env.DB.prepare(`INSERT INTO spend (period, who, a, b, tag) SELECT ?1, '*', ?2, ?3, ?4
          WHERE (SELECT tag FROM spend WHERE period = ?1 AND who = ?5) = ?4
        ON CONFLICT (period, who) DO UPDATE SET a = a + excluded.a, b = b + excluded.b, tag = excluded.tag
        WHERE a + excluded.a <= ?6 AND b + excluded.b <= ?7 RETURNING a + b AS n`).bind(month, a, b, tag, who, B.a, B.b),
  ]);
  const h = halt.results[0];
  if (h && (h.mode !== 'readonly' || a > 0)) return halted(h, at);
  if (!mine.results.length) return tired(at);
  if (!mon.results.length) return limited(env, at);
  if (!all.results.length) return resting(at);
  if (all.results[0].n === a + b) {  // (the month's first: rows older than last month go)
    const last = new Date(Date.UTC(at.getUTCFullYear(), at.getUTCMonth() - 1, 1)).toISOString().slice(0, 7);
    await env.DB.prepare('DELETE FROM spend WHERE period < ?').bind(last).run();
  }
  return null;
}

/**
 * The cron (wrangler.toml [triggers], every 5 minutes): reads the month's counts and the space kept, apart from the
 * request paths, and stops the whole cloud at 90% (WATCH) of any budget, of the space, or of ACCOUNT_USD (the month's
 * R2 bill with the most it has held all month, limits.js bill): reads -> resting (no R2 call at all) until the 1st;
 * writes, space or cost -> readonly (nothing new goes up for anyone; what's there still plays). Under 90% again (a new
 * month, files removed), it opens by itself; a stop by hand (./deploy.sh stop) stays until ./deploy.sh start.
 * Then it lets go of a deleted account's files still in R2 (orphans; deletes are free), a few thousand a run.
 */
export async function watch(env, at = new Date()) {
  const B = budget(env), L = limits(env), month = at.toISOString().slice(0, 7);
  const [kept, h] = await env.DB.batch([
    env.DB.prepare(`SELECT (SELECT coalesce(sum(bytes_used), 0) FROM users)
        + (SELECT coalesce(sum(size), 0) FROM orphans) AS n`),
    env.DB.prepare('SELECT mode, why FROM halt WHERE id = 1'),
  ]);
  const n = kept.results[0].n, was = h.results[0];
  // (the month's peak kept on every account's row, as R2 bills the most held each day)
  const m = await env.DB.prepare(`INSERT INTO spend (period, who, peak) VALUES (?1, '*', ?2)
      ON CONFLICT (period, who) DO UPDATE SET peak = max(peak, excluded.peak) RETURNING a, b, peak`).bind(month, n).first();
  const {a, b, peak} = m, usd = bill({peak, a, b}, at);
  const [mode, why] = b >= WATCH * B.b ? ['resting', 'reads'] : a >= WATCH * B.a ? ['readonly', 'writes']
    : n >= WATCH * L.total ? ['readonly', 'space'] : usd >= WATCH * L.usd ? ['readonly', 'cost'] : [null, ''];
  const state = {mode: was?.mode === 'stopped' ? 'stopped' : mode, a, b, bytes: n, peak, usd: Math.round(usd * 100) / 100};
  if (was?.mode !== 'stopped' && (was?.mode !== mode || (mode && was.why !== why))) {
    if (mode) {
      await env.DB.prepare(`INSERT INTO halt (id, mode, why, at) VALUES (1, ?1, ?2, ?3)
          ON CONFLICT (id) DO UPDATE SET mode = ?1, why = ?2, at = ?3`).bind(mode, why, Math.floor(at / 1000)).run();
      console.error(`PROBLEM The Crate's cloud is now ${mode} (${why} past ${WATCH * 100}%):`, JSON.stringify(state));
    } else {
      await env.DB.prepare("DELETE FROM halt WHERE id = 1 AND mode <> 'stopped'").run();
      console.log('The Crate\'s cloud is open again:', JSON.stringify(state));
    }
  }
  const {results} = await env.DB.prepare('SELECT key FROM orphans LIMIT 5000').all();
  for (let i = 0; i < results.length; i += 1000) {
    const keys = results.slice(i, i + 1000).map(r => r.key);
    await env.BUCKET.delete(keys);
    await env.DB.prepare('DELETE FROM orphans WHERE key IN (SELECT value FROM json_each(?))').bind(JSON.stringify(keys)).run();
  }
  return {...state, orphans: results.length};
}

/**
 * The bucket, counted for one account: get (Class B), put and list (Class A), delete (free at R2: never counted or
 * refused, so space can always be given back). Past the budget each throws Refused before any R2 call.
 * No multipart: one put takes a whole file (a Worker's request body tops out at 100 MB, under R2's 5 GB put).
 */
export function r2(env, who) {
  const counted = (a, b, call) => async (...args) => {
    const no = await spend(env, who, a, b);
    if (no) throw new Refused(no);
    return call(...args);
  };
  return {
    get: counted(0, 1, (key, opts) => env.BUCKET.get(key, opts)),
    put: counted(1, 0, (key, value, opts) => env.BUCKET.put(key, value, opts)),
    list: counted(1, 0, opts => env.BUCKET.list(opts)),
    delete: keys => env.BUCKET.delete(keys),
  };
}
