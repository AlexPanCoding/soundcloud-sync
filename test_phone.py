"""The Crate on the iPhone (phone.py): who may open it, and the phone's cue edits merged back in."""
import json, os, tempfile, time, unittest

import cueedit, phone

A, B, C = {"ms": 1000, "name": "Intro", "color": "#28e214"}, {"ms": 2000}, {"ms": 3000, "name": "Drop"}


def keyed(rel, pads, mem):
    """As app.pad_keyed: the phone's 8 pads (and memory cues) as {key: cue}."""
    if not isinstance(pads, list) or len(pads) != 8:
        return None
    return cueedit.keys_of([dict(p) if p else None for p in pads], [dict(m) for m in mem or []])


def pads(**slots):
    return [slots.get(k) for k in "ABCDEFGH"]


class Merge(unittest.TestCase):
    never = staticmethod(lambda k: 0)

    def test_only_the_phone_changed(self):
        want, conf = phone.merge({"hot:A": A}, {"hot:A": B}, {"hot:A": A}, 10, self.never)
        self.assertEqual(want["hot:A"], B)
        self.assertEqual(conf, [])

    def test_only_the_mac_changed(self):
        want, conf = phone.merge({"hot:A": A}, {"hot:A": A}, {"hot:A": C}, 10, self.never)
        self.assertEqual(want["hot:A"], C)
        self.assertEqual(conf, [])

    def test_both_made_the_same_change(self):
        want, conf = phone.merge({"hot:A": A}, {"hot:A": B}, {"hot:A": B}, 10, self.never)
        self.assertEqual((want["hot:A"], conf), (B, []))

    def test_both_changed_newest_wins_and_the_other_is_kept(self):
        want, conf = phone.merge({"hot:A": A}, {"hot:A": B}, {"hot:A": C}, 10, lambda k: 5)
        self.assertEqual(want["hot:A"], B)
        self.assertEqual(conf, [{"key": "hot:A", "kept": B, "lost": C, "mine": True}])
        want, conf = phone.merge({"hot:A": A}, {"hot:A": B}, {"hot:A": C}, 10, lambda k: 20)
        self.assertEqual(want["hot:A"], C)
        self.assertEqual(conf[0]["lost"], B)

    def test_phone_deleted_mac_moved(self):
        want, conf = phone.merge({"hot:A": A}, {"hot:A": None}, {"hot:A": C}, 10, lambda k: 20)
        self.assertEqual(want["hot:A"], C)
        self.assertIsNone(conf[0]["lost"])

    def test_new_slots_on_both_sides(self):
        want, conf = phone.merge({}, {"hot:B": B}, {"hot:C": C}, 10, self.never)
        self.assertEqual((want["hot:B"], want["hot:C"], conf), (B, C, []))


