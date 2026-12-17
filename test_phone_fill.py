"""The phone page saves songs for offline by itself (m.html fill()): never the phone full (a share of the browser's
quota, 1 GB of it always left, 300 MB at most when the browser won't say), never a song open or with edits not yet
sent made to go (read again before each one goes), an iPhone asked once, one pack and one sound get a song."""
import json, os, shutil, subprocess, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
NODE = shutil.which("node")
MB, GB = 1048576, 1024 ** 3

STUBS = r"""
let SIZE = 40 * 1048576, est = null, hooks = {}, gets = {pack: 0, aac: 0};
let store = {kv: {}, packs: {}, edits: []}, cache = new Map(), els = {};
const clone = v => v === undefined ? v : JSON.parse(JSON.stringify(v));
const kv = async (k, d) => k in store.kv ? clone(store.kv[k]) : d;
const put = async (s, v, k) => { if (s === 'kv') store.kv[k] = clone(v); else store.packs[v.f] = v; };
const get = async (s, k) => store.packs[k];
const all = async s => store.edits.slice();
const caches = {open: async () => ({put: async (u, r) => { cache.set(u, r); }, delete: async u => cache.delete(u)})};
const AUDIO = 'crate-audio', enc = encodeURIComponent, aacUrl = f => '/m/aac?f=' + enc(f), PACK_WAIT = 1;
const api = async p => { gets.pack++; const f = decodeURIComponent(p.split('f=')[1]); if (hooks.pack) hooks.pack(f); return {f, wave: [1]}; };
const savePack = async p => { store.packs[p.f] = p; };
const fetch = async u => { gets.aac++; return new Response(new Uint8Array(sizes.get(decodeURIComponent(u.split('f=')[1])) || SIZE)); };
const navigator = {connection: {type: 'wifi'}, storage: {estimate: async () => { if (!est) throw new Error('no'); return est(); }}};
let renders = 0;
const document = {hidden: false, body: {classList: {contains: () => false}}}, render = () => { renders++; };
const $ = id => (els[id] = els[id] || {});
const full = e => e && e.name === 'QuotaExceededError', online = () => {}, persist = () => {};
let songs = [], lists = null, taken = {}, cur = null, isOn = true, keeping = false;
const used = () => Object.values(taken).reduce((a, b) => a + b, 0);
function reset(names, kept) {
  store = {kv: {}, packs: {}, edits: []}; cache = new Map(); hooks = {}; gets = {pack: 0, aac: 0};  // (els kept: the page's buttons)
  songs = names.map(f => ({f})); taken = {}; cur = null; navigator.connection = {type: 'wifi'}; navigator.standalone = true;
  sizes.clear();
  for (const f of kept || []) { taken[f] = SIZE; cache.set(aacUrl(f), 1); }
  store.kv.taken = clone(taken);
}
"""

