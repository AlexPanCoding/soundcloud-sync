"""rekordbox on the Mac: rows left behind when a song moved, was renamed or became another kind of file are joined to
the song (rekordbox.py left_behind/merge), and rows whose file is nowhere are listed for the page's Clear (dj.py
dead/clear_dead). A scratch master.db in a temp folder only, never the real one."""
import json, os, sys, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dj  # noqa: E402
import test_handmade as hand  # noqa: E402
song = hand.song


class DeadRows(hand.RekordboxMacHand):  # (its scratch library; only the tests below run here: load_tests)

    def write(self, rels, renamed=None, forget=(), running=lambda: 0, **more):
        lists = [["All songs", rels]]
        job = {"src": self.src, "backups": os.path.join(self.dir, "dj-backups"),
               "songs": [song(r, self.g.get(r, "House")) | {"length": 100} for r in rels], "lists": lists,
               "renamed": renamed or {}, "dead": os.path.join(self.dir, dj.DEAD), "forget": list(forget)} | more
        said = self.rb.sync(self.db, job, self.models, running, self.file)
        self.db.session.expire_all()
        return said

    def old_row(self, rel, at=None, **kw):
        """A row as rekordbox keeps one for a file that isn't there any more (made while it was, then moved aside
        into the temp folder: pyrekordbox adds only a file that is there)."""
        p = os.path.join(at or self.src, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(b"\xff\xfb\x00" * 10)
        c = self.db.add_content(p, Title=os.path.splitext(os.path.basename(rel))[0], **kw)
        self.db.commit()
        os.makedirs(os.path.join(self.tmp, "aside"), exist_ok=True)
        os.replace(p, os.path.join(self.tmp, "aside", str(c.ID)))
        return c

    def grid(self, c, first, changed=1, bpm=120.0):
        """A beat grid for the row (its ANLZ file in a scratch share folder), and rekordbox's count of changes to it."""
        import numpy as np, anlz
        from unittest import mock
        share = os.path.join(self.tmp, "share")
        if os.environ.get("REKORDBOX_SHARE") != share:
            env = mock.patch.dict(os.environ, {"REKORDBOX_SHARE": share})
            env.start()
            self.addCleanup(env.stop)
        G = {"bpm": bpm, "first": first, "bar": 0, "lead": 0.0, "secs": 20.0, "samples": 20 * 44100, "rate": 44100}
        dat, _ = anlz.files(G, np.zeros((3000, 5), np.float32), "/x/" + str(c.ID))
        os.makedirs(os.path.join(share, str(c.ID)), exist_ok=True)
        with open(os.path.join(share, str(c.ID), "ANLZ0000.DAT"), "wb") as f:
            f.write(dat)
        c.AnalysisDataPath, c.AnalysisUpdated = f"/{c.ID}/ANLZ0000.DAT", changed
        self.db.commit()

    def facts(self):
        with open(os.path.join(self.dir, self.rb.twins.FACTS)) as f:
            return json.load(f)

    def cue(self, c, kind, ms, comment=""):
        self.db.session.add(self.models.DjmdCue(
            ID=str(self.db.generate_unused_id(self.models.DjmdCue)), ContentID=c.ID, ContentUUID=c.UUID, InMsec=ms,
            InFrame=ms * 150 // 1000, OutMsec=-1, OutFrame=0, Kind=kind, Comment=comment, Color=-1,
            ColorTableIndex=0, rb_local_deleted=0))
        self.db.commit()

    def cues_of(self, cid):
        return sorted((r.Kind, r.InMsec, r.Comment) for r in self.db.query(self.models.DjmdCue).filter_by(ContentID=cid))

    def mine(self, *ids):
        p = self.db.get_playlist(Name="Mine", ParentID="root").first() or self.db.create_playlist("Mine")
        for i in ids:
            self.db.add_to_playlist(p, i)
        self.db.commit()
        return p

    def test_a_row_left_behind_by_a_conversion_joins_the_songs_own_row(self):
        self.write(["a.mp3", "b.mp3"])
        live = self.cid("a.mp3")
        dead = self.old_row("a.wav", Rating=3, DJPlayCount="2")
        self.cue(dead, 2, 30000, "Vocal")       # hot cue B: the live row's pad is empty
        self.cue(dead, 1, 1000, "1.1 Bars")     # The Crate's own smart cue: made again, never carried
        self.cue(dead, 0, 45000, "")            # a memory cue
        self.cue(self.db.get_content(ID=live), 1, 1000, "1.1 Bars")
        self.mine(self.cid("b.mp3"), dead.ID)   # his own list: the old row second
        dead_id = dead.ID
        said = self.write(["a.mp3", "b.mp3"], {os.path.join(self.src, "a.wav"): os.path.join(self.src, "a.mp3")})
        self.assertIn("1 old row joined to its song", said)
        self.assertIsNone(self.db.get_content(ID=dead_id))
        self.assertEqual(self.members("Mine", "root"), ["b.mp3", "a.mp3"])  # its place in his list kept
        self.assertEqual(self.cues_of(live), [(0, 45000, ""), (1, 1000, "1.1 Bars"), (2, 30000, "Vocal")])
        c = self.db.get_content(ID=live)
        self.assertEqual((c.Rating, str(c.DJPlayCount)), (3, "2"))
        self.assertEqual(dj.dead_rows(self.dir), [])
        self.assertTrue(os.listdir(os.path.join(self.dir, "dj-backups")))  # backed up first
        self.assertEqual(self.write(["a.mp3", "b.mp3"]), "")  # done: nothing left to do

    def test_a_list_both_rows_are_in_keeps_the_song_once(self):
        self.write(["a.mp3"])
        dead = self.old_row("a.flac")
        self.mine(self.cid("a.mp3"), dead.ID)
        self.write(["a.mp3"], {os.path.join(self.src, "a.flac"): os.path.join(self.src, "a.mp3")})
        p = self.db.get_playlist(Name="Mine", ParentID="root").first()
        self.assertEqual([(sp.TrackNo, os.path.basename(sp.Content.FolderPath)) for sp in p.Songs], [(1, "a.mp3")])

    def test_a_row_whose_file_has_no_row_is_pointed_at_it(self):
        dead = self.old_row("From Soulseek/c.flac", Rating=5)
        self.cue(dead, 3, 2000, "Drop")
        self.mine(dead.ID)
        was = dead.ID
        renamed = {os.path.join(self.src, "From Soulseek/c.flac"): os.path.join(self.src, "c.flac"),
                   os.path.join(self.src, "c.flac"): os.path.join(self.src, "c.mp3")}  # (followed step by step)
        self.write(["c.mp3"], renamed)
        c = self.db.get_content(ID=was)
        self.assertEqual((c.FolderPath, c.Rating, c.FileType), (os.path.join(self.src, "c.mp3"), 5, 1))
        self.assertEqual(self.cues_of(was), [(3, 2000, "Drop")])
        self.assertEqual(self.members("Mine", "root"), ["c.mp3"])
        self.assertEqual(len(self.db.get_content().all()), 1)  # no second row added

    def test_moved_in_finder_found_by_name_and_size(self):
        dead = self.old_row("Old folder/d.mp3")
        dead.FileSize = os.path.getsize(os.path.join(self.src, "d.mp3"))
        self.db.commit()
        self.write(["d.mp3"])
        self.assertEqual(self.db.get_content(ID=dead.ID).FolderPath, os.path.join(self.src, "d.mp3"))

    def test_another_kind_of_file_found_by_its_length(self):
        far = self.old_row("b.wav", Length=300)         # another song of that name: too long
        near = self.old_row("c.wav", Length=101)
        self.write(["b.mp3", "c.mp3"])
        self.assertEqual(self.db.get_content(ID=near.ID).FolderPath, os.path.join(self.src, "c.mp3"))
        self.assertEqual(self.db.get_content(ID=far.ID).FolderPath, os.path.join(self.src, "b.wav"))
        listed = [r["title"] for r in dj.dead_rows(self.dir)]
        self.assertEqual(listed, ["b"])

    def test_another_kind_of_file_in_another_folder_is_not_taken_for_it(self):
        self.put("e.mp3", 11, where=self.src)
        other = self.old_row("Other folder/e.wav", Length=100)  # a song of that name elsewhere, not on any record
        self.cue(other, 1, 5000, "His")
        self.write(["e.mp3"])
        self.assertEqual(self.db.get_content(ID=other.ID).FolderPath, os.path.join(self.src, "Other folder/e.wav"))
        self.assertEqual(self.cues_of(self.cid("e.mp3")), [])
        self.assertEqual([r["title"] for r in dj.dead_rows(self.dir)], ["e"])

    def test_a_twin_and_a_row_left_behind_in_one_run(self):
        self.put("a (2).mp3", 11, where=self.src)
        self.put("f.mp3", 12, where=self.src)
        self.write(["a.mp3", "a (2).mp3", "f.mp3"])
        twin, live = self.cid("a (2).mp3"), self.cid("a.mp3")
        os.replace(os.path.join(self.src, "a (2).mp3"), os.path.join(self.tmp, "a2"))
        dead = self.old_row("f.wav")
        self.cue(dead, 1, 3000, "Mine")
        job = {"src": self.src, "backups": os.path.join(self.dir, "dj-backups"),
               "songs": [song(r, "House") | {"length": 100} for r in ("a.mp3", "f.mp3")],
               "lists": [["All songs", ["a.mp3", "f.mp3"]]], "dead": os.path.join(self.dir, dj.DEAD),
               "renamed": {os.path.join(self.src, "f.wav"): os.path.join(self.src, "f.mp3")},
               "forget": [os.path.join(self.src, "a (2).mp3")],
               "handover": {os.path.join(self.src, "a (2).mp3"): os.path.join(self.src, "a.mp3")}}
        said = self.rb.sync(self.db, job, self.models, lambda: 0, self.file)
        self.db.session.expire_all()
        self.assertIn("1 old row joined to its song", said)
        self.assertIsNone(self.db.get_content(ID=twin))
        self.assertIsNotNone(self.db.get_content(ID=live))
        self.assertEqual(self.cues_of(self.cid("f.mp3")), [(1, 3000, "Mine")])

    def test_his_cues_named_like_smart_cues_come_along(self):
        self.put("g.mp3", 11, where=self.src)
        self.write(["g.mp3"])
        live = self.cid("g.mp3")
        dead = self.old_row("g.flac")
        self.cue(dead, 1, 2000, "Drop")         # his own, on a part name The Crate also uses
        self.cue(dead, 0, 9000, "Intro")
        self.write(["g.mp3"], {os.path.join(self.src, "g.flac"): os.path.join(self.src, "g.mp3")})
        self.assertEqual(self.cues_of(live), [(0, 9000, "Intro"), (1, 2000, "Drop")])

    def test_a_hot_cue_whose_pad_is_taken_goes_to_a_free_pad_or_memory(self):
        self.put("h.mp3", 11, where=self.src)
        self.write(["h.mp3"])
        live = self.db.get_content(ID=self.cid("h.mp3"))
        for kind, ms in ((1, 1000), (2, 2000)):
            self.cue(live, kind, ms, "1.1 Bars" if kind == 1 else "Drop 1")  # smart cues on pads A and B
        dead = self.old_row("h.flac")
        self.cue(dead, 1, 1000, "1.1 Bars")     # the same cue at the same time: not twice
        self.cue(dead, 2, 40000, "Vocal")       # his, on pad B: goes to the next free pad (C)
        self.cue(dead, 3, 50000, "Drop 1")      # a name the song's row has elsewhere: a memory cue at its time
        self.write(["h.mp3"], {os.path.join(self.src, "h.flac"): os.path.join(self.src, "h.mp3")})
        self.assertEqual(self.cues_of(live.ID), [(0, 50000, "Drop 1"), (1, 1000, "1.1 Bars"), (2, 2000, "Drop 1"),
                                                 (3, 40000, "Vocal")])

    def _old_and_new(self, name, changed_old, changed_new):
        """k.flac (gone, its row left) and k.mp3 (the song's row), each with its own grid 200 ms apart; a.mp3 and
        b.mp3 untouched analyses (rekordbox's count 1: the library's usual)."""
        self.put(name + ".mp3", 11, where=self.src)
        self.write(["a.mp3", "b.mp3", name + ".mp3"])
        for r in ("a.mp3", "b.mp3"):
            self.grid(self.db.get_content(ID=self.cid(r)), 0.5)
        live = self.db.get_content(ID=self.cid(name + ".mp3"))
        self.grid(live, 0.3, changed_new)
        dead = self.old_row(name + ".flac")
        self.grid(dead, 0.1, changed_old)
        self.cue(dead, 1, 2000, "Mine")
        said = self.write(["a.mp3", "b.mp3", name + ".mp3"], {os.path.join(self.src, name + ".flac"):
                                                              os.path.join(self.src, name + ".mp3")},
                          dir=self.dir, facts=os.path.join(self.dir, self.rb.twins.FACTS))
        return dead, live, said

    def test_an_old_row_with_an_untouched_grid_joins_the_song(self):
        dead, live, said = self._old_and_new("k", 1, 1)  # (two analyses rekordbox drew itself: the song's stays)
        self.assertIsNone(self.db.get_content(ID=dead.ID))
        self.assertEqual(self.cues_of(live.ID), [(1, 2200, "Mine")])  # (moved as the song's grid is)
        self.assertFalse(os.path.exists(os.path.join(self.dir, "grid-edits.json")))
        self.assertIn("1 old row joined", said)

    def test_his_grid_on_the_old_row_goes_onto_the_song(self):
        import gridedit
        dead, live, said = self._old_and_new("p", 3, 1)  # (changed in rekordbox: his)
        self.assertIsNone(self.db.get_content(ID=dead.ID))
        e = gridedit.load(self.dir)["p.mp3"]
        self.assertEqual((round(e["bpm"]), round(e["ms"])), (120, 131))  # his, for every library (gridedit.run)
        self.assertEqual([round(x) for x in e["base"]], [120, 331])  # Reset brings the song's own back
        self.assertEqual(self.cues_of(live.ID), [(1, 2000, "Mine")])  # (on his grid, where it was)
        self.assertIn("1 beat grid of yours carried", said)

    def test_an_old_row_with_his_own_grid_stays_beside_the_song(self):
        dead, live, said = self._old_and_new("q", 3, 2)  # (his on both rows, and they differ)
        self.assertEqual(self.db.get_content(ID=dead.ID).FolderPath, os.path.join(self.src, "q.flac"))
        self.assertEqual(self.cues_of(dead.ID), [(1, 2000, "Mine")])
        self.assertEqual(dj.dead_rows(self.dir), [])  # not listed for Clear either
        self.assertIn(os.path.join(self.src, "q.flac"), self.facts()["apart"])  # health.py: his to settle
        self.assertIn("1 old row left beside", said)

    def test_an_old_row_with_censor_spots_stays_when_the_song_has_its_own(self):
        self.put("m.mp3", 11, where=self.src)
        self.write(["m.mp3"])
        live = self.db.get_content(ID=self.cid("m.mp3"))
        dead = self.old_row("m.flac")
        for c in (live, dead):
            self.db.session.add(self.models.DjmdActiveCensor(
                ID=str(self.db.generate_unused_id(self.models.DjmdActiveCensor)), ContentID=c.ID, InMsec=1000,
                OutMsec=2000, Info=0, rb_local_deleted=0))
        self.db.commit()
        self.write(["m.mp3"], {os.path.join(self.src, "m.flac"): os.path.join(self.src, "m.mp3")})
        self.assertIsNotNone(self.db.get_content(ID=dead.ID))
        self.assertEqual(dj.dead_rows(self.dir), [])

    def test_a_song_thrown_back_and_to_get_again_is_not_listed_for_clear(self):
        self.write(["a.mp3"])
        gone = self.old_row("n.mp3")
        p = os.path.join(self.src, "n.mp3")
        for name, line in (("usb-thrown.tsv", f"{p}\t1234\n"),
                           ("soulseek-wrong.tsv", "https://sc/n\t1\t1234\tpeer\tf\tyou\tbad\n"),
                           ("to-buy.tsv", "N\thttps://sc/n\t\t100\n")):
            with open(os.path.join(self.dir, name), "w") as f:
                f.write(line)
        self.assertEqual(dj.coming(self.dir), [p])
        job_coming = dj.coming(self.dir)
        lists = [["All songs", ["a.mp3"]]]
        job = {"src": self.src, "backups": os.path.join(self.dir, "dj-backups"),
               "songs": [song("a.mp3", "House") | {"length": 100}], "lists": lists, "renamed": {},
               "dead": os.path.join(self.dir, dj.DEAD), "forget": [], "coming": job_coming}
        self.rb.sync(self.db, job, self.models, lambda: 0, self.file)
        self.assertEqual(dj.dead_rows(self.dir), [])
        with open(os.path.join(self.dir, "to-buy.tsv"), "w") as f:
            f.write("")  # got again: the old row has no song now, and is listed
        self.assertEqual(dj.coming(self.dir), [])
        self.write(["a.mp3"])
        self.assertEqual([r["title"] for r in dj.dead_rows(self.dir)], ["n"])
        self.assertIsNotNone(self.db.get_content(ID=gone.ID))

    def test_a_row_with_no_file_anywhere_is_listed_and_cleared_on_the_page(self):
        self.write(["a.mp3"])
        gone = self.old_row("Lost Lands set.mp3")
        self.write(["a.mp3"])
        self.assertEqual([r["title"] for r in dj.dead(self.dir)], ["Lost Lands set"])
        self.assertEqual(self.db.get_content(ID=gone.ID).FolderPath, os.path.join(self.src, "Lost Lands set.mp3"))
        self.assertEqual(dj.clear_dead(self.dir), 1)
        self.assertEqual((dj.dead(self.dir), dj.cleared(self.dir)), ([], 1))
        # rekordbox open: nothing written, still listed as cleared (Undo works until it's gone)
        said = self.write(["a.mp3"], forget=dj.forgotten(self.dir), running=lambda: 1234)
        self.assertIn("rekordbox is open", said)
        self.assertEqual(dj.cleared(self.dir), 1)
        self.assertEqual(dj.clear_dead(self.dir, undo=True), 1)
        self.assertEqual(([r["title"] for r in dj.dead(self.dir)], dj.cleared(self.dir)), (["Lost Lands set"], 0))
        dj.clear_dead(self.dir)
        said = self.write(["a.mp3"], forget=dj.forgotten(self.dir))
        self.assertIn("1 thrown-out song taken out", said)
        self.assertIsNone(self.db.get_content(ID=gone.ID))
        self.assertEqual((dj.dead(self.dir), dj.cleared(self.dir)), ([], 0))

    def test_rows_outside_the_music_folder_are_never_touched(self):
        other = self.old_row("his own.mp3", at=os.path.join(self.tmp, "elsewhere"))
        self.write(["a.mp3"])
        self.assertEqual(self.db.get_content(ID=other.ID).FolderPath, os.path.join(self.tmp, "elsewhere", "his own.mp3"))
        self.assertEqual(dj.dead_rows(self.dir), [])

    def test_the_records_are_read_as_full_paths(self):
        for name, line in (("dj-moved.tsv", "a.flac\tb/a.flac\n"), ("dj-converted.tsv", "b/a.flac\tb/a.mp3\t/T\t2026\n"),
                           ("soulseek-moved.tsv", f"{self.src}/From Soulseek/z.flac\t{self.src}/z.flac\n")):
            with open(os.path.join(self.dir, name), "w") as f:
                f.write(line)
        got = dj.renamed(self.dir, self.src)
        self.assertEqual(self.rb.chase({k: v for k, v in got.items()}, os.path.join(self.src, "a.flac")), "")
        self.put("b/a.mp3", 9, where=self.src)
        self.assertEqual(self.rb.chase(got, os.path.join(self.src, "a.flac")), os.path.join(self.src, "b/a.mp3"))
        self.assertEqual(got[f"{self.src}/From Soulseek/z.flac"], f"{self.src}/z.flac")


def load_tests(loader, tests, pattern):
    return unittest.TestSuite(DeadRows(n) for n in sorted(vars(DeadRows)) if n.startswith("test_"))


if __name__ == "__main__":
    unittest.main()
