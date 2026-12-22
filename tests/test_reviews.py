"""Review (reviews.py): lines ks or an agent moved become items a person answers by ear; agents ask about a timing
without changing it; only people answer; an answer can set the line (as an edit, with Undo); items close when their
line changed since; benchmark items are blind. No GPU, no media."""
import unittest

from tests import _env  # noqa: F401  (must come first: throwaway folders)
from tests.test_agents import api, make_song, new_key
import app as A  # noqa: E402
import reviews  # noqa: E402
from assgen import load_lines  # noqa: E402

KS = {"User-Agent": "ks/2.0"}
ME = {"X-authentik-username": "alex"}


def lines_of(jid):
    return api("GET", f"/api/jobs/{jid}/lines")[2]["lines"]


def move(jid, i, d, headers=None, key=None):
    ls = lines_of(jid)
    ls[i]["words"] = [[w[0] + d, w[1] + d, w[2]] for w in ls[i]["words"]]
    st, _, b = api("POST", f"/api/jobs/{jid}/lines", {"lines": ls}, headers=headers, key=key)
    assert st == 200, b


def items(jid, state="open"):
    return [x for x in api("GET", f"/api/reviews?state={state}")[2]["items"] if x["job"] == jid]


def ask(jid, code=200, **b):
    st, _, r = api("POST", "/api/reviews", dict(b, job=jid, kind="words"), headers=KS)
    assert st == code, r
    return r


def say(it, verdict, code=200, **b):
    st, _, r = api("POST", f"/api/reviews/{it['id']}/answer", dict(b, verdict=verdict), headers=ME)
    assert st == code, r
    return r


