"""Checks for the other way a missed track is searched on Soulseek (soulseek.also, prepare, record):

    python3 -m unittest test_also

Temp folders stand in; the file check (soulseek.judge) and the tag reader (soulseek.inside) are replaced, so no
sound is decoded, nothing of yours is read or written and the real Trash is never touched."""
import csv, os, shutil, tempfile, time, unittest
from unittest import mock

import soulseek

LINK = "https://soundcloud.com/levity/toxic"


class Also(unittest.TestCase):
    def test_the_other_way(self):
        for (artist, title), want in [
                (("Britney Spears", "Toxic (Levity Pre-release Remix)"), ("Levity", "Toxic")),
                (("Wiz Khalifa x Juicy J", "Erryday (TAPE P FLIP)"), ("TAPE P", "Erryday")),
                (("BONES", "HDMI (Smoked Out By SativaMane)"), ("SativaMane", "HDMI")),
                (("Of The Tree’s", "Codeine Dreaming x Spanish Moss overeazy flip"),
                 ("overeazy", "Codeine Dreaming x Spanish Moss")),
                (("HerShe", "SWANGIN' (JADŪ282)"), ("HerShe", "SWANGIN'")),
                (("Hostage Situation", "Rodgy Dodgy"), None),
                (("Eurythmics", "Sweet Dreams (Are Made of This)"), None)]:
            self.assertEqual(soulseek.also(artist, title), want, title)


class Searched(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.music = os.path.join(self.d, "music")
        self.bin = os.path.join(self.d, "bin")
        os.makedirs(self.music)
        os.makedirs(self.bin)
        with open(os.path.join(self.d, "to-buy.tsv"), "w") as f:
            f.write(f"Levity - Britney Spears - Toxic (Levity Remix)\t{LINK}\t\t204\n"
                    "Someone - Plain Song\thttps://soundcloud.com/someone/plain\t\t200\n")
        moved = lambda d, p, word="thrown back": shutil.move(p, os.path.join(self.bin, os.path.basename(p)))
        self.patches = [mock.patch.object(soulseek, "trash", side_effect=moved),
                        mock.patch.object(soulseek, "check_all"), mock.patch.object(soulseek, "strays"),
                        mock.patch.object(soulseek, "suspects", return_value={})]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        shutil.rmtree(self.d)

    def searched(self):
        with open(os.path.join(self.d, "soulseek.csv"), newline="") as f:
            return [(r["Artist"], r["Title"]) for r in csv.DictReader(f)]

    def missed(self, link, q, n):
        with open(os.path.join(self.d, "soulseek-missed.tsv"), "w") as f:
            f.write(soulseek.SEARCH + f"{link}\t{q}\t{n}\t{int(time.time())}\n")

    def test_a_new_track_is_searched_its_own_way_only(self):
        soulseek.prepare(self.d, self.music)
        self.assertEqual(self.searched(), [("Britney Spears", "Toxic (Levity Remix)"), ("Someone", "Plain Song")])

    def test_a_missed_track_is_searched_the_other_way_at_once_then_waits(self):
        self.missed(LINK, "Britney Spears - Toxic (Levity Remix)", 7)  # missed just now: waiting its days
        soulseek.prepare(self.d, self.music)
        self.assertEqual(self.searched()[:2], [("Britney Spears", "Toxic (Levity Remix)"), ("Levity", "Toxic")])
        soulseek.prepare(self.d, self.music)  # tried that way once: back to waiting its days
        self.assertNotIn(("Levity", "Toxic"), self.searched())
        self.assertNotIn(("Britney Spears", "Toxic (Levity Remix)"), self.searched())

    def index(self, *rows):
        with open(os.path.join(self.music, ".index.sldl"), "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["filepath", "artist", "title", "state"])
            for path, artist, title in rows:
                with open(path, "wb") as g:
                    g.write(b"x" * 100)
                w.writerow([path, artist, title, "1"])
        with open(os.path.join(self.d, soulseek.ALSO), "w") as f:
            f.write(f"{LINK}\tLevity\tToxic\n")

    def got(self):
        return [g[2] for g in soulseek.load_got(self.d)]

    def test_found_the_other_way_with_the_maker_named_is_kept(self):
        p = os.path.join(self.music, "Levity - Toxic.flac")
        self.index((p, "Levity", "Toxic"))
        with mock.patch.object(soulseek, "judge", return_value=""), \
                mock.patch.object(soulseek, "inside", return_value=(204.0, "Britney Spears", "Toxic (Levity Remix)")):
            soulseek.record(self.d, self.music)
        self.assertEqual(self.got(), [p])
        self.assertNotIn(LINK, open(os.path.join(self.d, "to-buy.tsv")).read())

    def test_found_the_other_way_without_the_maker_is_thrown_back(self):
        # the original song, the same length: it never stands for the remix
        p = os.path.join(self.music, "Levity - Toxic.flac")
        self.index((p, "Levity", "Toxic"))
        with mock.patch.object(soulseek, "judge", return_value=""), \
                mock.patch.object(soulseek, "inside", return_value=(204.0, "Britney Spears", "Toxic")):
            soulseek.record(self.d, self.music)
        self.assertEqual(self.got(), [])
        self.assertFalse(os.path.exists(p))
        self.assertIn("Levity isn't named on it", open(os.path.join(self.d, soulseek.WRONG)).read())

    def test_found_both_ways_keeps_one(self):
        own = os.path.join(self.music, "Britney Spears - Toxic (Levity Remix).flac")
        alt = os.path.join(self.music, "Levity - Toxic.flac")
        self.index((own, "Britney Spears", "Toxic (Levity Remix)"), (alt, "Levity", "Toxic"))
        with mock.patch.object(soulseek, "judge", return_value=""), \
                mock.patch.object(soulseek, "inside", return_value=(204.0, "Britney Spears", "Toxic (Levity Remix)")):
            soulseek.record(self.d, self.music)
        self.assertEqual(self.got(), [own])
        self.assertFalse(os.path.exists(alt))
        self.assertTrue(os.path.exists(os.path.join(self.bin, "Levity - Toxic.flac")))


if __name__ == "__main__":
    unittest.main()
