"""Search with a different name (searchname.py): the name guessed for the form, the names tried, the name kept for
later passes, and what the song's row shows while its search runs (status)."""
import csv
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

import searchname
import soulseek

HERE = os.path.dirname(os.path.abspath(__file__))
LINK = "https://soundcloud.com/budigod/kpop"
NAME = "budigod - Eric Reprid - KPOP"


def tsv(d, name, *rows):
    with open(os.path.join(d, name), "w") as f:
        f.writelines("\t".join(map(str, r)) + "\n" for r in rows)


class Guess(unittest.TestCase):
    def test_the_uploader_is_dropped_when_the_title_names_the_artist(self):
        self.assertEqual(searchname.guess(NAME), ("Eric Reprid", "KPOP"))
        self.assertEqual(searchname.uploader(NAME), "budigod")

    def test_artist_dash_title(self):
        self.assertEqual(searchname.guess("Eric Reprid - KPOP"), ("Eric Reprid", "KPOP"))
        self.assertEqual(searchname.guess("Some Label – Eric Reprid – KPOP [FREE DL]"), ("Eric Reprid", "KPOP"))
        self.assertEqual(searchname.guess("KPOP"), ("", "KPOP"))
        self.assertEqual(searchname.uploader("KPOP"), "")


class Ways(unittest.TestCase):
    def test_every_kind_of_name_best_first(self):
        w = searchname.ways("Eric Reprid & Jo x Amy feat. Dee", "K-POP (feat. Dee)", "budigod", "185")
        self.assertEqual(w[0], ("Eric Reprid & Jo x Amy feat. Dee", "K-POP (feat. Dee)"))  # artist + title
        self.assertEqual(w[1], ("K-POP (feat. Dee)", "Eric Reprid & Jo x Amy feat. Dee"))  # title + artist
        self.assertEqual(w[2], ("", "K-POP (feat. Dee)"))  # the title alone: its length is known
        self.assertLessEqual(len(w), searchname.MAX)

    def test_spellings_splits_plain_and_uploader(self):
        w = searchname.ways("Eric Reprid & Jo", "KPOP", "budigod", "185")
        for x in [("Eric Reprid & Jo", "K-POP"), ("Eric Reprid & Jo", "K Pop"), ("Eric Reprid", "KPOP"), ("Jo", "KPOP"),
                  ("budigod", "KPOP")]:
            self.assertIn(x, w)
        self.assertIn(("Beyonce", "Deja Vu"), searchname.ways("Beyoncé", "Déjà Vu!"))
        self.assertIn(("A", "K POP"), searchname.ways("A", "K-POP"))
        self.assertIn(("A", "KPOP"), searchname.ways("A", "K-POP"))
        self.assertIn(("A", "KPop"), searchname.ways("A", "K Pop"))
        self.assertIn(("A", "Song"), searchname.ways("A", "Song (feat. B)", "", "200"))

    def test_the_title_alone_only_with_a_length(self):
        self.assertNotIn(("", "KPOP"), searchname.ways("Eric Reprid", "KPOP", "budigod", ""))

    def test_looser_names_only_with_a_length(self):
        """Without the song's length there is nothing to catch another song a looser search brings: only the name
        and the ways it is written."""
        w = searchname.ways("Eric Reprid & Jo", "KPOP (feat. Dee)", "budigod", "")
        self.assertEqual(w, [("Eric Reprid & Jo", "KPOP (feat. Dee)"), ("KPOP (feat. Dee)", "Eric Reprid & Jo"),
                             ("Eric Reprid & Jo", "KPOP feat Dee"), ("Eric Reprid & Jo", "K-POP (feat. Dee)"),
                             ("Eric Reprid & Jo", "K Pop (feat. Dee)")])
        for loose in (("", "KPOP (feat. Dee)"), ("Eric Reprid", "KPOP (feat. Dee)"), ("Jo", "KPOP (feat. Dee)"),
                      ("Eric Reprid & Jo", "KPOP"), ("budigod", "KPOP (feat. Dee)")):
            self.assertNotIn(loose, w)
            self.assertIn(loose, searchname.ways("Eric Reprid & Jo", "KPOP (feat. Dee)", "budigod", "185"))
        w = searchname.ways("Eric Reprid", "KPOP", "Eric Reprid", "185")
        self.assertEqual(len({(a.lower(), t.lower()) for a, t in w}), len(w))  # never the same name twice
        self.assertEqual(sum(a == "Eric Reprid" and t == "KPOP" for a, t in w), 1)


