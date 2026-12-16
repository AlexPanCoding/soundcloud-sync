"""Checks for the Undo of "Don't get this song" and "Wrong or bad file" (skipped.py, app.unskip, the Skipped tab).
Standard library only:

    python3 -m unittest test_skipped

Everything happens in a temp folder that stands in for the app's folder, the music folder and your home (so the
Trash is a temp one too). Nothing of yours is touched."""
import json, os, shutil, tempfile, unittest
from unittest import mock

import app, ignore, skipped, soulseek

A, B = "https://soundcloud.com/x/song-a", "https://soundcloud.com/x/song-b"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.dir, self.music, self.home = (os.path.join(self.tmp, n) for n in ("app", "music", "home"))
        for d in (self.dir, self.music, self.home):
            os.makedirs(d)
        self.env = mock.patch.dict(os.environ, {"HOME": self.home})
        self.env.start()
        self.runs = []
        self.patches = [mock.patch.object(app, k, v) for k, v in
                        (("DIR", self.dir), ("OUT", self.music), ("SLSK", self.music),
                         ("dj_run", lambda wait=0: self.runs.append("dj")),
                         ("search_again", lambda *a, **k: self.runs.append("search")))]
        self.patches.append(mock.patch.object(soulseek, "inside", lambda p: (200.0, 0)))
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.env.stop()
        shutil.rmtree(self.tmp)

    def put(self, rel, data=b"ID3" + b"\0" * 2000):
        p = os.path.join(self.music, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)
        return p

    def lines(self, name):
        try:
            with open(os.path.join(self.dir, name)) as f:
                return f.read().splitlines()
        except OSError:
            return []

    def write(self, name, lines):
        with open(os.path.join(self.dir, name), "w") as f:
            f.write("".join(l + "\n" for l in lines))

    def trash(self):
        return os.listdir(os.path.join(self.home, ".Trash"))

    def one(self, kind):
        rows = [r for r in skipped.listing(self.dir, self.music) if r["kind"] == kind]
        self.assertEqual(len(rows), 1, rows)
        return rows[0]


class DontGet(Base):
    def test_undo_puts_the_song_back_where_it_was_once(self):
        self.write("to-buy.tsv", ["Artist - Song A\t" + A + "\tbandcamp\t201", "Artist - Song B\t" + B + "\t\t180"])
        self.assertIsNone(app.song_do({"link": A, "name": "Artist - Song A", "do": "ignore"}))
        self.assertEqual(self.lines("to-buy.tsv"), ["Artist - Song B\t" + B + "\t\t180"])
        r = self.one("skip")
        self.assertEqual((r["name"], r["link"]), ("Artist - Song A", A))
        self.assertIsNone(app.unskip(r["id"]))
        # its own line again (shop column and length kept), searched for at once
        self.assertIn("Artist - Song A\t" + A + "\tbandcamp\t201", self.lines("to-buy.tsv"))
        self.assertEqual(ignore.load(self.dir), [])
        self.assertEqual(self.runs, ["search"])
        self.assertEqual(app.unskip(r["id"]), "That's already undone.")  # a second press adds nothing
        self.assertEqual(len(self.lines("to-buy.tsv")), 2)

    def test_old_row_without_a_kept_line_gets_a_plain_one(self):
        ignore.save(self.dir, [{"link": A, "key": ignore.key(A), "name": "Artist - Song A", "file": "", "when": "2026-12-01 10:00"}])
        r = self.one("skip")
        self.assertIsNone(app.unskip(r["id"]))
        self.assertEqual([l.split("\t")[:2] for l in self.lines("to-buy.tsv")], [["Artist - Song A", A]])

    def test_a_song_got_since_is_not_put_on_the_list(self):
        self.write("to-buy.tsv", ["Artist - Song A\t" + A + "\t\t201"])
        app.song_do({"link": A, "name": "Artist - Song A", "do": "ignore"})
        soulseek.save_got(self.dir, [[A, "Artist - Song A", self.put("Song A.flac")]])
        self.assertIsNone(app.unskip(self.one("skip")["id"]))
        self.assertEqual(self.lines("to-buy.tsv"), [])

    def test_bare_id_from_options_on_dj_still_works(self):
        app.song_do({"link": A, "name": "Artist - Song A", "do": "ignore"})
        self.assertIsNone(app.unskip(ignore.key(A)))
        self.assertEqual(ignore.load(self.dir), [])


    def test_a_file_on_the_mac_comes_back_from_the_trash(self):
        song = self.put("Artist - Song A.flac")
        soulseek.save_got(self.dir, [[A, "Artist - Song A", song]])
        with mock.patch.object(app, "link_of", lambda f, p: A), mock.patch.object(app.dj, "forget", lambda *a: None), \
                mock.patch.object(app.dj, "unforget", lambda *a: self.runs.append("unforget")):
            self.assertIsNone(app.song_do({"file": "Artist - Song A.flac", "do": "ignore"}))
            self.assertFalse(os.path.exists(song))
            self.assertEqual(len(self.lines(soulseek.USB_THROWN)), 1)
            self.assertIsNone(app.unskip(self.one("skip")["id"]))
        self.assertTrue(os.path.isfile(song))
        self.assertEqual(self.trash(), [])
        self.assertEqual(self.lines(soulseek.USB_THROWN), [])
        self.assertEqual(self.lines("to-buy.tsv"), [])
        self.assertEqual(self.runs[-2:], ["unforget", "dj"])
        self.assertEqual(soulseek.load_got(self.dir), [[A, "Artist - Song A", song]])  # still counts as got


