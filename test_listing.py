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
        # 1 from this pass; 2 refused this time keeps its last row; 3 is got (its original is here); 9 left the playlist
        self.assertEqual(self.keep(), [1, 2])
        with open(os.path.join(self.dir, ".listing")) as f:
            self.assertIn('"new"', f.read())

    def test_a_pass_that_listed_nothing_keeps_the_last_rows(self):
        self.put(".playlist", "1 u1\n2 u2\n")
        self.put(".archive-have", "")
        self.put(".listing", row(1, "one") + "\n" + row(2, "two") + "\n")
        self.put(".listing.part", "")
        self.assertEqual(self.keep(), [1, 2])

    def test_the_sync_writes_only_the_working_copy_until_the_end(self):
        with open(os.path.join(HERE, "sync.sh")) as f:
            s = f.read()
        before = s[:s.index("tobuy.py\" --keep")]
        self.assertNotIn('"$DIR/.listing" ', before.replace('"$DIR/.listing" "$DIR/.listing.part"', ""))
        self.assertNotIn(': >"$DIR/.listing"', s)


if __name__ == "__main__":
    unittest.main()