class Kept(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.slsk = os.path.join(self.d, "music")
        os.mkdir(self.slsk)
        tsv(self.d, "to-buy.tsv", [NAME, LINK, "", "185"])

    def rows(self):
        with open(os.path.join(self.d, "soulseek.csv"), newline="") as f:
            return [(r["Artist"], r["Title"]) for r in csv.DictReader(f)]

    def test_a_saved_name_is_used_by_every_later_pass(self):
        self.assertEqual(searchname.save(self.d, LINK, "Eric\tReprid", " "), "Type the song's name.")
        self.assertIsNone(searchname.save(self.d, LINK, "Eric Reprid", "K-POP"))
        self.assertEqual([r[2:4] for r in soulseek.to_get(self.d)], [("Eric Reprid", "K-POP")])
        soulseek.prepare(self.d, self.slsk)  # a later sync: the saved name is the song's own search
        self.assertEqual(self.rows()[0], ("Eric Reprid", "K-POP"))
        # missed under it: the next sync searches it again by the same name first, then the other ways it can be written
        with open(os.path.join(self.d, "soulseek-missed.tsv"), "w") as f:
            f.write(soulseek.SEARCH + f"{LINK}\t{soulseek.query('Eric Reprid', 'K-POP')}\t1\t{int(time.time()) - 3 * 86400}\n")
        soulseek.prepare(self.d, self.slsk)
        self.assertEqual(self.rows()[0], ("Eric Reprid", "K-POP"))
        self.assertIn(("Eric Reprid", "KPOP"), self.rows())
        # and the to-get list and file names are untouched: only the search changed
        with open(os.path.join(self.d, "to-buy.tsv")) as f:
            self.assertIn(NAME, f.read())

    def test_search_now_searches_that_song_alone_every_way(self):
        tsv(self.d, "to-buy.tsv", [NAME, LINK, "", "185"], ["Other - Song", "https://soundcloud.com/o/s", "", "200"])
        searchname.save(self.d, LINK, "Eric Reprid", "KPOP")
        searchname.ask(self.d, LINK)
        os.replace(os.path.join(self.d, searchname.QUEUE), os.path.join(self.d, searchname.RUNNING))
        with mock.patch.dict(os.environ, {"SLSK_ONLY": os.path.join(self.d, searchname.RUNNING)}):
            soulseek.prepare(self.d, self.slsk)
        self.assertEqual(self.rows(), searchname.ways("Eric Reprid", "KPOP", "budigod", "185"))
        # every way is on record for the song (soulseek-also.tsv): what sockseek brings back counts for it
        self.assertEqual({(r[1], r[2]) for r in soulseek.alsos(self.d) if r[0] == LINK},
                         set(self.rows()[1:]))

    def test_found_by_another_way_it_is_kept_under_the_saved_name(self):
        searchname.save(self.d, LINK, "Eric Reprid", "KPOP")
        p = os.path.join(self.slsk, "KPOP - Eric Reprid.flac")  # found by title + artist: sockseek names it that way
        with open(p, "wb") as f:
            f.write(b"x" * 100)
        with open(os.path.join(self.slsk, ".index.sldl"), "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["filepath", "artist", "title", "state"])
            w.writerow([p, "KPOP", "Eric Reprid", "1"])
        tsv(self.d, soulseek.ALSO, [LINK, "KPOP", "Eric Reprid", int(time.time())])
        with mock.patch.object(soulseek, "judge", return_value=""), mock.patch.object(soulseek, "check_all"), \
                mock.patch.object(soulseek, "strays"), mock.patch.object(soulseek, "suspects", return_value={}), \
                mock.patch.object(soulseek, "inside", return_value=(185.0, "Eric Reprid", "KPOP")):
            soulseek.record(self.d, self.slsk)
        self.assertEqual([os.path.basename(g[2]) for g in soulseek.load_got(self.d)], ["Eric Reprid - KPOP.flac"])
        self.assertTrue(os.path.exists(os.path.join(self.slsk, "Eric Reprid - KPOP.flac")))

    def test_the_file_is_checked_against_the_name_you_typed(self):
        """The real judge (only the tags it reads, and the sound check, are stand-ins): the playlist calls the song
        something else entirely, so by the playlist's name the file would be another song; by the typed one it is
        the song."""
        link, odd = "https://soundcloud.com/budigod/thing", "budigod - korean pop thing"
        tsv(self.d, "to-buy.tsv", [odd, link, "", "185"])
        searchname.save(self.d, link, "Eric Reprid", "KPOP")
        p = os.path.join(self.slsk, "Eric Reprid - KPOP.mp3")
        with open(p, "wb") as f:
            f.write(b"x" * 100)
        with open(os.path.join(self.slsk, ".index.sldl"), "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["filepath", "artist", "title", "state"])
            w.writerow([p, "Eric Reprid", "KPOP", "1"])
        thrown = []
        import audio
        with mock.patch.object(soulseek, "inside", return_value=(185.0, "Eric Reprid", "KPOP")), \
                mock.patch.object(audio, "fake", return_value=""):
            self.assertTrue(soulseek.judge(p, odd, 185.0).startswith("inside it is another song"))  # (the playlist's)
            self.assertEqual(soulseek.judge(p, "Eric Reprid - KPOP", 185.0), "")
            with mock.patch.object(soulseek, "check_all"), mock.patch.object(soulseek, "strays"), \
                    mock.patch.object(soulseek, "suspects", return_value={}), \
                    mock.patch.object(soulseek, "throw_back", lambda *a, **k: thrown.append(a[4]) or True):
                soulseek.record(self.d, self.slsk)
        self.assertEqual(thrown, [])
        self.assertEqual([g[0] for g in soulseek.load_got(self.d)], [link])

    def test_renaming_never_overwrites_a_file(self):
        p = os.path.join(self.slsk, "KPOP - Eric Reprid.flac")
        with open(p, "w") as f:
            f.write("found")
        to = os.path.join(self.slsk, "Eric Reprid - KPOP.flac")
        with open(to, "w") as f:
            f.write("yours")
        self.assertEqual(searchname.name_file(p, "Eric Reprid", "KPOP"), p)
        with open(to) as f:
            self.assertEqual(f.read(), "yours")
        with open(p) as f:
            self.assertEqual(f.read(), "found")
        # (made just as the rename happens: the link that makes the new name fails, nothing is replaced)
        os.replace(to, to + ".x")
        real = os.link
        def late(a, b):
            with open(b, "w") as f:
                f.write("came just now")
            return real(a, b)
        with mock.patch.object(searchname.os, "link", late):
            self.assertEqual(searchname.name_file(p, "Eric Reprid", "KPOP"), p)
        with open(to) as f:
            self.assertEqual(f.read(), "came just now")
        self.assertTrue(os.path.exists(p))

    def test_kept_files_are_written_whole(self):
        searchname.save(self.d, LINK, "Eric Reprid", "KPOP")
        searchname.ask(self.d, LINK)
        self.assertEqual([n for n in os.listdir(self.d) if n.endswith(".tmp") or n.startswith(
            (soulseek.NAMES + ".", searchname.ASKED + "."))], [])
        with mock.patch.object(searchname.json, "dumps", side_effect=RuntimeError("disk full")):
            with self.assertRaises(RuntimeError):
                searchname.ask(self.d, LINK)
        self.assertEqual(set(searchname._asked(self.d)), {LINK})  # the one before is still whole
        self.assertEqual([n for n in os.listdir(self.d) if n.startswith(searchname.ASKED + ".")], [])

    def test_a_file_found_another_way_takes_the_saved_name(self):
        p = os.path.join(self.slsk, "KPOP - Eric Reprid.flac")
        open(p, "w").close()
        to = searchname.name_file(p, "Eric Reprid", "KPOP")
        self.assertEqual(os.path.basename(to), "Eric Reprid - KPOP.flac")
        self.assertTrue(os.path.exists(to))
        q = os.path.join(self.slsk, "KPOP.flac")
        open(q, "w").close()
        self.assertEqual(searchname.name_file(q, "Eric Reprid", "KPOP"), q)  # that name's taken: left as it is


class Status(unittest.TestCase):
    """What the row shows after Search now, read by the page (/api/state "custom", /api/search-name)."""
    def setUp(self):
        self.d = tempfile.mkdtemp()
        tsv(self.d, "to-buy.tsv", [NAME, LINK, "", "185"])
        searchname.save(self.d, LINK, "Eric Reprid", "KPOP")
        searchname.ask(self.d, LINK)

    def run_now(self, searched=()):
        os.replace(os.path.join(self.d, searchname.QUEUE), os.path.join(self.d, searchname.RUNNING))
        with open(os.path.join(self.d, ".running"), "w") as f:
            f.write(str(os.getpid()))
        w = searchname.ways("Eric Reprid", "KPOP", "budigod", "185")
        with open(os.path.join(self.d, "soulseek.csv"), "w", newline="") as f:
            c = csv.writer(f)
            c.writerow(["Artist", "Title", "Length"])
            c.writerows([(a, t, 185) for a, t in w])
        tsv(self.d, soulseek.ALSO, *[(LINK, a, t, int(time.time())) for a, t in w[1:]])
        with open(os.path.join(self.d, "soulseek-pass.log"), "w") as f:
            f.writelines(f"[info] [jobs] [{i}] SongJob: searching: {soulseek.query(*w[i])}\n" for i in searched)
        return len(w)

    def test_queued(self):
        self.assertEqual(searchname.status(self.d), {LINK: {"state": "queued", "name": NAME}})

    def test_searching_n_of_m(self):
        m = self.run_now(searched=(0, 1, 2, 2))
        self.assertEqual(searchname.status(self.d)[LINK], {"state": "searching", "n": 3, "m": m, "mp3": False, "name": NAME})

    def test_waiting_for_the_soulseek_limit(self):
        self.run_now()
        with open(os.path.join(self.d, searchname.WAITING), "w") as f:
            f.write(str(int(time.time()) + 100))
        self.assertEqual(searchname.status(self.d)[LINK], {"state": "waiting", "name": NAME})

    def test_found(self):
        tsv(self.d, "soulseek.tsv", [LINK, NAME, "/x/Eric Reprid - KPOP.flac"])
        os.replace(os.path.join(self.d, searchname.QUEUE), os.path.join(self.d, "q.old"))
        self.assertEqual(searchname.status(self.d)[LINK], {"state": "found", "file": "Eric Reprid - KPOP.flac", "name": NAME})

    def test_not_found_tries_again(self):
        os.replace(os.path.join(self.d, searchname.QUEUE), os.path.join(self.d, "q.old"))
        now = time.time()
        with open(os.path.join(self.d, "soulseek-missed.tsv"), "w") as f:
            f.write(soulseek.SEARCH + f"{LINK}\t{soulseek.query('Eric Reprid', 'KPOP')}\t1\t{int(now)}\n")
        again = time.strftime("%b %-d", time.localtime(soulseek.next_look((None, 1, int(now)))))
        self.assertEqual(searchname.status(self.d, now)[LINK], {"state": "missing", "again": again, "name": NAME})
        os.replace(os.path.join(self.d, "soulseek-missed.tsv"), os.path.join(self.d, "m.old"))
        self.assertEqual(searchname.status(self.d, now)[LINK], {"state": "missing", "again": "next sync", "name": NAME})
        # an hour on, the row is back to how it always looks
        self.assertEqual(searchname.status(self.d, now + searchname.KEEP + 5), {})

    def test_the_result_shows_for_an_hour_from_when_its_run_ended(self):
        """Queued behind a long sync, its run ends hours after the press: the result still shows an hour from then."""
        pressed = time.time() - 5 * 3600
        with open(os.path.join(self.d, searchname.ASKED), "w") as f:
            json.dump({LINK: [pressed, 0]}, f)
        self.run_now()
        searchname.ended(self.d)  # (soulseek-now.sh, as the run ends)
        os.remove(os.path.join(self.d, searchname.RUNNING))
        os.remove(os.path.join(self.d, ".running"))
        os.replace(os.path.join(self.d, "soulseek.csv"), os.path.join(self.d, "csv.old"))
        now = time.time()
        self.assertEqual(searchname.status(self.d, now)[LINK]["state"], "missing")
        self.assertEqual(searchname.status(self.d, now + searchname.KEEP - 60)[LINK]["state"], "missing")
        self.assertEqual(searchname.status(self.d, now + searchname.KEEP + 60), {})
        # pressed again: shown while it waits however long, then an hour from its own run's end
        searchname.ask(self.d, LINK)
        self.assertEqual(searchname.status(self.d, now + 3 * 3600)[LINK]["state"], "queued")

    def test_a_run_that_stops_early_ends_its_songs_too(self):
        with open(os.path.join(HERE, "soulseek-now.sh")) as f:
            self.assertEqual(f.read().count('searchname.py" ended "$DIR"'), 2)  # as it ends, and in its trap (stopped)
        self.run_now()
        r = subprocess.run([sys.executable, os.path.join(HERE, "searchname.py"), "ended", self.d],
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        pressed, done = searchname._asked(self.d)[LINK]
        self.assertGreaterEqual(done, pressed)


class Page(unittest.TestCase):
    """The ⋯ menu's Search now (POST /api/search-name) and the row reading how it goes (GET), on the real server."""
    def test_search_now_then_its_status(self):
        import app
        from test_startup import Server
        d = tempfile.mkdtemp()
        tsv(d, "to-buy.tsv", [NAME, LINK, "", "185"])
        started = []
        with Server() as s, mock.patch.object(app, "DIR", d), mock.patch.object(app, "soulseek_ready", lambda: True), \
                mock.patch.object(app, "search_again", lambda new=True: started.append(new)), \
                mock.patch.dict(app.EDITION, {"downloads": True}), \
                mock.patch.object(app, "state", lambda: {}):  # (the whole page's state reads the music folders)
            s.go.set()
            self.assertTrue(app._ready.wait(5))
            self.assertEqual(s.post("/api/search-name", {"link": "https://soundcloud.com/x/not-on-the-list",
                                                         "artist": "A", "title": "B"}), 400)
            self.assertEqual(s.post("/api/search-name", {"link": LINK, "artist": "Eric Reprid", "title": ""}), 400)
            self.assertEqual(s.post("/api/search-name", {"link": LINK, "artist": "Eric Reprid", "title": "KPOP"}), 200)
            self.assertEqual(soulseek.load_names(d)[LINK][:2], ("Eric Reprid", "KPOP"))
            self.assertEqual(started, [False])
            st, kind, _, body = s.get("/api/search-name")
            self.assertEqual((st, json.loads(body)), (200, {LINK: {"state": "queued", "name": NAME}}))
            with mock.patch.dict(app.EDITION, {"downloads": False}):  # the edition for sale has no Soulseek
                self.assertEqual(s.post("/api/search-name", {"link": LINK, "artist": "A", "title": "B"}), 400)
            # not signed in to Soulseek yet: the name is kept (no error), searched once you are
            os.remove(os.path.join(d, searchname.QUEUE))
            with mock.patch.object(app, "soulseek_ready", lambda: False):
                self.assertEqual(s.post("/api/search-name", {"link": LINK, "artist": "Eric Reprid", "title": "K-POP"}), 200)
                self.assertEqual(app.search_name({"link": LINK, "artist": "Eric Reprid", "title": "K-POP"}), "")
            self.assertEqual(soulseek.load_names(d)[LINK][:2], ("Eric Reprid", "K-POP"))
            self.assertFalse(os.path.exists(os.path.join(d, searchname.QUEUE)))
            self.assertEqual(started, [False])

    def test_the_page_reads_names_again_only_when_they_change(self):
        import app
        d = tempfile.mkdtemp()
        tsv(d, "to-buy.tsv", [NAME, LINK, "", "185"])
        with mock.patch.object(app, "DIR", d), mock.patch.dict(app._named, v=(None, None)), \
                mock.patch.object(soulseek, "to_get", wraps=soulseek.to_get) as reads:
            first = app._custom()
            self.assertEqual(first, ({}, {LINK: ("Eric Reprid", "KPOP")}))
            once = reads.call_count
            app._custom()
            app._custom()
            self.assertEqual(reads.call_count, once)  # nothing changed: nothing read again
            searchname.save(d, LINK, "Eric Reprid", "K-POP")
            self.assertEqual(app._custom()[1], {LINK: ("Eric Reprid", "K-POP")})
            self.assertGreater(reads.call_count, once)


if __name__ == "__main__":
    unittest.main()
