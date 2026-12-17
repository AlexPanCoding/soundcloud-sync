"""Checks for editing genres on the Library Manager page: rename (and merge), delete, and ticked songs added to or
moved into a genre (genres.py, app.dj_post). Standard library only:

    python3 -m unittest test_genre_edit

Everything happens in a temp folder that stands in for the app's folder. No music file is touched: genres are
only names in genres.json."""
import os, shutil, tempfile, unittest
from unittest import mock

import app, dj, genres, layout, tempo


def fresh(**songs):
    return {"list": ["Dubstep", "Riddim", "Drum & Bass", "Rock"], "songs": dict(songs), "also": {}}


class Rename(unittest.TestCase):
    def test_rename_follows_every_song_and_keeps_the_main_genre_first(self):
        g = fresh(a=["Riddim", "Dubstep"], b=["Dubstep", "Riddim"])
        self.assertIsNone(genres.rename(g, "riddim", "Heavy Riddim"))
        self.assertEqual(g["list"], ["Dubstep", "Heavy Riddim", "Drum & Bass", "Rock"])
        self.assertEqual(g["songs"], {"a": ["Heavy Riddim", "Dubstep"], "b": ["Dubstep", "Heavy Riddim"]})

    def test_a_renamed_genre_still_catches_what_its_old_name_caught(self):
        g = fresh()
        genres.rename(g, "Drum & Bass", "DnB")
        table = genres.table_of(g)
        self.assertEqual(genres.match("jungle", table), "DnB")
        self.assertEqual(genres.match("Drum & Bass", table), "DnB")
        self.assertEqual(genres.decide({"key": "x", "sc_genre": "Drum & Bass"}, g), (["DnB"], "SoundCloud"))

    def test_renaming_into_an_existing_genre_merges_them(self):
        g = fresh(a=["Riddim", "Dubstep"], b=["Riddim"])
        self.assertIsNone(genres.rename(g, "Riddim", "dubstep"))
        self.assertEqual(g["list"], ["Dubstep", "Drum & Bass", "Rock"])
        self.assertEqual(g["songs"], {"a": ["Dubstep"], "b": ["Dubstep"]})
        self.assertEqual(genres.match("riddim", genres.table_of(g)), "Dubstep")

    def test_only_the_capitals_change(self):
        g = fresh(a=["Rock"])
        self.assertIsNone(genres.rename(g, "Rock", "ROCK"))
        self.assertEqual(g["list"][3], "ROCK")
        self.assertEqual(g["songs"]["a"], ["ROCK"])
        self.assertEqual(g["also"], {})
        self.assertEqual(genres.match("indie", genres.table_of(g)), "ROCK")  # Rock's other names still count

    def test_a_renamed_genre_keeps_its_tempo_range(self):
        g = fresh()
        genres.rename(g, "Drum & Bass", "DnB")
        genres.rename(g, "DnB", "Jungle")
        song = {"genres": ["Jungle"], "own_grid": {"bpm": 87.0}}
        self.assertEqual(tempo.octave(song, {}, g["was"]), (2, "genre"))  # 87 counted as 174, as before
        genres.rename(g, "Jungle", "dubstep")  # merged into Dubstep: Dubstep's own (none)
        self.assertEqual(tempo.octave({"genres": ["Dubstep"], "own_grid": {"bpm": 87.0}}, {}, g["was"]), (1, ""))

    def test_bad_names(self):
        g = fresh()
        self.assertTrue(genres.rename(g, "Jazz", "Swing"))
        self.assertTrue(genres.rename(g, "Rock", "  "))
        self.assertTrue(genres.rename(g, "Rock", genres.NONE))


class Remove(unittest.TestCase):
    def test_songs_keep_their_other_genres_and_none_is_left_pinned_empty(self):
        g = fresh(a=["Riddim", "Dubstep"], b=["Riddim"], c=[])
        genres.remove(g, "riddim")
        self.assertNotIn("Riddim", g["list"])
        self.assertEqual(g["songs"], {"a": ["Dubstep"], "c": []})  # b is automatic again; c was your own "none"


