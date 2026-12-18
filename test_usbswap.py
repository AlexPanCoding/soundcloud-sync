"""A song swapped on the Mac (a good copy for one that didn't play through, a better copy, the same name kept) always
replaces The Crate's copy on the USB, even at the very same size (usb_tidy.older), Serato's cues and grid in the old
copy's tag carried over (usb_tidy.carry); a copy with no record only when its bytes are a file The Crate swapped out
(usb_tidy.proven), else it stays his. Every swap leaves the old song in place until the new one is whole (put_in), is
never made under an open DJ app or from a Mac file that doesn't play through. The health check swaps a USB copy that
doesn't play through for the Mac's good one by the same rules. Temp folders only: never the real music folder or a
real USB.

    ~/.local/share/crate-dj/python/bin/python3 -m unittest test_usbswap   # (the Serato checks need mutagen)"""
import json, os, shutil, sys, tempfile, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import usb_tidy, usbcopy  # noqa: E402

DECKS_OPEN = usb_tidy.decks_open  # (the real one: Base stands it in for each test)

try:
    import mutagen  # noqa: F401
    SERATO = True
except ImportError:
    SERATO = False

T0 = 1_700_000_000
AGE_KEPT = 3600
MONTH = 30 * 86400


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="crate-swap-")
        self.dir, self.src = os.path.join(self.tmp, "app"), os.path.join(self.tmp, "music")
        self.usb = os.path.join(self.tmp, "LEXAR")
        self.crate = os.path.join(self.usb, "SoundCloud Sync")
        for p in (self.dir, self.src, self.crate):
            os.makedirs(p)
        self.apps, self.plays = set(), True  # (no DJ app open; the Mac's file plays: the tests that say otherwise set them)
        for x in (mock.patch.object(usb_tidy, "decks_open", lambda: self.apps),
                  mock.patch.object(usb_tidy, "sound", lambda d, mine: self.plays)):
            x.start()
            self.addCleanup(x.stop)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, p, data, t):
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)
        os.utime(p, (t, t))
        return p

    def read(self, p):
        with open(p, "rb") as f:
            return f.read()

    def checked(self, *rels):  # (the safety check passed them, as they are now: usb.sh copies only these)
        with open(os.path.join(self.dir, usb_tidy.CHECKED), "w") as f:
            for r in rels:
                try:
                    st = os.lstat(os.path.join(self.src, r))
                    f.write(f"{r}\t{st.st_size}\t{int(st.st_mtime)}\t1\n")
                except OSError:
                    f.write(f"{r}\t1\t1\t1\n")

    def trashed(self):
        bin_ = usb_tidy.bins(self.crate)[0]
        return sorted(os.listdir(bin_)) if os.path.isdir(bin_) else []

    def retired(self, data, rel="Frostbite.mp3"):  # (The Crate swapped a file of these bytes out on the Mac: dj.py, health)
        was = self.write(os.path.join(self.tmp, "was", rel), data, T0)
        usbcopy.retire(self.dir, was, rel)


class SameSizeSwap(Base):
    """The live case: the Mac's song swapped for a good copy of the very same size; the USB kept the damaged one."""

    def setUp(self):
        super().setUp()
        self.mac = self.write(os.path.join(self.src, "Frostbite.mp3"), b"\xff\xfb" + b"G" * 4000, T0 + MONTH)
        self.old = b"\xff\xfb" + b"G" * 1500 + b"BAD!" * 125 + b"G" * 2000  # (the same size, 6 frames broken)
        self.usbfile = os.path.join(self.crate, "Frostbite.mp3")
        self.checked("Frostbite.mp3")

    def test_a_copy_with_no_record_stays_his_at_the_same_size_and_older(self):
        self.write(self.usbfile, self.old, T0)  # (no record of it: the same size, the Mac's the newer is no proof)
        self.assertEqual(os.path.getsize(self.usbfile), os.path.getsize(self.mac))
        self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[2:4], (0, 0))
        self.assertEqual(self.read(self.usbfile), self.old)
        self.assertEqual(self.trashed(), [])
        self.retired(b"\xff\xfb" + b"X" * 4000)  # (nor is another file The Crate swapped out)
        self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[3], 0)
        self.assertEqual(self.read(self.usbfile), self.old)

    def test_a_copy_with_no_record_proven_the_crates_is_swapped(self):
        self.write(self.usbfile, self.old, T0)  # (copied before the record was kept)
        self.retired(self.old)  # (its very bytes: the Mac file The Crate swapped out)
        off, moved, stuck, swapped, twice = usb_tidy.tidy(self.dir, self.src, self.crate)
        self.assertEqual((swapped, stuck), (1, 0))
        self.assertEqual(self.read(self.usbfile), self.read(self.mac))
        self.assertEqual(self.trashed(), ["Frostbite.mp3"])  # (the old copy in the USB's Trash, never deleted)
        self.assertTrue(usbcopy.mine(self.dir, self.crate, self.usbfile))  # (now The Crate's on record)
        self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[3], 0)  # and once only

    def test_a_copy_on_record_is_swapped(self):
        self.write(self.usbfile, self.old, T0)
        self.write(self.mac, self.read(self.mac), T0)  # (copied while the Mac's file was this one)
        usbcopy.put(self.dir, self.crate, self.usbfile, "Frostbite.mp3")  # (a record from before "mac" was kept)
        self.write(self.mac, b"\xff\xfb" + b"G" * 4000, T0 + MONTH)  # then the Mac's was swapped, same size
        self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[3], 1)
        self.assertEqual(self.read(self.usbfile), self.read(self.mac))

    def test_a_copy_with_the_macs_record_is_swapped_even_at_an_older_mac_time(self):
        good = self.read(self.mac)
        self.write(self.mac, self.old, T0)
        shutil.copy2(self.mac, self.usbfile)
        usbcopy.note(self.dir, self.src, self.crate, ["Frostbite.mp3"])  # usb.sh copied it
        self.write(self.mac, good, T0 - MONTH)  # (a swap that kept the good copy's own, older time)
        self.checked("Frostbite.mp3")  # (the safety check passed the new file)
        self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[3], 1)
        self.assertEqual(self.read(self.usbfile), good)

    def test_a_swap_at_the_same_size_and_time_is_still_followed(self):
        self.write(self.mac, self.old, T0)
        shutil.copy2(self.mac, self.usbfile)
        usbcopy.note(self.dir, self.src, self.crate, ["Frostbite.mp3"])  # usb.sh copied it
        usbcopy.retire(self.dir, self.mac, "Frostbite.mp3")  # (health.fix_copy: a good copy from another stick,
        self.write(self.mac, b"\xff\xfb" + b"G" * 4000, T0)  # copy2: the same size and the same time)
        self.checked("Frostbite.mp3")  # (the safety check passed the new file)
        self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[3], 1)
        self.assertEqual(self.read(self.usbfile), self.read(self.mac))
        self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[3], 0)  # (once)

    def test_a_mac_file_changed_during_the_copy_isnt_noted_as_the_one_copied(self):
        shutil.copy2(self.mac, self.usbfile)  # (rsync copied it, then the Mac's was swapped before the batch ended,
        good = self.read(self.mac)
        self.write(self.mac, b"\xff\xfb" + b"Q" * 4000, T0 + MONTH + 60)  # the same size)
        self.checked("Frostbite.mp3")  # (the safety check passed the new file)
        usbcopy.note(self.dir, self.src, self.crate, ["Frostbite.mp3"])
        self.assertNotIn("mac", usbcopy.entry(usbcopy.load(self.dir), self.crate)["files"]["Frostbite.mp3"])
        self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[3], 1)
        self.assertNotEqual(self.read(self.usbfile), good)
        self.assertEqual(self.read(self.usbfile), self.read(self.mac))

    def test_an_unchanged_copy_is_left(self):
        shutil.copy2(self.mac, self.usbfile)
        usbcopy.note(self.dir, self.src, self.crate, ["Frostbite.mp3"])
        self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[3:], (0, 0))
        self.assertEqual(self.trashed(), [])

    def test_only_the_macs_time_moved_on_nothing_is_copied(self):
        shutil.copy2(self.mac, self.usbfile)
        usbcopy.note(self.dir, self.src, self.crate, ["Frostbite.mp3"])
        os.utime(self.mac, (T0 + 2 * MONTH, T0 + 2 * MONTH))  # (touched, the same bytes)
        with mock.patch.object(usb_tidy, "swap", side_effect=AssertionError("copied")):
            self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[3], 0)
        e = usbcopy.entry(usbcopy.load(self.dir), self.crate)["files"]["Frostbite.mp3"]
        self.assertEqual(e["mac"], [os.path.getsize(self.mac), T0 + 2 * MONTH])  # (the record caught up: read once)

    def test_a_copy_serato_wrote_to_since_is_left(self):
        shutil.copy2(self.mac, self.usbfile)
        usbcopy.note(self.dir, self.src, self.crate, ["Frostbite.mp3"])
        data = bytearray(self.read(self.usbfile))
        data[10:20] = b"SeratoCues"
        self.write(self.usbfile, bytes(data), T0 + MONTH + 4)  # (seratoswap: the same size, its time moved on)
        import seratoswap
        seratoswap.keep(self.dir, self.crate, self.usbfile)
        self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[3], 0)
        self.assertEqual(self.read(self.usbfile), bytes(data))
        usbcopy.save(self.dir, {})  # and one from before the record was kept: the USB's the newer, so it stays
        self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[3], 0)
        self.assertEqual(self.read(self.usbfile), bytes(data))

    def test_his_own_file_at_the_place_stays(self):
        self.write(self.usbfile, b"\xff\xfb" + b"H" * 4000, T0)  # (the same size, but the record says it is his)
        with usbcopy.held(self.dir):
            data = usbcopy.load(self.dir)
            usbcopy.stick(data, self.crate)["files"]["Frostbite.mp3"] = {"rel": "Frostbite.mp3", "size": 1, "mtime": 1}
            usbcopy.save(self.dir, data)
        self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[3], 0)
        self.assertEqual(self.read(self.usbfile)[2:3], b"H")
        os.remove(self.usbfile)  # (and one of another size, with no record: put there by hand)
        self.write(self.usbfile, b"\xff\xfb" + b"H" * 3000, T0)
        self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[3], 0)
        self.assertEqual(self.read(self.usbfile)[2:3], b"H")

    def test_in_a_layout_folder_too(self):
        at = os.path.join(self.crate, "EDM", "Electro", "Frostbite.mp3")
        self.write(at, self.old, T0)
        self.retired(self.old)
        self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[3], 1)
        self.assertEqual(self.read(at), self.read(self.mac))
        self.assertFalse(os.path.exists(self.usbfile))  # (swapped where it sits, not copied a second time)

    def test_serato_that_cant_be_carried_keeps_the_old_copy(self):
        self.write(self.usbfile, b"\xff\xfb" + b"Serato Markers2" + self.old[17:], T0)
        self.retired(self.read(self.usbfile))
        with mock.patch.object(usb_tidy, "carry", lambda old, new, rec=None, *a: False):
            off, moved, stuck, swapped, twice = usb_tidy.tidy(self.dir, self.src, self.crate)
        self.assertEqual((swapped, stuck), (0, 0))  # (kept, not a USB problem; his Serato cues never dropped)
        self.assertIn(b"Serato Markers2", self.read(self.usbfile))
        self.assertEqual([f for f in os.listdir(self.crate) if f.startswith(".crate-")], [])


