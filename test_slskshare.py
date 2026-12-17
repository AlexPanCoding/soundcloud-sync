"""Soulseek sharing while The Crate is open, and how Soulseek treats the account (slskshare.py, soulseek.sh).

Without slskd or a Soulseek account: a stand-in slskd (a shell script) and a stand-in of its web API. With
CRATE_SLSKD=<path to slskd> the real slskd is also run against a pretend Soulseek server on this Mac (no account,
no password, nothing sent to Soulseek)."""
import hashlib, json, os, re, shutil, socket, struct, subprocess, sys, tempfile, threading, time, unittest
from unittest import mock

import dj, slskshare

HERE = os.path.dirname(os.path.abspath(__file__))

# What sockseek writes when people turn a download away (names made up).
RUN_LOG = r"""[soulseek] Logging in as someone..
[info] [jobs] [1] SongJob: searching: Artist - Song
[warn] [jobs] [1] SongJob: download attempt failed: Artist - Song: peerA\..\Music\Artist - Song.mp3
    TransferRejectedException: Transfer rejected: File not shared.
 ---> Soulseek.TransferRejectedException: Transfer rejected: File not shared.
[warn] [jobs] [1] SongJob: download attempt failed: Artist - Song: peerB\..\Music\Artist - Song.flac
    TransferRejectedException: Transfer rejected: Banned (share something first)
[warn] [jobs] [1] SongJob: download attempt failed: Artist - Song: peerC\..\Music\Artist - Song.mp3
    TransferRejectedException: Transfer rejected: File not shared.
[warn] [jobs] [1] SongJob: download attempt failed: Artist - Song: peerD\..\Music\Artist - Song.mp3
    TransferRejectedException: File read error.
[info] [jobs] [1] SongJob: succeeded: Artist - Song
"""
TIMED_OUT = ("[error] [soulseek] Initial Soulseek login failed. Reconnection will be attempted automatically in the "
             "background: Soulseek.ConnectionException: Soulseek login failed: The wait timed out after 5000 "
             "milliseconds\n")