class ThrowBack(Base):
    def test_soulseek_file_comes_back_with_its_record(self):
        song = self.put("Artist - Song A.flac")
        soulseek.save_got(self.dir, [[A, "Artist - Song A", song]])
        self.assertEqual(soulseek.bad(self.dir, self.music, "Artist - Song A.flac", ""), 1)
        self.assertFalse(os.path.exists(song))
        self.assertEqual([l.split("\t")[1] for l in self.lines("to-buy.tsv")], [A])
        self.assertEqual(len(self.lines(soulseek.USB_THROWN)), 1)
        r = self.one("thrown")
        self.assertEqual((r["name"], r["link"], r["file"]), ("Artist - Song A", A, "Artist - Song A.flac"))
        self.assertIsNone(app.unskip(r["id"]))
        self.assertTrue(os.path.isfile(song))
        self.assertEqual(self.trash(), [])
        self.assertEqual(soulseek.load_got(self.dir), [[A, "Artist - Song A", song]])
        self.assertEqual(self.lines("to-buy.tsv"), [])  # got: off the to-get list, no second copy looked for
        self.assertEqual(self.lines(soulseek.WRONG), [])  # that file and that person may be taken again
        self.assertEqual(self.lines(soulseek.USB_THROWN), [])  # its USB copy stays
        self.assertEqual(self.runs, ["dj"])
        self.assertEqual(skipped.listing(self.dir, self.music), [])
        self.assertEqual(app.unskip(r["id"]), "That's already undone.")

    def test_free_download_comes_back_and_its_link_may_be_used_again(self):
        song = self.put("Song B.mp3")
        self.write("free.tsv", [f"{B}\tArtist - Song B\t{song}"])
        self.assertEqual(soulseek.bad(self.dir, self.music, "Song B.mp3", ""), 1)
        self.assertEqual(self.lines("free.tsv"), [])
        tried = self.lines("free-tried.txt")
        self.assertIsNone(app.unskip(self.one("thrown")["id"]))
        self.assertTrue(os.path.isfile(song))
        self.assertEqual(self.lines("free.tsv"), [f"{B}\tArtist - Song B\t{song}"])
        self.assertEqual([l for l in self.lines("free-tried.txt") if l in tried], [])
        self.assertEqual(self.lines("to-buy.tsv"), [])

    def test_emptied_trash_means_it_is_looked_for_again(self):
        song = self.put("Artist - Song A.flac")
        soulseek.save_got(self.dir, [[A, "Artist - Song A", song]])
        soulseek.bad(self.dir, self.music, "Artist - Song A.flac", "")
        for f in self.trash():
            os.remove(os.path.join(self.home, ".Trash", f))
        self.assertIsNone(app.unskip(self.one("thrown")["id"]))
        self.assertFalse(os.path.exists(song))
        self.assertEqual([l.split("\t")[1] for l in self.lines("to-buy.tsv")], [A])  # still there, once
        self.assertEqual(self.lines(soulseek.WRONG), [])
        self.assertEqual(self.runs, ["search"])

    def test_a_new_file_in_its_place_is_never_written_over(self):
        song = self.put("Artist - Song A.flac")
        soulseek.save_got(self.dir, [[A, "Artist - Song A", song]])
        soulseek.bad(self.dir, self.music, "Artist - Song A.flac", "")
        self.put("Artist - Song A.flac", b"fLaC" + b"\1" * 3000)  # another copy came meanwhile
        self.assertIsNone(app.unskip(self.one("thrown")["id"]))
        with open(song, "rb") as f:
            self.assertTrue(f.read().startswith(b"fLaC"))
        self.assertEqual(len(self.trash()), 1)  # the thrown one stays in the Trash

    def test_the_artists_original_got_since_is_not_fetched_twice(self):
        song = self.put("Artist - Song A.flac")
        soulseek.save_got(self.dir, [[A, "Artist - Song A", song]])
        soulseek.bad(self.dir, self.music, "Artist - Song A.flac", "")
        # the nightly sync got the artist's own file and took the song off the to-get list
        self.write(".listing", [json.dumps({"webpage_url": A, "extractor_key": "Soundcloud", "id": "42"})])
        self.write("archive.txt", ["soundcloud 42"])
        self.write("to-buy.tsv", [])
        self.assertIsNone(app.unskip(self.one("thrown")["id"]))
        self.assertEqual(self.lines("to-buy.tsv"), [])
        self.assertEqual(self.runs, [])
        self.assertEqual(len(self.trash()), 1)  # the thrown copy stays in the Trash: no second copy

    def test_a_song_off_the_playlist_is_not_put_back(self):
        song = self.put("Artist - Song A.flac")
        soulseek.save_got(self.dir, [[A, "Artist - Song A", song]])
        soulseek.bad(self.dir, self.music, "Artist - Song A.flac", "")
        self.write("to-buy.tsv", [])  # the sync dropped it: gone from the playlist
        self.assertIsNone(app.unskip(self.one("thrown")["id"]))
        self.assertEqual(self.lines("to-buy.tsv"), [])
        self.assertEqual(self.runs, [])

    def test_a_better_copy_comes_back_and_leaves_better_tsv(self):
        link = "better:" + A
        song = self.put("Artist - Song A (slsk).flac")
        soulseek.save_got(self.dir, [[link, "Artist - Song A", song]])
        soulseek.bad(self.dir, self.music, "Artist - Song A (slsk).flac", "")
        # app.better_back: its row moves from the to-get list to better.tsv
        self.write("to-buy.tsv", [l for l in self.lines("to-buy.tsv") if link not in l])
        self.write(soulseek.BETTER, [f"Artist - Song A\t{link}\t\t200\t\t\told.mp3\t2026-12-15"])
        self.assertIsNone(app.unskip(self.one("thrown")["id"]))
        self.assertTrue(os.path.isfile(song))
        self.assertEqual(self.lines(soulseek.BETTER), [])
        self.assertEqual(self.lines("to-buy.tsv"), [])  # never on both lists

    def test_put_back_in_the_finder_counts_as_back(self):
        song = self.put("Artist - Song A.flac")
        soulseek.save_got(self.dir, [[A, "Artist - Song A", song]])
        soulseek.bad(self.dir, self.music, "Artist - Song A.flac", "")
        shutil.move(os.path.join(self.home, ".Trash", self.trash()[0]), song)
        self.assertIsNone(app.unskip(self.one("thrown")["id"]))
        self.assertEqual(soulseek.load_got(self.dir), [[A, "Artist - Song A", song]])
        self.assertEqual(self.lines("to-buy.tsv"), [])  # not looked for a second time
        self.assertEqual(self.runs, ["dj"])

    def test_check_throwbacks_are_not_listed(self):
        song = self.put("Artist - Song A.flac")
        soulseek.throw_back(self.dir, song, A, "check", "too short")
        self.assertEqual(skipped.listing(self.dir, self.music), [])


