"""A song's comic pictures (prints.py; contract §1 `print`): the parts of the rule on made pictures (black bars, writing in
them, faces, a frame's place, likeness, hue, title letters), a made two-second film through the whole of make(), the index
(whole after a stop, numbers that never change), deploy/print-songs.py on a small library it may only read, and the Studio's
side: nothing at all changes while KARAOKE_PRINTS is off; with it on, publishing prints, and a person takes another frame,
style or country. No network, no real songs; made-up names."""
import io, json, os, shutil, signal, subprocess, sys, time, unittest

from tests import _env  # noqa: F401  (must come first: throwaway folders)
from unittest import mock
import numpy as np  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402
import app as A  # noqa: E402
import catalog as CAT  # noqa: E402
import comicpage  # noqa: E402
import country  # noqa: E402
import prints as P  # noqa: E402
import schemalite as SL  # noqa: E402
from tests import test_vocals as TV  # noqa: E402  (its song helpers)
from tests._asgi import call, jcall  # noqa: E402

HAS_TOOLS = bool(shutil.which("ffmpeg") and shutil.which("ffprobe") and shutil.which("node"))
S = comicpage.Styles()
FACE = (0.40, 0.20, 0.20, 0.30, 0.9, 1.0, 0.32)      # x, y, w, h, score, front, eyes: as Faces.find gives them


def scene(w=640, h=360, seed=1, hue=(200, 90, 60)):
    """A made-up picture with shapes, an edge or two and some grain."""
    im = Image.new("RGB", (w, h), (90, 110, 140))
    d, r = ImageDraw.Draw(im), np.random.default_rng(seed)
    for _ in range(14):
        x, y, s = r.integers(0, w), r.integers(0, h), r.integers(20, 140)
        d.ellipse((x - s, y - s, x + s, y + s), fill=tuple(int(np.clip(c + r.integers(-60, 60), 0, 255)) for c in hue), outline=(10, 10, 10), width=3)
    a = np.asarray(im).astype(int) + r.integers(-10, 10, (h, w, 1))
    return np.clip(a, 0, 255).astype(np.uint8)


def inside(px, x0, y0, x1, y1):
    out = np.zeros((360, 640, 3), np.uint8)
    out[y0:y1, x0:x1] = np.asarray(Image.fromarray(px).resize((x1 - x0, y1 - y0)))
    return out


def film(path, seconds=2, size="640x360", src="testsrc2"):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"{src}=size={size}:rate=24:duration={seconds}", *A.C.VENC, path], check=True, capture_output=True)


class FakePen:
    """Draws like nobody: the picture itself in a few steps (the real engine has its own tests in the comics lab)."""
    def __init__(self):
        self.drawn = []

    def draw(self, im, look, k, turn=0):
        self.drawn.append((im.size, look["tone"]["mode"], round(k, 2), turn))
        return im.convert("RGB").quantize(16).convert("RGB")

    def close(self):
        pass


class Signs(unittest.TestCase):
    def test_pictures_for_the_lists_and_signs(self):
        self.assertEqual(jcall(A.app, "GET", "/api/prints/some")[2], {"items": []})              # (off: none, and the lists say nothing of them)
        idx = {"songs": {f"20260101-00000{i}-x": {"rev": f"r{i}", "hue": "#112233" if i else None} for i in range(5)}}
        with mock.patch.object(A.C, "PRINTS", True), mock.patch.object(A.prints, "read_index", lambda out: idx):
            items = jcall(A.app, "GET", "/api/prints/some?n=3")[2]["items"]
            self.assertEqual((len(items), len({x["id"] for x in items})), (3, 3))
            self.assertEqual(len(jcall(A.app, "GET", "/api/prints/some?n=999")[2]["items"]), 5)
            self.assertEqual(A.song_pics()["20260101-000000-x"]["hue"], "#714D4F")


