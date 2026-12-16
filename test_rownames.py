"""Every deck library's row shows the song's own name, and a song fetched from elsewhere carries the playlist's name
(rownames.py, review.py auto, engine.names_there). Run with the private Python (it has mutagen):

    ~/.local/share/crate-dj/python/bin/python3 -m unittest test_rownames

Made-up WAVs and a scratch Engine library in temp folders: nothing of yours is read or written."""
import json, os, shutil, sqlite3, tempfile, unittest, wave

import engine, naming, place, review, rownames

LINK = "https://soundcloud.com/sodownmusic/gold-cant-hold-me-down"
REL = "SoDown - Gold (Can’t Hold Me Down).wav"


def wav(path, tags=None):
    with wave.open(path, "wb") as w:
        w.setnchannels(2), w.setsampwidth(2), w.setframerate(44100)
        w.writeframes(b"\0" * 44100 * 4)
    if tags:
        naming._set(path, {"artist": tags[0], "title": tags[1]})


def song(rel, artist, title, named=None):
    return {"rel": rel, "artist": artist, "title": title, **({"named": named} if named else {})}


class Rows(unittest.TestCase):
    """What each library does with a row's name (rownames.plan and ahead, then naming.follows, the writers' gate)."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)

    def follows(self, s, todo, lib, shown):
        a = {x["rel"]: x for x in rownames.ahead([s], todo.get(lib))}[s["rel"]]
        return naming.follows(a, shown[1], shown[0]) or {}

    def test_promo_row_takes_the_song_name_in_every_library(self):
        s = song(REL, "SoDown", "Gold (Can’t Hold Me Down)",  # (review.tidy noted the file's old name: naming.apply)
                 named={"artist": ["Promo"], "title": ["Can't Hold Me Down"]})
        shown = {lib: {REL: ["Promo", "Can't Hold Me Down"]} for lib in ("rekordbox", "usb:X", "engine:X")}
        todo = rownames.plan(self.d, [s], shown)
        for lib in shown:
            self.assertEqual(self.follows(s, todo, lib, shown[lib][REL]),
                             {"artist": "SoDown", "title": "Gold (Can’t Hold Me Down)"}, lib)
        self.assertEqual(json.load(open(os.path.join(self.d, rownames.SWEEP)))["rekordbox"][REL],
                         ["Promo", "Can't Hold Me Down"])  # what it showed before is kept

    def test_a_song_fixed_after_its_row_was_written_is_followed(self):
        old = song(REL, "Promo", "Can't Hold Me Down")
        rownames.plan(self.d, [old], {"rekordbox": {REL: ["Promo", "Can't Hold Me Down"]}})
        rownames.remember(self.d, {"rekordbox": {REL: ["Promo", "Can't Hold Me Down"]}})  # written, in step
        new = song(REL, "SoDown", "Gold (Can’t Hold Me Down)")  # then the file was put right
        shown = {"rekordbox": {REL: ["Promo", "Can't Hold Me Down"]}}
        todo = rownames.plan(self.d, [new], shown)
        self.assertEqual(self.follows(new, todo, "rekordbox", shown["rekordbox"][REL]),
                         {"artist": "SoDown", "title": "Gold (Can’t Hold Me Down)"})

    def test_a_name_typed_in_a_library_stays_yours(self):
        s = song(REL, "SoDown", "Gold (Can’t Hold Me Down)")
        rownames.remember(self.d, {"engine:X": {REL: ["SoDown", "Gold (Can’t Hold Me Down)"]}})
        shown = {"engine:X": {REL: ["SoDown", "Gold - my edit"]}}  # he typed a title on the deck
        todo = rownames.plan(self.d, [s], shown)
        self.assertEqual(self.follows(s, todo, "engine:X", shown["engine:X"][REL]), {})
        self.assertEqual(todo["engine:X"][REL]["hand"], ["title"])
        a = rownames.ahead([s], todo["engine:X"])[0]
        self.assertEqual(a["hand"], ["title"])  # engine.py's not-yet-analysed rows skip it
        rownames.remember(self.d, shown)
        todo = rownames.plan(self.d, [dict(s, title="Gold (Can’t Hold Me Down) [Edit]")], shown)  # still his
        self.assertEqual({k: v for k, v in todo["engine:X"][REL].items() if k != "was"}, {"follow": {}, "hand": ["title"]})
        rownames.plan(self.d, [s], {"engine:X": {REL: ["SoDown", "Gold (Can’t Hold Me Down)"]}})  # typed back
        self.assertEqual(rownames.load(self.d)["hand"], {})

    def test_the_first_run_keeps_a_name_it_cant_tell_from_a_typed_one(self):
        s = song(REL, "SoDown", "Gold (Can’t Hold Me Down)")  # no record yet: before this check existed
        shown = {"rekordbox": {REL: ["SoDown", "Gold (my edit)"]}}
        todo = rownames.plan(self.d, [s], shown)
        self.assertEqual(self.follows(s, todo, "rekordbox", shown["rekordbox"][REL]), {})
        self.assertEqual(todo["rekordbox"][REL]["hand"], ["title"])

    def test_the_first_run_follows_a_row_the_crate_wrote_from_older_tags(self):
        rel = "TrippingSax - Ariana Grande - Dangerous Woman (TrippingSax Remix).mp3"
        row = ["TrippingSax", "Ariana Grande - Dangerous Woman (TrippingSax Remix)"]
        s = song(rel, "Ariana Grande, TrippingSax", "Dangerous Woman (TrippingSax Remix)",
                 named={"artist": [row[0]], "title": [row[1]]})  # (the file's older tags, on record in names.json)
        todo = rownames.plan(self.d, [s], {"rekordbox": {rel: row}})
        self.assertEqual(self.follows(s, todo, "rekordbox", row), {"artist": s["artist"], "title": s["title"]})

    def test_a_name_he_trimmed_stays_even_with_no_record(self):
        # every word of these is in the song's own name, but The Crate never wrote them: he cut them down
        rel = "TrippingSax - Dangerous Woman (TrippingSax Remix).mp3"
        s = song(rel, "Ariana Grande, TrippingSax", "Dangerous Woman (TrippingSax Remix)")
        for row in (["Ariana Grande", s["title"]], [s["artist"], "Dangerous Woman"]):
            todo = rownames.plan(self.d, [s], {"rekordbox": {rel: row}})
            self.assertEqual(self.follows(s, todo, "rekordbox", row), {}, row)
        s = song(REL, "SoDown", "Gold (Original Mix)")
        rownames.remember(self.d, {"engine:X": {REL: ["SoDown", "Gold (Original Mix)"]}})
        todo = rownames.plan(self.d, [s], {"engine:X": {REL: ["SoDown", "Gold"]}})  # he cut "(Original Mix)"
        self.assertEqual(self.follows(s, todo, "engine:X", ["SoDown", "Gold"]), {})
        self.assertEqual(todo["engine:X"][REL]["hand"], ["title"])

    def test_a_placeholder_artist_leaves_the_title_he_typed(self):
        s = song(REL, "SoDown", "Gold (Can’t Hold Me Down)")
        rownames.remember(self.d, {"rekordbox": {REL: ["Promo", "Can't Hold Me Down"]}})
        row = ["Promo", "Gold - my edit"]  # the artist came from the file; the title he typed
        todo = rownames.plan(self.d, [s], {"rekordbox": {REL: row}})
        self.assertEqual(self.follows(s, todo, "rekordbox", row), {"artist": "SoDown"})
        self.assertEqual(todo["rekordbox"][REL]["hand"], ["title"])

    def test_a_row_crediting_the_uploader_the_file_lost_stays(self):
        rel = "CHOU - Good Things Fall Apart x Forever - Illenium (CHOU MASHUP).mp3"
        s = song(rel, "Good Things Fall Apart x Forever", "Illenium (CHOU MASHUP)")
        row = ["CHOU", "Good Things Fall Apart x Forever - Illenium (CHOU MASHUP)"]
        todo = rownames.plan(self.d, [s], {"rekordbox": {rel: row}})
        self.assertEqual(self.follows(s, todo, "rekordbox", row), {})

    def test_a_typed_name_stays_yours_after_the_file_is_renamed(self):
        aiff = REL[:-4] + ".aiff"
        rownames.remember(self.d, {"engine:X": {REL: ["SoDown", "Gold (Can’t Hold Me Down)"]}})
        rownames.plan(self.d, [song(REL, "SoDown", "Gold (Can’t Hold Me Down)")], {"engine:X": {REL: ["SoDown", "Gold - my edit"]}})
        rownames.moved(self.d, {aiff: REL})  # (dj.follow: the FLAC became an AIFF)
        s = song(aiff, "SoDown", "Gold (Can’t Hold Me Down)")
        shown = {"engine:X": {aiff: ["SoDown", "Gold - my edit"]}}
        todo = rownames.plan(self.d, [s], shown)
        self.assertEqual(self.follows(s, todo, "engine:X", shown["engine:X"][aiff]), {})
        self.assertEqual(rownames.ahead([s], todo["engine:X"])[0]["hand"], ["title"])

    def test_a_name_the_song_went_by_is_followed(self):
        s = song(REL, "SoDown", "Gold", named={"artist": ["Promo"]})
        rownames.remember(self.d, {"rekordbox": {REL: ["Someone", "Gold"]}})
        shown = {"rekordbox": {REL: ["Promo", "Gold"]}}
        self.assertEqual(self.follows(s, rownames.plan(self.d, [s], shown), "rekordbox", ["Promo", "Gold"]),
                         {"artist": "SoDown"})

    def test_in_step_rows_ask_nothing(self):
        s = song(REL, "SoDown", "Gold")
        self.assertEqual(rownames.plan(self.d, [s], {"rekordbox": {REL: ["SoDown", "Gold"]}}), {})
        self.assertEqual(rownames.count([s], {"rekordbox": {REL: ["Promo", "Gold"]}}), {"rekordbox": 1})


class EngineNames(unittest.TestCase):
    def test_names_there_reads_the_crate_rows(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        usb = os.path.join(d, "USB")
        os.makedirs(os.path.join(usb, "Engine Library", "Database2"))
        con = sqlite3.connect(engine.db_path(usb))
        con.executescript("CREATE TABLE Track (id INTEGER PRIMARY KEY, path TEXT, artist TEXT, title TEXT)")
        con.execute("INSERT INTO Track VALUES (1, ?, 'Promo', 'Can''t Hold Me Down')",
                    (f"../{place.web(usb)}/{REL}",))
        con.execute("INSERT INTO Track VALUES (2, '../Other/x.mp3', 'A', 'B')")
        con.commit(), con.close()
        self.assertEqual(engine.names_there(usb, [{"rel": REL}, {"rel": "gone.wav"}]),
                         {REL: ["Promo", "Can't Hold Me Down"]})
        self.assertIsNone(engine.names_there(os.path.join(d, "none"), []))


try:
    import mutagen  # (the private Python has it: ~/.local/share/crate-dj/python/bin/python3 -m unittest test_rownames)
except ImportError:
    mutagen = None


@unittest.skipUnless(mutagen, "needs mutagen: run with the private Python")
class Fetched(unittest.TestCase):
    """A Soulseek file tagged "Promo" takes the SoundCloud name inside it, by itself (review.py auto)."""

    def setUp(self):
        self.d, self.src = tempfile.mkdtemp(), tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.addCleanup(shutil.rmtree, self.src, True)
        self.path = os.path.join(self.src, REL)
        wav(self.path, tags=("Promo", "Can't Hold Me Down"))
        own = "Capochino - Tipsy.wav"  # the artist's own file: its title stays (L956), never auto
        wav(os.path.join(self.src, own), tags=("Capochino", "Tipsy (Master)"))
        self.put("safety-ok.tsv", f"{REL}\n{own}\n")
        self.put("soulseek.tsv", f"{LINK}\tSoDown - Gold (Can’t Hold Me Down)\t{self.path}\n")
        self.put("soulseek-from.tsv", f"{self.path}\tsomepeer\tMusic\\Promos\\SoDown - Can't Hold Me Down.wav\n")
        self.put(".listing", json.dumps({"webpage_url": LINK, "uploader": "SoDown",
                                         "title": "Gold (Can’t Hold Me Down)"}) + "\n" +
                 json.dumps({"webpage_url": "https://soundcloud.com/capochino/tipsy", "uploader": "Capochino",
                             "title": "Capochino - Tipsy"}) + "\n")

    def put(self, name, text):
        with open(os.path.join(self.d, name), "w") as f:
            f.write(text)

    def tags(self, path):
        now = naming._tags(naming.details._open(path))[1]
        return now.get("artist"), now.get("title")

    def test_promo_file_takes_the_soundcloud_name(self):
        self.assertEqual(review.auto(self.d, self.src), 1)
        self.assertEqual(self.tags(self.path), ("SoDown", "Gold (Can’t Hold Me Down)"))
        self.assertTrue(os.path.exists(self.path))  # its file name is the page's to tidy
        self.assertEqual(self.tags(os.path.join(self.src, "Capochino - Tipsy.wav")), ("Capochino", "Tipsy (Master)"))
        self.assertEqual(review.auto(self.d, self.src), 0)  # once is enough
        self.assertEqual(review.undo(self.d, self.src, REL), True)  # and the page's Undo still works
        self.assertEqual(self.tags(self.path), ("Promo", "Can't Hold Me Down"))

    def test_another_song_tagged_promo_is_left_for_a_listen(self):
        self.put("soulseek-from.tsv", f"{self.path}\tsomepeer\tMusic\\Promos\\Track 04.wav\n")
        wav(self.path, tags=("Promo", "Something Else Entirely"))
        self.assertEqual(review.auto(self.d, self.src), 0)
        self.assertEqual(self.tags(self.path), ("Promo", "Something Else Entirely"))
        self.assertEqual([t["file"] for t in review.lists(self.d, self.src)["wrong"]], [REL])

    def test_a_name_kept_as_it_is_stays(self):
        self.assertEqual(review.asis(self.d, self.src, REL), True)
        self.assertEqual(review.auto(self.d, self.src), 0)
        self.assertEqual(self.tags(self.path), ("Promo", "Can't Hold Me Down"))


class PerStick(unittest.TestCase):
    """A deck library's name record is kept per stick, as the other hand-edit records are (usbcopy.ident)."""

    def test_a_renamed_stick_keeps_its_record_and_another_of_the_same_name_has_its_own(self):
        top = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, top)
        d = os.path.join(top, "state")
        os.makedirs(d)
        a, b = os.path.join(top, "A", "LEXAR"), os.path.join(top, "B", "LEXAR")
        for stick, mark in ((a, "one"), (b, "two")):
            os.makedirs(place.folder(stick, d))
            with open(os.path.join(place.folder(stick, d), ".thecrate"), "w") as f:
                f.write(mark + "\n")
        self.assertEqual(rownames.key("engine", a, d), "engine@id:one")
        self.assertNotEqual(rownames.key("engine", a, d), rownames.key("engine", b, d))
        renamed = os.path.join(top, "A", "GIGS")
        os.rename(a, renamed)
        self.assertEqual(rownames.key("engine", renamed, d), "engine@id:one")


if __name__ == "__main__":
    unittest.main()
