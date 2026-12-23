"""country.py: where a singer is from. A person's word first, then what was looked up
before; MusicBrainz only when it's asked for, only with the artist's name, once per artist (a miss is kept too).
No network: the answers are made up."""
import json, os, sys, time, unittest, urllib.error, urllib.parse

from tests import _env  # noqa: F401  (must come first: throwaway folders)
sys.path.insert(0, _env.REPO)
import albummeta  # noqa: E402
import country as K  # noqa: E402


def artist(name, country=None, score=100, area=None, **kw):
    return dict({"name": name, "score": score, "country": country, "area": area, "aliases": []}, **kw)


class Fake:
    def __init__(self, *answers):
        self.answers, self.urls = list(answers), []

    def __call__(self, url):
        self.urls.append(url)
        a = self.answers.pop(0) if self.answers else {"artists": []}
        if isinstance(a, Exception):
            raise a
        return a


def busy():
    return urllib.error.HTTPError("https://musicbrainz.org/ws/2/artist", 503, "busy", {}, None)


class Country(unittest.TestCase):
    def setUp(self):
        self.old = (K.FETCH, K.time.sleep, albummeta._last[0], K.FILE)
        self.file = os.path.join(_env.ROOT, "data", f"countries-{time.time_ns()}.json")
        K.FILE = self.file
        K.time.sleep = lambda s: None

    def tearDown(self):
        K.FETCH, K.time.sleep, albummeta._last[0], K.FILE = self.old

    def use(self, *answers):
        K.FETCH = Fake(*answers)
        return K.FETCH

    def kept(self):
        return json.load(open(self.file, encoding="utf-8"))

    def test_no_request_without_lookup(self):
        f = self.use({"artists": [artist("Nova Lane", "SE")]})
        self.assertIsNone(K.country_of("Nova Lane"))
        self.assertEqual(K.known("Nova Lane"), (None, None))
        self.assertEqual(f.urls, [])
        self.assertFalse(os.path.exists(self.file))

    def test_asked_once_and_only_the_name_goes_out(self):
        f = self.use({"artists": [artist("Nova Lane", "SE")]})
        self.assertEqual(K.country_of("Nova Lane", lookup=True, lang="en"), "SE")
        self.assertEqual(K.country_of("nova  LANE", lookup=True), "SE")
        self.assertEqual(len(f.urls), 1)
        q = urllib.parse.parse_qs(urllib.parse.urlparse(f.urls[0]).query)
        self.assertEqual((sorted(q), q["query"]), (["fmt", "limit", "query"], ['(artist:"Nova Lane" OR alias:"Nova Lane")']))
        self.assertEqual(self.kept()["nova lane"]["c"], "SE")
        self.assertNotRegex(K.UA, r"@|https?://|github")             # (it names nobody)

    def test_a_miss_is_kept_too(self):
        f = self.use({"artists": []}, {"artists": [artist("Nobody Else", "US")]})
        self.assertIsNone(K.country_of("Nobody At All", lookup=True))
        self.assertIsNone(K.country_of("Nobody At All", lookup=True))
        self.assertEqual(len(f.urls), 1)
        self.assertEqual(K.known("Nobody At All"), (None, "musicbrainz"))
        d = self.kept()
        d["nobody at all"]["at"] -= K.AGAIN + 10                       # (long ago: worth another question)
        json.dump(d, open(self.file, "w"))
        self.use({"artists": [artist("Nobody At All", "NZ")]})
        self.assertEqual(K.country_of("Nobody At All", lookup=True), "NZ")

    def test_a_hit_has_to_be_sure_and_the_same_name(self):
        self.use({"artists": [artist("Nova Lane", "SE", score=80)]})
        self.assertIsNone(K.ask("Nova Lane"))
        self.use({"artists": [artist("Nova Lane Trio", "SE"), artist("Someone", "DK", aliases=[{"name": "Nova Lane"}])]})
        self.assertEqual(K.ask("Nova Lane"), "DK")
        self.use({"artists": [artist("Nova Lane", "XW"), artist("Nova Lane", None, area={"id": "a", "iso-3166-1-codes": ["FI"]})]})
        self.assertEqual(K.ask("Nova Lane"), "FI")                     # ("worldwide" is no country)

    def test_a_town_leads_to_its_country(self):
        self.use({"artists": [artist("Nova Lane", None, area={"id": "town", "name": "Turku"})]}, {"relations": [
            {"type": "part of", "direction": "backward", "area": {"id": "region", "name": "Southwest"}}]},
            {"relations": [{"type": "part of", "direction": "backward", "area": {"id": "fi", "iso-3166-1-codes": ["FI"]}}]})
        self.assertEqual(K.ask("Nova Lane"), "FI")

    def test_the_same_name_twice(self):
        two = {"artists": [artist("Eva", "US"), artist("Eva", "JP")]}
        self.use(two)
        self.assertEqual(K.ask("Eva", "ja"), "JP")
        self.use(two)
        self.assertEqual(K.ask("Eva", "en"), "US")
        # the one from home isn't among the first answers: asked for once more
        f = self.use({"artists": [artist("Eva", "US")]}, {"artists": [artist("Eva", "JP")]})
        self.assertEqual((K.ask("Eva", "ja"), "country%3AJP" in f.urls[1]), ("JP", True))
        f = self.use({"artists": [artist("Eva", "US")]}, {"artists": []})
        self.assertEqual((K.ask("Eva", "ja"), len(f.urls)), ("US", 2))
        f = self.use({"artists": [artist("Eva", "KR")]})               # (a Korean group with a Japanese song)
        self.assertEqual((K.ask("Eva", "ja"), len(f.urls)), ("KR", 1))

    def test_the_first_of_several_singers(self):
        self.assertEqual([K.first_singer(x) for x in ("Ana & Bo", "Ana feat. Bo", "Ana, Bo", "Ana × Bo", "Ana")], ["Ana"] * 5)
        f = self.use({"artists": []}, {"artists": [artist("Ana Lind", "SE")]})
        self.assertEqual(K.country_of("Ana Lind & Bo Berg", lookup=True), "SE")
        self.assertEqual(len(f.urls), 2)                               # (the pair first: "Earth, Wind & Fire" is one band)
        self.assertEqual(K.country_of("Ana Lind feat. Cy"), "SE")      # (kept under her own name)

    def test_nothing_is_kept_when_it_cant_be_reached(self):
        f = self.use(*[busy() for _ in K.WAITS])
        self.assertIsNone(K.country_of("Nova Lane", lookup=True))
        self.assertEqual(len(f.urls), len(K.WAITS))
        self.assertFalse(os.path.exists(self.file))
        self.use(busy(), {"artists": [artist("Nova Lane", "SE")]})     # busy once, then an answer
        self.assertEqual(K.country_of("Nova Lane", lookup=True), "SE")

    def test_a_persons_word_counts_most(self):
        self.use({"artists": [artist("Nova Lane", "SE")]})
        K.country_of("Nova Lane", lookup=True)
        K.set_country("Nova Lane", "no")
        self.assertEqual(K.known("Nova Lane"), ("NO", "hand"))
        K.set_country("Nova Lane", None)                                # (taken back: nothing is known, somebody may ask again)
        self.assertEqual(K.known("Nova Lane"), (None, None))
        self.assertEqual(K.country_of("Nova Lane & Bo Berg"), None)
        K.set_country("Nova Lane", "FI")
        self.assertEqual(K.country_of("Nova Lane & Bo Berg"), "FI")     # (the first of two singers)
        for bad in ("Sweden", "S1", "XW"):
            with self.assertRaises(ValueError):
                K.set_country("Nova Lane", bad)

    def test_a_broken_file_is_an_empty_one(self):
        open(self.file, "w").write("{not json")
        self.assertEqual(K.known("Nova Lane"), (None, None))
        self.use({"artists": [artist("Nova Lane", "SE")]})
        self.assertEqual(K.country_of("Nova Lane", lookup=True), "SE")
        self.assertEqual(list(self.kept()), ["nova lane"])


if __name__ == "__main__":
    unittest.main()
