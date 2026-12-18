"""Fixes from Codex's look at #184: a remix's maker joined from short words or from words that only say what kind of
version it is ("Kay Tra Nada", "Club Mix", "Tech House") is never another maker's name (same_maker()), joined runs
in a long name or tag are only built as long as the name looked for (has_all()), and the last USB taken out lets go
of its songs at the page's regular look, which no longer asks /api/dj/usbs then (friend.py, app.dj_state):

    python3 -m unittest test_codex_search4

Temp folders only: VOLUMES points into one, nothing under /Volumes is read or written, and no search runs."""
import inspect, os, shutil, tempfile, time, tracemalloc, unittest
from unittest import mock

import app, friend, soulseek
from test_searchname import song


class Version(unittest.TestCase):
    """judge(), not stood in for, with the same length: is the file the playlist's version?"""
    def setUp(self):
        self.d = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d)
        self.p = song(self.d, "Toxic.mp3")
        for p in (mock.patch.object(soulseek, "inside", return_value=(185.0, "", "")),
                  mock.patch.object(soulseek, "damaged", return_value=False)):
            p.start()
            self.addCleanup(p.stop)

    def judge(self, name, remote):
        return soulseek.judge(self.p, name, 185, remote, sound=False)

    def test_short_words_never_join_into_a_maker(self):
        """Three words or more join only when each has 4 letters or more, as has_all(): "Kay Tra Nada" isn't
        "Kaytranada"."""
        self.assertTrue(self.judge("Britney Spears - Toxic (Kaytranada Remix)", "Music\\Toxic (Kay Tra Nada Remix).mp3")
                        .startswith("another version"))
        self.assertTrue(self.judge("Britney Spears - Toxic (Kay Tra Nada Remix)", "Music\\Toxic (Kaytranada Remix).mp3")
                        .startswith("another version"))
        self.assertFalse(soulseek.same_maker("Toxic (So Me Body Remix)", "Toxic (Somebody Remix)"))

    def test_kind_of_version_words_never_join_into_a_maker(self):
        """"Club Mix", "Tech House", "Radio Edit" joined say what kind of version, not who made it."""
        self.assertTrue(self.judge("Song - Toxic (Kryd ClubMix Remix)", "Music\\Toxic (Other Club Mix Remix).mp3")
                        .startswith("another version"))
        self.assertTrue(self.judge("Song - Toxic (Kryd TechHouse Remix)", "Music\\Toxic (Other Tech House Remix).mp3")
                        .startswith("another version"))
        self.assertFalse(soulseek.same_maker("Toxic (Kryd ClubMix Remix)", "Toxic (Other Club Mix Remix)"))
        self.assertFalse(soulseek.same_maker("Toxic (Other Club Mix Remix)", "Toxic (Kryd ClubMix Remix)"))
        self.assertFalse(soulseek.same_maker("Toxic (Kryd TechHouse Edit)", "Toxic (Other Tech House Edit)"))
        self.assertFalse(soulseek.same_maker("Toxic (Kryd RadioEdit Remix)", "Toxic (Other Radio Edit)"))

    def test_a_maker_written_joined_is_still_the_same_version(self):
        self.assertEqual(self.judge("Britney Spears - Toxic (DJ Snake Remix)", "Music\\Toxic (DJSnake Remix).mp3"), "")
        self.assertEqual(self.judge("Avicii - Levels (Swedish House Mafia Remix)",
                                    "Music\\Levels (SwedishHouseMafia Remix).mp3"), "")
        self.assertTrue(soulseek.same_maker("Toxic (Swedish House Mafia Club Remix)", "Toxic (SwedishHouseMafia Remix)"))
        self.assertTrue(soulseek.same_maker("Toxic (SwedishHouseMafia Remix)", "Toxic (Swedish House Mafia Club Remix)"))


