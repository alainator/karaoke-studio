"""Lines from right to left (rtl.py, assgen.py): Arabic and Hebrew words in the right order also next to Latin words,
numbers and brackets; each line written whole, with no tag between its words (the renderer orders and joins them), and
lit by a cut that moves from right to left; colours, syllables, countdown dots, backing lines, every display mode; and
the lines as libass really draws them (ffmpeg's, with a font whose letters are boxes: easy to count and to tell the
colour of). The words here are nonsense syllables. In the order tests CAPITALS stand for Hebrew letters."""
import os, re, shutil, subprocess, unittest

from tests import _env  # noqa: F401  (must come first: throwaway folders)
import numpy as np  # noqa: E402
import rtl as R  # noqa: E402
from assgen import make_ass  # noqa: E402
from tests import test_fonts as TF  # noqa: E402  (its made-up fonts)

LA, DA, NU, BI = "\u0644\u0627", "\u062f\u0627", "\u0646\u0648", "\u0628\u064a"   # la da nu bi, in Arabic letters
NOSHOW = {"cards": False, "countdown": False}


def he(text):
    """CAPITALS as Hebrew letters."""
    return "".join(chr(0x5d0 + ord(c) - 65) if "A" <= c <= "Z" else c for c in text)


def seen(text, rtl):
    """What stands on the screen, from left to right."""
    t = he(text)
    return "".join(text[i] for i in R.visual_order(R.levels(t, rtl)))


class Order(unittest.TestCase):
    def test_right_to_left_lines(self):
        for text, want in {"ABC DEF GHI": "IHG FED CBA",
                           "ABC, DEF!": "!FED ,CBA",               # punctuation goes with its word
                           "ABC def ghi JKL": "LKJ def ghi CBA",    # Latin words keep their own order
                           "ABC 1990 DEF": "FED 1990 CBA",          # and so do digits
                           "ABC 10 20": "20 10 CBA",
                           "ABC def 12 GHI": "IHG def 12 CBA",
                           "ABC 25% DEF": "FED 25% CBA",
                           "ABC (DEF) (ghi)": ")ghi( )FED( CBA",    # (a bracket is drawn as the other one of its pair)
                           "abc DEF": "FED abc"}.items():
            self.assertEqual(seen(text, True), want, text)

    def test_a_latin_line_with_such_words(self):
        self.assertEqual(seen("abc DEF GHI, jkl", False), "abc IHG FED, jkl")
        self.assertEqual(seen("abc def", False), "abc def")

    def test_arabic_digits_and_marks(self):
        t = LA + "\u0651 12"                                       # a doubled letter; digits after Arabic letters
        self.assertEqual(R.levels(t, True), [1, 1, 1, 1, 2, 2])
        self.assertEqual(R.levels("\u0645\u06cc\u200c\u0628", True), [1, 1, 1, 1])   # a zero-width non-joiner (Persian)

    def test_which_way_a_line_runs(self):
        self.assertTrue(R.base_rtl(f"{LA} la"))                    # by its first letter
        self.assertFalse(R.base_rtl(f"la {LA}"))
        self.assertTrue(R.base_rtl(f"(1) {LA}"))
        self.assertTrue(R.base_rtl(f"la {LA}", song_rtl=True))     # in an Arabic song always from right to left ...
        self.assertFalse(R.base_rtl("la la", song_rtl=True))       # ... unless there's no such word in it
        self.assertTrue(R.mostly_rtl([LA + DA, "la"]))
        self.assertFalse(R.mostly_rtl(["la la la", LA]))


def flat(text, rtl):
    """Every letter 10 wide, a space 6, what joins letters nothing."""
    return sum(6 if c == " " else 0 if c == R.ZWJ else 10 for c in text)


