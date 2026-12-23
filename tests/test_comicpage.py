"""comicpage.py: which comic style a song gets (a fixed list of songs gives fixed styles; one style never), what of a style
goes into the print record (a page every player knows, colours a player can trust), and the sizes of a page's pictures."""
import os, re, sys, unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import comicpage as P  # noqa: E402

S = P.Styles()
HEX = re.compile("#[0-9A-Fa-f]{6}")


class Merge(unittest.TestCase):
    def test_a_variation_over_its_parent(self):
        a = {"look": {"mid": 0.5, "tone": {"mode": "bands", "bands": [1, 2]}, "black": {"below": 3, "color": "#111111"}}, "order": "ltr", "n": [1, 2]}
        b = {"look": {"tone": {"mode": "spot"}, "black": {"below": 9}}, "order": None, "n": [3]}
        m = P.merge(a, b)
        self.assertEqual(m, {"look": {"mid": 0.5, "tone": {"mode": "spot"}, "black": {"below": 9, "color": "#111111"}}, "n": [3]})
        self.assertEqual(a["order"], "ltr")      # (the parent stays as it was)
        self.assertEqual(P.merge({"alt": {"a": 1}, "layout": {"b": 2}}, {"alt": {"c": 3}, "layout": {"d": 4}}), {"alt": {"c": 3}, "layout": {"d": 4}})


class Choice(unittest.TestCase):
    def test_fixed_songs_get_fixed_styles(self):
        want = [({"id": "20270101-000001-a", "lang": "ja"}, "shojo"), ({"id": "20270101-000002-b", "lang": "ja"}, "manga"), ({"id": "20270101-000002-b", "lang": "ko"}, "webtoon"),
                ({"id": "20270101-000003-c", "lang": "en", "country": "SE"}, "kuvasarja"), ({"id": "20270101-000004-d", "lang": "es", "country": "US"}, "historieta"),
                ({"id": "20270101-000005-e", "lang": "pt-BR"}, "gibi"), ({"id": "20270101-000006-f", "lang": "yue"}, "hongkong"),
                ({"id": "20270101-000007-g", "lang": "en"}, "american"), ({"id": "20270101-000008-h", "lang": "te", "country": "IN"}, "chitrakatha-te"),
                ({"id": "20270101-000009-i", "lang": None}, "american")]
        for song, style in want:
            self.assertEqual(S.style_of(song), style, song)
            self.assertEqual(S.style_of(dict(song)), style)
        self.assertEqual(P.draw_of("20270101-000001-a"), P.draw_of("20270101-000001-a"))
        self.assertNotEqual(P.draw_of("a", 10 ** 9), P.draw_of("b", 10 ** 9))

    def test_the_singers_country_comes_first_then_the_language(self):
        self.assertEqual([e[0] for e in S.candidates("en", "SE")], ["kuvasarja"])
        self.assertEqual(S.candidates("es", None), [["american", 1]])             # (a language of many countries, and nobody knows which)
        self.assertEqual(S.candidates("fr", "ZZ"), S.candidates("fr", None))      # (a country nobody described: the language's own)
        self.assertEqual(S.candidates("ta", "LK"), S.rule["pairs"]["ta-LK"])
        self.assertEqual(S.candidates("xx", None), [["american", 1]])

    def test_the_year_counts_where_the_list_says_so(self):
        got = lambda y: {S.style_of({"id": f"x{i}", "lang": "ja", "country": "JP", "year": y}) for i in range(200)}      # noqa: E731
        self.assertEqual(got(1950), {"dostintas-akahon"})
        self.assertNotIn("dostintas-akahon", got(1965))
        self.assertLess({"manga", "shojo", "dostintas-akahon"}, got(2010))

    def test_american_songs_and_unknown_ones_get_the_original_look(self):
        """The film's own picture under dots, as on Encore's comic screensaver: every year, never one of the drawn ones by itself."""
        for y in (None, 1950, 1965, 1972, 2020):
            for song in ({"lang": "en", "country": "US"}, {"lang": "en"}, {"lang": "xx"}, {"lang": None}, {"lang": "en", "country": "JM"}):
                self.assertEqual({S.style_of(dict(song, id=f"x{i}", year=y)) for i in range(60)}, {"american"}, (y, song))
        p = S.params("american")
        self.assertEqual((p["look"]["tone"]["mode"], p["page"]["background"]), ("film", ["#000000"]))
        used = {e[0] for lst in list(S.rule["countries"].values()) + list(S.rule["pairs"].values()) + list(S.rule["no_country"].values()) for e in lst}
        self.assertFalse(used & set(S.by_hand))

    def test_one_style_is_never_taken(self):
        for y in (None, 1919, 1950, 2020):
            self.assertNotIn("holzschnitt-okna", {S.style_of({"id": f"s{i}", "lang": "ru", "country": "RU", "year": y}) for i in range(400)})
        self.assertNotIn("holzschnitt-okna", S.fitting({"id": "s", "lang": "ru", "country": "RU"}))

    def test_what_a_person_may_choose_from(self):
        f = S.fitting({"id": "20270101-000001-a", "lang": "ja", "country": "JP"})
        self.assertEqual(f[0], "shojo")
        self.assertLessEqual({"manga", "bd", "american"}, set(f))
        self.assertEqual(len(f), len(set(f)))
        self.assertNotIn("american-silver", f)
        us = S.fitting({"id": "20270101-000001-a", "lang": "en", "country": "US"})
        self.assertEqual(us[0], "american")
        self.assertLessEqual({"american-silver", "american-golden", "bd"}, set(us))


