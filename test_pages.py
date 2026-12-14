"""Every page's JavaScript parses. One stray quote (Dec 14: "won't" in faq.html) blanked the whole FAQ page."""
import glob, os, re, shutil, subprocess, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
NODE = shutil.which("node")


@unittest.skipUnless(NODE, "needs node")
class PagesParse(unittest.TestCase):
    def check(self, name, code):
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
            f.write(code)
        try:
            r = subprocess.run([NODE, "--check", f.name], capture_output=True, text=True)
        finally:
            os.unlink(f.name)
        self.assertEqual(r.returncode, 0, name + ": " + r.stderr.strip()[-400:])

    def test_inline_scripts(self):
        for page in glob.glob(os.path.join(HERE, "*.html")):
            html = open(page, encoding="utf-8").read()
            for n, code in enumerate(re.findall(r"<script>([\s\S]*?)</script>", html)):
                self.check("%s script %d" % (os.path.basename(page), n + 1), code)

    def test_script_files(self):
        for js in glob.glob(os.path.join(HERE, "*.js")):
            self.check(os.path.basename(js), open(js, encoding="utf-8").read())


if __name__ == "__main__":
    unittest.main()
