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


if __name__ == "__main__":
    unittest.main()