class Rules(unittest.TestCase):
    def test_black_bars_go(self):
        x0, y0, x1, y1 = P.bars([inside(scene(seed=i), 80, 0, 560, 360) for i in range(4)])
        self.assertTrue(80 <= x0 <= 84 and 556 <= x1 <= 560 and (y0, y1) == (0, 360), (x0, y0, x1, y1))
        x0, y0, x1, y1 = P.bars([inside(scene(seed=i), 0, 44, 640, 316) for i in range(4)])
        self.assertTrue(44 <= y0 <= 48 and 312 <= y1 <= 316 and (x0, x1) == (0, 640), (x0, y0, x1, y1))
        self.assertEqual(P.bars([scene(seed=i) for i in range(3)]), (0, 0, 640, 360))

    def test_writing_in_a_bar_belongs_to_the_bar(self):
        px = inside(scene(), 0, 44, 640, 310)
        ImageDraw.Draw(im := Image.fromarray(px)).rectangle((250, 330, 390, 340), fill=(255, 255, 255))
        self.assertLess(P.bars([np.asarray(im)])[3], 312)

    def test_a_dark_scene_has_no_bars(self):
        dark = (scene() * 0.12).astype(np.uint8)
        self.assertEqual(P.bars([dark, scene(seed=2)]), (0, 0, 640, 360))
        self.assertEqual(P.bars([np.zeros((360, 640, 3), np.uint8)]), (0, 0, 640, 360))

    def test_what_a_frame_is_worth(self):
        good = P.rate(scene())
        self.assertGreater(good, P.rate((scene() * 0.2).astype(np.uint8)))
        self.assertGreater(good, P.rate(np.asarray(Image.fromarray(scene()).resize((16, 9)).resize((640, 360), Image.BICUBIC))))
        card = np.zeros((360, 640, 3), np.uint8)
        card[150:210, 120:520] = 235
        self.assertTrue(P.lettered(card))
        self.assertFalse(P.lettered(scene()))

    def test_which_face_counts(self):
        w = P.face_worth
        self.assertGreater(w(FACE), w((0.40, 0.20, 0.05, 0.08, 0.9, 1.0, 0.23)))      # larger
        self.assertGreater(w(FACE), w((0.0, 0.20, 0.10, 0.30, 0.9, 1.0, 0.32)))       # not at the edge
        self.assertGreater(w(FACE), w(FACE[:5] + (0.0,) + FACE[6:]))                  # from the front
        self.assertGreater(w(FACE), w(FACE, 4.0))                                     # sharp
        self.assertGreater(w(FACE), w(FACE[:4] + (0.71,) + FACE[5:]))                 # sure

    def test_a_face_stands_in_the_middle_of_its_cut(self):
        for w, h in ((1920, 1080), (520, 188), (302, 386), (1056, 110)):
            (x0, y0, x1, y1), at = P.place((1280, 720), FACE, w, h, 1.4)
            self.assertAlmostEqual((x1 - x0) / (y1 - y0), w / h, places=2)
            self.assertTrue(x0 >= 0 and y0 >= 0 and x1 <= 1280.01 and y1 <= 720.01)
            self.assertAlmostEqual(at[0], 0.5, places=2)
        self.assertAlmostEqual(P.place((1280, 720), FACE, 1920, 1080, 1.4)[1][1], 0.42, places=2)
        (x0, _, _, _), at = P.place((1280, 720), (0.0, 0.2, 0.1, 0.3, 0.9, 1.0, 0.3), 1920, 1080, 1.4)      # (at the edge: as near as it goes)
        self.assertEqual(x0, 0)
        self.assertLess(at[0], 0.2)

    def test_never_a_mouth_alone(self):
        """A face larger than its cut: the eyes stand in it."""
        face = (0.2, 0.02, 0.6, 0.95, 0.9, 1.0, 0.38)
        for (w, h), zoom in ((P.ROW, 1.0), ((362, 230), 1.0), (P.CARD, 2.2), ((1056, 110), 1.0)):
            (_, y0, _, y1), at = P.place((640, 360), face, w, h, zoom)
            self.assertTrue(y0 < 0.38 * 360 < y1, (w, h, y0, y1))
            self.assertGreater((0.38 * 360 - y0) / (y1 - y0), 0.15)

    def test_a_face_is_looked_at_twice(self):
        px, seen = scene(), []

        def find(q, least):
            seen.append(q.shape)
            return [(0.3, 0.25, 0.4, 0.5, 0.9, 1.0, 0.4)] if len(seen) == 1 else []
        self.assertEqual(P.really(px, FACE, find), 1.0)
        self.assertEqual(P.really(px, FACE, find), 0.5)                               # (a heap of glasses)
        self.assertLess(seen[0][0], 360)

    def test_a_cover_with_a_large_face_reaches_out_over_its_sides(self):
        face = (0.2, 0.1, 0.6, 0.8, 0.9, 1.0, 0.4)
        (x0, y0, x1, y1), _ = P.place((1000, 1000), face, 1920, 1080, room=P.ROOM_FACE)
        self.assertEqual((y0, y1), (0, 1000))
        self.assertLess(x0, 0)
        im, _ = P.cut(scene(400, 400), face, 960, 540, room=P.ROOM_FACE)
        self.assertEqual(im.size, (960, 540))
        self.assertGreater(np.asarray(im)[:, :100].mean(), 20)                        # (its sides go on, not black)

    def test_the_details_of_a_standing_picture(self):
        px = scene(800, 800)
        got = [np.asarray(P.closer(px, FACE, 410, 254, n)) for n in range(4)]
        self.assertEqual({g.shape for g in got}, {(254, 410, 3)})
        self.assertTrue(all(np.abs(a.astype(int) - b).mean() > 5 for i, a in enumerate(got) for b in got[:i]))

    def test_combs(self):
        still = scene(640, 480)
        mixed = still.copy()
        mixed[1::2] = np.roll(still, 24, 1)[1::2]
        self.assertGreater(P.combs(mixed), P.COMBS)
        self.assertLess(P.combs(still), P.COMBS)
        self.assertIs(P.uncombed(still, lambda: self.fail("a clean frame is read once")), still)
        self.assertIs(P.uncombed(mixed, lambda: still), still)
        cloth = np.repeat(np.repeat(np.arange(480) % 2 * 90 + 60, 640).reshape(480, 640, 1), 3, 2).astype(np.uint8)
        self.assertIs(P.uncombed(cloth, lambda: cloth.copy()), cloth)                 # (stripes that are really there stay)

    def test_likeness(self):
        im = Image.fromarray(scene())
        self.assertGreater(P.likeness(im, im.quantize(8).convert("RGB")), 0.9)
        self.assertLess(P.likeness(im, Image.fromarray(scene(seed=9))), 0.5)
        self.assertEqual(P.likeness(im, Image.new("RGB", (640, 360), "#111")), 0)     # (drowned in ink)
        lines = {"tone": {"mode": "bands", "bands": [{"to": 30, "fill": "solid"}, {"to": 256, "fill": "paper"}]}}
        self.assertTrue(P.line_only(lines))
        self.assertFalse(P.line_only(S.params("manga")["look"]))

    def test_a_face_in_plain_red(self):
        def drawn(color):
            im = Image.new("RGB", (640, 360), "#D0CEC8")
            im.paste(color, (256, 72, 384, 180))
            return im
        box, size = (0, 0, 1280, 720), (1280, 720)
        self.assertTrue(P.red_face(drawn("#C8372C"), box, size, FACE))
        for fine in ("#D0CEC8", "#26211F", "#B98A63", "#E39B62"):
            self.assertFalse(P.red_face(drawn(fine), box, size, FACE), fine)

    def test_hue(self):
        def deg(c):
            r, g, b = [int(c[i:i + 2], 16) for i in (1, 3, 5)]
            return max((r, "r"), (g, "g"), (b, "b"))[1]
        for color, most in (((40, 70, 200), "b"), ((200, 40, 40), "r"), ((40, 160, 60), "g")):
            h = P.hue(Image.new("RGB", (320, 180), color))
            self.assertRegex(h, r"^#[0-9a-f]{6}$")
            self.assertEqual(deg(h), most, h)
        self.assertEqual(P.hue(Image.new("RGB", (320, 180), (120, 120, 120))), P.PLAIN)
        half = Image.new("RGB", (320, 180), (214, 164, 134))                          # skin over most of it, a blue coat below
        half.paste((40, 60, 170), (0, 120, 320, 180))
        self.assertEqual(deg(P.hue(half)), "b")

    def test_which_titles_need_their_own_letters(self):
        need = lambda t: [k for k, has in (("sign", P.SIGN_HAS), ("words", P.WORDS_HAS)) if P._lacks(t, has)]      # noqa: E731
        self.assertEqual(need("A Made-up Title, déjà vu"), [])
        self.assertEqual(need("Песня Ñandú Ελλάδα"), [])
        self.assertEqual(need("作り物の歌"), ["sign", "words"])
        self.assertEqual(need("노래"), ["words"])                                      # (the sign face has Korean)
        self.assertEqual(need("เพลง"), [])
        self.assertEqual(need("ගීතය"), ["sign", "words"])


