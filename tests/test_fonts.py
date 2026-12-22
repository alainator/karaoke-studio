"""The fonts in the lyric files (fonts.py, assgen.py): a song with accented letters the lyric font lacks is set in the one
that has them, whole lines at a time; Arabic and Hebrew lines have their own; only the songs that need a font carry it,
and only the characters they use; a font is fetched from one fixed address and used only when it is exactly the listed
file. No network: small made-up fonts stand in for the real ones. The words are nonsense syllables."""
import hashlib, io, os, re, tempfile, unittest, urllib.request

from tests import _env  # noqa: F401  (must come first: throwaway folders)
import fonts as F  # noqa: E402
import rtl as R  # noqa: E402
from assgen import make_ass  # noqa: E402
from romanize import SCRIPTS  # noqa: E402

ASCII = "".join(map(chr, range(32, 127)))
LA, NU = "لا", "نو"
QUIET = {"countdown": False, "font": "heavy"}


def make_font(path, family, chars, width=600, asc=1000, desc=300):
    """A font file whose every letter is the same box (and a space nothing)."""
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen
    names = [".notdef"] + [f"u{ord(c):04X}" for c in chars]
    pen = TTGlyphPen(None)
    pen.moveTo((50, 0)); pen.lineTo((50, 500)); pen.lineTo((width - 50, 500)); pen.lineTo((width - 50, 0)); pen.closePath()
    box, blank = pen.glyph(), TTGlyphPen(None).glyph()
    fb = FontBuilder(1000, isTTF=True)
    fb.setupGlyphOrder(names)
    fb.setupCharacterMap({ord(c): n for c, n in zip(chars, names[1:])})
    fb.setupGlyf({n: blank if n in ("u0020", "u00A0") else box for n in names})
    fb.setupHorizontalMetrics({n: (width, 50) for n in names})
    fb.setupHorizontalHeader(ascent=asc, descent=-desc)
    fb.setupNameTable({"familyName": family, "styleName": "Regular"})
    fb.setupOS2(usWinAscent=asc, usWinDescent=desc)
    fb.setupPost()
    fb.save(path)


def carried(ass):
    """The fonts a lyric file carries: {family: its characters}."""
    from fontTools.ttLib import TTFont
    out = {}
    part = ass.split("[Fonts]\n")[1].split("\n\n[Events]")[0] if "[Fonts]" in ass else ""
    for block in re.split(r"^fontname: .*\n", part, flags=re.M)[1:]:
        v, raw = [ord(c) - 33 for c in block.replace("\n", "")], bytearray()
        for i in range(0, len(v), 4):
            four = v[i:i + 4]
            n = sum(x << s for x, s in zip(four, (18, 12, 6, 0)))
            raw += n.to_bytes(3, "big")[:len(four) - 1]
        f = TTFont(io.BytesIO(bytes(raw)))
        out[f["name"].getDebugName(1)] = {chr(c) for c in f.getBestCmap()}
    return out


def line(t, *words, **kw):
    return dict({"words": [[t + k, t + k + 1, w] for k, w in enumerate(words)]}, **kw)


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

    def stand_ins(self):
        at = lambda n: os.path.join(F.FONT_DIR, n)
        make_font(at("NotoSansJP-Black.otf"), "Noto Sans JP Black", ASCII + "éü♪●らだ…", asc=1160, desc=288)
        make_font(at("NotoSansKR-Black.otf"), "Noto Sans KR Black", ASCII + "\ub77c\ub2e4", asc=1160, desc=288)
        make_font(at("NotoSans-Black.ttf"), "Noto Sans Black", ASCII + "éüłęğışіїйла…", asc=1124, desc=395)
        make_font(at("NotoSansArabic-Black.ttf"), "Noto Sans Arabic Blk",ASCII + R.NBSP + "لانو،ﻧﻨﻦﻟﻠﻞﺎﻮﺏ", asc=1431, desc=738)
        make_font(at("NotoSansHebrew-Black.ttf"), "Noto Sans Hebrew Black", ASCII + R.NBSP + "לה", asc=1068, desc=292)


