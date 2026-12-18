"""Checks for the Cue Editor tab (cueedit.py, and its edits through cues.py). The pad checks run on any Python; the
ones through cues.py need the private Python (numpy, mutagen):

    ~/.local/share/crate-dj/python/bin/python3 -m unittest test_cueedit

Made-up songs and libraries in memory stand in: nothing of yours is read or written."""
import os, tempfile, unittest

import cueedit, cues

A, B, C, D, E, F, G, H = ({"ms": 1000 * (i + 1), "name": n, "color": c} for i, (n, c) in enumerate(
    [("1.1 Bars", "#28e214"), ("Drop", "#e62828"), ("Breakdown", "#305aff"), ("Build-up", "#c3af04"),
     ("Drop 2", "#e62828"), ("Build-up 2", "#c3af04"), ("Drop 3", "#e62828"), ("Outro", "#b432ff")]))
NEW = {"ms": 12472, "name": "", "color": "#c3af04"}


class Pads(unittest.TestCase):
    def test_insert_before_shifts_down_to_the_first_gap(self):
        pads = cueedit.insert([A, B, C, None, E, None, None, None], 1, NEW, before=True)
        self.assertEqual(pads, [A, NEW, B, C, E, None, None, None])  # D's empty pad took C; E stays on E

    def test_insert_after(self):
        pads = cueedit.insert([A, B, C, None, None, None, None, None], 1, NEW, before=False)
        self.assertEqual(pads, [A, B, NEW, C, None, None, None, None])

    def test_insert_with_every_pad_full_is_refused(self):
        """All 8 full: nothing is pushed off H; delete or move one first (Michael, Dec 14)."""
        for i, before in ((1, True), (0, False), (7, False)):
            with self.assertRaises(cueedit.Full):
                cueedit.insert([A, B, C, D, E, F, G, H], i, NEW, before=before)
        self.assertEqual(cueedit.insert([A, B, C, D, E, F, G, None], 1, NEW), [A, NEW, B, C, D, E, F, G])

    def test_delete_keeps_or_closes_the_gap(self):
        full = [A, B, C, D, None, F, None, None]
        self.assertEqual(cueedit.delete(full, 1), [A, C, D, None, None, F, None, None])  # (closed by default)
        self.assertEqual(cueedit.delete(full, 1, close=False), [A, None, C, D, None, F, None, None])
        self.assertEqual(cueedit.delete([A, B, C, D, E, F, G, H], 0, close=True), [B, C, D, E, F, G, H, None])
        self.assertEqual(full, [A, B, C, D, None, F, None, None])  # (the list given isn't changed)

    def test_move_to_another_letter(self):
        """A cue moved to A: the ones before it move down one letter; moved later, the ones between move up."""
        full = [A, B, C, D, E, F, G, H]
        self.assertEqual(cueedit.move(full, 7, 0), [H, A, B, C, D, E, F, G])  # H to A: the old A-G become B-H
        self.assertEqual(cueedit.move(full, 3, 0), [D, A, B, C, E, F, G, H])
        self.assertEqual(cueedit.move(full, 1, 4), [A, C, D, E, B, F, G, H])
        self.assertEqual(cueedit.move([A, B] + [None] * 6, 0, 1), [B, A] + [None] * 6)
        self.assertEqual(cueedit.move(full, 2, 2), full)

    def test_colour_codes(self):
        codes = [m["code"] for m in cueedit.menu()]
        self.assertEqual(len(codes), 16)
        self.assertEqual({cueedit.color(c) for c in (9, 32, 42, 1, 56, 22)},
                         {"#00e0ff", "#c3af04", "#e62828", "#305aff", "#b432ff", "#28e214"})
        for name, c in (("Intro", 9), ("Build-up", 32), ("Drop", 42), ("Breakdown", 1), ("Outro", 56), ("Bars", 22)):
            self.assertIn(c, codes, name)
            self.assertEqual(cueedit.code(cueedit.color(c)), c, name)
        self.assertEqual(cueedit.code("#ffa000"), 32)  # smart cues' Build-up amber is rekordbox's 32
        self.assertEqual(cueedit.code("#1aff00"), 22)
        self.assertIsNone(cueedit.color(34))  # not in rekordbox's menu
        self.assertIsNone(cueedit.color("x"))