class SafeSwap(Base):
    """put_in: the old song stays in its place until the new copy is whole and checked; whatever fails, nothing is
    lost and nothing half-made is left."""

    def setUp(self):
        super().setUp()
        self.mac = self.write(os.path.join(self.src, "a.mp3"), b"\xff\xfb" + b"N" * 5000, T0 + MONTH)
        self.usbfile = self.write(os.path.join(self.crate, "a.mp3"), b"\xff\xfb" + b"O" * 5000, T0)
        self.checked("a.mp3")
        usbcopy.put(self.dir, self.crate, self.usbfile, "a.mp3")

    def left(self):
        return sorted(f for f in os.listdir(self.crate) if f.startswith(".crate-"))

    def assert_old_in_place(self):
        self.assertEqual(self.read(self.usbfile), b"\xff\xfb" + b"O" * 5000)
        self.assertEqual(self.left(), [])
        self.assertEqual(self.trashed(), [])

    def test_the_order_copy_check_keep_then_rename(self):
        seen = []
        real_keep, real_replace = usb_tidy.keep_old, os.replace

        def keep(dest, p):
            seen.append(("keep", self.read(p)[2:3], self.left()))  # (the new copy whole beside it, the old in place)
            return real_keep(dest, p)

        def replace(a, b):
            if os.path.dirname(b) == self.crate:  # (not the record's own save)
                seen.append(("rename", os.path.basename(a), self.trashed()))
            return real_replace(a, b)
        with mock.patch.object(usb_tidy, "keep_old", keep), mock.patch("os.replace", replace), \
                mock.patch("fcntl.fcntl", wraps=__import__("fcntl").fcntl) as full:
            self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[3], 1)
        self.assertEqual(seen, [("keep", b"O", [".crate-a.mp3"]), ("rename", ".crate-a.mp3", ["a.mp3"])])
        self.assertGreaterEqual([c.args[1] for c in full.call_args_list].count(51), 2)  # (F_FULLFSYNC: both copies)
        self.assertEqual(self.read(self.usbfile), self.read(self.mac))
        self.assertEqual(self.left(), [])

    def test_a_failed_rename_leaves_the_old_song(self):
        with mock.patch("os.replace", side_effect=OSError("unplugged")):
            self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[2:4], (1, 0))
        self.assert_old_in_place()

    def test_a_copy_that_isnt_the_macs_file_leaves_the_old_song(self):
        def short(a, b, **kw):
            with open(b, "wb") as f:
                f.write(b"\xff\xfb" + b"N" * 4999 + b"!")  # (the same size, a byte wrong)
        with mock.patch.object(usb_tidy.shutil, "copy2", short):
            self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[2:4], (1, 0))
        self.assert_old_in_place()

    def test_a_trash_that_cant_be_written_leaves_the_old_song(self):
        with mock.patch.object(usb_tidy, "keep_old", lambda dest, p: ""):
            self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[2:4], (1, 0))
        self.assert_old_in_place()

    def test_a_crash_mid_swap_leaves_the_old_song(self):
        with mock.patch.object(usb_tidy, "carry", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                usb_tidy.tidy(self.dir, self.src, self.crate)
        self.assert_old_in_place()

    def cut_rename(self, unplugged=False):
        """The swap's rename as FAT and exFAT do it, cut half way: the old name taken away, then the drive gone."""
        real = os.replace

        def replace(a, b):
            if os.path.dirname(b) != self.crate:
                return real(a, b)
            os.remove(b)  # (really: the song's old file is gone)
            raise OSError(5, "unplugged")
        return mock.patch("os.replace", replace), mock.patch("os.rename", side_effect=OSError(5, "unplugged")) if \
            unplugged else mock.patch.object(usb_tidy, "AGE", AGE_KEPT)

    def test_a_rename_cut_half_way_is_put_right_at_once(self):
        a, b = self.cut_rename()
        with a, b:
            self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[2:4], (0, 1))
        self.assertEqual(self.read(self.usbfile), self.read(self.mac))
        self.assertEqual(self.left(), [])
        self.assertEqual(self.trashed(), ["a.mp3"])
        self.assertTrue(usbcopy.mine(self.dir, self.crate, self.usbfile))

    def test_a_rename_cut_by_an_unplug_is_put_back_next_run(self):
        a, b = self.cut_rename(unplugged=True)
        with a, b:
            usb_tidy.tidy(self.dir, self.src, self.crate)
        self.assertFalse(os.path.exists(self.usbfile))  # (the state an unplug leaves on FAT: only the new copy)
        self.assertEqual(self.left(), [".crate-a.mp3"])
        self.assertEqual(self.trashed(), ["a.mp3"])  # (and the old one in the USB's Trash)
        with mock.patch.object(usb_tidy, "AGE", -1):  # (even an hour on: never cleared while the song is gone)
            usb_tidy.tidy(self.dir, self.src, self.crate)
        self.assertEqual(self.read(self.usbfile), self.read(self.mac))
        self.assertEqual(self.left(), [])
        self.assertTrue(usbcopy.mine(self.dir, self.crate, self.usbfile))

    def test_usb_sh_puts_it_back_not_taken_off_by_hand(self):
        a, b = self.cut_rename(unplugged=True)
        with a, b:
            usb_tidy.tidy(self.dir, self.src, self.crate)
        out, off, followed = usbcopy.keep(self.dir, self.src, self.crate, ["a.mp3"])  # (usb.sh's look, before rsync)
        self.assertEqual((out, off), ([], []))
        self.assertEqual(self.read(self.usbfile), self.read(self.mac))
        self.assertNotIn("a.mp3", usbcopy.entry(usbcopy.load(self.dir), self.crate)["off"])

    def test_a_half_copy_that_isnt_proven_is_never_deleted(self):
        os.remove(self.usbfile)
        half = self.write(os.path.join(self.crate, ".crate-a.mp3"), b"\xff\xfb" + b"?" * 10, T0)
        with mock.patch.object(usb_tidy, "AGE", -1):
            usb_tidy.tidy(self.dir, self.src, self.crate)
        self.assertTrue(os.path.exists(half))
        self.assertFalse(os.path.exists(self.usbfile))

    def test_a_mac_file_that_doesnt_play_through_isnt_put_in(self):
        self.plays = False
        self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[2:4], (0, 0))
        self.assert_old_in_place()

    def test_not_while_a_dj_app_is_open(self):
        self.apps = {"Engine DJ"}
        self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[2:4], (0, 0))
        self.assert_old_in_place()
        self.apps = set()
        self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[3], 1)  # (the next run, all closed)

    def test_a_copy_being_written_now_is_never_cleared(self):
        self.write(os.path.join(self.crate, "b.mp3"), b"song", T0)
        young = self.write(os.path.join(self.crate, ".crate-b.mp3"), b"half", T0)  # (a song's old time: copy2 keeps it)
        usb_tidy.tidy(self.dir, self.src, self.crate)
        self.assertTrue(os.path.exists(young))
        with mock.patch.object(usb_tidy, "AGE", -1):  # (an hour on: one cut short, cleared)
            usb_tidy.tidy(self.dir, self.src, self.crate)
        self.assertFalse(os.path.exists(young))

    def test_the_tidy_holds_the_decks_lock(self):
        import decklock, subprocess
        with decklock.held(os.path.join(self.dir, ".dj.lock"), exclusive=True, what="test"):
            r = subprocess.run([sys.executable, os.path.join(HERE, "usb_tidy.py"), self.dir, self.src, self.crate],
                               env=dict(os.environ, CRATE_LOCK_WAIT="0.2"), capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.read(self.usbfile), b"\xff\xfb" + b"O" * 5000)  # (skipped: tidied next run)


class SoundCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="crate-sound-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.f = os.path.join(self.tmp, "a.mp3")
        with open(self.f, "wb") as fh:
            fh.write(b"\xff\xfb" + b"x" * 100)
        try:
            import health
        except ImportError as e:
            self.skipTest(f"health.py needs the analyser's Python ({e})")
        self.health = health

    def test_the_notes_are_read_once(self):
        with open(os.path.join(self.tmp, "health-cache.json"), "w") as fh:
            json.dump({}, fh)
        with mock.patch.object(self.health, "Cache", wraps=self.health.Cache) as made, \
                mock.patch.object(self.health, "decode", lambda p: ""):
            for _ in range(3):
                usb_tidy.sound(self.tmp, self.f)
        self.assertEqual(made.call_count, 1)

    def test_the_health_checks_note_stands_while_the_file_is_as_it_was(self):
        st = os.stat(self.f)
        with open(os.path.join(self.tmp, "health-cache.json"), "w") as fh:
            json.dump({self.f: {"k": [st.st_size, st.st_mtime_ns, st.st_ino], "t": 1, "play": ""}}, fh)
        with mock.patch.object(self.health, "decode", side_effect=AssertionError("played again")):
            self.assertTrue(usb_tidy.sound(self.tmp, self.f))
        os.utime(self.f, (T0, T0))  # (changed since: played through now)
        with mock.patch.object(self.health, "decode", lambda p: "Header missing"):
            self.assertFalse(usb_tidy.sound(self.tmp, self.f))
        with mock.patch.object(self.health, "decode", lambda p: ""):
            self.assertTrue(usb_tidy.sound(self.tmp, self.f))


class SeratoFound(unittest.TestCase):
    """serato_in reads the whole tag, wherever the kind of file keeps it."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="crate-serato-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def file(self, name, data):
        p = os.path.join(self.tmp, name)
        with open(p, "wb") as f:
            f.write(data)
        return p

    @staticmethod
    def id3(body):
        n = len(body)
        return b"ID3\x04\x00\x00" + bytes([(n >> 21) & 127, (n >> 14) & 127, (n >> 7) & 127, n & 127]) + body

    def test_a_big_tag_its_middle_too(self):
        mb = 1 << 20
        tag = self.id3(b"\x00" * (3 * mb) + b"GEOB Serato Markers2" + b"\x00" * (3 * mb))  # (a 6 MB tag: big artwork)
        p = self.file("a.mp3", tag + b"\xff\xfb" * (2 * mb))
        self.assertTrue(usb_tidy.serato_in(p))
        self.assertFalse(usb_tidy.serato_in(self.file("b.mp3", self.id3(b"\x00" * 100) + b"Serato" + b"\x00" * 10)))

    def test_wav_aiff_flac_m4a(self):
        import struct
        chunk = b"id3 " + struct.pack(">I", 30) + self.id3(b"Serato Overview" + b"\x00" * 5)
        self.assertTrue(usb_tidy.serato_in(self.file("a.aiff", b"FORM" + struct.pack(">I", 4 + len(chunk) + 16) +
                                                     b"AIFF" + b"SSND" + struct.pack(">I", 8) + b"\x00" * 8 + chunk)))
        self.assertFalse(usb_tidy.serato_in(self.file("b.wav", b"RIFF\x00\x00\x00\x00WAVEdata" +
                                                      struct.pack("<I", 4) + b"\x00" * 4)))
        vc = b"\x00\x00\x00\x00" + b"SERATO_MARKERS_V2=abc"
        flac = b"fLaC" + bytes([0]) + (34).to_bytes(3, "big") + b"\x00" * 34 + bytes([0x84]) + \
            len(vc).to_bytes(3, "big") + vc + b"\xff\xf8" * 100
        self.assertTrue(usb_tidy.serato_in(self.file("c.flac", flac)))
        moov = b"moov" + b"----com.serato.dj"
        m4a = struct.pack(">I", 16) + b"ftypM4A \x00\x00\x00\x00" + struct.pack(">I", 8 + len(moov) - 4) + moov
        self.assertTrue(usb_tidy.serato_in(self.file("d.m4a", m4a)))

    def test_a_flac_with_an_id3_tag_before_it_its_blocks_too(self):
        vc = b"\x00\x00\x00\x00" + b"SERATO_MARKERS_V2=abc"
        flac = b"fLaC" + bytes([0x84]) + len(vc).to_bytes(3, "big") + vc + b"\xff\xf8" * 100
        self.assertTrue(usb_tidy.serato_in(self.file("a.flac", self.id3(b"\x00" * 40) + flac)))
        self.assertFalse(usb_tidy.serato_in(self.file("b.flac", self.id3(b"\x00" * 40) + b"fLaC" + bytes([0x80]) +
                                                      (0).to_bytes(3, "big"))))

    def test_an_m4a_cut_short_is_as_if_it_held_them(self):
        import struct
        m4a = struct.pack(">I", 16) + b"ftypM4A \x00\x00\x00\x00" + struct.pack(">I", 1) + b"mdat" + b"\x00\x00"
        self.assertTrue(usb_tidy.serato_in(self.file("a.m4a", m4a)))  # (a 64-bit size cut short: no crash)
        self.assertTrue(usb_tidy.serato_in(self.file("b.m4a", struct.pack(">I", 16) + b"ftypM4A \x00\x00\x00\x00" +
                                                     b"\x00\x00")))  # (a box header cut short)

    def test_a_flac_with_serato_data_is_not_swapped_without_it(self):
        old = self.file("old.flac", b"fLaC" + bytes([0x84]) + (25).to_bytes(3, "big") + b"\x00" * 4 +
                        b"SERATO_MARKERS_V2=abc")
        new = self.file("new.flac", b"fLaC" + bytes([0x80]) + (0).to_bytes(3, "big"))
        self.assertIs(usb_tidy.carry(old, new), False)  # (serato.carry takes an MP3's ID3 tag only: kept, asked)


@unittest.skipUnless(SERATO, "needs mutagen (the analyser's Python)")
class SeratoCarried(Base):
    def setUp(self):
        super().setUp()
        self.mac = self.write(os.path.join(self.src, "a.mp3"), b"\xff\xfb\x90\x00" + b"\x00" * 6000, T0)
        self.usbfile = os.path.join(self.crate, "a.mp3")
        shutil.copy2(self.mac, self.usbfile)
        usbcopy.note(self.dir, self.src, self.crate, ["a.mp3"])
        import serato
        serato.add_cues(self.usbfile, {0: {"ms": 9100, "name": "Build", "color": "#cc0000"}})  # set in Serato
        serato.set_grid(self.usbfile, 128.0, 0.05)
        import seratoswap
        seratoswap.keep(self.dir, self.crate, self.usbfile)
        self.checked("a.mp3")

    def test_his_serato_cues_and_grid_go_into_the_new_copy(self):
        import serato
        self.write(self.mac, b"\xff\xfb\x90\x00" + b"\x11" * 6000, T0 + MONTH)  # the Mac's swapped, same size
        self.checked("a.mp3")  # (the safety check passed the new file)
        self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[3], 1)
        self.assertEqual(serato.cues(self.usbfile)[0]["ms"], 9100)
        self.assertEqual(serato.grid(self.usbfile)[0], 128.0)
        self.assertTrue(self.read(self.usbfile).endswith(b"\x11" * 6000))  # (the Mac's sound)
        self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[3], 0)  # (no swap again: the record knows)

    def kept(self):  # (Serato wrote to the USB's copy: seratoswap.py keeps the record up with its size and time)
        import seratoswap
        seratoswap.keep(self.dir, self.crate, self.usbfile)

    def noted(self):  # (the copy record as usb.sh leaves it: both sides' Serato frames as they are now)
        usbcopy.put(self.dir, self.crate, self.usbfile, "a.mp3", mac=self.mac)

    def test_cues_he_set_on_the_mac_reach_the_usb(self):
        import serato
        self.noted()
        self.write(self.mac, b"\xff\xfb\x90\x00" + b"\x44" * 6000, T0 + MONTH)
        serato.add_cues(self.mac, {0: {"ms": 5000, "name": "Mac", "color": "#00cc00"}})  # (set on the Mac since)
        self.checked("a.mp3")  # (the safety check passed the new file)
        os.utime(self.usbfile, (T0 + 2 * MONTH, T0 + 2 * MONTH))  # (the USB's time is no say: its set didn't change)
        self.kept()
        self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[3], 1)
        self.assertEqual(serato.cues(self.usbfile)[0]["ms"], 5000)  # (the Mac's, never the USB's older ones)

    def test_a_tag_filled_in_on_the_mac_never_beats_cues_set_on_the_usb(self):
        import serato
        serato.add_cues(self.mac, {0: {"ms": 5000, "name": "Mac", "color": "#00cc00"}})
        self.noted()  # (both sets as they were)
        serato.add_cues(self.usbfile, {1: {"ms": 7000, "name": "Drop", "color": "#0000cc"}})  # (set on the USB since)
        self.kept()
        data = self.read(self.mac)
        self.write(self.mac, data[:-6000] + b"\x66" * 6000, T0 + 3 * MONTH)  # (the Mac's sound and time moved on, not
        # its Serato set: the whole file's time is no say)
        self.checked("a.mp3")  # (the safety check passed the new file)
        self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[3], 1)
        self.assertEqual(serato.cues(self.usbfile)[1]["ms"], 7000)  # (the USB's, carried)
        self.assertTrue(self.read(self.usbfile).endswith(b"\x66" * 6000))

    def test_with_no_record_of_the_sets_neither_is_dropped(self):
        import serato
        self.write(self.mac, b"\xff\xfb\x90\x00" + b"\x44" * 6000, T0 + MONTH)
        serato.add_cues(self.mac, {0: {"ms": 5000, "name": "Mac", "color": "#00cc00"}})
        t = os.path.getmtime(self.usbfile) + MONTH  # (the Mac's the newer: its swap is due, so it gets to the cues)
        os.utime(self.mac, (t, t))
        self.checked("a.mp3")  # (the safety check passed the new file as it is now)
        usbcopy.put(self.dir, self.crate, self.usbfile, "a.mp3")  # (a record from before the sets were noted)
        with mock.patch.object(usb_tidy, "carry", wraps=usb_tidy.carry) as carry:
            self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[2:4], (0, 0))
        self.assertTrue(carry.called)  # (kept because the sets can't be told apart, not for want of an approval)
        self.assertEqual(serato.cues(self.usbfile)[0]["ms"], 9100)

    def test_a_frame_changed_on_both_sides_keeps_the_usbs_and_the_macs_goes_to_the_history(self):
        import base64, serato
        self.noted()
        self.write(self.mac, b"\xff\xfb\x90\x00" + b"\x55" * 6000, T0 + MONTH)
        serato.add_cues(self.mac, {0: {"ms": 5000, "name": "Mac", "color": "#00cc00"}})
        self.checked("a.mp3")  # (the safety check passed the new file)
        mine = usbcopy.serato_frames(self.mac)["Serato Markers2"]
        serato.add_cues(self.usbfile, {1: {"ms": 7000, "name": "Drop", "color": "#0000cc"}})  # (set on the USB too)
        os.utime(self.usbfile, (T0, T0))  # (an older time: still no say)
        self.kept()
        off, moved, stuck, swapped, twice = usb_tidy.tidy(self.dir, self.src, self.crate)
        self.assertEqual((swapped, stuck), (1, 0))
        cues = serato.cues(self.usbfile)
        self.assertEqual((cues[0]["ms"], cues[1]["ms"]), (9100, 7000))  # (the deck's, the newest)
        self.assertEqual(serato.grid(self.usbfile)[0], 128.0)
        with open(os.path.join(self.dir, usb_tidy.SERATO_HISTORY)) as f:
            rows = json.load(f)
        self.assertEqual([(r["rel"], r["frame"]) for r in rows], [("a.mp3", "Serato Markers2")])
        self.assertEqual(base64.b64decode(rows[0]["data"]), mine)  # (the Mac's, kept)
        self.assertIsNone(usb_tidy.carry(self.usbfile, self.usbfile))  # (the very same set: nothing to do)

    def test_gig_cues_carried_once_stay_when_serato_on_the_mac_adds_its_own_frames(self):
        """The review's case: swap 1 carries the USB's cues into a Mac file with none; Serato on the Mac then writes
        its Overview and BeatGrid only; swap 2 must keep the gig cues (Markers2) and take the Mac's new frames."""
        import serato
        from mutagen.id3 import ID3, GEOB
        self.write(self.mac, b"\xff\xfb\x90\x00" + b"\x11" * 6000, T0 + MONTH)
        self.checked("a.mp3")  # (the safety check passed the new file)
        self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[3], 1)  # (swap 1: the cues carried)
        self.assertEqual(serato.cues(self.usbfile)[0]["ms"], 9100)
        serato.set_grid(self.mac, 120.0, 0.1)  # (Serato on the Mac analyses it)
        t = ID3(self.mac)
        t.add(GEOB(encoding=0, mime="application/octet-stream", desc="Serato Overview", data=b"\x01\x05" + b"o" * 64))
        t.save(self.mac, v2_version=4)
        os.utime(self.mac, (T0 + 2 * MONTH, T0 + 2 * MONTH))
        self.checked("a.mp3")  # (the safety check passed the new file)
        self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[3], 1)  # (swap 2)
        self.assertEqual(serato.cues(self.usbfile)[0]["ms"], 9100)  # (the gig cues, never dropped)
        self.assertIn("Serato Overview", usbcopy.serato_frames(self.usbfile))  # (the Mac's new frame)
        self.assertEqual(serato.grid(self.usbfile)[0], 120.0)  # (the grid changed on the Mac only: the Mac's)

    def test_each_frame_comes_from_the_side_that_changed_it(self):
        import serato
        self.noted()
        self.write(self.mac, b"\xff\xfb\x90\x00" + b"\x77" * 6000, T0 + MONTH)
        serato.add_cues(self.mac, {0: {"ms": 5000, "name": "Mac", "color": "#00cc00"}})  # (cues: the Mac's changed)
        self.checked("a.mp3")  # (the safety check passed the new file)
        serato.set_grid(self.usbfile, 126.0, 0.05)  # (the grid: the USB's changed)
        self.kept()
        self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[3], 1)
        self.assertEqual(serato.cues(self.usbfile)[0]["ms"], 5000)
        self.assertEqual(serato.grid(self.usbfile)[0], 126.0)
        self.assertFalse(os.path.exists(os.path.join(self.dir, usb_tidy.SERATO_HISTORY)))  # (nothing lost)

    def test_without_mutagen_here_the_analysers_python_carries_them(self):
        import serato
        self.write(self.mac, b"\xff\xfb\x90\x00" + b"\x22" * 6000, T0 + MONTH)
        self.checked("a.mp3")  # (the safety check passed the new file)
        calls = []
        real = serato.carry

        def no_mutagen(old, new, only=None):
            calls.append(old)
            raise ImportError("no mutagen in the Mac's own Python")
        with mock.patch.object(serato, "carry", no_mutagen), mock.patch.object(usb_tidy, "analyser", lambda: "py"), \
                mock.patch("subprocess.run", lambda cmd, **kw: mock.Mock(returncode=0 if real(cmd[-2], cmd[-1]) else 1)):
            self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[3], 1)
        self.assertEqual(len(calls), 1)
        self.assertEqual(serato.cues(self.usbfile)[0]["ms"], 9100)

    def test_a_carry_that_carried_nothing_keeps_the_old_copy(self):
        import serato
        self.write(self.mac, b"\xff\xfb\x90\x00" + b"\x44" * 6000, T0 + MONTH)
        with mock.patch.object(serato, "carry", lambda old, new, only=None: 0):  # (nothing written, no error)
            self.assertIs(usb_tidy.carry(self.usbfile, self.mac), False)
        with mock.patch.object(serato, "carry", side_effect=ImportError), \
                mock.patch.object(usb_tidy, "analyser", lambda: "py"), \
                mock.patch("subprocess.run", lambda cmd, **kw: mock.Mock(returncode=0)):  # (it said yes, wrote none)
            self.assertIs(usb_tidy.carry(self.usbfile, self.mac), False)
        self.assertIs(usb_tidy.carry(self.usbfile, self.mac), True)

    def test_the_cli(self):
        import subprocess, serato
        other = self.write(os.path.join(self.tmp, "b.mp3"), b"\xff\xfb\x90\x00" + b"\x33" * 6000, T0)
        r = subprocess.run([sys.executable, os.path.join(HERE, "serato.py"), "carry", self.usbfile, other])
        self.assertEqual(r.returncode, 0)
        self.assertEqual(serato.cues(other)[0]["name"], "Build")


