"""dj.pair: a file got for a playlist track is paired by its record, wherever it came from (Soulseek, a free
download, or a copy already in the library that counts as the track), not by a guess at its title."""
import os
import tempfile
import unittest

import dj


class Pair(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = os.path.join(self.tmp.name, "app")
        self.src = os.path.join(self.tmp.name, "music")
        os.makedirs(os.path.join(self.src, "Spotify Liked Songs"))
        os.makedirs(self.dir)
        self.rows = [{"url": f"https://soundcloud.com/a/{i}", "uploader": "Up", "title": t}
                     for i, t in enumerate(("Some Long Title", "Another Long Song", "Third Long Track"))]

    def tearDown(self):
        self.tmp.cleanup()

    def file(self, rel):
        p = os.path.join(self.src, rel)
        open(p, "wb").close()
        return p

    def log(self, name, rows):
        with open(os.path.join(self.dir, name), "w") as f:
            f.writelines(f"{link}\t{n}\t{p}\n" for link, n, p in rows)

    def test_every_record_pairs_its_file(self):
        a = self.file("whatever one.flac")
        b = self.file("free thing.mp3")
        c = self.file(os.path.join("Spotify Liked Songs", "Someone Else - Third Long Track.mp3"))
        self.log("soulseek.tsv", [(self.rows[0]["url"], "x", a)])
        self.log("free.tsv", [(self.rows[1]["url"], "y", b)])
        self.log("library.tsv", [(self.rows[2]["url"], "z", c)])
        rels = ["whatever one.flac", "free thing.mp3", os.path.join("Spotify Liked Songs",
                                                                    "Someone Else - Third Long Track.mp3")]
        got = dj.pair(self.dir, self.src, rels, self.rows)
        self.assertEqual({r: got[r]["url"] for r in got}, dict(zip(rels, (r["url"] for r in self.rows))))

    def test_record_beats_a_title_guess(self):
        right = self.file("Liked - Some Long Title.mp3")
        self.file("Other - Some Long Title (Live).mp3")
        self.log("library.tsv", [(self.rows[0]["url"], "z", right)])
        got = dj.pair(self.dir, self.src, ["Liked - Some Long Title.mp3", "Other - Some Long Title (Live).mp3"],
                      self.rows)
        self.assertEqual(got["Liked - Some Long Title.mp3"]["url"], self.rows[0]["url"])
        self.assertNotIn("Other - Some Long Title (Live).mp3", got)


if __name__ == "__main__":
    unittest.main()
