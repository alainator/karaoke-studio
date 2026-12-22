"""Word fit (wordfit.py): a line that was moved, stretched, copied or typed in gets its words back on the singing when it's
saved with "fit"; a person's line keeps its start and end; hand-timed words and unsure lines stay as they are. The aligner
is a stand-in (tests/fake_wordscore.py): no model, no GPU."""
import contextlib, importlib.machinery, importlib.util, io, os, subprocess, sys, threading, time, unittest
from unittest import mock

from tests import _env  # noqa: F401  (must come first: throwaway folders)
from tests.test_agents import api, make_song
from assgen import save_lines  # noqa: E402
import app as A  # noqa: E402
import wordfit as F  # noqa: E402
import wordscore  # noqa: E402

_loader = importlib.machinery.SourceFileLoader("ks_tool_fit", os.path.join(os.path.dirname(_env.HERE), "tools", "ks"))
ks = importlib.util.module_from_spec(importlib.util.spec_from_loader("ks_tool_fit", _loader))
_loader.exec_module(ks)

KS, ME = {"User-Agent": "ks/2.0"}, {"X-authentik-username": "alex"}
W = lambda *t: [[a, b, w] for a, b, w in t]
AT = lambda *t: [None if x is None else (x[0], x[1], x[2] if len(x) > 2 else 0.5, x[3] if len(x) > 3 else 3) for x in t]
SONG = W((10.0, 10.4, "never"), (10.5, 10.9, "gonna"), (11.0, 11.3, "tell"), (11.5, 12.0, "you"))


def shifted(ws, d=0.0, k=1.0):
    a = ws[0][0]
    return [[a + d + (x - a) * k, a + d + (y - a) * k, t] for x, y, t in ws]


class WhichLines(unittest.TestCase):
    def pick(self, old, new):
        L = lambda x: x if isinstance(x, dict) else {"words": x}
        return F.to_fit([L(x) for x in old], [L(x) for x in new])

    def test_moved_and_stretched(self):
        other = W((20.0, 20.5, "stay"), (20.6, 21.0, "here"))
        self.assertEqual(self.pick([SONG, other], [shifted(SONG, 1.2), other]), [0])
        self.assertEqual(self.pick([SONG, other], [SONG, shifted(other, 0, 1.6)]), [1])
        self.assertEqual(self.pick([SONG], [shifted(SONG, 0.1)]), [])                  # a nudge
        self.assertEqual(self.pick([SONG], [SONG]), [])

    def test_only_the_last_note_pulled(self):
        self.assertEqual(self.pick([SONG], [SONG[:3] + [[11.5, 14.0, "you"]]]), [])

    def test_words_timed_by_hand_stay(self):
        hand = [[12.0, 12.4, "never"], [13.1, 13.3, "gonna"], [13.4, 13.6, "tell"], [13.7, 14.6, "you"]]
        self.assertEqual(self.pick([SONG], [hand]), [])
        self.assertEqual(self.pick([SONG], [SONG, hand]), [])                          # added with its own word times

    def test_a_two_word_line(self):
        two = W((10.0, 10.8, "Hey"), (11.0, 12.0, "Jude"))
        self.assertEqual(self.pick([two], [shifted(two, 3)]), [0])
        self.assertEqual(self.pick([two], [shifted(two, 0, 1.5)]), [0])
        self.assertEqual(self.pick([two], [[two[0], [11.4, 13.0, "Jude"]]]), [])       # its second word was dragged, and its end

    def test_pieces_of_a_word_timed_by_hand(self):
        old = {"words": SONG, "syl": [None, [[10.5, 10.7, "gon"], [10.7, 10.9, "na"]], None, None]}
        new = {"words": shifted(SONG, 5), "syl": [None, [[15.5, 15.7, "gon"], [15.7, 15.9, "na"]], None, None]}
        F.mark_timed([old], [new])
        self.assertEqual((new["timed"], F.to_fit([old], [new])), (False, [0]))         # they followed their word
        new = {"words": shifted(SONG, 5), "syl": [None, [[15.5, 15.6, "gon"], [15.6, 15.9, "na"]], None, None]}
        F.mark_timed([old], [new])
        self.assertEqual((new["timed"], F.to_fit([old], [new])), (True, []))

    def test_copied_and_typed_in(self):
        self.assertEqual(self.pick([SONG], [SONG, shifted(SONG, 30)]), [1])
        typed = F.spread(["brand", "new", "line"], 40.0, 42.0)
        self.assertEqual(self.pick([SONG], [SONG, typed]), [1])

    def test_repeats_moved_past_each_other(self):
        a, b = shifted(SONG, 0), shifted(SONG, 20)
        self.assertEqual(self.pick([a, b], [b, shifted(SONG, 33)]), [1])

    def test_a_long_last_word_typed_in(self):
        typed = F.spread(["a", "line", "with", "aaaaaaaaaaaaaaaaaaaaaaaaaah"], 40.0, 47.0)
        self.assertTrue(F.laid_out(typed))
        self.assertEqual(self.pick([SONG], [SONG, typed]), [1])

    def test_moved_and_respelled_or_split_in_one_save(self):
        line = W((10.0, 10.4, "never"), (10.5, 10.9, "gona"), (11.0, 11.3, "tell"), (11.5, 12.0, "you"), (12.2, 12.6, "why"))
        fixed = [[a, b, "gonna" if w == "gona" else w] for a, b, w in shifted(line, 2)]
        self.assertEqual(self.pick([line], [fixed]), [0])
        self.assertEqual(self.pick([line], [[[a, b, "gonna" if w == "gona" else w] for a, b, w in line]]), [])   # only the spelling
        self.assertEqual(self.pick([line], [line[:3], line[3:]]), [])                  # only split
        self.assertEqual(self.pick([line], [line[:3], shifted(line[3:], 4)]), [1])     # its second half moved as well
        a, b = line[:2], line[2:]
        self.assertEqual(self.pick([a, b], [a + b]), [])                               # only joined

    def test_a_moved_repeat_isnt_its_deleted_twin(self):
        one = shifted(SONG)
        two = [[30.0, 30.6, "never"], [31.0, 31.2, "gonna"], [31.3, 31.9, "tell"], [32.6, 33.0, "you"]]
        new = [{"words": shifted(two, 4)}]
        F.mark_timed([{"words": one}, {"words": two}], new)
        self.assertFalse(new[0]["timed"])
        self.assertEqual(self.pick([one, two], [shifted(two, 4)]), [0])

    def test_not_backing_nor_single_words(self):
        self.assertEqual(self.pick([{"words": SONG, "backing": True}], [{"words": shifted(SONG, 2), "backing": True}]), [])
        self.assertEqual(self.pick([W((1.0, 2.0, "hey"))], [W((5.0, 6.0, "hey"))]), [])


