"""The sync's listing is swapped in whole (tobuy.py --keep): never half a playlist while a sync runs."""
import json, os, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))


def row(i, title):
    return json.dumps({"id": i, "webpage_url": f"https://soundcloud.com/a/{title}", "title": title, "genre": "Dubstep"})


class Keep(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, name, text):
        with open(os.path.join(self.dir, name), "w") as f:
            f.write(text)

    def keep(self):
        p = lambda n: os.path.join(self.dir, n)
        subprocess.run([sys.executable, os.path.join(HERE, "tobuy.py"), "--keep", p(".playlist"), p(".archive-have"),
                        p(".listing"), p(".listing.part")], check=True)
        with open(p(".listing")) as f:
            return [json.loads(l)["id"] for l in f if l.strip()]

    def test_the_new_pass_replaces_the_last_one_whole(self):
        self.put(".playlist", "1 u1\n2 u2\n3 u3\n")
        self.put(".archive-have", "soundcloud 3\n")
        self.put(".listing", row(1, "old") + "\n" + row(2, "two") + "\n" + row(3, "three") + "\n" + row(9, "gone") + "\n")
        self.put(".listing.part", row(1, "new") + "\n")
        # 1 from this pass; 2 refused this time and 3 (got: its original is here, so yt-dlp skipped it) keep their
        # last rows, so both stay in their playlist on the decks; 9 left the playlist
        self.assertEqual(self.keep(), [1, 2, 3])
        with open(os.path.join(self.dir, ".listing")) as f:
            self.assertIn('"new"', f.read())

    def test_a_pass_that_listed_nothing_keeps_the_last_rows(self):
        self.put(".playlist", "1 u1\n2 u2\n")
        self.put(".archive-have", "")
        self.put(".listing", row(1, "one") + "\n" + row(2, "two") + "\n")
        self.put(".listing.part", "")
        self.assertEqual(self.keep(), [1, 2])

    def test_a_pass_that_cut_short_keeps_every_track_still_in_the_playlist(self):
        """Dec 15: a playlist fell from 222 songs to 140 on the decks for a run that read a listing filled only part way."""
        self.put(".playlist", "".join(f"{i} u{i}\n" for i in range(1, 223)))
        self.put(".archive-have", "")
        self.put(".listing", "".join(row(i, f"t{i}") + "\n" for i in range(1, 223)))
        self.put(".listing.part", "".join(row(i, f"t{i}") + "\n" for i in range(1, 141)))
        self.assertEqual(sorted(self.keep()), list(range(1, 223)))

    def test_when_the_playlist_itself_couldnt_be_read_no_row_is_dropped(self):
        self.put(".playlist", "")  # (the flat list of the playlist failed this pass)
        self.put(".archive-have", "")
        self.put(".listing", row(1, "one") + "\n" + row(2, "two") + "\n")
        self.put(".listing.part", row(1, "one") + "\n")
        self.assertEqual(self.keep(), [1, 2])

    def test_one_row_per_track(self):
        self.put(".playlist", "1 u1\n2 u2\n")
        self.put(".archive-have", "")
        self.put(".listing", row(2, "two") + "\n" + row(2, "two again") + "\n")
        self.put(".listing.part", row(1, "one") + "\n")
        self.assertEqual(self.keep(), [1, 2])

    def test_the_sync_writes_only_the_working_copy_until_the_end(self):
        with open(os.path.join(HERE, "sync.sh")) as f:
            s = f.read()
        before = s[:s.index("tobuy.py\" --keep")]
        self.assertNotIn('"$DIR/.listing" ', before.replace('"$DIR/.listing" "$DIR/.listing.part"', ""))
        self.assertNotIn(': >"$DIR/.listing"', s)


if __name__ == "__main__":
    unittest.main()