class ReviewFixes(Base):
    """What the reviews of the swap found (PR 159): each one's case, kept from coming back."""

    def setUp(self):
        super().setUp()
        self.mac = self.write(os.path.join(self.src, "a.mp3"), b"\xff\xfb" + b"N" * 5000, T0 + MONTH)
        self.usbfile = self.write(os.path.join(self.crate, "a.mp3"), b"\xff\xfb" + b"O" * 5000, T0)
        self.checked("a.mp3")
        usbcopy.put(self.dir, self.crate, self.usbfile, "a.mp3")

    def left(self):
        return sorted(f for f in os.listdir(self.crate) if f.startswith(".crate-"))

    def test_a_dj_app_opened_during_the_copy_stops_it_before_the_rename(self):
        asks = iter([set(), {"rekordbox"}])
        with mock.patch.object(usb_tidy, "decks_open", lambda: next(asks, {"rekordbox"})):
            self.assertEqual(usb_tidy.swap(self.crate, self.mac, self.usbfile, self.dir, "a.mp3"), usb_tidy.BUSY)
        self.assertEqual(self.read(self.usbfile), b"\xff\xfb" + b"O" * 5000)
        self.assertEqual(self.left(), [])
        self.assertEqual(self.trashed(), [])

    def test_a_dj_app_opened_while_the_old_copy_is_kept_stops_the_rename(self):
        real = usb_tidy.keep_old

        def keep(dest, p):
            to = real(dest, p)
            self.apps = {"Serato DJ Pro"}  # (opened while the old copy went to the Trash)
            return to
        with mock.patch.object(usb_tidy, "keep_old", keep):
            self.assertEqual(usb_tidy.swap(self.crate, self.mac, self.usbfile, self.dir, "a.mp3"), usb_tidy.BUSY)
        self.assertEqual(self.read(self.usbfile), b"\xff\xfb" + b"O" * 5000)
        self.assertEqual(self.left(), [])
        self.assertEqual(self.trashed(), [])
        self.assertEqual(usbcopy.stick(usbcopy.load(self.dir), self.crate).get("swap") or {}, {})

    def test_a_swap_cut_after_its_rename_is_recorded_as_the_new_copy(self):
        with mock.patch.object(usbcopy, "put", side_effect=KeyboardInterrupt):  # (quit right after the rename)
            with self.assertRaises(KeyboardInterrupt):
                usb_tidy.put_in(self.crate, self.mac, self.usbfile, self.dir, "a.mp3")
        self.assertEqual(self.read(self.usbfile), self.read(self.mac))
        e = usbcopy.entry(usbcopy.load(self.dir), self.crate)["files"]["a.mp3"]
        self.assertNotIn("mac", e)  # (the old copy's record)
        usbcopy.pending(self.dir, self.src, self.crate)
        e = usbcopy.entry(usbcopy.load(self.dir), self.crate)["files"]["a.mp3"]
        self.assertEqual(e["mac"], list(usbcopy.stat(self.mac)))  # (the new copy's, made from the Mac's file)
        self.assertTrue(usbcopy.mine(self.dir, self.crate, self.usbfile))
        self.assertEqual(usbcopy.stick(usbcopy.load(self.dir), self.crate).get("swap") or {}, {})
        self.write(self.mac, b"\xff\xfb" + b"Z" * 5000, T0 + 2 * MONTH)  # (a newer Mac file still follows)
        self.checked("a.mp3")  # (the safety check passed the new file)
        self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[3], 1)
        self.assertEqual(self.read(self.usbfile), self.read(self.mac))

    def test_a_dj_app_opened_during_a_batch_stops_the_rest(self):
        self.write(os.path.join(self.src, "b.mp3"), b"\xff\xfb" + b"M" * 5000, T0 + MONTH)
        b = self.write(os.path.join(self.crate, "b.mp3"), b"\xff\xfb" + b"P" * 5000, T0)
        self.checked("a.mp3", "b.mp3")
        usbcopy.put(self.dir, self.crate, b, "b.mp3")
        real = usb_tidy.put_in

        def put_in(*a, **kw):
            r = real(*a, **kw)
            self.apps = {"Serato DJ Pro"}  # (opened right after the first swap)
            return r
        with mock.patch.object(usb_tidy, "put_in", put_in):
            self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[3], 1)
        self.assertEqual(sorted(self.read(p)[2:3] for p in (self.usbfile, b)), [b"N", b"P"])

    def test_a_swap_that_waits_keeps_its_filled_in_note(self):
        with open(os.path.join(self.dir, usb_tidy.FILLED), "w") as f:
            f.write("a.mp3\t1\n")
        self.apps = {"Engine DJ"}
        usb_tidy.tidy(self.dir, self.src, self.crate)
        self.assertEqual([r[0] for r in usb_tidy.rows(self.dir, usb_tidy.FILLED)], ["a.mp3"])
        self.apps = set()
        self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[3], 1)
        self.assertEqual(usb_tidy.rows(self.dir, usb_tidy.FILLED), [])

    def test_a_mac_file_rewritten_within_two_seconds_is_still_newer(self):
        shutil.copy2(self.mac, self.usbfile)
        usbcopy.note(self.dir, self.src, self.crate, ["a.mp3"])
        self.write(self.mac, b"\xff\xfb" + b"Z" * 5000, T0 + MONTH + 1)  # (the same size, a second on)
        self.checked("a.mp3")  # (the safety check passed the new file)
        self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[3], 1)
        self.assertEqual(self.read(self.usbfile), self.read(self.mac))

    def test_a_file_that_cant_be_read_is_neither_swapped_nor_noted(self):
        shutil.copy2(self.mac, self.usbfile)
        usbcopy.note(self.dir, self.src, self.crate, ["a.mp3"])
        os.utime(self.mac, (T0 + 2 * MONTH, T0 + 2 * MONTH))
        before = usbcopy.entry(usbcopy.load(self.dir), self.crate)["files"]["a.mp3"]
        with mock.patch.object(usb_tidy.filecmp, "cmp", side_effect=OSError(5, "EIO")), \
                mock.patch.object(usb_tidy, "swap", side_effect=AssertionError("swapped")):
            self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[3], 0)
        self.assertEqual(usbcopy.entry(usbcopy.load(self.dir), self.crate)["files"]["a.mp3"], before)

    def test_without_his_cues_the_copy_is_made_again_after_a_failed_carry(self):
        def spoil(old, new, rec=None, *a):
            with open(new, "r+b") as f:
                f.write(b"\xff\xfbHALF")  # (a transfer cut part way)
            return False
        with mock.patch.object(usb_tidy, "carry", spoil), mock.patch.object(usb_tidy, "serato_in", lambda p: True):
            usb_tidy.put_in(self.crate, self.mac, self.usbfile, self.dir, "a.mp3", keep=False)
        self.assertEqual(self.read(self.usbfile), self.read(self.mac))

    def test_another_songs_old_bytes_are_no_proof(self):
        os.remove(self.usbfile)
        with usbcopy.held(self.dir):
            data = usbcopy.load(self.dir)
            usbcopy.stick(data, self.crate)["files"].clear()
            usbcopy.save(self.dir, data)
        old = b"\xff\xfb" + b"O" * 5000
        self.write(self.usbfile, old, T0)
        self.retired(old, "b.mp3")  # (the same bytes, swapped out as another song)
        self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[3], 0)
        self.assertEqual(self.read(self.usbfile), old)
        self.retired(old, "Old Name.mp3")  # (as this song before it was renamed on the Mac: dj-moved.tsv)
        with open(os.path.join(self.dir, usb_tidy.MOVES), "w") as f:
            f.write("Old Name.mp3\ta.mp3\n")
        self.assertTrue(usb_tidy.proven(self.dir, self.crate, self.usbfile, "a.mp3"))

    def test_a_song_of_the_same_name_in_another_folder_is_no_proof(self):
        old = b"\xff\xfb" + b"O" * 5000
        self.retired(old, "Sets/A/Intro.mp3")  # (another song's old bytes: the same file name, another folder)
        p = self.write(os.path.join(self.crate, "Sets", "B", "Intro.mp3"), old, T0)
        self.assertFalse(usb_tidy.proven(self.dir, self.crate, p, "Sets/B/Intro.mp3"))
        self.assertTrue(usb_tidy.proven(self.dir, self.crate, p, "Sets/A/Intro.mp3"))
        self.retired(old, "B/Intro.mp3")  # (a shorter place is never the tail of a longer one: another song's)
        self.assertFalse(usb_tidy.proven(self.dir, self.crate, p, "Sets/B/Intro.mp3"))

    def test_a_cut_swap_is_put_back_though_its_song_isnt_in_this_run(self):
        real = os.replace

        def replace(a, b):
            if os.path.dirname(b) != self.crate:
                return real(a, b)
            os.remove(b)
            raise OSError(5, "unplugged")
        with mock.patch("os.replace", replace), mock.patch("os.rename", side_effect=OSError(5, "unplugged")):
            usb_tidy.tidy(self.dir, self.src, self.crate)
        self.assertFalse(os.path.exists(self.usbfile))
        self.checked()  # (the next run: a.mp3 not among the songs it looks at)
        usb_tidy.doubles(self.src, self.crate, [], d=self.dir)
        self.assertEqual(self.read(self.usbfile), self.read(self.mac))
        self.assertEqual(self.left(), [])

    def test_a_mac_file_changed_again_after_a_cut_swap_still_follows(self):
        real = os.replace

        def replace(a, b):
            if os.path.dirname(b) != self.crate:
                return real(a, b)
            os.remove(b)
            raise OSError(5, "unplugged")
        with mock.patch("os.replace", replace), mock.patch("os.rename", side_effect=OSError(5, "unplugged")):
            usb_tidy.tidy(self.dir, self.src, self.crate)
        self.write(self.mac, b"\xff\xfb" + b"Y" * 5000, T0 + 2 * MONTH)  # (swapped again on the Mac meanwhile)
        self.checked("a.mp3")  # (the safety check passed the new file)
        usb_tidy.tidy(self.dir, self.src, self.crate)
        self.assertEqual(self.read(self.usbfile), self.read(self.mac))

    def test_a_note_that_cant_be_written_never_stops_the_macs_swap(self):
        with mock.patch.object(usbcopy, "held", side_effect=OSError(28, "No space left")):
            self.assertFalse(usbcopy.retire(self.dir, self.mac, "a.mp3"))


