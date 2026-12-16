#!/usr/bin/env python3
"""seratoswap.py: Serato's tag written on a copy swapped in whole; its time moves on, its size stays, The Crate's
own copy stays its own on record; anything going wrong leaves the song exactly as it was."""
import os, shutil, tempfile, unittest, wave

import cues, place, serato, seratoswap, usbcopy

RATE = 8000


def song(p):
    with wave.open(p, "wb") as w:  # a second of silence: only the tags matter here
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(RATE)
        w.writeframes(b"\x00\x00" * RATE)
    serato.add_cues(p, {})  # a tag with spare room, as Serato leaves one


class SeratoSwap(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d, self.usb = (os.path.join(self.tmp.name, n) for n in ("app", "usb"))
        os.makedirs(self.d)
        os.makedirs(os.path.join(self.usb, "_Serato_"))
        open(os.path.join(self.usb, "_Serato_", "database V2"), "wb").close()
        self.folder = place.folder(self.usb, self.d)
        os.makedirs(self.folder, exist_ok=True)
        self.p = os.path.join(self.folder, "a.wav")
        song(self.p)
        old = os.stat(self.p).st_mtime_ns - 3600 * 10 ** 9  # (copied an hour ago)
        os.utime(self.p, ns=(old, old))
        usbcopy.put(self.d, self.folder, self.p, "a.wav")

    def tearDown(self):
        self.tmp.cleanup()

    def left(self):
        return sorted(f for f in os.listdir(self.folder) if f.startswith("."))

    def test_the_time_moves_on_and_the_copy_stays_the_crates(self):
        st = os.stat(self.p)
        seratoswap.write(self.p, lambda f: serato.add_cues(f, {0: {"ms": 500, "name": "Drop", "color": "#e62828"}},
                                                           same_size=True), self.d, self.folder)
        now = os.stat(self.p)
        self.assertEqual(serato.cues(self.p)[0]["name"], "Drop")
        self.assertEqual(now.st_size, st.st_size)
        self.assertGreaterEqual(now.st_mtime_ns, st.st_mtime_ns + 2 * 10 ** 9)
        self.assertTrue(usbcopy.mine(self.d, self.folder, self.p))
        self.assertEqual(self.left(), [])

    def test_a_problem_leaves_the_song_exactly_as_it_was(self):
        st, was = os.stat(self.p), open(self.p, "rb").read()

        def bad(f):
            serato.add_cues(f, {0: {"ms": 500, "name": "Drop"}}, same_size=True)
            raise OSError("the USB went away")
        with self.assertRaises(OSError):
            seratoswap.write(self.p, bad, self.d, self.folder)
        with self.assertRaises(serato.NoRoom):  # (no spare room: nothing written)
            seratoswap.write(self.p, lambda f: serato.add_cues(
                f, {i: {"ms": i, "name": "x" * 400} for i in range(8)}, same_size=True), self.d, self.folder)
        now = os.stat(self.p)
        self.assertEqual((now.st_size, now.st_mtime_ns), (st.st_size, st.st_mtime_ns))
        self.assertEqual(open(self.p, "rb").read(), was)
        self.assertTrue(usbcopy.mine(self.d, self.folder, self.p))
        self.assertEqual(self.left(), [])

    def test_a_change_of_size_is_never_swapped_in(self):
        was = open(self.p, "rb").read()
        with self.assertRaises(RuntimeError):
            seratoswap.write(self.p, lambda f: open(f, "ab").write(b"\x00"))
        self.assertEqual(open(self.p, "rb").read(), was)

    def test_a_file_of_his_stays_his(self):
        his = os.path.join(self.folder, "his.wav")
        song(his)
        seratoswap.write(his, lambda f: serato.add_cues(f, {0: {"ms": 1}}, same_size=True), self.d, self.folder)
        self.assertFalse(usbcopy.known(self.d, self.folder, his))

    def test_the_new_time_is_at_least_two_seconds_on(self):
        s = 10 ** 9
        self.assertEqual(seratoswap.later(100 * s, 500 * s), 500 * s)
        self.assertEqual(seratoswap.later(100 * s, 101 * s), 102 * s)  # (FAT keeps time to 2 s)
        self.assertEqual(seratoswap.later(900 * s, 500 * s), 902 * s)  # (a stick dated ahead of this Mac)

    def test_a_cue_editor_pad_reaches_the_serato_copy_and_its_time_moves_on(self):
        st = os.stat(self.p)
        pad = {"ms": 500, "name": "Drop", "color": "#e62828"}
        tracks, problems = {"a.wav": {}}, []
        n = cues.pad_serato(self.d, self.usb, ["a.wav"], tracks, lambda rel: {"hot:A": pad}, {"a.wav": {"hot:A"}},
                            {}, problems)
        self.assertEqual((n, problems), (1, []))
        self.assertEqual(serato.cues(self.p)[0]["name"], "Drop")
        now = os.stat(self.p)
        self.assertEqual(now.st_size, st.st_size)
        self.assertGreater(now.st_mtime_ns, st.st_mtime_ns)
        self.assertTrue(usbcopy.mine(self.d, self.folder, self.p))
        self.assertEqual(self.left(), [])


if __name__ == "__main__":
    unittest.main()
