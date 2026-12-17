// The song's own files (small AAC, cover) only through signed addresses: /media/<sha>.<ext>?u&e&s. Each address is the
// same all UTC day (it runs out at the end of the next), so the browser's cache keeps the file and a song played
// again costs no R2 read.
import {now, sign, verify, fail} from './util.js';
import {r2, Refused} from './spend.js';

const DAY = 86400, TYPES = {m4a: 'audio/mp4', jpg: 'image/jpeg'};

export async function signedUrl(env, user, sha, ext) {
  const e = (Math.floor(now() / DAY) + 2) * DAY;
  return `/media/${sha}.${ext}?u=${user}&e=${e}&s=${await sign(env.MEDIA_KEY, `media|${user}|${sha}|${ext}|${e}`)}`;
}

export async function serve(req, env) {
  const url = new URL(req.url), m = url.pathname.match(/^\/media\/([0-9a-f]{64})\.(m4a|jpg)$/);
  const u = url.searchParams.get('u') || '', e = Number(url.searchParams.get('e')), s = url.searchParams.get('s') || '';
  if (!m || !/^[0-9a-f]{32}$/.test(u) || !Number.isInteger(e) || e <= now() || e > now() + 2 * DAY ||
      !(await verify(env.MEDIA_KEY, `media|${u}|${m[1]}|${m[2]}|${e}`, s))) return fail(403, 'This link has run out.');
  const key = `u/${u}/${m[1]}`, range = parseRange(req.headers.get('Range'));
  let obj;
  try {  // (counted only after the signature holds: a stranger's request never reaches the budget)
    obj = await r2(env, u).get(key, range ? {range} : {});
  } catch (err) {
    if (err instanceof Refused) throw err;
    return new Response(null, {status: 416});
  }
  if (!obj) return fail(404, 'not found');
  const h = {'Content-Type': TYPES[m[2]], 'Accept-Ranges': 'bytes', 'Cache-Control': `private, max-age=${e - now()}, immutable`, ETag: obj.httpEtag};
  if (range && obj.range) {
    const r = obj.range, off = r.suffix != null ? Math.max(0, obj.size - r.suffix) : (r.offset ?? 0),
      len = Math.min(r.length ?? obj.size - off, obj.size - off);
    return new Response(obj.body, {status: 206, headers: {...h, 'Content-Range': `bytes ${off}-${off + len - 1}/${obj.size}`,
      'Content-Length': String(len)}});
  }
  return new Response(obj.body, {headers: {...h, 'Content-Length': String(obj.size)}});
}

/** bytes=a-b, bytes=a- or bytes=-n as R2's range; anything else (several ranges) is the whole file. */
function parseRange(h) {
  const m = /^bytes=(\d*)-(\d*)$/.exec(h || '');
  if (!m || (m[1] === '' && m[2] === '')) return null;
  if (m[1] === '') return {suffix: Number(m[2])};
  const offset = Number(m[1]);
  return m[2] === '' ? {offset} : Number(m[2]) >= offset ? {offset, length: Number(m[2]) - offset + 1} : null;
}