class Fit(unittest.TestCase):
    def test_words_go_where_they_are_sung(self):
        now = W((20.0, 20.8, "never"), (20.9, 21.7, "gonna"), (21.8, 22.4, "tell"), (22.6, 23.4, "you"))
        f = F.fit(now, AT((20.05, 20.3), (20.4, 20.6), (20.7, 21.0), (21.2, 21.5)))
        self.assertEqual([w[0] for w in f], [20.0, 20.4, 20.7, 21.2])                  # the line keeps its start
        self.assertEqual(f[-1][1], 23.4)                                              # ... and its end
        self.assertEqual([w[2] for w in f], ["never", "gonna", "tell", "you"])
        self.assertTrue(all(a[1] <= b[0] for a, b in zip(f, f[1:])))

    def test_left_alone(self):
        now = shifted(SONG)
        self.assertIsNone(F.fit(now, AT((10.0, 10.4), (10.52, 10.9), (11.03, 11.3), (11.5, 12.0))))     # there already
        self.assertIsNone(F.fit(now, AT((10.0, 10.4, .05), (10.9, 11, .05), (11.2, 11.3, .06), (11.6, 12, .05))))   # unsure
        self.assertIsNone(F.fit(now, AT(None, None, (11.4, 11.5), None)))
        self.assertIsNone(F.fit(now, AT((10.0, 10.4), (11.4, 11.45), (11.41, 11.44), (11.42, 11.5))))   # no room between them
        slow = shifted(SONG, 0, 5)
        good = AT((10.0, 12, .25), (14, 15, .25), (16, 17, .25), (18, 20, .25))
        self.assertIsNone(F.fit(slow, good))                                          # held notes: a higher score, please
        self.assertIsNotNone(F.fit(slow, [x[:2] + (0.4, 3) for x in good]))

    def test_an_agents_line_may_move_as_a_whole(self):
        now = shifted(SONG)
        sung = AT(*[(w[0] + 0.3, w[1] + 0.3) for w in SONG])
        self.assertEqual(F.fit(now, sung)[0][0], 10.0)
        f = F.fit(now, sung, free=True)
        self.assertEqual([w[0] for w in f], [10.3, 10.8, 11.3, 11.8])
        self.assertGreaterEqual(f[-1][1], 12.3)
        far = AT(*[(w[0] + 0.9, w[1] + 0.9) for w in SONG])
        self.assertTrue((F.fit(now, far, free=True) or now)[0][0] == 10.0)

    def test_much_later_needs_its_own_score(self):
        now = W((10.0, 10.4, "lovely"), (10.6, 11.0, "day"), (15.0, 15.4, "again"))
        sure, unsure = AT((10.0, 10.4), (12.0, 12.3, .5), (15.0, 15.4)), AT((10.0, 10.4), (12.0, 12.3, .12), (15.0, 15.4))
        self.assertEqual(F.fit(now, sure, lang="en")[1][0], 12.0)
        self.assertIsNone(F.fit(now, unsure, lang="en"))

    def test_held_notes(self):
        voice = lambda a, b: 1.0
        now = W((10.0, 10.3, "And"), (11.0, 11.5, "I"), (13.0, 13.4, "will"), (13.6, 14.0, "go"))
        sp = AT((10.0, 10.3), (12.7, 12.72, .3), (13.0, 13.3), (13.6, 13.8))           # "I" heard at the end of its long note
        f = F.fit(now, sp, loud=voice, lang="en")
        self.assertAlmostEqual(f[1][0], 10.32)                                         # nobody holds a d: it's the "I"
        now2 = [[a, b, t] for (a, b, _), t in zip(now, ("la", "I", "will", "go"))]
        self.assertAlmostEqual(F.fit(now2, sp, loud=voice, lang="en")[1][0], 12.7)     # "la----" goes on
        self.assertAlmostEqual(F.fit(now, sp, loud=lambda a, b: 0.1, lang="en")[1][0], 12.7)   # silence between them
        sure = AT((10.0, 10.3), (12.7, 12.9, .6), (13.0, 13.3), (13.6, 13.8))
        self.assertAlmostEqual(F.fit(now, sure, loud=voice, lang="en")[1][0], 12.7)    # clearly heard there
        now3 = [[a, b, t] for (a, b, _), t in zip(now, ("touched", "till", "the", "end"))]
        self.assertAlmostEqual(F.fit(now3, sp, loud=voice, lang="en")[1][0], 12.7)     # "tou-----ched till": no long note in a t

    def test_words_already_in_place_stay(self):
        """Whatever the rules say about held notes and edges: every word it's sure about is where it's sung."""
        now = W((10.0, 10.3, "And"), (12.7, 12.9, "I"), (13.0, 13.4, "will"), (13.6, 14.0, "go"))
        self.assertIsNone(F.fit(now, AT((10.0, 10.3), (12.7, 12.72, .3), (13.0, 13.3), (13.6, 13.8)), loud=lambda a, b: 1.0, lang="en"))
        quick = W((10.0, 10.02, "I"), (10.03, 10.4, "know"), (10.6, 11.0, "you"))
        self.assertIsNone(F.fit(quick, AT((10.0, 10.02), (10.03, 10.3), (10.6, 10.9))))

    def test_words_at_the_edge_of_the_line(self):
        now = W((10.0, 10.5, "I"), (11.0, 11.5, "know"), (12.0, 12.5, "you"), (13.0, 14.0, "do"))
        f = F.fit(now, AT((10.0, 10.02), (10.03, 10.4), (10.6, 10.9), (13.1, 13.4)))
        self.assertTrue(10.03 <= f[1][0] <= 10.06, f)                                  # not thrown into the middle
        f = F.fit(now, AT((10.0, 10.3), (10.5, 10.9), (11.2, 11.5), (13.99, 14.02)))
        self.assertAlmostEqual(f[3][0], 13.95)
        f = F.fit(now, AT((9.6, 9.7), (9.7, 9.75), (11.2, 11.5), (13.1, 13.4)))        # 0.3 s before the line: that isn't it
        self.assertTrue(10.2 < f[1][0] < 11.1, f)

    def test_endings_nobody_holds(self):
        for w in ("And", "but,", "love", "always", "with"):
            self.assertTrue(F.cant_be_held(w, "en"), w)
        for w in ("I", "you", "la", "me", "the", "will", "Zindagi", "walking"):
            self.assertFalse(F.cant_be_held(w, "en"), w)
        self.assertFalse(F.cant_be_held("kaze", "ja"))                                 # that e is sung
        for w, y in (("I", 1), ("Why", 1), ("you", 1), ("love", 1), ("ooh", 1), ("till", 0), ("be", 0), ("what", 0), ("that", 0)):
            self.assertEqual(F.starts_held(w), bool(y), w)

    def test_a_word_it_cant_place_goes_between_its_neighbours(self):
        now = shifted(SONG, 0, 1.0)
        f = F.fit(now, AT((10.0, 10.1), None, (10.5, 10.7), (10.9, 11.2)))
        self.assertTrue(10.05 < f[1][0] < 10.45, f)

    def test_consensus(self):
        c = F.consensus([[[1.0, 1.2, .4]], [[1.06, 1.3, .6]], [[3.0, 3.1, .9]]])
        self.assertEqual((round(c[0][0], 2), c[0][3]), (1.03, 2))
        self.assertEqual(F.consensus([[None], [None]]), [None])
        self.assertEqual(F.consensus([None, None]), [])

    def test_report_says_what_a_person_would_hear(self):
        r = F.report(SONG, AT((10, 10.4), (10.5, 10.9), (11.4, 11.6), (11.5, 12)))
        self.assertEqual((r["off"], r["most"], r["shift"]), (True, 0.4, 0.0))
        self.assertFalse(F.report(SONG, AT(*[(w[0] + .1, w[1]) for w in SONG]))["off"])
        self.assertTrue(F.report(SONG, AT(*[(w[0] + .25, w[1]) for w in SONG]))["off"])
        self.assertFalse(F.report(SONG, AT((13, 14, .02), (15, 16, .02), (17, 18, .02), (18, 19, .02)))["off"])