class Light(unittest.TestCase):
    def words(self, texts, t=1.0, fill="gold", at_once=False):
        return [(fill, [(k * t, (k + 1) * t, 0, len(x), at_once)]) for k, x in enumerate(texts)]

    def test_the_first_word_is_at_the_right_and_the_light_goes_left(self):
        texts = [he("AB "), he("CD "), he("EFG")]
        p = R.Placed(texts, True, flat)
        self.assertEqual(p.width, 70 + 12)
        run, = p.light(self.words(texts))
        self.assertTrue(run["rtl"])
        # each word's time takes the edge to where the next word starts (over the space), the last one's to the end
        self.assertEqual(run["path"], [(0.0, 82.0), (1.0, 56.0), (2.0, 30.0), (3.0, 0.0)])

    def test_latin_words_inside_light_from_left_to_right(self):
        texts = [he("AB "), "cd ", "ef ", he("GH")]
        p = R.Placed(texts, True, flat)                            # on screen: HG cd ef BA
        a, b, c = p.light(self.words(texts))
        self.assertEqual([a["rtl"], b["rtl"], c["rtl"]], [True, False, True])
        self.assertEqual(a["path"], [(0.0, 98.0), (1.0, 78.0)])
        self.assertEqual(b["path"], [(1.0, 26.0), (2.0, 52.0), (3.0, 72.0)])
        self.assertEqual(c["path"], [(3.0, 20.0), (4.0, 0.0)])
        self.assertLess(c["right"], b["left"] + 1e-6)              # each stretch has its own part of the line
        self.assertLess(b["right"], a["left"] + 1e-6)

    def test_another_colour_is_another_stretch(self):
        texts = [he("AB "), he("CD")]
        w = self.words(texts)
        w[1] = ("blue", w[1][1])
        a, b = R.Placed(texts, True, flat).light(w)
        self.assertEqual((a["fill"], b["fill"]), ("gold", "blue"))
        self.assertAlmostEqual(a["left"], b["right"])

    def test_a_word_sung_in_pieces(self):
        texts = [he("ABCD")]
        w = [("gold", [(0.0, 1.0, 0, 1, False), (2.0, 5.0, 1, 4, False)])]    # A in a second, a breath, BCD held
        run, = R.Placed(texts, True, flat).light(w)
        self.assertEqual(run["path"], [(0.0, 40.0), (1.0, 30.0), (2.0, 30.0), (5.0, 0.0)])

    def test_words_that_light_at_once(self):
        texts = [he("AB "), he("CD")]
        run, = R.Placed(texts, True, flat).light(self.words(texts, at_once=True))
        self.assertEqual(run["path"], [(0.0, 46.0), (0.0, 20.0), (1.0, 20.0), (1.0, 0.0)])


# ---- the .ass ----
class Ev:
    """A Dialogue line of a right-to-left row: what's written, where, and what its cut shows when."""

    def __init__(self, line):
        p = line.split(",", 9)
        sec = lambda x: sum(float(v) * m for v, m in zip(x.split(":"), (3600, 60, 1)))
        self.start, self.end, self.style, self.body = sec(p[1]), sec(p[2]), p[3], p[9]
        self.tags, self.text = re.match(r"\{([^}]*)\}(.*)$", p[9], re.S).groups()
        self.an, self.x, self.y = re.search(r"\\an(\d)\\pos\(([-\d.]+),([-\d.]+)\)", self.tags).groups()
        self.x, self.y = float(self.x), float(self.y)
        self.colour = re.search(r"\\1c(&H\w+&)", self.tags).group(1)

    def cut(self, t):
        """The part of the line shown at time t: (left, right) of its \\clip."""
        t = (t - self.start) * 1000
        box = [float(v) for v in re.search(r"\\clip\(([^)]*)\)", self.tags).group(1).split(",")]
        for a, b, to in re.findall(r"\\t\((\d+),(\d+),\\clip\(([^)]*)\)\)", self.tags):
            k = min(1.0, max(0.0, (t - float(a)) / (float(b) - float(a))))
            box = [x + (float(y) - x) * k for x, y in zip(box, to.split(","))]
        return box[0], box[2]


def sides(e):
    """Which margin a line stands at, and where its first word begins."""
    begin = float(re.findall(r"\\clip\(([^)]*)\)", e.tags)[1].split(",")[2])   # (the first step of the words to come: up to there)
    return "right" if e.x > 960 else "left", begin


def rows(ass, style="Main"):
    return [Ev(l) for l in ass.splitlines() if l.startswith("Dialogue:") and f",{style}," in l and "\\clip" in l]


def song(*lines, **kw):
    return make_ass(list(lines), embed_fonts=False, style=dict(NOSHOW, **kw.pop("style", {})), **kw)