class Songs(Fonts):
    def setUp(self):
        super().setUp()
        self.stand_ins()

    def ass(self, *lines, **kw):
        return make_ass(list(lines), title=kw.pop("title", "La"), artist=kw.pop("artist", "Da"), style=QUIET, **kw)

    def used(self, ass, style):
        """The fonts the lines of a style are set in."""
        base = re.search(rf"^Style: {style},([^,]+),", ass, re.M).group(1)
        out = set()
        for l in ass.splitlines():
            if l.startswith("Dialogue:") and f",{style}," in l:
                out |= set(re.findall(r"\\fn([^\\}]+)", l)) or {base}
        return out

    def test_a_song_the_lyric_font_can_draw(self):
        ass = self.ass(line(20, "la", "dé", "nü"), line(30, "la"))
        self.assertEqual(set(carried(ass)), {"Noto Sans JP Black"})
        self.assertEqual(self.used(ass, "Main"), {"Noto Sans JP Black"})

    def test_one_letter_it_lacks_and_all_lines_are_in_the_other_font(self):
        ass = self.ass(line(20, "la", "da"), line(30, "ła", "dę"))
        got = carried(ass)
        self.assertEqual(set(got), {"Noto Sans JP Black", "Noto Sans Black"})
        self.assertEqual(self.used(ass, "Main"), {"Noto Sans Black"})
        self.assertTrue(set("la dałę") <= got["Noto Sans Black"])
        self.assertNotIn("ğ", got["Noto Sans Black"])                     # only the characters it uses
        # the lyric font stays for the countdown's dot and the note, which the other one doesn't have
        self.assertTrue(set("♪●0123456789") <= got["Noto Sans JP Black"])
        self.assertFalse(set("lad") & got["Noto Sans JP Black"])
        for style in ("Dots", "Note"):
            self.assertIn(f"Style: {style},Noto Sans JP Black,", ass)
        # as big as before: the same pixels per em, whatever the font's box
        fs = int(re.search(r",Main,.*?\\fs(\d+)", ass).group(1))
        self.assertAlmostEqual(fs * 1000 / (1124 + 395), 68, delta=0.5)

    def test_only_the_modes_that_show_such_letters(self):
        l = line(20, "la", "la", orig="ла лі")
        self.assertNotIn("Noto Sans Black", carried(self.ass(l, mode="romaji")))
        both = self.ass(l, mode="both")
        self.assertEqual((self.used(both, "Orig"), self.used(both, "Main")), ({"Noto Sans Black"}, {"Noto Sans Black"}))

    def test_a_japanese_row_stays_in_the_lyric_font(self):
        ass = self.ass(line(20, "ła", "da", orig="らだ"), mode="both")
        self.assertEqual((self.used(ass, "Orig"), self.used(ass, "Main")), ({"Noto Sans JP Black"}, {"Noto Sans Black"}))
        self.assertTrue({"ら", "だ"} <= carried(ass)["Noto Sans JP Black"])

    def test_a_korean_line_in_a_japanese_song(self):
        ass = self.ass(line(20, "la", "da", orig="\u3089\u3060"), line(30, "la", "la", "da", orig="\ub77c \ub77c la"), mode="both")
        self.assertEqual(set(carried(ass)), {"Noto Sans JP Black", "Noto Sans KR Black"})
        a, b = [l for l in ass.splitlines() if ",Orig," in l and l.startswith("Dialogue")]
        self.assertNotIn("\\fn", a)
        self.assertEqual(b.count("{\\fnNoto Sans KR Black}\ub77c"), 2)          # its words, not the renderer's thin stand-in
        self.assertIn("{\\fnNoto Sans JP Black}{\\kf", b)                       # and the rest in the lyric font

    def test_only_the_title_needs_it(self):
        ass = self.ass(line(20, "la", "da"), artist="Dağ")
        self.assertEqual(self.used(ass, "Main"), {"Noto Sans JP Black"})
        card, = [l for l in ass.splitlines() if ",Card," in l and l.startswith("Dialogue")]
        self.assertRegex(card, r"\\fnNoto Sans JP Black\\fs\d+\\fscx\d+\}La\\N\{\\fnNoto Sans Black\\fs\d+\\fscx\d+\}Dağ$")
        self.assertEqual(carried(ass)["Noto Sans Black"], set("Dağ "))

    def test_an_accent_typed_apart(self):
        ass = self.ass(line(20, "йla", "la"))                       # и and a breve: й
        self.assertIn("йla", ass)
        self.assertNotIn("̆", ass)

    def test_letters_in_a_fancy_style(self):
        ass = self.ass(line(20, "\u2133\U0001d4ca\U0001d4c8\U0001d4be\U0001d4b8", "la\u2122"))    # "Music" in script letters
        self.assertIn("Music ", ass)
        self.assertIn("la\u2122", ass)                                        # (a sign that's no letter stays)

    def test_arabic_and_hebrew_lines(self):
        ass = self.ass(line(20, LA, NU + "،"), line(30, "la", "la"))
        got = carried(ass)
        self.assertEqual(set(got), {"Noto Sans JP Black", "Noto Sans Arabic Blk"})
        self.assertTrue(set(LA + NU + "،" + R.NBSP) <= got["Noto Sans Arabic Blk"])
        self.assertFalse(set("ad") & got["Noto Sans Arabic Blk"])
        cut = [l for l in ass.splitlines() if "\\clip" in l]
        self.assertTrue(cut and all("\\fnNoto Sans Arabic Blk" in l for l in cut))
        self.assertEqual(set(carried(self.ass(line(20, "לה", "לה")))), {"Noto Sans JP Black", "Noto Sans Hebrew Black"})

    def test_the_joined_shapes_are_there_too(self):
        """A player that shapes without HarfBuzz (ffmpeg's subtitles= filter) asks the font for them."""
        got = carried(self.ass(line(20, LA, NU)))["Noto Sans Arabic Blk"]
        self.assertTrue(set("ﻧﻨﻦﻟﻠﻞﺎﻮ") <= got)
        self.assertNotIn("ﺏ", got)                                             # (only those of the letters in the song)

    def test_brackets_are_there_both_ways(self):
        got = carried(self.ass(line(20, f"({LA}", NU)))                        # (from the right a bracket is drawn as its pair)
        self.assertTrue({"(", ")"} <= got["Noto Sans Arabic Blk"])

    def test_the_same_song_gives_the_same_file(self):
        l = line(20, "ła", LA, "da")
        a = self.ass(l)
        self.forget()
        self.assertEqual(a, self.ass(l))

    def test_words_are_measured_as_drawn(self):
        f = F.font_info(os.path.join(F.FONT_DIR, "NotoSansArabic-Black.ttf"))
        size = f.height / 10                                                   # a tenth of a pixel per unit
        self.assertAlmostEqual(f.shaped(LA + NU, size, True), 4 * 60, delta=0.5)
        self.assertAlmostEqual(f.descent + f.ascent, f.height)

    def test_other_scripts_are_measured_in_their_own_font(self):
        """A Tamil line measured with a guess came out narrower than it is drawn, and broke into a row nobody planned for."""
        from assgen import _Fonts
        ta = "கல"
        make_font(os.path.join(F.FONT_DIR, "NotoSansTamil-Regular.ttf"), "Noto Sans Tamil", ASCII + ta, width=1300, asc=1160, desc=288)
        self.forget()
        f = _Fonts([ta, "la"], "ta", True, True, [ta, "la"])
        self.assertAlmostEqual(f.width(ta, 100) / f.width("la", 100), 1300 / 600, delta=0.05)

    def test_without_the_fonts_the_lines_are_drawn_all_the_same(self):
        for n in ("NotoSans-Black.ttf", "NotoSansArabic-Black.ttf"):
            os.remove(os.path.join(F.FONT_DIR, n))
        self.forget()
        ass = self.ass(line(20, "ła", "da"), line(30, LA, NU))
        self.assertEqual(set(carried(ass)), {"Noto Sans JP Black"})
        self.assertIn(f"{LA} {NU}", ass)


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