class Words(unittest.TestCase):
    """Which words are sung? An agent asks, a person listens and takes the suggestion or not."""
    def setUp(self):
        self.jid = make_song()
        self.was = lines_of(self.jid)

    def undo(self, it):
        return api("POST", f"/api/reviews/{it['id']}/undo", {}, headers=ME)

    def test_other_words(self):
        w = [[a, b, t + "x"] for a, b, t in self.was[1]["words"]]
        ask(self.jid, line=2, words=w, question="listen to the end")
        ask(self.jid, line=2, words=w)                                       # asked twice: one card
        it, = items(self.jid)
        self.assertEqual((it["kind"], it["mode"], it["line"], it["live"]), ("words", "change", 2, "a"))
        self.assertEqual(lines_of(self.jid), self.was)                        # nothing changes until somebody answers
        self.assertEqual(api("POST", f"/api/reviews/{it['id']}/answer", {"verdict": "b"}, headers=KS)[0], 403)
        say(it, "same", 400)
        r = say(it, "b")
        self.assertEqual((r["item"]["answer"]["applied"], [x[2] for x in lines_of(self.jid)[1]["words"]]), ("the words are changed", [x[2] for x in w]))
        self.assertEqual(self.undo(it)[0], 200)
        self.assertEqual(lines_of(self.jid), self.was)
        say(items(self.jid)[0], "neither", note="something else")            # marked, with the old words
        self.assertTrue(lines_of(self.jid)[1]["weak"])
        self.assertEqual(self.undo(it)[0], 200)
        self.assertEqual(lines_of(self.jid), self.was)
        say(items(self.jid)[0], "a")
        self.assertEqual((lines_of(self.jid), items(self.jid)), (self.was, []))

    def test_a_line_that_isnt_sung(self):
        ask(self.jid, line=2, words=[])
        it, = items(self.jid)
        self.assertEqual((it["mode"], it["options"][1]["words"]), ("drop", []))
        r = say(it, "b")
        self.assertEqual((r["item"]["line"], [x["words"] for x in lines_of(self.jid)]), (None, [x["words"] for k, x in enumerate(self.was) if k != 1]))
        self.assertEqual(self.undo(it)[0], 200)
        self.assertEqual(lines_of(self.jid), self.was)

    def test_a_missing_line(self):
        w = [[30.0, 30.4, "one"], [30.5, 31.0, "more"]]
        ask(self.jid, words=w, like=1)
        it, = items(self.jid)
        self.assertEqual((it["mode"], it["options"][0]["words"], it["line"], "like" in it), ("new", [], None, False))
        say(it, "neither")                                                   # nothing to mark
        self.assertEqual(lines_of(self.jid), self.was)
        self.assertEqual(self.undo(it)[0], 200)
        r = say(items(self.jid)[0], "b")
        now = lines_of(self.jid)
        self.assertEqual((len(now), r["item"]["line"]), (len(self.was) + 1, next(k for k, x in enumerate(now) if x["words"] == w) + 1))
        self.assertEqual(self.undo(it)[0], 200)
        self.assertEqual(lines_of(self.jid), self.was)
        # somebody types the line in meanwhile: the card goes
        ls = self.was + [dict(self.was[0], words=[[30.2, 30.5, "one"], [30.6, 31.0, "more"]])]
        self.assertEqual(api("POST", f"/api/jobs/{self.jid}/lines", {"lines": ls}, headers=ME)[0], 200)
        self.assertEqual(items(self.jid), [])
        self.assertEqual(reviews.get(it["id"])["closed"], "the line is there now")

    def test_a_missing_line_at_many_places(self):
        w = lambda t: [[t, t + 0.4, "la"], [t + 0.5, t + 1, "la"]]
        ask(self.jid, 400, words=w(30), more=[[]])
        ask(self.jid, words=w(30), more=[w(34), w(38)], like=1)
        it, = items(self.jid)
        self.assertEqual(say(it, "b")["item"]["answer"]["applied"], "3 lines are in the song")
        self.assertEqual([x["words"] for x in lines_of(self.jid)][-3:], [w(30), w(34), w(38)])
        self.assertFalse(lines_of(self.jid)[-1].get("backing"))
        self.assertEqual(self.undo(it)[0], 200)
        self.assertEqual(lines_of(self.jid), self.was)

    def test_a_missing_echo(self):
        ask(self.jid, words=[[30, 31, "echo"]], backing=True)
        it, = items(self.jid)
        say(it, "b")
        self.assertTrue(lines_of(self.jid)[-1]["backing"])
        self.assertEqual(self.undo(it)[0], 200)
        self.assertEqual(lines_of(self.jid), self.was)

    def edit(self, change):
        ls = lines_of(self.jid)
        change(ls)
        self.assertEqual(api("POST", f"/api/jobs/{self.jid}/lines", {"lines": ls}, headers=ME)[0], 200)

    def test_undo_leaves_what_a_person_did_to_the_line_since(self):
        for words, v in (([[1.0, 2.0, "won"], [2.0, 2.5, "too"]], "b"), ([[1.0, 2.0, "won"], [2.0, 2.5, "too"]], "neither"), ([], "neither")):
            ask(self.jid, line=1, words=words)
            it, = items(self.jid)
            say(it, v)
            self.edit(lambda ls: ls[0].update(singer=2, orig="row", note={"by": "alex", "text": "mine"}))
            self.assertEqual(self.undo(it)[0], 200)
            l = lines_of(self.jid)[0]
            self.assertEqual((l["words"], l["singer"], l["orig"], l["note"]["text"], l["weak"]), (self.was[0]["words"], 2, "row", "mine", False))
            say(items(self.jid)[0], "a")

    def test_one_of_two_lines_with_the_same_words_out_and_back(self):
        w = lambda t: [[t, t + 0.2, "hey"], [t + 0.3, t + 0.5, "hey"]]
        for t in (31.2, 30.0):                                               # right after the other one, or on top of it
            self.edit(lambda ls: ls.extend([{"words": w(30.0)}, {"words": w(t)}]))
            was = lines_of(self.jid)
            ask(self.jid, line=len(was), words=[])
            it, = items(self.jid)
            say(it, "b")
            self.assertEqual(len(lines_of(self.jid)), len(was) - 1)
            self.assertEqual(self.undo(it)[0], 200)
            self.assertEqual(lines_of(self.jid), was)
            say(it, "b")
            self.edit(lambda ls: ls.append({"words": w(t + 0.1)}))           # put in again by hand: not twice
            self.assertEqual(self.undo(it)[0], 409)
            self.edit(lambda ls: ls.__delitem__(slice(len(self.was), None)))

    def test_an_echo_right_after_its_line(self):
        self.edit(lambda ls: ls.append({"words": [[30.0, 30.3, "hey"]]}))
        ask(self.jid, words=[[31.0, 31.3, "hey"]], like=5, backing=True)     # (the same words 1 s before don't answer it)
        it, = items(self.jid)
        say(it, "b")
        self.assertEqual([(x["words"][0][0], x["backing"]) for x in lines_of(self.jid)[4:]], [(30.0, False), (31.0, True)])
        ask(self.jid, 400, words=[[31.1, 31.4, "Hey!"]])                     # there already

    def test_many_places_and_what_happened_there_meanwhile(self):
        w = lambda t: [[t, t + 0.4, "la"], [t + 0.5, t + 1, "la"]]
        ask(self.jid, 400, words=w(30), more=[[[34, 34.4, "la"], [34.5, 35, "di"]]])     # (nobody would see those words)
        ask(self.jid, 400, words=w(30), more=[w(34), w(34.2)])
        ask(self.jid, words=w(30), more=[w(34), w(38)])
        it, = items(self.jid)
        self.edit(lambda ls: ls.append({"words": w(34), "singer": 2}))       # one is typed in by hand: that one stays, once
        mine = lines_of(self.jid)
        self.assertEqual(say(it, "b")["item"]["answer"]["applied"], "2 lines are in the song")
        self.assertEqual([x["words"][0][0] for x in lines_of(self.jid)[4:]], [30, 34, 38])
        self.assertEqual(self.undo(it)[0], 200)
        self.assertEqual(lines_of(self.jid), mine)
        say(it, "b")
        self.edit(lambda ls: ls[6].update(words=w(38.3)))                    # one was moved by hand: Undo would lose that
        now = lines_of(self.jid)
        self.assertEqual((self.undo(it)[0], lines_of(self.jid)), (409, now))
        self.edit(lambda ls: ls.pop(6))                                      # ... or taken out: the others can go
        self.assertEqual(self.undo(it)[0], 200)
        self.assertEqual(lines_of(self.jid), mine)

    def test_a_words_pieces_stay_with_it(self):
        self.edit(lambda ls: ls[0].update(syl=[[[1.0, 1.4, "o"], [1.4, 2.0, "ne"]], None]))
        ask(self.jid, line=1, words=[[1.0, 2.0, "one"], [2.0, 2.5, "too"]])
        it, = items(self.jid)
        say(it, "b")
        self.assertEqual(lines_of(self.jid)[0]["syl"], [[[1.0, 1.4, "o"], [1.4, 2.0, "ne"]], None])

    def test_the_song_is_cut(self):
        ask(self.jid, line=2, words=[])
        ask(self.jid, words=[[30, 31, "more"]])
        out, new = items(self.jid)
        say(out, "b")
        reviews.shift(self.jid, -3.0)                                        # (trim_song: the lines move by as much)
        self.assertEqual(items(self.jid)[0]["options"][1]["words"][0][0], 27.0)
        self.assertEqual(self.undo(out)[0], 200)
        self.assertEqual([x["words"][0][0] for x in lines_of(self.jid)][:3], [1.0, 1.0, 7.0])    # 4.0 was the place before

    def test_the_line_moves_while_the_card_waits(self):
        ask(self.jid, line=2, words=[])
        it, = items(self.jid)
        move(self.jid, 1, 0.5, headers=ME)
        say(it, "b", 409)
        self.assertEqual(items(self.jid), [])

    def test_nonsense(self):
        for b in ({"line": 99, "words": []}, {"words": []}, {"line": 1, "words": self.was[0]["words"]}, {"words": [[5, 4, "x"]]},
                  {"words": [[1, 2, " "]]}, {"line": 1, "words": [["a"]]}, {"words": [[1, 2, "x"]], "like": 0}, {"line": "1", "words": []},
                  {"words": [[3, 4, "x"], [1, 2, "y"]]}, {"words": [[30, 31, "x"]] * 61}):
            ask(self.jid, 400, **b)


