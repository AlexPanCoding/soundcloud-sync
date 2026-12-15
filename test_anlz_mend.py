"""A song's analysis on the USB that rekordbox 7.3 left broken (a hot cue outside its list, the list's count and
the file's length not updated: rekordbox then shows the song with no waveform and no cues) is made whole again by
The Crate (cues.anlz_ok, anlz_mend; rekordbox_usb.mend in every run and every minute while rekordbox is open),
cues kept, backed up first; while rekordbox is open only a file it hasn't touched for a minute. Run with:

    ~/.local/share/crate-dj/python/bin/python3 -m unittest test_anlz_mend"""
import glob, os, shutil, struct, tempfile, unittest
from unittest import mock

import numpy as np
from pyrekordbox.anlz import AnlzFile

import anlz, cues, place, rekordbox_usb, tempo

G = {"bpm": 120.0, "first": 0.1, "bar": 0, "lead": 0.0, "secs": 20.0, "samples": 20 * 44100, "rate": 44100}
CUES = {"hot:A": {"ms": 1000, "name": "", "color": 0}, "hot:B": {"ms": 2000, "name": "", "color": 0},
        "hot:C": {"ms": 3000, "name": "", "color": 0}, "mem:500": {"ms": 500, "name": "", "color": 0}}


def made(path="/x/a.mp3"):
    dat, ext = anlz.files(G, np.zeros((3000, 5), np.float32), path)
    return cues.anlz_apply(dat, CUES, False), cues.anlz_apply(ext, CUES, True)


def broken(dat):
    """dat as rekordbox 7.3 leaves it: the hot cue list's size one cue short (that cue then sits on its own after
    the list), its count one more than it holds, and the file's length in its header not updated."""
    for name, i, size in cues.tags(dat):
        if name == b"PCOB" and struct.unpack(">I", dat[i + 12:i + 16])[0] == 1:  # (1: hot cues)
            count = struct.unpack(">H", dat[i + 18:i + 20])[0]
            dat = dat[:i + 8] + struct.pack(">I", size - 56) + dat[i + 12:i + 18] + struct.pack(">H", count + 1) + \
                dat[i + 20:]
            return dat[:8] + struct.pack(">I", len(dat) - 56) + dat[12:]
    raise AssertionError("no hot cue list")


def parsed(data):
    return [t.type for t in AnlzFile.parse(data).tags]


class Whole(unittest.TestCase):
    def test_made_files_are_whole_and_read_back_as_rekordbox_does(self):
        dat, ext = made()
        self.assertTrue(cues.anlz_ok(dat) and cues.anlz_ok(ext))
        self.assertEqual(parsed(dat), ["PPTH", "PVBR", "PQTZ", "PWAV", "PWV2", "PCOB", "PCOB"])
        a = AnlzFile.parse(dat)
        hot = [t for t in a.tags if t.type == "PCOB" and t.content.cue_type == "hotcue"][0]
        self.assertEqual(hot.content.count, 3)
        self.assertEqual([(e.hot_cue, e.time) for e in hot.content.entries], [(1, 1000), (2, 2000), (3, 3000)])
        self.assertEqual(cues.anlz_cues(dat), cues.anlz_cues(ext))

    def test_broken_file_is_seen(self):
        dat, _ = made()
        bad = broken(dat)
        self.assertFalse(cues.anlz_ok(bad))
        self.assertIn(b"PCPT", [n for n, _, _ in cues.tags(bad)])  # (a cue outside its list)
        self.assertFalse(cues.anlz_ok(dat[:-1]))
        self.assertFalse(cues.anlz_ok(b"PMAI" + b"\0" * 20))
        # reading it never runs past the list into the next part
        self.assertEqual(sorted(cues.anlz_cues(bad)), ["hot:A", "hot:B", "mem:500"])

    def test_apply_drops_a_cue_outside_its_list(self):
        dat, _ = made()
        fixed = cues.anlz_apply(broken(dat), CUES, False)
        self.assertTrue(cues.anlz_ok(fixed))
        self.assertEqual(fixed, dat)
        self.assertEqual(parsed(fixed), parsed(dat))