def tone(path, spans, total=40.0):
    """A song whose vocals are 0.2 s tones where its words are sung."""
    on = "+".join(f"between(t,{a},{b})" for a, b in spans)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=16000:duration={total}",
                    "-af", f"volume='0.9*({on})':eval=frame", "-ac", "1", "-c:a", "aac", "-b:a", "96k", path], check=True)


class Song(unittest.TestCase):
    """A song whose first line is sung at 20.0-21.8, over the stand-in aligner."""
    def setUp(self):
        self.jid = make_song([{"words": [list(w) for w in SONG]}, {"words": W((30.0, 31.0, "last"))}])
        self.sung = [(20.0, 20.2), (20.4, 20.54), (20.64, 20.9), (21.4, 21.8)]           # where the line really is
        tone(A.job_path(self.jid, "vocals.m4a"), self.sung)
        fake = os.path.join(_env.HERE, "fake_wordscore.py")
        real = wordscore.Worker
        self.dev = mock.patch.object(A, "fit_device", lambda: "cpu")
        self.wrk = mock.patch.object(A.wordscore, "Worker", lambda cmd, dev, keep: real([sys.executable, fake], dev, keep))
        self.dev.start(), self.wrk.start()

    def tearDown(self):
        w, A._fitter[0] = A._fitter[0], None
        if w is not None:
            w.stop()
        self.dev.stop(), self.wrk.stop()

    def lines(self):
        return api("GET", f"/api/jobs/{self.jid}/lines")[2]["lines"]

    def save(self, words, headers=ME, **kw):
        ls = self.lines()
        ls[0]["words"] = words
        st, _, b = api("POST", f"/api/jobs/{self.jid}/lines", {"lines": ls, "fit": True, **kw}, headers=headers)
        self.assertEqual(st, 200, b)
        return b

    def near(self, words, want):
        self.assertTrue(all(abs(w[0] - t) < 0.06 for w, t in zip(words, want)), (words, want))


