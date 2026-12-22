"""Where the lyric lines stand (assgen.py): two lines on screen at the same time never share a row, main lines and backing
lines, whatever they're timed like; songs whose lines leave each other time are laid out as they always were; a line keeps
its row when it can, then the finished one goes sooner and the new one shows later, then it takes the other row, and only
then one above. The words here are nonsense syllables."""
import random, re, unittest

from tests import _env  # noqa: F401  (must come first: throwaway folders)
from assgen import LEAD_MIN, LINGER_MIN, PITCH, make_ass, plan_rows  # noqa: E402

QUIET = {"cards": False, "countdown": False}
cs = lambda t: int(round(t * 100))


def line(t, end, *words, **kw):
    words = words or ("la", "da", "nu")
    step = (end - t) / len(words)
    return dict({"words": [[round(t + k * step, 3), round(t + (k + 1) * step, 3), w] for k, w in enumerate(words)]}, **kw)


def events(ass, styles=("Main", "Orig", "Kana", "Back")):
    """[{style, a, b (1/100 s), top, bottom, text}] of the lines."""
    out = []
    sec = lambda x: cs(sum(float(v) * m for v, m in zip(x.split(":"), (3600, 60, 1))))
    for l in ass.splitlines():
        p = l.split(",", 9)
        if not l.startswith("Dialogue:") or p[3] not in styles:
            continue
        y, fs = float(re.search(r"\\pos\([-\d.]+,([-\d.]+)\)", p[9]).group(1)), int(re.search(r"\\fs(\d+)", p[9]).group(1))
        out.append({"style": p[3], "a": sec(p[1]), "b": sec(p[2]), "bottom": y, "x": float(re.search(r"\\pos\(([-\d.]+)", p[9]).group(1)),
                    "top": y - fs * PITCH * (p[9].count("\\N") + 1), "text": re.sub(r"\{[^}]*\}", "", p[9]), "cut": "\\clip" in p[9]})
    return out


def shared(ev):
    """Pairs of lines on top of each other for more than a frame (a line from right to left is drawn as two halves, the
    sung one and the one to come: not a pair)."""
    ev = sorted(ev, key=lambda e: e["a"])
    halves = lambda e, f: e["cut"] and f["cut"] and (e["text"], e["bottom"], e["style"]) == (f["text"], f["bottom"], f["style"])
    return [(e, f) for i, e in enumerate(ev) for f in ev[i + 1:]
            if min(e["b"], f["b"]) - f["a"] > 1 and min(e["bottom"], f["bottom"]) - max(e["top"], f["top"]) > 12 and not halves(e, f)]


def as_before(starts, ends, leads):
    """The layout as it was before lines could overlap: rows in turns, each waiting for the one before it in its row."""
    shows, hides = [], []
    for n, (start, end) in enumerate(zip(starts, ends)):
        show = start - leads[n]
        if n >= 2:
            show = max(show, hides[n - 2] + 0.05)
        if n >= 1:
            show = max(show, starts[n - 1] - 0.2)
        shows.append(max(0.0, min(show, start)))
        free = starts[n + 2] - leads[n + 2] - 0.05 if n + 2 < len(starts) else end + 2.0
        hides.append(max(end + 0.4, min(end + 2.0, free)))
    return shows, hides, [n % 2 for n in range(len(starts))]


