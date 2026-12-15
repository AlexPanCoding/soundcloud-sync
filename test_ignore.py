"""Checks for "Don't get this song" (ignore.py, app.song_do "ignore", the filters in tobuy.py, playlists.py, liked.py
and soulseek.py, and rekordbox's forget queue in dj.py). Standard library only:

    python3 -m unittest test_ignore

Everything happens in a temp folder that stands in for the app's folder, the music folder and your home (so the
Trash is a temp one too). Nothing of yours is touched, and nothing goes online."""
import json, os, re, shutil, subprocess, sys, tempfile, unittest
from unittest import mock

import app, dj, friend, ignore, soulseek

HERE = os.path.dirname(os.path.abspath(__file__))
LINK = "https://soundcloud.com/user-414484235/discovered-lands"


class Keys(unittest.TestCase):
    def test_one_spelling_per_song(self):
        k = "soundcloud.com/user-414484235/discovered-lands"
        for s in (LINK, LINK + "/", LINK + "?si=abc&utm_source=x", "http://www.soundcloud.com/User-414484235/Discovered-Lands",
                  "https://m.soundcloud.com/user-414484235/discovered-lands#t=1:00", "soundcloud.com/user-414484235/discovered-lands"):
            self.assertEqual(ignore.key(s), k, s)
        sp = "open.spotify.com/track/4uLU6hMCjMI75M1A2tKUQC"
        for s in ("https://open.spotify.com/track/4uLU6hMCjMI75M1A2tKUQC", "https://open.spotify.com/intl-de/track/4uLU6hMCjMI75M1A2tKUQC?si=x",
                  "spotify:track:4uLU6hMCjMI75M1A2tKUQC"):
            self.assertEqual(ignore.key(s), sp, s)
        self.assertNotEqual(ignore.key("https://open.spotify.com/track/4ulu6hmcjmi75m1a2tkuqc"), sp)  # ids are case-sensitive
        self.assertEqual(ignore.key("https://music.apple.com/us/album/x/123?i=456&l=en"), "music.apple.com/us/album/x/123?i=456")
        self.assertEqual(ignore.key(""), "")
        self.assertEqual(ignore.key("not a link"), "")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.dir, self.music, self.home = (os.path.join(self.tmp, n) for n in ("app", "music", "home"))
        for d in (self.dir, self.music, self.home):
            os.makedirs(d)
        self.env = mock.patch.dict(os.environ, {"HOME": self.home})
        self.env.start()
        self.patches = [mock.patch.object(app, k, v) for k, v in
                        (("DIR", self.dir), ("OUT", self.music), ("SLSK", self.music), ("dj_run", lambda wait=0: None))]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.env.stop()
        shutil.rmtree(self.tmp)

    def write(self, name, text):
        with open(os.path.join(self.dir, name), "w") as f:
            f.write(text)

    def read(self, name):
        try:
            with open(os.path.join(self.dir, name)) as f:
                return f.read()
        except OSError:
            return ""

    def put(self, rel, data=b"ID3" + b"\0" * 2000):
        p = os.path.join(self.music, rel)
        with open(p, "wb") as f:
            f.write(data)
        return p


class List(Base):
    def test_add_prunes_and_undo(self):
        self.write("to-buy.tsv", f"Kaine - Discovered Lands\t{LINK}\t\t2054\nOther - Song\thttps://soundcloud.com/o/s\t\t200\n")
        self.write("better.tsv", f"Kaine - Discovered Lands\t{LINK}/\t\t2054\n")
        self.assertTrue(ignore.add(self.dir, LINK + "?si=1", "Kaine - Discovered Lands"))
        self.assertTrue(ignore.add(self.dir, LINK, "again"))  # once only
        self.assertEqual(len(ignore.load(self.dir)), 1)
        self.assertNotIn("discovered-lands", self.read("to-buy.tsv"))
        self.assertIn("Other - Song", self.read("to-buy.tsv"))
        self.assertEqual(self.read("better.tsv"), "")
        self.assertTrue(ignore.remove(self.dir, ignore.ident(ignore.load(self.dir)[0])))
        self.assertEqual(ignore.load(self.dir), [])
        self.assertFalse(ignore.add(self.dir, "", ""))

    def test_name_only_matches_a_name_not_a_link(self):
        ignore.add(self.dir, "", "Some Artist - Some Song")
        ig = ignore.Ignored(self.dir)
        self.assertTrue(ig.has("", "some artist – some song"))
        self.assertFalse(ig.has("https://soundcloud.com/x/y", "Other"))
        self.assertTrue(ignore.remove(self.dir, "name:someartistsomesong"))

    def test_ytfilter_skips_the_link_only(self):
        self.assertEqual(ignore.ytfilter(self.dir), "")
        ignore.add(self.dir, LINK)
        ignore.add(self.dir, "https://open.spotify.com/track/4uLU6hMCjMI75M1A2tKUQC")  # not SoundCloud: not in it
        f = ignore.ytfilter(self.dir)
        self.assertIn("discovered\\-lands", f)
        self.assertNotIn("spotify", f)
        self.assertEqual(subprocess.run([sys.executable, os.path.join(HERE, "ignore.py"), "ytfilter", self.dir],
                                        capture_output=True, text=True).stdout.strip(), f)


