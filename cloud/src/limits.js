// How much each account and the whole cloud may keep and do, as config (wrangler.toml [vars]); no plans, no billing.
// R2 is the one part Cloudflare can bill (the account is on Workers Free, which refuses past its limits, and D1 Free,
// which does too), and R2 has no spending cap of its own, so the ceilings live here, and a var may lower them, never
// raise them:
//   ACCOUNT_USD (10): the most the whole Cloudflare account's R2 bill can reach in a month. Every account's files
//                     together are held under the storage it buys (storageGb: 531 GB for $10) and the operations
//                     inside R2's free amounts (CEILING.a, .b), so the worst month stays under it (DEPLOY.md).
//   PER_USER_USD (5): each account's own share a month: its estimated cost (cost below), metered in D1 before every R2
//                     call; past it the account is limited until the 1st (./deploy.sh extend raises one account's).
//   MAX_GB (200):     each account's space (one friend's 128 GB USB fits).
//   TOTAL_GB:         unset: the storage ACCOUNT_USD buys; a number: less than that; "0": songs' sound stays on each
//                     Mac and iCloud, only waveforms and playlists come up (SMALL: R2 stays free, $0).
// Sizes are decimal GB (1e9 bytes): Cloudflare's pages don't say which GB they bill, and this one is the smaller.
export const GB = 1e9;
// R2 Standard list prices (developers.cloudflare.com/r2/pricing, read Dec 2026): $0.0185 a GB-month for plans bought
// from Jan 1 2027 ($0.015 before: the higher one, to be safe), $4.50 a million Class A, $0.36 a million Class B.
export const PRICE = {gbMonth: 0.0185, a: 4.5 / 1e6, b: 0.36 / 1e6};
export const FREE = {gbMonth: 10, a: 1_000_000, b: 10_000_000};
export const CEILING = {
  usd: 10,               // the whole account's R2 bill in a month, at most (ACCOUNT_USD)
  a: 800_000,            // Class A (put, list) a month, every account together (free: 1,000,000)
  b: 8_000_000,          // Class B (get, head) a month, every account together (free: 10,000,000)
  dayA: 6_000,           // one account in one day (an upload: one; a song's first sync is three)
  dayB: 15_000,          // (a play, a cover: one)
  allA: 8_000,           // every account together in one day: x 31 = 248,000, and D1's rows (below)
  allB: 20_000,          // (x 31 = 620,000)
};
// The other two parts are free plans that refuse past their daily limits (never bill); the day's R2 budget is held
// well inside them, so one busy day never uses them up for everyone (limits.test.mjs checks the sums):
// D1 Free: 100,000 rows written and 5,000,000 read a day; Workers Free: 100,000 requests a day
// (developers.cloudflare.com/d1/platform/pricing, /workers/platform/limits, read Dec 2026).
export const D1_FREE = {writes: 100_000, reads: 5_000_000};
export const WORKERS_FREE = {requests: 100_000};
// rows D1 writes for one counted call, the most (spend.test.mjs measures them): an upload (its space, its row, the
// count, the row marked there) and a read (the count); requests: a play is two (/play, then its /media address)
export const WRITES = {upload: 6, read: 1};
export const REQUESTS = {upload: 1, read: 2};
// songs off: waveforms (about 20 KB a song) and playlists only, well inside the free 10 GB-month, 1M and 10M
export const SMALL = {gb: 5, account: 1, a: 300_000, b: 3_000_000};

const num = (v, d) => { const x = Number(v); return v != null && v !== '' && Number.isFinite(x) && x > 0 ? x : d; };
const under = (v, cap) => { const x = Number(v); return v != null && v !== '' && Number.isFinite(x) && x >= 0 ? Math.min(x, cap) : cap; };