class Bulk(unittest.TestCase):
    def test_add_keeps_the_main_genre_and_move_replaces(self):
        g = fresh()
        now = {"a": ["Dubstep"], "b": [], "c": ["Rock", "Dubstep"]}
        genres.bulk(g, now, ["a", "b"], "riddim", "add")
        self.assertEqual(g["songs"], {"a": ["Dubstep", "Riddim"], "b": ["Riddim"]})
        genres.bulk(g, now, ["c"], "Drum & Bass", "move")
        self.assertEqual(g["songs"]["c"], ["Drum & Bass"])

    def test_a_new_name_joins_the_list_and_adding_twice_is_once(self):
        g = fresh()
        genres.bulk(g, {"a": ["Melodic Bass"]}, ["a"], "Melodic Bass", "add")
        self.assertEqual(g["list"][-1], "Melodic Bass")
        self.assertEqual(g["songs"]["a"], ["Melodic Bass"])

    def test_adding_a_genre_a_song_already_has_changes_nothing(self):
        g = fresh()
        genres.bulk(g, {"a": ["Dubstep", "Riddim"]}, ["a"], "dubstep", "add")
        self.assertEqual(g["songs"]["a"], ["Dubstep", "Riddim"])  # Dubstep stays the main genre

    def test_add_never_pushes_out_a_genre(self):
        g, eight = fresh(), [f"G{i}" for i in range(8)]
        self.assertTrue(genres.bulk(g, {"a": eight, "b": []}, ["a", "b"], "Riddim", "add"))
        self.assertEqual(g["songs"], {})  # nothing changed
        self.assertIsNone(genres.bulk(g, {"a": eight}, ["a"], "G3", "add"))