class Saving(Song):
    """POST /lines with fit, end to end."""
    def test_a_person_moves_a_line(self):
        b = self.save(shifted(SONG, 10.0))                                             # to 20.0-22.0, words as before
        self.assertEqual([x["line"] for x in b["fit"]["lines"]], [1])
        w = self.lines()[0]["words"]
        self.near(w, [20.0, 20.4, 20.64, 21.4])
        self.assertEqual((w[0][0], w[-1][1]), (20.0, 22.0))                            # where they put it
        self.assertIn("words re-timed in 1 line", api("GET", f"/api/jobs/{self.jid}/history")[2]["history"][0]["what"])
        self.assertEqual(api("POST", f"/api/jobs/{self.jid}/lines/undo", {}, headers=ME)[0], 200)
        self.assertEqual(self.lines()[0]["words"][1][0], 10.5)

    def test_without_fit_nothing_changes(self):
        ls = self.lines()
        ls[0]["words"] = shifted(SONG, 10.0)
        st, _, b = api("POST", f"/api/jobs/{self.jid}/lines", {"lines": ls}, headers=ME)
        self.assertEqual((st, "fit" in b, self.lines()[0]["words"][1][0]), (200, False, 20.5))

    def test_ks_line_may_shift_and_the_card_has_the_final_words(self):
        self.save(shifted(SONG, 9.7), headers=KS)                                      # 0.3 s early as a whole
        w = self.lines()[0]["words"]
        self.near(w, [20.0, 20.4, 20.64, 21.4])
        it = next(x for x in api("GET", "/api/reviews?state=open")[2]["items"] if x["job"] == self.jid)
        self.assertEqual([o["words"][1][0] for o in it["options"]], [10.5, w[1][0]])

    def test_listening_fails_but_the_edit_is_saved(self):
        with mock.patch.object(A, "_fit_hear", side_effect=RuntimeError("no")):
            b = self.save(shifted(SONG, 10.0))
        self.assertTrue(b["fit"]["error"])
        self.assertEqual(self.lines()[0]["words"][1][0], 20.5)

    def test_the_aligner_is_kept_and_replaced_when_it_ended(self):
        self.save(shifted(SONG, 10.0))
        w = A._fitter[0]
        self.assertTrue(w.alive())
        w.p.kill(), w.p.wait()
        self.save(shifted(self.lines()[0]["words"], 0, 1.3))                          # stretched: it listens again
        self.assertIsNot(A._fitter[0], w)
        A.fit_release()                                                                # on the CPU it doesn't hold the card
        self.assertTrue(A._fitter[0].alive())

    def test_the_songs_offset_counts(self):
        job = A.load(self.jid)
        job["offset"] = 1.0
        A.save(self.jid, job)
        self.save(shifted(SONG, 9.0))                                                  # shown (and sung) from 20.0
        self.near(self.lines()[0]["words"], [19.0, 19.4, 19.64, 20.4])

    def test_one_line_in_the_editor(self):
        st, _, b = api("POST", f"/api/jobs/{self.jid}/fit", {"words": shifted(SONG, 10.0)}, headers=ME)
        self.assertEqual((st, b["sure"]), (200, True))
        self.near(b["words"], [20.0, 20.4, 20.64, 21.4])
        self.assertEqual(self.lines()[0]["words"][0][0], 10.0)                         # nothing saved
        os.remove(A.job_path(self.jid, "vocals.m4a"))
        self.assertEqual(api("POST", f"/api/jobs/{self.jid}/fit", {"words": SONG}, headers=ME)[0], 404)

    def test_agents_ask_how_the_words_sit(self):
        ls = self.lines()
        ls[0]["words"] = shifted(SONG, 10.0)
        api("POST", f"/api/jobs/{self.jid}/lines", {"lines": ls}, headers=ME)
        st, _, b = api("GET", f"/api/jobs/{self.jid}/agent/words?lines=1", headers=KS)
        self.assertEqual(st, 200, b)
        x, = b["lines"]
        self.assertEqual((x["line"], x["off"], x["sure"]), (1, True, True))
        self.near(x["fit"], [20.0, 20.4, 20.64, 21.4])
        self.assertEqual(api("GET", f"/api/jobs/{self.jid}/agent/words?lines=9", headers=KS)[0], 400)
        for bad in ("x", "0", "2-1", "1-9999999999", "-5"):                            # (a huge range used to fill the memory)
            self.assertEqual(api("GET", f"/api/jobs/{self.jid}/agent/words?lines={bad}", headers=KS)[0], 400, bad)


