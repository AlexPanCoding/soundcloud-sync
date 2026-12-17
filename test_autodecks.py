"""Update decks by itself (autodecks.py) and your main USB and the others (usbroles.py): a burst of changes is one
run a minute later; without your main USB they wait for its next plug-in; rekordbox open finishes later; a failure
is one line with Try again; a USB is known by the stick itself, so a different one with your main one's name, or any
USB you haven't chosen, is never written by any writer. All in temp folders (VOLUMES, CRATE_UUIDS), never /Volumes."""
import json, os, subprocess, sys, tempfile, threading, time, unittest
from unittest import mock

import autodecks, backup, engine, serato, usb_tidy, usbroles, rekordbox_usb
import test_backup

HERE = os.path.dirname(os.path.abspath(__file__))


class Folders(unittest.TestCase):
    """An app folder and a volumes folder; sticks are folders in it, each with the id CRATE_UUIDS gives it."""

    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.dir, self.vol = os.path.join(self.t.name, "app"), os.path.join(self.t.name, "Volumes")
        os.makedirs(self.dir)
        os.makedirs(self.vol)
        self.ids = {}
        self.env = mock.patch.dict(os.environ, {"VOLUMES": self.vol, "CRATE_UUIDS": "{}"})
        self.env.start()
        os.environ.pop("CRATE_USB", None)
        os.environ.pop("CRATE_USB_KEEP", None)

    def tearDown(self):
        self.env.stop()
        self.t.cleanup()

    def plug(self, name, uid):
        p = os.path.join(self.vol, name)
        os.makedirs(p, exist_ok=True)
        self.ids[os.path.realpath(p)] = uid
        os.environ["CRATE_UUIDS"] = json.dumps(self.ids)
        return p

    def unplug(self, name):
        p = os.path.join(self.vol, name)
        self.ids.pop(os.path.realpath(p), None)
        os.environ["CRATE_UUIDS"] = json.dumps(self.ids)
        os.rename(p, p + ".gone")
        os.rename(p + ".gone", os.path.join(self.t.name, name + "-" + str(time.time())))

    def choose(self, name):
        with open(os.path.join(self.dir, "usb.txt"), "w") as f:
            f.write(name + "\n")

    def log(self):
        try:
            with open(os.path.join(self.dir, "dj.log")) as f:
                return f.read()
        except OSError:
            return ""


class Debounce(Folders):
    def test_a_burst_of_changes_is_one_run_a_minute_after_the_last(self):
        import app
        started = []
        with mock.patch.object(app, "DIR", self.dir), mock.patch.object(app, "_dj", {"timer": None}), \
                mock.patch.object(app.subprocess, "Popen", lambda *a, **k: started.append(a)):
            app.dj_change("cue")
            first = app._dj["timer"]
            app.dj_change("grid")
            app.dj_change("genre", 15)
            last = app._dj["timer"]
            self.assertTrue(first.finished.is_set())  # (the earlier wait was called off)
            self.assertFalse(last.finished.is_set())
            self.assertEqual(last.interval, autodecks.QUIET)
            last.cancel()
        self.assertEqual(started, [])
        rec = autodecks.load(self.dir)
        self.assertEqual(rec["n"], 3)
        self.assertEqual(rec["kinds"], {"cue": 1, "grid": 1, "genre": 1})

    def test_due_only_after_a_quiet_minute(self):
        autodecks.mark(self.dir, "cue", now=1000)
        self.assertFalse(autodecks.due(self.dir, now=1030))
        self.assertTrue(autodecks.due(self.dir, now=1061))

    def test_every_change_the_decks_carry_is_noted(self):
        with open(os.path.join(HERE, "app.py"), encoding="utf-8") as f:
            src = f.read()
        for kind in ("cue", "grid", "smart", "genre", "playlist"):
            self.assertIn(f'dj_change("{kind}"', src, kind)