class Review(unittest.TestCase):
    def test_moved_by_ks_then_person_answers(self):
        jid = make_song()
        move(jid, 2, -0.8, headers=KS)                       # "four": 7.0 -> 6.2
        it, = items(jid)
        self.assertEqual((it["kind"], it["by"]["name"], it["line"]), ("edit", "ks", 3))
        self.assertEqual([o["words"][0][0] for o in it["options"]], [7.0, 6.2])   # A before, B after
        self.assertEqual(api("GET", "/api/status")[2]["reviews_open"] >= 1, True)
        # ks (or an agent key) can't answer its own move
        self.assertEqual(api("POST", f"/api/reviews/{it['id']}/answer", {"verdict": "b"}, headers=KS)[0], 403)
        key = new_key("Review agent", None)
        self.assertEqual(api("POST", f"/api/reviews/{it['id']}/answer", {"verdict": "b"}, key=key)[0], 403)
        # the person says the old timing was right: the line goes back, as an edit Undo can take back
        st, _, b = api("POST", f"/api/reviews/{it['id']}/answer", {"verdict": "a", "note": "heard it at 7"}, headers=ME)
        self.assertEqual(st, 200, b)
        self.assertEqual(b["item"]["answer"]["applied"], "set to Before")
        self.assertEqual(load_lines(A.job_path(jid, "words.json"))[2]["words"][0][0], 7.0)
        self.assertEqual(A.load(jid)["last_edit"]["by"], "alex")
        self.assertEqual(items(jid), [])
        st = api("GET", "/api/reviews?state=done")[2]["stats"]
        self.assertEqual(st["ks"]["wrong"], 1)

    def test_small_or_syllable_edits_ask_nothing(self):
        jid = make_song()
        move(jid, 1, 0.1, headers=KS)
        move(jid, 0, 0.3, headers=ME)                        # a person's own edit isn't reviewed
        self.assertEqual(items(jid), [])

    def test_a_block_moved_together_is_one_item(self):
        jid = make_song()
        ls = lines_of(jid)
        for l in ls[1:]:
            l["words"] = [[w[0] - 0.5, w[1] - 0.5, w[2]] for w in l["words"]]
        self.assertEqual(api("POST", f"/api/jobs/{jid}/lines", {"lines": ls}, headers=KS)[0], 200)
        it, = items(jid)
        self.assertEqual((it["text"], it["line"]), ("three", 2))
        self.assertIn("2 lines after it", it["what"])

    def test_moved_past_a_line_with_the_same_words(self):
        L = lambda *ls: [{"words": [[s, s + 1, w]]} for s, w in ls]
        out = reviews.moved_lines(L((1, "one"), (4, "la"), (7, "la"), (20, "end")), L((1, "one"), (7, "la"), (12, "la"), (20, "end")))
        self.assertEqual([(o["words"][0][0], n["words"][0][0]) for o, n in out], [(4, 12)])

    def test_moved_again_then_put_back(self):
        jid = make_song()
        move(jid, 2, -0.8, headers=KS)
        move(jid, 2, -0.4, headers=KS)                       # 6.2 -> 5.8: same item, B follows, A stays
        it, = items(jid)
        self.assertEqual([o["words"][0][0] for o in it["options"]], [7.0, 5.8])
        move(jid, 2, 1.2, headers=KS)                        # back at 7.0: settled
        self.assertEqual(items(jid), [])
        self.assertEqual(items(jid, "done")[0]["closed"], "put back as it was")

    def test_closes_when_the_line_changed_since(self):
        jid = make_song()
        move(jid, 2, -0.8, headers=KS)
        move(jid, 2, 0.05, headers=ME)                       # the person nudged it in the editor
        self.assertEqual(items(jid), [])
        self.assertEqual(items(jid, "done")[0]["closed"], "the line changed since")

    def test_undo_closes_it(self):
        jid = make_song()
        move(jid, 2, -0.8, headers=KS)
        self.assertEqual(api("POST", f"/api/jobs/{jid}/lines/undo", {}, headers=KS)[0], 200)
        self.assertEqual(items(jid), [])

    def test_ask_then_pick_the_suggestion(self):
        jid = make_song()
        st, _, b = api("POST", "/api/reviews", {"job": jid, "line": 2, "shift": -0.6, "question": "sung earlier?"}, headers=KS)
        self.assertEqual(st, 200, b)
        self.assertEqual(load_lines(A.job_path(jid, "words.json"))[1]["words"][0][0], 4.0)   # nothing changed yet
        it, = items(jid)
        self.assertEqual((it["kind"], it["question"], it["options"][1]["words"][0][0]), ("ask", "sung earlier?", 3.4))
        # the same question twice is one item
        api("POST", "/api/reviews", {"job": jid, "line": 2, "shift": -0.6}, headers=KS)
        self.assertEqual(len(items(jid)), 1)
        st, _, b = api("POST", f"/api/reviews/{it['id']}/answer", {"verdict": "b"}, headers=ME)
        self.assertEqual(st, 200, b)
        l = load_lines(A.job_path(jid, "words.json"))[1]
        self.assertEqual((l["words"][0][0], l["weak"]), (3.4, False))   # set, and its ⚠ cleared (a person decided)

    def test_ask_needs_the_notes_scope_and_the_same_words(self):
        jid = make_song()
        key = new_key("Review no notes", ["read", "edit"])
        self.assertEqual(api("POST", "/api/reviews", {"job": jid, "line": 2, "shift": -0.6}, key=key)[0], 403)
        st, _, _ = api("POST", "/api/reviews", {"job": jid, "line": 1, "words": [[0.5, 1.5, "uno"], [1.5, 2.0, "two"]]}, headers=KS)
        self.assertEqual(st, 400)
        self.assertEqual(api("POST", "/api/reviews", {"job": jid, "line": 1, "shift": 0}, headers=KS)[0], 400)

    def test_same_and_neither(self):
        jid = make_song()
        for n in (1, 4):
            api("POST", "/api/reviews", {"job": jid, "line": n, "shift": -0.5}, headers=KS)
        a, b = items(jid)
        api("POST", f"/api/reviews/{a['id']}/answer", {"verdict": "same"}, headers=ME)
        api("POST", f"/api/reviews/{b['id']}/answer", {"verdict": "neither"}, headers=ME)
        ls = load_lines(A.job_path(jid, "words.json"))
        self.assertEqual(ls[0]["words"][0][0], 1.0)
        self.assertTrue(ls[3]["weak"] and "Review" in ls[3]["why"])

    def test_bench_is_blind_until_answered(self):
        jid = make_song()
        st, _, b = api("POST", "/api/reviews", {"job": jid, "text": "four", "start": 7.0, "shift": -0.7, "kind": "bench",
                                                "what": "bench new2"}, headers=KS)
        self.assertEqual(st, 200, b)
        it, = items(jid)
        self.assertTrue(it["blind"])
        self.assertEqual({o["label"] for o in it["options"]}, {"A", "B"})
        self.assertFalse(any("role" in o for o in it["options"]) or "what" in it)
        alt = next(o["key"] for o in reviews.get(it["id"])["options"] if o["role"] == "alt")
        api("POST", f"/api/reviews/{it['id']}/answer", {"verdict": alt, "apply": False}, headers=ME)
        self.assertEqual(load_lines(A.job_path(jid, "words.json"))[2]["words"][0][0], 7.0)   # apply off: as it was
        done = items(jid, "done")[0]
        self.assertTrue(all("role" in o for o in done["options"]))
        self.assertEqual(api("GET", "/api/reviews?state=done")[2]["stats"]["bench new2"]["right"], 1)

    def test_undo_an_answer(self):
        jid = make_song()
        wp = A.job_path(jid, "words.json")
        orig = load_lines(wp)
        for n in (1, 2, 3):
            api("POST", "/api/reviews", {"job": jid, "line": n, "shift": -0.5}, headers=KS)
        its = items(jid)
        for it, v in zip(its, ("a", "b", "neither")):          # nothing applied / line set / line marked
            u = f"/api/reviews/{it['id']}/undo"
            self.assertEqual(api("POST", u, {}, headers=ME)[0], 409)          # not answered yet
            self.assertEqual(api("POST", f"/api/reviews/{it['id']}/answer", {"verdict": v, "note": "n"}, headers=ME)[0], 200)
            self.assertEqual(api("POST", u, {}, headers=KS)[0], 403)
            st, _, b = api("POST", u, {}, headers=ME)
            self.assertEqual((st, b.get("note"), b["item"]["state"], b["item"]["answer"]), (200, "n", "open", None), b)
            now = load_lines(wp)
            self.assertEqual([(l["words"], bool(l.get("weak")), l.get("why")) for l in now],
                             [(l["words"], bool(l.get("weak")), l.get("why")) for l in orig])
        self.assertEqual(len(items(jid)), 3)                   # all open again, and answerable
        self.assertEqual(api("POST", f"/api/reviews/{its[1]['id']}/answer", {"verdict": "b"}, headers=ME)[0], 200)
        move(jid, 1, 0.4, headers=ME)                          # edited since: Undo leaves the person's edit alone
        self.assertEqual(api("POST", f"/api/reviews/{its[1]['id']}/undo", {}, headers=ME)[0], 409)

    def test_answer_refused_when_line_changed(self):
        jid = make_song()
        api("POST", "/api/reviews", {"job": jid, "line": 3, "shift": -0.6}, headers=KS)
        it, = items(jid)
        move(jid, 2, 0.5, headers=ME)
        st, _, _ = api("POST", f"/api/reviews/{it['id']}/answer", {"verdict": "b"}, headers=ME)
        self.assertIn(st, (409,))


if __name__ == "__main__":
    unittest.main()