/**
 * The most decimal GB every account's files may hold together for an R2 storage bill of `usd` at most. R2 bills the
 * daily peak averaged over 30 days, so a 31-day month held full is 31/30 of it; less the free 10 GB-month, rounded up
 * to a whole GB-month. MARGIN_GB is kept free under that for files R2 holds that D1 doesn't count (the watch's audit
 * stops uploads past spend.js AUDIT_MAX, well under it). $10: 531 GB (550 x 30/31 = 532.26, less 0.5 = 531.76; even
 * with AUDIT_MAX more: 531.2 x 31/30 = 548.9, billed as 549, less 10 = 539 x $0.0185 = $9.97; spend.test.mjs checks).
 */
export const MARGIN_GB = 0.5;
export const storageGb = usd =>
  Math.max(0, Math.floor((Math.floor(usd / PRICE.gbMonth) + FREE.gbMonth) * 30 / 31 - MARGIN_GB));

/** Days in `at`'s month (UTC). */
export const monthDays = at => new Date(Date.UTC(at.getUTCFullYear(), at.getUTCMonth() + 1, 0)).getUTCDate();

/**
 * One account's estimated R2 cost this month, in dollars, at list price with no free amount (its share, on the safe
 * side): the most bytes it held this month, as if held every day of it, and its operations. costSql: the same in SQL.
 */
export const cost = ({peak = 0, a = 0, b = 0}, at = new Date()) =>
  peak / GB * monthDays(at) / 30 * PRICE.gbMonth + a * PRICE.a + b * PRICE.b;
export const costSql = (peak, a, b, at) =>
  `((${peak}) / ${GB}.0 * ${monthDays(at)} / 30.0 * ${PRICE.gbMonth} + (${a}) * ${PRICE.a} + (${b}) * ${PRICE.b})`;

/** The whole Cloudflare account's R2 bill for a month whose stored bytes peaked at `peak`, with `a` and `b` operations. */
export const bill = ({peak = 0, a = 0, b = 0}, at = new Date()) =>
  Math.max(0, Math.ceil(peak / GB * monthDays(at) / 30 - 1e-9) - FREE.gbMonth) * PRICE.gbMonth
  + Math.max(0, Math.ceil((a - FREE.a) / 1e6)) * 4.5 + Math.max(0, Math.ceil((b - FREE.b) / 1e6)) * 0.36;

/**
 * `audio`: songs' sound kept in the cloud. `bytes`: one account's space; `total`: every account's together.
 * `usd`: the whole account's month (ACCOUNT_USD); `perUser`: each account's month (PER_USER_USD).
 */
export function limits(env) {
  const usd = under(env.ACCOUNT_USD, CEILING.usd), audio = String(env.TOTAL_GB ?? '').trim() !== '0';
  const gb = audio ? Math.min(num(env.TOTAL_GB, Infinity), storageGb(usd)) : SMALL.gb, total = Math.floor(gb * GB);
  const each = Math.floor((audio ? num(env.MAX_GB, 200) : Math.min(num(env.MAX_GB, SMALL.account), SMALL.account)) * GB);
  return {audio, bytes: Math.min(each, total), songs: Math.floor(num(env.MAX_SONGS, 20000)), total, usd,
    perUser: Math.min(num(env.PER_USER_USD, 5), usd)};
}

/** R2 operations allowed: a month and a day for every account together (a, b; allA, allB), a day for each account. */
export function budget(env) {
  const off = !limits(env).audio, a = off ? SMALL.a : CEILING.a, b = off ? SMALL.b : CEILING.b;
  return {a: Math.floor(under(env.OPS_A_MONTH, a)), b: Math.floor(under(env.OPS_B_MONTH, b)),
    dayA: Math.floor(under(env.OPS_A_DAY, CEILING.dayA)), dayB: Math.floor(under(env.OPS_B_DAY, CEILING.dayB)),
    allA: Math.floor(under(env.OPS_A_ALL_DAY, CEILING.allA)), allB: Math.floor(under(env.OPS_B_ALL_DAY, CEILING.allB))};
}

/** The cron's watch (spend.js) stops the cloud at this share of any budget, the space or ACCOUNT_USD. */
export const WATCH = 0.9;
/** An account is warned at this share of its own month's limit. */
export const WARN = 0.8;