def line(t, *words, step=0.5, **kw):
    return dict({"words": [[round(t + k * step, 3), round(t + (k + 1) * step, 3), w] for k, w in enumerate(words)]}, **kw)


class Lines(unittest.TestCase):
    def test_a_line_is_written_whole_and_lit_from_the_right(self):
        ass = song(line(10, LA, DA + "\u060c", NU, BI))
        coming, sung = rows(ass)
        want = f"{LA} {DA}\u060c {NU} {BI}"
        for e in (coming, sung):
            self.assertEqual(e.text.strip(R.NBSP), R.RLE + want + R.PDF)       # in reading order, no tag inside
            self.assertTrue(e.text.startswith(R.END) and e.text.endswith(R.END))
            self.assertEqual((e.an, e.y, e.x), ("2", coming.y, coming.x))
            self.assertIn("\\q2", e.tags)
        self.assertNotIn("\\k", coming.body + sung.body)
        self.assertEqual((coming.colour, sung.colour), ("&HFFFFFF&", "&H00D7FF&"))
        self.assertEqual((coming.start, coming.end, sung.start), (8.0, 12.0, 10.0))   # to come until the last word is sung
        self.assertEqual(coming.cut(9), (0.0, 1920.0))
        self.assertEqual(sung.cut(10), (1810.0, 1920.0))                        # it starts at the line's right end
        self.assertAlmostEqual(coming.cut(10.002)[1], 1810, delta=1)
        edges = [sung.cut(10 + k / 10)[0] for k in range(1, 20)]
        self.assertEqual(edges, sorted(edges, reverse=True))
        self.assertGreater(edges[0], edges[-1] + 100)
        for k in range(1, 20):                                                  # the two halves meet at the edge
            self.assertAlmostEqual(coming.cut(10 + k / 10)[1], sung.cut(10 + k / 10)[0], delta=1.0)
        self.assertEqual(sung.cut(12.5), (0.0, 1920.0))                         # all of it sung

    def test_mixed_with_latin_words(self):
        ass = song(line(10, LA, "love", "you", DA), line(20, LA, NU, DA))
        e = [x for x in rows(ass) if x.start < 18 and x.colour != "&HFFFFFF&"]
        self.assertEqual(len(e), 3)                                             # right to left, left to right, right to left
        self.assertTrue(all(x.text.strip(R.NBSP) == R.RLE + f"{LA} love you {DA}" + R.PDF for x in e))
        self.assertEqual([x.start for x in e], [10.0, 10.5, 11.5])
        a, b = e[1].cut(10.7), e[1].cut(11.2)
        self.assertEqual(a[0], b[0])
        self.assertLess(a[1], b[1])                                             # the Latin words: the edge goes right

    def test_a_latin_song_with_such_a_line(self):
        ass = song(line(10, "la", "la", LA, DA), line(20, "la", "da", "la", "da", "la"), line(30, "nu", "nu", "nu", "nu"))
        e = rows(ass)
        self.assertEqual({x.text.strip(R.NBSP) for x in e}, {f"la la {LA} {DA}"})      # it runs from left to right
        self.assertTrue(all(x.x < 960 for x in e))
        self.assertEqual(ass.count("\\kf"), 9)                                         # the other lines are as ever

    def test_rows_start_at_the_right(self):
        ass = song(line(10, LA, DA), line(13, NU, BI), line(16, LA, NU))
        first = {}
        for e in rows(ass):
            first.setdefault(e.text, e)
        a, b, c = first.values()
        for x in (a, b, c):
            self.assertTrue(0 < x.x < 1920)
        self.assertEqual(sides(a), ("right", 1810))    # the upper row starts at the right margin
        self.assertEqual(sides(b)[0], "left")          # the lower one ends at the left one
        self.assertEqual(sides(c), ("right", 1810))
        self.assertEqual(a.y, c.y)
        self.assertGreater(b.y, a.y + 80)

    def test_countdown_dots_at_the_right_end(self):
        ass = song(line(10, LA, DA, NU), style={"countdown": True})
        dots = [l for l in ass.splitlines() if ",Dots," in l]
        self.assertEqual(len(dots), 4)
        self.assertTrue(all("\\an3\\pos(1810," in l for l in dots))

    def test_singers(self):
        a, b = song(line(10, LA, DA, singer=2)).splitlines()[-2:]
        self.assertIn("\\1c&HFFB43C&", b)
        two = line(10, LA, DA, NU, BI, singer=2)
        two["wwho"] = [None, None, {"singer": 3}, {"singer": 3}]
        sung = [e for e in rows(song(two)) if e.colour != "&HFFFFFF&"]
        self.assertEqual([e.colour for e in sung], ["&HFFB43C&", "&H78E678&"])
        self.assertEqual(sung[1].cut(13)[1], sung[0].cut(13)[0])                # each has its own part of the line

    def test_a_word_in_pieces_stays_one_word(self):
        l = line(10, LA, DA + NU, BI, step=2.0)
        l["syl"] = [None, [[12.0, 12.3, DA], [13.0, 14.0, NU]], None]
        sung = rows(song(l))[-1]
        self.assertIn(f" {DA}{NU} ", sung.text)
        at = lambda t: sung.cut(t)[0]
        self.assertGreater(at(12.0), at(12.3) + 5)
        self.assertAlmostEqual(at(12.4), at(12.9), delta=1)                     # a breath between the pieces: it waits
        self.assertGreater(at(13.1), at(13.9) + 5)

    def test_words_at_once(self):
        sung = rows(song(line(10, LA, DA, NU), style={"sweep": False}))[-1]
        self.assertAlmostEqual(sung.cut(10.05)[0], sung.cut(10.45)[0])
        self.assertGreater(sung.cut(10.45)[0], sung.cut(10.55)[0] + 5)

    def test_backing_line(self):
        ass = song(line(10, "la", "la", "la", "la"), line(11, f"({LA}", f"{DA})", backing=True))
        e = rows(ass, "Back")
        self.assertEqual(len(e), 2)
        self.assertIn(f"({LA} {DA})", e[0].text)
        self.assertIn("\\i0", e[0].tags)
        self.assertLess(e[0].y, 900)
        faint = rows(song(line(11, LA, DA, backing=True), backing_faint=True), "Back")
        self.assertTrue(all("\\alpha&H80&" in x.tags for x in faint))

    def test_a_long_line_is_broken(self):
        e = rows(song(line(10, *([LA + DA + NU + BI + LA + DA] * 14))))
        self.assertGreater(len({x.y for x in e}), 1)
        by = sorted({(x.start, x.y) for x in e if x.colour != "&HFFFFFF&"})     # one line of it after the other
        self.assertEqual([y for _, y in by], sorted(y for _, y in by))

    def test_every_mode_of_a_romanized_song(self):
        l = line(10, "la", "da", "nu", orig=f"{LA} {DA} {NU}")
        m = line(20, "bi", "la", orig=f"{BI} {LA}")
        whole = R.RLE + f"{LA} {DA} {NU}" + R.PDF
        for mode in ("both", "both_original", "original"):
            ass = song(l, m, mode=mode)
            orig = rows(ass, "Orig")
            self.assertEqual(orig[0].text.strip(R.NBSP), whole, mode)
            self.assertEqual(rows(ass), [], mode)                               # the romanized row is an ordinary one
            self.assertEqual(ass.count(",Main,,"), 0 if mode == "original" else 2, mode)
            # in the original mode the upper row starts at the right; next to a romanized row it keeps to its side
            self.assertEqual(sides(orig[0])[0], "right" if mode == "original" else "left", mode)
        self.assertNotIn(R.RLE, song(l, m, mode="romaji"))

    def test_other_songs_have_none_of_it(self):
        ass = song(line(10, "la", "da"), line(13, "\u043b\u0430", "\u0434\u0430"))
        self.assertNotIn("\\clip", ass)
        self.assertNotIn(R.NBSP, ass)

    def test_direction_marks_someone_typed(self):
        e = rows(song(line(10, "\u200f" + LA, DA + "\u200e")))
        self.assertEqual(e[0].text.strip(R.NBSP), R.RLE + f"{LA} {DA}" + R.PDF)