class WhileItListens(Song):
    """The edit is saved before the listening; whatever happens to the song meanwhile stays."""
    def setUp(self):
        super().setUp()
        self.hold, self.inside, self.real = threading.Event(), threading.Event(), A._fit_hear

        def slow(audio, stretches):
            self.inside.set()
            self.hold.wait(20)
            return self.real(audio, stretches)
        self.slow = mock.patch.object(A, "_fit_hear", slow)
        self.slow.start()

    def tearDown(self):
        self.hold.set()
        for f in list(A._fits.values()):
            f["done"].wait(20)
        self.slow.stop()
        super().tearDown()

    def begin(self, words=None, headers=ME, lines=None):
        """A save that is still listening -> its token."""
        self.inside.clear()
        ls = lines or self.lines()
        if words:
            ls[0]["words"] = words
        st, _, b = api("POST", f"/api/jobs/{self.jid}/lines", {"lines": ls, "fit": True, "wait": False}, headers=headers)
        self.assertEqual(st, 200, b)
        self.assertTrue(b["fitting"])
        self.assertTrue(self.inside.wait(20))
        return b["fitting"]

    def end(self, token):
        self.hold.set()
        st, _, b = api("GET", f"/api/jobs/{self.jid}/fitted/{token}")
        self.assertEqual((st, b.get("running")), (200, None), b)
        return b["fit"]

    def test_saved_first_fitted_after(self):
        t = self.begin(shifted(SONG, 10.0))
        self.assertEqual([w[0] for w in self.lines()[0]["words"]], [20.0, 20.5, 21.0, 21.5])   # there already
        f = self.end(t)
        self.assertEqual((len(f["lines"]), f["changed"], f["lines"][0]["line"]), (1, 0, 1))
        self.assertEqual(f["lines"][0]["was"], shifted(SONG, 10.0))
        self.near(self.lines()[0]["words"], [20.0, 20.4, 20.64, 21.4])
        self.assertEqual(self.lines()[0]["words"], f["lines"][0]["words"])
        h = api("GET", f"/api/jobs/{self.jid}/history")[2]
        self.assertEqual(len(h["history"]), 1)                                         # one step to undo
        self.assertIn("words re-timed in 1 line", h["history"][0]["what"])
        self.assertIn("words re-timed in 1 line", h["last_edit"]["what"])
        self.assertEqual(api("GET", f"/api/jobs/{self.jid}/fitted/nope")[0], 404)

    def test_another_edit_meanwhile_stays(self):
        t = self.begin(shifted(SONG, 10.0))
        ls = self.lines()
        ls[1]["words"][0][2] = "changed"
        self.assertEqual(api("POST", f"/api/jobs/{self.jid}/lines", {"lines": ls}, headers=KS)[0], 200)
        self.end(t)
        self.assertEqual(self.lines()[1]["words"][0][2], "changed")
        self.near(self.lines()[0]["words"], [20.0, 20.4, 20.64, 21.4])
        api("POST", f"/api/jobs/{self.jid}/lines/undo", {}, headers=ME)                # that edit goes, the fit stays
        self.assertEqual(self.lines()[1]["words"][0][2], "last")
        self.near(self.lines()[0]["words"], [20.0, 20.4, 20.64, 21.4])
        api("POST", f"/api/jobs/{self.jid}/lines/undo", {}, headers=ME)
        self.assertEqual(self.lines()[0]["words"][1][0], 10.5)

    def test_the_line_itself_changed_or_went_or_was_undone(self):
        t = self.begin(shifted(SONG, 10.0))
        ls = self.lines()
        ls[0]["words"] = shifted(SONG, 12.0)
        api("POST", f"/api/jobs/{self.jid}/lines", {"lines": ls}, headers=ME)
        f = self.end(t)
        self.assertEqual((f["lines"], f["changed"], self.lines()[0]["words"][1][0]), ([], 1, 22.5))
        self.hold.clear()
        t = self.begin(shifted(SONG, 10.0))
        api("POST", f"/api/jobs/{self.jid}/lines", {"lines": self.lines()[1:]}, headers=ME)     # deleted
        self.end(t)
        self.assertEqual(len(self.lines()), 1)
        api("POST", f"/api/jobs/{self.jid}/lines/undo", {}, headers=ME)
        self.hold.clear()
        t = self.begin(shifted(SONG, 9.0))
        api("POST", f"/api/jobs/{self.jid}/lines/undo", {}, headers=ME)
        n = len(api("GET", f"/api/jobs/{self.jid}/history")[2]["history"])
        self.end(t)
        self.assertEqual(self.lines()[0]["words"][0][0], 20.0)                         # as before that move
        self.assertEqual(len(api("GET", f"/api/jobs/{self.jid}/history")[2]["history"]), n)

    def test_another_sound_meanwhile(self):
        t = self.begin(shifted(SONG, 10.0))
        job = A.load(self.jid)
        job["offset"] = 1.5
        A.save(self.jid, job)
        self.assertEqual(self.end(t)["lines"], [])                                     # listened to again: not sung there now
        self.assertEqual(self.lines()[0]["words"][1][0], 20.5)

    def test_a_page_with_the_old_words(self):
        """It saved, the answer never came (or it was still typing): its next save doesn't take the fit back."""
        t = self.begin(shifted(SONG, 10.0))
        page = self.lines()
        self.end(t)
        fitted = self.lines()[0]["words"]
        page[1]["words"][0][2] = "new"
        st, _, b = api("POST", f"/api/jobs/{self.jid}/lines", {"lines": page, "fit": True}, headers=ME)
        self.assertEqual((st, b["fit"]["lines"], self.lines()[0]["words"], self.lines()[1]["words"][0][2]), (200, [], fitted, "new"))
        # it moved that line on from there: listened to again (here it's a little off the tones, so within reach)
        page[0]["words"] = shifted(SONG, 10.2)
        api("POST", f"/api/jobs/{self.jid}/lines", {"lines": page, "fit": True}, headers=ME)
        self.near(self.lines()[0]["words"][1:], [20.4, 20.64, 21.4])
        self.assertFalse(self.lines()[0].get("timed"))
        # and with the fit switched off the page's words count, without being taken for words timed by hand
        page[0]["words"] = shifted(SONG, 10.0)
        A._refits[self.jid].append((shifted(SONG, 10.0), self.lines()[0]["words"]))
        api("POST", f"/api/jobs/{self.jid}/lines", {"lines": page}, headers=ME)
        self.assertEqual((self.lines()[0]["words"][1][0], bool(self.lines()[0].get("timed"))), (20.5, False))

    def test_a_nudge_or_a_typo_while_it_listens_still_gets_its_fit(self):
        for change in (lambda ws: shifted(ws, 0.1), lambda ws: [[a, b, "gona" if t == "gonna" else t] for a, b, t in ws]):
            api("POST", f"/api/jobs/{self.jid}/lines", {"lines": [{"words": SONG}, {"words": W((30.0, 31.0, "last"))}]}, headers=ME)
            self.hold.clear()
            t = self.begin(shifted(SONG, 10.0))
            ls = self.lines()
            ls[0]["words"] = change(ls[0]["words"])
            st, _, b = api("POST", f"/api/jobs/{self.jid}/lines", {"lines": ls, "fit": True, "wait": False}, headers=ME)
            self.assertTrue(b.get("fitting"), b)
            self.assertEqual(self.end(t)["lines"], [])                                 # the first one doesn't find it any more
            self.end(b["fitting"])
            self.near(self.lines()[0]["words"][1:], [20.4, 20.64, 21.4])

    def test_the_offset_changes_while_it_listens(self):
        t = self.begin(shifted(SONG, 9.5))
        job = A.load(self.jid)
        job["offset"] = 0.5                                                            # the line is sung at 19.5 now, in song time
        A.save(self.jid, job)
        self.end(t)
        self.near(self.lines()[0]["words"], [19.5, 19.9, 20.14, 20.9])

    def test_the_studio_stops_while_it_listens(self):
        t = self.begin(shifted(SONG, 10.0))
        note = A.job_path(self.jid, "fit-waiting.json")
        kept = open(note).read()
        self.end(t)
        self.assertFalse(os.path.exists(note))                                         # done: nothing waits
        ls = self.lines()
        ls[0]["words"] = shifted(SONG, 10.0)                                           # (as a studio that stopped left it)
        save_lines(A.job_path(self.jid, "words.json"), ls)
        open(note, "w").write(kept)
        A.resume_fits()
        A.fit_ready(self.jid)
        self.near(self.lines()[0]["words"], [20.0, 20.4, 20.64, 21.4])
        self.assertFalse(os.path.exists(note))

    def test_the_studio_restarts_while_a_page_has_the_old_words(self):
        t = self.begin(shifted(SONG, 10.0))
        page = self.lines()
        self.end(t)
        fitted = self.lines()[0]["words"]
        A._refits.clear()                                                              # (it only had them in memory)
        page[1]["words"][0][2] = "new"
        api("POST", f"/api/jobs/{self.jid}/lines", {"lines": page, "fit": True}, headers=ME)
        self.assertEqual((self.lines()[0]["words"], self.lines()[0].get("timed")), (fitted, None))

    def test_a_page_opened_meanwhile_hears_about_it(self):
        t = self.begin(shifted(SONG, 10.0))
        self.assertEqual(api("GET", f"/api/jobs/{self.jid}/lines")[2]["fitting"], [t])
        self.end(t)
        self.assertEqual(api("GET", f"/api/jobs/{self.jid}/lines")[2]["fitting"], [])

    def test_a_publish_that_waited_long_enough_says_so(self):
        tone(A.job_path(self.jid, "out.mp4"), self.sung)
        t = self.begin(shifted(SONG, 10.0))
        real = A.fit_ready
        with mock.patch.object(A, "fit_ready", lambda jid, wait=0.2: real(jid, 0.2)):
            st, _, b = api("POST", f"/api/jobs/{self.jid}/publish", {}, headers=ME)
        self.assertEqual((st, b.get("words_pending"), "publish again" in b["message"]), (200, True, True), b)
        self.hold.set()
        st, _, b = api("GET", f"/api/jobs/{self.jid}/fitted/{t}")
        self.assertTrue(b["unpublished_changes"])

    def test_a_publish_waits_for_the_words(self):
        t = self.begin(shifted(SONG, 10.0))
        done = []
        th = threading.Thread(target=lambda: done.append(A.ready_to_publish(self.jid)))
        th.start()
        time.sleep(0.4)
        self.assertEqual(done, [])
        self.end(t)
        th.join(10)
        self.assertEqual(done, [None])