class ReviewRound4(Base):
    """The fourth review of the swap (PR 159): each case kept from coming back."""

    def setUp(self):
        super().setUp()
        self.mac = self.write(os.path.join(self.src, "a.mp3"), b"\xff\xfb" + b"N" * 5000, T0 + MONTH)
        self.old = b"\xff\xfb" + b"O" * 5000
        self.usbfile = self.write(os.path.join(self.crate, "a.mp3"), self.old, T0)
        self.checked("a.mp3")

    def test_a_shorter_place_is_never_another_songs_tail(self):
        self.retired(self.old, "Intro.mp3")  # (a top-level song's old bytes)
        p = self.write(os.path.join(self.crate, "Sets", "B", "Intro.mp3"), self.old, T0)
        self.assertFalse(usb_tidy.proven(self.dir, self.crate, p, "Sets/B/Intro.mp3"))
        self.assertFalse(usbcopy.same_song(usbcopy.named("Intro.mp3"), usbcopy.named("Sets/B/Intro.mp3")))
        self.assertTrue(usbcopy.same_song(usbcopy.named("Sets/B/Intro.mp3"), usbcopy.named("sets/b/INTRO.mp3")))

    def test_a_record_from_before_mac_follows_a_swap_that_kept_the_old_time(self):
        usbcopy.put(self.dir, self.crate, self.usbfile, "a.mp3")  # (a record from before "mac" was kept)
        os.utime(self.mac, (T0 - MONTH, T0 - MONTH))  # (the Mac's swapped, same size, the good copy's older time)
        self.checked("a.mp3")  # (the safety check passed the new file)
        self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[3], 0)  # (no proof: it stays)
        self.retired(self.old, "a.mp3")  # (its very bytes: the Mac file The Crate swapped out)
        self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[3], 1)
        self.assertEqual(self.read(self.usbfile), self.read(self.mac))

    def test_the_retired_list_is_read_once_a_run(self):
        shutil.copy2(self.mac, self.usbfile)
        b = self.write(os.path.join(self.src, "b.mp3"), b"\xff\xfb" + b"B" * 5000, T0)
        shutil.copy2(b, os.path.join(self.crate, "b.mp3"))
        self.checked("a.mp3", "b.mp3")
        usbcopy.note(self.dir, self.src, self.crate, ["a.mp3", "b.mp3"])  # (records of the Mac's files: unchanged)
        self.retired(b"\xff\xfb" + b"X" * 5000)
        with mock.patch.object(usbcopy, "retired_sums", wraps=usbcopy.retired_sums) as read:
            self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[3], 0)
        self.assertEqual(read.call_count, 1)

    def test_the_record_says_the_mac_file_the_copy_was_made_from(self):
        usbcopy.put(self.dir, self.crate, self.usbfile, "a.mp3")
        was, real = usbcopy.stat(self.mac), usb_tidy.keep_old

        def keep_old(dest, p):  # (the Mac's file changes again while the old copy is kept)
            self.write(self.mac, b"\xff\xfb" + b"M" * 6000, T0 + 2 * MONTH)
            return real(dest, p)
        with mock.patch.object(usb_tidy, "keep_old", keep_old):
            usb_tidy.put_in(self.crate, self.mac, self.usbfile, self.dir, "a.mp3")
        self.assertEqual(self.read(self.usbfile), b"\xff\xfb" + b"N" * 5000)
        self.assertEqual(usbcopy.entry(usbcopy.load(self.dir), self.crate)["files"]["a.mp3"]["mac"], list(was))
        self.assertTrue(usb_tidy.older(self.dir, self.crate, self.mac, self.usbfile))  # (so the newer one follows)

    def test_a_new_copy_that_cant_be_read_back_is_never_renamed_in(self):
        usbcopy.put(self.dir, self.crate, self.usbfile, "a.mp3")
        real, late = usbcopy.sha, []

        def carry(old, new, rec=None, *a):  # (cues carried in; then the USB can't be read)
            late.append(1)
            return True
        with mock.patch.object(usbcopy, "sha", lambda p: "" if late else real(p)), \
                mock.patch.object(usb_tidy, "carry", carry):
            with self.assertRaises(OSError):
                usb_tidy.put_in(self.crate, self.mac, self.usbfile, self.dir, "a.mp3")
        self.assertEqual(self.read(self.usbfile), self.old)
        self.assertEqual(self.trashed(), [])
        self.assertEqual([f for f in os.listdir(self.crate) if f.startswith(".crate-")], [])

    @staticmethod
    def riff(big, chunks):  # (a WAV, or with big an AIFF: its chunks as they are)
        n = (lambda x: x.to_bytes(4, "big")) if big else (lambda x: x.to_bytes(4, "little"))
        body = b"".join(k + n(len(v)) + v + b"\x00" * (len(v) & 1) for k, v in chunks)
        return (b"FORM" if big else b"RIFF") + n(4 + len(body)) + (b"AIFF" if big else b"WAVE") + body

    def test_serato_frames_in_a_wav_or_aiffs_id3_chunk_are_read(self):
        body = b"\x00application/octet-stream\x00\x00Serato Markers2\x00\x01\x01cues"
        frame = b"GEOB" + len(body).to_bytes(4, "big") + b"\x00\x00" + body  # (a size under 128: the same in 2.4)
        tag = b"ID3\x04\x00\x00\x00\x00\x00" + bytes([len(frame) + 10]) + frame + b"\x00" * 10
        for name, big, sound, kind in (("w.wav", False, b"fmt ", b"id3 "), ("w.aiff", True, b"COMM", b"ID3 ")):
            p = self.write(os.path.join(self.tmp, name), self.riff(big, [(sound, b"\x00" * 18), (kind, tag)]), T0)
            self.assertEqual(usbcopy.frames(p), [body], name)
            self.assertEqual(list(usbcopy.serato_frames(p)), ["Serato Markers2"], name)
            p = self.write(os.path.join(self.tmp, "no-" + name), self.riff(big, [(sound, b"\x00" * 18)]), T0)
            self.assertEqual(usbcopy.frames(p), [], name)  # (no ID3 chunk: none)

    @unittest.skipUnless(SERATO, "needs mutagen (the analyser's Python)")
    def test_his_cues_in_a_wav_go_along_in_a_swap(self):
        import serato, wave
        mac, usb = os.path.join(self.src, "w.wav"), os.path.join(self.crate, "w.wav")
        for p, x in ((mac, 1), (usb, 2)):
            with wave.open(p, "wb") as w:
                w.setnchannels(1), w.setsampwidth(2), w.setframerate(8000)
                w.writeframes(bytes([x]) * 4000)
        serato.add_cues(usb, {0: {"ms": 9100, "name": "Build", "color": "#cc0000"}})  # (set on a deck)
        usb_tidy.put_in(self.crate, mac, usb, self.dir, "w.wav")
        self.assertEqual(serato.cues(usb)[0]["ms"], 9100)
        with wave.open(usb) as w:
            self.assertEqual(w.readframes(2000), bytes([1]) * 4000)  # (the Mac's sound)


