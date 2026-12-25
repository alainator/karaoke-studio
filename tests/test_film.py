"""A song's own comic video (film.py, filmcut.py, comfy.py, the endpoints and `ks film`): the whole way from the wish to a version of the
song, with a stand-in for ComfyUI that speaks its HTTP API and answers with made pictures; and every rule that must refuse. No GPU, no
models, a made-up song."""
import http.server, io, json, os, shutil, subprocess, sys, threading, time, unittest, urllib.parse
from unittest import mock

from tests import _env  # noqa: F401  (must come first: throwaway folders)
from PIL import Image, ImageDraw  # noqa: E402
import app as A  # noqa: E402
import comfy  # noqa: E402
import film as F  # noqa: E402
import filmcut as FC  # noqa: E402
import videoswap  # noqa: E402
from tests import test_vocals as TV  # noqa: E402
from tests._asgi import call, jcall  # noqa: E402

HAS_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


class FakeComfy(http.server.BaseHTTPRequestHandler):
    """Enough of ComfyUI: uploads, a queue that is done at once, pictures and films."""
    prompts, history, files, freed, have, fail, slow, taken, others = [], {}, {}, [0], None, [None], [False], [], [0]

    def log_message(self, *a):
        pass

    def out(self, body, code=200):
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        path, _, q = self.path.removeprefix("/api").partition("?")
        if path.startswith("/models/"):
            kind = path.split("/")[2]
            return self.out([n for v in comfy.MODELS.values() for k, n in v if k == kind and n not in (self.have or ())])
        if path == "/system_stats":
            return self.out({"devices": [{"vram_total": 24 << 30, "vram_free": (24 << 30) - (self.others[0] << 20), "torch_vram_total": 0}]})
        if path == "/queue":
            return self.out({"queue_running": [[0, p] for p in self.history if self.slow[0]]})
        if path.startswith("/history/"):
            pid = path.split("/")[2]
            return self.out({} if self.slow[0] else {pid: self.history[pid]} if pid in self.history else {})
        if path == "/view":
            return self.out(self.files[urllib.parse.parse_qs(q)["filename"][0]])
        self.out({}, 404)

    def do_POST(self):
        self.path = self.path.removeprefix("/api")
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if self.path == "/upload/image":
            return self.out({"name": raw.split(b'filename="')[1].split(b'"')[0].decode()})
        if self.path == "/free":
            self.freed[0] += 1
            return self.out(b"")
        if self.path in ("/queue", "/interrupt"):
            self.taken.append((self.path, json.loads(raw)))
            return self.out(b"")
        g = json.loads(raw)["prompt"]
        n = len(self.prompts)
        self.prompts.append(g)
        pid = f"job{n}"
        if self.fail[0]:
            self.history[pid] = {"status": {"status_str": "error", "messages": [["execution_error", {"exception_message": self.fail[0]}]]}}
            return self.out({"prompt_id": pid})
        if "video" in g:
            name = f"{n}.mp4"
            if not hasattr(FakeComfy, "clip"):
                p = os.path.join(_env.ROOT, "clip.mp4")
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=16", "-frames:v", "81", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", p], check=True)
                FakeComfy.clip = open(p, "rb").read()
            self.files[name] = self.clip
        else:
            name, b = f"{n}.png", io.BytesIO()
            im = Image.new("RGB", (1360, 768), (40 + n * 7 % 200, 90, 120))
            ImageDraw.Draw(im).ellipse((300, 100, 900, 700), fill=(200, 150, 90))
            im.save(b, "PNG")
            self.files[name] = b.getvalue()
        self.history[pid] = {"status": {"status_str": "success", "completed": True}, "outputs": {"save": {"images": [{"filename": name, "subfolder": "", "type": "output"}]}}}
        self.out({"prompt_id": pid})


