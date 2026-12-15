"""Songs to get that are already in the music folder as another copy (freedl.have): a Spotify Liked Song counts
as the SoundCloud song of the same name and length, a remix or another length never does.

    python3 -m unittest test_have

Temp folders stand in and the length check (afinfo) is replaced: nothing of yours is read or written."""
import os, tempfile, unittest
from unittest import mock

import freedl, playlists

COSTA = "https://soundcloud.com/user-63968721/costa-you-got-me-feat-fortune"
REMIX = "https://soundcloud.com/someone/heaven-trap-remix"


class Have(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.music = os.path.join(self.d, "music")
        os.makedirs(os.path.join(self.music, "Spotify Liked Songs"))
        os.makedirs(os.path.join(self.music, ".sockseek-staging"))
        with open(os.path.join(self.d, "to-buy.tsv"), "w") as f:
            f.write(f"COSTA - COSTA - You Got Me (Feat. Fortune Favor)\t{COSTA}\t\t154\n"
                    f"Someone - Heaven Trap (Other Remix)\t{REMIX}\t\t200\n")
        self.lengths = {}
        self.patch = mock.patch.object(freedl.soulseek, "inside", side_effect=lambda p: self.lengths.get(p, (0.0, "", "")))
        self.patch.start()

    def tearDown(self):
        self.patch.stop()

    def song(self, rel, secs):
        p = os.path.join(self.music, rel)
        with open(p, "wb") as f:
            f.write(b"x")
        self.lengths[p] = secs if isinstance(secs, tuple) else (secs, "", "")
        return p

    def left(self):
        with open(os.path.join(self.d, "to-buy.tsv")) as f:
            return [l.split("\t")[1] for l in f]

    def test_liked_song_counts_as_the_soundcloud_song(self):
        p = self.song("Spotify Liked Songs/COSTA - You Got Me.mp3", 154.4)
        got = freedl.have(self.d, self.music)
        self.assertEqual(got, [(COSTA, "COSTA - COSTA - You Got Me (Feat. Fortune Favor)", p)])
        self.assertEqual(self.left(), [REMIX])
        self.assertIn(COSTA, playlists.got(self.d))

    def test_counts_only_while_the_file_is_there(self):
        p = self.song("Spotify Liked Songs/COSTA - You Got Me.mp3", 154)
        freedl.have(self.d, self.music)
        os.rename(p, p + ".gone")
        self.assertNotIn(COSTA, playlists.got(self.d))

    def test_another_length_is_another_song(self):
        self.song("Spotify Liked Songs/COSTA - You Got Me.mp3", 190)
        self.assertEqual(freedl.have(self.d, self.music), [])
        self.assertEqual(self.left(), [COSTA, REMIX])

    def test_a_remix_never_stands_for_the_plain_song(self):
        self.song("COSTA - You Got Me (Someone Remix).mp3", 154)
        self.song("COSTA - You Got Me VIP.mp3", 154)
        self.assertEqual(freedl.have(self.d, self.music), [])

    def test_the_plain_song_never_stands_for_a_remix(self):
        self.song("Someone - Heaven Trap.mp3", 200)
        self.song("Someone - Heaven Trap (Another Remix).mp3", 200)
        self.assertEqual(freedl.have(self.d, self.music), [])
        p = self.song("Someone - Heaven Trap (Other Remix).wav", 201)
        self.assertEqual([g[2] for g in freedl.have(self.d, self.music)], [p])

    def test_another_song_inside_never_counts(self):
        # an MP3 copy left under the song's name after its Soulseek file was thrown back: the tags name another song
        self.song("COSTA - You Got Me.mp3", (154, "Beat ft. DJ Professor K", "i said it before and i'll say it again"))
        self.assertEqual(freedl.have(self.d, self.music), [])

    def test_a_size_thrown_back_before_never_counts(self):
        p = self.song("COSTA - You Got Me.mp3", 154)
        with open(os.path.join(self.d, "soulseek-wrong.tsv"), "w") as f:
            f.write(f"{COSTA}\t1794828949\t{os.path.getsize(p)}\t\t\tcheck\tit is 0:00 long\n")
        self.assertEqual(freedl.have(self.d, self.music), [])

    def test_the_artist_must_be_named(self):
        self.song("Somebody Else - You Got Me.mp3", 154)
        self.assertEqual(freedl.have(self.d, self.music), [])

    def test_hidden_folders_are_never_looked_in(self):
        self.song(".sockseek-staging/COSTA - You Got Me.mp3", 154)
        self.assertEqual(freedl.have(self.d, self.music), [])


if __name__ == "__main__":
    unittest.main()