class Plan(unittest.TestCase):
    def plan(self, *spans, **kw):
        return plan_rows([a for a, _ in spans], [b for _, b in spans], [2.0] * len(spans), **kw)

    def test_songs_with_time_between_their_lines_are_as_they_were(self):
        rnd = random.Random(5)
        for _ in range(300):
            spans, t = [], rnd.uniform(0, 12)
            for _ in range(rnd.randint(1, 40)):
                a = max(t, spans[-2][1] + 0.72 if len(spans) > 1 else 0.0)     # (its row has been free for a moment)
                b = a + rnd.uniform(0.2, 7)
                spans.append((a, b))
                t = a + rnd.choice([0.55, 1.0, b - a + 0.55, b - a + 9])
            starts, ends = [a for a, _ in spans], [b for _, b in spans]
            leads = [rnd.choice([2.0, 3.0]) for _ in spans]
            self.assertEqual(plan_rows(starts, ends, leads), as_before(starts, ends, leads))

    def test_no_line_shows_up_only_when_its_sung(self):
        # 0.4-0.7 s after its row's last line: that one goes sooner, as with less time between them
        for gap in (0.2, 0.36, 0.41, 0.5, 0.6, 0.69, 0.75):
            shows, hides, rows = self.plan((10, 12), (12.05, 12.1), (12 + gap, 14))
            if rows[2] == 0:
                self.assertGreaterEqual(round(12 + gap - shows[2], 3), LEAD_MIN - 0.01, gap)
                self.assertGreaterEqual(shows[2], hides[0])
        # two voices that begin together show together
        shows, _, _ = self.plan((10, 12), (20, 22), (20.1, 23))
        self.assertAlmostEqual(shows[1], 18.0)
        self.assertLessEqual(shows[2] - shows[1], 0.1001)

    def test_the_row_is_kept_when_shortening_is_enough(self):
        shows, hides, rows = self.plan((10, 12), (12.1, 12.3), (12.38, 14))    # 0.38 s between the first and the third
        self.assertEqual(rows, [0, 1, 0])
        self.assertAlmostEqual(hides[0], 12 + LINGER_MIN)
        self.assertAlmostEqual(shows[2], hides[0])
        self.assertGreaterEqual(12.38 - shows[2], LEAD_MIN)

    def test_else_the_other_row(self):
        shows, hides, rows = self.plan((10, 16), (11, 13), (15, 18), (19, 20), (40, 42), (43, 44))
        self.assertEqual(rows[:4], [0, 1, 1, 0])          # the first one is still sung, the second one long done
        self.assertAlmostEqual(shows[2], 13.45)            # with time to spare: as in any row
        self.assertAlmostEqual(hides[1], 13.4)
        self.assertEqual(rows[4:], [0, 1])                 # after a break the usual turns again

    def test_and_only_then_a_row_above(self):
        shows, hides, rows = self.plan((10, 16), (11, 15), (13, 17), (18, 20), (21, 23))
        self.assertEqual(rows, [0, 1, 2, 1, 0])
        self.assertAlmostEqual(shows[2], 11.0)
        self.assertAlmostEqual(hides[2], 17.4)             # it doesn't stay long up there
        self.assertEqual(hides[1], 15.95)                  # the others stay up as ever

    def test_the_same_words_at_the_same_moment(self):
        spans = (10, 16), (15.9, 18), (15.95, 18.6), (19, 21)
        shows, hides, rows = self.plan(*spans, twins=[None, None, 1, None])
        self.assertEqual(rows, [0, 1, None, 0])            # no third row for words that are up already
        self.assertGreaterEqual(hides[1], 18.6 + 0.4)      # they stay for the voice that holds them longest

    def test_never_two_in_a_row_at_once(self):
        rnd = random.Random(7)
        for _ in range(400):
            t, spans = rnd.uniform(0, 5), []
            for _ in range(rnd.randint(2, 30)):
                spans.append((t, t + rnd.uniform(0.1, 6)))
                t += rnd.choice([0.0, 0.05, 0.3, 0.8, 2.0, 4.0])
            shows, hides, rows = self.plan(*spans)
            for i in range(len(spans)):
                self.assertLessEqual(shows[i], spans[i][0] + 1e-9)
                for j in range(i + 1, len(spans)):
                    if rows[i] == rows[j]:
                        self.assertLessEqual(cs(hides[i]), cs(shows[j]) + 1, (spans[i], spans[j]))