class Grid(unittest.TestCase):
    """My BubbleGum Flip's grid: 154 BPM, rekordbox's first beat at 52.5 ms, an MP3 (rekordbox 48 ms later)."""
    G = {"bpm": 154.0, "first": -0.0265, "bar": 0, "lead": 0.048}

    def test_grid_on_the_players_clock(self):
        g = cueedit.grid(self.G, shift=0.048)
        self.assertAlmostEqual(g["t0"], 0.0045, places=4)
        self.assertEqual(g["b0"], 1)
        self.assertAlmostEqual(cueedit.grid(self.G)["t0"], 0.0525, places=4)  # rekordbox's: his "1.1 Bars" cue

    def test_quantize_snaps_to_the_nearest_beat(self):
        g = cueedit.grid(self.G, shift=0.048)
        p = 60 / 154
        self.assertAlmostEqual(cueedit.snap(10.0, g), 0.0045 + 26 * p, places=4)
        self.assertAlmostEqual(cueedit.snap(0.0045 + 26.4 * p, g), 0.0045 + 26 * p, places=4)
        self.assertAlmostEqual(cueedit.snap(0.0045 + 26.6 * p, g), 0.0045 + 27 * p, places=4)
        self.assertAlmostEqual(cueedit.snap(-1, g), 0.0045, places=4)
        self.assertEqual(cueedit.snap(3.21, None), 3.21)  # no grid: where you put it

    def test_bar_n_1(self):
        g = cueedit.grid(self.G, shift=0.048)
        self.assertAlmostEqual(cueedit.bar(1, g), 0.0045, places=4)
        self.assertAlmostEqual(cueedit.bar(9, g), 0.0045 + 32 * 60 / 154, places=4)  # 12.472 s
        off = cueedit.grid({"bpm": 120.0, "first": 0.0, "bar": 2, "lead": 0})  # the first downbeat is the 3rd beat
        self.assertEqual(off["b0"], 3)
        self.assertAlmostEqual(cueedit.bar(1, off), 0.031 + 1.0, places=4)
        self.assertIsNone(cueedit.bar(3, None))

    def test_only_set_or_moved_cues_are_quantized(self):
        g = cueedit.grid(self.G, shift=0.048)
        base = {"hot:A": {"ms": 53}, "hot:B": {"ms": 24988}}
        got = cueedit.quantize(base, {"hot:A": {"ms": 53}, "hot:B": {"ms": 24988}, "hot:C": {"ms": 10000}}, g, 0.048)
        self.assertEqual(got["hot:A"]["ms"], 53)  # where it was: left exactly there
        self.assertEqual(got["hot:B"]["ms"], 24988)
        self.assertEqual(got["hot:C"]["ms"], int(round((0.0045 + 26 * 60 / 154 + 0.048) * 1000)))


    def test_a_cue_brought_back_by_undo_keeps_its_exact_time(self):
        # Delete H, save, Undo: H isn't in what was saved last, but it comes back with its own rekordbox ms
        # (kept): it lands exactly where it was, not on the nearest beat (it was 1 ms off; an off-beat cue more)
        g = cueedit.grid(self.G, shift=0.048)
        base = {"hot:A": {"ms": 53}, "hot:H": None}
        want = {"hot:A": {"ms": 53}, "hot:H": {"ms": 146138}, "hot:G": {"ms": 10000}}
        got = cueedit.quantize(base, want, g, 0.048, kept={53, 146138})
        self.assertEqual(got["hot:H"]["ms"], 146138)
        self.assertEqual(got["hot:G"]["ms"], int(round((0.0045 + 26 * 60 / 154 + 0.048) * 1000)))  # new: on the beat
        self.assertNotEqual(cueedit.quantize(base, want, g, 0.048)["hot:H"]["ms"], 146138)  # (what it did before)

    def test_the_page_undoing_a_delete_saves_the_cue_exactly_where_it_was(self):
        # end to end through app.pad_save, quantize on: what the page sends after Delete H, then Undo
        import json
        from unittest import mock
        import app
        with tempfile.TemporaryDirectory() as d:
            music = os.path.join(d, "music")
            os.makedirs(music)
            open(os.path.join(music, "song.mp3"), "wb").close()
            with open(os.path.join(d, "dj-tempo.json"), "w") as f:
                json.dump({"song.mp3": {"grid": self.G}}, f)
            h = {"ms": 146138, "s": 146.09, "name": "", "code": 1}
            new = {"s": 26 * 60 / 154 + 0.0045 + 0.004, "name": "New", "code": 1}  # set on the page: off the beat
            with mock.patch.object(app, "DIR", d), mock.patch.object(app, "OUT", music), \
                    mock.patch.object(app, "dj_run", lambda wait=0: None), mock.patch.object(app, "pad_shift", lambda r: 0.048):
                self.assertIsNone(app.pad_save({"file": "song.mp3", "base": [None] * 8, "baseMem": [], "quantize": True,
                                                "pads": [new] + [None] * 6 + [h], "mem": []}))
            got = cueedit._read(d)["song.mp3"]["cues"]
        self.assertEqual(got["hot:H"]["ms"], 146138)  # brought back by Undo: exactly
        self.assertEqual(got["hot:A"]["ms"], int(round((0.0045 + 26 * 60 / 154 + 0.048) * 1000)))  # new: on the beat