HAS_ASS = bool(shutil.which("ffmpeg")) and " ass " in subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True).stdout


@unittest.skipUnless(HAS_ASS, "needs an ffmpeg with libass")
class Drawn(TF.Fonts):
    """The same, as libass draws it."""

    def setUp(self):
        super().setUp()
        self.stand_ins()

    def letters(self, ass, t, size=(960, 540)):
        """The letters on screen at time t, from left to right, as words: [[colour of each letter]], a letter being
        "gold", "white" or "half"."""
        path = os.path.join(_env.ROOT, "drawn.ass")
        open(path, "w", encoding="utf-8").write(ass)
        w, h = size
        raw = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color=c=0x404040:s={w}x{h}:r=1000:d=0.001",
                              "-vf", f"setpts=PTS+{t}/TB,ass=f={path}", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                             capture_output=True, check=True).stdout
        a = np.frombuffer(raw, np.uint8).reshape(h, w, 3).astype(int)
        gold = ((a[..., 0] > 200) & (a[..., 2] < 90)).sum(axis=0)
        white = (a.min(axis=2) > 200).sum(axis=0)
        ink, out, x = gold + white > 3, [], 0
        while x < w:                                    # a letter: columns with ink next to each other
            if not ink[x]:
                x += 1
                continue
            x0 = x
            while x < w and ink[x]:
                x += 1
            if x - x0 > 4:
                g, v = gold[x0 + 1:x - 1].sum(), white[x0 + 1:x - 1].sum()
                out.append((x0, x, "gold" if v < 0.1 * g else "white" if g < 0.1 * v else "half"))
        words = []
        for k, (x0, x1, c) in enumerate(out):           # a gap of half a letter or more: another word
            if not k or x0 - out[k - 1][1] > 0.5 * (x1 - x0):
                words.append([])
            words[-1].append(c)
        return words

    def ass(self, *lines, **kw):
        return make_ass(list(lines), style=dict(NOSHOW, font="heavy"), **kw)

    A, B, C = "\u0644", "\u0646\u0648\u0627", "\u0627\u0644\u0648\u0646\u0627"     # one letter, three and five

    def test_words_from_right_to_left(self):
        ass = self.ass(line(10, self.A, self.B, self.C, step=1.0))
        count = lambda t: [len(w) for w in self.letters(ass, t)]
        self.assertEqual(count(9), [5, 3, 1])                                   # the first word at the right
        self.assertEqual(self.letters(ass, 9), [["white"] * 5, ["white"] * 3, ["white"]])
        self.assertEqual(self.letters(ass, 11.0), [["white"] * 5, ["white"] * 3, ["gold"]])
        # one and a half of the second word's letters (its time covers the space after it, as wide as a letter, too)
        self.assertEqual(self.letters(ass, 11.375), [["white"] * 5, ["white", "half", "gold"], ["gold"]])
        self.assertEqual(self.letters(ass, 12.0), [["white"] * 5, ["gold"] * 3, ["gold"]])
        self.assertEqual(self.letters(ass, 13.2), [["gold"] * 5, ["gold"] * 3, ["gold"]])

    def test_a_latin_word_in_the_line(self):
        ass = self.ass(line(10, self.A, "love", self.B, step=1.0))
        self.assertEqual(self.letters(ass, 11.5), [["white"] * 3, ["gold", "gold", "white", "white"], ["gold"]])
        self.assertEqual(self.letters(ass, 12.99)[0][1:], ["gold", "gold"])

    def test_a_comma_goes_with_its_word(self):
        self.assertEqual([len(w) for w in self.letters(self.ass(line(10, self.A + "\u060c", self.B)), 9)], [3, 2])

    def test_a_hebrew_and_a_latin_line(self):
        la, da = "\u05dc", "\u05d4\u05dc\u05d4"
        self.assertEqual(self.letters(self.ass(line(10, la, da, step=1.0)), 11), [["white"] * 3, ["gold"]])
        self.assertEqual(self.letters(self.ass(line(10, "l", "ada", step=1.0)), 11), [["gold"], ["white"] * 3])

    def test_narrow_and_wide_videos(self):                                      # (the light has to know how wide letters get)
        for size in ((720, 540), (960, 400), (640, 360)):
            got = self.letters(self.ass(line(10, self.A, self.B, self.C, step=1.0), video_size=size), 12.0, size)
            self.assertEqual(got, [["white"] * 5, ["gold"] * 3, ["gold"]], size)


if __name__ == "__main__":
    unittest.main()
