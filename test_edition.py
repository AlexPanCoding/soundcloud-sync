"""Checks for the Mac app for sale's switch (edition.py, edition.json): no SoundCloud or Soulseek downloads, updates
through the app. Standard library only:

    python3 -m unittest test_edition

The scripts run from a copy in a temp folder, with a temp home and stand-ins for every outside program (yt-dlp,
sockseek, curl, python3, launchctl...) that only note they were called. Nothing of yours is touched."""
import json, os, shutil, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import edition  # noqa: E402

TOOLS = ("yt-dlp", "sockseek", "curl", "python3", "launchctl", "osascript", "open", "uv", "brew", "afinfo",
         "freshclam", "clamscan", "clamdscan", "tailscale", "diskutil", "say")


class Load(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.d)

    def put(self, text):
        with open(os.path.join(self.d, "edition.json"), "w") as f:
            f.write(text)

    def test_a_git_install_downloads_as_ever(self):
        self.assertEqual(edition.load(self.d), {"app": False, "downloads": True})

    def test_the_app_for_sale(self):
        self.put('{"app": true, "downloads": false}')
        self.assertEqual(edition.load(self.d), {"app": True, "downloads": False})

    def test_a_personal_app_build(self):
        self.put('{"app": true, "downloads": true}')
        self.assertEqual(edition.load(self.d), {"app": True, "downloads": True})

    def test_anything_unclear_means_no_downloads(self):
        for text in ("", "{", "[]", '{"downloads": "yes"}', '{"downloads": 1}', "{}"):
            self.put(text)
            self.assertFalse(edition.load(self.d)["downloads"], text)
            self.assertTrue(edition.load(self.d)["app"], text)

    def test_the_command_line_says_the_same(self):
        self.put('{"app": true, "downloads": false}')
        run = lambda what: subprocess.run([sys.executable, os.path.join(HERE, "edition.py"), what, self.d]).returncode
        self.assertEqual((run("downloads"), run("app")), (1, 0))