class LongText(unittest.TestCase):
    """A peer's path or a file's tags can be any length: has_all() only joins runs as long as the name it looks
    for, never every run of a long tag."""
    LONG = " ".join(f"word{i:03d}" for i in range(300))

    def test_a_long_tag_stays_small(self):
        tracemalloc.start()
        try:
            start = time.time()
            self.assertFalse(soulseek.named_on("Swedish House Mafia", [self.LONG]))
            self.assertFalse(soulseek.titled("Heart Beat Song", [self.LONG, self.LONG + " more"]))
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertLess(peak, 5_000_000)
        self.assertLess(time.time() - start, 5)

    def test_names_inside_a_long_tag_still_match(self):
        self.assertTrue(soulseek.named_on("SwedishHouseMafia", [self.LONG + " Swedish House Mafia " + self.LONG]))
        self.assertTrue(soulseek.titled("HeartBeatSong", [self.LONG + " Heart Beat Song"]))
        self.assertFalse(soulseek.titled("HeartBeatSong", [self.LONG + " Heart Beat Songs"]))


class LastUsbOut(unittest.TestCase):
    """The page asks /api/dj/usbs (scan()) only while a USB is plugged in (dj.html): its regular look at the state
    (app.dj_state, "others") is what lets go of the songs of the last USB taken out."""
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.dir, self.vols = os.path.join(self.tmp, "app"), os.path.join(self.tmp, "Volumes")
        os.makedirs(self.dir)
        for usb in ("Friend", "Other"):
            os.makedirs(os.path.join(self.vols, usb, "House"))
            with open(os.path.join(self.vols, usb, "House", "Artist - Song.mp3"), "wb") as f:
                f.write(b"ID3" + b"\0" * 3000)
        for p in (mock.patch.dict(os.environ, {"VOLUMES": self.vols}), mock.patch.object(friend, "SPARE", 0),
                  mock.patch.dict(friend._songs, clear=True)):
            p.start()
            self.addCleanup(p.stop)

    def test_the_page_never_asks_for_usbs_with_none_plugged_in(self):
        page = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "dj.html"), encoding="utf-8").read()
        self.assertIn("if (plugged) lookUsbs(); else usbs = null;", page)

    def test_the_state_says_whats_plugged_in_through_plugged_in(self):
        self.assertIn('"others": friend.plugged_in(DIR)', inspect.getsource(app.dj_state))

    def test_the_last_usb_taken_out_lets_go_of_its_songs(self):
        with mock.patch.object(friend, "volumes", lambda d="": ["Friend", "Other"]):
            friend.scan(self.dir, self.tmp)
        self.assertEqual(len(friend._songs), 2)
        with mock.patch.object(friend, "volumes", lambda d="": ["Other"]):
            self.assertEqual(friend.plugged_in(self.dir), ["Other"])
        self.assertEqual([k[1] for k in friend._songs], [os.path.join(self.vols, "Other")])
        with mock.patch.object(friend, "volumes", lambda d="": []):
            self.assertEqual(friend.plugged_in(self.dir), [])
        self.assertEqual(friend._songs, {})

    def test_the_look_never_waits_for_a_usb_being_read(self):
        with mock.patch.object(friend, "volumes", lambda d="": ["Friend"]):
            friend.scan(self.dir, self.tmp)
        with friend._songs_lock, mock.patch.object(friend, "volumes", lambda d="": []):
            self.assertEqual(friend.plugged_in(self.dir), [])  # (would hang here)
        self.assertEqual(len(friend._songs), 1)
        with mock.patch.object(friend, "volumes", lambda d="": []):
            friend.plugged_in(self.dir)
        self.assertEqual(friend._songs, {})

    def test_a_usb_still_plugged_in_keeps_its_songs(self):
        with mock.patch.object(friend, "volumes", lambda d="": ["Friend"]):
            friend.scan(self.dir, self.tmp)
            friend.plugged_in(self.dir)
        self.assertEqual(len(friend._songs), 1)


if __name__ == "__main__":
    unittest.main()