class Drawn(unittest.TestCase):
    def test_three_lines_at_once(self):
        ev = events(make_ass([line(10, 16, "la"), line(11, 15, "da"), line(13, 17, "nu")], embed_fonts=False, style=QUIET))
        a, b, c = (next(e for e in ev if e["text"] == t) for t in ("la", "da", "nu"))
        self.assertLess(a["bottom"], b["top"])             # upper row, lower row
        self.assertLess(c["bottom"], a["top"])             # and one above both, not at the upper row's side
        self.assertEqual((a["x"], b["x"], c["x"]), (110, 1810, 1810))
        self.assertEqual(shared(ev), [])

    def test_a_backing_line_goes_above_a_third_row(self):
        ev = events(make_ass([line(10, 16, "la"), line(11, 15, "da"), line(13, 17, "nu"), line(14, 15, "ooh", backing=True)],
                             embed_fonts=False, style=QUIET))
        self.assertEqual(shared(ev), [])
        self.assertLess(next(e for e in ev if e["style"] == "Back")["bottom"], next(e for e in ev if e["text"] == "nu")["top"] + 1)

    def back(self, *lines):
        return events(make_ass([line(5, 6), *lines], embed_fonts=False, style=QUIET), ("Back",))

    def test_backing_lines_one_after_the_other_share_a_row(self):
        a, b = self.back(line(10, 11, "ooh", backing=True), line(11.5, 12, "aah", backing=True))
        self.assertEqual(a["bottom"], b["bottom"])
        self.assertEqual((a["b"], b["a"]), (1110, 1110))   # the first goes sooner, the second shows later
        a, b = self.back(line(10, 11, "ooh", backing=True), line(13, 14, "aah", backing=True))
        self.assertEqual((a["b"], b["a"]), (1130, 1220))   # with time between them: as ever

    def test_backing_lines_at_once_get_rows(self):
        ev = self.back(line(10, 13, "ooh", backing=True), line(11, 13, "aah", backing=True), line(12, 14, "hey", backing=True))
        self.assertEqual(shared(ev), [])
        self.assertEqual([(e["a"], e["b"]) for e in ev], [(920, 1330), (1020, 1330), (1120, 1430)])   # as long as ever
        self.assertGreater(ev[0]["bottom"], ev[1]["bottom"])
        self.assertGreater(ev[1]["bottom"], ev[2]["bottom"])

    def test_the_same_backing_words_at_once_are_one_line(self):
        ev = self.back(line(10, 12, "(La", "la)", backing=True), line(10.1, 13, "(la", "la)", backing=True), line(10, 12, "(la", "la)", backing=True))
        self.assertEqual(len(ev), 1)
        self.assertEqual(ev[0]["b"], 1330)                 # the one that lasts longest
        ev = self.back(line(10, 12, "la", backing=True), line(11, 13, "la", backing=True))
        self.assertEqual(len(ev), 2)                       # an echo is a line of its own
        ev = self.back(line(10, 12, "la", backing=True, singer=1), line(10, 12, "la", backing=True, singer=2))
        self.assertEqual(len(ev), 2)                       # and so is another singer

    def test_nothing_ever_on_top_of_something_else(self):
        self.pile(random.Random(11), ["lala", "dada", "nunu", "bibi"] * 12)

    def test_nor_from_right_to_left(self):
        self.pile(random.Random(12), ["\u05dc\u05d4", "\u05d3\u05d4\u05d3\u05d4", "\u05e0\u05d5", "la"] * 12)

    def pile(self, rnd, long):
        """Random songs with lines sung at once, some of them many."""
        for n in range(90):
            t, ls = rnd.uniform(0, 5), []
            for _ in range(rnd.randint(3, 24)):
                words = rnd.choice([long[:1], long[1:3], long[:rnd.randint(3, 30)]])
                kw = {"orig": " ".join("\u043b\u0430" for _ in words)} if n % 3 == 0 else {}
                ls.append(line(t, t + rnd.uniform(0.4, 6), *words, **kw, **({"backing": True} if rnd.random() < 0.3 else {})))
                t += rnd.choice([0.0, 0.3, 0.9, 2.0, 3.0, 5.0])
            for mode in (("both", "original") if n % 3 == 0 else (None,)):
                ev = events(make_ass(ls, embed_fonts=False, style=QUIET, mode=mode))
                self.assertEqual(shared(ev), [], (n, mode))


if __name__ == "__main__":
    unittest.main()
