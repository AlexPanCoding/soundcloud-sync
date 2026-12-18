"""Fixes from Codex's look at #191: a DJ's real name with a style word in it ("DJ Deep") written joined is still the
same maker, while a run of version-kind words alone ("Club Mix") never is, and comparing makers stays quick
however long a version's brackets are (same_maker()):

    python3 -m unittest test_codex_search5

Temp folders only, and no search runs."""
import os, shutil, tempfile, time, unittest
from unittest import mock

import soulseek
from test_searchname import song


class Version(unittest.TestCase):
    """judge(), not stood in for, with the same length: is the file the playlist's version?"""
    def setUp(self):
        self.d = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d)
        self.p = song(self.d, "Toxic.mp3")
        for p in (mock.patch.object(soulseek, "inside", return_value=(185.0, "", "")),
                  mock.patch.object(soulseek, "damaged", return_value=False)):
            p.start()
            self.addCleanup(p.stop)

    def judge(self, name, remote):
        return soulseek.judge(self.p, name, 185, remote, sound=False)

    def test_a_dj_name_with_a_style_word_is_the_same_maker(self):
        self.assertEqual(self.judge("Britney Spears - Toxic (DJ Deep Remix)", "Music\\Toxic (DJDeep Remix).mp3"), "")
        self.assertEqual(self.judge("Britney Spears - Toxic (DJDeep Remix)", "Music\\Toxic (DJ Deep Remix).mp3"), "")
        self.assertTrue(soulseek.same_maker("Toxic (MC Dub Remix)", "Toxic (MCDub Remix)"))
        self.assertTrue(soulseek.same_maker("Toxic (MC Deep Remix)", "Toxic (MCDeep Remix)"))

    def test_short_words_alone_are_no_maker(self):
        """Only "DJ" and "MC" count among short words: "Sped Up", "Re Edit", "Lo Fi" joined say nothing about who."""
        self.assertTrue(self.judge("Britney Spears - Toxic (Spedup Remix)", "Music\\Toxic (Kryd Sped Up Remix).mp3")
                        .startswith("another version"))
        for a, b in (("Toxic (Kryd Sped Up Remix)", "Toxic (Spedup Remix)"), ("Toxic (Kryd Re Edit)", "Toxic (Reedit Remix)"),
                     ("Toxic (Kryd Lo Fi Remix)", "Toxic (Lofi Remix)"), ("Toxic (Kryd DJ Mix Remix)", "Toxic (Djmix Remix)")):
            self.assertFalse(soulseek.same_maker(a, b), a)
            self.assertFalse(soulseek.same_maker(b, a), b)

    def test_version_words_alone_are_still_no_maker(self):
        self.assertTrue(self.judge("Song - Toxic (Kryd ClubMix Remix)", "Music\\Toxic (Other Club Mix Remix).mp3")
                        .startswith("another version"))
        self.assertFalse(soulseek.same_maker("Toxic (Kryd TechHouse Edit)", "Toxic (Other Tech House Edit)"))
        self.assertFalse(soulseek.same_maker("Toxic (Kryd RadioEdit Remix)", "Toxic (Other Radio Edit)"))
        self.assertFalse(soulseek.same_maker("Toxic (Kryd DeepHouse Remix)", "Toxic (Other Deep House Remix)"))
        self.assertFalse(soulseek.same_maker("Toxic (Kaytranada Remix)", "Toxic (Kay Tra Nada Remix)"))
        self.assertTrue(soulseek.same_maker("Toxic (Swedish House Mafia Club Remix)", "Toxic (SwedishHouseMafia Remix)"))


class LongBrackets(unittest.TestCase):
    """A 300-word "(... Remix)" against "(Kryd Remix)": no run longer than the other side's longest word is built,
    and the filters run only on a run the other side has."""
    LONG = "Toxic (" + " ".join(f"word{i:03d}" for i in range(300)) + " Remix)"

    def test_a_long_version_is_compared_quickly(self):
        start = time.time()
        self.assertFalse(soulseek.same_maker(self.LONG, "Toxic (Kryd Remix)"))
        self.assertFalse(soulseek.same_maker("Toxic (Kryd Remix)", self.LONG))
        self.assertLess(time.time() - start, 0.5)

    def test_a_maker_inside_a_long_version_still_meets(self):
        self.assertTrue(soulseek.same_maker(self.LONG.replace("word150 word151", "DJ Snake"), "Toxic (DJSnake Remix)"))


if __name__ == "__main__":
    unittest.main()