class Page(unittest.TestCase):
    def test_every_style_gives_a_page_every_player_knows(self):
        for s in S.by:
            p = S.params(s)
            for turn in S.turns(s):
                for title in ("A Song", "أغنية"):
                    r = P.page_of(s, p, turn, title)
                    self.assertIn(r["page"], P.PAGES, s)
                    self.assertIn(r["page"], P.ROOM)
                    self.assertIn(r["read"], ("ltr", "rtl"))
                    self.assertIn(r["edge"], ("ruled", "pen", "brush"))
                    self.assertTrue(0 <= r["line"] <= 20, (s, r["line"]))
                    self.assertIsInstance(r["double"], bool)
                    self.assertLessEqual(len(r["pair"]), 3)
                    for c in [r["paper"], r["ink"], *r["pair"], *(r["title"] or {}).values()]:
                        self.assertTrue(HEX.fullmatch(c), (s, c))

    def test_titles_can_be_read(self):
        for s in S.by:
            for turn in S.turns(s):
                r = P.page_of(s, S.params(s), turn, "x")
                if r["title"]:
                    self.assertGreaterEqual(P.contrast(r["title"]["ground"], r["title"]["ink"]), 4.5, s)
                    self.assertGreater(P.lum(r["title"]["ink"]), P.lum(r["title"]["ground"]), s)      # (the letters wear a dark edge)
                if r["page"] in ("manga", "captioned", "sheet"):      # these write on the paper itself
                    self.assertGreaterEqual(P.contrast(r["paper"], r["ink"]), 4.5, s)
                if r["page"] == "webtoon":                            # ... and this one in light letters between two pictures
                    self.assertGreaterEqual(P.contrast(r["paper"], "#F0EEEC"), 7, s)

    def test_no_page_wears_the_looks_own_yellow(self):
        self.assertTrue(P.loud("#F8BA2C") and P.loud("#DBBF5C"))
        self.assertFalse(P.loud("#D0C7B4") or P.loud("#C22D25") or P.loud(None))
        self.assertFalse(P.loud(P.quiet("#DBBF5C")))
        self.assertEqual(P.quiet("#C9D0BC"), "#C9D0BC")
        for s in S.by:
            for turn in S.turns(s):
                r = P.page_of(s, S.params(s), turn, "x")
                self.assertFalse([c for c in [r["paper"], *(r["title"] or {}).values()] if P.loud(c)], s)

    def test_arabic_pages_are_read_from_the_right(self):
        self.assertEqual(P.page_of("manga", S.params("manga"), 0, "Song")["read"], "rtl")
        self.assertEqual(P.page_of("american", S.params("american"), 0, "Song")["read"], "ltr")
        q = S.params("qisas")
        self.assertEqual(P.page_of("qisas", q, 0, "أغنية")["read"], "rtl")

    def test_a_song_keeps_its_turn(self):
        for s in ("manga", "american-flood", "bd"):
            self.assertIn(S.turn_of("20270101-000001-a", s), S.turns(s))
            self.assertEqual(S.turn_of("20270101-000001-a", s), S.turn_of("20270101-000001-a", s))
        self.assertEqual({S.turn_of(f"x{i}", "manga") for i in range(60)}, set(S.turns("manga")))


class Room(unittest.TestCase):
    def test_the_table_of_panels(self):
        """The numbers of BOX-SPEC chapter 6; the same stand in Encore's tests/js/look.test.js (its page cuts)."""
        self.assertEqual(P.ROOM, {
            "manga": ((799, 472), 0.42, [(410, 254), (383, 270)]), "american": ((647, 732), 0.68, [(460, 232), (475, 216)]),
            "bd": ((704, 386), 0.37, [(544, 240), (302, 386)]), "webtoon": ((1056, 452), 0.55, [(1056, 110)]),
            "fumetti": ((1030, 438), 0.54, [(508, 198)]), "dostintas": ((690, 396), 0.37, [(310, 396), (420, 228)]),
            "historieta": ((1002, 418), 0.52, [(374, 226)]), "action": ((608, 652), 0.60, [(450, 406)]),
            "captioned": ((628, 440), 0.41, [(362, 230), (362, 230)]), "book": ((482, 636), 0.59, [(310, 198), (310, 198), (310, 198)]),
            "hongkong": ((796, 512), 0.47, [(650, 266)]), "cover": ((1094, 620), 0.57, []),
            "sheet": ((534, 514), 0.48, [(208, 242), (208, 242), (208, 242), (208, 242)])})
        self.assertEqual(set(P.ROOM), set(P.PAGES))


if __name__ == "__main__":
    unittest.main()
