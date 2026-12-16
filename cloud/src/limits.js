// How much each account may keep, as config (wrangler.toml [vars]); no plans, no billing. Defaults are generous for
// a few friends and still keep the whole bill small: TOTAL_GB is a ceiling over every account together.
const GB = 1024 ** 3;
const num = (v, d) => { const x = Number(v); return v != null && v !== '' && Number.isFinite(x) && x > 0 ? x : d; };

export function limits(env) {
  return {bytes: Math.floor(num(env.MAX_GB, 25) * GB), songs: Math.floor(num(env.MAX_SONGS, 20000)),
    total: Math.floor(num(env.TOTAL_GB, 100) * GB)};
}
