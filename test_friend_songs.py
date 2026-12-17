"""Copy from another USB, song by song: the page lists every song on it once, a search and ticks pick some, and only
those are copied (friend.py, app.dj_post). Playlist and folder ticks still work beside them. The other USB is only
read. Standard library only:

    python3 -m unittest test_friend_songs

The USBs are folders in a temp dir (VOLUMES points there); nothing under /Volumes is touched."""
import json, os, shutil, tempfile, unittest
from unittest import mock

import app, friend


def snapshot(base):
    """Every file under a folder with its size and time: the other USB must come out of a copy exactly as it went in."""
    out = {}
    for at, _, files in os.walk(base):
        for f in files:
            p = os.path.join(at, f)
            out[os.path.relpath(p, base)] = (os.path.getsize(p), os.path.getmtime(p))
    return out


class Songs(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.dir, self.music, self.vols = (os.path.join(self.tmp, n) for n in ("app", "music", "Volumes"))
        os.makedirs(self.dir)
        self.stick = os.path.join(self.vols, "Friend")
        for rel in ("House/Kaine - Lands.mp3", "House/Mija - Crowd.mp3", "Trap/Rl Grime - Core.mp3", "Loose.mp3"):
            os.makedirs(os.path.dirname(os.path.join(self.stick, rel)), exist_ok=True)
            with open(os.path.join(self.stick, rel), "wb") as f:
                f.write(b"ID3" + rel.encode() + b"\0" * 3000)
        self.env = mock.patch.dict(os.environ, {"VOLUMES": self.vols})
        self.env.start()
        spare = mock.patch.object(friend, "SPARE", 0)  # (3 KB songs: not this Mac's free space)
        spare.start()
        self.addCleanup(spare.stop)

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(self.tmp)

    def listed(self):
        with mock.patch.object(friend, "volumes", lambda d="": ["Friend"]):
            return {s["name"]: s["id"] for s in friend.songs(self.dir, "Friend", n=1000)["songs"]}

    def test_the_page_gets_counts_then_only_the_songs_it_shows(self):
        """A friend's USB with thousands of songs: the look at what's plugged in sends counts, never every song, and
        each page of the list is asked for by itself (searched, n at a time; every id only for Select all)."""
        u = next(u for u in friend.scan(self.dir, self.music)["usbs"] if u["usb"] == "Friend")
        self.assertEqual((u["songs"], u["outside"]), (4, 4))
        self.assertNotIn("Kaine", json.dumps(friend.scan(self.dir, self.music)))
        with mock.patch.object(friend, "volumes", lambda d="": ["Friend"]):
            two = friend.songs(self.dir, "Friend", n=2)
            self.assertEqual((two["total"], [t["name"] for t in two["songs"]]), (4, ["Kaine - Lands", "Loose"]))
            self.assertNotIn("ids", two)
            found = friend.songs(self.dir, "Friend", "CROWD mija", ids=True)
            self.assertEqual([t["name"] for t in found["songs"]], ["Mija - Crowd"])
            self.assertEqual([i for i, _, _ in found["ids"]], [found["songs"][0]["id"]])
            self.assertEqual(friend.songs(self.dir, "Gone")["total"], 0)  # (only a USB plugged in now)

    def test_every_song_is_listed_once_by_name(self):
        songs = self.listed()
        self.assertEqual(sorted(songs), ["Kaine - Lands", "Loose", "Mija - Crowd", "Rl Grime - Core"])
        self.assertTrue(all(i.startswith("song:") and len(i) == 15 for i in songs.values()))

    def test_only_the_ticked_songs_are_copied_and_the_usb_is_only_read(self):
        before, songs = snapshot(self.stick), self.listed()
        n = friend.copy(self.dir, self.music, "Friend", [songs["Kaine - Lands"], songs["Rl Grime - Core"]])
        self.assertEqual(n["copied"], 2, n)
        self.assertEqual(sorted(os.listdir(self.music)), ["Kaine - Lands.mp3", "Rl Grime - Core.mp3"])
        self.assertEqual(friend.load(self.dir)["lists"], {})  # single songs make no playlist
        self.assertEqual(snapshot(self.stick), before)

    def test_songs_and_a_folder_together_and_nothing_twice(self):
        songs = self.listed()
        n = friend.copy(self.dir, self.music, "Friend", ["dir:House", songs["Kaine - Lands"], songs["Loose"]])
        self.assertEqual(n["copied"], 3, n)
        self.assertEqual(sorted(os.listdir(self.music)), ["Kaine - Lands.mp3", "Loose.mp3", "Mija - Crowd.mp3"])
        self.assertEqual(list(friend.load(self.dir)["lists"]), ["House (Friend)"])  # the folder tick still a playlist

    def test_a_song_id_not_on_the_usb_copies_nothing(self):
        self.assertEqual(friend.copy(self.dir, self.music, "Friend", ["song:0123456789"]), "Nothing to copy there.")
        self.assertFalse(os.path.isdir(self.music) and os.listdir(self.music))

    def test_rekordbox_songs_go_by_artist_and_title(self):
        lib = {"name": "Friend", "lists": [[7, "Peak", 0, 0]], "members": {"7": ["1", "2"]}, "cues": {},
               "tracks": {str(i): {"path": "/" + p, "size": 3010, "kind": 1, "kbps": 320, "length": 200, "bpm": 0,
                                   "key": "", "anlz": "", "title": t, "artist": a}
                          for i, p, t, a in ((1, "House/Kaine - Lands.mp3", "Lands", "Kaine"),
                                             (2, "House/Mija - Crowd.mp3", "Crowd", "Mija"),
                                             (3, "Loose.mp3", "Loose", ""))}}
        with mock.patch.object(friend, "library_of", lambda d, v: lib):
            songs = self.listed()
            self.assertEqual(sorted(songs), ["Kaine - Lands", "Loose", "Mija - Crowd", "Rl Grime - Core"])  # (its folders too)
            n = friend.copy(self.dir, self.music, "Friend", ["rb:7", songs["Loose"]])
        self.assertEqual(n["copied"], 3, n)
        rec = friend.load(self.dir)["lists"]
        self.assertEqual(sorted(rec["Peak (Friend)"]["rels"]), ["Kaine - Lands.mp3", "Mija - Crowd.mp3"])

    def test_a_song_in_rekordbox_ticked_alone_keeps_its_cues_and_loose_ones_stay_outside_everything(self):
        """A song both in rekordbox and in a folder, ticked by itself, comes with rekordbox's tempo, key and cues.
        Loose songs beside the library aren't in "Everything on it": the page still offers them one by one."""
        lib = {"name": "Friend", "lists": [], "members": {}, "cues": {"1": [{"ms": 1000}]},
               "tracks": {"1": {"path": "/House/Kaine - Lands.mp3", "size": 3030, "kind": 1, "kbps": 320, "length": 200,
                                "bpm": 128, "key": "8A", "anlz": "", "title": "Lands", "artist": "Kaine"}}}
        with mock.patch.object(friend, "library_of", lambda d, v: lib):
            u = next(u for u in friend.scan(self.dir, self.music)["usbs"] if u["usb"] == "Friend")
            self.assertEqual((u["songs"], u["outside"]), (4, 3))
            with mock.patch.object(friend, "volumes", lambda d="": ["Friend"]):
                outside = [s["name"] for s in friend.songs(self.dir, "Friend", outside=True)["songs"]]
            self.assertEqual(outside, ["Loose", "Mija - Crowd", "Rl Grime - Core"])
            sid = self.listed()["Kaine - Lands"]
            got, _, _ = friend.pick(self.dir, "Friend", ["dir:House", sid])
        one = next(tracks for i, _, tracks, _ in got if i == "songs")
        self.assertEqual((one[0]["bpm"], one[0]["key"], one[0]["cues"]), (128, "8A", [{"ms": 1000}]))


class Page(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.patches = [mock.patch.object(app, "DIR", self.tmp), mock.patch.object(friend, "volumes", lambda d="": ["Friend"]),
                        mock.patch.object(friend, "progress", lambda d: {"usb": "Friend"})]  # stops right after the checks
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        shutil.rmtree(self.tmp)

    def test_song_ticks_are_checked(self):
        ok = "A copy from another USB is still running."  # (got past the checks)
        self.assertEqual(app.dj_post("/api/dj/copy", {"usb": "Friend", "lists": ["song:0123456789", "rb:3"]}), ok)
        self.assertEqual(app.dj_post("/api/dj/copy", {"usb": "Friend", "lists": ["song:../../etc"]}), "Tick what to copy first.")
        self.assertEqual(app.dj_post("/api/dj/copy", {"usb": "Friend", "lists": ["song:%010x" % i for i in range(10001)]}),
                         "Up to 10,000 songs at a time: tick a playlist or folder for more.")
        self.assertIn("isn't plugged in", app.dj_post("/api/dj/copy", {"usb": "Gone", "lists": ["song:0123456789"]}))

    def test_the_page_sends_song_ids(self):
        page = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "dj.html"), encoding="utf-8").read()
        self.assertIn("lists: [...picked.map(l => l.id), ...one.map(([id]) => id)]", page)
        self.assertIn("fetch('/api/dj/usbs/songs?' + new URLSearchParams(", page)  # (one page of songs at a time)
        self.assertIn("if (!await post('/api/dj/copy', body))", page)
        self.assertIn("const picked = all ? [every, ...u.lists.filter(l => l.kind !== 'playlist' && l !== every && ticked.has(l.id))]", page)  # the ticks stay when it is refused
        self.assertIn("'Select all'", page)


if __name__ == "__main__":
    unittest.main()
