"""A song nobody could sing (videocheck.broken): its sound is silence, or all its lines sit within a few seconds. The video
check never passes one, and publishing one is refused with the reason until the person says "anyway". Every other song
goes out as before. Real (tiny) media made with ffmpeg; no GPU or network."""
import json, os, time, unittest

from tests import _env  # noqa: F401  (must come first: throwaway folders)
import app as A  # noqa: E402
import loudness as L  # noqa: E402
import videocheck as VC  # noqa: E402
from assgen import save_lines  # noqa: E402
from tests._asgi import jcall  # noqa: E402
from tests.test_vocals import HAS_FFMPEG, ffmpeg, video  # noqa: E402

_n = [0]


def lines(n, step=3.0, start=4.0, **kw):
    return [dict({"words": [[start + i * step, start + i * step + 0.4, "la"], [start + i * step + 0.4, start + i * step + 0.8, "da"]]}, **kw)
            for i in range(n)]


class Rules(unittest.TestCase):
    def test_lines_in_a_heap(self):
        self.assertEqual(VC.broken(lines(24, 3.0), -14.0, 184.0), [])
        self.assertEqual(VC.broken(lines(24, 1.2)), [])                         # fast, but sung
        c, = VC.broken(lines(24, 0.2, 0.0), -14.0, 184.0)
        self.assertEqual((c["key"], c["ok"]), ("lines", False))
        self.assertIn("all 24 lines sit within 6 seconds of a song of 3:04", c["note"])
        self.assertEqual(VC.broken(lines(3, 0.1)), [])                          # a short jingle: three lines tell nothing
        self.assertEqual(VC.broken(lines(8, 0.1, backing=True) + lines(4, 9.0)), [])   # voices at once behind the singer
        self.assertEqual(VC.broken([]) + VC.broken(None), [])

    def test_silence(self):
        for level, bad in ((-70.0, True), (-60.0, True), (-41.0, False), (-9.0, False), (None, False)):   # None: not measured
            self.assertEqual([c["key"] for c in VC.broken(lines(10), level)], ["sound"] if bad else [], level)

    def test_the_video_check_never_passes_it(self):
        res = {"lang": "en", "lines": 10, "duration": 100.0, "video_check": {"album": {"state": "used"}, "sound": -14.0}}
        self.assertTrue(VC.verdict(res, True, "10 of 10 heard", lines(10))["ok"])
        self.assertFalse(VC.verdict(res, True, "10 of 10 heard", lines(10, 0.3))["ok"])
        res["video_check"]["sound"] = -70.0
        v = VC.verdict(res, True, "10 of 10 heard", lines(10))
        self.assertFalse(v["ok"])
        self.assertIn("nothing to hear", A.held_reason(v))                      # what an auto-made song is held with