class Mend(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.usb, self.backups = os.path.join(self.d, "LEXAR"), os.path.join(self.d, "dj-backups")
        self.first = "/PIONEER/USBANLZ/P001/00000001/ANLZ0000.DAT"
        os.makedirs(os.path.dirname(self.usb + self.first))
        self.dat, self.ext = made()
        self.put("DAT", broken(self.dat))
        self.put("EXT", self.ext)

    def put(self, part, data):
        with open(self.usb + self.first[:-3] + part, "wb") as f:
            f.write(data)

    def got(self, part):
        with open(self.usb + self.first[:-3] + part, "rb") as f:
            return f.read()

    def test_mended_with_the_cues_the_ext_holds(self):
        n, failed = cues.anlz_mend(self.usb, [self.first], self.backups)
        self.assertEqual((n, failed), (1, []))
        dat = self.got("DAT")
        self.assertTrue(cues.anlz_ok(dat))
        self.assertEqual(dat, self.dat)  # waveform, grid and the other parts byte for byte, all four cues back
        self.assertEqual(cues.anlz_cues(dat), cues.anlz_cues(self.ext))
        self.assertEqual(self.got("EXT"), self.ext)  # (a whole file is never written)
        saved = glob.glob(os.path.join(self.backups, "mend-anlz-LEXAR-*", "PIONEER", "USBANLZ", "P001", "00000001",
                                       "ANLZ0000.DAT"))
        self.assertEqual(len(saved), 1)
        with open(saved[0], "rb") as f:
            self.assertEqual(f.read(), broken(self.dat))
        self.assertEqual(cues.anlz_mend(self.usb, [self.first], self.backups), (0, []))

    def test_remembered_whole_files_are_not_read_again(self):
        whole = {}
        self.assertEqual(cues.anlz_mend(self.usb, [self.first], self.backups, whole), (1, []))
        self.assertEqual(sorted(whole), [self.usb + self.first[:-3] + p for p in ("DAT", "EXT")])
        with mock.patch.object(cues, "anlz_ok", side_effect=AssertionError("read again")):
            self.assertEqual(cues.anlz_broken(self.usb, [self.first], whole), {})
        self.put("DAT", broken(self.dat))  # (changed again: its size differs, so it's read)
        self.assertEqual(list(cues.anlz_broken(self.usb, [self.first], whole)), [self.first])

    def test_a_broken_ext_beside_a_whole_dat_keeps_its_own_cues(self):
        named = {"hot:A": {"ms": 1000, "name": "Intro", "color": 0}, "hot:B": {"ms": 2500, "name": "Drop", "color": 0}}
        dat, ext = made()
        dat, ext = cues.anlz_apply(dat, CUES, False), cues.anlz_apply(ext, named, True)  # (the DAT's cues older)
        self.put("DAT", dat)
        self.put("EXT", ext)
        whole = {}
        self.assertEqual(cues.anlz_mend(self.usb, [self.first], self.backups, whole), (0, []))
        self.put("EXT", ext[:8] + struct.pack(">I", len(ext) + 56) + ext[12:])  # (its length in its header wrong)
        self.assertEqual(cues.anlz_mend(self.usb, [self.first], self.backups, whole), (1, []))
        got = cues.anlz_cues(self.got("EXT"))
        self.assertEqual({k: got[k]["name"] for k in named}, {"hot:A": "Intro", "hot:B": "Drop"})
        self.assertEqual(got["hot:B"]["ms"], 2500)
        self.assertEqual(self.got("DAT"), dat)

    def test_a_cut_off_file_counts_as_broken(self):
        for n in (13, 40, len(self.ext) - 3):
            cut = self.ext[:n]
            self.assertFalse(cues.anlz_ok(cut[:8] + struct.pack(">I", len(cut)) + cut[12:]))

    def test_a_file_it_cannot_mend_is_said_and_left(self):
        self.put("DAT", b"PMAI" + b"\0" * 8)
        n, failed = cues.anlz_mend(self.usb, [self.first], self.backups)
        self.assertEqual((n, failed), (0, [self.usb + self.first]))
        self.assertEqual(self.got("DAT"), b"PMAI" + b"\0" * 8)

    def test_a_copy_from_the_mac_never_carries_the_broken_lists(self):
        moved = rekordbox_usb.regrid(made()[0], tempo.fold(G, 2))
        out = rekordbox_usb.usb_cues(cues.anlz_apply(moved, {}, False), "DAT", self.usb + self.first)
        self.assertTrue(cues.anlz_ok(out))
        self.assertEqual(sorted(cues.anlz_cues(out)), sorted(CUES))  # (the EXT's cues, all four)
        self.assertEqual(rekordbox_usb.bare(out), rekordbox_usb.bare(moved))


class Run(unittest.TestCase):
    """Every run of the USB's rekordbox library mends The Crate's songs, only while rekordbox is closed."""
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.usb, self.src = os.path.join(self.d, "LEXAR"), os.path.join(self.d, "music")
        self.mac = os.path.join(self.d, "share", "PIONEER", "USBANLZ", "abc", "def", "ANLZ0000.DAT")
        for p in (self.usb, self.src, os.path.dirname(self.mac)):
            os.makedirs(p)
        self.rel = "House/a.mp3"
        song = os.path.join(place.folder(self.usb), self.rel)
        os.makedirs(os.path.dirname(song))
        with open(song, "wb") as f:
            f.write(b"\0" * 1000)
        for part, data in zip(("DAT", "EXT"), made()):
            with open(self.mac[:-3] + part, "wb") as f:
                f.write(data)
        self.job = {"usb": self.usb, "src": self.src, "dir": self.d, "backups": os.path.join(self.d, "dj-backups"),
                    "songs": [{"rel": self.rel, "bpm": 120}], "lists": []}

    def run_once(self, is_open=lambda: False):
        known = {self.rel: dict(rekordbox_usb.BLANK, db=7, id=11, link=1, anlz=self.mac, bpm=tempo.grid(self.mac))}
        with mock.patch.object(rekordbox_usb, "mac", lambda job, master=None: {k: dict(v) for k, v in known.items()}):
            return rekordbox_usb.one(self.job, is_open=is_open)

    def settle(self, dat):
        """As if every analysis file of this song was written two minutes ago."""
        for f in glob.glob(dat[:-3] + "*"):
            old = os.stat(f).st_mtime - 120
            os.utime(f, (old, old))

    def usb_dat(self):
        from sqlalchemy import text
        lib = rekordbox_usb.opened(os.path.join(self.usb, "PIONEER", "rekordbox", "exportLibrary.db"))
        try:
            a = lib.session.execute(text("SELECT analysisDataFilePath FROM content")).scalar()
        finally:
            lib.close()
        return self.usb + a

    def test_every_run_mends_and_while_rekordbox_is_open_only_settled_files(self):
        self.run_once()
        dat = self.usb_dat()
        with open(dat, "rb") as f:
            good = f.read()
        self.assertTrue(cues.anlz_ok(good))
        self.assertEqual(self.run_once(), "")  # (nothing to do: nothing said)
        with open(dat, "wb") as f:
            f.write(broken(good))
        self.assertEqual(self.run_once(is_open=lambda: True), "")
        with open(dat, "rb") as f:
            self.assertEqual(f.read(), broken(good))  # rekordbox open and the file just written: it may still be
        self.settle(dat)  # writing it, so it's left for the next run
        said = self.run_once(is_open=lambda: True)  # a minute later, rekordbox still open: mended
        self.assertIn("1 song’s analysis mended", said)
        with open(dat, "rb") as f:
            self.assertEqual(f.read(), good)
        self.assertEqual(self.run_once(), "")
        with open(dat, "wb") as f:
            f.write(broken(good))
        self.assertIn("1 song’s analysis mended", self.run_once())  # rekordbox closed: at once

    def test_the_minute_watch_mends_and_only_reads_the_library(self):
        self.run_once()
        dat, db = self.usb_dat(), os.path.join(self.usb, "PIONEER", "rekordbox", "exportLibrary.db")
        with open(dat, "rb") as f:
            good = f.read()
        with open(dat, "wb") as f:
            f.write(broken(good))
        self.settle(dat)
        before = os.stat(db).st_mtime_ns, os.path.getsize(db)
        self.assertIn("1 song’s analysis mended", rekordbox_usb.mend_now(dict(self.job), is_open=lambda: True))
        with open(dat, "rb") as f:
            self.assertEqual(f.read(), good)
        self.assertEqual((os.stat(db).st_mtime_ns, os.path.getsize(db)), before)
        self.assertEqual(rekordbox_usb.mend_now(dict(self.job), is_open=lambda: True), "")

    def test_rekordbox_open_says_how_many_songs_wait(self):
        import waiting
        self.assertEqual(self.run_once(is_open=lambda: True), rekordbox_usb.OPEN)  # (a USB with no library yet)
        self.assertEqual(waiting.load(self.d)["parts"]["usb"], 1)
        self.run_once()
        self.assertEqual(waiting.load(self.d)["parts"]["usb"], 0)
        self.job["songs"].append({"rel": "House/b.mp3", "bpm": 120})
        with open(os.path.join(place.folder(self.usb), "House/b.mp3"), "wb") as f:
            f.write(b"\1" * 1000)
        self.assertTrue(self.run_once(is_open=lambda: True).startswith(rekordbox_usb.OPEN))
        self.assertEqual(waiting.load(self.d)["parts"]["usb"], 1)  # (the new song only; the first is all there)


if __name__ == "__main__":
    unittest.main()