SCENARIOS = r"""
(async () => {
  const out = {}, MB = 1048576, GB = 1024 ** 3;
  out.budget = [budget({usage: 0, quota: 10 * GB}), budget({usage: 0, quota: 1.5 * GB}), budget({usage: 0, quota: 0.8 * GB}),
                budget(null, 10 * MB)];
  // the 1 GB floor: room for one song only, then it stops (nothing ranked lower to make way)
  reset(['a', 'b', 'c']); est = () => ({usage: 0.45 * GB + used(), quota: 1.5 * GB});
  await fill(); out.floor = {kept: Object.keys(taken), why: fillWhy, gets: clone(gets)};
  // the browser won't say: 300 MB at most
  reset('abcdefghij'.split('')); est = null;
  await fill(); out.blind = {kept: Object.keys(taken).length, bytes: used(), why: fillWhy, gets: clone(gets)};
  // the library's sizes plan the saving (not a guess): 200 + 40 + 50 MB fit 300 MB, each fetched once
  reset(['a', 'b', 'c']); est = null; sizes.set('a', 200 * MB); sizes.set('b', 40 * MB); sizes.set('c', 50 * MB);
  await fill(); out.sized = {kept: Object.keys(taken).sort(), bytes: used(), gets: clone(gets)};
  reset(['a', 'b', 'c']); est = null; sizes.set('a', 200 * MB); sizes.set('b', 40 * MB); sizes.set('c', 70 * MB);
  await fill(); out.sizedFull = {kept: Object.keys(taken).sort(), why: fillWhy, gets: clone(gets)};
  // made to go: c and d (ranked last) could make way for b, until d is opened and c edited mid-way
  for (const change of [false, true]) {
    reset(['a', 'b', 'c', 'd'], ['c', 'd']); store.kv.played = {a: 1};
    est = () => ({usage: used(), quota: GB + 125 * MB});
    if (change) hooks.pack = f => { if (f === 'a') { cur = {s: {f: 'd'}}; store.edits.push({f: 'c'}); } };
    await fill(); out[change ? 'pinned' : 'free'] = {kept: Object.keys(taken).sort(), why: fillWhy, cached: [...cache.keys()].length};
  }
  // an iPhone (no Wi-Fi to tell): asked once, nothing saved until Save
  reset(['a', 'b']); navigator.connection = undefined; est = () => ({usage: used(), quota: 50 * GB});
  await fill(); await storeLine();
  out.ask = {kept: Object.keys(taken).length, text: els['#store'].textContent, later: els['#later'].hidden, btn: els['#take'].textContent};
  await els['#take'].onclick();
  for (let i = 0; i < 500 && (filling || Object.keys(taken).length < 2); i++) await new Promise(r => setTimeout(r, 1));
  await storeLine();
  out.saved = {kept: Object.keys(taken).length, text: els['#store'].textContent, btn: els['#take'].textContent, later: els['#later'].hidden};
  reset(['a', 'b']); navigator.connection = undefined;
  await els['#later'].onclick(); await fill(); await storeLine();
  out.notNow = {kept: Object.keys(taken).length, asked: store.kv.fill, btn: els['#take'].textContent, later: els['#later'].hidden};
  reset(['a']); navigator.standalone = false; await put('kv', true, 'fill'); await storeLine();
  out.safari = els['#store'].textContent;  // (in Safari, not on the Home Screen: iOS may clear it after 7 days)
  // a browser that says only how fast (no type): it can't tell cellular, so it asks too
  reset(['a']); navigator.connection = {effectiveType: '4g', saveData: false}; est = () => ({usage: used(), quota: 50 * GB});
  await fill(); out.speedOnly = {kept: Object.keys(taken).length, on: await fillOn()};
  // out of room for a cue edit: Make room lets the last-ranked saved song go (never one open or edited)
  reset(['a', 'b', 'c'], ['a', 'b', 'c']); store.edits.push({f: 'c'}); renders = 0;
  out.room = {made: await makeRoom(1), kept: Object.keys(taken).sort(), renders};
  // songs gone from the library: a few let their saved sound go; most of them at once (a list come back short): none
  const ten = 'abcdefghij'.split(''); est = () => ({usage: used(), quota: 50 * GB});
  reset(ten.slice(0, 8), ten); await fill(); out.goneFew = {kept: Object.keys(taken).sort(), cached: cache.size};
  reset([], ten); songs = [{f: 'zz'}]; await fill(); out.goneAll = {kept: Object.keys(taken).filter(f => f !== 'zz').sort(), cached: [...cache.keys()].filter(u => !u.endsWith('zz')).length};
  reset(ten.slice(0, 7), ten); await fill(); out.goneThree = Object.keys(taken).filter(f => ten.includes(f)).length;
  const many = [...Array(60)].map((_, i) => 's' + i);
  reset(many.slice(0, 49), many); await fill(); out.goneEleven = Object.keys(taken).length;
  reset(many.slice(0, 50), many); await fill(); out.goneTen = Object.keys(taken).length;
  // saving shows on the list (its marks, "On this phone") as soon as it's done
  reset(['a', 'b']); est = null; renders = 0; await fill(); out.shown = renders;
  console.log(JSON.stringify(out));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
"""


