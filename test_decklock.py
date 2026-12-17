"""The deck runs' lock (.dj.lock) never deadlocks and is never waited on forever (decklock.py). The USB run that hung
for 24 hours (Dec 16-17): health.py held .dj.lock shared for its "same song twice" step and usb_dedupe.merge, inside
it, asked for it exclusive on a second open of the file, so it waited on its own process forever, and every deck
run waiting for the lock queued behind it. Temp folders only; never the real app folder or a USB.

    ~/.local/share/crate-dj/python/bin/python3 -m unittest test_decklock"""
import fcntl, os, shutil, subprocess, sys, tempfile, textwrap, time, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ.setdefault("REKORDBOX_DB", os.path.join(tempfile.gettempdir(), "crate-test-no-such", "master.db"))

try:
    import rekordbox_usb, engine  # noqa: F401  (usb_dedupe.merge's own imports: the analyser's Python)
    import pyrekordbox  # noqa: F401
    HAVE_RB = True
except ImportError:
    HAVE_RB = False

# A health check (its own process): the deck runs' lock held shared for one write step, a deck run's exclusive wait
# queued behind it (the writer process), then the step itself makes a USB song twice one (usb_dedupe.merge), which
# takes the same lock exclusive. Prints what merge said. Uses only what was there before the fix.
HEALTH = textwrap.dedent("""
    import os, sys, time
    sys.path.insert(0, {here!r})
    import health, usb_dedupe
    usb_dedupe.open_now = lambda: "nothing to write in this test"  # (merge stops right after it has the lock)
    dir, usb = sys.argv[1], sys.argv[2]
    with health.held(dir):
        open(os.path.join(dir, "step"), "w").close()
        end = time.time() + 10
        while not os.path.exists(os.path.join(dir, "waiting")) and time.time() < end:
            time.sleep(0.05)
        time.sleep(0.5)  # (the writer is in its flock by now)
        with health.held(dir):  # (a step inside a step: never waits on itself)
            pass
        print(usb_dedupe.merge(dir, usb, [])["why"], flush=True)
""")
# A deck run as it waited before (dj.py: exclusive, blocking): it must get the lock once the check lets go.
WRITER = textwrap.dedent("""
    import fcntl, os, sys
    dir = sys.argv[1]
    with open(os.path.join(dir, ".dj.lock"), "a") as f:
        open(os.path.join(dir, "waiting"), "w").close()
        fcntl.flock(f, fcntl.LOCK_EX)
        print("deck run got the lock", flush=True)
""")


def other(path, mode):
    """Another holder (a second open file: flock counts it apart, as another process): True when it gets mode now."""
    f = open(path, "a")
    try:
        fcntl.flock(f, mode | fcntl.LOCK_NB)
        return True
    except OSError:
        return False
    finally:
        f.close()


class Base(unittest.TestCase):
    def setUp(self):
        import decklock
        self.t = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.t, True)
        self.dir = os.path.join(self.t, "app")
        os.makedirs(self.dir)
        self.lock = os.path.join(self.dir, ".dj.lock")
        open(self.lock, "a").close()
        p = mock.patch.object(decklock, "WAIT", 0.4)  # (a stuck holder gives up in under a second here)
        p.start()
        self.addCleanup(p.stop)

    def stuck(self, mode=fcntl.LOCK_EX):
        """A process stuck holding the lock (it never lets go during the test)."""
        f = open(self.lock, "a")
        fcntl.flock(f, mode)
        self.addCleanup(f.close)
        return f

    def said(self):
        try:
            with open(os.path.join(self.dir, "dj.log")) as f:
                return f.read()
        except OSError:
            return ""


