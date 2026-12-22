"""The fonts for the lyric files (fonts.py): each is fetched from one fixed address and used only when it is exactly the
listed file. No network."""
import hashlib, io, os, tempfile, unittest, urllib.request

from tests import _env  # noqa: F401  (must come first: throwaway folders)
import fonts as F  # noqa: E402
from romanize import SCRIPTS  # noqa: E402


class Fonts(unittest.TestCase):
    def setUp(self):
        self.was, F.FONT_DIR = F.FONT_DIR, tempfile.mkdtemp(dir=_env.ROOT)
        self.open = urllib.request.urlopen
        urllib.request.urlopen = lambda *a, **k: (_ for _ in ()).throw(OSError("no network in tests"))
        self.forget()

    def tearDown(self):
        F.FONT_DIR, urllib.request.urlopen = self.was, self.open
        self.forget()

    def forget(self):
        F._failed.clear(); F._EMBED_CACHE.clear(); F.font_info.cache_clear()


class Download(Fonts):
    def test_every_font_is_one_fixed_file(self):
        for name, (folder, sha) in F.FILES.items():
            self.assertRegex(folder, r"^https://github\.com/notofonts/[\w.-]+/raw/[0-9a-f]{40}/.+/$", name)   # a commit, no branch
            self.assertRegex(sha, r"^[0-9a-f]{64}$", name)
        for noto in {v[2] for v in SCRIPTS.values() if v[2]}:
            self.assertIn(f"{noto}-Regular.ttf", F.FILES)

    def test_only_exactly_that_file_is_used(self):
        name, asked = "NotoSans-Black.ttf", []
        def serve(data):
            def opened(req, timeout=None):
                asked.append(req.full_url)
                return io.BytesIO(data)
            urllib.request.urlopen = opened
        serve(b"something else entirely " * 100)
        self.assertIsNone(F.font_path(name))
        self.assertEqual(os.listdir(F.FONT_DIR), [])
        self.assertEqual(asked, [F.FILES[name][0] + name])
        self.assertIsNone(F.font_path(name))                                   # not asked for again on every save
        self.assertEqual(len(asked), 1)
        good = b"the listed file " * 100
        was, F.FILES[name] = F.FILES[name], (F.FILES[name][0], hashlib.sha256(good).hexdigest())
        try:
            self.forget()
            serve(good)
            path = F.font_path(name)
            self.assertEqual(open(path, "rb").read(), good)
            self.assertEqual(F.font_path(name), path)
            self.assertEqual(len(asked), 2)
        finally:
            F.FILES[name] = was

    def test_a_font_that_is_not_listed_is_not_fetched(self):
        asked = []
        urllib.request.urlopen = lambda *a, **k: asked.append(a)
        self.assertIsNone(F.font_path("SomeFont.ttf"))
        self.assertEqual(asked, [])


if __name__ == "__main__":
    unittest.main()
