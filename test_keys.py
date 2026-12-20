"""rekordbox's keyboard shortcuts in the Cue Editor (keys.js, cueeditor.js's keys) and the Shortcuts page, run in node."""
import json, os, re, shutil, subprocess, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
NODE = shutil.which("node")
KEYS = open(os.path.join(HERE, "keys.js"), encoding="utf-8").read()
JS = open(os.path.join(HERE, "cueeditor.js"), encoding="utf-8").read()
PAGE = open(os.path.join(HERE, "dj.html"), encoding="utf-8").read()
APP = open(os.path.join(HERE, "app.py"), encoding="utf-8").read()


def run(code, platform="MacIntel"):
    pre = "globalThis.navigator = { platform: %s }; globalThis.window = globalThis;\n" % json.dumps(platform)
    r = subprocess.run([NODE, "-e", pre + KEYS + "\n" + code], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-800:]
    return json.loads(r.stdout)


def slice_(start, end):
    i = JS.index(start)
    return JS[i:JS.index(end, i)]


@unittest.skipUnless(NODE, "needs node")
class Keys(unittest.TestCase):
    def test_no_key_does_two_things(self):
        for platform in ("MacIntel", "Win32"):
            out = run("""
const K = window.crateKeys, seen = new Map(), twice = [];
K.P1.forEach(r => { if (!r.a) return; [].concat(r.k).forEach((k, d) => k.split('|').forEach(one => {
  if (K.kept(one)) return; const id = K.id(K.parse(one)), was = seen.get(id);
  if (was) twice.push([one, was, r.f]); seen.set(id, r.f); })); });
const bad = K.P1.flatMap(r => [].concat(r.k).flatMap(k => k.split('|'))).filter(k => !K.parse(k).code);
console.log(JSON.stringify([twice, bad, seen.size]));
""", platform)
            self.assertEqual(out[0], [], platform)
            self.assertEqual(out[1], [], platform)
            self.assertGreater(out[2], 60)

    def test_every_working_key_has_its_action(self):
        acts = run("console.log(JSON.stringify([...new Set(window.crateKeys.P1.filter(r => r.a).map(r => r.a.split(':')[0]))]))")
        block = slice_("  const ACT = {", "\n  };\n")
        have = set(re.findall(r"(?:^    |, )(\w+): ", block, re.M))
        self.assertEqual(sorted(set(acts) - have), [])
        self.assertGreaterEqual(len(acts), 30)

    def test_michaels_keys(self):
        """⇧→ loads deck 2, Z plays deck 1, A is deck 1's cue, Q its beat sync, H and Y deck 2's cue and sync."""
        body = slice_("  const RB = window.crateKeys", "  const other = D =>")
        out = run("""
const decks = [{ n: 0 }, { n: 1 }]; let active = 0; const calls = [];
const ACT = new Proxy({}, { get: (t, act) => (D, arg) => calls.push([act, D.n, arg]) });
%s
const press = (code, mod = {}) => rb({ code, shiftKey: !!mod.shift, metaKey: !!mod.cmd, altKey: !!mod.alt, ctrlKey: !!mod.ctrl, preventDefault() {} });
press('ArrowRight', { shift: true }); press('ArrowLeft', { shift: true }); press('KeyZ'); press('KeyA'); press('KeyQ');
press('KeyH'); press('KeyY'); press('KeyY', { shift: true }); press('Digit1'); press('Digit6'); press('Digit4', { alt: true, shift: true });
const none = [press('KeyK', { cmd: true, shift: true }), press('KeyT', { cmd: true })];
console.log(JSON.stringify([calls, none]));
""" % body)
        self.assertEqual(out[0], [["load", 1, None], ["load", 0, None], ["play", 0, None], ["cue", 0, None], ["sync", 0, None],
                                  ["cue", 1, None], ["sync", 1, None], ["master", 1, None], ["hot", 0, 0], ["hot", 1, 0], ["gshift", 0, 1]])
        self.assertEqual(out[1], [False, False])  # not rekordbox's; ⌘T the browser keeps

    def test_typing_in_a_box_swallows_every_key(self):
        body = slice_("  function keys(e) {", "\n  }\n") + "\n  }\n"
        out = run("""
const calls = [], tab = 'cues', active = 0;
const decks = [{ sel: 2, pads: [1, 1, 1] }];
const toggle = () => calls.push('toggle'), jump = () => calls.push('jump'), del = () => calls.push('del'),
      undo = () => calls.push('undo'), drawPads = () => calls.push('draw'), openKeys = () => calls.push('keys'),
      rb = e => { calls.push('rb:' + e.code); return true; };
%s
const box = (tagName, type) => ({ tagName, type, closest(q) { return q.includes('input') ? this : null; } });
const page = { closest() { return null; } };
const press = (target, code, key, mod = {}) => keys({ target, code, key, ...mod, preventDefault() {} });
for (const t of [box('INPUT', 'text'), box('INPUT', 'search'), box('TEXTAREA'), box('DIV')]) {
  press(t, 'KeyZ', 'z'); press(t, 'KeyA', 'a'); press(t, 'KeyQ', 'q'); press(t, 'Digit1', '1');
  press(t, 'ArrowRight', 'ArrowRight', { shiftKey: true }); press(t, 'Slash', '?', { shiftKey: true });
}
const typed = calls.length;
press(page, 'KeyZ', 'z'); press(page, 'Space', ' ');
console.log(JSON.stringify([typed, calls]));
""" % body)
        self.assertEqual(out, [0, ["rb:KeyZ", "toggle"]])

    def test_the_shortcuts_page(self):
        self.assertIn('<script src="/keys.js"></script>\n<script src="/cueeditor.js"></script>', PAGE)
        self.assertIn('"/keys.js"', APP)
        self.assertIn('self.page() == "/keys"', APP)
        html = open(os.path.join(HERE, "keys.html"), encoding="utf-8").read()
        self.assertIn('<script src="/keys.js"></script>', html)
        self.assertIn("Practise", html)
        css = re.sub(r"<script>[\s\S]*</script>", "", html)
        self.assertEqual(re.findall(r"(?<![\d.])(?!1px|2px|999px)\d+px", css), [])  # sized in rem, so browser zoom scales it
        self.assertIn("textContent: 'Shortcuts'", JS)


if __name__ == "__main__":
    unittest.main()
