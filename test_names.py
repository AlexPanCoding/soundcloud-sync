"""Every song is named as its source has it (review.py auto, scnames.py). Run with the private Python (it has
mutagen):

    ~/.local/share/crate-dj/python/bin/python3 -m unittest test_names

Made-up WAVs in temp folders stand in for songs: nothing of yours is read or written."""
import json, os, struct, tempfile, unittest, wave
from unittest import mock

import aiff, details, naming, review, scnames

SC = "https://soundcloud.com/user-1/slow-down-costa-flip"
TAZU = "https://soundcloud.com/whoistazu/a-ap-rocky-stole-ya-flow-tazu"
SPOT = "https://open.spotify.com/track/2FycFFuNMVVYIiIqeldXF5"


def song(path, info=None, tags=None):
    """A second of silence; info: RIFF INFO notes (as a DAW writes them), tags: ID3 (artist, title)."""
    with wave.open(path, "wb") as w:
        w.setnchannels(2), w.setsampwidth(2), w.setframerate(44100)
        w.writeframes(b"\0" * 44100 * 4)
    if info:
        body = b"INFO" + b"".join(k + struct.pack("<I", len(v) + 1) + v + b"\0" + (b"\0" if (len(v) + 1) & 1 else b"")
                                  for k, v in ((k, v.encode()) for k, v in info.items()))
        with open(path, "r+b") as f:
            f.seek(0, 2)
            f.write(b"LIST" + struct.pack("<I", len(body)) + body)
            size = f.tell() - 8
            f.seek(4)
            f.write(struct.pack("<I", size))
    if tags:
        naming._set(path, {"artist": tags[0], "title": tags[1]})


def tags(path):
    now = naming._tags(details._open(path))[1]
    return now.get("artist") or "", now.get("title") or ""


