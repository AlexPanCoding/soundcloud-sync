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
                self.assertEqual(s["problem"], "")  # no SoundCloud sign-in or Full Disk Access line, ever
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


class FriendsPage(unittest.TestCase):
    """The app for others shows only what works there: the Library Manager, cues and the Cue Editor, the USB copy
    and checks, and the phone. Nothing that adds a playlist, downloads, or signs in to SoundCloud or Soulseek."""

    def src(self, name):
        with open(os.path.join(HERE, name), encoding="utf-8") as f:
            return f.read()

    def hidden_ids(self, html):
        """Each id on the page, and whether it sits inside a dl-only element (hidden in the app for others)."""
        from html.parser import HTMLParser
        VOID = {"input", "img", "br", "hr", "meta", "link", "source", "wbr", "col", "area", "base", "embed", "track"}
        out, stack = {}, []

        class P(HTMLParser):
            def handle_starttag(self, tag, attrs):
                a = dict(attrs)
                off = "dl-only" in (a.get("class") or "").split() or any(stack)
                if a.get("id"):
                    out[a["id"]] = off
                if tag not in VOID:
                    stack.append(off)

            def handle_endtag(self, tag):
                if tag not in VOID and stack:
                    stack.pop()
        b = html.index("<body")
        P().feed(html[b:html.index("<script", b)])
        return out

    def test_the_main_page_hides_playlists_downloads_and_sign_ins(self):
        html = self.src("index.html")
        ids = self.hidden_ids(html)
        for i in ("sync", "signWord", "nBuy", "url", "profile", "browser", "moreSetup", "scplUsb", "slskUser",
                  "syncTime", "nowBox", "same", "buy", "unread", "viewNote"):
            self.assertTrue(ids.get(i), "#" + i + " shows in the app for others")
        for i in ("djOpen", "usb", "copy", "have", "q", "start", "alert"):
            self.assertIn(i, ids)
            self.assertFalse(ids[i], "#" + i + " is hidden in the app for others")
        self.assertIn('<span class="dl-only">SoundCloud, Spotify and Apple Music playlists, straight to your USB.</span>',
                      html)
        self.assertIn(":root:not(.no-dl) .app-only", html)
        for step in ("Add a playlist", "Run your first sync", "Sign in to Soulseek"):
            self.assertRegex(html, r"!NODL && \{ done: [^\n]*title: '" + step)
        self.assertIn("const signin = !NODL &&", html)
        self.assertIn("function paintSign(s) {\n  if (NODL) return;", html)

    def test_the_tour_skips_those_steps(self):
        src = self.src("tour.js")
        for t in ("#url", "#profile", "#sync", "#scplUsb", "#slskUser", "#syncTime"):
            lines = [l for l in src.splitlines() if "q('" + t + "')" in l or "field('" + t + "')" in l]
            self.assertTrue(lines, t)
            for l in lines:
                self.assertIn("{ dl: 1,", l, t)
        self.assertIn("if (noDl && s.dl) return;", src)
        welcome = next(l for l in src.splitlines() if "title: 'Welcome to The Crate'" in l)
        self.assertRegex(welcome, r"app: 'Your songs, ready for your decks, USB and phone\.")
        self.assertNotRegex(welcome.split("app: '")[1].split("', text:")[0], "(?i)soundcloud|playlist|sync")
        for l in src.splitlines():  # a step that speaks of syncing has its own words there
            if "text: '" in l and "dl: 1" not in l and "sync" in l.split("text: '")[1].lower():
                self.assertIn("app: '", l, l.strip()[:60])
                self.assertNotIn("sync", l.split("app: '")[1].split("', text:")[0].lower())

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_the_faq_answers_only_what_works(self):
        src = self.src("faq.html")
        js = src[src.index("const TOPICS"):src.index("const $ = id")]
        run = ("globalThis.document = { documentElement: { classList: { contains: c => c === %s } } };\n" + js +
               "\nconsole.log(JSON.stringify({ topics: TOPICS.map(t => t[0]), faq: FAQ }));")
        got = {}
        for mode in ("no-dl", "x"):
            r = subprocess.run(["node", "-e", run % json.dumps(mode)], capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 0, r.stderr)
            got[mode] = json.loads(r.stdout)
        ids = {f["id"] for f in got["no-dl"]["faq"]}
        for i in ("which-playlists", "free-links", "first-sync-slow", "full-disk-access", "usb-to-soundcloud",
                  "what-liked", "best-or-fast"):
            self.assertNotIn(i, ids)
            self.assertIn(i, {f["id"] for f in got["x"]["faq"]})  # (a git install keeps them all)
        for i in ("what-it-does", "get-started", "cue-editor", "smart-cues", "usb-copy", "club-check", "tools"):
            self.assertIn(i, ids)
        self.assertEqual(got["no-dl"]["topics"], ["sync", "usb", "decks", "privacy"])
        for f in got["no-dl"]["faq"]:
            self.assertNotRegex(f["q"] + " " + f["a"], "(?i)soulseek|sockseek|sync now|playlist link|free link|"
                                "full disk access|sign.in to soundcloud|yt-dlp", f["id"])

    def test_the_library_manager_hides_download_options(self):
        src = self.src("dj.html")
        start = src.index("  if (!NODL) {  // (the app for others: no Soulseek, no free-download gates)")
        end = src.index("  const keep = (S.backup || {}).songs;")
        for opt in ("Downloads from Soulseek", "Free downloads: follow, like and repost for me",
                    "When a gate needs a comment"):
            self.assertTrue(start < src.index(opt) < end, opt)
        self.assertEqual(src[start:end].count("{"), src[start:end].count("}"))  # the block closes before the backup
        self.assertIn("  if (!NODL) sw('Keep Liked Songs apart',", src)
        cloud = src.index("  // The Crate cloud (cloud.py)")  # friends use the phone through the cloud: it stays
        self.assertLess(src.index("line('Cloud',", cloud), start)
        self.assertNotIn("NODL", src[cloud:start])
        self.assertEqual(src[cloud:start].count("{"), src[cloud:start].count("}"))  # not inside any guard
        self.assertIn("!NODL && song.low && (own ? { label: 'Find a better copy'", src)


if __name__ == "__main__":
    unittest.main()