class Filters(Base):
    def test_tobuy_leaves_it_off(self):
        ignore.add(self.dir, LINK)
        listing = "\n".join(json.dumps(t) for t in [
            {"id": 1, "webpage_url": LINK, "uploader": "Kaine", "title": "Discovered Lands", "duration": 2054},
            {"id": 2, "webpage_url": "https://soundcloud.com/o/s", "uploader": "Other", "title": "Song", "duration": 200}])
        out = os.path.join(self.dir, "to-buy.tsv")
        subprocess.run([sys.executable, os.path.join(HERE, "tobuy.py"), os.path.join(self.dir, ".archive-have"), out],
                       input=listing, text=True, check=True, cwd=self.dir)
        self.assertNotIn("discovered-lands", self.read("to-buy.tsv"))
        self.assertIn("https://soundcloud.com/o/s", self.read("to-buy.tsv"))

    def test_unread_never_asks_for_it_again(self):
        ignore.add(self.dir, LINK)
        self.write(".playlist", f"1 {LINK}\n2 https://soundcloud.com/o/s\n")
        self.write(".archive-have", "")
        self.write(".listing", "")
        r = subprocess.run([sys.executable, os.path.join(HERE, "tobuy.py"), "--unread", os.path.join(self.dir, ".playlist"),
                            os.path.join(self.dir, ".archive-have"), os.path.join(self.dir, ".listing")],
                           capture_output=True, text=True, check=True)
        self.assertEqual(r.stdout.split(), ["https://soundcloud.com/o/s"])

    def test_soulseek_never_looks_for_it(self):
        self.write("to-buy.tsv", f"Kaine - Discovered Lands\t{LINK}\t\t2054\nOther - Song\thttps://soundcloud.com/o/s\t\t200\n")
        ignore.add(self.dir, "", "nothing")  # the list is there, but this song isn't on it yet
        self.assertIn(LINK, [r[0] for r in soulseek.to_get(self.dir)])
        with open(os.path.join(self.dir, ignore.FILE), "w") as f:  # added by hand, to-get list not pruned
            json.dump([{"link": LINK, "key": ignore.key(LINK), "name": ""}], f)
        self.assertEqual([r[0] for r in soulseek.to_get(self.dir)], ["https://soundcloud.com/o/s"])


    def test_a_search_already_on_keeps_nothing(self):
        slsk = os.path.join(self.tmp, "slsk")
        os.makedirs(slsk)
        p = self.put("Kaine - Discovered Lands.flac")
        other = self.put("Other - Song.flac")
        self.write("soulseek.csv", "Artist,Title,Length\nKaine,Discovered Lands,2054\nOther,Song,200\n")
        ignore.add(self.dir, LINK, "Kaine - Discovered Lands")  # pressed while sockseek was searching
        done = {("kaine", "discovered lands"): p, ("other", "song"): other}
        self.assertEqual(soulseek.late_ignored(self.dir, done, []), [p])
        self.assertEqual(soulseek.late_ignored(self.dir, done, [[LINK, "x", p]]), [])  # one already kept stays


