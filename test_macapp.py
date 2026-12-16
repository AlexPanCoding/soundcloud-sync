"""Checks for The Crate.app (mac/): the launcher compiles, the build and sign scripts read cleanly, and, with
CRATE_BUILD_TEST=1, a real build for this Mac's chip (it downloads the pinned Python and Sparkle, about 40 MB, into
~/Library/Caches/thecrate-build) whose page starts side by side on port 4794:

    python3 -m unittest test_macapp
    CRATE_BUILD_TEST=1 python3 -m unittest test_macapp

The built app runs from a temp folder (CRATE_HOME) with a temp home: no background jobs are registered, the running
Crate on 4780 is never touched, nothing is signed with a real identity."""
import json, os, platform, plistlib, re, shutil, signal, subprocess, tempfile, time, unittest, urllib.request, urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
MAC = os.path.join(HERE, "mac")
APP = os.path.join(MAC, "build", "The Crate.app")


class Sources(unittest.TestCase):
    @unittest.skipUnless(shutil.which("swiftc"), "no Swift compiler on this Mac")
    def test_the_launcher_compiles(self):
        r = subprocess.run(["swiftc", "-typecheck", os.path.join(MAC, "TheCrate.swift")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_the_scripts_read_cleanly(self):
        for f in ("build-app.sh", "sign.sh"):
            r = subprocess.run(["/bin/zsh", "-n", os.path.join(MAC, f)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, (f, r.stderr))
        r = subprocess.run(["plutil", "-lint", os.path.join(MAC, "python.entitlements")], capture_output=True)
        self.assertEqual(r.returncode, 0)

    def test_signing_never_asks_for_a_password(self):
        with open(os.path.join(MAC, "sign.sh")) as f:
            src = f.read()
        self.assertIn("--keychain-profile", src)
        self.assertNotIn("--password", src)
        self.assertNotIn("--apple-id", src)

    def test_the_friends_steps_cite_apple(self):
        with open(os.path.join(MAC, "FRIENDS-INSTALL.md")) as f:
            src = f.read()
        for want in ("Privacy & Security", "Open Anyway", "https://support.apple.com/"):
            self.assertIn(want, src)
        self.assertNotRegex(src.lower(), "soulseek|sockseek")  # it goes inside the friends' DMG


@unittest.skipUnless(os.environ.get("CRATE_BUILD_TEST") == "1", "set CRATE_BUILD_TEST=1 to build the app (downloads)")
class Build(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        arch = "arm64" if platform.machine() == "arm64" else "x86_64"
        r = subprocess.run(["/bin/zsh", os.path.join(MAC, "build-app.sh")], env={**os.environ, "CRATE_ARCHS": arch},
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.home = os.path.join(self.tmp, "crate")
        self.env = {**os.environ, "CRATE_HOME": self.home, "CRATE_PORT": "4794", "HOME": self.tmp,
                    "REKORDBOX_DB": os.path.join(self.tmp, "none.db"),
                    "REKORDBOX_APP": os.path.join(self.tmp, "none")}

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_signed_and_described(self):
        self.assertEqual(subprocess.run(["codesign", "--verify", "--strict", "--deep", APP]).returncode, 0)
        info = os.path.join(APP, "Contents", "Info.plist")
        self.assertEqual(subprocess.run(["plutil", "-lint", "-s", info]).returncode, 0)
        with open(info) as f:
            plist = f.read()
        for want in ("<string>thecrate</string>", "<key>LSUIElement</key><true/>", "com.thecrate.TheCrate"):
            self.assertIn(want, plist)

    def test_the_code_inside_is_the_app_for_sale(self):
        code = os.path.join(APP, "Contents", "Resources", "crate")
        names = os.listdir(code)
        with open(os.path.join(code, "edition.json")) as f:
            self.assertEqual(json.load(f), {"app": True, "downloads": False})
        for gone in ("install.sh", "uninstall.sh", "get.sh", "crate-helper.c",  # the app installs itself
                     "sockseek.sh", "soulseek.sh", "soulseek-now.sh", "soulseek-login.sh"):  # no Soulseek in it
            self.assertNotIn(gone, names)
        self.assertFalse([n for n in names if n.startswith("test_")])
        for kept in ("app.py", "sync.sh", "usb.sh", "dj.py", "index.html", "edition.py", ".build-id"):
            self.assertIn(kept, names)

    def test_updates_stay_off_without_a_feed(self):
        if os.environ.get("CRATE_FEED_URL"):
            self.skipTest("built with a feed")
        with open(os.path.join(APP, "Contents", "Info.plist"), "rb") as f:
            info = plistlib.load(f)
        self.assertEqual(info["SUFeedURL"], "")  # the launcher starts Sparkle only with a feed and a key

    def test_the_friends_disk_image(self):
        r = subprocess.run(["/bin/zsh", os.path.join(MAC, "sign.sh"), "--friends"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        mnt = os.path.join(self.tmp, "mnt")
        os.makedirs(mnt)
        subprocess.run(["hdiutil", "attach", "-readonly", "-nobrowse", "-mountpoint", mnt,
                        os.path.join(MAC, "build", "The Crate.dmg")], check=True, capture_output=True)
        try:
            self.assertEqual(sorted(os.listdir(mnt)), ["Applications", "How to open The Crate.md", "The Crate.app"])
            self.assertEqual(os.readlink(os.path.join(mnt, "Applications")), "/Applications")
            app = os.path.join(mnt, "The Crate.app")
            self.assertEqual(subprocess.run(["codesign", "--verify", "--strict", "--deep", app]).returncode, 0)
            code = os.path.join(app, "Contents", "Resources", "crate")
            with open(os.path.join(code, "edition.json")) as f:
                self.assertEqual(json.load(f), {"app": True, "downloads": False})
            every = [n for _, _, fs in os.walk(app) for n in fs]
            self.assertFalse([n for n in every if re.search(r"(sock|soul)seek.*\.(sh|zsh|command)$", n, re.I)])
        finally:
            subprocess.run(["hdiutil", "detach", mnt], capture_output=True)

    def start(self):
        p = subprocess.Popen([os.path.join(APP, "Contents", "MacOS", "The Crate"), "app"], env=self.env,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: p.poll() is None and self.end(p))  # never left running after a failed test
        t0 = time.time()
        while time.time() - t0 < 60:
            try:
                with urllib.request.urlopen("http://127.0.0.1:4794/api/state", timeout=10) as r:
                    return p, json.load(r)
            except (urllib.error.URLError, OSError):  # (refused while it starts, or slow on a busy Mac)
                time.sleep(0.2)
        self.fail("the page didn't start")

    def end(self, p):
        """The app and the page it started, stopped."""
        child = subprocess.run(["pgrep", "-P", str(p.pid)], capture_output=True, text=True).stdout.split()
        p.kill()
        p.wait(timeout=15)
        for c in child:
            subprocess.run(["kill", c], capture_output=True)

    def stop(self, p):
        child = subprocess.run(["pgrep", "-P", str(p.pid)], capture_output=True, text=True).stdout.split()
        p.send_signal(signal.SIGTERM)
        p.wait(timeout=15)
        for c in child:  # the page went with it
            self.assertNotEqual(subprocess.run(["kill", "-0", c], capture_output=True).returncode, 0)

    def test_the_page_runs_on_its_own_python(self):
        p, state = self.start()
        try:
            self.assertEqual(state["edition"], {"app": True, "downloads": False})
            with open(os.path.join(self.home, ".build-id")) as f:  # the version, from the app, never git
                self.assertEqual(state["version"], f.read().strip())
            self.assertFalse(state["soulseekReady"])  # no Soulseek in it, whatever the Keychain holds
            child = subprocess.run(["pgrep", "-P", str(p.pid)], capture_output=True, text=True).stdout.split()[0]
            cmd = subprocess.run(["ps", "-o", "command=", "-p", child], capture_output=True, text=True).stdout
            self.assertIn("/Contents/Resources/python-", cmd)
        finally:
            self.stop(p)

    def test_code_changed_in_the_folder_is_put_back_and_stray_code_moved_aside(self):
        p, _ = self.start()
        self.stop(p)
        with open(os.path.join(self.home, "app.py"), "a") as f:  # same version, its code changed there
            f.write("# changed\n")
        with open(os.path.join(self.home, "json.py"), "w") as f:  # a module that would shadow the real one
            f.write("raise SystemExit('ran')\n")
        os.makedirs(os.path.join(self.home, "__pycache__"))
        with open(os.path.join(self.home, "my-notes.txt"), "w") as f:  # not code: stays
            f.write("mine\n")
        p, state = self.start()
        self.stop(p)
        with open(os.path.join(self.home, "app.py")) as f:
            self.assertNotIn("# changed", f.read())
        names = os.listdir(self.home)
        self.assertNotIn("json.py", names)
        self.assertNotIn("__pycache__", names)  # and none written (PYTHONDONTWRITEBYTECODE)
        self.assertIn("my-notes.txt", names)
        old = os.path.join(self.home, "Old code")
        self.assertTrue([d for d in os.listdir(old) if os.path.exists(os.path.join(old, d, "json.py"))])

    def test_a_new_version_replaces_code_never_records(self):
        p, _ = self.start()
        self.stop(p)
        with open(os.path.join(self.home, "playlist.txt"), "w") as f:  # one of the user's own records
            f.write("mine\n")
        with open(os.path.join(self.home, "app.py"), "a") as f:  # an older version's code
            f.write("# old\n")
        with open(os.path.join(self.home, ".build-id"), "w") as f:
            f.write("older")
        p, _ = self.start()
        self.stop(p)
        with open(os.path.join(self.home, "playlist.txt")) as f:
            self.assertEqual(f.read(), "mine\n")
        with open(os.path.join(self.home, "app.py")) as f:
            self.assertNotIn("# old\n", f.read())
        with open(os.path.join(APP, "Contents", "Resources", "crate", ".build-id")) as a, \
                open(os.path.join(self.home, ".build-id")) as b:
            self.assertEqual(a.read(), b.read())


if __name__ == "__main__":
    unittest.main()
