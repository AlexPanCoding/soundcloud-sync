"""A SoundCloud playlist list on the decks never loses songs it still has (keeplists.py), and no song moves between
folders on the USB while rekordbox is open (layout.arrange, dj.place).

Dec 15: a playlist went from 222 songs to 140 on a USB for a run that read a listing cut short; songs were filed into
new folders on the USB while rekordbox had its library open, so rekordbox listed songs that weren't there.
Every test runs on temp folders with HOME pointed at one, with a made-up user's library: his own playlist names, his
own stick's name, nothing of any one user's."""
import json, os, shutil, tempfile, unittest, wave
from unittest import mock

import dj, friend, genres, keeplists, layout, liked

UP = "Nova Reyes"
PL, PL2 = "Late Night Set", "Sunday Warmup ✨"  # (a made-up user's SoundCloud playlists)
STICK = "DJSTICK 64"


def wav(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with wave.open(path, "wb") as w:
        w.setnchannels(2), w.setsampwidth(2), w.setframerate(44100)
        w.writeframes(b"\0" * 4410)


def url(i):
    return f"https://soundcloud.com/maker/track-{i}"


def row(i, playlist=PL):
    return json.dumps({"id": str(1000 + i), "webpage_url": url(i), "uploader": UP, "title": f"Track {i}",
                       "genre": "Dubstep", "playlist_title": playlist, "playlist_index": i})


class Base(unittest.TestCase):
    N = 20

    def setUp(self):
        self.home, self.d, self.src = tempfile.mkdtemp(), tempfile.mkdtemp(), tempfile.mkdtemp()
        for p in (self.home, self.d, self.src):
            self.addCleanup(shutil.rmtree, p, True)
        env = mock.patch.dict(os.environ, {"HOME": self.home})
        env.start()
        self.addCleanup(env.stop)
        self.rels = [f"{UP} - Track {i}.wav" for i in range(1, self.N + 1)]
        for rel in self.rels:
            wav(os.path.join(self.src, rel))
        self.put("safety-ok.tsv", "".join(r + "\n" for r in self.rels))
        self.put(dj.CACHE, json.dumps({r: {"length": 0.1} for r in self.rels}))
        self.playlist(range(1, self.N + 1))
        self.listing(range(1, self.N + 1))
        self.said = []

    def put(self, name, text):
        with open(os.path.join(self.d, name), "w") as f:
            f.write(text)

    def playlist(self, ids):
        self.put(".playlist", "".join(f"{1000 + i} {url(i)}\n" for i in ids))

    def listing(self, ids, two=()):
        self.put(".listing", "".join(row(i) + "\n" for i in ids) + "".join(row(i, PL2) + "\n" for i in two))

    def run_once(self):
        """What dj.once does for the lists: the library, the lists, the guard. Returns {list name: [rel]}."""
        songs = dj.library(self.d, self.src)
        lists = dj.playlists(songs, genres.load(self.d), friend.load(self.d)["lists"], layout.load(self.d)["other"],
                             liked.folder(self.d))
        deck = [s for s in songs if s["rel"] != self.rels[-1]]  # (one song taken off the USB)
        deck_lists = dj.playlists(deck, genres.load(self.d), friend.load(self.d)["lists"],
                                  layout.load(self.d)["other"], liked.folder(self.d))
        lists, (deck_lists,) = keeplists.hold(self.d, self.src, songs, lists, [(deck_lists, deck)], dj.SOUNDCLOUD,
                                              rows=dj.listing(self.d), say=self.said.append)
        self.deck = {n: [s["rel"] for s in items] for n, items in deck_lists}
        return {n: [s["rel"] for s in items] for n, items in lists}


class Restore(Base):
    """Rule 1: a song whose file is here and whose link is still in the playlist keeps its last row."""

    def test_a_listing_cut_short_takes_no_song_out_of_its_playlist(self):
        self.assertEqual(len(self.run_once()[PL]), self.N)
        self.listing(range(1, 13))  # a run that read the listing 12 rows in
        got = self.run_once()
        self.assertEqual(got[PL], self.rels)  # all 20, in the playlist's order
        self.assertEqual(self.said, [])  # (nothing to hold: every song kept its row)
        self.assertEqual(len(self.deck[PL]), self.N - 1)  # the song taken off the USB stays off it
        s = {x["rel"]: x for x in dj.library(self.d, self.src)}[self.rels[-1]]
        self.assertEqual((s["url"], s["playlist"], s["sc_genre"]), (url(self.N), PL, "Dubstep"))

    def test_a_song_that_left_the_playlist_leaves_its_list(self):
        self.run_once()
        self.playlist(range(2, self.N + 1))  # track 1 taken out of the playlist on SoundCloud
        self.listing(range(2, self.N + 1))
        got = self.run_once()
        self.assertNotIn(self.rels[0], got[PL])
        self.assertEqual(len(got[PL]), self.N - 1)
        self.assertEqual(self.said, [])

    def test_no_row_comes_back_for_a_link_another_file_has_now(self):
        pairs = {"new.wav": {"url": url(1), "playlist": PL}}
        keeplists.save(self.d, {self.rels[0]: {"row": json.loads(json.dumps({"url": url(1), "id": "1001",
                                                                             "playlist": PL})), "in": [PL]}})
        self.assertEqual(keeplists.restore(self.d, [self.rels[0], "new.wav"], pairs), [])
        self.assertNotIn(self.rels[0], pairs)


class Hold(Base):
    """Rule 2: a list that would lose more than a tenth of its songs in one run keeps its last membership."""

    def test_a_list_that_would_shrink_is_held_and_said_once(self):
        self.run_once()
        self.listing(range(1, 13))
        self.put(".playlist", "")  # the playlist's own list couldn't be read either: no row can come back
        got = self.run_once()
        self.assertEqual(got[PL], self.rels)  # held: every song it had
        self.assertEqual(len(self.deck[PL]), self.N - 1)  # (on the USB too, still without the one taken off)
        self.assertEqual(len(self.said), 1)
        self.assertTrue(self.said[0].startswith(f'LIST PROBLEM: "{PL}" would lose 8 of its 20 songs'))
        self.run_once()  # the same again: said once, not every run
        self.assertEqual(len(self.said), 1)
        self.playlist(range(1, self.N + 1))  # the next full sync
        self.listing(range(1, self.N + 1))
        self.assertEqual(self.run_once()[PL], self.rels)
        self.assertEqual(self.said[1:], [f'lists: "{PL}" is back in step (no longer held)'])

    def test_a_list_dropped_whole_is_put_back(self):
        self.run_once()
        self.listing([])
        self.put(".playlist", "")
        got = self.run_once()
        self.assertEqual(got.get(PL), self.rels)
        self.assertIn("LIST PROBLEM", self.said[0])

    def test_a_small_change_goes_through(self):
        self.run_once()
        self.listing(range(1, self.N))  # one song of 20 (5%) without a row and no playlist list to check by
        self.put(".playlist", "")
        got = self.run_once()
        self.assertEqual(len(got[PL]), self.N - 1)
        self.assertEqual(self.said, [])

    def test_deleted_files_leave_their_list(self):
        self.run_once()
        for rel in self.rels[:10]:  # half the files gone from the Mac
            os.rename(os.path.join(self.src, rel), os.path.join(self.home, os.path.basename(rel)))
        got = self.run_once()
        self.assertEqual(got[PL], self.rels[10:])
        self.assertEqual(self.said, [])

    def test_every_playlist_and_the_all_playlists_list_are_guarded(self):
        """Two playlists of his: the one cut short is held, the other goes through; so does the list of both."""
        self.listing(range(1, 11), two=range(11, self.N + 1))
        first = self.run_once()
        self.assertEqual((len(first[PL]), len(first[PL2]), len(first[dj.SOUNDCLOUD])), (10, 10, self.N))
        self.listing(range(1, 11), two=range(11, 14))  # his second playlist's rows cut short
        self.put(".playlist", "")
        got = self.run_once()
        self.assertEqual(got[PL2], first[PL2])
        self.assertEqual(got[PL], first[PL])
        self.assertEqual(sorted(got[dj.SOUNDCLOUD]), sorted(first[dj.SOUNDCLOUD]))
        self.assertTrue(any(f'"{PL2}" would lose 7 of its 10' in m for m in self.said))
        self.assertFalse(any(f'"{PL}" would' in m for m in self.said))
        self.assertEqual(sorted(self.deck[PL2]), sorted(r for r in first[PL2] if r != self.rels[-1]))  # every deck

    def test_a_look_only_shows_the_hold_and_changes_nothing(self):
        self.run_once()
        self.listing(range(1, 13))
        self.put(".playlist", "")
        mem = dj.read(self.d, keeplists.FILE)
        songs = dj.library(self.d, self.src)
        lists = keeplists.hold(self.d, self.src, songs, dj.playlists(songs, genres.load(self.d)), [], dj.SOUNDCLOUD,
                               save_it=False, say=self.said.append)[0]
        self.assertEqual([s["rel"] for s in dict(lists)[PL]], self.rels)
        self.assertEqual((dj.read(self.d, keeplists.FILE), self.said), (mem, []))

    def test_the_guard_never_stops_the_run_silently(self):
        with open(os.path.join(dj.__file__)) as f:
            src = f.read()
        i = src.index("keeplists.hold(")
        self.assertIn('LIST PROBLEM: the check that keeps playlists from shrinking stopped', src[i:i + 600])


class RekordboxOpen(unittest.TestCase):
    """While rekordbox is open no song moves between folders on the USB: the move waits until it closes."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = os.path.join(self.tmp.name, "app")
        self.stick = os.path.join(self.tmp.name, STICK)
        self.crate = os.path.join(self.stick, "SoundCloud Sync")
        os.makedirs(self.dir)
        for rel in ("a.mp3", "b.mp3"):
            p = os.path.join(self.crate, "EDM", rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as f:
                f.write(b"\xff\xfb" + b"x" * 2000)
        os.makedirs(os.path.join(self.crate, "REST"), exist_ok=True)
        with open(os.path.join(self.crate, "REST", "b.mp3"), "wb") as f:  # a second copy in another folder
            f.write(b"\xff\xfb" + b"x" * 2000)
        self.songs = [{"rel": "a.mp3", "genres": ["Pop"]}, {"rel": "b.mp3", "genres": ["Dubstep"]}]
        self.cfg = dict(layout.load(self.dir), mode="group")

    def files(self):
        return sorted(os.path.relpath(os.path.join(r, f), self.crate) for r, _, fs in os.walk(self.crate) for f in fs)

    def test_arrange_moves_nothing_while_held(self):
        before = self.files()
        held = []
        moved, stuck, twice, at = layout.arrange(self.crate, self.songs, self.cfg, held=held)
        self.assertEqual(self.files(), before)  # nothing moved, no copy taken off
        self.assertEqual((moved, stuck, twice), (0, 0, 0))
        self.assertEqual(held, ["a.mp3"])  # (a Pop song belongs outside EDM)
        self.assertEqual(at["a.mp3"], os.path.join("EDM", "a.mp3"))  # the decks' rows keep pointing where it is
        layout.arrange(self.crate, self.songs, self.cfg)  # rekordbox closed: it moves
        self.assertNotIn(os.path.join("EDM", "a.mp3"), self.files())

    def place(self, rb):
        real = layout.arrange
        with mock.patch.object(dj.fold, "folder", lambda *a, **k: self.crate), \
                mock.patch.object(dj.layout, "load", lambda *a, **k: self.cfg), \
                mock.patch.object(dj.layout, "arrange", lambda dest, songs, cfg, d=None, held=None:
                                  real(dest, songs, cfg, held=held)):  # (these copies count as The Crate's own)
            dj.place(self.dir, [dict(s) for s in self.songs], self.stick, STICK, file=True, rb=rb)
        return dj.read(self.dir, "dj.log").splitlines()

    def test_place_holds_while_rekordbox_is_open_and_says_so_once(self):
        before = self.files()
        log = self.place(True)
        self.assertEqual(self.files(), before)
        self.assertEqual(len(log), 1)
        self.assertIn(f'USB "{STICK}": 1 song waits to move into its folder until rekordbox is closed', log[0])
        self.assertEqual(self.place(True), log)  # said once, not every run
        log = self.place(False)  # closed: it moves now
        self.assertNotEqual(self.files(), before)
        self.assertNotIn("rekordbox", log[-1])

    def test_place_asks_whether_rekordbox_is_open(self):
        with mock.patch.object(dj, "rb_open", return_value=True) as asked:
            self.place(None)
        asked.assert_called_once()


if __name__ == "__main__":
    unittest.main()
