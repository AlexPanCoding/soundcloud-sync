"""The chips over On your Mac (All / Maybe wrong / Off by 5 s+), run in node from index.html's own code."""
import json, os, re, shutil, subprocess, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
NODE = shutil.which("node")
PAGE = open(os.path.join(HERE, "index.html"), encoding="utf-8").read()
CODE = PAGE[PAGE.index("const offBy = "):PAGE.index("function haveRow(")]

# A tiny stand-in for the page's el() and $(): enough to build the bar and read it back.
FAKE = r"""
function node(tag, props) { const n = Object.assign({ tag, kids: [], attrs: {}, hidden: false, textContent: '' }, props || {});
  n.setAttribute = (k, v) => { n.attrs[k] = String(v); };
  n.append = (...k) => { n.kids.push(...k); };
  n.replaceChildren = (...k) => { n.kids = k; };
  Object.defineProperty(n, 'lastChild', { get: () => n.kids[n.kids.length - 1] });
  return n; }
function el(tag, props, ...kids) { const n = node(tag, props); for (const k of kids) n.kids.push(typeof k === 'string' ? { text: k } : k); return n; }
const bar = node('div'); const $ = id => bar; let only = '', draws = 0; function draw() { draws++; }
"""


def run(code):
    r = subprocess.run([NODE, "-e", FAKE + CODE + code], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-600:]
    return json.loads(r.stdout)


SONGS = [{"name": "a", "wrong": "another song"}, {"name": "b", "want": 200, "secs": 230},
         {"name": "c"}, {"name": "d", "wrong": "remix by someone else"}, {"name": "e", "want": 200, "secs": 230, "ok": 1}]


@unittest.skipUnless(NODE, "needs node")
class Filter(unittest.TestCase):
    def pick(self, songs, have, pick):
        return run("const S = %s; const f = haveFilter(S, S.filter(t => %s.includes(t.name)), %s);"
                   "console.log(JSON.stringify([f.sel, f.total, f.n, f.list.map(t => t.name)]));"
                   % (json.dumps(songs), json.dumps(have), json.dumps(pick)))

    def test_all_shows_every_song(self):
        sel, total, n, shown = self.pick(SONGS, list("abcde"), "")
        self.assertEqual(sel, "")
        self.assertEqual(shown, list("abcde"))
        self.assertEqual(total, {"": 5, "wrong": 2, "off": 1})  # a song marked OK is not off

    def test_a_chip_shows_only_its_songs(self):
        self.assertEqual(self.pick(SONGS, list("abcde"), "wrong")[3], ["a", "d"])
        self.assertEqual(self.pick(SONGS, list("abcde"), "off")[3], ["b"])

    def test_a_chip_whose_songs_are_all_gone_goes_back_to_all(self):
        rest = [t for t in SONGS if not t.get("wrong")]
        sel, _, _, shown = self.pick(rest, ["b", "c", "e"], "wrong")
        self.assertEqual(sel, "")
        self.assertEqual(shown, ["b", "c", "e"])

    def test_a_search_narrows_within_the_chip_and_counts_follow_it(self):
        sel, total, n, shown = self.pick(SONGS, ["a", "c"], "wrong")
        self.assertEqual((sel, shown), ("wrong", ["a"]))
        self.assertEqual(n, {"": 2, "wrong": 1, "off": 0})
        self.assertEqual(total["wrong"], 2)

    def test_a_search_with_no_match_keeps_the_chip(self):
        sel, _, _, shown = self.pick(SONGS, ["c"], "wrong")
        self.assertEqual((sel, shown), ("wrong", []))


@unittest.skipUnless(NODE, "needs node")
class Bar(unittest.TestCase):
    def paint(self, steps):
        return run("""
const S = %s, out = []; let tossed = 0;
for (const [have, pick] of %s) {
  const f = haveFilter(S, S.filter(t => have.includes(t.name)), pick);
  paintHaveBar(f, {}, () => tossed++);
  const seg = bar.kids[0];
  out.push({ hidden: bar.hidden, same: seg === (out.seg || (out.seg = seg)),
    chips: seg.kids.map(b => [b.kids[0].text, b.lastChild.textContent, b.hidden, b.attrs['aria-pressed']]),
    toss: [haveChips.toss.hidden, haveChips.toss.textContent] });
}
haveChips.toss.onclick(); haveChips.wrong.onclick();
console.log(JSON.stringify({ out, tossed, only, draws }));
""" % (json.dumps(SONGS), json.dumps(steps)))

    def test_all_is_always_there_and_throw_back_only_on_maybe_wrong(self):
        r = self.paint([[list("abcde"), ""], [list("abcde"), "wrong"], [["c"], "wrong"]])
        allpick, wrong, searched = r["out"]
        self.assertFalse(allpick["hidden"])
        self.assertEqual(allpick["chips"], [["All", 5, False, "true"], ["Maybe wrong", 2, False, "false"],
                                            ["Off by 5 s+", 1, False, "false"]])
        self.assertTrue(allpick["toss"][0])
        self.assertEqual(wrong["toss"], [False, "Throw back 2"])
        # a search with nothing flagged in it: All stays, the picked chip stays, the empty one hides
        self.assertEqual([c[2] for c in searched["chips"]], [False, False, True])
        self.assertEqual(searched["chips"][1][3], "true")
        self.assertEqual(searched["toss"], [False, "Throw back all 2"])  # a search hides some: it says all
        self.assertTrue(all(o["same"] for o in r["out"]))  # built once: a refresh never replaces a button
        self.assertEqual((r["tossed"], r["only"], r["draws"]), (1, "wrong", 1))

    def test_no_flagged_song_hides_the_bar(self):
        r = self.paint([[["c"], ""]])
        self.assertFalse(r["out"][0]["hidden"])  # still flagged songs elsewhere
        clean = [{"name": "c"}]
        out = run("const S = %s; paintHaveBar(haveFilter(S, S, 'wrong'), {}, () => 0); console.log(bar.hidden);"
                  % json.dumps(clean))
        self.assertTrue(out)


class Page(unittest.TestCase):
    def test_the_chips_let_go_where_the_list_ends(self):
        self.assertIn(".cols > div:has(> #haveBar) { align-self: start; }", PAGE)

    def test_no_dotted_lines_and_the_bar_sits_over_the_list(self):
        for gone in ("class=\"wrongs\"", "className: 'wrongs'", "className: 'checks'", "showBtn", ".wrongs", ".checks"):
            self.assertNotIn(gone, PAGE)
        h2, bar, ul = (PAGE.index('<h2>On your Mac'), PAGE.index('<div id="haveBar" hidden></div>'),
                       PAGE.index('<ul id="have">'))
        self.assertLess(h2, bar)
        self.assertLess(bar, ul)

    def test_draw_uses_the_chips_and_the_search_keeps_them(self):
        draw = PAGE[PAGE.index("function draw("):]
        draw = draw[:draw.index("\nfunction ")]
        self.assertIn("haveFilter(s.have, have, only)", draw)
        self.assertIn("paintHaveBar(", draw)
        self.assertIsNone(re.search(r"!q\s*&&.*(wrong|lengthOff)", draw))  # nothing about the chips hides on a search


if __name__ == "__main__":
    unittest.main()
