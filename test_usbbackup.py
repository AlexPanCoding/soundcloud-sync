"""The USB rekordbox library's copy on the Mac (rekordbox_usb.backup / keep / restore): the copy just made is never
pruned, and a failed write can never remove the library for want of a copy. Temp folders only."""
import os, shutil, tempfile, time, unittest

import rekordbox_usb

DAY = 86400


class Backup(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.t, True)
        self.bk = os.path.join(self.t, "dj-backups")
        os.makedirs(self.bk)
        self.db = os.path.join(self.t, "exportLibrary.db")
        with open(self.db, "wb") as f:
            f.write(b"THE LIBRARY" * 1000)
        old = time.time() - DAY  # the stick's library last changed yesterday
        os.utime(self.db, (old, old))

    def others(self, stick, n, when, ext=".db"):
        for i in range(n):
            p = os.path.join(self.bk, f"rekordbox-usb-{stick}-2026010{i % 9 + 1}-1200{i:02d}{ext}")
            with open(p, "wb") as f:
                f.write(b"x")
            os.utime(p, (when, when))

    def test_the_copy_just_made_is_kept_when_20_newer_ones_are_there(self):
        # the case that removed the library: copy2 kept yesterday's time, so the new copy sorted oldest and went
        self.others("B", 20, time.time() - 60)
        self.others("A", 20, time.time() + 600)  # (even copies stamped later than now never push it out)
        saved = rekordbox_usb.backup(self.db, self.bk, "A")
        self.assertTrue(os.path.isfile(saved))
        with open(self.db, "wb") as f:
            f.write(b"half written")
        rekordbox_usb.restore(saved, self.db)
        with open(self.db, "rb") as f:
            self.assertEqual(f.read(), b"THE LIBRARY" * 1000)

    def test_another_sticks_copies_are_its_own(self):
        self.others("B", 25, time.time())
        rekordbox_usb.backup(self.db, self.bk, "A")
        self.assertEqual(len([f for f in os.listdir(self.bk) if f.startswith("rekordbox-usb-B-")]), 25)
        self.others("A-B", 3, time.time())  # a stick whose name starts the same is another stick
        for _ in range(21):
            rekordbox_usb.backup(self.db, self.bk, "A")
        self.assertEqual(len([f for f in os.listdir(self.bk) if f.startswith("rekordbox-usb-A-B-")]), 3)

    def test_the_last_20_are_kept_newest_last(self):
        made = [rekordbox_usb.backup(self.db, self.bk, "A") for _ in range(23)]
        left = sorted(f for f in os.listdir(self.bk) if f.endswith(".db"))
        self.assertEqual(len(left), 20)
        self.assertTrue(os.path.isfile(made[-1]))
        newest = max(left, key=lambda f: os.path.getmtime(os.path.join(self.bk, f)))
        self.assertEqual(os.path.join(self.bk, newest), made[-1])

    def test_wal_and_shm_go_with_their_copy(self):
        for x in ("-wal", "-shm"):
            with open(self.db + x, "wb") as f:
                f.write(b"w")
        made = [rekordbox_usb.backup(self.db, self.bk, "A") for _ in range(21)]
        self.assertFalse(any(os.path.exists(made[0] + x) for x in ("", "-wal", "-shm")))
        self.assertTrue(all(os.path.isfile(made[-1] + x) for x in ("", "-wal", "-shm")))

    def test_no_copy_no_change(self):
        os.remove(self.db)
        with self.assertRaises(RuntimeError):
            rekordbox_usb.backup(self.db, self.bk, "A")

    def test_restore_never_removes_the_library_without_a_copy(self):
        with open(self.db + "-wal", "wb") as f:
            f.write(b"w")
        for saved in (os.path.join(self.bk, "rekordbox-usb-A-20260101-120000.db"), "", None):
            with self.assertRaises(RuntimeError):
                rekordbox_usb.restore(saved, self.db)
            with open(self.db, "rb") as f:
                self.assertEqual(f.read(), b"THE LIBRARY" * 1000)
            self.assertTrue(os.path.isfile(self.db + "-wal"))

    def test_the_older_librarys_copy_is_kept_too(self):
        pdb = os.path.join(self.t, "export.pdb")
        shutil.copy2(self.db, pdb)
        self.others("A", 20, time.time() + 600, ".pdb")
        out = rekordbox_usb.keep(pdb, self.bk, "A")
        self.assertTrue(os.path.isfile(out))
        self.assertEqual(len([f for f in os.listdir(self.bk) if f.endswith(".pdb")]), 20)


if __name__ == "__main__":
    unittest.main()
