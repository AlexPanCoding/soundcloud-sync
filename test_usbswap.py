"""A song swapped on the Mac (a good copy for one that didn't play through, a better copy, the same name kept) always
replaces the USB's copy, even at the very same size (usb_tidy.older, usb_tidy.before), Serato's cues and grid in the
old copy's tag carried over (usb_tidy.carry); and the health check swaps a USB copy that doesn't play through for the
Mac's good one when it is The Crate's older copy. Temp folders only: never the real music folder or a real USB.

    ~/.local/share/crate-dj/python/bin/python3 -m unittest test_usbswap   # (the Serato checks need mutagen)"""
import json, os, shutil, sys, tempfile, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import usb_tidy, usbcopy  # noqa: E402

try:
    import mutagen  # noqa: F401
    SERATO = True
except ImportError:
    SERATO = False

T0 = 1_700_000_000
MONTH = 30 * 86400


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="crate-swap-")
        self.dir, self.src = os.path.join(self.tmp, "app"), os.path.join(self.tmp, "music")
        self.usb = os.path.join(self.tmp, "LEXAR")
        self.crate = os.path.join(self.usb, "SoundCloud Sync")
        for p in (self.dir, self.src, self.crate):
            os.makedirs(p)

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

    def checked(self, *rels):  # (the safety check passed them: usb.sh copies only these)
        with open(os.path.join(self.dir, usb_tidy.CHECKED), "w") as f:
            f.writelines(f"{r}\t1\t1\t1\n" for r in rels)

    def trashed(self):
        bin_ = usb_tidy.bins(self.crate)[0]
        return sorted(os.listdir(bin_)) if os.path.isdir(bin_) else []


class SameSizeSwap(Base):
    """The live case: the Mac's song swapped for a good copy of the very same size; the USB kept the damaged one."""

    def setUp(self):
        super().setUp()
        self.mac = self.write(os.path.join(self.src, "Frostbite.mp3"), b"\xff\xfb" + b"G" * 4000, T0 + MONTH)
        self.old = b"\xff\xfb" + b"G" * 1500 + b"BAD!" * 125 + b"G" * 2000  # (the same size, 6 frames broken)
        self.usbfile = os.path.join(self.crate, "Frostbite.mp3")
        self.checked("Frostbite.mp3")

    def test_a_copy_from_before_the_record_is_swapped(self):
        self.write(self.usbfile, self.old, T0)  # (copied a month before; no record of it)
        self.assertEqual(os.path.getsize(self.usbfile), os.path.getsize(self.mac))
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
        self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[3], 1)
        self.assertEqual(self.read(self.usbfile), good)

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
        self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[3], 1)
        self.assertEqual(self.read(at), self.read(self.mac))
        self.assertFalse(os.path.exists(self.usbfile))  # (swapped where it sits, not copied a second time)

    def test_serato_that_cant_be_carried_keeps_the_old_copy(self):
        self.write(self.usbfile, b"\xff\xfb" + b"Serato Markers2" + self.old[17:], T0)
        with mock.patch.object(usb_tidy, "carry", lambda old, new: False):
            off, moved, stuck, swapped, twice = usb_tidy.tidy(self.dir, self.src, self.crate)
        self.assertEqual((swapped, stuck), (0, 1))  # (tried again next run; his Serato cues never dropped)
        self.assertIn(b"Serato Markers2", self.read(self.usbfile))
        self.assertEqual([f for f in os.listdir(self.crate) if f.startswith(".crate-")], [])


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
        self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[3], 1)
        self.assertEqual(serato.cues(self.usbfile)[0]["ms"], 9100)
        self.assertEqual(serato.grid(self.usbfile)[0], 128.0)
        self.assertTrue(self.read(self.usbfile).endswith(b"\x11" * 6000))  # (the Mac's sound)
        self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[3], 0)  # (no swap again: the record knows)

    def test_without_mutagen_here_the_analysers_python_carries_them(self):
        import serato
        self.write(self.mac, b"\xff\xfb\x90\x00" + b"\x22" * 6000, T0 + MONTH)
        calls = []
        real = serato.carry

        def no_mutagen(old, new):
            calls.append(old)
            raise ImportError("no mutagen in the Mac's own Python")
        with mock.patch.object(serato, "carry", no_mutagen), mock.patch.object(usb_tidy, "analyser", lambda: "py"), \
                mock.patch("subprocess.run", lambda cmd, **kw: mock.Mock(returncode=0 if real(cmd[-2], cmd[-1]) else 1)):
            self.assertEqual(usb_tidy.tidy(self.dir, self.src, self.crate)[3], 1)
        self.assertEqual(len(calls), 1)
        self.assertEqual(serato.cues(self.usbfile)[0]["ms"], 9100)

    def test_the_cli(self):
        import subprocess, serato
        other = self.write(os.path.join(self.tmp, "b.mp3"), b"\xff\xfb\x90\x00" + b"\x33" * 6000, T0)
        r = subprocess.run([sys.executable, os.path.join(HERE, "serato.py"), "carry", self.usbfile, other])
        self.assertEqual(r.returncode, 0)
        self.assertEqual(serato.cues(other)[0]["name"], "Build")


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
        out = self.go()
        self.assertIn(self.usbfile, self.played)  # (the USB's own file, not the Mac's stand-in)
        self.assertEqual(out["counts"]["fixed"], 1, json.dumps(out["items"]))
        self.assertEqual(self.read(self.usbfile), self.read(self.mac))
        self.assertEqual(self.trashed(), ["Frostbite.mp3"])
        self.assertTrue(usbcopy.mine(self.dir, self.crate, self.usbfile))

    def test_one_the_record_says_is_his_waits_for_his_press(self):
        with usbcopy.held(self.dir):
            data = usbcopy.load(self.dir)
            usbcopy.stick(data, self.crate)["files"]["Frostbite.mp3"] = {"rel": "Frostbite.mp3", "size": 1, "mtime": 1}
            usbcopy.save(self.dir, data)
        out = self.go()
        self.assertEqual(out["counts"]["fixed"], 0)
        self.assertEqual(out["items"][0]["act"], "mac")
        self.assertIn(b"BAD!", self.read(self.usbfile))


if __name__ == "__main__":
    unittest.main()
