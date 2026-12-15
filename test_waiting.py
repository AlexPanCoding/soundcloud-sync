"""What waits for rekordbox to close (waiting.py), its notice and the page's banner, and the app's watch that
finishes the USB when a DJ app closes and keeps its analysis whole while rekordbox is open. Run with:

    python3 -m unittest test_waiting"""
import fcntl, json, os, shutil, tempfile, time, unittest
from unittest import mock

import app, dj, waiting


class Notice(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.said = []
        self.say = lambda title, text: self.said.append((title, text))

    def test_one_notice_per_batch_then_usb_ready(self):
        waiting.put(self.d, "usb", 12)
        waiting.put(self.d, "cues", 3)
        self.assertEqual(waiting.told(self.d, True, say=self.say), "close")
        self.assertEqual(self.said, [("Close rekordbox to finish your USB", "12 songs waiting for waveforms and cues.")])
        for _ in range(3):  # every later run with the same songs waiting: said once only
            self.assertEqual(waiting.told(self.d, True, say=self.say), "")
        waiting.put(self.d, "usb", 9)  # (fewer: nothing new to say)
        self.assertEqual(waiting.told(self.d, True, say=self.say), "")
        waiting.put(self.d, "usb", 14)  # a new batch: said again
        self.assertEqual(waiting.told(self.d, True, say=self.say), "close")
        self.assertEqual(len(self.said), 2)
        waiting.put(self.d, "usb", 0)  # rekordbox closed, the run finished everything
        waiting.put(self.d, "cues", 0)
        self.assertEqual(waiting.told(self.d, False, say=self.say), "ready")
        self.assertEqual(self.said[-1][0], "USB ready")
        self.assertEqual(waiting.told(self.d, False, say=self.say), "")
        self.assertEqual(waiting.view(self.d, False), {})

    def test_nothing_waiting_says_nothing(self):
        waiting.put(self.d, "usb", 0)
        self.assertEqual(waiting.told(self.d, True, say=self.say), "")
        self.assertEqual(waiting.told(self.d, False, say=self.say), "")
        self.assertEqual(self.said, [])

    def test_closed_with_songs_still_waiting_says_nothing_yet(self):
        waiting.put(self.d, "usb", 2)
        waiting.told(self.d, True, say=self.say)
        self.assertEqual(waiting.told(self.d, False, say=self.say), "")  # (the run after close hasn't finished)
        self.assertEqual(len(self.said), 1)

    def test_usb_taken_out_clears_it_quietly(self):
        waiting.put(self.d, "usb", 4)
        waiting.told(self.d, True, say=self.say)
        self.assertEqual(waiting.told(self.d, True, plugged=False, say=self.say), "")
        self.assertEqual(waiting.view(self.d, True), {})
        self.assertEqual(len(self.said), 1)

    def test_banner_and_later(self):
        self.assertEqual(waiting.view(self.d, True), {})
        waiting.put(self.d, "usb", 1)
        self.assertEqual(waiting.view(self.d, True), {"songs": 1, "open": True,
                                                      "text": "1 song waiting for waveforms and cues."})
        waiting.later(self.d)
        self.assertEqual(waiting.view(self.d, True), {})  # Later: hidden ...
        waiting.put(self.d, "usb", 5)
        self.assertEqual(waiting.view(self.d, True)["songs"], 5)  # ... until more songs wait
        self.assertEqual(waiting.view(self.d, False)["open"], False)  # (closed: "Finishing your USB")

    def test_another_stick_or_a_step_that_did_not_run_waits_on_nothing(self):
        waiting.begin(self.d, "LEXAR")
        waiting.put(self.d, "usb", 12)
        waiting.put(self.d, "cues", 3)
        self.assertEqual(waiting.told(self.d, True, say=self.say), "close")
        waiting.begin(self.d, "LEXAR")
        waiting.put(self.d, "usb", 12)  # (cues switched off: that step didn't run)
        self.assertEqual(waiting.view(self.d, True)["songs"], 12)  # (no flicker while the run goes)
        waiting.told(self.d, True, say=self.say)
        self.assertEqual(waiting.load(self.d)["parts"], {"usb": 12})
        waiting.begin(self.d, "OLDSTICK")  # another stick, with only export.pdb: its step says nothing
        waiting.told(self.d, True, say=self.say)
        self.assertEqual(waiting.view(self.d, True), {})
        waiting.begin(self.d, "")  # (a stick held at the ask gate: nothing waits on rekordbox)
        self.assertEqual(waiting.load(self.d)["parts"], {})

    def test_a_broken_file_reads_as_nothing_waiting(self):
        with open(os.path.join(self.d, waiting.FILE), "w") as f:
            f.write("{not json")
        self.assertEqual(waiting.view(self.d, True), {})
        waiting.put(self.d, "usb", 2)
        self.assertEqual(waiting.view(self.d, True)["songs"], 2)


class Watch(unittest.TestCase):
    """app.py: a DJ app closing runs the decks' update at once; while rekordbox is open with the USB in, the USB's
    analysis files are kept whole a minute after its library last changed."""
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.stick = os.path.join(self.d, "Volumes", "LEXAR")
        os.makedirs(os.path.join(self.stick, "PIONEER", "rekordbox"))
        self.db = os.path.join(self.stick, "PIONEER", "rekordbox", "exportLibrary.db")
        with open(self.db, "wb") as f:
            f.write(b"x")
        with open(os.path.join(self.d, "usb.txt"), "w") as f:
            f.write("LEXAR")
        self.calls, self.later = [], 0
        for p in (mock.patch.object(app, "DIR", self.d), mock.patch.object(dj, "PY", __file__),
                  mock.patch.object(app.usb_ask, "ready", lambda d, s: True),
                  mock.patch.object(app.os.path, "isdir", lambda p: True if p == "/Volumes/LEXAR" else os.path.isdir(p)),
                  mock.patch.object(app.subprocess, "run", self.ran)):
            p.start()
            self.addCleanup(p.stop)
        real = os.path.join

        def join(*a):  # (/Volumes/LEXAR is the test's stick)
            return real(self.stick, *a[1:]) if a and a[0] == "/Volumes/LEXAR" else real(*a)
        p = mock.patch.object(app.os.path, "join", join)
        p.start()
        self.addCleanup(p.stop)

    def ran(self, cmd, **kw):
        self.calls.append(cmd)
        return mock.Mock(returncode=0, stderr="", stdout=json.dumps(
            {"said": "1 song’s analysis mended (waveform and cues show again)", "later": self.later}) + "\n")

    def age(self, secs):
        t = time.time() - secs
        os.utime(self.db, (t, t))

    def test_mends_once_a_minute_after_the_library_settles(self):
        seen = {}
        self.age(10)
        app.usb_mend(seen)
        self.assertEqual(self.calls, [])  # (rekordbox may still be writing)
        self.age(90)
        app.usb_mend(seen)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0][-1], "mend")
        app.usb_mend(seen)
        self.assertEqual(len(self.calls), 1)  # (nothing changed since)
        self.age(70)
        app.usb_mend(seen)
        self.assertEqual(len(self.calls), 2)
        with open(os.path.join(self.d, "dj.log")) as f:
            said = f.read()
        self.assertIn('rekordbox analysis on "LEXAR": 1 song’s analysis mended', said)
        self.assertNotIn('rekordbox on "', said)  # (a full run's line: rekordbox_closes and dj_problem read it)

    def test_a_song_left_for_later_is_looked_at_again_next_minute(self):
        seen = {}
        self.age(90)
        self.later = 1  # (its .DAT was written a few seconds after the library)
        app.usb_mend(seen)
        self.later = 0
        app.usb_mend(seen)
        app.usb_mend(seen)
        self.assertEqual(len(self.calls), 2)

    def test_not_while_a_run_is_going_or_the_usb_is_not_allowed(self):
        self.age(90)
        with open(os.path.join(self.d, ".dj.lock"), "a") as lock:  # a dj.py run going
            fcntl.flock(lock, fcntl.LOCK_EX)
            app.usb_mend({})
        with mock.patch.object(app.usb_ask, "ready", lambda d, s: False):
            app.usb_mend({})
        self.assertEqual(self.calls, [])

    def test_a_dj_app_closing_runs_the_update(self):
        runs, states = [], iter([{"rekordbox"}, {"rekordbox", "Engine DJ"}, {"rekordbox"}, set(), set()])

        def nap(_):
            if len(runs) >= 2:
                raise StopIteration
        with mock.patch.object(app, "apps_open", lambda: next(states)), \
                mock.patch.object(app, "dj_run", lambda w=0: runs.append(w)), \
                mock.patch.object(app, "usb_mend", lambda seen: None), mock.patch.object(app.time, "sleep", nap):
            with self.assertRaises(StopIteration):
                app.rekordbox_closes()
        self.assertEqual(runs, [5, 5])  # (Engine DJ closed, then rekordbox)


if __name__ == "__main__":
    unittest.main()