@unittest.skipUnless(HAS_TOOLS, "needs ffmpeg and node")
class Make(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = os.path.join(_env.ROOT, f"prints-{time.time_ns()}")
        os.makedirs(cls.dir)
        cls.video = os.path.join(cls.dir, "film.mp4")
        film(cls.video)
        cls.song = {"id": "20270101-000001-made-up", "title": "作り物の歌", "title_orig": None, "lang": "ja", "year": 2020, "country": "JP"}

    def test_a_film_goes_through_all_of_it(self):
        """The real engine once: files, their sizes, the record."""
        out = os.path.join(self.dir, "real")
        rec = P.make(self.song, self.video, out, style="manga")
        self.assertEqual(sorted(os.listdir(out)), sorted(P.files(rec)))
        room = comicpage.ROOM["manga"]
        sizes = {"big": P.BIG, "card": P.CARD, "row": P.ROW, "d1": room[2][0], "d2": room[2][1]}
        for k, size in sizes.items():
            with Image.open(os.path.join(out, f"{rec['id']}.{rec['rev']}.{k}.webp")) as im:
                self.assertEqual((im.format, im.size), ("WEBP", size), k)
        big = np.asarray(Image.open(os.path.join(out, f"{rec['id']}.{rec['rev']}.big.webp")).convert("L"), float)
        self.assertGreater(big.std(), 15)                                             # (something is drawn)
        r = P.public(rec)
        self.assertEqual(list(r), list(P.FIELDS))
        self.assertEqual((r["v"], r["id"], r["style"], r["page"], r["read"], r["country"], r["d"], r["frame"]), (1, self.song["id"], "manga", "manga", "rtl", "JP", 2, rec["frame"]))
        self.assertRegex(r["rev"], r"^[0-9a-f]{8}$")
        self.assertRegex(r["hue"], r"^#[0-9a-f]{6}$")
        self.assertTrue(0.1 <= r["big"]["at"][0] <= 0.9 and room[1] <= r["big"]["s"] <= 0.75)
        self.assertEqual(r["seen"], 0.0)
        self.assertEqual(r["letters"], ["sign"])      # (the tests have no Noto; Dela Gothic One comes with the code)
        json.dumps(rec)

    def test_another_frame_is_another_file_another_run_is_not(self):
        out, pen = os.path.join(self.dir, "fake"), FakePen()
        a = P.make(self.song, self.video, out, pen=pen)
        again = P.make(self.song, self.video, out, pen=pen, job=a)
        self.assertEqual(P.public(a), P.public(again))
        n = len(a["film"]["picks"])
        other = P.make(self.song, self.video, out, frame=(a["frame"] + 1) % 5, pen=pen, job=a)
        self.assertNotEqual(a["rev"], other["rev"])
        self.assertEqual(other["frame"], (a["frame"] + 1) % (5 if a["film"]["still"] else n))
        revs = {a["rev"], other["rev"]}
        for change in ({"style": "bd"}, {}):
            song = self.song if change else dict(self.song, title="別の題")
            r = P.make(song, self.video, out, pen=pen, job=a, **change)
            self.assertNotIn(r["rev"], revs)
            revs.add(r["rev"])
        self.assertEqual(P.make(self.song, self.video, out, style="no-such-style", pen=pen, job=a)["style"], a["style"])
        self.assertEqual(P.make(self.song, self.video, out, style="holzschnitt-okna", pen=pen, job=a)["style"], a["style"])

    def test_every_page_gets_its_pictures(self):
        pen, out, job = FakePen(), os.path.join(self.dir, "pages"), None
        for style in ("american", "bd", "webtoon", "fumetti", "dostintas", "historieta", "chitrakatha-hero", "kuvasarja", "cergam", "hongkong", "lembaht", "lubok"):
            job = P.make(self.song, self.video, out, style=style, pen=pen, job=job)
            _, least, details = comicpage.ROOM[job["page"]]
            self.assertEqual(job["d"], len(details))
            self.assertGreaterEqual(job["big"]["s"], least)
            for i, size in enumerate(details):
                self.assertEqual(Image.open(os.path.join(out, f"{job['id']}.{job['rev']}.d{i + 1}.webp")).size, size)

    def test_an_american_song_keeps_its_film_under_dots(self):
        """Nothing drawn: a little darker and stronger, a dot every 12 pixels of a TV, in the small picture of the line as well."""
        look = comicpage.Styles().params("american")["look"]
        with P.Pen() as pen:
            for (w, h), k, step in (((960, 540), 1.5, 12), (P.ROW, P.ROW_DOTS, 24)):
                a = np.asarray(pen.draw(Image.new("RGB", (w, h), "#808080"), look, k), np.float32)[..., 0]
                self.assertLess(abs(float(np.median(a)) - ((128 * 0.82 - 127.5) * 1.08 + 127.5)), 2)      # (the film between the dots)
                dark = a < np.median(a) - 8
                self.assertTrue(0.05 < dark.mean() < 0.3)
                self.assertTrue(np.array_equal(dark[:-step], dark[step:]))
        r = P.make(dict(self.song, lang="en", country="US"), self.video, os.path.join(self.dir, "us"))
        self.assertEqual((r["style"], r["page"], r["paper"], r["weak"]), ("american", "american", "#000000", False))
        self.assertGreater(r["like"], 0.9)

    def test_a_film_that_begins_black(self):
        v = os.path.join(self.dir, "late.mp4")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=black:s=320x180:r=10:d=3", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=10:d=5",
                        "-filter_complex", "[0:v][1:v]concat=n=2:v=1[v]", "-map", "[v]", *A.C.VENC, v], check=True, capture_output=True)
        self.assertAlmostEqual(P.first_sight(v), 3.0, delta=0.3)
        self.assertEqual(P.first_sight(self.video), 0.0)

    def test_what_isnt_a_film(self):
        bad = os.path.join(self.dir, "junk.mp4")
        open(bad, "wb").write(b"not a video " * 20)
        with self.assertRaises(ValueError):
            P.make(self.song, bad, os.path.join(self.dir, "x"), pen=FakePen())


