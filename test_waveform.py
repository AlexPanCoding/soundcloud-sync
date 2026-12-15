"""The Cue Editor's waveform as rekordbox's 3Band: each band's level from the song (waveform.bands), and the page's
drawing and movement (cueeditor.js), run in node on made-up data."""
import array, base64, json, math, os, shutil, subprocess, tempfile, unittest, wave

import waveform

HERE = os.path.dirname(os.path.abspath(__file__))
NODE = shutil.which("node")
AFCONVERT = shutil.which("afconvert")


def tone(path, hz, secs=2, rate=44100):
    """A plain sine at hz, as a 16-bit mono WAV."""
    a = array.array("h", (int(16000 * math.sin(2 * math.pi * hz * i / rate)) for i in range(rate * secs)))
    with wave.open(path, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(a.tobytes())


@unittest.skipUnless(AFCONVERT, "needs macOS afconvert")
class Bands(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def middle(self, hz):
        p = os.path.join(self.dir, "%d.wav" % hz)
        tone(p, hz)
        got = waveform.bands(p)
        raw = base64.b64decode(got["bands"])
        m = len(raw) // 8 * 4  # a slice in the middle, away from the ends
        return got, [raw[m + k] for k in range(4)]  # low, mid, high, peak

    def test_a_bass_note_is_all_low(self):
        _, (low, mid, high, peak) = self.middle(60)
        self.assertGreater(low, 150)
        self.assertLess(max(mid, high), 20)

    def test_a_voice_note_is_all_mid(self):
        _, (low, mid, high, peak) = self.middle(1000)
        self.assertGreater(mid, 150)
        self.assertLess(low, 10)
        self.assertLess(high, 30)

    def test_a_hi_hat_note_is_all_high(self):
        _, (low, mid, high, peak) = self.middle(6000)
        self.assertGreater(high, 150)
        self.assertLess(max(low, mid), 10)

    def test_150_slices_a_second_4_bytes_each(self):
        got, _ = self.middle(500)
        self.assertEqual(got["rate"], 150)
        self.assertAlmostEqual(got["secs"], 2, delta=0.05)
        self.assertEqual(len(base64.b64decode(got["bands"])), 4 * got["n"])
        self.assertAlmostEqual(got["n"], 300, delta=3)

    def test_kept_once_under_its_own_name(self):
        p = os.path.join(self.dir, "a.wav")
        tone(p, 120)
        first = waveform.get(self.dir, p, True)
        kept = os.path.join(self.dir, waveform.KEEP, waveform.name(p, True))
        self.assertTrue(kept.endswith("-bands.json") and os.path.exists(kept))
        self.assertNotEqual(waveform.name(p, True), waveform.name(p))  # the player's own waveform stays apart
        with open(kept, "w") as f:  # the kept one is read back, not made again
            json.dump(dict(first, n=1), f)
        self.assertEqual(waveform.get(self.dir, p, True)["n"], 1)


def page(start, end, code):
    """Run code in node after cueeditor.js's part from start up to end."""
    js = open(os.path.join(HERE, "cueeditor.js"), encoding="utf-8").read()
    r = subprocess.run([NODE, "-e", js[js.index(start):js.index(end)] + "\n" + code], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-400:]
    return json.loads(r.stdout)


def wave_of(rows, rate=150):
    """A /wave?fine=1 answer from [low, mid, high, peak] rows (0-255)."""
    return {"secs": len(rows) / rate, "rate": rate, "n": len(rows),
            "bands": base64.b64encode(bytes(v for r in rows for v in r)).decode()}


BANDS = ("  const BANDS", "  function size(cv)")


@unittest.skipUnless(NODE, "needs node")
class Drawing(unittest.TestCase):
    def test_zoomed_out_views_keep_each_slices_loudest(self):
        rows = [[0, 0, 0, 0]] * 1000
        rows[500] = [255, 0, 0, 255]  # one kick
        got = page(*BANDS, "const W = bandWave(%s); console.log(JSON.stringify(W.lv.map(l => [l.low.length, Math.max(...l.low)])));"
                   % json.dumps(wave_of(rows)))
        self.assertEqual(got[0], [1000, 1])
        self.assertTrue(all(peak == 1 for _, peak in got))  # never averaged away
        self.assertLessEqual(got[-1][0], 64)

    def test_bass_is_drawn_tallest_then_mids_then_highs(self):
        rows = [[200, 200, 200, 255]] * 600  # every band as loud
        got = page(*BANDS, "const W = bandWave(%s); console.log(JSON.stringify([W.gain.low, W.gain.mid, W.gain.high]));"
                   % json.dumps(wave_of(rows)))
        self.assertGreater(got[0], got[1])
        self.assertGreater(got[1], got[2])

    def test_a_song_with_no_bass_shows_none(self):
        rows = [[3, 200, 120, 255]] * 600
        got = page(*BANDS, "const W = bandWave(%s); console.log(JSON.stringify(W.gain.low * (3 / 255) ** 2));"
                   % json.dumps(wave_of(rows)))
        self.assertLess(got, 0.01)

    def test_one_filled_shape_a_band_with_slices_at_least_a_pixel(self):
        rows = [[120, 80, 40, 200]] * 1500  # 10 s
        code = """const W = bandWave(%s); const calls = []; let pts = 0;
const x = { set fillStyle(c) { calls.push(c); }, beginPath() {}, moveTo() {}, lineTo() { pts++; }, closePath() {}, fill() {} };
drawBands(x, W, 0, 10, 0, 20, 50, 40);  // 10 s on 200 px: a slice of 1/150 s would be 0.13 px
console.log(JSON.stringify([calls, pts]));""" % json.dumps(wave_of(rows))
        colors, pts = page(*BANDS, code)
        self.assertEqual(len(colors), 3)
        self.assertLessEqual(pts, 3 * 2 * 210)  # about one point a pixel, each way, per band (not 1500)


MOVE = ("  // Moving through the song by hand", "  // On the close-up: drag a cue's flag")
STUBS = """let looped = 0; const loop = () => { looped++; }, drawTrans = () => {}, length = D => 300;
const at = D => D.scrub != null ? D.scrub : D.audio.currentTime;
"""


@unittest.skipUnless(NODE, "needs node")
class Moving(unittest.TestCase):
    def test_let_go_moving_it_glides_slows_and_stops(self):
        code = STUBS + """const played = [];
const D = { audio: { currentTime: 10, paused: false, pause() { this.paused = true; }, play() { this.paused = false; played.push(this.currentTime); return Promise.resolve(); } } };
hold(D); scrubTo(D, 12);
D.glide = { v: 4, pps: 50, ms: 0 };  // let go at 4 s of song a second
const speeds = []; let ms = 0, last = D.scrub;
while (glide(D, ms += 16)) { speeds.push(D.scrub - last); last = D.scrub; }
console.log(JSON.stringify({ moved: D.audio.currentTime - 12, playing: !D.audio.paused, played, scrub: D.scrub, speeds: [speeds[1], speeds[speeds.length - 1]], frames: speeds.length }));"""
        got = page(*MOVE, code)
        self.assertAlmostEqual(got["moved"], 4 * 0.32, delta=0.15)  # about speed × FRICTION
        self.assertGreater(got["speeds"][0], got["speeds"][1])  # slowing down
        self.assertIsNone(got["scrub"])
        self.assertTrue(got["playing"])  # it was playing, so it plays on from where it stopped
        self.assertEqual(len(got["played"]), 1)
        self.assertLess(got["frames"], 120)  # stops within 2 s

    def test_paused_stays_paused_and_never_past_the_end(self):
        code = STUBS + """const D = { audio: { currentTime: 299, paused: true, pause() {}, play() { throw 'no'; } } };
hold(D); D.glide = { v: 30, pps: 50, ms: 0 }; let ms = 0; while (glide(D, ms += 16)) {}
console.log(JSON.stringify([D.audio.currentTime, D.audio.paused]));"""
        self.assertEqual(page(*MOVE, code), [300, True])

    def test_playing_the_drawn_time_runs_smoothly_between_the_players_steps(self):
        """The player's clock moves in steps; the drawn time moves on every frame and stays close to it."""
        code = """const now = D => D.audio.currentTime;
%s
const D = { audio: { currentTime: 0, paused: false, playbackRate: 1 } }; const drawn = [];
for (let f = 0; f < 120; f++) { const ms = f * 1000 / 60; D.audio.currentTime = Math.floor(ms / 100) * 0.1; advance(D, ms); drawn.push(at(D)); }
const steps = drawn.slice(1).map((t, i) => t - drawn[i]);
console.log(JSON.stringify([Math.min(...steps), Math.max(...steps), drawn[119]]));"""
        js = open(os.path.join(HERE, "cueeditor.js"), encoding="utf-8").read()
        part = js[js.index("  function at(D)"):js.index("  function drawClose")]
        r = subprocess.run([NODE, "-e", code % part], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr[-400:])
        low, high, end = json.loads(r.stdout)
        self.assertGreater(low, 0)  # never stands still or goes back
        self.assertLess(high, 0.05)  # never jumps a 0.1 s step at once
        self.assertAlmostEqual(end, 119 / 60, delta=0.2)


if __name__ == "__main__":
    unittest.main()