class Pending(Folders):
    def test_waits_for_your_main_usb_then_goes_on_at_plug_in(self):
        autodecks.mark(self.dir, "cue")
        autodecks.mark(self.dir, "genre")
        autodecks.finish(self.dir, 2, 0, "", main_in=False, rb_open=False)
        self.assertEqual(autodecks.load(self.dir)["n"], 2)
        self.assertEqual(autodecks.status(self.dir, False, "Lexar")["say"],
                         "2 changes go on “Lexar” next time you plug it in")
        autodecks.done(self.dir)  # usb.sh at the next plug-in, after its backup and check
        self.assertEqual(autodecks.load(self.dir)["n"], 0)
        self.assertEqual(autodecks.status(self.dir, True, "Lexar")["say"], "Decks up to date")

    def test_a_change_made_during_a_run_waits_for_the_next(self):
        for _ in range(3):
            autodecks.mark(self.dir, "cue")
        autodecks.finish(self.dir, 2, 0, "", main_in=True, rb_open=False)
        self.assertEqual(autodecks.load(self.dir)["n"], 1)

    def test_usb_sh_says_done_after_the_deck_update(self):
        with open(os.path.join(HERE, "usb.sh"), encoding="utf-8") as f:
            sh = f.read()
        self.assertIn('autodecks.py" done', sh)
        self.assertLess(sh.index("backup.py"), sh.index('autodecks.py" done'))
        self.assertLess(sh.index('dj.py"'), sh.index('autodecks.py" done'))

    def test_waiting_changes_run_when_the_crate_starts_with_main_in(self):
        with open(os.path.join(HERE, "app.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertIn('if autodecks.load(DIR).get("n") and usbroles.main_in(DIR):', src)


class RekordboxOpen(Folders):
    def test_rest_goes_on_and_rekordbox_catches_up_on_close(self):
        autodecks.mark(self.dir, "cue")
        autodecks.finish(self.dir, 1, 0, "rekordbox: waits until rekordbox is closed", main_in=True, rb_open=True)
        self.assertEqual(autodecks.status(self.dir, True, "Lexar")["say"],
                         "Decks up to date. rekordbox catches up when you close it")
        autodecks.finish(self.dir, 0, 0, "", main_in=True, rb_open=False)  # (the run when it closes)
        self.assertEqual(autodecks.status(self.dir, True, "Lexar")["say"], "Decks up to date")

    def test_the_update_runs_again_when_rekordbox_closes(self):
        import app, inspect
        self.assertIn("dj_run(", inspect.getsource(app.rekordbox_closes))


class Failure(Folders):
    def test_one_line_then_cleared_by_the_next_good_run(self):
        autodecks.mark(self.dir, "cue")
        autodecks.finish(self.dir, 1, 0, "2026-12-17 10:00:00  ENGINE PROBLEM: on Lexar: the library is locked\n",
                         main_in=True, rb_open=False)
        st = autodecks.status(self.dir, True, "Lexar")
        self.assertEqual(st["fail"], "Couldn't update your decks: the library is locked.")
        autodecks.finish(self.dir, 1, 0, "", main_in=True, rb_open=False)
        self.assertEqual(autodecks.status(self.dir, True, "Lexar")["fail"], "")

    def test_busy_is_not_a_failure(self):
        autodecks.finish(self.dir, 0, 75, "", main_in=True, rb_open=False)
        self.assertEqual(autodecks.status(self.dir, True)["fail"], "")

    def test_the_page_shows_it_with_try_again(self):
        with open(os.path.join(HERE, "dj.html"), encoding="utf-8") as f:
            page = f.read()
        self.assertIn("el('span', { textContent: K.fail }),\n      el('button', { textContent: 'Try again'", page)
        self.assertIn('<button class="go" id="run">Update now</button><small id="decksSay">', page)


class Roles(Folders):
    def test_migration_your_chosen_usb_becomes_main_by_its_id(self):
        self.choose("Lexar")
        self.assertTrue(usbroles.allowed(self.dir, os.path.join(self.vol, "Lexar")))  # (not plugged in yet: by name)
        self.assertFalse(os.path.exists(os.path.join(self.dir, usbroles.FILE)))
        p = self.plug("Lexar", "AAAA-1111")
        rec = usbroles.migrate(self.dir)
        self.assertEqual(rec["sticks"]["AAAA-1111"]["role"], "main")
        self.assertTrue(usbroles.allowed(self.dir, p))
        self.assertEqual(usbroles.main_in(self.dir), p)

    def test_two_usbs_with_the_same_name_only_main_is_written(self):
        self.choose("Lexar")
        main = self.plug("Lexar", "AAAA-1111")
        usbroles.migrate(self.dir)
        self.unplug("Lexar")
        other = self.plug("Lexar", "BBBB-2222")  # a different stick, the same name
        self.assertFalse(usbroles.allowed(self.dir, other))
        self.assertEqual(usbroles.main_in(self.dir), "")
        self.assertFalse(usbroles.guard(self.dir, other, "The copy"))
        self.assertIn('USB GUARD: The copy left "Lexar" alone', self.log())
        page = usbroles.page(self.dir)
        x = page["new"][0]
        self.assertTrue(x["other"])
        self.assertEqual(usbroles.new_line(x, page["main"]), 'This is a different USB from your main "Lexar".')
        self.assertEqual(main, other)  # (the same path: only the id tells them apart)

    def test_main_plugged_in_under_another_name_is_still_main(self):
        self.choose("Lexar")
        self.plug("Lexar", "AAAA-1111")
        usbroles.migrate(self.dir)
        self.unplug("Lexar")
        self.plug("Lexar", "BBBB-2222")
        p = self.plug("Lexar 1", "AAAA-1111")
        self.assertEqual(usbroles.main_name(self.dir), "Lexar 1")
        with open(os.path.join(self.dir, "usb.txt")) as f:
            self.assertEqual(f.read().strip(), "Lexar 1")
        self.assertTrue(usbroles.allowed(self.dir, p))

    def test_an_unknown_usb_is_never_written(self):
        self.choose("Lexar")
        self.plug("Lexar", "AAAA-1111")
        usbroles.migrate(self.dir)
        p = self.plug("Friend", "CCCC-3333")
        self.assertFalse(usbroles.allowed(self.dir, p))
        r = subprocess.run([sys.executable, os.path.join(HERE, "usbroles.py"), "ok", self.dir, p, "The copy"])
        self.assertEqual(r.returncode, 3)
        x = usbroles.page(self.dir)["new"][0]
        self.assertEqual(usbroles.new_line(x, "Lexar"), 'New USB "Friend" plugged in.')

    def test_keep_up_to_date_and_ignore(self):
        self.choose("Lexar")
        self.plug("Lexar", "AAAA-1111")
        usbroles.migrate(self.dir)
        b = self.plug("Spare", "BBBB-2222")
        c = self.plug("Friend", "CCCC-3333")
        usbroles.set_role(self.dir, b, "keep")
        usbroles.set_role(self.dir, c, "off")
        self.assertTrue(usbroles.allowed(self.dir, b))
        self.assertFalse(usbroles.allowed(self.dir, c))
        self.assertEqual(usbroles.kept(self.dir), [("Spare", b)])
        self.assertEqual(usbroles.page(self.dir)["new"], [])
        self.assertFalse(usbroles.set_by_id(self.dir, "AAAA-1111", None))  # (Main is changed, never just forgotten)
        self.assertTrue(usbroles.set_by_id(self.dir, "CCCC-3333", None))

    def test_use_as_main_leaves_the_old_main_alone(self):
        self.choose("Lexar")
        a = self.plug("Lexar", "AAAA-1111")
        usbroles.migrate(self.dir)
        b = self.plug("New", "BBBB-2222")
        usbroles.set_role(self.dir, b, "main")
        self.assertEqual(usbroles.main_name(self.dir), "New")
        self.assertFalse(usbroles.allowed(self.dir, a))

    def test_badges_and_size_when_two_share_a_name(self):
        self.choose("Lexar")
        self.plug("Lexar", "AAAA-1111")
        usbroles.migrate(self.dir)
        b = self.plug("Lexar 1", "BBBB-2222")
        usbroles.set_role(self.dir, b, "keep")
        usbroles.touch(self.dir, os.path.join(self.vol, "Lexar"))
        sizes = {"Lexar": 125e9, "Lexar 1": 62e9}
        with mock.patch.object(usbroles, "size", lambda p: int(sizes.get(os.path.basename(p), 0))):
            got = {x["id"]: x for x in usbroles.page(self.dir)["sticks"]}
        self.assertEqual(got["AAAA-1111"]["label"], "Lexar · 128 GB · Main")
        self.assertEqual(got["BBBB-2222"]["label"], "Lexar · 64 GB · Backup")
        self.assertEqual(got["AAAA-1111"]["seen"], "last used today")

    def test_badge_without_a_clash_is_just_the_role(self):
        self.choose("Lexar")
        self.plug("Lexar", "AAAA-1111")
        usbroles.migrate(self.dir)
        x = usbroles.page(self.dir)["sticks"][0]
        self.assertEqual((x["label"], x["badge"], x["seen"]), ("Lexar · Main", "Main", ""))

    def test_the_page_names_them_with_badges(self):
        with open(os.path.join(HERE, "dj.html"), encoding="utf-8") as f:
            page = f.read()
        for s in ("btn('Use as main'", "btn('Also keep up to date'", "btn('Ignore'", "'Your USBs'", "x.label"):
            self.assertIn(s, page)
        with open(os.path.join(HERE, "index.html"), encoding="utf-8") as f:
            self.assertIn("s.usbLabel", f.read())


class Writers(Folders):
    """Every writer leaves a USB alone that isn't Main or kept: nothing on it changes."""

    def setUp(self):
        super().setUp()
        self.choose("Lexar")
        self.plug("Lexar", "AAAA-1111")
        usbroles.migrate(self.dir)
        self.friend = self.plug("Lexar 1", "CCCC-3333")
        db = engine.db_path(self.friend)
        os.makedirs(os.path.dirname(db))
        with open(db, "wb") as f:
            f.write(b"x")
        self.before = self.files()

    def files(self):
        out = {}
        for r, _, fs in os.walk(self.friend):
            for n in fs:
                p = os.path.join(r, n)
                with open(p, "rb") as f:
                    out[os.path.relpath(p, self.friend)] = f.read()
        return out

    def tearDown(self):
        self.assertEqual(self.files(), self.before)
        self.assertIn("USB GUARD", self.log())
        super().tearDown()

    def test_engine(self):
        self.assertEqual(engine.write(self.friend, [], {}, os.path.join(self.dir, "dj-backups")), "")

    def test_serato(self):
        self.assertEqual(serato.write(self.friend, [], {}, self.dir), "")

    def test_tidy(self):
        self.assertEqual(usb_tidy.tidy(self.dir, self.dir, self.friend), (0, 0, 0, 0, 0))

    def test_rekordbox_export(self):
        self.assertEqual(rekordbox_usb.write({"usb": self.friend, "dir": self.dir, "src": self.dir, "songs": []}), "")

    def test_the_copy_in_usb_sh(self):
        with open(os.path.join(HERE, "usb.sh"), encoding="utf-8") as f:
            sh = f.read()
        self.assertLess(sh.index('usbroles.py" ok'), sh.index("rsync"))
        usbroles.guard(self.dir, self.friend, "The copy")

    def test_cues(self):
        with open(os.path.join(HERE, "cues.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertIn('not usbroles.guard(job["dir"], job["usb"], "The cues")', src)
        usbroles.guard(self.dir, self.friend, "The cues")

    def test_deck_update(self):
        with open(os.path.join(HERE, "dj.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertIn('if stick and not usbroles.guard(dir, stick, "The deck update", volumes):', src)
        usbroles.guard(self.dir, self.friend, "The deck update")


class RestoreGuard(unittest.TestCase):
    setUp, tearDown, put, read = (test_backup.Restore.setUp, test_backup.Restore.tearDown, test_backup.Restore.put,
                                  test_backup.Restore.read)

    def test_a_backup_goes_only_onto_a_usb_you_chose(self):
        backup.save(self.dir, place="mac")
        got = backup.run(self.dir, self.usb, self.src)
        usbroles.set_role(self.dir, self.usb, "main")
        before = sorted(os.listdir(self.new))
        said = backup.restore(self.dir, self.new, self.src, "Lexar", got["id"])
        self.assertIn("isn't your main USB", said)
        self.assertEqual(sorted(os.listdir(self.new)), before)
        usbroles.set_role(self.dir, self.new, "main")  # (the page: a new stick a backup goes onto becomes Main)
        self.assertNotIn("PROBLEM", backup.restore(self.dir, self.new, self.src, "Lexar", got["id"]))


if __name__ == "__main__":
    unittest.main()
