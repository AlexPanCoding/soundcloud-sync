"""A song's file swapped for a good copy (swap.py, dj.better, the health check): on scratch folders only; the real
music folder, USB, Trash and rekordbox are never touched. Run in the analyser's Python (numpy, for lining up)."""
import json, os, random, shutil, struct, tempfile, unittest, wave
from unittest import mock

import cueedit, dj, friend, gridedit, health, soulseek, swap


def noise(path, secs=8, lead=0.0, seed=1):
    """A WAV of noise (the same noise for the same seed), with lead seconds of silence in front."""
    r = random.Random(seed)
    with wave.open(path, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(22050)
        w.writeframes(b"\0\0" * int(22050 * lead) +
                      b"".join(struct.pack("<h", r.randint(-12000, 12000)) for _ in range(22050 * secs)))


def read(path):
    with open(path) as f:
        return f.read()


class Swap(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.dir, self.src = os.path.join(self.t, "app"), os.path.join(self.t, "music")
        os.makedirs(self.dir), os.makedirs(self.src)
        self.old, self.new = os.path.join(self.src, "A - Song.wav"), os.path.join(self.src, "A - Song (1).wav")
        noise(self.old), noise(self.new)
        with open(os.path.join(self.dir, "cues-state.json"), "w") as f:
            json.dump({"tracks": {"A - Song.wav": {"truth": {"hot:A": {"ms": 1000, "name": "Drop"},
                                                              "hot:B": {"ms": 9000}}}}}, f)
        with open(os.path.join(self.dir, "dj-tempo.json"), "w") as f:
            json.dump({"A - Song.wav": {"grid": {"bpm": 120.0, "first": 0.5, "bar": 0, "lead": 0.0,
                                                 "from": "rekordbox"}}}, f)

    def tearDown(self):
        shutil.rmtree(self.t, ignore_errors=True)

    def test_the_two_copies_are_lined_up_by_their_sound(self):
        if not swap.ffmpeg():
            self.skipTest("no ffmpeg on this Mac")
        late = os.path.join(self.src, "late.wav")
        noise(late, lead=0.05)
        self.assertAlmostEqual(swap.offset(self.old, late), 0.05, delta=0.0005)
        self.assertAlmostEqual(swap.offset(self.old, self.new), 0.0, delta=0.0005)
        other = os.path.join(self.src, "other.wav")
        noise(other, seed=2)
        self.assertIsNone(swap.offset(self.old, other))  # another recording: never lined up by chance

    def test_cues_and_grid_move_with_a_copy_that_starts_later(self):
        said = swap.replace(self.dir, self.src, self.old, self.new, measure=lambda a, b: 0.05)
        self.assertIn("moved +50 ms", said)
        self.assertEqual(swap.rows(self.dir)[0][:3], ["A - Song.wav", "A - Song (1).wav", "50.0"])
        edit = cueedit.pending(self.dir)["A - Song (1).wav"]
        self.assertEqual(edit["cues"]["hot:A"], {"ms": 1050, "name": "Drop"})
        self.assertEqual(edit["cues"]["hot:B"]["ms"], 9050)
        g = gridedit.load(self.dir)["A - Song (1).wav"]
        self.assertAlmostEqual(g["bpm"], 120.0)
        was = swap.grid_of(self.dir, "A - Song.wav")[1]  # (rekordbox's clock: the decks' beat lag included)
        self.assertAlmostEqual(g["ms"] % 500, (was + 50) % 500, delta=0.5)  # the beat lines 50 ms later

    def test_a_copy_that_starts_together_keeps_the_grid_its_rows_have(self):
        said = swap.replace(self.dir, self.src, self.old, self.new, measure=lambda a, b: 0.0)
        self.assertIn("kept", said)
        self.assertNotIn("A - Song (1).wav", gridedit.load(self.dir))  # the deck rows' own grid follows the file
        self.assertEqual(cueedit.pending(self.dir)["A - Song (1).wav"]["cues"]["hot:A"]["ms"], 1000)

    def test_his_own_grid_moves_to_the_new_file(self):
        gridedit.put(self.dir, "A - Song.wav", 121.0, 300.0, was=(120.0, 500.0))
        swap.replace(self.dir, self.src, self.old, self.new, measure=lambda a, b: -0.02)
        edits = gridedit.load(self.dir)
        self.assertNotIn("A - Song.wav", edits)
        self.assertAlmostEqual(edits["A - Song (1).wav"]["ms"] % (60000 / 121), 280.0 % (60000 / 121), delta=0.5)

    def test_copies_that_cannot_be_lined_up_keep_cues_where_they_were(self):
        said = swap.replace(self.dir, self.src, self.old, self.new, measure=lambda a, b: None)
        self.assertIn("couldn't be lined up", said)
        self.assertEqual(swap.rows(self.dir)[0][2], "")
        self.assertEqual(cueedit.pending(self.dir)["A - Song (1).wav"]["cues"]["hot:A"]["ms"], 1000)

    def test_every_record_follows_the_swap_once_the_old_file_is_gone(self):
        swap.replace(self.dir, self.src, self.old, self.new, measure=lambda a, b: 0.0)
        self.assertNotIn("A - Song (1).wav", dj.follow(self.dir, self.src))  # (old still there: not yet)
        os.remove(self.old)
        self.assertEqual(dj.follow(self.dir, self.src).get("A - Song (1).wav"), "A - Song.wav")
        swap.replace(self.dir, self.src, self.old, self.new, measure=lambda a, b: 0.0)
        self.assertEqual(len(swap.rows(self.dir)), 1)  # noted once


class Damaged(unittest.TestCase):
    """A song that doesn't play through: the health check asks Soulseek for a good copy, dj.better swaps it in."""

    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.dir, self.src = os.path.join(self.t, "app"), os.path.join(self.t, "music")
        os.makedirs(self.dir), os.makedirs(self.src)
        self.bad = os.path.join(self.src, "A - Song.mp3")
        with open(self.bad, "wb") as f:
            f.write(b"\xff\xfb" + os.urandom(1500))
        with open(os.path.join(self.dir, "soulseek.tsv"), "w") as f:
            f.write(f"https://soundcloud.com/a/song\tA - Song\t{self.bad}\n")
        self.trashed = []
        for p in (mock.patch.object(soulseek, "trash", self.trash),
                  mock.patch.object(health, "MASTER", os.path.join(self.t, "no-master.db"))):
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        shutil.rmtree(self.t, ignore_errors=True)

    def trash(self, d, path, why=""):
        to = os.path.join(self.t, "Trash", os.path.basename(path))
        os.makedirs(os.path.dirname(to), exist_ok=True)
        shutil.move(path, to)
        self.trashed.append(path)
        return to

    def test_the_health_check_asks_for_a_good_copy_once(self):
        with mock.patch.object(soulseek, "lengths", lambda d: {"https://soundcloud.com/a/song": 201.0}):
            out = health.run(self.dir, self.src, os.path.join(self.t, "Volumes"), rb_open=False, workers=2,
                             master_db=os.path.join(self.t, "no-master.db"))
            health.run(self.dir, self.src, os.path.join(self.t, "Volumes"), rb_open=False, workers=2,
                       master_db=os.path.join(self.t, "no-master.db"))
        self.assertEqual(out["items"][0]["fix"], "fixable")
        self.assertIn("good copy", out["items"][0]["what"])
        rows = friend.wanted(self.dir)
        self.assertEqual(rows, [["A - Song", "better:A - Song.mp3", swap.DAMAGED, "201", "", "", "A - Song.mp3", ""]])
        self.assertEqual(soulseek.to_get(self.dir)[-1][:2], ("better:A - Song.mp3", "A - Song"))
        self.assertTrue(os.path.exists(self.bad))  # kept to play until the good one is in
        self.assertEqual(self.trashed, [])

    def test_a_look_only_run_asks_for_nothing(self):
        out = health.run(self.dir, self.src, os.path.join(self.t, "Volumes"), rb_open=False, read_only=True,
                         workers=2, master_db=os.path.join(self.t, "no-master.db"))
        self.assertEqual(out["items"][0]["fix"], "yours")
        self.assertEqual(friend.wanted(self.dir), [])

    def arrive(self, good=True):
        friend.save_wanted(self.dir, [["A - Song", "better:A - Song.mp3", swap.DAMAGED, "8", "", "", "A - Song.mp3", ""]])
        new = os.path.join(self.src, "A - Song (1).wav")
        if good:
            noise(new)
        else:
            with open(new, "wb") as f:
                f.write(b"RIFF" + os.urandom(3000))
        with open(os.path.join(self.dir, "soulseek.tsv"), "a") as f:
            f.write(f"better:A - Song.mp3\tA - Song\t{new}\n")
        return new

    def test_the_good_copy_takes_its_place_cues_kept_old_one_to_the_trash_and_off_the_usb(self):
        with open(os.path.join(self.dir, "cues-state.json"), "w") as f:
            json.dump({"tracks": {"A - Song.mp3": {"truth": {"hot:A": {"ms": 1000}}}}}, f)
        new = self.arrive()
        with mock.patch.object(swap, "measure", lambda a, b: None):
            dj.better(self.dir, self.src)
        self.assertEqual(self.trashed, [self.bad])
        self.assertEqual(friend.wanted(self.dir), [])
        self.assertIn(self.bad, read(os.path.join(self.dir, soulseek.USB_THROWN)))
        self.assertEqual(swap.rows(self.dir)[0][:2], ["A - Song.mp3", "A - Song (1).wav"])
        self.assertIn("hot:A", cueedit.pending(self.dir)["A - Song (1).wav"]["cues"])
        self.assertEqual(dj.follow(self.dir, self.src).get("A - Song (1).wav"), "A - Song.mp3")
        self.assertTrue(os.path.exists(new))

    def test_a_good_flac_that_becomes_an_aiff_takes_every_record_from_the_mp3(self):
        """mp3 (damaged) -> the good FLAC (dj.better) -> its AIFF (dj.convert, before any deck run saw the FLAC)."""
        for name, data in (("dj-analysis.json", {"A - Song.mp3": {"bpm": 124}}),
                           ("dj-tempo.json", {"A - Song.mp3": {"grid": {"bpm": 124.0, "first": 0.2, "bar": 0,
                                                                        "lead": 0.0, "from": "rekordbox"}}}),
                           ("dj-written.json", {"rekordbox": {"A - Song.mp3": "House"}}),
                           ("cues-state.json", {"tracks": {"A - Song.mp3": {"truth": {"hot:A": {"ms": 1000}}}}})):
            with open(os.path.join(self.dir, name), "w") as f:
                json.dump(data, f)
        friend.save_wanted(self.dir, [["A - Song", "better:A - Song.mp3", swap.DAMAGED, "8", "", "", "A - Song.mp3", ""]])
        flac = os.path.join(self.src, "A - Song.flac")
        noise(flac)
        with open(os.path.join(self.dir, "soulseek.tsv"), "a") as f:
            f.write(f"better:A - Song.mp3\tA - Song\t{flac}\n")
        with mock.patch.object(swap, "offset", lambda a, b: 0.05), mock.patch.object(health, "decode", lambda p: ""):
            dj.better(self.dir, self.src)
        self.assertIn("A - Song.flac", cueedit.pending(self.dir))
        aiff = os.path.join(self.src, "A - Song.aiff")  # (what aiff.py does: the FLAC to the Trash, noted)
        shutil.move(flac, aiff)
        with open(os.path.join(self.dir, "dj-converted.tsv"), "a") as f:
            f.write("A - Song.flac\tA - Song.aiff\n")
        was = dj.follow(self.dir, self.src)
        self.assertEqual(was.get("A - Song.aiff"), "A - Song.mp3")  # (the decks' rows of the MP3 follow)
        load = lambda n: json.load(open(os.path.join(self.dir, n)))
        self.assertIn("A - Song.aiff", load("dj-analysis.json"))
        self.assertIn("A - Song.aiff", load("dj-tempo.json"))
        self.assertEqual(load("dj-written.json")["rekordbox"], {"A - Song.aiff": "House"})
        shift = float(swap.rows(self.dir)[0][2])  # (the MP3's own start trim taken off the 50 ms)
        self.assertEqual(cueedit.pending(self.dir)["A - Song.aiff"]["cues"]["hot:A"]["ms"], round(1000 + shift))
        self.assertNotIn("A - Song.flac", cueedit.pending(self.dir))
        self.assertIn("A - Song.aiff", gridedit.load(self.dir))

    def test_a_copy_that_does_not_play_through_either_is_thrown_back_and_looked_for_again(self):
        new = self.arrive(good=False)
        dj.better(self.dir, self.src)
        self.assertEqual(self.trashed, [new])
        self.assertTrue(os.path.exists(self.bad))
        self.assertEqual(len(friend.wanted(self.dir)), 1)
        self.assertNotIn("better:A - Song.mp3", {g[0] for g in soulseek.load_got(self.dir)})
        self.assertIn("better:A - Song.mp3", read(os.path.join(self.dir, soulseek.WRONG)))
        self.assertEqual(swap.rows(self.dir), [])


if __name__ == "__main__":
    unittest.main()