@unittest.skipUnless(NODE, "needs node")
class PhoneFill(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(os.path.join(HERE, "m.html"), encoding="utf-8") as f:
            html = f.read()
        i = html.index("// ---- songs on this phone, saved by themselves")
        block = html[i:html.index("// ---- one song", i)]
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "fill.js")
            with open(path, "w") as f:
                f.write(STUBS + block + SCENARIOS)
            r = subprocess.run([NODE, path], capture_output=True, text=True, timeout=60)
        if r.returncode:
            raise AssertionError(r.stderr[-1500:])
        cls.out = json.loads(r.stdout.strip().splitlines()[-1])

    def test_the_budget_is_a_share_of_the_quota_with_1_gb_always_left(self):
        a, b, c, blind = self.out["budget"]
        self.assertEqual(a["cap"], 5 * GB)           # half of what the browser gives
        self.assertEqual(b["cap"], 0.5 * GB)         # 1 GB of it always left
        self.assertEqual(c["cap"], 0)                # under 1 GB: nothing saved
        self.assertEqual(blind, {"used": 10 * MB, "cap": 300 * MB})  # (the browser won't say)

    def test_it_stops_at_the_floor(self):
        self.assertEqual(self.out["floor"]["kept"], ["a"])
        self.assertEqual(self.out["floor"]["why"], "full")

    def test_without_an_estimate_300_mb_at_most(self):
        b = self.out["blind"]
        self.assertEqual(b["kept"], 7)
        self.assertLessEqual(b["bytes"], 300 * MB)
        self.assertEqual(b["gets"], {"pack": 7, "aac": 7})  # one pack and one sound a song, none for songs not saved

    def test_the_librarys_sizes_plan_it_with_one_get_a_song(self):
        self.assertEqual(self.out["sized"]["kept"], ["a", "b", "c"])
        self.assertEqual(self.out["sized"]["bytes"], 290 * MB)
        self.assertEqual(self.out["sized"]["gets"], {"pack": 3, "aac": 3})
        self.assertEqual(self.out["sizedFull"]["kept"], ["a", "b"])  # c (70 MB) would pass 300 MB: never fetched
        self.assertEqual(self.out["sizedFull"]["gets"], {"pack": 2, "aac": 2})
        self.assertEqual(self.out["sizedFull"]["why"], "full")

    def test_in_safari_it_says_add_to_home_screen(self):
        self.assertEqual(self.out["safari"], "Add to Home Screen to keep songs offline.")

    def test_a_song_open_or_edited_mid_way_never_goes(self):
        self.assertEqual(self.out["free"]["kept"], ["a", "b", "c"])  # d (ranked last) made way for b
        self.assertEqual(self.out["pinned"]["kept"], ["a", "c", "d"])  # d opened, c edited: neither went, b waits
        self.assertEqual(self.out["pinned"]["why"], "full")
        self.assertEqual(self.out["pinned"]["cached"], 3)

    def test_a_browser_that_says_only_how_fast_asks_first(self):
        self.assertEqual(self.out["speedOnly"], {"kept": 0, "on": None})

    def test_make_room_lets_a_song_go(self):
        self.assertEqual(self.out["room"], {"made": True, "kept": ["a", "c"], "renders": 1})

    def test_the_list_shows_what_was_saved(self):
        self.assertEqual(self.out["shown"], 1)

    def test_songs_gone_from_the_library_never_empty_the_phone_in_one_go(self):
        self.assertEqual(self.out["goneFew"]["kept"], list("abcdefgh"))  # 2 of 10 gone: their sound goes
        self.assertEqual(self.out["goneFew"]["cached"], 8)
        self.assertEqual(self.out["goneAll"], {"kept": list("abcdefghij"), "cached": 10})  # the list came back short: none
        self.assertEqual(self.out["goneThree"], 10)  # 3 of 10 (over a fifth): none
        self.assertEqual(self.out["goneEleven"], 60)  # 11 at once (over 10): none
        self.assertEqual(self.out["goneTen"], 50)  # 10 of 60: they go

    def test_not_now_is_kept_as_said(self):  # (the page's own store: a kept false stays false)
        with open(os.path.join(HERE, "m.html"), encoding="utf-8") as f:
            line = next(ln for ln in f if ln.startswith("const kv = "))
        js = ("const store = {fill: false, skew: 0};\nconst get = async (s, k) => store[k];\n" + line +
              "(async () => console.log(JSON.stringify([await kv('fill', null), await kv('skew', 5), await kv('none', 7)])))();")
        r = subprocess.run([NODE, "-e", js], capture_output=True, text=True, timeout=30)
        self.assertEqual(json.loads(r.stdout), [False, 0, 7], r.stderr)

    def test_an_iphone_is_asked_once(self):
        ask = self.out["ask"]
        self.assertEqual(ask["kept"], 0)
        self.assertRegex(ask["text"], r"^Save your songs to this phone\? About [\d.]+ GB\.$")
        self.assertFalse(ask["later"])
        self.assertEqual(ask["btn"], "Save")
        saved = self.out["saved"]
        self.assertEqual(saved["kept"], 2)
        self.assertEqual(saved["text"], "2 of 2 songs on this phone")
        self.assertTrue(saved["later"])
        no = self.out["notNow"]
        self.assertEqual((no["kept"], no["asked"], no["btn"], no["later"]), (0, False, "Save", True))


if __name__ == "__main__":
    unittest.main()
