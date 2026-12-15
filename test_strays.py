"""Checks for wrong files left behind (soulseek.strays) and the check's own throw-backs leaving the USB too
(soulseek.record):

    python3 -m unittest test_strays

Temp folders stand in and the file check itself (soulseek.judge) is replaced: nothing of yours is read or written,
no sound is decoded and the real Trash is never touched."""
import os, shutil, tempfile, unittest
from unittest import mock

import soulseek

LINK = "https://soundcloud.com/someone/heaven-trap"


class Strays(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.music = os.path.join(self.d, "music")
        self.bin = os.path.join(self.d, "bin")
        os.makedirs(self.music)
        os.makedirs(self.bin)
        with open(os.path.join(self.d, "to-buy.tsv"), "w") as f:
            f.write(f"Someone - Heaven Trap\t{LINK}\t\t315\n")
        self.song = os.path.join(self.music, "Someone - Heaven Trap.mp3")
        with open(self.song, "wb") as f:
            f.write(b"x" * 1234)
        wav = os.path.join(self.music, "Someone - Heaven Trap.wav")
        with open(os.path.join(self.d, soulseek.MOVED), "w") as f:  # a Soulseek WAV, made into this MP3
            f.write(f"{self.music}/From Soulseek/Someone - Heaven Trap.wav\t{wav}\n")
        with open(os.path.join(self.d, "dj-converted.tsv"), "w") as f:
            f.write("Someone - Heaven Trap.wav\tSomeone - Heaven Trap.mp3\t/trash/x.wav\t2026-11-20\n")
        with open(os.path.join(self.d, soulseek.WRONG), "w") as f:  # its WAV was thrown back before
            f.write(f"{LINK}\t1794828949\t60552\t\t\tcheck\tit is 0:00 long\n")
        moved = lambda d, p, word="thrown back": shutil.move(p, os.path.join(self.bin, os.path.basename(p)))
        self.patches = [mock.patch.object(soulseek, "trash", side_effect=moved)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        shutil.rmtree(self.d)

    def thrown(self):
        try:
            return open(os.path.join(self.d, soulseek.USB_THROWN)).read()
        except OSError:
            return ""

    def test_a_wrong_leftover_goes_and_leaves_the_usb(self):
        with mock.patch.object(soulseek, "judge", return_value="it is 0:00 long, the playlist's song is 5:15"):
            self.assertEqual(soulseek.strays(self.d, self.music), 1)
        self.assertFalse(os.path.exists(self.song))
        self.assertEqual(self.thrown(), f"{self.song}\t1234\n")
        self.assertIn(LINK, open(os.path.join(self.d, soulseek.WRONG)).read())

    def test_a_right_file_stays(self):
        with mock.patch.object(soulseek, "judge", return_value=""):
            self.assertEqual(soulseek.strays(self.d, self.music), 0)
        self.assertTrue(os.path.exists(self.song))
        self.assertEqual(self.thrown(), "")

    def test_a_got_file_is_left_to_its_own_check(self):
        with open(os.path.join(self.d, "soulseek.tsv"), "w") as f:
            f.write(f"{LINK}\tSomeone - Heaven Trap\t{self.song}\n")
        with mock.patch.object(soulseek, "judge", return_value="wrong") as judge:
            self.assertEqual(soulseek.strays(self.d, self.music), 0)
        judge.assert_not_called()
        self.assertTrue(os.path.exists(self.song))

    def test_a_song_waiting_for_a_better_copy_keeps_its_copy(self):
        with open(os.path.join(self.d, soulseek.BETTER), "w") as f:
            f.write(f"Someone - Heaven Trap\t{LINK}\t\t315\n")
        self.never_judged()

    def never_judged(self):
        with mock.patch.object(soulseek, "judge", return_value="wrong") as judge:
            self.assertEqual(soulseek.strays(self.d, self.music), 0)
        judge.assert_not_called()
        self.assertTrue(os.path.exists(self.song))

    def test_a_file_not_from_soulseek_is_never_judged(self):
        os.remove(os.path.join(self.d, "dj-converted.tsv"))  # (say the artist's own MP3, or a friend's)
        self.never_judged()

    def test_a_purchase_or_free_download_is_never_judged(self):
        with open(os.path.join(self.d, "free.tsv"), "w") as f:
            f.write(f"{LINK}\tSomeone - Heaven Trap\t{self.song}\n")
        self.never_judged()

    def test_nothing_thrown_back_for_it_yet_means_no_look(self):
        os.remove(os.path.join(self.d, soulseek.WRONG))
        self.never_judged()

    def test_a_kept_file_is_known_whatever_its_name_case(self):
        upper = self.song[:-4] + ".MP3"
        os.rename(self.song, upper)
        self.song = upper
        with open(os.path.join(self.d, "dj-converted.tsv"), "w") as f:
            f.write("Someone - Heaven Trap.wav\tSomeone - Heaven Trap.MP3\t/trash/x.wav\t2026-11-20\n")
        with open(os.path.join(self.d, "free.tsv"), "w") as f:  # noted under the lower-case spelling
            f.write(f"{LINK}\tSomeone - Heaven Trap\t{upper[:-4]}.mp3\n")
        self.never_judged()

    def test_the_checks_own_throw_back_leaves_the_usb_only_if_it_could_be_there(self):
        with open(os.path.join(self.d, "safety-ok.tsv"), "w") as f:
            f.write("Someone - Heaven Trap.mp3\t1234\t1\t1\n")
        self.assertTrue(soulseek.on_usb(self.d, self.music, self.song))
        self.assertFalse(soulseek.on_usb(self.d, self.music, os.path.join(self.music, "New - Song.flac")))


if __name__ == "__main__":
    unittest.main()