class Page(unittest.TestCase):
    """The page's calls, end to end through app.dj_post, with a stand-in library."""

    def setUp(self):
        self.dir = os.path.realpath(tempfile.mkdtemp())
        lib = [{"key": "a", "genres": ["Dubstep"]}, {"key": "b", "genres": []}, {"key": "c", "genres": ["Rock"]}]
        self.patches = [mock.patch.object(app, "DIR", self.dir), mock.patch.object(app, "dj_run", lambda wait=0: None),
                        mock.patch.object(dj, "library", lambda d, o: lib)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        shutil.rmtree(self.dir)

    def test_ticked_songs_move_into_a_genre(self):
        self.assertIsNone(app.dj_post("/api/dj/genres", {"keys": ["a", "b", "gone"], "move": "Riddim"}))
        self.assertEqual(genres.load(self.dir)["songs"], {"a": ["Riddim"], "b": ["Riddim"]})
        self.assertIsNone(app.dj_post("/api/dj/genres", {"keys": ["c"], "add": "Trap"}))
        self.assertEqual(genres.load(self.dir)["songs"]["c"], ["Rock", "Trap"])
        self.assertTrue(app.dj_post("/api/dj/genres", {"keys": ["gone"], "add": "Trap"}))
        self.assertTrue(app.dj_post("/api/dj/genres", {"keys": ["a"]}))

    def test_one_song_pick_still_works(self):
        self.assertIsNone(app.dj_post("/api/dj/genres", {"key": "a", "genres": ["Trap", "Dubstep"]}))
        self.assertEqual(genres.load(self.dir)["songs"]["a"], ["Trap", "Dubstep"])

    def test_rename_a_not_edm_genre_stays_not_edm(self):
        self.assertIsNone(app.dj_post("/api/dj/list", {"rename": "Rock", "to": "Indie Rock"}))
        g = genres.load(self.dir)
        self.assertIn("Indie Rock", g["list"])
        self.assertNotIn("Rock", g["list"])
        self.assertIn("Indie Rock", layout.load(self.dir)["other"])
        self.assertFalse(layout.edm(["Indie Rock"], layout.load(self.dir)))

    def test_an_old_name_used_again_starts_as_edm(self):
        app.dj_post("/api/dj/list", {"rename": "Rock", "to": "Guitar"})
        app.dj_post("/api/dj/list", {"rename": "Dubstep", "to": "Rock"})
        cfg = layout.load(self.dir)
        self.assertTrue(layout.edm(["Rock"], cfg))
        self.assertFalse(layout.edm(["Guitar"], cfg))
        app.dj_post("/api/dj/list", {"remove": "Pop"})
        app.dj_post("/api/dj/list", {"add": "Pop"})
        self.assertTrue(layout.edm(["Pop"], layout.load(self.dir)))

    def test_delete_into_another_genre_and_plain_delete(self):
        app.dj_post("/api/dj/genres", {"key": "c", "genres": ["Rock"]})
        self.assertIsNone(app.dj_post("/api/dj/list", {"rename": "Rock", "to": "Pop"}))  # delete, songs to Pop
        g = genres.load(self.dir)
        self.assertNotIn("Rock", g["list"])
        self.assertEqual(g["songs"]["c"], ["Pop"])
        self.assertIsNone(app.dj_post("/api/dj/list", {"remove": "Pop"}))
        self.assertNotIn("c", genres.load(self.dir)["songs"])

    def test_playlists_follow_a_rename(self):
        app.dj_post("/api/dj/list", {"rename": "Dubstep", "to": "Brostep"})
        g = genres.load(self.dir)
        songs = [{"rel": "a.mp3", "key": "a", "playlist": "", "mtime": 1, "index": 0,
                  "genres": genres.decide({"key": "a", "tag_genre": "dubstep"}, g)[0]}]
        names = [n for n, _ in dj.playlists(songs, g)]
        self.assertIn("Brostep", names)
        self.assertNotIn("Dubstep", names)


    def test_add_a_genre_with_words_that_mean_it(self):
        """A new genre and the words typed for it: songs tagged those words go to it, ahead of the built-in names
        (Bass House catches "bass house" on its own), into its deck playlist and its USB folder. A song's own pick
        still wins."""
        self.assertIsNone(app.dj_post("/api/dj/list", {"add": "Bassline", "words": "bass house,  bassline , "}))
        g = genres.load(self.dir)
        self.assertEqual(g["words"], {"Bassline": ["bass house", "bassline"]})
        g["list"].append("Bass House")
        song = {"key": "x", "sc_genre": "Bass House", "rel": "x.mp3", "playlist": "", "mtime": 1, "index": 0}
        self.assertEqual(genres.decide(song, g), (["Bassline"], "SoundCloud"))
        self.assertEqual(genres.decide({"key": "y", "sc_tags": ["basshouse"]}, g)[0], ["Bassline"])
        self.assertEqual(genres.decide({"key": "z", "title": "Wobble (Bassline Mix)"}, g)[0], ["Bassline"])
        song["genres"] = genres.decide(song, g)[0]
        self.assertIn("Bassline", [n for n, _ in dj.playlists([song], g)])
        cfg = dict(layout.load(self.dir), mode="genre")
        self.assertEqual(layout.folder(song["genres"], cfg), os.path.join(layout.EDM, "Bassline"))
        g["songs"]["x"] = ["House"]  # his pick for that song
        self.assertEqual(genres.decide(song, g), (["House"], "your pick"))

    def test_words_for_a_genre_change_clear_and_move(self):
        self.assertIsNone(app.dj_post("/api/dj/list", {"genre": "Riddim", "words": "briddim, tearout"}))
        self.assertIsNone(app.dj_post("/api/dj/list", {"genre": "Dubstep", "words": "tearout"}))  # a word means one genre
        g = genres.load(self.dir)
        self.assertEqual(g["words"], {"Riddim": ["briddim"], "Dubstep": ["tearout"]})
        self.assertEqual(genres.match("briddim", genres.table_of(g)), "Riddim")  # (built in: Dubstep)
        self.assertIsNone(app.dj_post("/api/dj/list", {"genre": "Riddim", "words": ""}))
        self.assertEqual(genres.load(self.dir)["words"], {"Dubstep": ["tearout"]})
        self.assertTrue(app.dj_post("/api/dj/list", {"genre": "Jazz", "words": "swing"}))
        self.assertTrue(app.dj_post("/api/dj/list", {"genre": "Riddim", "words": ",".join("w%d" % i for i in range(21))}))
        self.assertTrue(app.dj_post("/api/dj/list", {"add": "Bad", "words": "x" * 41}))
        self.assertNotIn("Bad", genres.load(self.dir)["list"])  # nothing saved when its words are refused

    def test_a_word_too_broad_to_go_by_counts_once_you_give_it_and_spellings_are_one_word(self):
        """"bass" alone sorts nothing, until you say it means a genre. "tear out" and "tearout" are one word:
        the last genre given it has it, whatever the order on your list."""
        g = genres.load(self.dir)
        self.assertIsNone(genres.match("bass", genres.table_of(g)))
        self.assertIsNone(app.dj_post("/api/dj/list", {"genre": "Riddim", "words": "bass"}))
        self.assertEqual(genres.match("Bass", genres.table_of(genres.load(self.dir))), "Riddim")
        self.assertIsNone(genres.match("dance", genres.table_of(genres.load(self.dir))))
        self.assertIsNone(app.dj_post("/api/dj/list", {"genre": "House", "words": "tear out"}))
        self.assertIsNone(app.dj_post("/api/dj/list", {"genre": "Riddim", "words": "bass, tearout"}))
        g = genres.load(self.dir)
        self.assertEqual(g["words"], {"Riddim": ["bass", "tearout"]})
        self.assertIsNone(app.dj_post("/api/dj/list", {"genre": "Riddim", "words": "bass, tearout, bassmusic"}))
        g = genres.load(self.dir)
        self.assertEqual(genres.match("bass music", genres.table_of(g)), "Riddim")  # (too broad, but yours)
        for spelling in ("tearout", "Tear Out", "tear-out"):
            self.assertEqual(genres.match(spelling, genres.table_of(g)), "Riddim", spelling)

    def test_words_follow_a_rename_and_a_merge_and_go_with_a_delete(self):
        app.dj_post("/api/dj/list", {"genre": "Riddim", "words": "briddim"})
        app.dj_post("/api/dj/list", {"genre": "Dubstep", "words": "tearout"})
        app.dj_post("/api/dj/list", {"rename": "Riddim", "to": "Heavy"})
        self.assertEqual(genres.load(self.dir)["words"]["Heavy"], ["briddim"])
        app.dj_post("/api/dj/list", {"rename": "Heavy", "to": "dubstep"})  # merged
        g = genres.load(self.dir)
        self.assertEqual(g["words"], {"Dubstep": ["tearout", "briddim"]})
        app.dj_post("/api/dj/list", {"remove": "Dubstep"})
        self.assertEqual(genres.load(self.dir)["words"], {})

    def test_your_word_wins_in_every_spelling_over_a_built_in_name(self):
        """A word you gave a genre means it however it is written, even when the other spelling is a known genre."""
        self.assertIsNone(app.dj_post("/api/dj/list", {"genre": "Riddim", "words": "basshouse"}))
        table = genres.table_of(genres.load(self.dir))
        for spelling in ("basshouse", "bass house", "Bass-House"):
            self.assertEqual(genres.match(spelling, table), "Riddim", spelling)

    def test_a_merge_that_would_hold_too_many_words_changes_nothing(self):
        app.dj_post("/api/dj/list", {"genre": "Riddim", "words": ", ".join(f"riddimword{i}" for i in range(11))})
        app.dj_post("/api/dj/list", {"genre": "Dubstep", "words": ", ".join(f"dubword{i}" for i in range(11))})
        before = genres.load(self.dir)
        self.assertEqual(app.dj_post("/api/dj/list", {"rename": "Riddim", "to": "Dubstep"}),
                         "Together they'd have too many words. Take some off Riddim first.")
        self.assertEqual(genres.load(self.dir), before)
        app.dj_post("/api/dj/list", {"genre": "Riddim", "words": "riddimword0, dubword0"})  # (dubword0 moves over)
        self.assertIsNone(app.dj_post("/api/dj/list", {"rename": "Riddim", "to": "Dubstep"}))
        words = genres.load(self.dir)["words"]["Dubstep"]
        self.assertEqual(len(words), 12)
        self.assertIsNone(genres.set_words(genres.load(self.dir), "Dubstep", ", ".join(words)))  # still editable

    def test_a_genre_typed_on_a_deck_is_that_genre_not_one_a_word_points_to(self):
        """Bassline has the word "bass house"; a song changed to Bass House in rekordbox stays Bass House."""
        import json
        g = genres.load(self.dir)
        g["list"] += ["Bass House", "Bassline"]
        genres.save(self.dir, g)
        self.assertIsNone(app.dj_post("/api/dj/list", {"genre": "Bassline", "words": "bass house, wobblez"}))
        song = {"rel": "a.mp3", "key": "k1", "genres": ["Dubstep"], "tag_genre": "", "artist": "A", "title": "T"}
        with open(os.path.join(self.dir, dj.WRITTEN), "w") as f:
            json.dump({"rekordbox": {"a.mp3": "Dubstep"}}, f)
        self.assertEqual(dj.adopt(self.dir, [song], {"rekordbox": {"a.mp3": "Bass House"}}), 1)
        self.assertEqual(genres.load(self.dir)["songs"]["k1"], ["Bass House"])
        self.assertEqual(dj.adopt(self.dir, [song], {"rekordbox": {"a.mp3": "Wobblez"}}), 1)  # (typed: kept as typed)
        self.assertEqual(genres.load(self.dir)["songs"]["k1"], ["Wobblez"])

    def test_a_genre_typed_on_a_deck_wins_over_a_word_even_when_it_isnt_on_the_list(self):
        """Bassline has the word "bass house" and Bass House isn't on the list: a Bassline song typed "Bass House"
        in rekordbox becomes Bass House (a new genre), never skipped as unchanged and written back over."""
        import json
        g = genres.load(self.dir)
        g["list"] = [x for x in g["list"] if genres.norm(x) != "bass-house"] + ["Bassline"]
        genres.save(self.dir, g)
        self.assertIsNone(app.dj_post("/api/dj/list", {"genre": "Bassline", "words": "bass house"}))
        song = {"rel": "a.mp3", "key": "k1", "genres": ["Bassline"], "tag_genre": "", "artist": "A", "title": "T"}
        with open(os.path.join(self.dir, dj.WRITTEN), "w") as f:
            json.dump({"rekordbox": {"a.mp3": "Bassline"}}, f)
        self.assertEqual(dj.adopt(self.dir, [song], {"rekordbox": {"a.mp3": "Bass House"}}), 1)
        g = genres.load(self.dir)
        self.assertEqual(g["songs"]["k1"], ["Bass House"])
        self.assertIn("Bass House", g["list"])

    def test_delete_into_other(self):
        """"Its songs to Other": a genre named Other is made for them, filed with the not-EDM songs."""
        app.dj_post("/api/dj/genres", {"key": "a", "genres": ["Dubstep"]})
        self.assertIsNone(app.dj_post("/api/dj/list", {"rename": "Dubstep", "to": "Other"}))
        g = genres.load(self.dir)
        self.assertEqual(g["songs"]["a"], ["Other"])
        self.assertNotIn("Dubstep", g["list"])
        self.assertFalse(layout.edm(["Other"], layout.load(self.dir)))
        app.dj_post("/api/dj/genres", {"key": "c", "genres": ["Riddim"]})
        self.assertIsNone(app.dj_post("/api/dj/list", {"rename": "Riddim", "to": "other"}))  # Other there: merged
        self.assertEqual(genres.load(self.dir)["songs"]["c"], ["Other"])


if __name__ == "__main__":
    unittest.main()