class SeratoInUtf16(unittest.TestCase):
    """ID3 may keep a frame's description in UTF-16: Serato's frames are found either way."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="crate-serato16-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def tag(self, body):
        n = len(body)
        return b"ID3\x04\x00\x00" + bytes([(n >> 21) & 127, (n >> 14) & 127, (n >> 7) & 127, n & 127]) + body

    def test_found_in_a_utf16_description(self):
        for enc in ("utf-16-le", "utf-16-be"):
            desc = "Serato Markers2".encode(enc)
            body = b"\x01application/octet-stream\x00\x00" + desc + b"\x00\x00" + b"data"
            frame = b"GEOB" + len(body).to_bytes(4, "big") + b"\x00\x00" + body  # (a size under 128: the same in 2.4)
            p = os.path.join(self.tmp, f"{enc}.mp3")
            with open(p, "wb") as f:
                f.write(self.tag(frame + b"\x00" * 20) + b"\xff\xfb" * 100)
            self.assertTrue(usb_tidy.serato_in(p), enc)
            self.assertEqual(len(usbcopy.frames(p)), 1, enc)

    def test_a_word_cut_between_two_reads(self):
        p = os.path.join(self.tmp, "a.wav")
        with open(p, "wb") as f:
            f.write(b"RIFX" + b"\x00" * ((1 << 20) - 7) + "Serato ".encode("utf-16-le") + b"\x00" * 100)
        self.assertTrue(usb_tidy.serato_in(p))


class HealthSwapsTheUsbCopy(Base):
    """The health check plays the USB's own file through; a damaged one that is The Crate's older copy gets the
    Mac's good copy by itself (it used to wait for his press when the times differed)."""

    def setUp(self):
        super().setUp()
        try:
            import health
        except ImportError as e:
            self.skipTest(f"health.py needs the analyser's Python ({e})")
        self.health = health
        self.vol = self.tmp
        with open(os.path.join(self.dir, "usb.txt"), "w") as f:
            f.write("LEXAR")
        self.mac = self.write(os.path.join(self.src, "Frostbite.mp3"), b"\xff\xfb" + b"G" * 4000, T0 + MONTH)
        self.usbfile = self.write(os.path.join(self.crate, "Frostbite.mp3"),
                                  b"\xff\xfb" + b"G" * 1500 + b"BAD!" * 125 + b"G" * 2000, T0)
        self.checked("Frostbite.mp3")
        played = []
        self.played = played

        def decode(p, tool=None):
            played.append(p)
            return "" if self.read(p).count(b"BAD!") == 0 else "[mp3float] Header missing"
        for x in (mock.patch.object(health, "decode", decode), mock.patch.object(health, "secs", lambda p: 200.0),
                  mock.patch("usb_ask.ready", lambda d, u: True),
                  mock.patch.object(health, "MASTER", os.path.join(self.tmp, "no-master.db")),
                  mock.patch.object(health, "soundcloud_again", lambda d, link, into: "")):
            x.start()
            self.addCleanup(x.stop)

    def go(self):
        return self.health.run(self.dir, self.src, self.vol, rb_open=False, workers=2,
                               master_db=os.path.join(self.tmp, "no-master.db"))

    def test_the_damaged_usb_copy_gets_the_macs_good_one(self):
        self.retired(self.read(self.usbfile))  # (The Crate's own older copy: its bytes a file it swapped out)
        out = self.go()
        self.assertIn(self.usbfile, self.played)  # (the USB's own file, not the Mac's stand-in)
        self.assertEqual(out["counts"]["fixed"], 1, json.dumps(out["items"]))
        self.assertEqual(self.read(self.usbfile), self.read(self.mac))
        self.assertEqual(self.trashed(), ["Frostbite.mp3"])
        self.assertTrue(usbcopy.mine(self.dir, self.crate, self.usbfile))

    def test_a_mac_file_the_safety_check_hasnt_passed_never_goes_on(self):
        old = self.read(self.usbfile)
        self.retired(old)
        self.checked()  # (ClamAV couldn't run: the file stays in the music folder, off safety-ok.tsv)
        out = self.go()
        self.assertEqual(out["counts"]["fixed"], 0)
        self.assertEqual(out["items"][0]["act"], "wait")
        self.assertIn("safety check", out["items"][0]["what"])
        self.health.agree(self.dir, self.usbfile)  # (nor on his press)
        self.go()
        self.assertEqual(self.read(self.usbfile), old)
        self.checked("Frostbite.mp3")
        self.assertEqual(self.go()["counts"]["fixed"], 1)

    def test_a_mac_file_replaced_since_its_safety_check_waits_for_the_next(self):
        old = self.read(self.usbfile)
        self.retired(old)
        self.write(self.mac, b"\xff\xfb" + b"R" * 4000, T0 + 2 * MONTH)  # (another file at the same place since)
        out = self.go()
        self.assertEqual(out["counts"]["fixed"], 0, json.dumps(out["items"]))
        self.assertEqual(out["items"][0]["act"], "wait")
        self.assertIn("safety check", out["items"][0]["what"])
        self.assertEqual(self.read(self.usbfile), old)
        self.checked("Frostbite.mp3")  # (the next safety check passed it as it is now)
        self.assertEqual(self.go()["counts"]["fixed"], 1)
        self.assertEqual(self.read(self.usbfile), self.read(self.mac))

    def test_a_twin_the_safety_check_hasnt_passed_never_goes_on(self):
        os.utime(self.mac, (T0, T0))  # (its twin: the copy usb.sh made, the times agree)
        usbcopy.put(self.dir, self.crate, self.usbfile, "Frostbite.mp3")
        old = self.read(self.usbfile)
        self.checked()
        out = self.go()
        self.assertEqual(out["counts"]["fixed"], 0, json.dumps(out["items"]))
        self.assertEqual(self.read(self.usbfile), old)
        self.checked("Frostbite.mp3")
        self.assertEqual(self.go()["counts"]["fixed"], 1)

    def test_frostbite_no_record_and_no_proof_waits_for_his_press(self):
        old = self.read(self.usbfile)  # (the live case: the same size, the Mac's newer, no record, no hash of it kept)
        out = self.go()
        self.assertEqual(out["counts"]["fixed"], 0)
        self.assertEqual((out["items"][0]["fix"], out["items"][0]["act"]), ("yours", "mac"))
        self.assertEqual(self.read(self.usbfile), old)
        self.assertEqual(self.trashed(), [])
        self.health.agree(self.dir, self.usbfile)  # his press: swapped
        self.assertEqual(self.go()["counts"]["fixed"], 1)
        self.assertEqual(self.read(self.usbfile), self.read(self.mac))
        self.assertEqual(self.trashed(), ["Frostbite.mp3"])

    def test_serato_that_cant_go_along_keeps_it_and_asks(self):
        old = self.read(self.usbfile)
        self.retired(old)
        with mock.patch.object(usb_tidy, "carry", lambda a, b, rec=None, *x: False):
            out = self.go()
            self.assertEqual(out["counts"]["fixed"], 0)
            self.assertEqual((out["items"][0]["fix"], out["items"][0]["act"]), ("yours", "mac"))
            self.assertIn("Serato", out["items"][0]["what"])
            self.assertEqual(self.read(self.usbfile), old)  # (never swapped without them, by itself)
            self.assertEqual(self.trashed(), [])
            self.assertEqual([f for f in os.listdir(self.crate) if f.startswith(".crate-")], [])
            self.health.agree(self.dir, self.usbfile)  # his press: swapped without them
            self.assertEqual(self.go()["counts"]["fixed"], 1)
        self.assertEqual(self.read(self.usbfile), self.read(self.mac))

    def test_not_while_a_dj_app_is_open(self):
        self.retired(self.read(self.usbfile))
        self.apps = {"Serato DJ Pro"}
        out = self.go()
        self.assertEqual(out["counts"]["fixed"], 0)
        self.assertIn(b"BAD!", self.read(self.usbfile))
        self.assertEqual(out["items"][0]["act"], "wait")  # (said as it is: not "his own copy")
        self.assertIn("once Serato DJ Pro is closed", out["items"][0]["what"])

    def test_a_twin_copy_whose_cues_cant_go_along_is_kept_and_asked(self):
        os.utime(self.mac, (T0, T0))  # (its twin: the copy usb.sh made, the times agree)
        self.checked("Frostbite.mp3")  # (the safety check passed it as it is now)
        usbcopy.put(self.dir, self.crate, self.usbfile, "Frostbite.mp3")  # (The Crate's on record)
        old = self.read(self.usbfile)
        with mock.patch.object(usb_tidy, "carry", lambda a, b, rec=None, *x: False):
            out = self.go()
            self.assertEqual(out["counts"]["fixed"], 0, json.dumps(out["items"]))
            self.assertEqual((out["items"][0]["fix"], out["items"][0]["act"]), ("yours", "mac"))
            self.assertEqual(self.read(self.usbfile), old)
            self.health.agree(self.dir, self.usbfile)
            self.assertEqual(self.go()["counts"]["fixed"], 1)
        self.assertEqual(self.read(self.usbfile), self.read(self.mac))
        self.assertNotIn(self.usbfile, self.health.agreed(self.dir))  # (his press used once)

    def test_a_twin_copy_waits_while_a_dj_app_is_open(self):
        os.utime(self.mac, (T0, T0))
        self.checked("Frostbite.mp3")
        usbcopy.put(self.dir, self.crate, self.usbfile, "Frostbite.mp3")
        self.apps = {"rekordbox"}
        out = self.go()
        self.assertEqual(out["counts"]["fixed"], 0)
        self.assertEqual(out["items"][0]["act"], "wait")
        self.assertIn(b"BAD!", self.read(self.usbfile))

    def test_the_macs_swap_notes_the_old_files_bytes(self):
        bad = self.write(os.path.join(self.src, "Gone.mp3"), b"\xff\xfb" + b"BAD!" * 300, T0)
        good = self.write(os.path.join(self.tmp, "in", "Gone.mp3"), b"\xff\xfb" + b"G" * 1200, T0 + MONTH)
        was = self.read(bad)
        copy = self.write(os.path.join(self.tmp, "usbcopy.mp3"), was, T0)
        import aiff, safety
        bin_ = os.path.join(self.tmp, "MacTrash")
        with mock.patch.object(safety, "vet", lambda d, p: ""), \
                mock.patch.object(aiff, "trash", lambda d, p, why: shutil.move(p, os.path.join(bin_, "x")) if
                                  os.makedirs(bin_, exist_ok=True) is None else ""):
            self.assertTrue(self.health.fix_copy(self.dir, bad, good, self.src, self.crate))
        self.assertEqual(self.read(bad), self.read(good))
        self.assertTrue(usbcopy.retired(self.dir, copy, {"Gone.mp3"}))  # (so the USB's copy of the old file can follow it)
        self.assertFalse(usbcopy.retired(self.dir, copy, {"Other.mp3"}))  # (only as that song)

    def test_one_the_record_says_is_his_waits_for_his_press(self):
        with usbcopy.held(self.dir):
            data = usbcopy.load(self.dir)
            usbcopy.stick(data, self.crate)["files"]["Frostbite.mp3"] = {"rel": "Frostbite.mp3", "size": 1, "mtime": 1}
            usbcopy.save(self.dir, data)
        out = self.go()
        self.assertEqual(out["counts"]["fixed"], 0)
        self.assertEqual(out["items"][0]["act"], "mac")
        self.assertIn(b"BAD!", self.read(self.usbfile))