class Scripts(unittest.TestCase):
    """The scripts themselves, in a temp copy, with edition.json saying no downloads."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.dir = os.path.join(self.tmp, "crate")
        os.makedirs(self.dir)
        for f in os.listdir(HERE):
            if f.endswith((".sh", ".py")) and not f.startswith("test_"):
                shutil.copy2(os.path.join(HERE, f), self.dir)
        with open(os.path.join(self.dir, "edition.json"), "w") as f:
            f.write('{"app": true, "downloads": false}')
        with open(os.path.join(self.dir, "playlist.txt"), "w") as f:
            f.write("https://soundcloud.com/someone/sets/a-playlist\n")
        self.home = os.path.join(self.tmp, "home")
        bin_ = os.path.join(self.home, ".local", "bin")  # first on every script's PATH
        os.makedirs(bin_)
        self.calls = os.path.join(self.tmp, "calls.txt")
        for t in TOOLS:
            with open(os.path.join(bin_, t), "w") as f:
                f.write(f'#!/bin/sh\necho "{t} $*" >> "{self.calls}"\nexit 0\n')
            os.chmod(os.path.join(bin_, t), 0o755)
        self.env = {"HOME": self.home, "PATH": bin_ + ":/usr/bin:/bin:/usr/sbin:/sbin", "TMPDIR": self.tmp,
                    "REKORDBOX_DB": os.path.join(self.tmp, "none.db"), "REKORDBOX_APP": os.path.join(self.tmp, "none")}

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def run_script(self, name, *args):
        return subprocess.run(["/bin/zsh", os.path.join(self.dir, name), *args], env=self.env,
                              capture_output=True, text=True, timeout=120)

    def called(self):
        try:
            with open(self.calls) as f:
                return f.read().splitlines()
        except OSError:
            return []

    def test_soulseek_steps_do_nothing(self):
        for name in ("soulseek.sh", "soulseek-now.sh", "sockseek.sh"):
            r = self.run_script(name)
            self.assertEqual(r.returncode, 0, (name, r.stderr))
        self.assertEqual(self.called(), [])

    def test_the_sync_never_reaches_soundcloud_or_soulseek(self):
        r = self.run_script("sync.sh")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        music = os.path.join(self.home, "Music", "SoundCloud Sync")  # (the music folder's own name)
        calls = [c.replace(os.path.realpath(music), "MUSIC").replace(music, "MUSIC") for c in self.called()]
        self.assertFalse([c for c in calls if c.startswith(("yt-dlp", "sockseek", "uv ", "brew upgrade"))], calls)
        self.assertFalse([c for c in calls if "soundcloud" in c.lower() or "soulseek" in c.lower()], calls)
        # no Free Download buttons read off SoundCloud, none fetched; the Downloads pickup and the look through the
        # music folder for copies already there (freedl.py have: local files only) still run
        self.assertFalse([c for c in calls if "tobuy.py" in c or
                          ("freedl.py" in c and " inbox " not in c and " have " not in c)], calls)
        self.assertFalse([c for c in calls if "liked.py add" in c], calls)  # Liked Songs only feed Soulseek
        self.assertTrue([c for c in calls if "freedl.py inbox" in c], calls)
        # the rest of the sync still runs: the safety check and the decks
        self.assertTrue([c for c in calls if c.startswith("python3") and "safety.py" in c], calls)

    def test_the_sync_runs_without_a_playlist(self):
        os.remove(os.path.join(self.dir, "playlist.txt"))
        r = self.run_script("sync.sh")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_git_install_still_needs_its_playlist(self):
        os.remove(os.path.join(self.dir, "edition.json"))
        os.remove(os.path.join(self.dir, "playlist.txt"))
        r = self.run_script("sync.sh")
        self.assertEqual(r.returncode, 1)
        self.assertIn("No playlist link yet", r.stdout)

    def test_update_leaves_it_to_the_app(self):
        r = self.run_script("update.sh")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.called(), [])
        with open(os.path.join(self.dir, "update.log")) as f:
            self.assertIn("Check for Updates", f.read())


class Page(unittest.TestCase):
    """app.py's side: the page is told, the Soulseek sign-in is refused, Update asks the app."""

    def test_app_py_reads_the_switch(self):
        with open(os.path.join(HERE, "app.py")) as f:
            src = f.read()
        self.assertIn("EDITION = edition.load(DIR)", src)
        self.assertIn('"edition": EDITION', src)
        with open(os.path.join(HERE, "index.html")) as f:
            page = f.read()
        self.assertIn("$('slskField').hidden = !!s.edition && !s.edition.downloads", page)

    def test_the_running_page(self):
        tmp = tempfile.mkdtemp()
        try:
            d = os.path.join(tmp, "crate")
            shutil.copytree(HERE, d, ignore=shutil.ignore_patterns(".git", "cloud", "mac", "docs", "node_modules",
                                                                   "*.log", ".waves", "dj-backups", "__pycache__"))
            for f in os.listdir(d):  # only the code: none of this copy's own records
                if f.endswith((".json", ".tsv", ".txt")) and f not in ("dj-requirements.txt",
                                                                       "dj-beatthis-requirements.txt"):
                    os.remove(os.path.join(d, f))
            with open(os.path.join(d, "edition.json"), "w") as f:
                f.write('{"app": true, "downloads": false}')
            home = os.path.join(tmp, "home")
            os.makedirs(home)
            bin_ = os.path.join(tmp, "bin")
            os.makedirs(bin_)
            opened = os.path.join(tmp, "opened.txt")
            with open(os.path.join(bin_, "open"), "w") as f:
                f.write(f'#!/bin/sh\necho "$*" >> "{opened}"\n')
            os.chmod(os.path.join(bin_, "open"), 0o755)
            port = "4793"
            env = {**os.environ, "HOME": home, "CRATE_PORT": port, "PATH": bin_ + ":" + os.environ["PATH"],
                   "REKORDBOX_DB": os.path.join(tmp, "none.db"), "REKORDBOX_APP": os.path.join(tmp, "none")}
            p = subprocess.Popen([sys.executable, os.path.join(d, "app.py")], env=env, cwd=d,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            try:
                import time, urllib.request, urllib.error
                base = f"http://127.0.0.1:{port}"
                for _ in range(100):
                    try:
                        s = json.load(urllib.request.urlopen(base + "/api/state", timeout=10))
                        break
                    except (urllib.error.URLError, OSError):  # (refused while it starts, or slow on a busy Mac)
                        time.sleep(0.1)
                else:
                    self.fail("the page didn't start: " + p.stderr.read1().decode(errors="replace"))
                self.assertEqual(s["edition"], {"app": True, "downloads": False})
                for _ in range(300):  # (until it's ready, "/" and "/dj" are the loading screen)
                    if json.load(urllib.request.urlopen(base + "/api/ready", timeout=10))["ready"]:
                        break
                    time.sleep(0.1)
                for page in ("/", "/dj", "/faq"):  # every page is marked, so none of it offers Soulseek (app.py no_dl)
                    html = urllib.request.urlopen(base + page, timeout=5).read().decode()
                    self.assertIn('<html lang="en" class="no-dl">', html, page)
                    self.assertIn(".no-dl .dl-only", html, page)

                def post(path, body):
                    req = urllib.request.Request(base + path, data=json.dumps(body).encode(), method="POST",
                                                 headers={"Content-Type": "application/json", "Origin": base})
                    try:
                        return urllib.request.urlopen(req, timeout=5).status
                    except urllib.error.HTTPError as e:
                        return e.code
                self.assertEqual(post("/api/soulseek", {"user": "a", "pass": "b"}), 400)
                self.assertEqual(post("/api/update", {}), 200)
                with open(opened) as f:
                    self.assertIn("thecrate://update", f.read())
            finally:
                p.terminate()
                p.wait(timeout=10)
                p.stderr.close()
        finally:
            shutil.rmtree(tmp)


if __name__ == "__main__":
    unittest.main()