class Sync(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.mac = {"song.aiff": {"hot:A": A}}

    def current(self, rel):
        if rel not in self.mac:
            return None
        return {k: v for k, v in cueedit.view(self.dir, rel, self.mac[rel]).items()}

    def edit(self, id, base, mine, t=None, f="song.aiff"):
        return {"id": id, "f": f, "t": t or time.time(), "base": {"pads": base, "mem": []}, "pads": mine, "mem": []}

    def test_an_edit_waits_for_the_next_run(self):
        got = phone.sync(self.dir, [self.edit("e1", pads(A=A), pads(A=A, B=B))], self.current, keyed)
        self.assertEqual((got["done"], got["files"], got["conflicts"]), (["e1"], ["song.aiff"], []))
        e = cueedit.pending(self.dir)["song.aiff"]
        self.assertEqual(sorted(cueedit.changed(e)), ["hot:B"])
        self.assertEqual(cueedit.view(self.dir, "song.aiff", self.mac["song.aiff"])["hot:B"], B)

    def test_a_resend_is_never_merged_twice(self):
        e = self.edit("e1", pads(A=A), pads(A=None))
        phone.sync(self.dir, [e], self.current, keyed)
        self.mac["song.aiff"] = {"hot:A": C}  # the Mac sets A again since
        cueedit.take(self.dir, {"song.aiff": cueedit.pending(self.dir)["song.aiff"]["t"]})  # a run carried it
        got = phone.sync(self.dir, [e], self.current, keyed)
        self.assertEqual((got["done"], got["files"]), (["e1"], []))

    def test_a_song_not_there_comes_back_as_bad(self):
        got = phone.sync(self.dir, [self.edit("e1", pads(), pads(A=A), f="gone.aiff")], self.current, keyed)
        self.assertEqual((got["done"], got["bad"]), ([], ["e1"]))
        got = phone.sync(self.dir, [{"id": "e2", "f": "song.aiff", "pads": [1]}], self.current, keyed)
        self.assertEqual(got["bad"], ["e2"])

    def test_bad_ids_are_skipped(self):
        got = phone.sync(self.dir, [{"id": ""}, {"id": "x" * 65}, "junk", {"id": 3}], self.current, keyed)
        self.assertEqual(got, {"done": [], "bad": [], "conflicts": [], "files": [], "undo": [], "songs": []})
        self.assertEqual(phone.sync(self.dir, "junk", self.current, keyed)["done"], [])

    def test_conflict_both_ways_then_swap(self):
        with open(os.path.join(self.dir, "cues-history.json"), "w") as f:  # the Mac moved A an hour ago
            json.dump([{"time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - 3600)),
                        "changes": [{"rel": "song.aiff", "key": "hot:A", "new": C, "old": A}]}], f)
        self.mac["song.aiff"] = {"hot:A": C}
        got = phone.sync(self.dir, [self.edit("e1", pads(A=A), pads(A=B))], self.current, keyed)
        self.assertEqual(got["conflicts"][0]["kept"], B)  # the phone's edit is newer
        self.assertEqual(self.current("song.aiff")["hot:A"], B)
        self.assertEqual(phone.swap(self.dir, "e1", "hot:A", self.current), "song.aiff")
        self.assertEqual(self.current("song.aiff")["hot:A"], C)  # the Mac's back, nothing lost

    def test_older_phone_edit_loses_but_is_kept(self):
        self.mac["song.aiff"] = {"hot:A": C}
        cueedit.queue(self.dir, "song.aiff", {"hot:A": C}, {"hot:A": {"ms": 4000}})  # a Mac edit just now
        got = phone.sync(self.dir, [self.edit("e1", pads(A=A), pads(A=B), t=time.time() - 600)], self.current, keyed)
        self.assertEqual(got["conflicts"][0]["lost"], B)
        self.assertEqual(self.current("song.aiff")["hot:A"], {"ms": 4000})
        log = phone._load(self.dir, phone.SYNCS, [])
        self.assertEqual(log[-1]["conflicts"][0]["lost"], B)

    def test_a_mac_edit_keeps_its_own_time_when_the_phone_queues_first(self):
        D, now = {"ms": 7000}, time.time()
        cueedit.queue(self.dir, "song.aiff", {"hot:A": A}, {"hot:A": A, "hot:B": C})  # the Mac sets B, 3 hours ago
        data = cueedit._read(self.dir)
        data["song.aiff"]["t"] = now - 3 * 3600
        cueedit._write(self.dir, data)
        got = phone.sync(self.dir, [self.edit("e1", pads(A=A, B=C), pads(A=B, B=C), t=now - 2 * 3600),
                                    self.edit("e2", pads(A=B, B=C), pads(A=B, B=D), t=now - 2 * 3600 + 300)],
                         self.current, keyed)
        self.assertEqual(self.current("song.aiff")["hot:B"], D)  # the phone's B (10:05) is newer than the Mac's (9:00)
        self.assertEqual([(c["key"], c["mine"]) for c in got["conflicts"]], [("hot:B", True)])

    def test_a_song_renamed_on_the_mac_meanwhile_is_followed(self):
        with open(os.path.join(self.dir, "dj-moved.tsv"), "w") as f:
            f.write("old.flac\tmid.flac\n")
        with open(os.path.join(self.dir, "dj-converted.tsv"), "w") as f:
            f.write("mid.flac\tsong.aiff\t/trash/x.flac\t2026-12-01\n")
        got = phone.sync(self.dir, [self.edit("e1", pads(A=A), pads(A=A, B=B), f="old.flac")], self.current, keyed)
        self.assertEqual((got["done"], got["bad"], got["files"]), (["e1"], [], ["song.aiff"]))
        self.assertEqual(self.current("song.aiff")["hot:B"], B)

    def test_a_phone_clock_ahead_counts_as_now(self):
        got = phone.sync(self.dir, [self.edit("e1", pads(A=A), pads(A=B), t=time.time() + 10 ** 6)], self.current, keyed)
        self.assertLessEqual(phone._load(self.dir, phone.SYNCS, [])[-1]["edit_t"], time.time())
        self.assertEqual(got["files"], ["song.aiff"])

    def test_undo_takes_the_whole_sync_back(self):
        phone.sync(self.dir, [self.edit("e1", pads(A=A), pads(A=None, B=B, C=C))], self.current, keyed)
        self.assertEqual(phone.undo(self.dir, "e1", self.current), "song.aiff")
        now = self.current("song.aiff")
        self.assertEqual((now.get("hot:A"), now.get("hot:B"), now.get("hot:C")), (A, None, None))
        self.assertIsNone(phone.undo(self.dir, "nope", self.current))

    def test_no_change_queues_nothing(self):
        got = phone.sync(self.dir, [self.edit("e1", pads(A=A), pads(A=A))], self.current, keyed)
        self.assertEqual((got["done"], got["files"]), (["e1"], []))
        self.assertEqual(cueedit.pending(self.dir), {})

    def test_review_marks(self):
        phone.review(self.dir, "song.aiff", True, 5)
        self.assertEqual(phone.reviewed(self.dir), {"song.aiff": 5})
        phone.review(self.dir, "song.aiff", False)
        self.assertEqual(phone.reviewed(self.dir), {})


class Hosts(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def test_not_set_up_lets_no_one_in(self):
        self.assertFalse(phone.allowed(self.dir, {"Host": "x.ts.net", "Tailscale-User-Login": "me@github"}))
        self.assertFalse(phone.origin_ok(self.dir, "https://x.ts.net"))
        with open(os.path.join(self.dir, phone.CONF), "w") as f:  # a name but no owner: still no one
            json.dump({"host": "x.ts.net"}, f)
        self.assertFalse(phone.allowed(self.dir, {"Host": "x.ts.net", "Tailscale-User-Login": "me@github"}))

    def test_only_its_own_name_and_owner(self):
        with open(os.path.join(self.dir, phone.CONF), "w") as f:
            json.dump({"host": "mac.tail1.ts.net", "login": "Me@github"}, f)
        ok = {"Host": "mac.tail1.ts.net", "Tailscale-User-Login": "me@github"}
        self.assertTrue(phone.allowed(self.dir, ok))
        self.assertFalse(phone.allowed(self.dir, {**ok, "Tailscale-User-Login": ""}))  # not through Tailscale's proxy
        self.assertFalse(phone.allowed(self.dir, {**ok, "Tailscale-User-Login": "friend@github"}))
        self.assertFalse(phone.allowed(self.dir, {**ok, "Host": "other.tail1.ts.net"}))
        self.assertFalse(phone.allowed(self.dir, {**ok, "Host": "mac.tail1.ts.net.evil.com"}))
        self.assertTrue(phone.origin_ok(self.dir, "https://mac.tail1.ts.net"))
        self.assertFalse(phone.origin_ok(self.dir, "http://mac.tail1.ts.net"))
        self.assertFalse(phone.origin_ok(self.dir, "https://evil.com"))


class Aac(unittest.TestCase):
    def test_a_copy_is_made_and_nothing_kept(self):
        if not phone.ffmpeg():
            self.skipTest("no ffmpeg")
        import subprocess, wave
        d = tempfile.mkdtemp()
        src = os.path.join(d, "s.wav")
        with wave.open(src, "wb") as w:
            w.setnchannels(2), w.setsampwidth(2), w.setframerate(44100)
            w.writeframes(bytes(44100 * 4 * 3))
        tmp, out = phone.aac(src)
        try:
            with open(out, "rb") as f:
                self.assertEqual(f.read(12)[4:8], b"ftyp")
            info = subprocess.run(["/usr/bin/afinfo", out], capture_output=True, text=True).stdout
            secs = float(next(l for l in info.splitlines() if "estimated duration" in l).split()[2])
            self.assertAlmostEqual(secs, 3.0, delta=0.03)  # the encoder's delay is taken off (no drift in cue times)
        finally:
            import shutil
            shutil.rmtree(tmp)
        self.assertFalse(os.path.exists(tmp))
        self.assertIsNone(phone.aac(os.path.join(d, "missing.wav")))


if __name__ == "__main__":
    unittest.main()