def record(sid, rev="0123abcd", d=1, **kw):
    return dict({"v": 1, "id": sid, "rev": rev, "style": "webtoon", "country": "KR", "turn": 0, "page": "webtoon", "read": "ltr", "paper": "#0E0E12",
                 "ink": "#14121A", "line": 0, "edge": "ruled", "double": False, "pair": [], "title": None, "hue": "#c25a4e", "big": {"at": [0.5, 0.45], "s": 0.55},
                 "d": d, "letters": [], "seen": 0.0, "frame": 0}, **kw)


def put_files(out, rec):
    os.makedirs(out, exist_ok=True)
    for f in P.files(rec):
        open(os.path.join(out, f), "wb").write(b"picture " + f.encode())


class Index(unittest.TestCase):
    def setUp(self):
        self.out = os.path.join(_env.ROOT, f"index-{time.time_ns()}")

    def test_numbers_are_given_once(self):
        songs = [{"id": "20270103-101010-c", "published": 5}, {"id": "20270101-101010-a", "published": 9}, {"id": "zz", "published": 1767300000}]
        n = P.give_numbers({}, songs)
        self.assertEqual(n, {"zz": 1, "20270101-101010-a": 2, "20270103-101010-c": 3})
        n = P.give_numbers(n, [{"id": "20260101-000000-older"}] + songs[1:])      # an older song that comes later gets the next one
        self.assertEqual((n["20260101-000000-older"], n["zz"], n["20270103-101010-c"]), (4, 1, 3))

    def test_old_pictures_go_after_the_new_index(self):
        a, b = record("20270101-000001-a"), record("20270101-000002-b")
        for r in (a, b):
            put_files(self.out, r)
        P.write_index(self.out, {a["id"]: a, b["id"]: b}, {a["id"]: 1, b["id"]: 2}, now=1000)
        new = record(a["id"], "ffff0000")
        put_files(self.out, new)
        past = time.time() - 100
        for f in P.files(a):
            os.utime(os.path.join(self.out, f), (past, past))
        P.write_index(self.out, {a["id"]: new, b["id"]: b}, {a["id"]: 1, b["id"]: 2}, now=1001)
        self.assertEqual({f for f in os.listdir(self.out) if f != P.INDEX}, set(P.files(new) + P.files(b)))

    def test_what_is_being_printed_now_stays(self):
        a = record("20270101-000001-a")
        put_files(self.out, a)
        P.write_index(self.out, {a["id"]: a}, {a["id"]: 1})
        past = time.time() - 100
        for f in P.files(a):
            os.utime(os.path.join(self.out, f), (past, past))
        coming, stranger = record(a["id"], "aaaa1111"), record("20270101-000003-c", "bbbb2222")
        put_files(self.out, coming)
        put_files(self.out, stranger)
        open(os.path.join(self.out, "somebody-elses.webp"), "wb").write(b"x")
        P.write_index(self.out, {a["id"]: a}, {a["id"]: 1, "20270101-000003-c": 2})
        self.assertTrue(P.whole(self.out, coming) and P.whole(self.out, stranger) and P.whole(self.out, a))
        P.sweep(self.out, {a["id"]: a}, now=time.time() + 7200)                      # (left over from a run that was stopped: gone after an hour)
        self.assertFalse(P.whole(self.out, stranger))
        self.assertTrue(os.path.exists(os.path.join(self.out, "somebody-elses.webp")))

    def test_whole_after_a_stop_in_the_middle(self):
        a = record("20270101-000001-a")
        put_files(self.out, a)
        P.write_index(self.out, {a["id"]: a}, {a["id"]: 1})
        before, real = open(os.path.join(self.out, P.INDEX), "rb").read(), os.replace

        def stop(*_):
            raise KeyboardInterrupt
        os.replace = stop
        try:
            with self.assertRaises(KeyboardInterrupt):
                P.write_index(self.out, {a["id"]: record(a["id"], "ffff0000")}, {a["id"]: 1})
        finally:
            os.replace = real
        self.assertEqual(open(os.path.join(self.out, P.INDEX), "rb").read(), before)
        self.assertEqual(P.read_index(self.out)["songs"][a["id"]]["rev"], a["rev"])
        self.assertTrue(P.whole(self.out, a))

    def test_written_only_when_something_changed(self):
        a = record("20270101-000001-a", weak=True, film={"picks": []})
        put_files(self.out, a)
        P.write_index(self.out, {a["id"]: a}, {a["id"]: 1}, now=1000)
        P.write_index(self.out, {a["id"]: a}, {a["id"]: 1}, now=2000)
        d = json.load(open(os.path.join(self.out, P.INDEX), encoding="utf-8"))
        self.assertEqual((d["generated"], d["version"], d["numbers"]), (1000, 1, {a["id"]: 1}))
        self.assertEqual(set(d["songs"][a["id"]]), set(P.FIELDS))                    # (what the printer remembers isn't for players)

    def test_removed(self):
        a = record("20270101-000001-a")
        put_files(self.out, a)
        P.write_index(self.out, {a["id"]: a}, {a["id"]: 7})
        self.assertTrue(P.remove(self.out, a["id"]))
        self.assertFalse(P.remove(self.out, a["id"]))
        self.assertEqual(os.listdir(self.out), [P.INDEX])
        self.assertEqual(P.read_index(self.out)["numbers"], {a["id"]: 7})            # (its number stays its own)

    def test_a_broken_index_is_an_empty_one(self):
        os.makedirs(self.out)
        for junk in ("{", "[]", '{"songs": 3}'):
            open(os.path.join(self.out, P.INDEX), "w").write(junk)
            self.assertEqual(P.read_index(self.out)["songs"], {})


