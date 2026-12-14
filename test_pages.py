"""Every page's JavaScript parses. One stray quote (Dec 14: "won't" in faq.html) blanked the whole FAQ page."""
import glob, json, os, re, shutil, subprocess, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
NODE = shutil.which("node")


@unittest.skipUnless(NODE, "needs node")
class PagesParse(unittest.TestCase):
    def check(self, name, code):
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
            f.write(code)
        try:
            r = subprocess.run([NODE, "--check", f.name], capture_output=True, text=True)
        finally:
            os.unlink(f.name)
        self.assertEqual(r.returncode, 0, name + ": " + r.stderr.strip()[-400:])

    def test_inline_scripts(self):
        for page in glob.glob(os.path.join(HERE, "*.html")):
            html = open(page, encoding="utf-8").read()
            for n, code in enumerate(re.findall(r"<script>([\s\S]*?)</script>", html)):
                self.check("%s script %d" % (os.path.basename(page), n + 1), code)

    def test_script_files(self):
        for js in glob.glob(os.path.join(HERE, "*.js")):
            self.check(os.path.basename(js), open(js, encoding="utf-8").read())



def bar_beat(times, grid):
    """The Cue Editor's own bar.beat readout (cueeditor.js barBeat) for each time, run in node."""
    js = open(os.path.join(HERE, "cueeditor.js"), encoding="utf-8").read()
    part = js[js.index("  const per = g =>"):js.index("  const clock =")]
    code = part + "\nconsole.log(JSON.stringify(%s.map(s => barBeat(s, %s))));" % (json.dumps(times), json.dumps(grid))
    r = subprocess.run([NODE, "-e", code], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-400:]
    return json.loads(r.stdout)


@unittest.skipUnless(NODE, "needs node")
class Bars(unittest.TestCase):
    def test_bar_1_is_the_first_downbeat(self):
        g = {"bpm": 128, "t0": 0.2, "b0": 1}  # a bar: 1.875 s
        self.assertEqual(bar_beat([0.2, 0.2 + 16 * 1.875, 0.2 + 32 * 1.875 + 0.47 * 3], g), ["1.1", "17.1", "33.4"])

    def test_grid_starting_late_still_counts_from_the_songs_start(self):
        g = {"bpm": 128, "t0": 0.2 + 4 * 1.875 + 0.46875, "b0": 2}  # rekordbox's first marker on bar 5, beat 2
        self.assertEqual(bar_beat([0.2, 0.2 + 16 * 1.875], g), ["1.1", "17.1"])


@unittest.skipUnless(NODE, "needs node")
class Saves(unittest.TestCase):
    def test_quick_edits_save_one_at_a_time_newest_last(self):
        """Three edits fast, the first save slow: the server gets them in order, the last with the newest pads (Codex)."""
        js = open(os.path.join(HERE, "cueeditor.js"), encoding="utf-8").read()
        part = js[js.index("  const snapshot = D =>"):js.index("  // ---- the waveforms")]
        code = """
const sent = []; let slow = true; const quant = false; const $ = () => null; function drawPads() {} function drawTools() {} function say() {}
global.fetch = (u, o) => new Promise(res => { const b = JSON.parse(o.body); sent.push(b.pads[0].n);
  const wait = slow ? 50 : 1; slow = false;
  setTimeout(() => res({ ok: true, json: async () => ({}) }), wait); });
%s
const D = { song: { file: 'a.mp3' }, ready: true, pads: [null], mem: [], undo: [], saving: 0, saved: [null], savedMem: [] };
change(D, () => { D.pads = [{ n: 'A1' }]; }); change(D, () => { D.pads = [{ n: 'A2' }]; }); change(D, () => { D.pads = [{ n: 'A3' }]; });
setTimeout(() => console.log(JSON.stringify([sent, D.saved])), 300);
""" % part
        r = subprocess.run([NODE, "-e", code], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr[-400:])
        self.assertEqual(json.loads(r.stdout), [["A1", "A3"], [{"n": "A3"}]])


    def test_a_save_waiting_its_turn_keeps_its_song_when_you_load_another(self):
        """Song A edited twice while its first save is out, then song B loaded: A's newest edit still goes, for A (Codex)."""
        js = open(os.path.join(HERE, "cueeditor.js"), encoding="utf-8").read()
        part = js[js.index("  const snapshot = D =>"):js.index("  // ---- the waveforms")]
        code = """
const sent = []; let slow = true; const quant = false; const $ = () => null; function drawPads() {} function drawTools() {} function say() {}
global.fetch = (u, o) => new Promise(res => { const b = JSON.parse(o.body); sent.push([b.file, b.base[0] && b.base[0].n, b.pads[0] && b.pads[0].n]);
  const wait = slow ? 50 : 1; slow = false;
  setTimeout(() => res({ ok: true, json: async () => ({}) }), wait); });
%s
const A = { file: 'a.mp3' }, B = { file: 'b.mp3' };
const D = { song: A, ready: true, pads: [null], mem: [], undo: [], saving: 0, saved: [null], savedMem: [] };
change(D, () => { D.pads = [{ n: 'A1' }]; }); change(D, () => { D.pads = [{ n: 'A2' }]; });
Object.assign(D, { song: B, pads: [null], saved: [null], savedMem: [] });  // load(): song B
setTimeout(() => console.log(JSON.stringify(sent)), 300);
""" % part
        r = subprocess.run([NODE, "-e", code], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr[-400:])
        self.assertEqual(json.loads(r.stdout), [["a.mp3", None, "A1"], ["a.mp3", "A1", "A2"]])


if __name__ == "__main__":
    unittest.main()
