"""The sound under the lines (soundmix.py): when a line is added or moved into a stretch that kept the video's own sound, the
sound is mixed again without the singer; the picture stays; a publish never goes out with the old one. Real ffmpeg on
tiny tone files, no model, no GPU."""
import json, os, subprocess, time, unittest
from unittest import mock

import numpy as np

from tests import _env  # noqa: F401  (must come first: throwaway folders)
from tests.test_agents import api, make_song
import app as A  # noqa: E402
import soundmix as S  # noqa: E402

ME = {"X-authentik-username": "alex"}
W = lambda *t: {"words": [[a, b, w] for a, b, w in t]}
MUSIC, VOICE, SR, LONG = 440, 1000, 16000, 40.0


def media(jid, kept, voice=(12.0, 24.0), level=1.0, fps=5):
    """out.mp4 as the pipeline renders it (music, and the voice only in the kept stretches), vocals.m4a (the voice; in the
    video it's `level` times louder)."""
    v = f"between(t,{voice[0]},{voice[1]})"
    src = ["-f", "lavfi", "-i", f"sine=frequency={MUSIC}:sample_rate=44100:duration={LONG}", "-f", "lavfi", "-i", f"sine=frequency={VOICE}:sample_rate=44100:duration={LONG}"]
    ff = lambda *a: subprocess.run(["ffmpeg", "-v", "error", "-y", *a], check=True)
    ff("-f", "lavfi", "-i", f"color=c=blue:s=64x48:r={fps}:d={LONG}", *src, "-filter_complex",
       f"[1:a]volume=0.5[m];[2:a]volume='0.5*({v})*({S.gain(kept)})':eval=frame[v];[m][v]amix=inputs=2:normalize=0[a]", "-map", "0:v", "-map", "[a]",
       "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-b:a", "128k", A.job_path(jid, "out.mp4"))
    ff(*src[4:], "-af", f"volume='{0.5 / level}*({v})':eval=frame", "-c:a", "aac", "-b:a", "128k", A.job_path(jid, "vocals.m4a"))


def heard(path, freq, a, b):
    """How loud a tone is between a and b seconds (1 = as in the source)."""
    x = np.frombuffer(subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-map", "0:a:0", "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                                     capture_output=True, check=True).stdout, np.float32)[int(a * SR):int(b * SR)]
    t = np.arange(len(x)) / SR
    return float(2 * abs(np.mean(x * np.exp(-2j * np.pi * freq * t))) / (0.125 * 0.5))


class Spans(unittest.TestCase):
    LOG = ("10:00:00 @step render\n10:00:05 @info kept the video's own sound for its first 9s (before the song), at 0-3s (talking or a scene), "
           "at 157-169s (talking or a scene), after 267s (after the song)\n")

    def job(self, log, **kw):
        jid = make_song(**kw)
        open(A.job_path(jid, "pipeline.log"), "w").write(log)
        return A.job_path(jid), A.load(jid)

    def test_read_back_from_the_log(self):
        d, j = self.job(self.LOG)
        self.assertEqual(S.original(d, j), [[-1.0, 9.0], [-1.0, 3.0], [157.0, 169.0], [267.0, S.END]])
        self.assertEqual(S.current(d, j), S.original(d, j))
        redone = "12:00:00 @info sound redone for the lines as they are now: kept the video's own sound after 270.2s (after the song)\n"
        d, j = self.job(self.LOG + redone)
        self.assertEqual((len(S.original(d, j)), S.current(d, j)), (4, [[270.2, S.END]]))
        d, j = self.job(self.LOG + redone.replace("after 270.2s (after the song)", S.describe([])))
        self.assertEqual(S.current(d, j), [])
        d, j = self.job(self.LOG + redone + "\n==== remade ====\n13:00:00 @step render\n13:00:09 @step done\n")   # made again: nothing kept
        self.assertEqual((S.original(d, j), S.current(d, j)), ([], []))

    def test_what_is_written_is_what_is_read(self):
        spans = [[-1.0, 9.5], [20.0, 25.3], [100.0, S.END]]
        self.assertEqual(S._spans(S.describe(spans)), spans)

    def test_from_the_render_and_a_trim(self):
        d, j = self.job("", result={"duration": 60.0, "kept": [[-1.0, 9.0], [20.0, 30.0], [50.0, None]]}, trim={"start": 12.0, "end": None})
        self.assertEqual(S.original(d, j), [[8.0, 18.0], [38.0, S.END]])

    def test_the_singing_is_cut_out(self):
        self.assertEqual(S.cut([[-1.0, 28.0], [98.0, 105.0]], [(23.4, 26.0), (97.0, 106.0)]), [[-1.0, 22.9]])
        self.assertEqual(S.cut([[10.0, 30.0]], [(15.0, 20.0)]), [[10.0, 14.5], [20.5, 30.0]])
        self.assertEqual(S.cut([[100.0, S.END]], [(99.0, 104.0)]), [[104.5, S.END]])

    def test_who_sings_when(self):
        lines = [W((1, 2, "a"), (2.1, 3, "b"), (8, 9, "c")), dict(W((20, 30, "ooh")), backing=True)]
        self.assertEqual(S.sung(lines, 1.0), [(2, 4), (9, 10)])

    def test_when_a_new_mix_is_worth_it(self):
        now = [[10.0, 30.0]]
        self.assertTrue(S.stale(now, [[10.0, 14.5], [20.5, 30.0]], [(15.0, 20.0)]))
        self.assertFalse(S.stale(now, [[10.0, 29.0]], [(29.2, 33.0)]))                  # only touches its edge
        self.assertTrue(S.stale([[10.0, 14.5]], [[10.0, 30.0]], []))                   # the line went away: the talk comes back
        self.assertFalse(S.stale([], [], [(5, 9)]))