class Names(Base):
    def test_any_script(self):
        self.assertEqual(ignore.fold("Café – Ébène!"), "cafeebene")
        self.assertTrue(ignore.fold("坂本龍一 - 戦場のメリークリスマス"))
        self.put("坂本龍一 - 戦メリ.mp3")
        self.assertIsNone(app.song_do({"file": "坂本龍一 - 戦メリ.mp3", "do": "ignore"}))
        self.assertTrue(ignore.Ignored(self.dir).has("", "坂本龍一 - 戦メリ"))

    def test_said_when_it_cant_go_on_the_list(self):
        self.put("!!!.mp3")
        self.assertIsNotNone(app.song_do({"file": "!!!.mp3", "do": "ignore"}))

    def test_ampersand_never_breaks_the_filter(self):
        ignore.add(self.dir, "https://soundcloud.com/a/b&c", "x")
        ignore.add(self.dir, "https://soundcloud.com/a/d", "y")
        self.assertNotIn("&", ignore.ytfilter(self.dir))
        self.assertIn("/a/d", ignore.ytfilter(self.dir))

    def test_no_better_copy_once_ignored(self):
        p = self.put("A - B.mp3")
        self.write("to-buy.tsv", "Q - R\tbetter:Q.mp3\t\t200\n")  # another song's better copy came back
        self.write(friend.BETTER, "A - B\tbetter:A - B.mp3\t\t200\tA\tB\tA - B.mp3\t\n")
        app.song_do({"file": "A - B.mp3", "do": "ignore"})
        self.assertFalse([r for r in friend.wanted(self.dir) if r[6] == "A - B.mp3"])


class Menu(Base):
    def test_dont_get_this_song(self):
        p = self.put("Kaine - Discovered Lands.mp3")
        soulseek.save_got(self.dir, [[LINK, "Kaine - Discovered Lands", p]])
        self.assertIsNone(app.song_do({"file": "Kaine - Discovered Lands.mp3", "do": "ignore"}))
        self.assertFalse(os.path.exists(p))
        self.assertTrue(os.listdir(os.path.join(self.home, ".Trash")))  # the Trash, never rm
        self.assertIn(p, self.read(soulseek.USB_THROWN))  # its USB copy goes too
        self.assertEqual(dj.forgotten(self.dir), [p])  # and rekordbox on the Mac, once it's closed
        rows = ignore.load(self.dir)
        self.assertEqual([r["key"] for r in rows], [ignore.key(LINK)])

    def test_by_name_when_no_link_is_known(self):
        self.put("Somebody - Mystery.mp3")
        self.assertIsNone(app.song_do({"file": "Somebody - Mystery.mp3", "do": "ignore"}))
        self.assertTrue(ignore.Ignored(self.dir).has("", "Somebody - Mystery"))

    def test_a_song_still_to_get_by_its_link(self):
        self.write("to-buy.tsv", f"Kaine - Discovered Lands\t{LINK}\t\t2054\n")
        self.assertIsNone(app.song_do({"link": LINK, "name": "Kaine - Discovered Lands", "do": "ignore"}))
        self.assertEqual(self.read("to-buy.tsv"), "")
        self.assertIsNotNone(app.song_do({"link": "nope", "do": "ignore"}))

    def test_delete_also_queues_rekordbox(self):
        p = self.put("Song A.mp3")
        self.assertIsNone(app.song_do({"file": "Song A.mp3", "do": "delete"}))
        self.assertEqual(dj.forgotten(self.dir), [p])
        self.assertEqual(ignore.load(self.dir), [])  # Delete alone doesn't ignore


class Forget(Base):
    def run_rb(self, out, rc=0):
        asked = []

        def fake(cmd, input, **kw):
            asked.append(json.loads(input))
            return subprocess.CompletedProcess(cmd, rc, out, "")
        with mock.patch.object(dj, "PY", sys.executable), mock.patch.object(dj.subprocess, "run", fake), \
                mock.patch.object(dj, "log", lambda *a: None):
            dj.rekordbox(self.dir, self.music, [], [])
        return asked[0]

    def test_queue_stays_while_rekordbox_is_open(self):
        dj.forget(self.dir, "/x/a.mp3")
        job = self.run_rb("rekordbox is open, so its library was left alone; it catches up when you close it\n")
        self.assertEqual(job["forget"], ["/x/a.mp3"])
        self.assertEqual(dj.forgotten(self.dir), ["/x/a.mp3"])
        self.run_rb("", rc=1)  # a problem: kept for next time
        self.assertEqual(dj.forgotten(self.dir), ["/x/a.mp3"])
        self.run_rb("1 tracks in the library; 1 thrown-out song taken out\n")
        self.assertEqual(dj.forgotten(self.dir), [])


