"""The one-time redo of smart cues still as The Crate put them (smartedit.redo_due, smartcues.rerun, cues.smart_lock):
yours (set by you anywhere, or The Crate's that you moved or renamed on a deck or the page) never change. Run with the
private Python:

    ~/.local/share/crate-dj/python/bin/python3 -m unittest test_cue_redo

Libraries are in memory (test_smartcues.Fake): nothing of yours is read or written."""
import json, os, tempfile, unittest

import cues, smartcues, smartedit
from test_smartcues import Fake, fake_apply

BAR, DOWN = 4 * 60 / 128.0, 0.05
at = lambda b: round(DOWN + (b - 1) * BAR, 3)  # noqa: E731  (where bar b starts, in seconds)
OLD = [{"s": at(1), "label": "Intro"}, {"s": at(13), "label": "Build-up"}, {"s": at(17), "label": "Drop"},
       {"s": at(49), "label": "Breakdown"}]


class Redo(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir, self.src = self.tmp.name, os.path.join(self.tmp.name, "lib")
        os.makedirs(self.src)
        self.rels = ["mix.mp3", "his.mp3", "pure.mp3"]
        for n in self.rels:
            open(os.path.join(self.src, n), "wb").close()
        self.old = cues.gather, cues.apply, smartcues.points
        cues.apply = fake_apply
        self.new = [{"s": at(1), "label": "Intro"}, {"s": at(9), "label": "Build-up"}, {"s": at(17), "label": "Drop"},
                    {"s": at(41), "label": "Breakdown"}]
        smartcues.points = lambda path, pssi=None, step=None, grid=None: {
            "points": [dict(p) for p in self.new], "bar": round(BAR, 4), "lead": 0, "from": "sound",
            "down": DOWN}

    def tearDown(self):
        cues.gather, cues.apply, smartcues.points = self.old
        self.tmp.cleanup()

    def sync(self, places, keep=True):
        cues.gather = lambda src, usb, rels, mac_db, is_open, problems, dir=None, **k: (places, [], [])
        return cues.sync(self.dir, self.src, "", rels=self.rels, smart="all", keep=keep, is_open=lambda: False,
                         bars=True)

    def placed(self, keep=True):
        """Every song cued by an earlier version (before the redo): The Crate's cues on rekordbox and the USB."""
        smartcues.save(self.dir, {"songs": {r: {"points": [dict(p) for p in OLD], "bar": round(BAR, 4), "lead": 0,
                                                "down": DOWN, "v": smartcues.VERSION, "size": 0, "rb": False}
                                            for r in self.rels}, "since": 0})
        mac = Fake("mac", "mac", {r: {} for r in self.rels})
        mac.file = os.path.join(self.dir, "master.db")
        usb = Fake("usbdb@X", "usbdb", {r: {} for r in self.rels})
        self.sync([mac, usb], keep)
        return mac, usb

    def due(self):
        """As every song was before this version: cued, not redone yet."""
        data = smartcues.load(self.dir)
        for song in data["songs"].values():
            song.pop("re", None)
        smartcues.save(self.dir, data)

    def by_name(self, place, rel):
        return {v["name"]: v["ms"] for v in place.cues(rel).values() if v}

    def test_only_untouched_crate_cues_move_and_the_usb_gets_them(self):
        mac, usb = self.placed()
        # mix.mp3: you moved The Crate's Drop on the USB and renamed its Breakdown in rekordbox
        k = next(k for k, v in usb.cues("mix.mp3").items() if v["name"].startswith("Drop"))
        usb.have["mix.mp3"]["cues"][k] = dict(usb.cues("mix.mp3")[k], ms=int(at(18) * 1000))
        self.sync([mac, usb])  # (the edits come in first)
        m = next(k for k, v in mac.cues("mix.mp3").items() if v["name"].startswith("Breakdown"))
        mac.have["mix.mp3"]["cues"][m] = dict(mac.cues("mix.mp3")[m], name="vocal")
        self.sync([mac, usb])
        # his.mp3: every cue The Crate put, you changed
        for v in mac.have["his.mp3"]["cues"].values():
            v["name"] = "my " + v["name"]
        self.sync([mac, usb])
        self.due()
        data = smartcues.load(self.dir)
        self.assertTrue(all(smartedit.redo_due(s) for s in data["songs"].values() if s is not data["songs"]["his.mp3"]))
        his_before = json.dumps({p.name: p.cues("his.mp3") for p in (mac, usb)}, sort_keys=True)
        his_song = json.dumps(data["songs"]["his.mp3"], sort_keys=True)
        mix_before = {p.name: dict(p.cues("mix.mp3")) for p in (mac, usb)}
        self.assertFalse(smartedit.redo_due({**data["songs"]["his.mp3"], "put": []}))
        self.new.append({"s": at(65), "label": "Outro"})  # (a part it hadn't had: only a song with none of yours gets it)
        self.sync([mac, usb])
        for p in (mac, usb):  # your Drop move and your Breakdown name stay as you set them, everywhere they were
            got = p.cues("mix.mp3")
            drop = [v for v in got.values() if v["name"].startswith("Drop")]
            self.assertEqual(len(drop), 1, (p.name, got))
            self.assertEqual(drop[0]["ms"], int(at(18) * 1000) if p is usb else mix_before["mac"][
                next(k for k, v in mix_before["mac"].items() if v["name"].startswith("Drop"))]["ms"])
            self.assertIn("vocal", {v["name"] for v in got.values()}) if p is mac else None
            names = self.by_name(p, "mix.mp3")
            bu = [n for n in names if n.startswith("Build-up")]
            self.assertEqual([names[n] for n in bu], [int(at(9) * 1000)], (p.name, names))  # moved: 13.1 to 9.1
            self.assertIn("Build-up (9.1)", names)
        self.assertEqual(json.dumps({p.name: p.cues("his.mp3") for p in (mac, usb)}, sort_keys=True), his_before)
        after = smartcues.load(self.dir)["songs"]
        self.assertEqual(json.dumps({k: v for k, v in after["his.mp3"].items() if k != "re"}, sort_keys=True),
                         json.dumps({k: v for k, v in json.loads(his_song).items() if k != "re"}, sort_keys=True))
        for p in (mac, usb):  # pure.mp3, all The Crate's: moved on both libraries
            names = self.by_name(p, "pure.mp3")
            self.assertEqual(names.get("Build-up (9.1)"), int(at(9) * 1000), (p.name, names))
            self.assertEqual(names.get("Breakdown (41.1)"), int(at(41) * 1000), (p.name, names))
            self.assertNotIn("Build-up (13.1)", names)
            self.assertEqual(names.get("Outro (65.1)"), int(at(65) * 1000), (p.name, names))
            self.assertNotIn("Outro (65.1)", self.by_name(p, "mix.mp3"))
        self.assertFalse(any(smartedit.redo_due(s) for s in after.values()))
        before = {p.name: {r: dict(p.cues(r)) for r in self.rels} for p in (mac, usb)}
        self.new = [{"s": at(5), "label": "Drop"}]  # (worked out differently later: done once, not again)
        self.sync([mac, usb])
        self.assertEqual({p.name: {r: dict(p.cues(r)) for r in self.rels} for p in (mac, usb)}, before)

    def test_a_song_all_yours_is_left_byte_for_byte(self):
        mac, usb = self.placed()
        for p in (mac, usb):
            for v in p.have["his.mp3"]["cues"].values():
                v["ms"] += 700  # (each one moved on its deck)
        self.sync([mac, usb])
        self.due()
        song = json.dumps(smartcues.load(self.dir)["songs"]["his.mp3"], sort_keys=True)
        decks = json.dumps({p.name: p.cues("his.mp3") for p in (mac, usb)}, sort_keys=True)
        self.sync([mac, usb])
        self.assertEqual(json.dumps({p.name: p.cues("his.mp3") for p in (mac, usb)}, sort_keys=True), decks)
        got = smartcues.load(self.dir)["songs"]["his.mp3"]
        self.assertEqual(got.pop("re"), smartedit.VERSION)
        self.assertEqual(json.dumps(got, sort_keys=True), song)

    def test_a_cue_of_his_moved_by_an_older_version_stays(self):
        """A song all his whose Crate cues an older version moved (they carry "was"), each moved by him a little, so
        next to it on the decks: not taken off as a cue moved onto one of his would be (cues.smart_clear)."""
        mac, usb = self.placed()
        for p in (mac, usb):
            for v in p.have["his.mp3"]["cues"].values():
                v["ms"] += 700  # (each one moved a little on its deck: his, and within a bar of where it was)
        self.sync([mac, usb])
        data = smartcues.load(self.dir)
        song = data["songs"]["his.mp3"]
        for p in song["points"]:
            p["was"] = [[p["s"] - 8 * BAR, p["label"]]]
        song["moved"] = song["rev"]  # (as a work-out leaves it: the moves are The Crate's)
        smartcues.save(self.dir, data)
        self.due()
        before = smartcues.load(self.dir)["songs"]["his.mp3"]
        self.sync([mac, usb])
        got = smartcues.load(self.dir)["songs"]["his.mp3"]
        self.assertEqual(got.pop("re"), smartedit.VERSION)
        self.assertEqual(json.dumps(got, sort_keys=True), json.dumps(before, sort_keys=True))

    def test_kept_apart_too(self):
        """Cues not kept in step: each library moves its own."""
        mac, usb = self.placed(keep=False)
        self.due()
        self.sync([mac, usb], keep=False)
        for p in (mac, usb):
            self.assertEqual(self.by_name(p, "pure.mp3").get("Build-up (9.1)"), int(at(9) * 1000), p.name)

    def test_his_rule(self):
        song = {"points": [{"id": "0", "s": 1, "label": "Drop", "was": [[1, "Drop"]]}], "put": ["0"], "rev": 3,
                "moved": 2}
        self.assertTrue(smartedit.his(song, song["points"][0]))  # (changed on the page after The Crate's last move)
        self.assertFalse(smartedit.his({**song, "moved": 3}, song["points"][0]))
        self.assertFalse(smartedit.his({**song, "re": 5}, song["points"][0]))
        self.assertTrue(smartedit.his(song, {"id": "1", "s": 2, "label": "Drop", "you": True}))
        self.assertTrue(smartedit.his(song, {"id": "1", "s": 2, "label": "Drop", "name": "mine"}))

    def test_rerun_keeps_locked_points(self):
        have = {"points": [dict(p, id=str(i)) for i, p in enumerate(OLD)], "put": ["0", "1", "2", "3"],
                "bar": round(BAR, 4), "down": DOWN}
        got = {"points": [dict(p) for p in self.new], "bar": round(BAR, 4), "down": DOWN, "lead": 0}
        out = smartcues.rerun(have, got, lock={"2"})
        drop = [p for p in out["points"] if p["id"] == "2"]
        self.assertEqual(drop, [dict(OLD[2], id="2", you=True)])
        self.assertEqual(len([p for p in out["points"] if p["label"].startswith("Drop")]), 1)  # (no second Drop)
        self.assertIn("2", out["put"])
        self.assertEqual(out["fill"], [])  # (a song with yours gets no new points)
        self.assertIsNone(smartcues.rerun(have, got, lock={"0", "1", "2", "3"}))


    def test_learn_runs_once_before_the_redo(self):
        """dj.relearn: Learn runs by itself once per VERSION, only while a redo is due; a failed one isn't retried."""
        import subprocess
        from unittest import mock
        import cuelearn, dj
        mac, usb = self.placed()
        songs = [{"rel": r} for r in self.rels]
        ran = []
        fake = lambda cmd, **k: (ran.append(cmd), subprocess.CompletedProcess(cmd, 0, '{"line": "Learnt"}', ""))[1]  # noqa: E731
        with mock.patch.object(dj.subprocess, "run", side_effect=fake), mock.patch.object(dj, "PY", __file__):
            dj.relearn(self.dir, self.src, songs)
            self.assertEqual(ran, [])  # (nothing due)
            self.due()
            dj.relearn(self.dir, self.src, songs)
            self.assertEqual([c[2:] for c in ran], [["learn", self.dir, self.src]])
            cuelearn.save(self.dir, {**cuelearn.load(self.dir), "for": smartedit.VERSION})  # (as run() notes it)
            dj.relearn(self.dir, self.src, songs)
            self.assertEqual(len(ran), 1)


class Lines(unittest.TestCase):
    """Michael's hard rule (Dec 17): every cue The Crate puts sits on an 8-bar line, 1+8k from 1.1 (or 4 bars on for
    a whole song whose drops sit there); a Drop hit, where a fake drop's real drop lands, only on a free pad."""

    def song(self, n, full, dips=()):
        import numpy as np
        F = np.full((n, 4), -30.0)
        F[:, 0] = -12
        for a, b in full:
            F[a:b, 1], F[a:b, 0] = 0.0, -6
        for d in dips:  # (the sub-bass drops out for a bar or two: a fake drop)
            F[d, 1], F[d, 0] = -30, -14
        return {"F": F, "at": [2.0 * i for i in range(n + 1)], "parts": []}

    def bars(self, pts):
        return {p["label"]: p["s"] / 2.0 + 1 for p in pts}

    def test_fake_drop_gets_a_drop_hit_on_a_free_pad(self):
        pts = smartcues.phrased(self.song(96, [(32, 64), (72, 96)], dips=(32, 33)), {"number": True})
        b = self.bars(pts)
        self.assertEqual((b["Drop 1"], b["Drop 1 Hit"], b["Build-up 1"]), (33.0, 35.0, 25.0))
        self.assertEqual(smartcues.off_lines(pts, 0.0, 2.0), [])
        self.assertTrue(all((x - 1) % 8 == 0 for l, x in b.items() if not l.endswith("Hit")))

    def test_lines_count_from_1_1_when_the_first_bar_heard_is_later(self):
        s = self.song(96, [(32, 64), (72, 96)])  # (drops on 1.1's 33 and 73)
        late = {"F": s["F"][1:], "at": [a for a in s["at"][1:]], "parts": [(-1.0, "Intro")]}  # (heard from 2.1:
        # 1.1 at 0 s, where rekordbox's first phrase starts)
        self.assertEqual(smartcues.carried(late)["at"][0], 0.0)
        self.assertEqual(smartcues.carried(late)["parts"], [(0.0, "Intro")])
        self.assertEqual(smartcues.carried(dict(late, parts=[(-0.5, "Intro")]))["at"][0], 2.0)  # (anchor(): as it is)
        pts = smartcues.phrased(smartcues.carried(late), {"number": True})
        self.assertEqual(smartcues.off_lines(pts, 0.0, 2.0), [])
        self.assertEqual(self.bars(pts)["Drop 1"], 33.0)
        self.assertEqual(self.bars(pts)["Build-up 1"], 25.0)

    def test_no_free_pad_no_drop_hit(self):
        full = [(8 * k, "Drop %d" % (k + 1)) for k in range(8)]
        self.assertEqual(smartcues.lines(full + [(2, "Drop 1 Hit")]), full)
        self.assertIn((2, "Drop 1 Hit"), smartcues.lines(full[:7] + [(2, "Drop 1 Hit")]))

    def test_clashes(self):
        self.assertEqual(smartcues.lines([(16, "Drop 1"), (16, "Build-up 2"), (32, "Outro")]),
                         [(8, "Build-up 2"), (16, "Drop 1"), (32, "Outro")])  # (a Build-up goes a line back)
        self.assertEqual(smartcues.lines([(16, "Build-up 1"), (16, "Breakdown 1"), (24, "Drop 1")]),
                         [(16, "Build-up 1"), (24, "Drop 1")])  # (no free line: it goes)

    def test_four_bar_offset_for_the_whole_song(self):
        s = self.song(96, [(20, 52), (60, 92)])
        self.assertEqual(smartcues.phase(s["F"], []), 4)
        pts = smartcues.phrased(s, {"number": True})
        b = self.bars(pts)
        self.assertEqual((b["Build-up 1"], b["Drop 1"], b["Drop 2"]), (13.0, 21.0, 61.0))
        self.assertEqual(smartcues.off_lines(pts, 0.0, 2.0), [])
        self.assertEqual(smartcues.phase(self.song(96, [(16, 48), (56, 88)])["F"], []), 0)
        self.assertEqual(smartcues.phase(s["F"], [(20.0, "Drop"), (40.0, "Breakdown"), (64.0, "Drop")]), 0)  # (one
        # drop 4 off, one on: 1.1's lines, the odd one snaps)

    def test_snaps_a_drop_off_the_lines(self):
        have = {"bar": 2.0, "down": 0.0, "lead": 0, "from": "rekordbox", "done": ["truth"], "put": ["0", "1", "2"],
                "points": [{"id": "0", "s": 16 * 2.0, "label": "Drop 1"}, {"id": "1", "s": 36 * 2.0, "label": "Drop 2"},
                           {"id": "2", "s": 30 * 2.0, "label": "Build-up 2"}]}
        heard = {"points": [{"s": 33 * 2.0, "label": "Drop 2"}]}
        b = self.bars(smartcues.ruled(dict(have, points=[dict(p) for p in have["points"]]), heard, {})["points"])
        self.assertEqual((b["Drop 2"], b["Build-up 2"]), (33.0, 25.0))  # (37.1 is 4 off: the drop the sound hears)
        b = self.bars(smartcues.ruled(dict(have, points=[dict(p) for p in have["points"]]), {"points": []}, {})["points"])
        self.assertEqual(b["Drop 2"], 41.0)  # (none heard: the later line)


class Style(unittest.TestCase):
    """The style learnt, as one small portable file (style.json): bars and part names only."""

    def tru(self, cues):
        import cuelearn
        out = cuelearn.truth([(2.0 * (b - 1), n, None) for b, n, *_ in cues], [2.0 * i for i in range(129)])
        for t, c in zip(out, cues):
            t["pad"] = c[2] if len(c) > 2 else None
        return out

    def test_learns_the_8_bar_habit_and_the_hit(self):
        import cuelearn
        song = {"F": [[0, 0]] * 96}
        ex = [(song, self.tru([(1, "1.1 Bars"), (9, "Intro", "hot:B"), (25, "Build-up 1", "hot:C"), (33, "Drop 1", "hot:D"),
                               (35, "Drop 1 hit"), (81, "Outro")])),
              (song, self.tru([(1, "Intro", "hot:B"), (17, "Build-up 1", "hot:C"), (25, "Drop 1", "hot:D"), (81, "Outro")])),
              (song, self.tru([(3, "Intro"), (18, "Drop 1")]))]
        sh = cuelearn.shape(ex)
        self.assertEqual((sh["songs"], sh["eight"], sh["lines"], sh["hit"]), (3, 2, 8, 1))
        self.assertEqual(sh["build_to_drop"], 8)
        self.assertEqual(sh["pads"]["Drop"], "D")
        self.assertEqual(sh["outro_left"], 16)
        self.assertEqual((sh["cues"], sh["on8"]), (10, 8))
        self.assertIn("8 of your 10 cues sit on 8-bar lines (bar 1, 9, 17...); cues every 8 bars: yes, every cue on them in 2"
                      " of 3 songs", cuelearn.said(sh))

    def test_style_file_cloud_newer_wins_and_summary_is_anonymous(self):
        import cuelearn
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(cuelearn.load_style(d))
            cuelearn.save_style(d, {"all": {"step": {"full": 2.0}, "flags": {"number": True},
                                            "shape": {"songs": 4, "names": ["Intro", "Drop"], "at": {"Drop": 33}}},
                                    "groups": {"bass": {"step": {"full": 4.5}, "shape": {"songs": 5}}}}, at=1000)
            self.assertEqual(cuelearn.load_style(d)["style"]["all"]["step"], {"full": 2.0})
            self.assertEqual(cuelearn.styled(d)[0], {"full": 2.0})
            stale = {"version": 1, "updated": 500, "style": {"all": {"step": {"full": 4.5}}}}
            self.assertEqual(cuelearn.load_style(d, stale)["updated"], 1000)  # (an older cloud copy loses)
            newer = {"version": 1, "updated": 2000, "style": {"all": {"step": {"outro": 8}}}}
            with open(os.path.join(d, cuelearn.CLOUD), "w") as f:
                json.dump(newer, f)
            self.assertEqual(cuelearn.load_style(d)["updated"], 2000)  # (the account's newer one wins...)
            with open(os.path.join(d, cuelearn.STYLE)) as f:
                self.assertEqual(json.load(f)["style"]["all"]["step"], {"outro": 8})  # (...and is kept here)
            self.assertIsNone(cuelearn.load_style(d, {"version": 99, "updated": 9999, "style": {}})["style"].get("x"))
            cuelearn.save_style(d, {"all": {"shape": {"songs": 3, "names": ["Drop", "/Users/x/Music/a.mp3"],
                                                      "path": "~/Music/song.mp3"}},
                                    "groups": {"bass": {"shape": {"songs": 3}}, "Some Song.mp3": {}}}, at=3000)
            out = json.dumps(cuelearn.summary(d))
            self.assertNotIn("Music", out)
            self.assertNotIn(".mp3", out)
            self.assertIn('"bass"', out)

    def test_genre_groups(self):
        import cuelearn
        self.assertEqual([cuelearn.group(g) for g in ("Dubstep", "riddim", "Tech House", "House", "Hip Hop", "", None)],
                         ["bass", "bass", "open", "house", "hiphop", "open", "open"])
        with tempfile.TemporaryDirectory() as d:
            cuelearn.save_style(d, {"all": {"step": {"full": 2.0}}, "groups": {"bass": {"step": {"full": 4.5}}}})
            cuelearn.save(d, {"group_of": {"wub.mp3": "bass", "pop.mp3": "open"}})
            self.assertEqual(smartcues.learnt(d, "wub.mp3")["full"], 4.5)
            self.assertEqual(smartcues.learnt(d, "pop.mp3")["full"], 2.0)  # (too few of its own: the overall style)
            self.assertEqual(smartcues.learnt(d, "new.mp3")["full"], 2.0)

    def test_a_songs_group_by_its_tags_folder_and_tempo_else_the_librarys_own(self):
        import cuelearn
        from unittest import mock
        sg = cuelearn.song_group
        self.assertEqual(sg({"genres": [], "guess": ["Dubstep"]}), "bass")  # (a Liked Song not filed yet)
        self.assertEqual(sg({"genres": ["Electro"], "tag_genre": "Electro/Dubstep/Dance"}), "bass")
        self.assertEqual(sg({"genres": ["Bass House"]}), "house")
        self.assertEqual(sg({"genres": [], "rel": "Riddim/x.mp3"}), "bass")  # (its folder)
        self.assertEqual(sg({"genres": [], "bpm": 145.0}), "bass")  # (half-time, nothing else said)
        self.assertEqual(sg({"genres": ["Pop"], "bpm": 145.0}), "open")
        self.assertIsNone(sg({"genres": ["Electro"], "bpm": 124.0}))
        lib = [{"rel": "a.mp3", "genres": ["Dubstep"]}, {"rel": "b.mp3", "genres": ["Riddim"]},
               {"rel": "c.mp3", "genres": ["House"]}, {"rel": "d.mp3", "genres": ["Electro"]}, {"rel": "e.mp3", "genres": []}]
        with mock.patch("dj.library", return_value=lib):
            self.assertEqual(cuelearn.groups_of("x", "y"), {"a.mp3": "bass", "b.mp3": "bass", "c.mp3": "house",
                                                            "d.mp3": "bass", "e.mp3": "bass"})  # (unclear: the main one)
        with mock.patch("dj.library", return_value=[dict(x, genres=["House"]) for x in lib[:3]] + lib[3:]):
            self.assertEqual(cuelearn.groups_of("x", "y")["e.mp3"], "house")  # (another DJ's library: its own)
        with mock.patch("dj.library", return_value=lib[3:]):
            self.assertEqual(set(cuelearn.groups_of("x", "y").values()), {"open"})


if __name__ == "__main__":
    unittest.main()