@unittest.skipUnless(HAS_FFMPEG, "needs ffmpeg")
class Publish(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._saved = (A.pitch_later, A.catalog_soon, A.loudness_later)
        A.pitch_later, A.loudness_later = lambda jid: None, lambda jid, base: None
        A.catalog_soon = lambda delay=0: A.update_catalog()

    @classmethod
    def tearDownClass(cls):
        A.pitch_later, A.catalog_soon, A.loudness_later = cls._saved

    def song(self, title, ls, silent=False, junk=False):
        _n[0] += 1
        jid = f"20260404-{_n[0]:06d}-uns-{_n[0]}"
        d = os.path.join(A.JOBS, jid)
        os.makedirs(d)
        out = os.path.join(d, "out.mp4")
        if junk:
            open(out, "wb").write(b"video " * 20)
        elif silent:
            ffmpeg("-f", "lavfi", "-i", "testsrc=size=160x90:rate=10:duration=6", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
                   "-shortest", *A.C.VENC, "-c:a", "aac", out)
        else:
            video(out, 6)
        save_lines(os.path.join(d, "words.json"), ls, [])
        job = {"id": jid, "yt": "aaaaaaaaaaa", "artist": "Nobody", "title": title, "status": "done", "step": "done", "created": time.time(),
               "finished": time.time(), "offset": 0.0, "result": {"duration": 184.0, "lang": "en"}, "log": []}
        A.save(jid, job)
        A.rebuild_lyrics(jid, job)
        return jid

    def publish(self, jid, **kw):
        return jcall(A.app, "POST", f"/api/jobs/{jid}/publish", {"remove": [], **kw})

    def test_a_silent_song_is_refused_with_the_reason(self):
        jid = self.song("Silent", lines(5), silent=True)
        st, _, b = self.publish(jid)
        self.assertEqual(st, 409)
        self.assertIn("nothing to hear", b["detail"])
        self.assertIn("publish it anyway", b["detail"])
        self.assertFalse(A.load(jid).get("published"))
        self.assertFalse(os.path.exists(os.path.join(A.MV_DIR, "Nobody - Silent (Music Video).mp4")))
        st, _, b = self.publish(jid, anyway=True)                               # the person means it (a cappella...)
        self.assertEqual(st, 200, b)
        self.assertTrue(A.load(jid)["published"])

    def test_lines_in_a_heap_are_refused(self):
        jid = self.song("Heap", lines(24, 0.2, 0.0))
        st, _, b = self.publish(jid)
        self.assertEqual(st, 409)
        self.assertIn("all 24 lines sit within 6 seconds", b["detail"])
        self.assertFalse(jcall(A.app, "GET", f"/api/jobs/{jid}")[2]["video_check"]["ok"])    # and its page says so too
        save_lines(os.path.join(A.JOBS, jid, "words.json"), lines(24), [])      # its lines are put right
        self.assertEqual(self.publish(jid)[0], 200)

    def test_a_version_of_it_too(self):
        jid = self.song("Versioned", lines(24, 0.2, 0.0))
        vd = os.path.join(A.JOBS, jid, "versions", "take")
        os.makedirs(vd)
        open(os.path.join(vd, "out.mp4"), "wb").write(b"version " * 10)
        json.dump({"name": "Take", "mode": "version", "slug": "take", "start": 0.0, "offset": 0.0, "trim_start": 0.0, "aligned": "manual",
                   "made_at": time.time()}, open(os.path.join(vd, "meta.json"), "w"))
        url = f"/api/jobs/{jid}/videos/take/publish"
        self.assertEqual(jcall(A.app, "POST", url)[0], 409)
        self.assertEqual(jcall(A.app, "POST", url, {"anyway": True})[0], 200)

    def test_other_songs_go_out_as_before(self):
        self.assertEqual(self.publish(self.song("Fine", lines(5)))[0], 200)
        self.assertEqual(self.publish(self.song("Unreadable", lines(5), junk=True))[0], 200)   # can't tell: nothing is said

    def test_the_sound_measured_at_the_last_publish_counts(self):
        jid = self.song("Known", lines(5), silent=True)
        size = os.path.getsize(A.job_path(jid, "out.mp4"))
        L.write(A.job_path(jid), {"v": L.V, "base": "x", "size": size, "lufs": -12.0})
        self.assertEqual(A.unsingable(jid), "")
        L.write(A.job_path(jid), {"v": L.V, "base": "x", "size": size + 1, "lufs": -12.0})    # another video since then
        self.assertIn("nothing to hear", A.unsingable(jid))

    def test_levels(self):
        d = os.path.join(A.JOBS, self.song("Levels", lines(5), silent=True))
        self.assertEqual(L.level(os.path.join(d, "out.mp4")), L.FLOOR)
        self.assertIsNone(L.level(os.path.join(d, "words.json")))
        self.assertIsNone(L.level(os.path.join(d, "missing.mp4")))
        video(os.path.join(d, "loud.mp4"), 4)
        self.assertGreater(L.level(os.path.join(d, "loud.mp4")), -40)


if __name__ == "__main__":
    unittest.main()