class NewMix(unittest.TestCase):
    def setUp(self):
        A._sound_due.clear()
        self.p = mock.patch.object(A, "SOUND_WAIT", 0.0)
        self.p.start()
        self.jid = make_song([W((2.0, 3.0, "one"), (3.0, 4.0, "two")), W((30.0, 32.0, "last"))], result={"duration": LONG, "kept": [[10.0, 26.0]]})
        media(self.jid, [[10.0, 26.0]])
        self.out = A.job_path(self.jid, "out.mp4")

    def tearDown(self):
        self.p.stop()
        A._sound_due.clear()

    def add_line(self, a=14.0, b=20.0):
        ls = api("GET", f"/api/jobs/{self.jid}/lines")[2]["lines"] + [W((a, b, "sung"))]
        st, _, r = api("POST", f"/api/jobs/{self.jid}/lines", {"lines": ls}, headers=ME)
        self.assertEqual(st, 200, r)
        return r

    def wait(self, cond):
        t = time.time()
        while time.time() - t < 30:
            if cond(A.load(self.jid)):
                return A.load(self.jid)
            time.sleep(0.1)
        self.fail(A.load(self.jid).get("video_task"))

    def test_after_an_edit(self):
        self.assertGreater(heard(self.out, VOICE, 15, 19), 0.8)
        self.assertTrue(self.add_line()["sound"])
        j = self.wait(lambda j: j.get("sound") and not j["video_task"]["running"])
        self.assertLess(heard(self.out, VOICE, 14.2, 19.8), 0.15)                      # nobody else sings under the line
        self.assertGreater(heard(self.out, VOICE, 22, 23.5), 0.8)                      # the talk after it is still there
        for a, b in ((1, 9), (15, 19), (30, 38)):
            self.assertAlmostEqual(heard(self.out, MUSIC, a, b), 1.0, delta=0.12)
        self.assertEqual(j["sound"]["kept"], [[10.0, 13.5], [20.5, 26.0]])
        self.assertTrue(j["video_v"])
        self.assertIsNone(A.sound_plan(self.jid))
        # the line goes again: so does the reason, and the talk comes back
        api("POST", f"/api/jobs/{self.jid}/lines/undo", {}, headers=ME)
        self.wait(lambda j: j["sound"]["kept"] == [[10.0, 26.0]] and not j["video_task"]["running"])
        self.assertGreater(heard(self.out, VOICE, 15, 19), 0.8)

    def test_from_the_source_files_when_they_are_there(self):
        subprocess.run(["cp", self.out, f"{A.C.WORK}/abcdefghijk.mp4"], check=True)     # (any video with the voice where it was kept)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=frequency={MUSIC}:sample_rate=44100:duration={LONG}", "-af", "volume=0.5",
                        f"{A.C.WORK}/abcdefghijk-inst.wav"], check=True)
        try:
            self.add_line()
            self.wait(lambda j: j.get("sound") and not j["video_task"]["running"])
            self.assertLess(heard(self.out, VOICE, 14.2, 19.8), 0.02)
            self.assertGreater(heard(self.out, VOICE, 22, 23.5), 0.8)
        finally:
            os.remove(f"{A.C.WORK}/abcdefghijk.mp4"), os.remove(f"{A.C.WORK}/abcdefghijk-inst.wav")

    def test_a_publish_waits_for_it(self):
        with mock.patch.object(A, "SOUND_WAIT", 600.0):
            self.add_line()
        st, _, r = api("POST", f"/api/jobs/{self.jid}/publish", {}, headers=ME)
        self.assertEqual(st, 200, r)
        lib = f"{A.MV_DIR}/{r['name']}.mp4"
        self.assertLess(heard(lib, VOICE, 14.2, 19.8), 0.15)
        self.assertFalse(A.load(self.jid)["unpublished_changes"])

    def test_a_publish_goes_on_when_it_fails(self):
        with mock.patch.object(A, "SOUND_WAIT", 600.0), mock.patch.object(A.soundmix, "mix", side_effect=RuntimeError("no")):
            self.add_line()
            t = time.time()
            self.assertEqual(api("POST", f"/api/jobs/{self.jid}/publish", {}, headers=ME)[0], 200)
            self.assertLess(time.time() - t, 10)
        self.assertGreater(heard(self.out, VOICE, 15, 19), 0.8)                        # the file is as it was

    def test_the_singer_is_louder_in_the_video_than_in_the_vocals(self):
        media(self.jid, [[10.0, 26.0]], level=1.4)
        self.add_line()
        j = self.wait(lambda j: j.get("sound") and not j["video_task"]["running"])
        self.assertAlmostEqual(j["sound"]["voice"], 1.4, delta=0.03)
        self.assertLess(heard(self.out, VOICE, 14.2, 19.8), 0.08)                      # (0.4 when taken out as it's saved)
        api("POST", f"/api/jobs/{self.jid}/lines/undo", {}, headers=ME)                # and back at that level
        self.wait(lambda j: j["sound"]["kept"] == [[10.0, 26.0]] and not j["video_task"]["running"])
        self.assertAlmostEqual(heard(self.out, VOICE, 15, 19), 1.0, delta=0.1)

    def test_a_singer_far_louder_than_in_the_vocals(self):
        media(self.jid, [[10.0, 26.0]], level=2.4)
        self.assertAlmostEqual(S.level_in(self.out, A.job_path(self.jid, "vocals.m4a"), [[10.0, 26.0]]), 2.4, delta=0.05)

    def test_many_mixes_keep_the_length(self):
        """A picture of 7 frames a second lost up to 0.4 s with every mix, until the next one was refused."""
        media(self.jid, [[10.0, 26.0]], fps=7)
        first = S.length(self.out)
        for k in range(6):
            tmp = A.job_path(self.jid, "next.mp4")
            S.mix(self.out, A.job_path(self.jid, "vocals.m4a"), [[10.0, 26.0]], [[10.0, 26.0]], tmp)
            os.replace(tmp, self.out)
        self.assertAlmostEqual(S.length(self.out), first, delta=0.05)

    def test_a_first_trim_that_fails_changes_nothing(self):
        json.dump({"duration": LONG, "kept": [[10.0, 26.0]]}, open(A.job_path(self.jid, "result.json"), "w"))
        real, long = A.trimtools._cut, lambda f: S.length(A.job_path(self.jid, f))

        def cut(src, dst, start, end, video):
            if not video:
                raise RuntimeError("no room left")
            return real(src, dst, start, end, video)
        with mock.patch.object(A.trimtools, "_cut", cut), self.assertRaises(RuntimeError):
            api("POST", f"/api/jobs/{self.jid}/trim", {"start": 3.0, "drop_lines": True}, headers=ME)
        self.assertAlmostEqual(long("out.mp4"), LONG, delta=0.2)
        self.assertEqual([f for f in os.listdir(A.job_path(self.jid)) if f.startswith("trimming-")], [])
        # a studio that stopped between the two files (before this it could happen with every failure)
        real(A.job_path(self.jid, "untrimmed/out.mp4"), self.out, 3.0, None, True)
        self.trim(3.0)
        for f in ("out.mp4", "vocals.m4a"):
            self.assertAlmostEqual(long(f), LONG - 3, delta=0.2)
        self.trim(0)
        for f in ("out.mp4", "vocals.m4a"):
            self.assertAlmostEqual(long(f), LONG, delta=0.2)

    def trim(self, start, end=None):
        st, _, r = api("POST", f"/api/jobs/{self.jid}/trim", {"start": start, "end": end, "drop_lines": True}, headers=ME)
        self.assertEqual(st, 200, r)

    def mixed(self):
        """The mix that's needed now is made (or none is); returns the job."""
        A.sound_ready(self.jid)
        self.assertIsNone(A.sound_plan(self.jid))
        return A.load(self.jid)

    def test_a_song_trimmed_before_this_was_noted(self):
        """... or remade since: its trim changes, and the talk keeps its one voice (it had two)."""
        json.dump({"duration": LONG, "kept": [[10.0, 26.0]]}, open(A.job_path(self.jid, "result.json"), "w"))
        self.trim(1.5)
        for start in (1.0, 0.5):
            job = A.load(self.jid)
            job.pop("sound_full"), job.pop("sound", None)                              # as such a song is
            A.save(self.jid, job)
            self.trim(start)
            job = self.mixed()
            self.assertEqual(job["sound"]["kept"], [[10.0 - start, 26.0 - start]])
            self.assertAlmostEqual(heard(self.out, VOICE, 15 - start, 23 - start), 1.0, delta=0.15)

    def test_trim_whole_again_a_new_line_trim(self):
        """The second trim cuts the song as it is then, not the copy from the first one."""
        json.dump({"duration": LONG, "kept": [[10.0, 26.0]]}, open(A.job_path(self.jid, "result.json"), "w"))
        self.trim(1.5)
        self.trim(0)
        self.assertFalse(os.path.exists(A.job_path(self.jid, "untrimmed")))
        self.add_line()
        self.mixed()
        self.assertLess(heard(self.out, VOICE, 14.2, 19.8), 0.15)
        self.trim(1.0)
        self.mixed()
        self.assertLess(heard(self.out, VOICE, 13.2, 18.8), 0.15)
        self.assertGreater(heard(self.out, VOICE, 21, 22.5), 0.8)

    def test_backing_vocals_stay_as_they_were_rendered(self):
        """The box for the next remake says no backing; this render has them, so it isn't mixed from the bare instrumental."""
        for f in ("abcdefghijk.mp4", "abcdefghijk-inst.wav"):
            open(f"{A.C.WORK}/{f}", "w").close()
        real, seen = A.soundmix.mix, []
        try:
            for keep, rendered, n in ((False, True, 0), (True, False, 2)):
                job = A.load(self.jid)
                job["keep_backing"], job["result"] = keep, dict(job["result"], backing=rendered)
                job.pop("sound", None)
                A.save(self.jid, job)
                with mock.patch.object(A.soundmix, "mix", lambda *a, **kw: seen.append(len(a) - 5) or real(*a[:5], **kw)):
                    A._mix_sound(self.jid, ([[10.0, 26.0]], [[10.0, 26.0]]), lambda *a: None)
                self.assertEqual(seen[-1], n)
        finally:
            os.remove(f"{A.C.WORK}/abcdefghijk.mp4"), os.remove(f"{A.C.WORK}/abcdefghijk-inst.wav")

    def video(self, key="replace", **kw):
        """A custom video of this song (its picture is the same blue here)."""
        d = A.videoswap.entry_dir(A.job_path(self.jid), key)
        os.makedirs(d, exist_ok=True)
        meta = dict({"mode": "replace" if key == "replace" else "version", "slug": key, "name": None if key == "replace" else "Mia's version",
                     "start": 0.0, "offset": 0.0, "aligned": "sound", "fill": "hold", "lead": "hold", "stale": False, "made_at": time.time()}, **kw)
        if key == "replace":
            subprocess.run(["cp", self.out, A.videoswap.official_backup(A.job_path(self.jid))], check=True)
        else:
            subprocess.run(["cp", self.out, A.videoswap.entry_video(A.job_path(self.jid), key)], check=True)
        A.videoswap.save_meta(d, meta)
        return d

    def rerendered(self, fail=()):
        """videoswap.rerender: the official file's sound again, or a failure for these keys."""
        def go(jd, key, realign=False, **kw):
            self.asked.append((key, realign))
            if key in fail:
                raise RuntimeError("no")
            subprocess.run(["cp", A.videoswap.official_file(jd), A.videoswap.entry_video(jd, key)], check=True)
            m = A.videoswap.load_meta(A.videoswap.entry_dir(jd, key))
            m.update(stale=False, realign=False)
            A.videoswap.save_meta(A.videoswap.entry_dir(jd, key), m)
            return m
        self.asked = []
        return mock.patch.object(A.videoswap, "rerender", go)

    def test_a_custom_video_that_fails_isnt_published_with_the_old_sound(self):
        self.video()
        with self.rerendered(fail=("replace",)), mock.patch.object(A, "SOUND_WAIT", 600.0):
            self.add_line()
            st, _, r = api("POST", f"/api/jobs/{self.jid}/publish", {}, headers=ME)
        self.assertEqual((st, "Re-render" in str(r)), (409, True), r)
        self.assertLess(heard(A.videoswap.official_backup(A.job_path(self.jid)), VOICE, 14.2, 19.8), 0.15)
        self.assertGreater(heard(self.out, VOICE, 15, 19), 0.8)                        # theirs still has the old one, and says so
        self.assertTrue(A.videoswap.load_meta(A.videoswap.replace_dir(A.job_path(self.jid)))["stale"])
        self.assertTrue(A.load(self.jid).get("video_v"))                               # (the page fetches the official one again)

    def test_a_version_gets_the_sound_before_its_published(self):
        self.video("mia-s-version", realign=True)
        with self.rerendered(), mock.patch.object(A, "SOUND_WAIT", 600.0):
            self.add_line()
            st, _, r = api("POST", f"/api/jobs/{self.jid}/videos/mia-s-version/publish", {}, headers=ME)
        self.assertEqual(st, 200, r)
        self.assertEqual(self.asked, [("mia-s-version", True)])                        # lined up again, as it still had to be
        self.assertLess(heard(f"{A.MV_DIR}/{r['name']}.mp4", VOICE, 14.2, 19.8), 0.15)

    def test_a_remake_that_keeps_the_added_line(self):
        self.add_line()
        self.wait(lambda j: j.get("sound") and not j["video_task"]["running"])
        media(self.jid, [[10.0, 26.0]])                                                # the new render kept the talk again
        json.dump({"duration": LONG, "kept": [[10.0, 26.0]]}, open(A.job_path(self.jid, "result.json"), "w"))
        open(A.job_path(self.jid, "pipeline.log"), "a").write("13:00:00 @step render\n13:00:09 @info kept the video's own sound at 10-26s (talking or a scene)\n")
        job = A.load(self.jid)
        job.update(status="running", remade=time.time(), started=time.time())
        A.save(self.jid, job)
        A._finish(self.jid, 0, "", False, "here")
        self.wait(lambda j: j.get("sound") and not j["video_task"]["running"])
        self.assertLess(heard(self.out, VOICE, 14.2, 19.8), 0.15)

    def test_no_reason_no_mix(self):
        r = self.add_line(27.5, 29.0)
        self.assertNotIn("sound", r)
        self.assertIs(A._start_sound(self.jid), False)

    def test_busy_with_a_video(self):
        self.add_line()
        job = A.load(self.jid)
        A.claim_video(job, "the replacement video")
        A.save(self.jid, job)
        self.assertIsNone(A._start_sound(self.jid))


if __name__ == "__main__":
    unittest.main()