class Names(unittest.TestCase):
    def setUp(self):
        self.d, self.src = tempfile.mkdtemp(), tempfile.mkdtemp()
        os.makedirs(os.path.join(self.src, "Spotify Liked Songs"))
        self.costa = "COSTA - Selena Gomez - Slow Down (COSTA FLIP).wav"  # the artist's own file, its WAV's own notes
        song(os.path.join(self.src, self.costa), info={b"INAM": "slow down 6 (Master)", b"IART": "Selena Gomez"})
        self.tazu = "A$AP Rocky - STOLE YA FLOW (Tazu Remix).wav"  # from Soulseek, credited the catalogue's way
        song(os.path.join(self.src, self.tazu), tags=("Tazu; A$ap Rocky", "Stole Ya Flow (Tazu Remix)"))
        self.spot = "Spotify Liked Songs/Madnap - Slow Down.wav"
        song(os.path.join(self.src, self.spot), tags=("Madnap feat. Pauline Herr", "Slow Down"))
        self.free = "Seth David - KEYGLOCK26.wav"
        song(os.path.join(self.src, self.free), tags=("SETH DAVID", "KEYGLOCK26 [FREE DOWNLOAD]"))
        rels = [self.costa, self.tazu, self.spot, self.free]
        self.write("safety-ok.tsv", "".join(r + "\n" for r in rels))
        self.write("soulseek.tsv", f"{TAZU}\tTazu - STOLE YA FLOW\t{os.path.join(self.src, self.tazu)}\n"
                                   f"{SPOT}\tMadnap - Slow Down\t{os.path.join(self.src, self.spot)}\n")
        self.write("free.tsv", f"https://soundcloud.com/sethdavidmusic/seth-david-keyglock26-free\tSeth David - "
                               f"KEYGLOCK26\t{os.path.join(self.src, self.free)}\n")
        self.write(".spotify-cache.json", json.dumps({"2FycFFuNMVVYIiIqeldXF5": {
            "artist": "Madnap, Pauline Herr", "title": "Slow Down", "secs": 1}}))
        # the playlist's details list only the tracks still to get; an original already here came the time before
        self.write(".listing", json.dumps({"id": "2", "webpage_url": TAZU, "uploader": "Tazu", "artist": "A$AP Rocky",
                                           "title": "A$AP Rocky - STOLE YA FLOW (Tazu Remix)", "duration": 1}) + "\n")
        self.write(".sc-more", "".join(json.dumps(r) + "\n" for r in (
            {"id": "1", "webpage_url": SC, "uploader": "COSTA", "artist": "Selena Gomez",
             "title": "Selena Gomez - Slow Down (COSTA FLIP)", "duration": 1},
            {"id": "3", "webpage_url": "https://soundcloud.com/sethdavidmusic/seth-david-keyglock26-free",
             "uploader": "Seth David", "title": "SETH DAVID - KEYGLOCK26 [FREE DOWNLOAD]", "duration": 1})))
        self.quiet = [mock.patch.object(details, "_after", lambda *a: None),
                      mock.patch.object(details, "tell", lambda *a: None)]
        for p in self.quiet:
            p.start()

    def tearDown(self):
        for p in self.quiet:
            p.stop()

    def write(self, name, text):
        with open(os.path.join(self.d, name), "w") as f:
            f.write(text)

    def test_the_uploader_and_the_title_word_for_word(self):
        self.assertEqual(review.sc_name({"uploader": "Tazu", "artist": "A$AP Rocky",
                                         "title": "A$AP Rocky - STOLE YA FLOW (Tazu Remix)"}),
                         ("Tazu", "A$AP Rocky - STOLE YA FLOW (Tazu Remix)"))
        self.assertEqual(review.sc_name({"uploader": "Seth David", "title": "SETH DAVID - KEYGLOCK26 [FREE DOWNLOAD]"}),
                         ("Seth David", "SETH DAVID - KEYGLOCK26"))  # only the promo words go

    def test_every_song_gets_its_source_name(self):
        self.assertEqual(review.tidy(self.d, self.src, auto=True), 4)
        self.assertEqual(tags(os.path.join(self.src, self.costa)), ("COSTA", "Selena Gomez - Slow Down (COSTA FLIP)"))
        self.assertEqual(tags(os.path.join(self.src, self.tazu)), ("Tazu", "A$AP Rocky - STOLE YA FLOW (Tazu Remix)"))
        self.assertEqual(tags(os.path.join(self.src, self.spot)), ("Madnap, Pauline Herr", "Slow Down"))
        self.assertEqual(tags(os.path.join(self.src, self.free)), ("Seth David", "SETH DAVID - KEYGLOCK26"))
        for rel in (self.costa, self.tazu, self.spot, self.free):  # file names stay
            self.assertTrue(os.path.isfile(os.path.join(self.src, rel)))
        # the undo is kept, and the decks' rows that showed the old name follow (naming.py "was")
        fixed = naming.load(self.d)["fixed"]
        self.assertEqual(fixed[self.tazu]["artist"][0], "Tazu; A$ap Rocky")
        self.assertIn("Tazu; A$ap Rocky", json.dumps(naming.load(self.d)["was"], ensure_ascii=False))
        # a second run finds nothing to change, and the Library Manager never suggests another way round
        self.assertEqual(review.tidy(self.d, self.src, auto=True), 0)
        rec = naming.load(self.d)
        for s in naming._songs(self.d, self.src).values():  # (as the deck run's cache will show them)
            a, t = tags(os.path.join(self.src, s["rel"]))
            self.assertIsNone(naming.look({**s, "artist": a, "title": t, "tagged": True}, False, rec), s["rel"])
        self.assertIn("1", {v["id"] for v in scnames.load(self.d).values()})  # kept once seen

    def test_a_wavs_own_notes_never_reach_its_mp3(self):
        review.tidy(self.d, self.src, auto=True)
        from mutagen import id3
        t, wav = id3.ID3(), os.path.join(self.src, self.costa)
        aiff.fill(t, wav, aiff.wav_info(wav, True))  # what mp3.py copies into the MP3
        self.assertEqual((str(t["TPE1"]), str(t["TIT2"])), ("COSTA", "Selena Gomez - Slow Down (COSTA FLIP)"))

    def test_a_drifted_name_is_put_back(self):
        review.tidy(self.d, self.src, auto=True)
        naming._set(os.path.join(self.src, self.costa), {"artist": "Selena Gomez", "title": "Slow Down"})
        self.assertEqual(review.tidy(self.d, self.src, auto=True), 1)
        self.assertEqual(tags(os.path.join(self.src, self.costa)), ("COSTA", "Selena Gomez - Slow Down (COSTA FLIP)"))

    def test_keep_this_name_stays(self):
        review.asis(self.d, self.src, self.tazu)
        review.tidy(self.d, self.src, auto=True)
        self.assertEqual(tags(os.path.join(self.src, self.tazu)), ("Tazu; A$ap Rocky", "Stole Ya Flow (Tazu Remix)"))

    def test_the_missing_names_are_asked_once(self):
        self.write(".playlist", f"1 {SC}\n9 https://api-v2.soundcloud.com/tracks/9\n")
        os.remove(os.path.join(self.d, ".sc-more"))
        ask = scnames.missing(self.d, scnames.update(self.d))
        self.assertIn(SC, ask)
        self.assertIn("https://api-v2.soundcloud.com/tracks/9", ask)
        self.assertIn("https://soundcloud.com/sethdavidmusic/seth-david-keyglock26-free", ask)
        self.assertNotIn(TAZU, ask)  # (the playlist's details had it)


if __name__ == "__main__":
    unittest.main()
