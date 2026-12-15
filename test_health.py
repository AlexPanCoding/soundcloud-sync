"""The health check (health.py), on scratch folders only: the real music folder, USB, Trash and rekordbox are never
touched. Run in the analyser's Python (it plays songs through with ffmpeg when the Mac has it, else afinfo)."""
import json, os, shutil, struct, tempfile, unittest, wave
from unittest import mock

import cues, health, usbcopy


def song(path, secs=1, tone=0):
    with wave.open(path, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(8000)
        w.writeframes(b"".join(struct.pack("<h", (i * (37 + tone)) % 20000 - 10000) for i in range(8000 * secs)))


def junk(path):
    with open(path, "wb") as f:
        f.write(b"\xff\xfb" + os.urandom(1500))


class Health(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.dir, self.src, self.vol = (os.path.join(self.t, x) for x in ("app", "music", "Volumes"))
        self.usb = os.path.join(self.vol, "Stick")
        self.crate = os.path.join(self.usb, "SoundCloud Sync")
        for d in (self.dir, self.src, self.crate):
            os.makedirs(d)
        with open(os.path.join(self.dir, "usb.txt"), "w") as f:
            f.write("Stick")
        self.trashed = []
        p = [mock.patch("usb_ask.ready", lambda d, u: True),
             mock.patch("aiff.trash", self.trash),
             mock.patch.object(health, "MASTER", os.path.join(self.t, "no-master.db"))]
        for x in p:
            x.start()
            self.addCleanup(x.stop)

    def tearDown(self):
        shutil.rmtree(self.t, ignore_errors=True)

    def trash(self, dir, path, why):
        to = os.path.join(self.t, "Trash", os.path.basename(path))
        os.makedirs(os.path.dirname(to), exist_ok=True)
        shutil.move(path, to)
        self.trashed.append(path)
        return to

    def go(self, **kw):
        kw.setdefault("rb_open", False)
        return health.run(self.dir, self.src, self.vol, master_db=os.path.join(self.t, "no-master.db"), workers=2, **kw)

    def test_a_good_song_plays_and_junk_does_not(self):
        song(os.path.join(self.src, "a.wav"))
        junk(os.path.join(self.src, "b.mp3"))
        self.assertEqual(health.decode(os.path.join(self.src, "a.wav")), "")
        self.assertTrue(health.decode(os.path.join(self.src, "b.mp3")))

    def test_everything_whole_is_counted_and_nothing_listed(self):
        song(os.path.join(self.src, "a.wav"))
        shutil.copy2(os.path.join(self.src, "a.wav"), self.crate)
        out = self.go()
        self.assertEqual(out["counts"], {"checked": 2, "broken": 0, "fixed": 0, "fixable": 0})
        self.assertEqual(out["items"], [])
        with open(os.path.join(self.dir, "health.json")) as f:
            self.assertEqual(json.load(f)["counts"]["checked"], 2)

    def test_a_usb_copy_that_wont_play_gets_the_macs_good_copy_and_goes_to_the_usbs_trash(self):
        song(os.path.join(self.src, "a.wav"))
        junk(os.path.join(self.crate, "a.wav"))
        usbcopy.put(self.dir, self.crate, os.path.join(self.crate, "a.wav"), "a.wav")  # (The Crate's own copy)
        out = self.go(read_only=True)
        self.assertEqual(out["counts"]["fixable"], 1)
        self.assertEqual(out["counts"]["fixed"], 0)
        with open(os.path.join(self.src, "a.wav"), "rb") as f:
            good = f.read()
        out = self.go()
        self.assertEqual(out["counts"]["fixed"], 1)
        with open(os.path.join(self.crate, "a.wav"), "rb") as f:
            self.assertEqual(f.read(), good)
        self.assertEqual(os.listdir(os.path.join(self.usb, ".Trashes", str(os.getuid()))), ["a.wav"])

    def test_a_mac_song_that_wont_play_gets_the_usbs_good_copy_the_bad_one_to_the_trash(self):
        song(os.path.join(self.crate, "a.wav"))
        junk(os.path.join(self.src, "a.wav"))
        out = self.go()
        self.assertEqual(out["counts"]["fixed"], 1)
        self.assertEqual(self.trashed, [os.path.join(self.src, "a.wav")])
        self.assertEqual(health.decode(os.path.join(self.src, "a.wav")), "")

    def test_nothing_is_changed_while_rekordbox_is_open(self):
        song(os.path.join(self.src, "a.wav"))
        junk(os.path.join(self.crate, "a.wav"))
        out = self.go(rb_open=True)
        self.assertEqual(out["counts"]["fixed"], 0)
        self.assertEqual(out["readOnly"], "rekordbox is open")
        self.assertTrue(health.decode(os.path.join(self.crate, "a.wav")))

    def test_a_song_with_no_good_copy_here_gets_one_looked_for(self):
        junk(os.path.join(self.src, "b.mp3"))
        with open(os.path.join(self.dir, "soulseek.tsv"), "w") as f:  # (one The Crate fetched: test_swap has his own)
            f.write(f"https://soundcloud.com/b/b\tb\t{os.path.join(self.src, 'b.mp3')}\n")
        with mock.patch("soulseek.lengths", lambda d: {"https://soundcloud.com/b/b": 200.0}):
            out = self.go()
        self.assertEqual(out["counts"]["broken"], 1)
        self.assertEqual(out["items"][0]["fix"], "fixable")  # (swap.py: Soulseek, the same length; test_swap.py)
        self.assertIn("good copy", out["items"][0]["what"])
        self.assertTrue(os.path.exists(os.path.join(self.src, "b.mp3")))  # kept to play until it's in

    def test_a_second_copy_no_deck_lists_goes_to_the_usbs_trash_one_listed_stays(self):
        song(os.path.join(self.src, "a.wav"))
        shutil.copy2(os.path.join(self.src, "a.wav"), self.crate)
        os.makedirs(os.path.join(self.crate, "EDM"))
        shutil.copy2(os.path.join(self.src, "a.wav"), os.path.join(self.crate, "EDM", "a.wav"))
        for at in ("a.wav", "EDM/a.wav"):
            usbcopy.put(self.dir, self.crate, os.path.join(self.crate, at), "a.wav")
        out = self.go(read_only=True)
        self.assertEqual(out["counts"]["fixable"], 1)
        out = self.go()
        self.assertEqual(out["counts"]["fixed"], 1)
        self.assertEqual(sum(f.endswith(".wav") for _, _, fs in os.walk(self.crate) for f in fs), 1)

    def test_a_copy_he_replaced_by_hand_on_the_usb_is_his(self):
        # (#133: a file The Crate didn't put there, or one he changed since, is never swapped or taken off)
        song(os.path.join(self.src, "a.wav"))
        junk(os.path.join(self.crate, "a.wav"))
        out = self.go()
        self.assertEqual(out["counts"]["fixed"], 0)
        self.assertEqual(out["items"][0]["fix"], "yours")
        self.assertTrue(health.decode(os.path.join(self.crate, "a.wav")))

    def test_a_second_copy_he_made_by_hand_stays(self):
        song(os.path.join(self.src, "a.wav"))
        shutil.copy2(os.path.join(self.src, "a.wav"), self.crate)
        os.makedirs(os.path.join(self.crate, "EDM"))
        shutil.copy2(os.path.join(self.src, "a.wav"), os.path.join(self.crate, "EDM", "a.wav"))
        usbcopy.put(self.dir, self.crate, os.path.join(self.crate, "EDM", "a.wav"), "a.wav")  # (only this one is ours)
        out = self.go()
        self.assertEqual(out["counts"]["fixed"], 0)
        self.assertEqual(out["items"][0]["fix"], "yours")
        self.assertEqual(sum(f.endswith(".wav") for _, _, fs in os.walk(self.crate) for f in fs), 2)

    def test_a_copy_outside_the_crates_folder_is_never_moved(self):
        song(os.path.join(self.src, "a.wav"))
        shutil.copy2(os.path.join(self.src, "a.wav"), self.crate)
        os.makedirs(os.path.join(self.usb, "Mine"))
        shutil.copy2(os.path.join(self.src, "a.wav"), os.path.join(self.usb, "Mine", "a.wav"))
        out = self.go()
        self.assertEqual(out["counts"]["fixed"], 0)
        self.assertTrue(os.path.exists(os.path.join(self.usb, "Mine", "a.wav")))
        self.assertTrue(os.path.exists(os.path.join(self.crate, "a.wav")))

    def test_a_copy_of_another_time_is_not_taken_as_the_same_song(self):
        song(os.path.join(self.src, "a.wav"))
        junk(os.path.join(self.crate, "a.wav"))
        os.utime(os.path.join(self.src, "a.wav"), (1, 1))  # (another song under the same name: The Crate's copy keeps the time)
        out = self.go()
        self.assertEqual(out["counts"]["fixed"], 0)
        self.assertEqual(out["items"][0]["fix"], "yours")

    def test_a_bad_copy_stays_when_the_good_one_cannot_be_copied(self):
        song(os.path.join(self.src, "a.wav"))
        junk(os.path.join(self.crate, "a.wav"))
        with mock.patch("shutil.copy2", side_effect=OSError(28, "No space left")):
            self.assertFalse(health.fix_copy(self.dir, os.path.join(self.crate, "a.wav"), os.path.join(self.src, "a.wav"),
                                             self.src, self.crate))
        self.assertTrue(os.path.exists(os.path.join(self.crate, "a.wav")))
        self.assertFalse(os.path.exists(os.path.join(self.usb, ".Trashes")))

    def test_no_second_copy_moves_while_a_deck_library_cannot_be_read(self):
        song(os.path.join(self.src, "a.wav"))
        shutil.copy2(os.path.join(self.src, "a.wav"), self.crate)
        os.makedirs(os.path.join(self.crate, "EDM"))
        shutil.copy2(os.path.join(self.src, "a.wav"), os.path.join(self.crate, "EDM", "a.wav"))
        os.makedirs(os.path.join(self.usb, "PIONEER", "rekordbox"))
        with open(os.path.join(self.usb, "PIONEER", "rekordbox", "exportLibrary.db"), "wb") as f:
            f.write(b"not a database" * 100)
        out = self.go()
        self.assertEqual(sum(f.endswith(".wav") for _, _, fs in os.walk(self.crate) for f in fs), 2)
        self.assertFalse(any(i["fix"] == "fixed" for i in out["items"]))

    def test_rekordbox_opening_part_way_stops_the_writes(self):
        song(os.path.join(self.src, "a.wav"))
        junk(os.path.join(self.crate, "a.wav"))
        opened, real = [], health.decode
        with mock.patch("cues.running", lambda: bool(opened)), \
                mock.patch.object(health, "decode", lambda p, t=None: opened.append(p) or real(p, t)):
            self.assertFalse(cues.running())  # (closed when the check starts, opened while songs play)
            out = health.run(self.dir, self.src, self.vol, master_db=os.path.join(self.t, "no-master.db"), workers=2)
        self.assertEqual(out["counts"]["fixed"], 0)
        self.assertTrue(health.decode(os.path.join(self.crate, "a.wav")))

    def test_a_song_that_fails_is_looked_at_again_next_time(self):
        junk(os.path.join(self.src, "b.mp3"))
        calls = []
        real = health.decode
        with mock.patch.object(health, "decode", lambda p, t=None: calls.append(p) or real(p, t)):
            self.go(read_only=True)
            self.go(read_only=True)
        self.assertEqual(len(calls), 2)

    def anlz(self, broken=False):
        import test_anlz_mend as t
        dat, ext = t.made()
        a = os.path.join(self.usb, "PIONEER", "USBANLZ", "P000", "00000001")
        os.makedirs(a)
        for n, d in (("ANLZ0000.DAT", t.broken(dat) if broken else dat), ("ANLZ0000.EXT", ext)):
            with open(os.path.join(a, n), "wb") as f:
                f.write(d)

    def test_a_broken_analysis_file_of_any_song_on_the_usb_is_mended(self):
        self.anlz(broken=True)  # (no deck library lists it as The Crate's: mended all the same, nothing for him to do)
        out = self.go(read_only=True)
        self.assertEqual(out["parts"]["Analysis files"], [2, 1])
        self.assertEqual([i["fix"] for i in out["items"]], ["fixable"])
        self.assertNotIn("Analyze", json.dumps(out))
        out = self.go()
        self.assertEqual([i["fix"] for i in out["items"]], ["fixed"])
        import health as h
        self.assertEqual(h.anlz_check(os.path.join(self.usb, "PIONEER", "USBANLZ", "P000", "00000001",
                                                   "ANLZ0000.DAT")), "")

    def test_a_broken_analysis_file_of_the_crates_own_song_is_mended_cues_kept(self):
        self.anlz(broken=True)
        song(os.path.join(self.crate, "a.wav"))
        os.makedirs(os.path.join(self.usb, "PIONEER", "rekordbox"))
        open(os.path.join(self.usb, "PIONEER", "rekordbox", "exportLibrary.db"), "w").close()
        rows = [(os.path.join(self.crate, "a.wav"), self.usb + "/PIONEER/USBANLZ/P000/00000001/ANLZ0000.DAT")]
        dat = os.path.join(self.usb, "PIONEER", "USBANLZ", "P000", "00000001", "ANLZ0000.DAT")
        with mock.patch.object(health, "onelibrary", lambda f, u: ("", rows)):
            out = self.go(read_only=True)
            self.assertEqual([i["fix"] for i in out["items"] if i["part"] == "Analysis files"], ["fixable"])
            with mock.patch("cues.anlz_backup", lambda *a: None):
                out = self.go()
        self.assertEqual([i["fix"] for i in out["items"] if i["part"] == "Analysis files"], ["fixed"])
        with open(dat, "rb") as f:
            data = f.read()
        self.assertTrue(cues.anlz_ok(data))
        self.assertEqual(sorted(cues.anlz_cues(data)), ["hot:A", "hot:B", "hot:C", "mem:500"])

    def test_whole_analysis_files_pass(self):
        self.anlz()
        out = self.go()
        self.assertEqual(out["parts"]["Analysis files"], [2, 0])

    def test_a_tag_after_an_mp3_s_sound_is_not_a_broken_song(self):
        import subprocess as sp
        f = os.path.join(self.src, "a.mp3")
        for end, mid, want in ((b"APETAGEX" + b"\0" * 24, False, ""), (b"APETAGEX" + b"\0" * 24, True, "Header missing"),
                               (b"\xff\xfb" * 64, False, "Header missing")):
            with open(f, "wb") as o:
                o.write(b"ID3\3\0\0\0\0\0\0" + b"\xff\xfb\x90\x00" * 2000 + end)

            def run(cmd, **k):
                if "format=duration" in cmd:
                    return sp.CompletedProcess(cmd, 0, "200.0\n", "")
                cut = "-t" in cmd  # (the run that stops 3 s before the end)
                return sp.CompletedProcess(cmd, 0, "", "[mp3float @ 0x1] Header missing\n" if mid or not cut else "")
            with mock.patch.object(health.subprocess, "run", run):
                self.assertEqual(health.decode(f, "/x/ffmpeg"), want and "[mp3float @ 0x1] Header missing")

    def test_rekordbox_s_list_of_the_usb_is_not_an_analysis_file(self):
        self.anlz()
        with open(os.path.join(self.usb, "PIONEER", "USBANLZ", "USBMNG.DAT"), "wb") as f:
            f.write(b"PMNG" + b"\0" * 60)  # (its own kind of file, not PMAI)
        out = self.go()
        self.assertEqual(out["parts"]["Analysis files"], [2, 0])

    def test_a_failure_an_older_check_kept_is_looked_at_again(self):
        song(os.path.join(self.src, "a.wav"))
        p = os.path.join(self.src, "a.wav")
        st = os.stat(p)
        with open(os.path.join(self.dir, "health-cache.json"), "w") as f:
            json.dump({p: {"k": [st.st_size, st.st_mtime_ns, st.st_ino], "t": 0, "play": "Header missing"}}, f)
        self.assertEqual(self.go()["counts"]["broken"], 0)

    def test_a_song_is_played_through_once_until_it_changes(self):
        song(os.path.join(self.src, "a.wav"))
        calls = []
        real = health.decode
        with mock.patch.object(health, "decode", lambda p, t=None: calls.append(p) or real(p, t)):
            self.go()
            self.go()
            self.assertEqual(len(calls), 1)
            song(os.path.join(self.src, "a.wav"), 2)
            self.go()
            self.assertEqual(len(calls), 2)

    def test_a_serato_crate_cut_off_is_caught(self):
        s = os.path.join(self.usb, "_Serato_", "Subcrates")
        os.makedirs(s)
        with open(os.path.join(s, "The Crate.crate"), "wb") as f:
            f.write(b"vrsn" + struct.pack(">I", 400) + b"\0" * 10)
        out = self.go()
        self.assertEqual(out["parts"]["Deck libraries"], [1, 1])

    def test_an_engine_library_row_for_a_missing_song_is_listed_one_streamed_on_the_deck_is_not(self):
        import sqlite3
        d = os.path.join(self.usb, "Engine Library", "Database2")
        os.makedirs(d)
        c = sqlite3.connect(os.path.join(d, "m.db"))
        c.execute("CREATE TABLE Track (id INTEGER PRIMARY KEY, path TEXT)")
        c.executemany("INSERT INTO Track (path) VALUES (?)", [("../SoundCloud Sync/gone.mp3",),
                                                              ("../../../data/downloads/x.m4a",)])
        c.commit(), c.close()
        out = self.go()
        rows = [i for i in out["items"] if i["part"] == "Library rows"]
        self.assertEqual([os.path.basename(i["where"]) for i in rows], ["gone.mp3"])

    def test_a_run_already_going_is_left(self):
        import fcntl
        with open(os.path.join(self.dir, ".health.lock"), "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertIsNone(health.once(self.dir, self.src, True))

    def test_the_look_only_run_writes_nothing_to_the_log(self):
        junk(os.path.join(self.src, "b.mp3"))
        self.go(read_only=True)
        self.assertFalse(os.path.exists(os.path.join(self.dir, "dj.log")))
        self.go()
        with open(os.path.join(self.dir, "dj.log")) as f:
            self.assertIn("HEALTH PROBLEM", f.read())
        self.go()  # (still broken: on the card, not said loud again)
        with open(os.path.join(self.dir, "dj.log")) as f:
            self.assertEqual(f.read().count("HEALTH PROBLEM"), 1)



class Banner(unittest.TestCase):
    def test_the_health_line_never_hides_a_deck_problem(self):
        import app
        deck = "2026-12-15 10:00 ENGINE PROBLEM: the USB's Engine library is locked"
        hl = "2026-12-15 10:05 HEALTH PROBLEM: 1 newly broken (x: y), see Health check on the page"
        self.assertEqual(app.dj_problem([deck, hl]), deck)
        self.assertEqual(app.dj_problem([hl]), hl)
        self.assertEqual(app.dj_problem([hl, "2026-12-15 11:00 health check: 9 checked, all whole"]), "")

if __name__ == "__main__":
    unittest.main()