class HandTimed(Song):
    """Words somebody timed one by one stay when their line moves, until somebody asks for a fit."""
    def ks(self, *cmd):
        """The real tools/ks against this app; returns what it printed (and its exit code)."""
        out = self.out = io.StringIO()

        def call(path, body=None, timeout=None, method=None, **kw):
            st, _, b = api(method or ("POST" if body is not None else "GET"), path, body, headers=KS)
            if st >= 400:
                raise SystemExit(f"{st} {b.get('detail')}")
            return b
        with mock.patch.object(ks, "call", call), mock.patch.object(ks.sys, "argv", ["ks", *map(str, cmd)]), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(out):
            try:
                ks.main()
                code = 0
            except SystemExit as e:
                code = e.code or 0
        return out.getvalue(), code

    def test_ks_word_then_a_move(self):
        self.save(shifted(SONG, 10.0))
        out, code = self.ks("word", self.jid, 1, 2, "--start", "20.5", "--end", "20.62")
        self.assertEqual(code, 0, out)
        self.assertTrue(self.lines()[0]["timed"])
        out, code = self.ks("move", self.jid, 1, "+0.2")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.lines()[0]["words"][1][:2], [20.7, 20.82])               # as timed, 0.2 s later
        self.assertTrue(self.lines()[0]["timed"])
        out, code = self.ks("fit", self.jid, 1, "--hand")                              # asked for: placed again
        self.assertEqual(code, 0, out)
        self.near(self.lines()[0]["words"][1:], [20.4, 20.64, 21.4])
        self.assertFalse(self.lines()[0].get("timed"))

    def test_a_held_last_word_isnt_timing_the_line(self):
        self.ks("word", self.jid, 1, 4, "--end", "13.5")
        self.assertFalse(self.lines()[0].get("timed"))

    def test_the_editors_pieces(self):
        """The page drags a piece of a word and doesn't say so: the studio sees it."""
        ls = self.lines()
        w = ls[0]["words"]
        w[1], ls[0]["syl"] = [10.3, 10.95, w[1][2]], None
        api("POST", f"/api/jobs/{self.jid}/lines", {"lines": ls, "fit": True}, headers=ME)
        self.assertTrue(self.lines()[0]["timed"])
        b = self.save(shifted(self.lines()[0]["words"], 10.0))
        self.assertEqual((b["fit"]["lines"], self.lines()[0]["words"][1][0]), ([], 20.3))

    def test_typed_anew_it_starts_over(self):
        ls = self.lines()
        ls[0].update(timed=True, words=F.spread(["a", "whole", "new", "line"], 20.0, 22.0))
        b = api("POST", f"/api/jobs/{self.jid}/lines", {"lines": ls, "fit": True}, headers=ME)[2]
        self.assertEqual(len(b["fit"]["lines"]), 1, b)
        self.near(self.lines()[0]["words"], [20.0, 20.4, 20.64, 21.4])

    def test_ks_fit_refuses_when_the_song_changed_while_it_listened(self):
        self.ks("move", self.jid, 1, "+10", "--as-is")
        real = A.fit_look

        def meanwhile(jid, job, lines, picks):
            got = real(jid, job, lines, picks)
            new = {"words": W((2.0, 3.0, "missing"), (3.0, 4.0, "line"))}
            self.assertEqual(api("POST", f"/api/jobs/{jid}/lines", {"lines": [new] + self.lines()}, headers=ME)[0], 200)
            return got
        with mock.patch.object(A, "fit_look", meanwhile):
            out, code = self.ks("fit", self.jid, 1)
        self.assertNotEqual(code, 0, out)
        self.assertEqual([F.text_of(l) for l in self.lines()], ["missing line", F.text_of({"words": SONG}), "last"])

    def test_the_same_on_a_song_nobody_edited_yet(self):
        """Its "edited" time is None, which is a time like any other."""
        ls = self.lines()
        ls[0]["words"] = shifted(SONG, 9.9)
        save_lines(A.job_path(self.jid, "words.json"), ls)
        self.assertIsNone(A.load(self.jid).get("edited"))
        real = A.fit_look

        def meanwhile(jid, job, lines, picks):
            got = real(jid, job, lines, picks)
            ls = self.lines()
            ls[0]["words"] = shifted(SONG, 10.4)
            self.assertEqual(api("POST", f"/api/jobs/{jid}/lines", {"lines": ls}, headers=ME)[0], 200)
            return got
        with mock.patch.object(A, "fit_look", meanwhile):
            out, code = self.ks("fit", self.jid, 1)
        self.assertIn("409", str(code), out)
        self.assertEqual(self.lines()[0]["words"][0][0], 20.4)

    def test_ks_fit_leaves_words_timed_by_hand(self):
        ls = self.lines()
        ls[0].update(words=[[20.0, 20.2, "never"], [20.8, 20.9, "gonna"], [21.0, 21.2, "tell"], [21.3, 22.0, "you"]], timed=True)
        api("POST", f"/api/jobs/{self.jid}/lines", {"lines": ls}, headers=ME)
        self.assertIn("timed by hand", self.ks("show", self.jid)[0])
        self.assertIn("timed by hand", self.ks("fit", self.jid)[0])
        out, _ = self.ks("fit", self.jid, 1)
        self.assertIn("--hand", out)
        self.assertEqual(self.lines()[0]["words"][1][0], 20.8)
        self.ks("fit", self.jid, 1, "--hand")
        self.near(self.lines()[0]["words"], [20.0, 20.4, 20.64, 21.4])

    def test_marking_the_lines_from_before(self):
        """deploy/mark-hand-timed.py: words that no longer sit as they were made, and not a line moved as a whole."""
        spec = importlib.util.spec_from_file_location("mark_hand", os.path.join(os.path.dirname(_env.HERE), "deploy", "mark-hand-timed.py"))
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        L = lambda *w: [{"words": x} for x in w]
        hand = [SONG[0], [10.7, 10.95, "gonna"], *SONG[2:]]
        self.assertEqual(m.hand_timed(L(SONG, shifted(SONG, 30)), L(hand, shifted(SONG, 33))), [0])
        self.assertEqual(m.hand_timed(L(SONG), L(shifted(SONG, 1, 1.3), F.spread(["typed", "in"], 40, 42))), [])

    def test_ks_says_that_its_saved_before_the_listening_is_over(self):
        said = []

        def slow(audio, stretches):
            said.append(self.out.getvalue())
            return real(audio, stretches)
        real = A._fit_hear
        with mock.patch.object(A, "_fit_hear", slow):
            out, code = self.ks("move", self.jid, 1, "+10")
        self.assertEqual((code, len(said)), (0, 1), out)
        self.assertIn("on the singing", out)
        self.near(self.lines()[0]["words"], [20.0, 20.4, 20.64, 21.4])

    def test_a_line_an_agent_heard_follows_the_singing_once_a_person_took_it(self):
        was = self.lines()
        out, code = self.ks("ask", self.jid, "--missing", "0:20.0", "0:22.0", "never gonna tell you", "--question", "sung again here?")
        self.assertEqual((code, self.lines()), (0, was), out)
        it, = [x for x in api("GET", "/api/reviews")[2]["items"] if x["job"] == self.jid]
        self.assertEqual(api("POST", f"/api/reviews/{it['id']}/answer", {"verdict": "b"}, headers=ME)[0], 200)
        A.fit_ready(self.jid)
        self.near(next(l for l in self.lines() if l["words"][0][0] > 15)["words"], [20.0, 20.4, 20.64, 21.4])
        self.assertEqual(api("POST", f"/api/reviews/{it['id']}/undo", {}, headers=ME)[0], 200)
        self.assertEqual(self.lines(), was)
        for bad in (("--words", "x"), (1, "--missing", "0:01", "0:02", "x"), ("--missing", "0:05", "0:04", "x")):
            self.assertNotEqual(self.ks("ask", self.jid, *bad)[1], 0)
        self.assertEqual(self.ks("ask", self.jid, 1, "--words", "never going to tell")[1], 0)
        self.assertIn("never going to tell", self.ks("reviews")[0])

    def test_an_agent_doubts_the_words_of_a_hand_timed_line(self):
        ls = self.lines()
        ls[0].update(words=[[20.0, 20.2, "never"], [20.8, 20.9, "gonna"], [21.0, 21.2, "tell"], [21.3, 22.0, "you"]], timed=True)
        api("POST", f"/api/jobs/{self.jid}/lines", {"lines": ls}, headers=ME)
        for words, at, timed in (("ne|ver gonna tell them", [20.0, 20.8, 21.0, 21.3], True), ("never gonna tell", [20.0, 20.4, 20.64], False)):
            out, code = self.ks("ask", self.jid, 1, "--words", words)        # as many words: their times stay; others: a guess, then the singing
            self.assertEqual(code, 0, out)
            it, = [x for x in api("GET", "/api/reviews")[2]["items"] if x["job"] == self.jid]
            api("POST", f"/api/reviews/{it['id']}/answer", {"verdict": "b"}, headers=ME)
            A.fit_ready(self.jid)
            l = self.lines()[0]
            self.near(l["words"], at)
            self.assertEqual((F.text_of(l), bool(l.get("timed"))), (words.replace("|", ""), timed))
            api("POST", f"/api/reviews/{it['id']}/undo", {}, headers=ME)
            self.assertEqual((self.lines()[0]["words"], self.lines()[0]["timed"]), (ls[0]["words"], True))
            api("POST", f"/api/reviews/{it['id']}/answer", {"verdict": "a"}, headers=ME)

    def test_a_remake_gives_a_hand_timed_line_new_words(self):
        """... which nobody has timed by hand: they follow the singing when the line moves."""
        d = A.job_path(self.jid)
        L = lambda ws, **kw: [dict({"words": ws}, **kw), {"words": W((30.0, 31.0, "last"))}]
        hand = [SONG[0], [10.7, 10.95, "gonna"], *SONG[2:]]
        save_lines(os.path.join(d, "words.before-remake.json"), L(hand, timed=True))
        save_lines(os.path.join(d, "words.before-remake.auto.json"), L(SONG))
        save_lines(os.path.join(d, "words.json"), L(shifted(SONG, 0.8)))
        A.merge_remake(self.jid)
        self.assertEqual((self.lines()[0]["words"][0][0], bool(self.lines()[0].get("timed"))), (10.8, False))

    def test_a_card_follows_its_line(self):
        """An agent moved a line as it was, then put its words on the singing: the person is still asked, about these."""
        self.ks("move", self.jid, 1, "+10", "--as-is")
        cards = lambda: [x for x in api("GET", "/api/reviews?state=open")[2]["items"] if x["job"] == self.jid]
        self.assertEqual(len(cards()), 1)
        out, code = self.ks("fit", self.jid, 1)
        self.assertEqual(code, 0, out)
        c, = cards()
        self.assertEqual([o["words"][0][0] for o in c["options"]], [10.0, 20.0])
        self.assertEqual(next(o for o in c["options"] if o["words"][0][0] == 20.0)["words"], self.lines()[0]["words"])