STORY = {"told": "Ann waits for the last bus of the night, it comes, and she rides into the morning with her red box on her knees.",
         "people": [{"id": "ann", "name": "Ann", "looks": "a woman of thirty with short black hair, a yellow raincoat"}],
         "props": [{"id": "box", "name": "the box", "looks": "a flat red hat box with a plain lid", "size": [1.9, 0.7]}],
         "places": [],
         "shots": [{"id": 1, "at": 0, "line": "Ann waits alone at the stop with her box", "feel": "alone", "seen": "wide, from across the street", "time": "night", "who": ["ann"], "props": ["box"]},
                   {"id": 2, "at": 4, "line": "The bus comes down the empty road", "feel": "hope", "seen": "wide", "time": "night", "page": "a"},
                   {"id": 3, "at": 5, "line": "Ann rides along, the box beside her", "feel": "calm", "seen": "through the window of the bus", "time": "dawn", "who": ["ann"], "props": ["box"], "page": "a"},
                   {"id": 4, "at": 8, "line": "The stop is empty in the sun", "feel": "quiet", "seen": "wide", "time": "morning"}]}
GOOD = {"what": "a woman in a yellow raincoat stands at a bus stop", "story": True, "real": True, "through": True, "joins": True, "same": True, "background": True, "no_hands": True, "sizes": {"box": [1.8, 0.7]}}
TAKE = {"what": "she breathes and blinks, the rain falls", "story": True, "faces": True, "props": True, "background": True, "end": True, "no_hands": True}


