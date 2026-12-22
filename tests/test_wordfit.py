"""Word fit (wordfit.py): a line that was moved, stretched, copied or typed in gets its words back on the singing when it's
saved with "fit"; a person's line keeps its start and end; hand-timed words and unsure lines stay as they are. The aligner
is a stand-in (tests/fake_wordscore.py): no model, no GPU."""
import os, subprocess, sys, unittest
from unittest import mock

from tests import _env  # noqa: F401  (must come first: throwaway folders)
from tests.test_agents import api, make_song
import app as A  # noqa: E402
import wordfit as F  # noqa: E402
import wordscore  # noqa: E402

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

    def test_copied_and_typed_in(self):
        self.assertEqual(self.pick([SONG], [SONG, shifted(SONG, 30)]), [1])
        typed = F.spread(["brand", "new", "line"], 40.0, 42.0)
        self.assertEqual(self.pick([SONG], [SONG, typed]), [1])

    def test_repeats_moved_past_each_other(self):
        a, b = shifted(SONG, 0), shifted(SONG, 20)
        self.assertEqual(self.pick([a, b], [b, shifted(SONG, 33)]), [1])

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
        sp = AT((10.0, 10.3), (12.7, 12.75), (13.1, 13.4), (13.6, 14.0))
        f = F.fit(now, sp, loud=voice, lang="en")
        self.assertAlmostEqual(f[1][0], 10.32)                                         # nobody holds a d: it's the "I"
        now2 = [[a, b, t] for (a, b, _), t in zip(now, ("la", "I", "will", "go"))]
        self.assertAlmostEqual(F.fit(now2, sp, loud=voice, lang="en")[1][0], 12.7)     # "la----" goes on
        self.assertAlmostEqual(F.fit(now, sp, loud=lambda a, b: 0.1, lang="en")[1][0], 12.7)   # silence between them

    def test_endings_nobody_holds(self):
        for w in ("And", "but,", "love", "always", "with"):
            self.assertTrue(F.cant_be_held(w, "en"), w)
        for w in ("I", "you", "la", "me", "the", "will", "Zindagi"):
            self.assertFalse(F.cant_be_held(w, "en"), w)
        self.assertFalse(F.cant_be_held("kaze", "ja"))                                 # that e is sung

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


class Saving(unittest.TestCase):
    """POST /lines with fit, end to end over the stand-in aligner."""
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
        self.assertEqual(api("GET", f"/api/jobs/{self.jid}/agent/words?lines=x", headers=KS)[0], 400)


if __name__ == "__main__":
    unittest.main()