@unittest.skipUnless(HAS_TOOLS, "needs ffmpeg and node")
class Tool(unittest.TestCase):
    """deploy/print-songs.py on a library of three made-up songs, with the real engine."""
    @classmethod
    def setUpClass(cls):
        cls.root = os.path.join(_env.ROOT, f"tool-{time.time_ns()}")
        cls.lib, mv = os.path.join(cls.root, "library"), os.path.join(cls.root, "library", "Music Videos")
        os.makedirs(mv)
        cls.songs = []
        for i, (artist, title, lang, plays) in enumerate((("Nova Lane", "Paper Lanterns", "th", 0), ("Mika Sol", "Neon Harbor", "th", 5), ("The Quiet Arcade", "Two Small Rivers", "th", 1))):
            base = f"{artist} - {title} (Music Video)"
            film(os.path.join(mv, base + ".mp4"), size="320x180", src=("testsrc2", "testsrc", "smptebars")[i])
            cls.songs.append({"id": f"2027010{i + 1}-000000-song-{i + 1}", "artist": artist, "title": title, "title_orig": None, "lang": lang, "folder": "Music Videos",
                              "base": base, "plays": plays, "published": 1000 + i, "year": 2000})
        cls.songs[2]["country"] = "JP"      # (a person said so for this song: it counts more than what is known about the singer)
        json.dump({"version": 2, "songs": cls.songs}, open(os.path.join(cls.lib, "catalog.json"), "w"))

    def run_tool(self, *args, out=None, start=False):
        cmd = [sys.executable, "-I", "-B", os.path.join(_env.REPO, "deploy", "print-songs.py"), "--library", self.lib, "--out", out or os.path.join(self.root, "out"), *args]
        env = dict(os.environ, KARAOKE_DATA=os.path.join(self.root, "data"))
        return subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) if start else subprocess.run(cmd, env=env, capture_output=True, text=True)

    def library(self):
        return {os.path.relpath(os.path.join(d, f), self.lib): (os.stat(os.path.join(d, f)).st_size, os.stat(os.path.join(d, f)).st_mtime_ns)
                for d, _, fs in os.walk(self.lib) for f in fs}

    def test_all_of_it(self):
        out, before = os.path.join(self.root, "out"), self.library()
        r = self.run_tool("--dry")
        self.assertEqual((r.returncode, os.path.exists(out)), (0, False), r.stdout + r.stderr)
        self.assertLess(r.stdout.index("Neon Harbor"), r.stdout.index("Two Small Rivers"))      # the most played first
        r = self.run_tool("--limit", "1", "--workers", "1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        d = P.read_index(out)
        self.assertEqual((list(d["songs"]), list(d["numbers"].values())), ([self.songs[1]["id"]], [1, 2, 3]))
        # stopped in the middle: what is there is whole, the next run does the rest
        p = self.run_tool("--workers", "1", start=True)
        for line in p.stdout:
            if line.startswith("[1/2]"):
                p.send_signal(signal.SIGTERM)
                break
        rest = p.stdout.read()
        p.stdout.close()
        self.assertEqual(p.wait(60), 0, rest)
        d = P.read_index(out)
        self.assertTrue(2 <= len(d["songs"]) <= 3)
        self.assertTrue(all(P.whole(out, r) for r in d["songs"].values()))
        r = self.run_tool()
        self.assertIn(f"{3 - len(d['songs'])} to print", r.stdout, r.stderr)
        first = P.read_index(out)
        self.assertEqual(len(first["songs"]), 3)
        self.assertEqual([first["songs"][x["id"]]["country"] for x in self.songs], [None, None, "JP"])
        self.assertIn("0 to print", self.run_tool().stdout)                          # (all there: nothing to do)
        # another frame, another style, by itself again, taken away
        sid = self.songs[0]["id"]
        self.assertEqual(self.run_tool("--song", sid, "--frame", "next").returncode, 0)
        a = P.read_index(out)["songs"][sid]
        self.assertNotEqual(a["rev"], first["songs"][sid]["rev"])
        self.assertIn("0 to print", self.run_tool().stdout)                          # (what a person chose lasts)
        self.assertEqual(self.run_tool("--song", sid, "--style", "bd").returncode, 0)
        self.assertEqual(P.read_index(out)["songs"][sid]["style"], "bd")
        self.assertNotEqual(self.run_tool("--song", sid, "--style", "nonsense").returncode, 0)
        self.assertEqual(self.run_tool("--song", sid, "--remove").returncode, 0)
        d = P.read_index(out)
        self.assertEqual((sid in d["songs"], d["numbers"][sid], [f for f in os.listdir(out) if f.startswith(sid)]), (False, 1, []))
        self.assertEqual(self.library(), before)                                      # never a byte into the library

    def test_it_refuses_the_library(self):
        for inside in (self.lib, os.path.join(self.lib, "prints"), os.path.join(self.lib, "Music Videos", "..", "prints")):
            r = self.run_tool(out=inside)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("--into-library", r.stderr)
        link = os.path.join(self.root, "link")
        os.symlink(self.lib, link)
        self.assertNotEqual(self.run_tool(out=os.path.join(link, "prints")).returncode, 0)
        self.assertFalse(os.path.exists(os.path.join(self.lib, "prints")))


@unittest.skipUnless(HAS_TOOLS, "needs ffmpeg and node")
class Studio(unittest.TestCase):
    @classmethod
    def setUpClass(cls):  # (patched here, not at import: other test modules patch these their own way)
        cls._saved = (A.pitch_later, A.loudness_later, A.catalog_soon, A.pitch_idle, P.Pen, A.C.PRINTS)
        A.pitch_later, A.loudness_later = lambda jid: None, lambda jid, base: None
        A.catalog_soon, A.pitch_idle = lambda delay=0: A.update_catalog(), lambda: True
        P.Pen = FakePen
        cls.prints = os.path.join(A.LIB, P.LIB_DIR)

    @classmethod
    def tearDownClass(cls):
        A.pitch_later, A.loudness_later, A.catalog_soon, A.pitch_idle, P.Pen, A.C.PRINTS = cls._saved
        shutil.rmtree(cls.prints, ignore_errors=True)

    def setUp(self):
        A.C.PRINTS = True
        shutil.rmtree(self.prints, ignore_errors=True)

    def song(self, title, on=True, **kw):
        jid = TV.make_song("Nova Lane", title, vocals=None, publish=False)
        film(A.job_path(jid, "out.mp4"), seconds=2, size="320x180")
        A.C.PRINTS = on
        TV.pub(jid)
        self.wait(jid)
        return jid

    def wait(self, jid):
        for _ in range(600):
            if jid not in A._PRINT["order"] and A._PRINT["current"] != jid:
                return
            time.sleep(0.05)
        self.fail("the pictures never came")

    def entry(self, jid):
        return next(e for e in CAT.read_catalog(A.LIB)["songs"] if e["id"] == jid)

    def test_off_means_as_before(self):
        jid = self.song("Quiet One", on=False)
        A.update_catalog()
        e = self.entry(jid)
        self.assertEqual(list(e), ["id", "artist", "title", "title_orig", "lang", "duration", "published", "folder", "base", "lyrics", "versions", "parts", "together",
                                   "group", "words", "lines", "first", "pitch", "plays", "last_played", "vocals", "loudness", "album", "year", "genre", "cover", "country"])
        self.assertFalse(os.path.exists(self.prints))
        self.assertFalse(os.path.exists(A.job_path(jid, P.JOB)))
        self.assertFalse([f for f in CAT.files_of(e) if "prints" in f])
        self.assertEqual(jcall(A.app, "GET", f"/api/jobs/{jid}/print")[2], {"on": False})
        self.assertEqual(jcall(A.app, "GET", "/api/prints/weak")[2], {"on": False, "items": []})
        self.assertEqual(jcall(A.app, "POST", f"/api/jobs/{jid}/print", {"action": "make"})[0], 400)
        # byte for byte: the same catalog with pictures lying in the library and the switch off
        cat = open(os.path.join(A.LIB, CAT.CATALOG), "rb").read()
        put_files(self.prints, record(jid))
        P.write_index(self.prints, {jid: record(jid)}, {jid: 1})
        CAT.write_catalog(A.JOBS, A.LIB, A.MV_DIR, now=json.loads(cat)["generated"])
        self.assertEqual(open(os.path.join(A.LIB, CAT.CATALOG), "rb").read(), cat)

    def test_the_singers_country_is_part_of_a_song(self):
        """In the job, on the song page and in the catalog, with the pictures switched off as well; what a person set stays."""
        a, b = self.song("First Tram", on=False), self.song("Last Tram", on=False)
        url, album = f"/api/jobs/{a}/album", lambda j: jcall(A.app, "GET", f"/api/jobs/{j}")[2]["album_meta"]      # noqa: E731
        A.update_catalog()
        country.set_country("Nova Lane", None)
        answers = [{"artists": [{"name": "Nova Lane", "score": 100, "country": "SE"}]}]
        asked, old = [], (country.FETCH, A.albummeta.lookup)
        country.FETCH = lambda u: asked.append(u) or (answers.pop(0) if answers else {"artists": []})
        A.albummeta.lookup = lambda *x: {"album": "Trams", "year": 2020, "genre": "Pop", "source": "itunes", "ref": "1", "cover": None}
        try:
            A.album_lookup(a)                                                          # made: album and country are looked up together
            self.assertEqual((album(a)["album"], album(a)["country"], album(a)["country_from"], len(asked)), ("Trams", "SE", "musicbrainz", 1))
            A.album_lookup(b)                                                          # (once per singer)
            self.assertEqual((album(b)["country"], len(asked)), ("SE", 1))
            st, _, r = jcall(A.app, "POST", url, {"action": "country", "country": "jp", "all": False})
            self.assertEqual((st, r["album_meta"]["country"], r["album_meta"]["country_from"]), (200, "JP", "song"))
            self.assertEqual((self.entry(a)["country"], self.entry(b)["country"]), ("JP", "SE"))
            jcall(A.app, "POST", f"/api/jobs/{b}/album", {"action": "country", "country": "NO"})      # all songs of this singer, but not the one set by itself
            self.assertEqual((self.entry(a)["country"], self.entry(b)["country"], album(b)["country_from"]), ("JP", "NO", "hand"))
            for again in ({"action": "lookup"}, {"action": "set", "album": "Other", "year": "2021"}, {"action": "clear"}):
                for j in (a, b):
                    self.assertEqual(jcall(A.app, "POST", f"/api/jobs/{j}/album", again)[0], 200)
                self.assertEqual((self.entry(a)["country"], self.entry(b)["country"]), ("JP", "NO"), again)
            self.assertEqual(jcall(A.app, "POST", url, {"action": "country", "country": "Sweden"})[0], 400)
            jcall(A.app, "POST", url, {"action": "country", "country": None, "all": False})           # by itself again: what the singer has
            self.assertEqual(self.entry(a)["country"], "NO")
            jcall(A.app, "POST", f"/api/jobs/{b}/rename", {"artist": "Somebody New", "title": "Last Tram"})
            self.assertIsNone(country.of_job(A.load(b))[0])
        finally:
            country.FETCH, A.albummeta.lookup = old
            country.set_country("Nova Lane", None)

    def test_publishing_prints_it(self):
        country.set_country("Nova Lane", "SE")
        jid = self.song("Paper Lanterns")
        e = self.entry(jid)
        self.assertEqual((e["print"]["id"], e["print"]["style"], e["country"], e["no"] >= 1), (jid, "kuvasarja", "SE", True))
        self.assertEqual(e["print"], P.public(P.read_job(A.job_path(jid))))
        names = {f"{P.LIB_DIR}/{f}" for f in P.files(e["print"])}
        self.assertLessEqual(names, CAT.files_of(e))
        self.assertTrue(P.whole(self.prints, e["print"]))
        self.assertEqual(SL.errors(SL.load("catalog.schema.json"), CAT.read_catalog(A.LIB)), [])
        kept = open(os.path.join(self.prints, P.INDEX), "rb").read()
        self.assertEqual(json.loads(kept)["songs"][jid], e["print"])
        # published again with nothing new: nothing is drawn, the files keep their dates
        when = {f: os.stat(os.path.join(self.prints, f)).st_mtime_ns for f in os.listdir(self.prints)}
        TV.pub(jid)
        self.wait(jid)
        self.assertEqual({f: os.stat(os.path.join(self.prints, f)).st_mtime_ns for f in os.listdir(self.prints)}, when)
        # taken out of the library: its pictures go too, its number stays its own
        st, _, b = jcall(A.app, "POST", "/api/library/remove", {"job": jid})
        self.assertEqual(st, 200, b)
        self.assertEqual([f for f in os.listdir(self.prints) if f != P.INDEX], [])
        self.assertEqual((P.read_index(self.prints)["songs"], P.read_index(self.prints)["numbers"][jid]), ({}, e["no"]))

    def test_the_song_page(self):
        jid = self.song("Neon Harbor")
        url = f"/api/jobs/{jid}/print"
        st, _, v = jcall(A.app, "GET", url)
        self.assertEqual((st, v["on"], v["busy"], v["error"], v["print"]["id"]), (200, True, False, None, jid))
        self.assertEqual(v["styles"][0]["id"], v["auto"])
        for kind, size in (("big", P.BIG), ("card", P.CARD), ("row", P.ROW), ("frame-0", P.SMALL_FRAME)):
            st, h, b = call(A.app, "GET", f"{url}/{kind}")
            self.assertEqual((st, Image.open(io.BytesIO(b)).size), (200, size), kind)
        for kind in ("d9", "frame-7", "..%2Fjob.json", "sign"):
            self.assertEqual(call(A.app, "GET", f"{url}/{kind}")[0], 404, kind)
        st, _, w = jcall(A.app, "POST", url, {"action": "frame", "frame": "next"})
        self.assertEqual(st, 200, w)
        self.assertNotEqual(w["print"]["rev"], v["print"]["rev"])
        self.assertEqual((w["hand"], self.entry(jid)["print"]["rev"]), ({"frame": w["print"]["frame"]}, w["print"]["rev"]))
        st, _, w = jcall(A.app, "POST", url, {"action": "style", "style": "bd"})
        self.assertEqual((w["print"]["style"], w["hand"]["style"]), ("bd", "bd"))
        st, _, w = jcall(A.app, "POST", url, {"action": "style", "style": None})
        self.assertEqual((w["print"]["style"], "style" in w["hand"]), (w["auto"], False))
        st, _, w = jcall(A.app, "POST", url, {"action": "country", "country": "it"})
        self.assertEqual((w["country"], w["country_from"], self.entry(jid)["country"], w["print"]["country"]), ("IT", "hand", "IT", "IT"))
        self.assertIn(w["print"]["style"], [e[0] for e in S.candidates("en", "IT")])
        for bad in ({"action": "frame", "frame": 9}, {"action": "frame"}, {"action": "style", "style": "holzschnitt-okna"}, {"action": "country", "country": "Sweden"}, {"action": "dance"}, {}):
            self.assertEqual(jcall(A.app, "POST", url, bad)[0], 400, bad)
        st, _, w = jcall(A.app, "POST", url, {"action": "remove"})
        self.assertEqual((st, w["print"], w["off"], self.entry(jid)["print"]), (200, None, True, None))
        TV.pub(jid)                                                                   # (published again: a person said no picture)
        self.wait(jid)
        self.assertIsNone(self.entry(jid)["print"])
        st, _, w = jcall(A.app, "POST", url, {"action": "make"})
        self.assertEqual((w["off"], self.entry(jid)["print"]["rev"]), (False, w["print"]["rev"]))

    def test_pictures_to_look_at(self):
        jid = self.song("No Face Here")
        items = jcall(A.app, "GET", "/api/prints/weak")[2]["items"]
        self.assertIn((jid, False), [(x["id"], x["face"]) for x in items])            # (a test card has no face)
        self.assertEqual(jcall(A.app, "POST", f"/api/jobs/{jid}/print", {"action": "fine"})[2]["fine"], True)
        self.assertNotIn(jid, [x["id"] for x in jcall(A.app, "GET", "/api/prints/weak")[2]["items"]])

    def test_songs_published_before(self):
        jid = self.song("From Before", on=False)
        A.C.PRINTS = True
        A.update_catalog()
        self.assertIsNone(self.entry(jid)["print"])
        self.assertGreaterEqual(A.prints_fill(), 1)
        self.wait(jid)
        self.assertTrue(self.entry(jid)["print"])
        waiting = [j["id"] for j in A.job_index() if j["id"] in A._PRINT["order"]]
        self.assertNotIn(jid, waiting)

    def test_what_the_tool_printed_shows_on_the_page(self):
        jid = self.song("From The Tool", on=False)
        A.C.PRINTS = True
        rec = P.make(A.print_song_of(jid, A.load(jid)), A.job_path(jid, "out.mp4"), self.prints, pen=FakePen())
        P.write_index(self.prints, {jid: rec}, {jid: 4})
        json.dump({"version": 1, "songs": {jid: {k: rec[k] for k in ("weak", "face", "film", "hand", "engine", "look", "title_drawn")}}}, open(os.path.join(self.prints, P.MEMORY), "w"))
        A.update_catalog()
        self.assertEqual((self.entry(jid)["print"]["rev"], self.entry(jid)["no"]), (rec["rev"], 4))
        v = jcall(A.app, "GET", f"/api/jobs/{jid}/print")[2]
        self.assertEqual((v["print"]["rev"], v["frames"] > 0), (rec["rev"], True))
        self.assertEqual(call(A.app, "GET", f"/api/jobs/{jid}/print/card")[0], 200)
        w = jcall(A.app, "POST", f"/api/jobs/{jid}/print", {"action": "frame", "frame": "next"})[2]
        self.assertNotEqual(self.entry(jid)["print"]["rev"], rec["rev"])
        self.assertEqual(self.entry(jid)["no"], 4)
        self.assertEqual(w["print"]["rev"], self.entry(jid)["print"]["rev"])


if __name__ == "__main__":
    unittest.main()
