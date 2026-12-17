"""The USB checks itself on every plug-in (usb.sh runs health.py after the copy) and puts right what it can prove:
a USB song that doesn't play through is swapped for the Mac's copy only when they are the same recording (the same
length within 50 ms, every audio frame the same up to the damage, at least 10 s of them), and damage is only damage
when a second read straight from the drive fails too. A stick that keeps getting damaged songs is offered Rebuild
this USB (never by itself): everything made safe on this Mac first, erased by diskutil in its own format and name,
everything put back byte for byte. Real small MP3s made by ffmpeg in a temp folder; diskutil is a stand-in here, never
run; nothing under /Volumes.

    ~/.local/share/crate-dj/python/bin/python3 -m unittest test_selfcheck"""
import json, os, plistlib, shutil, subprocess, sys, tempfile, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import selfcheck, usb_tidy, usbcopy  # noqa: E402

FFMPEG = shutil.which("ffmpeg") or next((p for p in ("/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg")
                                         if os.path.exists(p)), None)
T0 = 1_700_000_000
MONTH = 30 * 86400


def make(path, freq=440, secs=15):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=frequency={freq}:duration={secs}",
                    "-c:a", "libmp3lame", "-b:a", "128k", path], check=True)
    return path


def damage(path, at):
    """3000 bytes zeroed at this share of the file: ffmpeg's "Header missing" from there."""
    with open(path, "r+b") as f:
        f.seek(int(os.path.getsize(path) * at))
        f.write(b"\0" * 3000)
    return path


def read(p):
    with open(p, "rb") as f:
        return f.read()