class Queue(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_newer_edit_keeps_the_first_base(self):
        cueedit.queue(self.dir, "a.mp3", {"hot:A": A, "hot:B": None}, {"hot:A": A, "hot:B": B})
        cueedit.queue(self.dir, "a.mp3", {"hot:A": A, "hot:B": B}, {"hot:A": None, "hot:B": B})
        e = cueedit.pending(self.dir)["a.mp3"]
        self.assertEqual(cueedit.changed(e), {"hot:A": None, "hot:B": B})
        self.assertEqual(cueedit.view(self.dir, "a.mp3", {"hot:A": A}), {"hot:B": B})

    def test_a_memory_cue_added_then_another_edit_keeps_it(self):
        """A memory cue added (iPhone), then another change before the run: the cue is still an addition."""
        M = {"ms": 39052, "color": "#28e214"}
        cueedit.queue(self.dir, "a.mp3", {"hot:A": A}, {"hot:A": A, "mem:39052": M})
        # the next save starts from what the Cue Editor shows now (the waiting memory cue included)
        cueedit.queue(self.dir, "a.mp3", {"hot:A": A, "mem:39052": M}, {"hot:A": B, "mem:39052": M})
        e = cueedit.pending(self.dir)["a.mp3"]
        self.assertEqual(cueedit.changed(e), {"hot:A": B, "mem:39052": M})
        self.assertEqual(cueedit.view(self.dir, "a.mp3", {"hot:A": A}), {"hot:A": B, "mem:39052": M})

    def test_a_memory_cue_added_in_a_library_since_can_still_be_deleted(self):
        M = {"ms": 7000, "color": "#28e214"}
        cueedit.queue(self.dir, "a.mp3", {"hot:A": None}, {"hot:A": A})
        # rekordbox got mem:7000 meanwhile; the next save deletes it
        cueedit.queue(self.dir, "a.mp3", {"hot:A": A, "mem:7000": M}, {"hot:A": A})
        self.assertEqual(cueedit.changed(cueedit.pending(self.dir)["a.mp3"]), {"hot:A": A, "mem:7000": None})

    def test_take_leaves_a_newer_edit(self):
        cueedit.queue(self.dir, "a.mp3", {}, {"hot:A": A})
        t = cueedit.pending(self.dir)["a.mp3"]["t"]
        cueedit.take(self.dir, {"a.mp3": t - 1})
        self.assertIn("a.mp3", cueedit.pending(self.dir))
        cueedit.take(self.dir, {"a.mp3": t})
        self.assertEqual(cueedit.pending(self.dir), {})

    def test_a_slot_lost_to_the_deck_can_be_set_back_to_where_it_was(self):
        """A slot of a waiting edit settled (a newer deck cue won), then you set it back to where it was before
        the deck moved it: that edit goes, never read as unchanged against the first edit's old start (Codex)."""
        D = {"ms": 9000, "name": "Deck", "color": "#e62828"}
        cueedit.queue(self.dir, "a.mp3", {"hot:A": A, "hot:C": None}, {"hot:A": B, "hot:C": B})
        t = cueedit.pending(self.dir)["a.mp3"]["t"]
        cueedit.take(self.dir, {}, settled={"a.mp3": (t, {"hot:A"})})
        self.assertEqual(cueedit.changed(cueedit.pending(self.dir)["a.mp3"]), {"hot:C": B})
        cueedit.queue(self.dir, "a.mp3", {"hot:A": D, "hot:C": B}, {"hot:A": A, "hot:C": B})
        self.assertEqual(cueedit.changed(cueedit.pending(self.dir)["a.mp3"]), {"hot:A": A, "hot:C": B})


try:
    import numpy  # noqa: F401 (cues.sync loads the smart cues, which need it)
    import test_smartcues
except ImportError:
    test_smartcues = None


@unittest.skipIf(test_smartcues is None, "needs the private Python")
class Through(unittest.TestCase):
    """The tab's edits through cues.sync: one save reaches every library."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir, self.src = self.tmp.name, os.path.join(self.tmp.name, "lib")
        os.makedirs(self.src)
        open(os.path.join(self.src, "a.mp3"), "wb").close()
        self.old = cues.gather, cues.apply, cues.smart_find
        cues.apply = test_smartcues.fake_apply
        cues.smart_find = lambda dir, src, rels, places, budget, data=None, **k: data

    def tearDown(self):
        cues.gather, cues.apply, cues.smart_find = self.old
        self.tmp.cleanup()

    def run_sync(self, places, keep=True, is_open=lambda: False):
        cues.gather = lambda src, usb, rels, mac_db, op, problems, dir=None, **k: (places, [], [])
        return cues.sync(self.dir, self.src, "", rels=["a.mp3"], smart="off", keep=keep, is_open=is_open)

    def places(self, have, writable=True):
        Fake = test_smartcues.Fake
        return [Fake("mac", "mac", {"a.mp3": dict(have)}, writable),
                Fake("usbdb@X", "usbdb", {"a.mp3": dict(have)}, writable),
                Fake("usbanlz@X", "usbanlz", {"a.mp3": dict(have)}, writable)]

    def edit(self, pads, extra=()):
        truth = cues.load(os.path.join(self.dir, "cues-state.json"), {"tracks": {}})["tracks"]["a.mp3"]["truth"]
        base = cueedit.keys_of(cueedit.pads_of(truth))
        cueedit.queue(self.dir, "a.mp3", base, cueedit.keys_of(pads, extra))

    def test_add_before_reaches_every_library_and_undoes(self):
        have = {f"hot:{x}": c for x, c in zip("ABCDEFG", [A, B, C, D, E, F, G])}
        ps = self.places(have)
        self.run_sync(ps)
        self.edit(cueedit.insert([A, B, C, D, E, F, G, None], 1, {**NEW, "name": "Build up 1"}))
        self.run_sync(ps)
        for p in ps:
            got = p.cues("a.mp3")
            self.assertEqual(got["hot:B"]["name"], "Build up 1", p.name)
            self.assertEqual(got["hot:B"]["ms"], 12472, p.name)
            self.assertEqual([got[f"hot:{x}"]["name"] for x in "CDEFGH"],
                             ["Drop", "Breakdown", "Build-up", "Drop 2", "Build-up 2", "Drop 3"], p.name)
            self.assertEqual(got["hot:C"]["ms"], B["ms"])
        self.assertEqual(cueedit.pending(self.dir), {})
        cues.gather = lambda src, usb, rels, mac_db, op, problems, dir=None, **k: (ps, [], [])
        cues.undo(self.dir, self.src, "", is_open=lambda: False)
        self.assertEqual(ps[0].cues("a.mp3")["hot:B"]["name"], "Drop")

    def test_delete_and_close_gap(self):
        have = {"hot:A": A, "hot:B": B, "hot:C": C}
        ps = self.places(have)
        self.run_sync(ps)
        self.edit(cueedit.delete([A, B, C, None, None, None, None, None], 0, close=True))
        self.run_sync(ps)
        for p in ps:
            self.assertEqual(p.cues("a.mp3"), {"hot:A": B, "hot:B": C}, p.name)

    def test_rekordbox_open_waits(self):
        have = {"hot:A": A, "hot:B": B}
        ps = self.places(have)
        self.run_sync(ps)
        for p in ps:
            p.writable = False  # rekordbox is open
        self.edit(cueedit.delete([A, B] + [None] * 6, 1))
        self.run_sync(ps)
        self.assertIn("hot:B", ps[0].cues("a.mp3"))
        self.assertIn("a.mp3", cueedit.pending(self.dir))  # still waiting
        for p in ps:
            p.writable = True  # closed
        self.run_sync(ps)
        for p in ps:
            self.assertEqual(p.cues("a.mp3"), {"hot:A": A}, p.name)
        self.assertEqual(cueedit.pending(self.dir), {})

    def test_a_cue_added_while_rekordbox_is_open_and_the_usb_out_waits(self):
        """rekordbox open, no USB: a new cue stays waiting (so the sync runs again) and reaches the Mac once it's closed
        (Codex)."""
        mac = self.places({"hot:A": A})[0]
        self.run_sync([mac])
        mac.writable = False
        self.edit([A, B] + [None] * 6)
        self.run_sync([mac])
        self.assertNotIn("hot:B", mac.cues("a.mp3"))
        self.assertIn("a.mp3", cueedit.pending(self.dir))
        mac.writable = True
        self.run_sync([mac])
        self.assertEqual(mac.cues("a.mp3"), {"hot:A": A, "hot:B": B})
        self.assertEqual(cueedit.pending(self.dir), {})

    def test_undo_of_an_edit_that_reached_some_libraries_puts_the_cue_back_there(self):
        """A cue deleted while rekordbox on this Mac is open reaches the USB; Undo before rekordbox closes puts it back
        on the USB too (Codex)."""
        have = {"hot:A": A, "hot:B": B}
        ps = self.places(have)
        self.run_sync(ps)
        ps[0].writable = False  # rekordbox open
        self.edit(cueedit.delete([A, B] + [None] * 6, 1))
        self.run_sync(ps)
        self.assertNotIn("hot:B", ps[1].cues("a.mp3"))
        self.edit([A, B] + [None] * 6)  # Undo
        truth = cues.load(os.path.join(self.dir, "cues-state.json"), {"tracks": {}})["tracks"]["a.mp3"]["truth"]
        self.assertEqual(cueedit.view(self.dir, "a.mp3", truth), have)  # the page shows it back before the run too
        ps[0].writable = True
        self.run_sync(ps)
        for p in ps:
            self.assertEqual(p.cues("a.mp3"), have, p.name)
        self.assertEqual(cueedit.pending(self.dir), {})

    def test_undo_before_any_run_changes_nothing(self):
        cueedit.queue(self.dir, "a.mp3", {"hot:A": A}, {})
        cueedit.queue(self.dir, "a.mp3", {}, {"hot:A": A})
        self.assertEqual(cueedit.changed(cueedit.pending(self.dir)["a.mp3"]), {})

    def test_cue_sync_off_still_takes_the_edit(self):
        ps = self.places({"hot:A": A})
        cueedit.queue(self.dir, "a.mp3", {"hot:A": A, "hot:B": None}, {"hot:A": A, "hot:B": B})
        self.run_sync(ps, keep=False)
        for p in ps:
            self.assertEqual(p.cues("a.mp3")["hot:B"]["name"], "Drop", p.name)
        self.assertEqual(cueedit.pending(self.dir), {})
        state = cues.load(os.path.join(self.dir, "cues-state.json"), {"tracks": {}})
        self.assertEqual(state["tracks"]["a.mp3"]["alone"]["hot:B"]["name"], "Drop")  # the editor shows it next time

    def test_cue_sync_off_shows_rekordbox_cues_it_already_had(self):
        ps = self.places({"hot:A": A, "hot:C": C})
        self.run_sync(ps, keep=False)
        state = cues.load(os.path.join(self.dir, "cues-state.json"), {"tracks": {}})
        self.assertEqual(state["tracks"]["a.mp3"]["alone"], {"hot:A": A, "hot:C": C})

    def test_smart_cues_wait_while_you_cue_the_song(self):
        """A first save in the Cue Editor and the song's first smart cues in one run: your pad wins, no smart cues."""
        import smartcues
        smartcues.save(self.dir, {"songs": {"a.mp3": {"points": [{"s": 45.0, "label": "Drop"}], "bar": 1.875,
                                                      "lead": 0}}, "since": 0})
        for keep in (False, True):
            ps = self.places({})
            cueedit.queue(self.dir, "a.mp3", {"hot:A": None}, {"hot:A": A})
            cues.gather = lambda src, usb, rels, mac_db, op, problems, dir=None, **k: (ps, [], [])
            cues.sync(self.dir, self.src, "", rels=["a.mp3"], smart="all", keep=keep, is_open=lambda: False)
            self.assertEqual(ps[0].cues("a.mp3"), {"hot:A": A}, keep)


    def test_cue_sync_off_edit_waits_for_the_usb_and_goes_once(self):
        """Saved with the USB out: this Mac gets it now, the USB when it's plugged in, and neither gets it twice."""
        ps = self.places({"hot:A": A})
        self.run_sync(ps, keep=True)  # (The Crate has seen the song on the USB before)
        cueedit.queue(self.dir, "a.mp3", {"hot:B": None}, {"hot:B": B})
        self.run_sync(ps[:1], keep=False)  # the USB out
        self.assertEqual(ps[0].cues("a.mp3")["hot:B"]["name"], "Drop")
        self.assertEqual(cueedit.pending(self.dir)["a.mp3"]["got"], ["mac"])
        ps[0].cues("a.mp3")["hot:B"] = dict(B, name="Mine")  # changed in rekordbox since: stays
        self.run_sync(ps, keep=False)  # plugged in
        for p in ps[1:]:
            self.assertEqual(p.cues("a.mp3")["hot:B"]["name"], "Drop", p.name)
        self.assertEqual(ps[0].cues("a.mp3")["hot:B"]["name"], "Mine")
        self.assertEqual(cueedit.pending(self.dir), {})

    def test_cue_sync_off_with_no_library_keeps_the_edit(self):
        ps = [test_smartcues.Fake("mac", "mac", {}, True)]  # the song isn't in any library here now
        cueedit.queue(self.dir, "a.mp3", {"hot:A": None}, {"hot:A": A})
        self.run_sync(ps, keep=False)
        self.assertIn("a.mp3", cueedit.pending(self.dir))  # waits for one that has it

    def test_replace_all_cues_then_undo_changes_nothing(self):
        """Replace all cues (the Cue Editor's Smart cues menu), then Undo before the next run: your cues as they were."""
        smart = {"hot:A": {**A, "name": "Intro (1.1)"}, "hot:B": {**B, "name": "Drop (17.1)"}, "hot:C": {**C, "name": "Outro (49.1)"}}
        mine = {"hot:A": A, "hot:B": B, "hot:C": None}
        cueedit.queue(self.dir, "a.mp3", mine, smart)
        self.assertEqual(set(cueedit.changed(cueedit.pending(self.dir)["a.mp3"])), {"hot:A", "hot:B", "hot:C"})
        cueedit.queue(self.dir, "a.mp3", smart, mine)  # the undo, saved against what the replace left
        self.assertEqual(cueedit.changed(cueedit.pending(self.dir)["a.mp3"]), {})
        self.assertEqual(cueedit.view(self.dir, "a.mp3", {"hot:A": A, "hot:B": B}), {"hot:A": A, "hot:B": B})

    def test_deleting_the_last_cue_takes_it_off_serato_too(self):
        import layout, place, serato
        usb = os.path.join(self.dir, "usb")
        os.makedirs(os.path.join(usb, "_Serato_"))
        open(os.path.join(usb, "_Serato_", "database V2"), "w").close()
        open(os.path.join(self.dir, "a.mp3"), "w").close()
        got = []
        saved = place.folder, layout.places, serato.cues, serato.add_cues
        try:
            place.folder = lambda u, d: self.dir
            layout.places = lambda f, rels: {}
            serato.cues = lambda path: {0: {"ms": 1000, "name": "Drop"}}
            serato.add_cues = lambda path, fix, same_size=False, replace=False: got.append(fix)
            cues.pad_serato(self.dir, usb, ["a.mp3"], {"a.mp3": {}}, lambda rel: {}, {"a.mp3": {"hot:A"}}, {}, [])
        finally:
            place.folder, layout.places, serato.cues, serato.add_cues = saved
        self.assertEqual(got, [{0: None}])

    def test_a_pad_set_while_the_serato_usb_is_out_reaches_it_when_its_back(self):
        """Cue sync on, the Serato USB out: the edit is done on this Mac, and the USB's copy still gets your pad when
        it's back, over a cue set in Serato itself."""
        import layout, place, serato
        usb = os.path.join(self.dir, "usb")
        os.makedirs(os.path.join(usb, "_Serato_"))
        open(os.path.join(usb, "_Serato_", "database V2"), "w").close()
        open(os.path.join(self.dir, "a.mp3"), "w").close()
        tracks, later, got = {"a.mp3": {"truth": {"hot:A": A}, "serato@usb": {}}}, {}, []
        saved = place.folder, layout.places, serato.cues, serato.add_cues
        try:
            place.folder = lambda u, d: self.dir
            layout.places = lambda f, rels: {}
            serato.cues = lambda path: {0: {"ms": 90000, "name": "Mine"}}
            serato.add_cues = lambda path, fix, same_size=False, replace=False: got.append(fix)
            truth = lambda rel: tracks[rel]["truth"]
            cues.pad_serato(self.dir, "", ["a.mp3"], tracks, truth, {"a.mp3": {"hot:A"}}, {}, [], set(), later)
            self.assertEqual(later, {"serato@usb": {"a.mp3": ["hot:A"]}})
            cues.pad_serato(self.dir, usb, ["a.mp3"], tracks, truth, {}, {}, [], set(), later)
        finally:
            place.folder, layout.places, serato.cues, serato.add_cues = saved
        self.assertEqual([f[0]["name"] for f in got], [A["name"]])
        self.assertEqual(later, {})

    def test_old_smart_cues_waiting_to_be_redone_go_on_no_new_serato_copy(self):
        """Cues kept in step: a Serato USB's copy that hasn't got a song's old smart cue (the song still to be worked
        out again, cues.smart_pending) isn't given it; a pad you set in the Cue Editor still goes."""
        import layout, place, serato
        usb = os.path.join(self.dir, "usb")
        os.makedirs(os.path.join(usb, "_Serato_"))
        open(os.path.join(usb, "_Serato_", "database V2"), "w").close()
        open(os.path.join(self.dir, "a.mp3"), "w").close()
        tracks, got = {"a.mp3": {"truth": {"hot:A": A, "hot:B": B}}}, []
        saved = place.folder, layout.places, serato.cues, serato.add_cues
        try:
            place.folder = lambda u, d: self.dir
            layout.places = lambda f, rels: {}
            serato.cues = lambda path: {}
            serato.add_cues = lambda path, fix, same_size=False, replace=False: got.append(fix)
            truth = lambda rel: tracks[rel]["truth"]
            hold = {"a.mp3": {"hot:A": A}}
            cues.pad_serato(self.dir, usb, ["a.mp3"], tracks, truth, {}, {}, [], set(), None, hold)
            self.assertEqual([sorted(f) for f in got], [[1]])
            self.assertEqual(sorted(tracks["a.mp3"]["serato@usb"]), ["1"])
            got.clear()
            cues.pad_serato(self.dir, usb, ["a.mp3"], tracks, truth, {"a.mp3": {"hot:A"}}, {}, [], set(), None, hold)
        finally:
            place.folder, layout.places, serato.cues, serato.add_cues = saved
        self.assertEqual([sorted(f) for f in got], [[0, 1]])

    def test_a_song_with_many_long_cue_names_can_be_saved(self):
        """The page sends the cues as they were and as you left them: more than the 4 KB most requests get."""
        src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.py"), encoding="utf-8").read()
        line = next(l for l in src.splitlines() if "200_000 if self.path in" in l)
        self.assertIn('"/api/dj/padcues"', line)

    def test_an_edit_serato_couldnt_take_stays(self):
        cueedit.queue(self.dir, "a.mp3", {"hot:A": None}, {"hot:A": A})
        t = cueedit.pending(self.dir)["a.mp3"]["t"]
        cues.pad_take(self.dir, {"a.mp3": t}, {}, set(), failed={"a.mp3"})
        self.assertIn("a.mp3", cueedit.pending(self.dir))
        cues.pad_take(self.dir, {"a.mp3": t}, {}, set())
        self.assertEqual(cueedit.pending(self.dir), {})


if __name__ == "__main__":
    unittest.main()