class StaysGone(Base):
    """A song deleted everywhere (or Remove from Mac, or "Don't get this song") never comes back: not from a synced
    playlist it's still in, not from another upload or source of the same song, not from a friend's USB."""

    def deleted(self):
        p = self.put("Kaine - Discovered Lands.mp3")
        with mock.patch.object(app, "link_of", lambda f, p: LINK):
            self.assertIsNone(app.song_do({"file": os.path.basename(p), "do": "all"}))
        return p

    def test_still_in_a_synced_playlist(self):
        self.deleted()
        f = ignore.ytfilter(self.dir)  # what the sync hands yt-dlp: the playlist's entry for it doesn't pass
        pat = re.search(r"!~= '(.*)'$", f).group(1)
        self.assertTrue(re.search(pat, LINK))
        self.assertTrue(re.search(pat, LINK + "?in=someone/sets/a-playlist"))
        self.assertFalse(re.search(pat, "https://soundcloud.com/user-414484235/discovered-lands-2"))
        # the to-get list (from the playlist, Spotify Liked Songs or a friend's list) leaves it off
        self.write("to-buy.tsv", f"Kaine - Discovered Lands\t{LINK}\t\t2054\n")
        ignore.prune(self.dir)
        self.assertEqual(self.read("to-buy.tsv"), "")

    def test_same_song_from_another_source(self):
        self.deleted()
        ig = ignore.Ignored(self.dir)
        self.assertTrue(ig.has("https://open.spotify.com/track/abc", "KAINE – Discovered Lands"))  # by artist and title
        self.assertFalse(ig.has("https://soundcloud.com/x/y", "Discovered Lands"))  # a bare title is never enough
        ignore.add(self.dir, "https://soundcloud.com/a/b", "Just A Title")
        self.assertFalse(ignore.Ignored(self.dir).has("", "Just A Title"))

    def test_a_re_upload_that_came_in_anyway_goes_to_the_trash(self):
        self.deleted()
        rows = ignore.load(self.dir)
        rows[0]["when"] = "2020-01-01 00:00"
        ignore.save(self.dir, rows)
        back = self.put("Kaine - Discovered Lands.wav")  # another upload of it, downloaded by the next sync
        keep = self.put("Kaine - Discovered Lands (VIP).mp3")
        self.assertEqual(ignore.sweep(self.dir, self.music), [back])
        self.assertFalse(os.path.exists(back))
        self.assertTrue(os.path.isfile(keep))
        self.assertTrue(any("Discovered Lands" in f for f in os.listdir(os.path.join(self.home, ".Trash"))))

    def test_a_file_from_before_stays(self):
        ignore.add(self.dir, LINK, "Kaine - Discovered Lands")
        p = self.put("Kaine - Discovered Lands.mp3")
        rows = ignore.load(self.dir)
        rows[0]["when"] = "2999-01-01 00:00"  # put on the list after this file came
        ignore.save(self.dir, rows)
        self.assertEqual(ignore.sweep(self.dir, self.music), [])
        self.assertTrue(os.path.isfile(p))

    def test_restore_brings_the_file_back(self):
        p = self.deleted()
        r = ignore.load(self.dir)[0]
        self.assertIsNone(app.dj_post("/api/dj/unignore", {"id": ignore.ident(r)}))
        self.assertTrue(os.path.isfile(p))
        self.assertEqual(ignore.load(self.dir), [])

    def test_not_copied_in_from_a_friends_usb(self):
        self.deleted()
        vols = os.path.join(self.tmp, "Volumes")
        stick = os.path.join(vols, "Friend", "Music")
        os.makedirs(stick)
        for n in ("Kaine - Discovered Lands.mp3", "Other - Song.mp3"):
            with open(os.path.join(stick, n), "wb") as f:
                f.write(b"ID3" + b"\0" * 3000)
        with mock.patch.dict(os.environ, {"VOLUMES": vols}):
            ids = [i for i, _, _, _ in friend.pick(self.dir, "Friend")[0]]
            n = friend.copy(self.dir, self.music, "Friend", ids)
        self.assertEqual((n["copied"], n["thrown"]), (1, 1), n)
        self.assertEqual(sorted(os.listdir(self.music)), ["Other - Song.mp3"])


if __name__ == "__main__":
    unittest.main()