class TidyReview(Base):
    """The Codex review of the USB tidy and swap: each case kept from coming back."""

    def setUp(self):
        super().setUp()
        self.mac = self.write(os.path.join(self.src, "a.mp3"), b"\xff\xfb" + b"N" * 5000, T0 + MONTH)
        self.usbfile = self.write(os.path.join(self.crate, "a.mp3"), b"\xff\xfb" + b"O" * 5000, T0)
        self.checked("a.mp3")
        usbcopy.put(self.dir, self.crate, self.usbfile, "a.mp3")

    def test_a_mac_file_replaced_since_its_safety_check_waits_with_its_note(self):
        with open(os.path.join(self.dir, usb_tidy.FILLED), "w") as f:
            f.write("a.mp3\t1\n")
        self.write(self.mac, b"\xff\xfb" + b"R" * 5000, T0 + 2 * MONTH)  # (replaced, the same size, not checked yet)
        old = self.read(self.usbfile)
        self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[2:4], (0, 0))
        self.assertEqual(self.read(self.usbfile), old)
        self.assertEqual([r[0] for r in usb_tidy.rows(self.dir, usb_tidy.FILLED)], ["a.mp3"])  # (kept for the next)
        self.checked("a.mp3")
        self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[3], 1)
        self.assertEqual(self.read(self.usbfile), self.read(self.mac))

    def test_a_mac_file_replaced_after_the_approvals_were_read_is_never_copied(self):
        ok = usb_tidy.approvals(self.dir, self.src)
        self.write(self.mac, b"\xff\xfb" + b"R" * 5000, T0 + 2 * MONTH)  # (replaced while the run looked)
        old = self.read(self.usbfile)
        with mock.patch.object(usb_tidy, "approvals", lambda d, src: ok):
            self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[2:4], (0, 0))
        self.assertEqual(self.read(self.usbfile), old)
        self.assertEqual(usb_tidy.swap(self.crate, self.mac, self.usbfile, self.dir, "a.mp3", safe=ok["a.mp3"]),
                         usb_tidy.WAIT)
        self.assertEqual(sorted(f for f in os.listdir(self.crate) if f.startswith(".crate-")), [])
        self.assertEqual(self.trashed(), [])

    def test_another_songs_copy_renamed_to_its_name_is_never_replaced(self):
        # (b.mp3 renamed to a.mp3 on the USB in Finder: usbcopy.keep followed it, its record still says b.mp3)
        e = usbcopy.load(self.dir)
        usbcopy.entry(e, self.crate)["files"]["a.mp3"]["rel"] = "b.mp3"
        usbcopy.save(self.dir, e)
        old = self.read(self.usbfile)
        self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[2:4], (0, 0))
        self.assertEqual(self.read(self.usbfile), old)

    def test_a_song_that_moved_on_the_mac_is_still_its_own(self):
        e = usbcopy.load(self.dir)  # (copied as Old/a.mp3; moved to a.mp3 on the Mac since: dj-moved.tsv)
        usbcopy.entry(e, self.crate)["files"]["a.mp3"]["rel"] = "Old/a.mp3"
        usbcopy.save(self.dir, e)
        with open(os.path.join(self.dir, usb_tidy.MOVES), "w") as f:
            f.write("Old/a.mp3\ta.mp3\n")
        self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[3], 1)
        self.assertEqual(self.read(self.usbfile), self.read(self.mac))

    def flac(self, p, comment):  # (an ID3 tag before the FLAC, Serato's set in the FLAC's own comments)
        block = b"serato_markers_v2=" + comment
        return self.write(p, b"ID3\x04\x00\x00\x00\x00\x00\x00" + b"fLaC" + bytes([0x84]) +
                          len(block).to_bytes(3, "big") + block + b"\x00" * 100, T0)

    def test_serato_in_a_flacs_own_comments_behind_an_id3_tag_is_never_dropped(self):
        old = self.flac(os.path.join(self.tmp, "old.flac"), b"USB-CUES")
        new = self.flac(os.path.join(self.tmp, "new.flac"), b"MAC-CUES")
        self.assertTrue(usb_tidy.serato_in(old) and usb_tidy.serato_in(new))
        self.assertIsNone(usbcopy.frames(old))  # (its ID3 tag isn't where they are: it can't be told)
        self.assertIs(usb_tidy.carry(old, new), False)  # (so the old copy stays, he is asked)

    def test_a_mac_file_rewritten_a_second_after_the_copy_isnt_noted_as_the_one_copied(self):
        shutil.copy2(self.mac, self.usbfile)  # (rsync copied it)
        self.write(self.mac, b"\xff\xfb" + b"Z" * 5000, T0 + MONTH + 1)  # (rewritten a second on, the same size)
        self.checked("a.mp3")  # (the safety check passed the new file)
        usbcopy.note(self.dir, self.src, self.crate, ["a.mp3"])
        e = usbcopy.entry(usbcopy.load(self.dir), self.crate)["files"]["a.mp3"]
        self.assertNotEqual(e.get("mac"), list(usbcopy.stat(self.mac)))
        self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[3], 1)  # (the next tidy swaps the stale copy)
        self.assertEqual(self.read(self.usbfile), self.read(self.mac))
        e = usbcopy.entry(usbcopy.load(self.dir), self.crate)["files"]["a.mp3"]
        self.assertEqual(e["mac"], list(usbcopy.stat(self.mac)))
        self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[3], 0)  # (once)

    def test_a_copy_whose_bytes_couldnt_be_compared_is_compared_again_next_tidy(self):
        shutil.copy2(self.mac, self.usbfile)
        os.utime(self.usbfile, (T0 + MONTH + 1, T0 + MONTH + 1))  # (FAT's rounding: the same bytes)
        import filecmp
        with mock.patch.object(filecmp, "cmp", side_effect=OSError("unplugged a moment")):
            usbcopy.note(self.dir, self.src, self.crate, ["a.mp3"])
        with mock.patch.object(usb_tidy, "swap", side_effect=AssertionError("copied")):
            self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[3], 0)  # (the same bytes: nothing copied)
        e = usbcopy.entry(usbcopy.load(self.dir), self.crate)["files"]["a.mp3"]
        self.assertEqual(e["mac"], list(usbcopy.stat(self.mac)))  # (and the record caught up)

    def test_a_usb_file_replaced_while_the_copies_were_noted_is_never_taken_for_the_crates(self):
        b_mac = self.write(os.path.join(self.src, "b.mp3"), b"\xff\xfb" + b"B" * 5000, T0 + MONTH)
        b_usb = os.path.join(self.crate, "b.mp3")
        shutil.copy2(self.mac, self.usbfile)  # (rsync copied both; b's time rounded by FAT, so its bytes are read)
        shutil.copy2(b_mac, b_usb)
        os.utime(b_usb, (T0 + MONTH + 1, T0 + MONTH + 1))
        import filecmp
        real = filecmp.cmp

        def slow(a, b, shallow=True):  # (while b is read, a.mp3 on the USB is replaced in Finder)
            self.write(self.usbfile, b"\xff\xfb" + b"H" * 7000, T0 + 3 * MONTH)
            return real(a, b, shallow=shallow)
        with mock.patch.object(filecmp, "cmp", slow):
            usbcopy.note(self.dir, self.src, self.crate, ["a.mp3", "b.mp3"])
        self.assertFalse(usbcopy.mine(self.dir, self.crate, self.usbfile))  # (his file now: never noted as ours)
        self.assertTrue(usbcopy.mine(self.dir, self.crate, b_usb))
        self.assertEqual(usbcopy.entry(usbcopy.load(self.dir), self.crate)["files"]["b.mp3"]["mac"],
                         list(usbcopy.stat(b_mac)))

    def test_a_later_usb_file_replaced_while_an_earlier_one_is_compared_is_never_taken_for_the_crates(self):
        b_mac = self.write(os.path.join(self.src, "b.mp3"), b"\xff\xfb" + b"B" * 5000, T0 + MONTH)
        b_usb = os.path.join(self.crate, "b.mp3")
        shutil.copy2(self.mac, self.usbfile)  # (rsync copied both; a's time rounded by FAT, so its bytes are read)
        os.utime(self.usbfile, (T0 + MONTH + 1, T0 + MONTH + 1))
        shutil.copy2(b_mac, b_usb)
        import filecmp
        real = filecmp.cmp

        def slow(a, b, shallow=True):  # (while a is read, b.mp3 on the USB is replaced in Finder: same size, 1 s off)
            if a == self.usbfile:
                self.write(b_usb + ".his", b"\xff\xfb" + b"H" * 5000, T0 + MONTH + 1)
                os.replace(b_usb + ".his", b_usb)
            return real(a, b, shallow=shallow)
        with mock.patch.object(filecmp, "cmp", slow):
            usbcopy.note(self.dir, self.src, self.crate, ["a.mp3", "b.mp3"])
        self.assertFalse(usbcopy.mine(self.dir, self.crate, b_usb))  # (his file now: never noted as ours)
        self.assertTrue(usbcopy.mine(self.dir, self.crate, self.usbfile))
        with mock.patch.object(usb_tidy, "swap", side_effect=AssertionError("his file swapped")):
            usb_tidy.tidy(self.dir, self.src, self.crate)
        self.assertEqual(self.read(b_usb), b"\xff\xfb" + b"H" * 5000)

    def test_fats_rounding_alone_still_notes_the_mac_file(self):
        shutil.copy2(self.mac, self.usbfile)
        os.utime(self.usbfile, (T0 + MONTH + 1, T0 + MONTH + 1))  # (FAT keeps times to 2 s: the same bytes)
        usbcopy.note(self.dir, self.src, self.crate, ["a.mp3"])
        e = usbcopy.entry(usbcopy.load(self.dir), self.crate)["files"]["a.mp3"]
        self.assertEqual(e["mac"], list(usbcopy.stat(self.mac)))

    def test_a_swap_note_is_kept_while_the_usb_cant_be_read(self):
        new = b"\xff\xfb" + b"S" * 5000
        usbcopy.swapping(self.dir, self.crate, self.usbfile, usbcopy.sha(self.write(
            os.path.join(self.tmp, "n.mp3"), new, T0)), self.mac, "a.mp3")
        self.write(self.usbfile, new, T0 + MONTH)  # (renamed in, then cut before its record)
        with mock.patch.object(usbcopy, "sha", lambda p: ""):  # (a read that fails now)
            usbcopy.pending(self.dir, self.src, self.crate)
        self.assertIn("a.mp3", usbcopy.stick(usbcopy.load(self.dir), self.crate).get("swap") or {})
        usbcopy.pending(self.dir, self.src, self.crate)  # (read again next run: recorded as the new copy)
        self.assertEqual(usbcopy.stick(usbcopy.load(self.dir), self.crate).get("swap") or {}, {})
        self.assertTrue(usbcopy.mine(self.dir, self.crate, self.usbfile))
        self.assertIn("mac", usbcopy.entry(usbcopy.load(self.dir), self.crate)["files"]["a.mp3"])


class DecksOpen(unittest.TestCase):
    def test_only_pgreps_none_found_says_closed(self):
        import subprocess
        for code, want in ((0, set(usb_tidy.DECK_APPS)), (1, set()), (2, set(usb_tidy.DECK_APPS)),
                           (3, set(usb_tidy.DECK_APPS))):
            with mock.patch.object(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, code)):
                self.assertEqual(DECKS_OPEN(), want, code)


if __name__ == "__main__":
    unittest.main()