@unittest.skipUnless(HAVE_RB, "needs the analyser's Python (pyrekordbox)")
class TheHang(unittest.TestCase):  # (nothing of the fix used here: it fails, by a timeout, on the code before it)
    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.t, True)
        self.dir = os.path.join(self.t, "app")
        os.makedirs(self.dir)

    def test_the_health_check_never_waits_on_itself_with_a_deck_run_queued(self):
        usb = os.path.join(self.t, "Volumes", "Stick")
        os.makedirs(usb)
        env = dict(os.environ, CRATE_LOCK_WAIT="60")
        check = subprocess.Popen([sys.executable, "-c", HEALTH.format(here=HERE), self.dir, usb], cwd=HERE, env=env,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        end = time.time() + 30
        while not os.path.exists(os.path.join(self.dir, "step")) and check.poll() is None and time.time() < end:
            time.sleep(0.05)
        writer = subprocess.Popen([sys.executable, "-c", WRITER, self.dir], stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True)
        try:
            out, err = check.communicate(timeout=20)
            got, _ = writer.communicate(timeout=20)
        except subprocess.TimeoutExpired:
            self.fail("deadlock: the health check waited on its own hold of .dj.lock, the deck run behind it")
        finally:
            for p in (check, writer):
                if p.poll() is None:
                    p.kill()
                    p.wait()
        self.assertEqual(check.returncode, 0, err)
        self.assertEqual(out.strip(), "nothing to write in this test")  # (merge ran: it had the lock, no give-up)
        self.assertEqual(got.strip(), "deck run got the lock")


class Again(Base):
    def test_shared_inside_shared_and_inside_exclusive_is_the_same_hold(self):
        import decklock
        with decklock.held(self.lock):
            with decklock.held(self.lock):
                self.assertEqual(decklock.holding(self.lock), "sh")
            self.assertFalse(other(self.lock, fcntl.LOCK_EX))  # (the outer hold stays when the inner one ends)
        self.assertEqual(decklock.holding(self.lock), "")
        with decklock.held(self.lock, exclusive=True):
            with decklock.held(self.lock):
                self.assertEqual(decklock.holding(self.lock), "ex")
            self.assertFalse(other(self.lock, fcntl.LOCK_SH))
        self.assertTrue(other(self.lock, fcntl.LOCK_EX))

    def test_exclusive_inside_shared_raises_the_same_file_and_lowers_it_back(self):
        import decklock
        with decklock.held(self.lock):
            with decklock.held(self.lock, exclusive=True, wait=1):
                self.assertEqual(decklock.holding(self.lock), "ex")
                self.assertFalse(other(self.lock, fcntl.LOCK_SH))
            self.assertEqual(decklock.holding(self.lock), "sh")
            self.assertTrue(other(self.lock, fcntl.LOCK_SH))  # (shared again: a backup may read)
            self.assertFalse(other(self.lock, fcntl.LOCK_EX))
        self.assertTrue(other(self.lock, fcntl.LOCK_EX))

    def test_a_raise_that_cant_be_had_gives_up_and_keeps_the_shared_hold(self):
        import decklock
        reader = open(self.lock, "a")  # (a backup reading: shared)
        fcntl.flock(reader, fcntl.LOCK_SH)
        with decklock.held(self.lock):
            with self.assertRaises(decklock.Busy):
                with decklock.held(self.lock, exclusive=True, wait=0.3, what="A test step"):
                    self.fail("ran without the lock")
            reader.close()
            self.assertEqual(decklock.holding(self.lock), "sh")
            self.assertFalse(other(self.lock, fcntl.LOCK_EX))  # (still held shared by this process)
        self.assertIn("A test step couldn't start: another run held the library for 0.3 seconds; it tries again "
                      "next run", self.said())

    def test_the_health_step_inside_its_own_hold_is_never_left_out(self):
        import health
        busy = []
        with health.held(self.dir, busy=busy) as ok:
            with health.held(self.dir, exclusive=True, busy=busy) as inner:
                self.assertTrue(ok and inner)
        self.assertEqual(busy, [])


class NeverForever(Base):
    def test_a_stuck_run_never_hangs_a_deck_run(self):
        import dj
        self.stuck()
        start = time.time()
        with mock.patch.object(dj, "once", lambda *a: self.fail("wrote without the lock")):
            self.assertIs(dj.run(self.dir, self.t, self.t, wait=True), False)
        self.assertLess(time.time() - start, 5)
        self.assertIn("A deck run couldn't start: another run held the library for 0.4 seconds; it tries again next "
                      "run", self.said())
        self.assertTrue(os.path.exists(os.path.join(self.dir, ".dj-again")))  # (the next run does it)

    def test_a_run_going_still_leaves_at_once_without_wait(self):
        import dj
        self.stuck()
        start = time.time()
        self.assertIsNone(dj.run(self.dir, self.t, self.t))
        self.assertLess(time.time() - start, 0.3)
        self.assertEqual(self.said(), "")

    def test_a_health_step_gives_up_once_and_the_check_goes_on(self):
        import health
        self.stuck()
        busy = []
        with health.held(self.dir, busy=busy) as ok:
            self.assertFalse(ok)
        start = time.time()
        with health.held(self.dir, exclusive=True, busy=busy) as ok:  # (no second wait, no second line)
            self.assertFalse(ok)
        self.assertLess(time.time() - start, 0.2)
        self.assertEqual(self.said().count("The health check's fixes couldn't start: another run held the library"),
                         1)

    @unittest.skipUnless(HAVE_RB, "needs the analyser's Python (pyrekordbox)")
    def test_the_usb_merge_gives_up_plainly(self):
        import usb_dedupe
        self.stuck(fcntl.LOCK_SH)  # (a backup reading the libraries)
        usb = os.path.join(self.t, "Stick")
        os.makedirs(usb)
        got = usb_dedupe.merge(self.dir, usb, [])
        self.assertEqual(got["done"], [])
        self.assertIn("another run held the library", got["why"])
        self.assertIn("Making a song twice on the USB one couldn't start", self.said())

    def test_a_backup_gives_up_and_says_why(self):
        import backup
        self.stuck()
        usb = os.path.join(self.t, "Stick")
        os.makedirs(usb)
        fail = []
        self.assertIsNone(backup.run(self.dir, usb, self.t, fail=fail))
        self.assertIn("another run held the library", fail[0])
        self.assertIn("A USB backup couldn't start", self.said())

    def test_cues_back_gives_up_and_says_why(self):
        import dj
        self.stuck()
        self.assertIn("another run held the library", dj.cues_back(self.dir, self.t, self.t))


if __name__ == "__main__":
    unittest.main()