class DontGetHere(Base):
    def test_a_file_put_back_by_hand_gets_no_line(self):
        song = self.put("Artist - Song A.flac")
        self.write("to-buy.tsv", [])
        self.assertIsNone(app.song_do({"file": "Artist - Song A.flac", "link": A, "name": "Artist - Song A", "do": "ignore"}))
        self.assertFalse(os.path.exists(song))
        shutil.move(os.path.join(self.home, ".Trash", self.trash()[0]), song)
        self.runs.clear()
        self.assertIsNone(app.unskip(self.one("skip")["id"]))
        self.assertEqual(self.lines("to-buy.tsv"), [])
        self.assertEqual(ignore.load(self.dir), [])
        self.assertEqual(self.runs, [])


    def test_a_restore_that_fails_leaves_the_song_skipped(self):
        ignore.save(self.dir, [{"link": A, "key": ignore.key(A), "name": "Artist - Song A", "file": "", "when": "2026-12-15 10:00"}])
        rec = [{"where": "mac", "link": A, "name": "Artist - Song A", "rel": "Artist - Song A.flac"}]
        with mock.patch.object(app.removed, "load", lambda d: rec), \
             mock.patch.object(app, "unremove", lambda ident: "It couldn't come back."):
            self.assertEqual(app.unskip("ig:" + ignore.key(A)), "It couldn't come back.")
        self.assertEqual(len(ignore.load(self.dir)), 1)  # still skipped, its Undo still there
        self.assertEqual(self.lines("to-buy.tsv"), [])


class Listing(Base):
    def test_every_row_is_listed(self):
        ignore.save(self.dir, [{"link": f"{A}-{i}", "key": ignore.key(f"{A}-{i}"), "name": f"S{i}", "file": "",
                                "when": "2026-01-01 10:00"} for i in range(150)])
        self.assertEqual(len(skipped.listing(self.dir, self.music)), 150)


    def test_newest_first_with_names(self):
        ignore.save(self.dir, [{"link": A, "key": ignore.key(A), "name": "Old one", "file": "", "when": "2026-01-01 10:00"},
                               {"link": "", "key": "", "name": "No link", "file": "", "when": "2026-12-14 10:00"}])
        self.write(soulseek.WRONG, [f"{B}\t{int(__import__('time').time())}\t123\tpeer\tf.flac\tyou\twrong"])
        rows = skipped.listing(self.dir, self.music)
        self.assertEqual([r["kind"] for r in rows], ["thrown", "skip", "skip"])
        self.assertEqual(rows[0]["name"], "song b")  # from its link when nothing else names it
        self.assertEqual(rows[1]["id"], "ig:name:" + ignore.fold("No link"))

    def test_state_carries_the_list(self):
        app.song_do({"link": A, "name": "Artist - Song A", "do": "ignore"})
        self.assertEqual([r["link"] for r in app.state()["skipped"]], [A])


if __name__ == "__main__":
    unittest.main()
