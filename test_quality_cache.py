"""Checks that the page's song list doesn't read every song again after the app restarts (app._afinfo, _qfill,
_qsave, _qload). Standard library only:

    python3 -m unittest test_quality_cache

Everything happens in a temp folder; afinfo is a stand-in that counts its calls. Nothing goes online."""
import os, shutil, tempfile, unittest
from unittest import mock

import app


class QualityCache(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.songs = []
        for i in range(5):
            p = os.path.join(self.tmp, "Song %d.mp3" % i)
            open(p, "wb").write(b"x" * (i + 1))
            self.songs.append(p)
        self.calls = []
        self.p = [mock.patch.object(app, "QFILE", os.path.join(self.tmp, ".quality-cache.json")),
                  mock.patch.object(app, "_quality", {}),
                  mock.patch.object(app.audio, "info", self.info)]
        for p in self.p:
            p.start()

    def tearDown(self):
        for p in self.p:
            p.stop()
        shutil.rmtree(self.tmp)

    def info(self, path):
        self.calls.append(path)
        return {"ext": "mp3", "lossless": False, "kbps": 320, "secs": 181.4}

    def test_read_once_then_kept_across_a_restart(self):
        app._qfill(self.songs)
        self.assertEqual(sorted(self.calls), sorted(self.songs))
        self.assertEqual(app._afinfo(self.songs[0]), (os.path.getmtime(self.songs[0]), 320, 181))
        app._qsave()
        # A restart: the answers come back from disk and afinfo isn't run again.
        with mock.patch.object(app, "_quality", app._qload()):
            self.calls.clear()
            app._qfill(self.songs)
            self.assertEqual([app._afinfo(p)[1:] for p in self.songs], [(320, 181)] * 5)
            self.assertEqual(self.calls, [])

    def test_a_changed_song_is_read_again_and_a_gone_one_dropped(self):
        app._qfill(self.songs)
        os.utime(self.songs[1], (1, 1))
        os.remove(self.songs[2])
        self.calls.clear()
        app._qfill(self.songs)
        self.assertEqual(self.calls, [self.songs[1]])
        app._qsave()
        self.assertNotIn(self.songs[2], app._qload())
        self.assertIn(self.songs[1], app._qload())

    def test_a_broken_cache_file_is_ignored(self):
        open(app.QFILE, "w").write("{not json")
        self.assertEqual(app._qload(), {})


if __name__ == "__main__":
    unittest.main()
