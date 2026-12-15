"""Memory cues as saved-loop markers on Engine DJ and Serato (cues.py, serato.py). Run with the private Python:

    ~/.local/share/crate-dj/python/bin/python3 -m unittest test_memmarks

Made-up cues and a second of silence stand in for music: nothing of yours is read or written."""
import os, tempfile, unittest, wave

import cues, serato

RATE = 44100
EMPTY = ["", -1.0, -1.0, 0, 0, bytes(4)]


def loop(ms, end, name=""):
    return [name, ms * RATE / 1000, end * RATE / 1000, 1, 1, b"\xff\x00\x00\xff"]


class Engine(unittest.TestCase):
    def test_marker_round_trip(self):
        """A memory cue goes in as a 40 ms loop with its name and colour, and reads back as a memory cue."""
        want = {"mem:5000": {"ms": 5000, "name": "Vocal", "color": "#ff0000"}}
        self.assertEqual(cues.project("engine", "mem:5000", want["mem:5000"], "a.flac"), want["mem:5000"])
        self.assertIsNone(cues.project("engine", "mem:5000", want["mem:5000"], "a.mp3"))
        _, lp, full = cues.engine_apply(None, None, RATE, want)
        self.assertEqual(full, [])
        l = cues.loops_parse(lp)[0]
        self.assertEqual((l[0], round((l[2] - l[1]) * 1000 / RATE)), ("Vocal", cues.MARK_MS))
        self.assertEqual(cues.engine_cues(None, lp, RATE), want)
        _, again, _ = cues.engine_apply(None, lp, RATE, want)  # a second run: the same slot, nothing else
        self.assertEqual(again, lp)

    def test_your_loops_stay_and_the_earliest_go_in(self):
        """Your loops are never written over; with too few slots the earliest memory cues go in, the rest are said."""
        mine = [loop(1000 * i, 1000 * i + 2000, "Mine") for i in range(5)] + [EMPTY] * 3
        lp = cues.loops_build(mine)
        want = {f"mem:{ms}": {"ms": ms} for ms in (90000, 30000, 120000, 60000, 100000)}
        _, new, full = cues.engine_apply(None, lp, RATE, want)
        got = cues.loops_parse(new)
        self.assertEqual(got[:5], cues.loops_parse(lp)[:5])
        self.assertEqual(sorted(round(l[1] * 1000 / RATE) for l in got[5:]), [30000, 60000, 90000])
        self.assertEqual(sorted(full), ["mem:100000", "mem:120000"])

    def test_a_loop_takes_a_markers_place(self):
        """A real loop comes before a marker: with no empty slot it goes where a marker was."""
        lp = cues.loops_build([loop(1000 * i, 1000 * i + cues.MARK_MS) for i in range(8)])
        _, new, full = cues.engine_apply(None, lp, RATE, {"mem:50000": {"ms": 50000, "end": 52000}})
        self.assertEqual(full, [])
        self.assertEqual(cues.engine_cues(None, new, RATE)["mem:50000"]["end"], 52000)


class Serato(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.wav = os.path.join(self.tmp.name, "a.wav")
        with wave.open(self.wav, "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(RATE)
            w.writeframes(b"\x00\x00" * RATE)

    def tearDown(self):
        self.tmp.cleanup()

    def test_loops_round_trip_beside_cues(self):
        serato.add_cues(self.wav, {0: {"ms": 1234, "name": "Intro", "color": "#00e0ff"}})
        serato.add_cues(self.wav, {}, loops={2: {"ms": 5000, "end": 5040, "name": "Vocal", "color": "#ff0000"}})
        self.assertEqual(serato.loops(self.wav), {2: {"ms": 5000, "end": 5040, "name": "Vocal", "color": "#ff0000"}})
        self.assertEqual(serato.cues(self.wav), {0: {"ms": 1234, "name": "Intro", "color": "#00e0ff"}})
        serato.add_cues(self.wav, {}, loops={2: None})
        self.assertEqual(serato.loops(self.wav), {})

    def test_pad_serato_markers(self):
        """On the USB's copy: memory cues fill empty loop slots, earliest first; your loop stays; what doesn't fit
        is said; a marker taken off rekordbox leaves; the file keeps its size."""
        import layout, place
        usb = os.path.join(self.tmp.name, "usb")
        folder = os.path.join(usb, "Crate")
        os.makedirs(folder)
        os.makedirs(os.path.join(usb, "_Serato_"))
        open(os.path.join(usb, "_Serato_", "database V2"), "wb").close()
        copy = os.path.join(folder, "a.wav")
        os.rename(self.wav, copy)
        mine = {i: {"ms": 1000 * i, "end": 1000 * i + 4000, "name": "Mine", "color": "#27aae1"} for i in range(6)}
        serato.add_cues(copy, {}, loops=mine)
        serato.add_cues(copy, {}, loops={i: None for i in range(6)})  # (leaves the spare room Serato keeps)
        serato.add_cues(copy, {}, loops=mine)
        size = os.path.getsize(copy)
        saved = place.folder, layout.places
        place.folder, layout.places = (lambda usb, d=None: folder), (lambda f, rels: {})
        try:
            truth = {f"mem:{ms}": {"ms": ms, "color": "#ff0000"} for ms in (90000, 30000, 60000)}
            tracks, unfit = {"a.wav": {"truth": truth}}, []
            cues.pad_serato(self.tmp.name, usb, ["a.wav"], tracks, lambda rel: truth, {}, {}, [], set(), {}, None,
                            unfit)
            got = serato.loops(copy)
            self.assertEqual({i: got[i] for i in range(6)}, mine)
            self.assertEqual(sorted((i, v["ms"], v["end"]) for i, v in got.items() if i >= 6),
                             [(6, 30000, 30040), (7, 60000, 60040)])
            self.assertEqual(len(unfit), 1)
            self.assertIn("1 memory cue didn't fit", unfit[0])
            self.assertEqual(os.path.getsize(copy), size)
            truth.pop("mem:30000")
            cues.pad_serato(self.tmp.name, usb, ["a.wav"], tracks, lambda rel: truth, {}, {}, [], set(), {}, None,
                            [])
            got = serato.loops(copy)
            self.assertEqual(sorted((i, v["ms"]) for i, v in got.items() if i >= 6), [(6, 60000), (7, 90000)])
        finally:
            place.folder, layout.places = saved


if __name__ == "__main__":
    unittest.main()