@unittest.skipUnless(FFMPEG, "needs ffmpeg")
class SameRecording(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="crate-selfcheck-")
        self.mac = make(os.path.join(self.tmp, "mac", "a.mp3"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def usb(self, at=None, **kw):
        p = os.path.join(self.tmp, "usb", "a.mp3")
        if kw:
            make(p, **kw)
        else:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            shutil.copyfile(self.mac, p)
        return damage(p, at) if at else p

    def secs(self, p, more=0.0):  # (the length as macOS reads it: the Mac copy's, the same for both unless told)
        tb, fr = selfcheck.frames(self.mac, FFMPEG)
        mac = sum(d for _, d, _ in fr) * tb
        return lambda q: mac if q == self.mac else mac + more

    def test_damage_after_10_s_of_the_same_frames_is_the_same_recording(self):
        p = self.usb(at=12 / 15)
        self.assertTrue(selfcheck.same_recording(p, self.mac, FFMPEG, self.secs(p)))
        self.assertGreaterEqual(selfcheck.matched(selfcheck.frames(p, FFMPEG), selfcheck.frames(self.mac, FFMPEG)), 10)

    def test_damage_before_10_s_is_not_proof(self):
        p = self.usb(at=5 / 15)
        self.assertFalse(selfcheck.same_recording(p, self.mac, FFMPEG, self.secs(p)))

    def test_another_recording_is_not(self):
        p = self.usb(at=12 / 15, freq=660)
        self.assertFalse(selfcheck.same_recording(p, self.mac, FFMPEG, self.secs(p)))

    def test_a_length_more_than_50_ms_off_is_not(self):
        p = self.usb(at=12 / 15, secs=15.3)
        self.assertFalse(selfcheck.same_recording(p, self.mac, FFMPEG, self.secs(p, 0.3)))

    def test_where_it_stops_in_a_few_words(self):
        p = self.usb(at=12 / 15)
        at = selfcheck.stops_at(p, FFMPEG)
        self.assertTrue(10 <= at <= 12.5, at)
        self.assertEqual(selfcheck.clock(at), "0:" + f"{int(at):02d}")


@unittest.skipUnless(FFMPEG, "needs ffmpeg")
class CheckRepairs(unittest.TestCase):
    """health.run end to end, with real files: the Frostbite case is put right by itself; what isn't proven isn't."""

    def setUp(self):
        try:
            import health
        except ImportError as e:
            self.skipTest(f"health.py needs the analyser's Python ({e})")
        self.health = health
        self.tmp = tempfile.mkdtemp(prefix="crate-selfcheck-")
        self.dir, self.src = os.path.join(self.tmp, "app"), os.path.join(self.tmp, "music")
        self.usb = os.path.join(self.tmp, "LEXAR")
        self.crate = os.path.join(self.usb, "SoundCloud Sync")
        for p in (self.dir, self.src, self.crate):
            os.makedirs(p)
        with open(os.path.join(self.dir, "usb.txt"), "w") as f:
            f.write("LEXAR")
        with open(os.path.join(self.dir, selfcheck.PLUG), "w") as f:
            f.write("1")
        self.mac = make(os.path.join(self.src, "Frostbite.mp3"))
        os.utime(self.mac, (T0 + MONTH, T0 + MONTH))
        for x in (mock.patch.object(usb_tidy, "decks_open", lambda: set()),
                  mock.patch.object(usb_tidy, "sound", lambda d, mine: True),
                  mock.patch("usb_ask.ready", lambda d, u: True),
                  mock.patch.object(health, "MASTER", os.path.join(self.tmp, "no-master.db")),
                  mock.patch.object(health, "soundcloud_again", lambda d, link, into: "")):
            x.start()
            self.addCleanup(x.stop)
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def on_usb(self, at, **kw):
        p = os.path.join(self.crate, "Frostbite.mp3")
        make(p, **kw) if kw else shutil.copyfile(self.mac, p)
        damage(p, at)
        os.utime(p, (T0, T0))
        return p

    def go(self):
        return self.health.run(self.dir, self.src, self.tmp, rb_open=False, workers=2,
                               master_db=os.path.join(self.tmp, "no-master.db"))

    def test_frostbite_is_swapped_with_no_question(self):
        p = self.on_usb(12 / 15)
        out = self.go()
        self.assertEqual(read(p), read(self.mac))  # (no record, no hash kept: the frames are the proof)
        self.assertEqual(out["counts"]["fixed"], 1, json.dumps(out["items"]))
        self.assertEqual([r["name"] for r in out["fixedSongs"]], ["Frostbite"])
        self.assertEqual(out["damaged"], [])
        self.assertNotIn("prompt", out)  # (a quiet repair: no prompt)
        bin_ = usb_tidy.bins(self.crate)[0]
        self.assertEqual(os.listdir(bin_), ["Frostbite.mp3"])  # (the old copy in the USB's Trash, never deleted)
        self.assertEqual([f for f in os.listdir(self.crate) if f.startswith(".crate-")], [])

    def test_damage_too_early_to_prove_is_one_prompt_with_its_song(self):
        p = self.on_usb(5 / 15)
        old = read(p)
        out = self.go()
        self.assertEqual(read(p), old)
        self.assertEqual(len(out["damaged"]), 1)
        row = out["damaged"][0]
        self.assertEqual(row["name"], "Frostbite")
        self.assertRegex(row["what"], r"^stops playing at 0:0\d$")
        self.assertEqual(row["act"], "mac")  # (its Fix: the Mac's copy, on his press)
        self.assertEqual(out["prompt"], {"n": 1, "rebuild": False, "worn": False})
        self.assertNotIn("prompt", self.go())  # (never a second prompt on the same plug-in)

    def test_another_recording_is_never_swapped(self):
        p = self.on_usb(12 / 15, freq=660)
        old = read(p)
        self.go()
        self.assertEqual(read(p), old)

    def test_a_second_clean_read_is_not_damage(self):
        p = self.on_usb(12 / 15)
        shutil.copyfile(self.mac, p)
        real, said = self.health.decode, []

        def once_bad(path, tool=None):  # (the first read fails, as a USB that hiccupped; the second is clean)
            said.append(path)
            return "[mp3float] Header missing" if path == p and said.count(p) == 1 else real(path, tool)
        with mock.patch.object(self.health, "decode", once_bad):
            out = self.go()
        self.assertEqual(said.count(p), 2)
        self.assertEqual(out["damaged"], [])
        self.assertEqual(out["counts"]["fixed"], 0)

    def test_a_volume_going_away_or_a_kind_it_cant_play_is_not_damage(self):
        p = self.on_usb(12 / 15)
        self.assertIsNone(self.health.confirm(p, FFMPEG, os.path.join(self.tmp, "GONE")))
        with mock.patch.object(self.health, "decode", lambda path, tool=None: "Could not find codec parameters"):
            self.assertIsNone(self.health.confirm(p, FFMPEG, self.usb))
        self.assertTrue(self.health.confirm(p, FFMPEG, self.usb))  # (real damage: fails twice)


class Wear(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="crate-wear-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.n = 0

    def plug(self):
        self.n += 1
        with open(os.path.join(self.dir, selfcheck.PLUG), "w") as f:
            f.write(str(self.n))

    def test_more_than_3_new_at_once_is_failing(self):
        self.plug()
        self.assertEqual(selfcheck.wear(self.dir, "L", {"a", "b", "c"}), "")
        self.plug()
        self.assertEqual(selfcheck.wear(self.dir, "M", {"a", "b", "c", "d"}), "failing")

    def test_new_damage_on_two_plug_ins_is_failing(self):
        self.plug()
        self.assertEqual(selfcheck.wear(self.dir, "L", {"a"}, {"a"}), "")
        self.assertEqual(selfcheck.wear(self.dir, "L", set()), "")  # (the same plug-in again)
        self.plug()
        self.assertEqual(selfcheck.wear(self.dir, "L", set()), "")
        self.plug()
        self.assertEqual(selfcheck.wear(self.dir, "L", {"b"}), "failing")

    def test_the_same_damage_seen_again_is_not_new(self):
        self.plug()
        selfcheck.wear(self.dir, "L", {"a"})
        self.plug()
        self.assertEqual(selfcheck.wear(self.dir, "L", {"a"}), "")

    def test_old_damage_drops_out_of_the_window(self):
        self.plug()
        selfcheck.wear(self.dir, "L", {"a"}, {"a"}, now=T0)
        self.plug()
        self.assertEqual(selfcheck.wear(self.dir, "L", {"b"}, now=T0 + selfcheck.WINDOW + 1), "")

    def test_damage_soon_after_a_rebuild_is_worn_out(self):
        self.plug()
        selfcheck.wear(self.dir, "L", {"a", "b", "c", "d"})
        self.plug()
        selfcheck.rebuilt(self.dir, "L", str(self.n))
        self.assertEqual(selfcheck.wear(self.dir, "L", set()), "")
        for _ in range(selfcheck.AFTER - 1):
            self.plug()
        self.assertEqual(selfcheck.wear(self.dir, "L", {"e"}), "worn")

    def test_one_prompt_per_plug_in(self):
        self.plug()
        self.assertTrue(selfcheck.prompt_once(self.dir, "L"))
        self.assertFalse(selfcheck.prompt_once(self.dir, "L"))
        self.plug()
        self.assertTrue(selfcheck.prompt_once(self.dir, "L"))


class Rebuild(unittest.TestCase):
    """Rebuild this USB with diskutil as a stand-in: what it would be asked, and an erase that empties the temp USB."""

    def setUp(self):
        import backup, rebuild
        self.backup, self.rebuild = backup, rebuild
        self.tmp = tempfile.mkdtemp(prefix="crate-rebuild-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.dir, self.src = os.path.join(self.tmp, "app"), os.path.join(self.tmp, "music")
        self.usb = os.path.join(self.tmp, "LEXAR")
        os.makedirs(self.dir)
        on = {"SoundCloud Sync/Frostbite.mp3": b"\xff\xfbFROST" * 400, "SoundCloud Sync/Only here.mp3": b"\xff\xfbMINE" * 300,
              "Free/Not from the library.mp3": b"\xff\xfbFREE" * 200,
              "PIONEER/rekordbox/export.pdb": b"PDB" * 500, "PIONEER/USBANLZ/P016/0001/ANLZ0000.DAT": b"PMAI cues grid",
              "PIONEER/rekordbox/exportExt.pdb": b"EXT" * 9,
              "Engine Library/Database2/m.db": b"SQLite format 3\0 cues playlists history",
              "_Serato_/database V2": b"vrsn serato crates", "_Serato_/Subcrates/Gig.crate": b"crate",
              "_Serato_/History/Sessions/1.session": b"history", ".crate-id": b"usb-id-123"}
        self.files = on
        for rel, data in on.items():
            p = os.path.join(self.usb, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as f:
                f.write(data)
            os.utime(p, (T0, T0))
        os.makedirs(os.path.join(self.usb, ".Spotlight-V100"))
        open(os.path.join(self.usb, ".Spotlight-V100", "store.db"), "wb").close()
        os.makedirs(self.src)
        with open(os.path.join(self.src, "Frostbite.mp3"), "wb") as f:
            f.write(on["SoundCloud Sync/Frostbite.mp3"])
        self.calls, self.fs = [], "exfat"
        self.backed = [{"ok": True, "id": "x"}]
        for x in (mock.patch.object(rebuild, "RUN", self.diskutil),
                  mock.patch.object(usb_tidy, "decks_open", lambda: set()),
                  mock.patch.object(backup, "run", self.backup_run)):
            x.start()
            self.addCleanup(x.stop)

    def backup_run(self, dir, usb, src, keep=None, fail=None):
        note = self.backed[0]
        if note is None and fail is not None:
            fail.append("the Mac's disk is full")
        return note

    def diskutil(self, cmd, **kw):
        self.calls.append(cmd)
        assert cmd[0] == self.rebuild.DISKUTIL and not cmd[-1].startswith("/Volumes"), cmd
        if cmd[1] == "info":
            return subprocess.CompletedProcess(cmd, 0, plistlib.dumps(
                {"FilesystemType": self.fs, "FilesystemName": "ExFAT" if self.fs == "exfat" else "MS-DOS (FAT32)",
                 "VolumeName": "LEXAR", "DeviceIdentifier": "disk9s1"}), b"")
        if cmd[1] == "eraseVolume":  # (the stand-in erase: the temp USB emptied)
            for n in os.listdir(self.usb):
                p = os.path.join(self.usb, n)
                shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)
            return subprocess.CompletedProcess(cmd, 0, b"", b"")
        return subprocess.CompletedProcess(cmd, 0, b"", b"")

    def everything(self):
        out = {}
        for root, dirs, names in os.walk(self.usb):
            for n in names:
                p = os.path.join(root, n)
                out[os.path.relpath(p, self.usb)] = (read(p), os.stat(p).st_mtime_ns)
        out.pop(".Spotlight-V100/store.db", None)
        return out

    def test_the_round_trip_puts_every_byte_back(self):
        before = self.everything()
        plan = self.rebuild.check(self.dir, self.usb, self.src)
        self.assertEqual(self.rebuild.state(self.dir)["stage"], "ready")
        self.assertEqual((plan["songs"], self.rebuild.state(self.dir)["songs"]), (3, 3))
        self.assertEqual(self.calls[-1][1], "info")  # (the check erases nothing)
        self.assertEqual(self.everything(), before)
        started = []
        self.assertTrue(self.rebuild.go(self.dir, self.usb, self.src, sh=started.append))
        self.assertIn([self.rebuild.DISKUTIL, "eraseVolume", "ExFAT", "LEXAR", "disk9s1"], self.calls)
        self.assertEqual(self.everything(), before)  # (songs, rekordbox, Engine, Serato, history: byte for byte)
        self.assertEqual(started, [self.dir])  # (then the plug-in copy and the full check)
        self.assertEqual(self.rebuild.state(self.dir)["stage"], "checking")
        self.assertFalse(os.path.exists(os.path.join(self.dir, self.rebuild.MARK)))
        self.assertFalse(os.path.exists(os.path.join(self.dir, self.rebuild.HOLD, "LEXAR")))  # (all back: let go)

    def test_fat32_stays_fat32(self):
        self.fs = "msdos"
        self.rebuild.go(self.dir, self.usb, self.src, sh=lambda d: None)
        self.assertIn([self.rebuild.DISKUTIL, "eraseVolume", "MS-DOS FAT32", "LEXAR", "disk9s1"], self.calls)

    def test_songs_only_the_usb_has_are_on_this_mac_before_the_erase(self):
        plan = self.rebuild.secure(self.dir, self.usb, self.src)
        self.assertEqual(plan["files"]["SoundCloud Sync/Frostbite.mp3"][3], os.path.join(self.src, "Frostbite.mp3"))
        held = os.path.join(self.dir, self.rebuild.HOLD, "LEXAR", "files")
        for rel in ("SoundCloud Sync/Only here.mp3", "Free/Not from the library.mp3", "_Serato_/database V2"):
            self.assertEqual(read(os.path.join(held, rel)), self.files[rel])
        self.assertNotIn(".Spotlight-V100/store.db", plan["files"])

    def refused(self, why):
        self.assertIsNone(self.rebuild.check(self.dir, self.usb, self.src))
        st = self.rebuild.state(self.dir)
        self.assertEqual(st["stage"], "refused")
        self.assertIn(why, st["why"])
        self.assertFalse(self.rebuild.go(self.dir, self.usb, self.src, sh=lambda d: self.fail("started")))
        self.assertFalse([c for c in self.calls if c[1] == "eraseVolume"])

    def test_refused_when_the_backup_fails(self):
        self.backed[0] = None
        self.refused("couldn't be backed up (the Mac's disk is full)")

    def test_refused_when_the_backup_doesnt_check_out(self):
        self.backed[0] = {"ok": False, "why": "rekordbox's export.pdb didn't read back"}
        self.refused("didn't check out (rekordbox's export.pdb didn't read back)")

    def test_refused_when_a_file_cant_be_read(self):
        real = self.rebuild.sha

        def sha(p):
            if p.endswith("Only here.mp3") and p.startswith(self.usb):
                raise OSError(5, "Input/output error")
            return real(p)
        with mock.patch.object(self.rebuild, "sha", sha):
            self.refused("SoundCloud Sync/Only here.mp3 on it can't be read (Input/output error)")

    def test_refused_with_no_room_on_this_mac(self):
        with mock.patch.object(self.rebuild.shutil, "disk_usage", lambda p: shutil._ntuple_diskusage(1, 1, 10)):
            self.refused("GB more free room")

    def test_refused_for_another_format(self):
        self.fs = "apfs"
        self.refused("only exFAT and FAT32")

    def test_refused_while_a_dj_app_is_open(self):
        with mock.patch.object(usb_tidy, "decks_open", lambda: {"rekordbox"}):
            self.refused("rekordbox is open")

    def test_a_file_that_wont_go_back_stays_on_this_mac(self):
        real = self.rebuild.sha

        def sha(p):
            if p == os.path.join(self.usb, "Free", "Not from the library.mp3") and \
                    self.rebuild.state(self.dir).get("stage") == "restoring":
                return "0" * 64
            return real(p)
        with mock.patch.object(self.rebuild, "sha", sha):
            self.assertFalse(self.rebuild.go(self.dir, self.usb, self.src, sh=lambda d: None))
        st = self.rebuild.state(self.dir)
        self.assertEqual(st["stage"], "failed")
        self.assertIn("Free/Not from the library.mp3", st["why"])
        self.assertEqual(read(os.path.join(self.dir, self.rebuild.HOLD, "LEXAR", "files", "Free",
                                           "Not from the library.mp3")), self.files["Free/Not from the library.mp3"])

    def test_never_by_itself(self):
        for f in ("usb.sh", "health.py", "dj.py", "selfcheck.py", "backup.py"):
            with open(os.path.join(HERE, f), encoding="utf-8") as fh:
                code = fh.read()
            self.assertNotIn('/rebuild.py"', code, f)  # (named in comments only: never started from here)
            self.assertNotIn("import rebuild", code, f)
        with open(os.path.join(HERE, "app.py"), encoding="utf-8") as fh:
            app = fh.read()
        self.assertEqual(app.count('"rebuild.py"'), 1)  # (only rebuild_start, from the page's buttons)
        self.assertIn('and (where or i.get("act") not in ("rebuild", "newusb"))', app)  # (never in Put it right all)


class PageSide(unittest.TestCase):
    def setUp(self):
        import app
        self.app = app
        self.tmp = tempfile.mkdtemp(prefix="crate-page-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.dir, self.vol = os.path.join(self.tmp, "app"), os.path.join(self.tmp, "vols")
        os.makedirs(os.path.join(self.vol, "LEXAR"))
        os.makedirs(self.dir)
        with open(os.path.join(self.dir, "usb.txt"), "w") as f:
            f.write("LEXAR\n")
        self.started = []
        for x in (mock.patch.object(app, "DIR", self.dir), mock.patch.dict(os.environ, {"VOLUMES": self.vol}),
                  mock.patch.object(app.subprocess, "Popen", lambda cmd, **kw: self.started.append(cmd)),
                  mock.patch.object(app, "usb_copy", lambda: None), mock.patch.object(app, "dj_run", self.started.append)):
            x.start()
            self.addCleanup(x.stop)

    def health(self, at):
        with open(os.path.join(self.dir, "health.json"), "w") as f:
            json.dump({"at": at}, f)

    def test_the_weekly_check_while_it_stays_plugged_in(self):
        self.health(T0)
        self.assertTrue(self.app.usb_weekly(T0 + self.app.WEEK + 1))
        self.assertEqual(self.started, [[os.path.join(self.dir, "usb.sh")]])
        self.assertFalse(self.app.usb_weekly(T0 + self.app.WEEK + 60))  # (at most once a day)
        self.health(T0 + self.app.WEEK)
        self.assertFalse(self.app.usb_weekly(T0 + self.app.WEEK + 2 * 86400))

    def test_the_plug_in_mark_goes_with_the_usb(self):
        with open(os.path.join(self.dir, selfcheck.PLUG), "w") as f:
            f.write("1")
        os.rename(os.path.join(self.vol, "LEXAR"), os.path.join(self.vol, "OUT"))
        self.assertFalse(self.app.usb_weekly())
        self.assertFalse(os.path.exists(os.path.join(self.dir, selfcheck.PLUG)))

    def test_sync_and_fix_runs_the_plug_in_run(self):
        self.app.sync_fix_usb()
        self.assertEqual(self.started, [[os.path.join(self.dir, "usb.sh")]])

    def test_the_erase_only_on_the_confirm_for_that_very_usb(self):
        import rebuild
        self.assertIsNone(self.app.rebuild_start())
        self.assertEqual(self.started[-1][2:4], ["check", self.dir])
        rebuild.say(self.dir, stage="ready", usb="LEXAR", songs=12)
        self.assertIn("Check the USB again", self.app.rebuild_start(True, "OTHER", 12))
        self.assertIn("Check the USB again", self.app.rebuild_start(True, "LEXAR", 11))
        self.assertIsNone(self.app.rebuild_start(True, "LEXAR", 12))
        self.assertEqual(self.started[-1][2], "go")


class PlugIn(unittest.TestCase):
    """usb.sh, read as text (never run here): the full check after the copy, once; a plug-in is counted."""

    def setUp(self):
        with open(os.path.join(HERE, "usb.sh"), encoding="utf-8") as f:
            self.sh = f.read()

    def test_the_check_runs_after_the_copy_and_the_decks(self):
        self.assertIn('CRATE_NO_HEALTH=1', self.sh)
        self.assertLess(self.sh.index('"$DIR/dj.py"'), self.sh.index('"$DIR/health.py"'))
        self.assertIn('--wait "$HW"', self.sh)

    def test_a_plug_in_is_counted_and_a_rebuild_is_left_alone(self):
        self.assertIn('.usb-in', self.sh)
        self.assertIn('.rebuilding', self.sh)
        self.assertLess(self.sh.index('.rebuilding'), self.sh.index('rsync'))

    def test_the_tour_and_faq_say_it(self):
        with open(os.path.join(HERE, "tour.js"), encoding="utf-8") as f:
            self.assertIn("Plug in your USB. The Crate updates it by itself a minute after each change. Update now runs it now.", f.read())
        with open(os.path.join(HERE, "dj.html"), encoding="utf-8") as f:
            page = f.read()
        self.assertIn('Update now</button><small id="decksSay">rekordbox · Engine · Serato</small>', page)
        self.assertIn("'USB synced and checked: '", page)
        self.assertNotIn("Update decks now", page)


if __name__ == "__main__":
    unittest.main()