class Account(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)

    def test_people_who_turned_you_away_are_counted_once_each(self):
        run = slskshare.read_run(RUN_LOG)
        self.assertEqual(run["turnedAway"], 3)  # peerA, peerB, peerC; a file read error isn't about sharing
        self.assertEqual(run["refused"], {"File not shared.": 2, "Banned (share something first)": 1,
                                          "File read error.": 1})
        self.assertEqual(run["login"], "ok")

    def test_sign_in_answers(self):
        self.assertEqual(slskshare.read_run("Logging in as x..\nThe server rejected login attempt: INVALIDPASS")
                         ["login"], "refused")
        self.assertEqual(slskshare.read_run("Logging in as x..\n" + TIMED_OUT)["login"], "noanswer")
        self.assertEqual(slskshare.read_run("Logging in as x..\nFailed to connect to 1.2.3.4:2271: Connection "
                                            "refused")["login"], "down")
        self.assertEqual(slskshare.read_run("Kicked from server.")["login"], "kicked")
        # A first sign-in that timed out, then got in on sockseek's own retry, is fine.
        self.assertEqual(slskshare.read_run(TIMED_OUT + RUN_LOG)["login"], "ok")

    def test_the_page_says_blocked_only_after_two_unanswered_sign_ins(self):
        slskshare.note(self.dir, {"login": "noanswer"})
        self.assertEqual(slskshare.account(self.dir)["signin"], "")
        slskshare.note(self.dir, {"login": "noanswer"}, "share")
        self.assertEqual(slskshare.account(self.dir)["signin"], "blocked")
        slskshare.note(self.dir, {"login": "ok"}, "signin")
        self.assertEqual(slskshare.account(self.dir)["signin"], "")
        slskshare.note(self.dir, {"login": "refused"}, "share")
        self.assertEqual(slskshare.account(self.dir)["signin"], "refused")

    def test_turned_away_shows_from_three_people_in_the_last_search(self):
        slskshare.note(self.dir, {"turnedAway": 2, "login": "ok"})
        self.assertEqual(slskshare.account(self.dir)["turnedAway"], 0)
        slskshare.note(self.dir, {"turnedAway": 14, "login": "ok"})
        slskshare.note(self.dir, {"login": "ok"}, "share")  # sharing's own notes don't hide it
        self.assertEqual(slskshare.account(self.dir)["turnedAway"], 14)

    def test_only_the_last_runs_are_kept(self):
        for i in range(slskshare.RUNS + 5):
            slskshare.note(self.dir, {"login": "ok", "n": i})
        with open(os.path.join(self.dir, slskshare.ACCOUNT)) as f:
            runs = json.load(f)["runs"]
        self.assertEqual(len(runs), slskshare.RUNS)
        self.assertEqual(runs[-1]["n"], slskshare.RUNS + 4)

    def test_record_after_a_run(self):
        with open(os.path.join(self.dir, "soulseek-run.log"), "w") as f:
            f.write(RUN_LOG)
        r = subprocess.run([sys.executable, os.path.join(HERE, "slskshare.py"), "record", self.dir,
                            "soulseek-run.log", "not-there.log"], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("3 people turned your downloads away", r.stdout)
        self.assertNotIn("PROBLEM", r.stdout)
        self.assertEqual(slskshare.account(self.dir)["turnedAway"], 3)


class Settings(unittest.TestCase):
    def test_only_the_music_folder_and_only_songs(self):
        c = slskshare.config("/Users/x/Music/Crate", "/Users/x/crate/.slskd")
        self.assertEqual(c["shares"]["directories"], ["/Users/x/Music/Crate"])
        self.assertEqual(c["transfers"]["upload"]["slots"], 2)
        self.assertTrue(c["transfers"]["upload"]["speed_limit"] > 0)
        self.assertFalse(c["remote_configuration"])
        self.assertFalse(c["remote_file_management"])
        left_out = lambda p: any(re.search(f, p) for f in c["shares"]["filters"])
        for p in ("/m/a.mp3", "/m/Sub/b.FLAC", "/m/c.wav", "/m/d.aiff", "/m/e.m4a", "/m/Sub/Deeper/f.aif"):
            self.assertFalse(left_out(p), p)
        for p in ("/m/.sockseek-staging/x.mp3", "/m/.index.sldl", "/m/To Buy.txt", "/m/cover.jpg",
                  "/m/d.mp3.incomplete", "/m/Icon\r", "/m/Sub/.hidden"):
            self.assertTrue(left_out(p), p)

    def test_sharing_is_on_unless_turned_off(self):
        self.assertIs(dj.DEFAULTS["share"], True)
        self.assertIs(dj.DEFAULTS["shareSeen"], False)

    def test_soulseek_sh_stays_under_the_search_limit_and_pauses_sharing(self):
        with open(os.path.join(HERE, "soulseek.sh")) as f:
            sh = f.read()
        self.assertIn("--searches-per-time 34", sh)
        self.assertIn('--searches-renew-time "$WINDOW"', sh)
        self.assertIn("WINDOW=${SLSK_WINDOW:-220}", sh)
        self.assertIn("--concurrent-searches 2", sh)
        self.assertIn('echo $$ >"$DIR/.soulseek-busy"', sh)
        self.assertIn("slskshare.py\" record", sh)


class Sharing(unittest.TestCase):
    """The Sharer with a stand-in slskd (a script that says a line and waits) and a stand-in web API."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.music = os.path.join(self.dir, "Music")
        os.makedirs(self.music)
        self.bin = os.path.join(self.dir, "bin", "slskd")
        self.stub()
        self.creds = ("someone", "pw-for-test")
        for p in (mock.patch.object(slskshare, "keychain", lambda: self.creds),
                  mock.patch.object(slskshare.Sharer, "api", lambda s, path: self.answer(path))):
            p.start()
            self.addCleanup(p.stop)
        self.logged_in, self.want = False, True
        self.sh = slskshare.Sharer(self.dir, self.music, lambda: self.want, binary=self.bin, tick=0.1)
        self.addCleanup(self.sh.stop)

    def stub(self, say="", exits=False):
        os.makedirs(os.path.dirname(self.bin), exist_ok=True)
        with open(self.bin, "w") as f:
            f.write("#!/bin/sh\n" + (f"echo '{say}'\n" if say else "") + ("exit 1\n" if exits else "exec sleep 300\n"))
        os.chmod(self.bin, 0o755)

    def answer(self, path):
        if path == "server":
            return {"isLoggedIn": self.logged_in}
        if path == "shares":
            return {"local": [{"id": "x", "directories": 4, "files": 120}]}
        return None

    def settle(self):
        time.sleep(0.3)  # the stand-in says its line
        self.sh.step()

    def go(self):
        """Lets the next start happen now (the wait between starts is the backoff, tested on its own)."""
        self.sh.not_before = 0

    def test_starts_shares_and_stops(self):
        self.sh.step()
        self.assertTrue(self.sh.running())
        pid = self.sh.proc.pid
        with open(os.path.join(self.dir, slskshare.PIDF)) as f:
            self.assertEqual(int(f.read()), pid)
        with open(os.path.join(self.dir, slskshare.HOME, "slskd.yml")) as f:
            conf = json.load(f)
        self.assertEqual(conf["shares"]["directories"], [os.path.realpath(self.music)])
        self.assertNotIn("pw-for-test", json.dumps(conf))  # the password goes in slskd's environment only
        self.assertEqual(os.stat(os.path.join(self.dir, slskshare.HOME)).st_mode & 0o777, 0o700)
        self.logged_in = True
        self.sh.step()
        self.assertEqual(self.sh.state["state"], "sharing")
        self.assertEqual(self.sh.state["files"], 120)
        self.assertEqual(slskshare.counts(self.dir), "120 4")
        self.want = False
        self.sh.step()
        self.assertFalse(slskshare._alive(pid))
        self.assertFalse(os.path.exists(os.path.join(self.dir, slskshare.PIDF)))
        self.assertEqual(slskshare.status(self.dir, False)["state"], "off")
        self.assertEqual(slskshare.counts(self.dir), "120 4")  # still told to the server while paused

    def test_pauses_while_soulseek_searches_then_carries_on(self):
        self.sh.step()
        self.assertTrue(self.sh.running())
        with open(os.path.join(self.dir, slskshare.BUSY), "w") as f:
            f.write(str(os.getpid()))
        self.sh.step()
        self.assertFalse(self.sh.running())
        self.assertEqual(self.sh.state["state"], "paused")
        self.go()
        self.sh.step()
        self.assertFalse(self.sh.running())  # not while it searches
        os.remove(os.path.join(self.dir, slskshare.BUSY))
        self.go()
        self.sh.step()
        self.assertTrue(self.sh.running())

    def test_a_note_left_by_a_search_that_died_is_cleared(self):
        p = subprocess.Popen(["true"])
        p.wait()
        with open(os.path.join(self.dir, slskshare.BUSY), "w") as f:
            f.write(str(p.pid))
        self.assertEqual(slskshare.busy(self.dir), 0)
        self.assertFalse(os.path.exists(os.path.join(self.dir, slskshare.BUSY)))

    def test_app_sign_in_check_holds_sharing(self):
        self.sh.step()
        self.sh.hold()
        self.assertFalse(self.sh.running())
        self.go()
        self.sh.step()
        self.assertFalse(self.sh.running())
        self.sh.release(changed=True)
        self.sh.not_before = 0
        self.sh.step()
        self.assertTrue(self.sh.running())

    def test_never_a_tight_loop(self):
        self.stub(exits=True)  # a slskd that ends at once, every time
        starts = []
        real = self.sh.start
        with mock.patch.object(self.sh, "start", lambda: starts.append(1) or real()):
            for _ in range(50):
                self.sh.step()
                time.sleep(0.01)
        self.assertEqual(len(starts), 1)
        self.assertEqual(self.sh.state["state"], "waiting")
        self.assertGreaterEqual(self.sh.not_before - time.time(), slskshare.GAP - 5)
        waits = []
        for _ in range(4):  # each failure waits longer, never past an hour
            self.go()
            self.sh.step()
            time.sleep(0.2)
            self.sh.step()
            waits.append(self.sh.not_before - time.time())
        self.assertEqual(waits, sorted(waits))
        self.assertLessEqual(max(waits), 3600)

    def test_a_turned_down_sign_in_is_not_tried_again_until_it_changes(self):
        self.stub("Failed to reconnect: The server rejected login attempt: INVALIDPASS")
        self.sh.step()
        self.settle()
        self.assertEqual(self.sh.state["state"], "refused")
        self.assertEqual(slskshare.account(self.dir)["signin"], "refused")
        self.stub()
        for _ in range(3):
            self.go()
            self.sh.step()
        self.assertFalse(self.sh.running())
        self.assertEqual(self.sh.state["state"], "refused")
        self.creds = ("someone", "a-new-one")
        self.go()
        self.sh.step()
        self.assertTrue(self.sh.running())

    def test_another_program_signing_in_waits_half_an_hour(self):
        self.stub("Disconnected from the Soulseek server: Kicked from server.")
        self.sh.step()
        self.settle()
        self.assertEqual(self.sh.state["state"], "kicked")
        self.assertGreaterEqual(self.sh.not_before - time.time(), slskshare.KICKED - 5)
        self.sh.step()
        self.assertFalse(self.sh.running())

    def test_no_answer_to_the_sign_in_backs_off_and_twice_says_blocked(self):
        with mock.patch.object(slskshare, "NO_ANSWER", 0):
            for _ in range(2):
                self.go()
                self.sh.step()
                self.assertTrue(self.sh.running())
                time.sleep(0.05)
                self.sh.step()  # signed out: noted
                time.sleep(0.05)
                self.sh.step()  # still signed out past NO_ANSWER: stopped
                self.assertEqual(self.sh.state["state"], "waiting")
                self.assertGreater(self.sh.not_before - time.time(), 60)
        self.assertEqual(slskshare.account(self.dir)["signin"], "blocked")

    def test_never_a_usb_or_without_a_sign_in(self):
        with mock.patch.object(os.path, "realpath", lambda p: "/Volumes/USB/Music" if p == self.music else p):
            self.sh.step()
        self.assertFalse(self.sh.running())
        self.creds = ("", "")
        self.go()
        self.sh.step()
        self.assertFalse(self.sh.running())
        self.assertEqual(self.sh.state["state"], "off")

    def test_missing_slskd_is_installed_once_an_hour(self):
        os.remove(self.bin)
        calls = []
        self.sh.install = lambda: calls.append(1)
        for _ in range(3):
            self.go()
            self.sh.step()
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.sh.state["state"], "missing")

    def test_slskd_ends_when_the_crate_is_killed(self):
        code = (f"import sys, os; sys.path.insert(0, {HERE!r}); import slskshare\n"
                f"slskshare.keychain = lambda: ('someone', 'pw')\n"
                f"s = slskshare.Sharer({self.dir!r}, {self.music!r}, lambda: True, binary={self.bin!r})\n"
                f"s.step(); print(s.proc.pid, s.watcher.pid, flush=True); os._exit(0)\n")
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=30)
        pid, watcher = map(int, out.stdout.split())
        for _ in range(50):  # the watcher looks every 2 seconds
            if not slskshare._alive(pid):
                break
            time.sleep(0.2)
        alive = slskshare._alive(pid)
        for p in (pid, watcher):
            try:
                os.kill(p, 9)
            except OSError:
                pass
        self.assertFalse(alive)


# ---------------------------------------------------------------------------------------------------------------
# The real slskd, against a pretend Soulseek server on this Mac (CRATE_SLSKD=<path>).

def _s(b):
    b = b.encode() if isinstance(b, str) else b
    return struct.pack("<I", len(b)) + b


class FakeServer:
    """Answers the sign-in as told: ok | INVALIDPASS | kick (ok, then "another client signed in")."""

    def __init__(self, mode):
        self.mode, self.logins, self.shared = mode, 0, None
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(5)
        self.port = self.sock.getsockname()[1]
        self.conns = []
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            self.conns.append(c)
            threading.Thread(target=self._serve, args=(c,), daemon=True).start()

    def _send(self, c, code, body=b""):
        try:
            c.sendall(struct.pack("<II", 4 + len(body), code) + body)
        except OSError:
            pass

    def _serve(self, c):
        buf = b""
        while True:
            try:
                d = c.recv(65536)
            except OSError:
                return
            if not d:
                return
            buf += d
            while len(buf) >= 8:
                n = struct.unpack("<I", buf[:4])[0]
                if len(buf) < 4 + n:
                    break
                code, body, buf = struct.unpack("<I", buf[4:8])[0], buf[8:4 + n], buf[4 + n:]
                if code == 35:  # SharedFoldersFiles
                    self.shared = struct.unpack("<II", body[:8])
                if code == 1:
                    self.logins += 1
                    if self.mode == "INVALIDPASS":
                        self._send(c, 1, b"\x00" + _s("INVALIDPASS"))
                    else:
                        self._send(c, 1, b"\x01" + _s("Welcome") + struct.pack("<I", 0x7f000001) +
                                   _s(hashlib.md5(b"x").hexdigest()) + b"\x00")
                        if self.mode == "kick":
                            threading.Timer(3, lambda: self._send(c, 41)).start()

    def close(self):
        self.sock.close()
        for c in self.conns:
            try:
                c.close()
            except OSError:
                pass


@unittest.skipUnless(os.environ.get("CRATE_SLSKD"), "set CRATE_SLSKD=<path to slskd> to run the real slskd")
class RealSlskd(unittest.TestCase):
    def run_mode(self, mode, until):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        music = os.path.join(d, "Music")
        os.makedirs(os.path.join(music, "Sub"))
        os.makedirs(os.path.join(music, ".sockseek-staging"))
        for f in ("a.mp3", "b.flac", "To Buy.txt", ".index.sldl", "Sub/c.wav", ".sockseek-staging/x.mp3"):
            with open(os.path.join(music, f), "w") as fh:
                fh.write("x")
        srv = FakeServer(mode)
        self.addCleanup(srv.close)
        sh = slskshare.Sharer(d, music, lambda: True, binary=os.environ["CRATE_SLSKD"],
                              server=("127.0.0.1", srv.port))
        self.addCleanup(sh.stop)
        with mock.patch.object(slskshare, "keychain", lambda: ("crate-test", "not-a-password")):
            for _ in range(60):
                sh.step()
                if sh.state.get("state") in until:
                    break
                time.sleep(1)
        return sh, srv, d

    def test_shares_the_songs_only(self):
        sh, srv, d = self.run_mode("ok", ("sharing",))
        self.assertEqual(sh.state["state"], "sharing")
        self.assertEqual(sh.state["files"], 3)
        self.assertEqual(srv.shared[1], 3)  # what the server was told
        share = sh.api("shares")["local"][0]["id"]
        names = sorted(f["filename"].replace("\\", "/").split("/")[-1]
                       for x in sh.api(f"shares/{share}/contents") for f in x.get("files", []))
        self.assertEqual(names, ["a.mp3", "b.flac", "c.wav"])
        pid = sh.proc.pid
        sh.stop()
        self.assertFalse(slskshare._alive(pid))

    def test_turned_down(self):
        sh, srv, d = self.run_mode("INVALIDPASS", ("refused",))
        self.assertEqual(sh.state["state"], "refused")
        self.assertEqual(slskshare.account(d)["signin"], "refused")

    def test_kicked(self):
        sh, srv, d = self.run_mode("kick", ("kicked",))
        self.assertEqual(sh.state["state"], "kicked")


if __name__ == "__main__":
    unittest.main()