@unittest.skipUnless(HAS_FFMPEG, "needs ffmpeg")
class Film(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeComfy)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        cls.base = TV.make_song("The Made Ups", "Last Bus", real_video=True, publish=True, seconds=12.0)

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        FakeComfy.fail[0], FakeComfy.slow[0], FakeComfy.others[0] = None, False, 0
        FakeComfy.have = None
        self.on = mock.patch.object(A.C, "COMFYUI_URL", f"Server={self.url}, PC=http://127.0.0.1:9")
        self.on.start()
        self.addCleanup(self.on.stop)
        self.jid, self.jd = self.base, A.job_path(self.base)
        F.remove(self.jd)
        try:
            os.remove(F.own_path())
        except OSError:
            pass
        self.eng = comfy.Comfy(self.url, sleep=lambda s: time.sleep(0.01))

    def do(self, action, want=200, headers=None, **b):
        st, h, r = jcall(A.app, "POST", f"/api/jobs/{self.jid}/film/{action}", b, headers)
        self.assertEqual(st, want, r)
        return r["detail"] if want != 200 else r

    def look(self, item, **b):
        st, h, raw = call(A.app, "POST", f"/api/jobs/{self.jid}/film/look", dict(b, item=item))
        self.assertEqual((st, h.get("content-type")), (200, "image/png"), raw[:300])
        return Image.open(io.BytesIO(raw))

    def film(self):
        return jcall(A.app, "GET", f"/api/jobs/{self.jid}/film")[2]["film"]

    def run_all(self):
        for graphics in (True, False):
            while t := F.claim(self.jd, graphics, "Server"):
                F.work(self.jd, t, self.eng)

    def begin(self, story=STORY, yes=True):
        self.do("new", idea="a quiet film about the last bus")
        self.do("story", story=story)
        if yes:
            self.do("answer", yes=True)

    def drawn(self, of, words="Ann stands at the stop in the rain, her arms hidden under the coat", check=GOOD, **more):
        made = self.do("draw", of=of, prompt=words, n=1, **more)["made"]
        self.run_all()
        return made[0], self.do("check", item=made[0], check=check)

    def refs(self):
        for of in ("person:ann", "prop:box"):
            self.assertTrue(self.drawn(of)[1]["passed"])

    def moved(self, n):
        t = self.do("move", shot=n, prompt="She breathes and blinks. The camera is locked.", n=1)["made"][0]
        self.run_all()
        self.look(t); self.look(t, which="end")
        self.assertTrue(self.do("check", item=t, check=TAKE)["passed"])
        return t

    def all_shots(self):
        self.begin()
        self.refs()
        for n in "1234":
            self.assertTrue(self.drawn(n)[1]["passed"])
            self.moved(n)

    # ---------- the whole way ----------
    def test_from_a_wish_to_a_version_of_the_song(self):
        self.begin(yes=False)
        self.assertEqual(self.film()["waits"]["for"], "you")
        self.assertIn("yes to the story", self.do("draw", 409, of="1", prompt="Ann waits at the stop in the rain"))
        self.do("answer", yes=False, notes=[{"shot": 1, "text": "she should be older"}])
        self.assertEqual(self.film()["state"], "wanted")
        self.do("story", story=STORY)
        self.do("answer", yes=True)
        self.assertIn("reference picture", self.do("draw", 409, of="1", prompt="Ann waits at the stop in the rain"))
        self.refs()
        for n in "1234":
            self.drawn(n)
            self.moved(n)
        g = FakeComfy.prompts[-2]                 # (shot 4 has nobody in it: drawn from words)
        self.assertIn("Full-bleed comic book", g["pos"]["inputs"]["text"])
        first = next(g for g in FakeComfy.prompts if "load1" in g)       # a shot with Ann and the box: from both pictures
        self.assertIn("Ann, the box", first["pos"]["inputs"]["text"])
        self.assertEqual(self.film()["todo"], ["cut the film"])
        self.do("cut")
        self.run_all()
        d = self.film()
        self.assertAlmostEqual(d["cut"]["length"], 12.0, delta=0.1)
        info = videoswap.probe(F.folder(self.jd, "cut.mp4"))
        self.assertEqual((info["width"], info["height"], info["audio"]), (1920, 1080, True))
        self.assertGreater(self.look("cut", times=[1, 6, 10]).width, 1000)
        # the final check: not by who made it, and with no word of the prompts
        self.assertIn("final check", self.do("submit", 409, unchecked="nobody listened to it with the sound"))
        q = self.do("audit-task", role="watch", **{"as": "eyes"})
        self.assertEqual([i["key"] for i in q["items"]], ["1", "2", "3", "4"])
        self.assertNotIn("Ann", json.dumps(q))
        self.assertIn("made this film", self.do("audit", 403, role="watch", answers={"1": {"what": "a woman waits for a bus", "odd": ""}}))
        self.do("audit", role="watch", answers={k: {"what": "a woman waits for a bus", "odd": "a third hand" if k == "3" else ""} for k in "1234"}, **{"as": "eyes"})
        self.do("audit", role="compare", answers={k: {"what": "the same in both shots", "odd": ""} for k in ("person:ann", "prop:box")}, **{"as": "twins"})
        self.assertIn("open notes", self.do("submit", 409, unchecked="nobody listened to it with the sound"))
        n = next(n for n in self.film()["notes"] if not n["done"])
        self.assertEqual((n["shot"], n["kind"]), ("3", "check"))
        self.drawn("3"); self.moved("3")
        self.do("note-done", note=n["id"], how="drawn again without it")
        self.assertIn("cut the film first", self.do("submit", 409, unchecked="nobody listened to it with the sound"))
        self.do("cut"); self.run_all()
        self.assertEqual(self.do("audit-task", role="watch")["items"][0]["key"], "3")       # only what changed has to be seen again
        self.do("audit", role="watch", answers={"3": {"what": "a woman rides a bus", "odd": ""}}, **{"as": "eyes"})
        self.do("audit", role="compare", answers={k: {"what": "the same in both shots", "odd": ""} for k in ("person:ann", "prop:box")}, **{"as": "twins"})
        self.do("submit", unchecked="nobody listened to it with the sound")
        self.assertEqual(self.film()["state"], "film?")
        # no, with a reason: it becomes a rule; then yes
        self.do("answer", 400, yes=False)
        self.do("answer", yes=False, notes=[{"shot": 4, "text": "The sun is on the wrong side"}])
        self.assertIn("The sun is on the wrong side", F.rules())
        self.do("note-done", note=self.film()["notes"][-1]["id"], how="it is meant like that")
        self.do("submit", unchecked="nobody listened to it with the sound")
        self.do("answer", yes=True)
        end = time.time() + 60
        while time.time() < end and A.video_busy(A.load(self.jid)):
            time.sleep(0.1)
        self.assertIsNone(A.load(self.jid)["video_task"]["error"])
        v = A.videos_listing(self.jid)["items"]
        self.assertEqual([(x["key"], x["aligned"], x["offset"]) for x in v], [("karapow-comic", "manual", 0.0)])
        self.assertFalse(v[0].get("published"))                  # publishing stays the person's button
        self.assertEqual(self.film()["state"], "approved")
        self.do("answer", yes=False, notes=[{"text": "I saw something after all"}])
        self.assertEqual(self.film()["state"], "making")

    # ---------- the rules that refuse ----------
    def test_a_story_that_breaks_the_rules(self):
        self.do("new", idea="a quiet film about the last bus")

        def bad(words, **shot):
            st = json.loads(json.dumps(STORY))
            st["shots"][0].update(shot)
            self.assertIn(words, self.do("story", 400, story=st))
        bad("a mirror", line="Ann looks at herself in a mirror")
        bad("drawn tears", line="Ann waits, tears on her cheeks")
        bad("say in “why”", line="Ann looks at herself in a mirror", risky=True)
        bad("begins at 0", at=1)
        bad("isn't among", who=["bob"])
        bad("what happens", line="")
        st = json.loads(json.dumps(STORY))
        for s in st["shots"][:2]:
            s.update(risky=True, why="the story needs exactly this")
        self.assertIn("one risky shot", self.do("story", 400, story=st))
        st = json.loads(json.dumps(STORY))
        del st["props"][0]["size"]
        self.assertIn("size in heads", self.do("story", 400, story=st))
        self.assertEqual(F.hard("She does not cry, no tears, without any smoke"), [])

    def test_a_picture_is_checked_hand_by_hand(self):
        self.begin()
        self.refs()
        p = self.do("draw", of="1", prompt="Ann holds the box with both hands", n=1)["made"][0]
        self.assertIn("isn't there yet", self.do("check", 409, item=p, check=GOOD))
        self.run_all()
        c = {k: v for k, v in GOOD.items() if k != "no_hands"}
        self.assertIn("follow every arm", self.do("check", 400, item=p, check=c))
        arm = {"whose": "Ann's left", "fingers": "four and the thumb on the lid", "zoom": [500, 300, 120, 120], "ok": True}
        self.assertIn("enlarge that hand first", self.do("check", 409, item=p, check=dict(c, arms=[arm])))
        self.look(p, box=[500, 300, 120, 120])
        self.assertIn("on its own", self.do("check", 400, item=p, check=dict(c, arms=[arm, dict(arm, whose="Ann's right")])))
        self.assertIn("measure box", self.do("check", 400, item=p, check=dict(c, arms=[arm], sizes={})))
        self.assertIn("say what's wrong", self.do("check", 400, item=p, check=dict(c, arms=[arm], sizes={"box": [1.0, 0.7]})))
        r = self.do("check", item=p, check=dict(c, arms=[arm], sizes={"box": [1.0, 0.7]}, wrong="the box is too small"))
        self.assertFalse(r["passed"])
        self.assertIn("1 x 0.7 heads, not 1.9 x 0.7", r["wrong"][0])
        self.assertIn("passed its check", self.do("move", 409, shot="1", prompt="She breathes, the camera is locked"))
        self.assertTrue(self.do("check", item=p, check=dict(c, arms=[arm]))["passed"])
        self.assertIn("must not move", self.do("move", 400, shot="1", prompt="She breathes and looks around her"))

    def test_after_two_failed_rounds_the_shot_changes(self):
        self.begin()
        self.refs()
        for _ in range(2):
            p = self.do("draw", of="1", prompt="Ann waits at the stop in the rain", n=1)["made"][0]
            self.run_all()
            self.assertIn("look at the last round first", self.do("draw", 409, of="1", prompt="Ann waits at the stop in the rain"))
            self.do("check", item=p, check={"bad": True, "wrong": "six fingers"})
        self.assertIn("change the shot", self.do("draw", 409, of="1", prompt="Ann waits at the stop in the rain"))
        self.assertIn("change the shot", " ".join(self.film()["todo"]))
        self.assertIn("same shot", self.do("shot", 400, shot="1", change={"line": STORY["shots"][0]["line"]}))
        self.do("shot", shot="1", change={"seen": "from behind, her hands not seen"})
        self.assertEqual(self.film()["shots"][0]["was"]["seen"], "wide, from across the street")
        self.do("draw", of="1", prompt="Ann from behind at the stop in the rain", n=1)

    def test_a_take_is_looked_at_and_repaired(self):
        self.begin()
        self.refs()
        self.drawn("4", check=dict(GOOD, sizes={}))
        t = self.do("move", shot="4", prompt="The grass moves, nothing else moves", n=1)["made"][0]
        self.run_all()
        self.assertIn("its last second", self.do("check", 409, item=t, check=TAKE))
        fixed = self.do("fix", item=t, ops={"patches": [{"boxes": [[0, 0, 200, 200]], "from": 0, "drawings": [1, 80]}], "play": [[0, 60], [59, 40]], "crop": [100, 50, 960]})["made"]
        self.assertEqual(self.film()["takes"][fixed]["drawings"], 81)
        self.assertIn("drawings 0 to 80", self.do("fix", 400, item=t, ops={"play": [[0, 99]]}))
        self.assertIn("a box is", self.do("fix", 400, item=t, ops={"patches": [{"boxes": [[0, 0, 2000, 10]]}]}))

    def test_a_shot_may_not_stand_still(self):
        st = json.loads(json.dumps(STORY))
        st["shots"] = [st["shots"][0]]
        st["props"] = []
        st["shots"][0]["props"] = []
        self.begin(st)
        self.drawn("person:ann"); self.drawn("1"); self.moved("1")
        self.assertIn("stands still for", self.do("cut", 409))         # 6.75 s of drawings for 12 s of song
        self.assertIn("lies between", self.do("shot", 400, shot="1", change={"cut": {"slow": 3}}))

    # ---------- the machines ----------
    def test_a_machine_that_fails_costs_no_try(self):
        self.begin()
        FakeComfy.fail[0] = "out of memory"
        self.do("draw", of="person:ann", prompt="Ann from the front, plain background")
        self.run_all()
        d = self.film()
        self.assertEqual((d["tasks"][-1]["state"], d["pictures"]), ("failed", {}))
        self.assertIn("out of memory", d["tasks"][-1]["error"])

    def test_taking_it_back_stops_the_machine(self):
        self.begin()
        FakeComfy.slow[0] = True
        self.do("draw", of="person:ann", prompt="Ann from the front, plain background", n=2)
        t = F.claim(self.jd, True, "Server")
        th = threading.Thread(target=F.work, args=(self.jd, t, self.eng))
        th.start()
        time.sleep(0.3)
        self.do("cancel")
        th.join(10)
        self.assertFalse(th.is_alive())
        self.assertIn("/interrupt", [p for p, _ in FakeComfy.taken])
        self.assertEqual(self.film()["pictures"], {})

    def test_which_card_draws(self):
        self.begin()
        self.do("draw", of="person:ann", prompt="Ann from the front, plain background", n=1)
        self.do("gpu", 400, gpu="Toaster")
        self.do("gpu", gpu="PC")
        self.assertIsNone(F.claim(self.jd, True, "Server"))
        self.assertEqual(F.claim(self.jd, True, "PC")["on"], "PC")
        F.recover(self.jd)                                       # (a restart: it begins again)
        self.do("gpu", gpu="auto")
        self.assertEqual(F.claim(self.jd, True, "Server")["on"], "Server")

    def test_songs_parties_and_other_programs_go_first(self):
        s, pc = comfy.servers()
        self.assertEqual((s["name"], s["shared"], pc["name"], pc["shared"]), ("Server", True, "PC", False))
        with mock.patch.object(A, "queued_jobs", lambda: []), mock.patch.object(A, "studio_on_gpu", lambda: False):
            with mock.patch.object(A.STORE, "last_play", lambda: None):
                self.assertIsNone(A.film_card_busy(s, self.eng))
                FakeComfy.others[0] = 12000
                self.assertIn("another program", A.film_card_busy(s, self.eng))
                n = FakeComfy.freed[0]
                A.film_card_busy(s, self.eng)
                self.assertEqual(FakeComfy.freed[0], n)                               # (asked to let go once, not all the time)
                self.assertIsNone(A.film_card_busy(s, self.eng, loaded=True))        # (that is ourselves)
                FakeComfy.others[0] = 0
                with mock.patch.dict(A.slots, {"local": "x"}):
                    self.assertIn("a song is being made", A.film_card_busy(s, self.eng))
                    self.assertIsNone(A.film_card_busy(dict(pc), self.eng))
            with mock.patch.object(A.STORE, "last_play", lambda: time.time() - 60):
                self.assertIn("singing", A.film_card_busy(s, self.eng))
        self.assertIn("doesn't answer", A.film_card_busy(pc, comfy.Comfy(pc["url"])))

    def test_the_worker_draws_and_gives_the_card_back(self):
        self.begin()
        freed = FakeComfy.freed[0]
        self.do("draw", of="person:ann", prompt="Ann from the front, plain background", n=2)
        with mock.patch.dict(A._FILM, {"jobs": {self.jid}, "stop": False}), mock.patch.object(A, "film_busy", lambda: None):
            th = threading.Thread(target=A._film_worker, args=(comfy.servers()[0],), daemon=True)
            th.start()
            end = time.time() + 30
            while time.time() < end and FakeComfy.freed[0] == freed:
                time.sleep(0.1)
            A._FILM["stop"] = True
            A._film_wake.set()
            th.join(15)
        self.assertGreater(FakeComfy.freed[0], freed)
        self.assertTrue(all(p["file"] for p in self.film()["pictures"].values()))

    def test_every_card_shows_its_free_memory(self):
        here = [{"name": "NVIDIA GeForce RTX 5090", "total": 32768, "free": 20480}, {"name": "NVIDIA GeForce RTX 3060", "total": 12288, "free": 12288}]
        with mock.patch.object(A.gpumod, "cards", lambda: here), mock.patch.object(A.C, "GPU_HELPER_URL", "http://x"), mock.patch.object(A.C, "GPU_HELPER_NAME", "den PC"), \
                mock.patch.dict(A.helper_seen, {"at": time.time(), "health": {"gpu": "NVIDIA GeForce RTX 3090", "free_mib": 10240, "total_mib": 24576}}), \
                mock.patch.object(A.C, "COMFYUI_URL", f"Server={self.url}, Attic={self.url}/, Cellar=http://127.0.0.1:9"):
            A._look_at_film_cards()
            A._FILM_CARDS["at"] = time.time()
            c = jcall(A.app, "GET", "/api/status")[2]["cards"]
            self.assertEqual([(x["name"], x["free_gb"], x["total_gb"], x["online"], x["for"]) for x in c],
                             [("RTX 5090", 20.0, 32.0, True, ["songs", "films"]), ("RTX 3060", 12.0, 12.0, True, []), ("RTX 3090", 10.0, 24.0, True, ["songs"]),
                              ("Attic", 24.0, 24.0, True, ["films"]), ("Cellar", None, None, False, ["films"])])
            A.helper_seen["health"] = None
            self.assertEqual([(x["name"], x["online"]) for x in A.gpu_cards()][2], ("den PC", False))

    def test_what_a_machine_lacks(self):
        FakeComfy.have = (comfy.WAN_VAE,)
        m = jcall(A.app, "GET", "/api/films/machines")[2]["machines"]
        self.assertEqual((m[0]["ok"], m[0]["missing"]), (False, {"animate": ["vae/" + comfy.WAN_VAE]}))
        self.assertIn("doesn't answer", m[1]["error"])

    # ---------- who may ----------
    def test_an_agent_makes_and_a_person_decides(self):
        key, _ = A.KEYS.create("film maker", ["read", "film"])
        h = {"X-Studio-Agent-Key": key}
        self.do("new", headers=h, idea="a quiet film about the last bus")
        self.do("story", headers=h, story=STORY)
        self.assertIn("admins", self.do("answer", 403, headers=h, yes=True))
        self.assertIn("admins", self.do("say", 403, headers=h, text="fine by me"))
        key2, _ = A.KEYS.create("no films", ["read", "make"])
        self.do("cancel", 403, headers={"X-Studio-Agent-Key": key2})
        self.do("answer", yes=True, headers={"X-authentik-username": "sam"})
        self.assertEqual(self.film()["answers"][-1]["by"], "sam")
        self.do("say", shot="2", text="make the bus blue", headers={"X-authentik-username": "sam"})
        self.assertIn("make the bus blue", self.film()["todo"][0])

    def test_the_agent_is_called_only_when_it_is_needed(self):
        there = lambda: (A.film_call_agent(), os.path.exists(A.FILM_AGENT))[1]
        with mock.patch.dict(A._FILM, {"jobs": {self.jid}}):
            self.assertFalse(there())
            self.do("new", idea="a quiet film about the last bus")
            self.assertTrue(there())
            self.do("story", story=STORY)
            self.assertFalse(there())                   # the person's turn: nothing runs
            self.do("answer", yes=True)
            self.assertTrue(there())
            self.do("stuck", why="its program ended with 1")
            self.assertEqual((there(), self.film()["waits"]["for"], A.films_waiting()), (False, "stuck", 1))
            self.do("go-on")
            self.assertTrue(there())
            self.assertEqual(self.film()["waits"]["for"], "agent")

    def test_off_without_a_machine(self):
        with mock.patch.object(A.C, "COMFYUI_URL", ""):
            self.assertEqual(jcall(A.app, "GET", f"/api/jobs/{self.jid}/film")[2], {"on": False, "film": None, "cards": []})
            self.assertIn("COMFYUI_URL", self.do("new", 400, idea="a quiet film"))

    def test_ks_film(self):
        import uvicorn
        port = _env.free_port()
        srv = uvicorn.Server(uvicorn.Config(A.app, host="127.0.0.1", port=port, log_level="error"))
        threading.Thread(target=srv.run, daemon=True).start()
        while not srv.started:
            time.sleep(0.05)
        self.addCleanup(lambda: setattr(srv, "should_exit", True))
        env = dict(os.environ, STUDIO_URL=f"http://127.0.0.1:{port}", KS_OUT=os.path.join(_env.ROOT, "ks"), XDG_CONFIG_HOME=os.path.join(_env.ROOT, "conf"))

        def runner(agent):
            r = subprocess.run([sys.executable, "-I", os.path.join(_env.REPO, "tools", "film-agent")], capture_output=True, text=True, env=dict(env, FILM_AGENT=agent, FILM_AGENT_PAUSE="0.2"), timeout=120)
            self.assertEqual(r.returncode, 0, r.stderr)
            return r.stdout

        def ks(*a, inp=None, ok=True):
            r = subprocess.run([sys.executable, "-I", os.path.join(_env.REPO, "tools", "ks"), "film", *a], capture_output=True, text=True, env=env, input=inp, timeout=120)
            self.assertEqual(r.returncode == 0, ok, r.stdout + r.stderr)
            return r.stdout + r.stderr
        song = self.jid
        self.assertIn("ks film", ks("help"))
        self.assertIn("Rules for making", ks("rules"))
        ks("new", song, "a quiet film about the last bus")
        self.assertIn(song, ks("next"))
        self.assertIn("gives up: its program ended with 1", runner("false"))
        self.assertIn("got stuck", ks("list"))
        self.assertEqual(runner("false"), "")                    # (left alone, and the runner ends)
        self.do("go-on")
        self.assertIn("three stretches", runner("true"))
        self.do("go-on")
        ks("story", song, "-", inp=json.dumps(STORY))
        self.assertIn("no film needs an agent", ks("next"))
        self.do("answer", yes=True)
        self.assertIn("person:ann: draw its reference picture", ks("next"))
        p = ks("draw", song, "person:ann", "Ann from the front, plain background", "--n", "1").split()[-1]
        self.run_all()
        path = ks("look", song, p, "--zoom", "100,100,200,200").strip()
        self.assertTrue(os.path.getsize(path) > 100)
        self.assertIn("turned down", ks("bad", song, p, "two", "noses"))
        self.assertIn("passed", ks("check", song, p, "-", inp=json.dumps(GOOD)))
        self.assertIn("ready", ks("machines"))
        self.assertIn("[page a]", ks("show", song))
        self.assertIn("cut the film first", ks("audit", song, "watch", "--as", "eyes", "-", inp="{}", ok=False))


class Cut(unittest.TestCase):
    def test_pages_read_from_the_right_where_the_country_does(self):
        g = {"shots": [1, 2], "layout": None}
        left, right = FC.layout_of(g), FC.layout_of(g, mirrored=True)
        self.assertLess(max(x for x, _ in left[0]), max(x for x, _ in left[1]))
        self.assertGreater(max(x for x, _ in right[0]), max(x for x, _ in right[1]))
        with self.assertRaises(ValueError):
            FC.layout_of({"shots": [1, 2, 3, 4], "layout": None})

    def test_how_long_a_shot_stands_still(self):
        self.assertEqual(FC.shows({}, 81, 6.75), 0)
        self.assertEqual(FC.shows({"cut": {"from": 1}}, 81, 6.75), 1.0)
        self.assertEqual(FC.shows({"cut": {"slow": 1.5}}, 81, 9), 0)


if __name__ == "__main__":
    unittest.main()