class Marks(unittest.TestCase):
    """wordfit.mark_timed and wordfit.stale, on lines alone."""
    def test_mark(self):
        old = [{"words": SONG}]
        for words, timed in ((SONG, False), (shifted(SONG, 3), False), (shifted(SONG, 3, 1.4), False),
                             ([SONG[0], [SONG[1][0] + .2, *SONG[1][1:]], *SONG[2:]], True), (SONG[:-1] + [[SONG[-1][0], 14.0, SONG[-1][2]]], False)):
            new = [{"words": [list(w) for w in words]}]
            F.mark_timed(old, new)
            self.assertEqual(new[0]["timed"], timed, words)
        new = [{"words": shifted(SONG, 3)}]
        F.mark_timed([{"words": SONG, "timed": True}], new)
        self.assertTrue(new[0]["timed"])
        self.assertEqual(F.to_fit([{"words": SONG}], new), [])

    def test_pieces_come_along_with_a_page_s_old_words(self):
        was, now = shifted(SONG, 10), [[a + d, b + d, w] for (a, b, w), d in zip(shifted(SONG, 10), (0, .2, .1, .1))]
        new = [{"words": [list(w) for w in was], "syl": [None, [[20.5, 20.7, "gon"], [20.7, 20.9, "na"]], None, None]}]
        old = [{"words": now, "syl": [None, [[20.7, 20.9, "gon"], [20.9, 21.1, "na"]], None, None]}]
        F.stale([(was, now)], old, new)
        F.mark_timed(old, new)
        self.assertEqual((new[0]["syl"][1][0][0], new[0]["timed"]), (20.7, False))

    def test_back_from_a_wrong_place(self):
        """A fit at a wrong place squeezed the words: moved on as a whole, they start from the spacing before it."""
        there, squeezed = shifted(SONG, 5), [[15.0, 15.1, "never"], [15.12, 15.2, "gonna"], [15.3, 15.4, "tell"], [16.6, 17.0, "you"]]
        fits = [[there, squeezed]]
        self.assertEqual(F.before_fit(fits, squeezed, shifted(squeezed, -5)), [[round(a, 3), round(b, 3), t] for a, b, t in SONG])
        self.assertIsNone(F.before_fit(fits, SONG, shifted(SONG, 3)))                  # never fitted
        self.assertIsNone(F.before_fit(fits, squeezed, [[10.0, 10.1, "never"], [10.9, 11.0, "gonna"], [11.1, 11.2, "tell"], [11.6, 12.0, "you"]]))

    def test_changed_again_while_it_waits(self):
        w, other = shifted(SONG, 10), shifted(SONG, 40)
        L = lambda *x: [{"words": [list(y) for y in z]} for z in x]
        for new in (shifted(w, 0.1), [[a, b, "gona" if t == "gonna" else t] for a, b, t in w], w[:3] + [[w[3][0], w[3][1] + 2, w[3][2]]]):
            self.assertEqual(F.still_waiting([w], L(w, other), L(new, other)), {0})
        self.assertEqual(F.still_waiting([w], L(w, other), L(w, shifted(other, 1))), set())   # that one is still as it was
        self.assertEqual(F.still_waiting([w], L(w, other), L(other)), set())                  # deleted

    def test_a_repeated_line_elsewhere_is_left_alone(self):
        was, now = shifted(SONG, 10), [[a + d, b + d, w] for (a, b, w), d in zip(shifted(SONG, 10), (0, .2, .1, .1))]
        chorus = {"words": shifted(SONG, 50)}
        old, new = [{"words": now}, chorus], [{"words": [list(w) for w in was]}, {"words": [list(w) for w in chorus["words"]]}]
        self.assertEqual(F.stale([(was, now)], old, new), set())
        self.assertEqual(([w[0] for w in new[0]["words"]], new[1]), ([w[0] for w in now], chorus))
        self.assertEqual(F.stale([(was, now)], [chorus], [{"words": was}]), set())      # the fit is gone from the song: nothing to keep
        back = [{"words": [list(w) for w in was], "timed": True}]                      # put back by hand: that's what counts
        self.assertEqual((F.stale([(was, now)], old, back), back[0]["words"], back[0]["timed"]), (set(), was, True))


if __name__ == "__main__":
    unittest.main()
