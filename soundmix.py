"""The sound of a made song: the instrumental, but the video's own sound where nobody sings and somebody talks (an intro, a
skit, an outro). The pipeline finds those stretches when it makes the song. When a line is later added or moved into
one of them, the singer would still be heard under a line people sing. Then only the sound is mixed again: the kept
stretches minus the singing (cut). The picture is copied, not encoded again.

    kept0 = original(job_dir, job)          the stretches the render kept (out.mp4's time)
    now   = current(job_dir, job)           ... and the ones out.mp4 has now
    want  = cut(kept0, sung(lines, offset)) what it should have with these lines
    if stale(now, want, singing): mix(...)  a new file, checked; the caller puts it in place

How it's mixed: from the downloaded video and the separated instrumental while they are still in the work folder, else from
the song's own files: out.mp4 plus or minus vocals.m4a in the stretches that change (out = instrumental + kept x vocals), at
the level the singer really has in the video (voice_level: the separation saves the voices up to 1.7 times quieter).
"""
import json, os, re, subprocess

PAD, LEAST, FADE = 0.5, 2.0, 1.0      # seconds free around the singing, shortest stretch worth keeping, crossfade
PAUSE = 2.5                           # a pause this long inside a line isn't singing
HEARD = 0.8                           # seconds of singing under the original sound that make a new mix worth it
END = 1e6
LINE = re.compile(r"(sound redone for the lines as they are now: )?kept the video's own sound (.*)")


def _spans(text):
    """The stretches in a pipeline.log line (whole seconds from the pipeline, tenths from here)."""
    out = [[-FADE, float(m[1])] for m in [re.search(r"for its first ([\d.]+)s", text)] if m]
    out += [[float(a) if float(a) > 0 else -FADE, float(b)] for a, b in re.findall(r"([\d.]+)-([\d.]+)s \(talking", text)]
    out += [[float(m[1]), END] for m in [re.search(r"after ([\d.]+)s", text)] if m]
    return out


def describe(spans):
    """The same in words, for pipeline.log and the song's log."""
    say = [f"for its first {b:.1f}s (before the song)" if a <= 0 else f"after {a:.1f}s (after the song)" if b >= END
           else f"at {a:.1f}-{b:.1f}s (talking or a scene)" for a, b in spans]
    return ", ".join(say) or "nowhere"


def _logged(job_dir):
    """(what the last render kept, what the last new mix after it kept or None), from pipeline.log."""
    try:
        text = open(os.path.join(job_dir, "pipeline.log"), encoding="utf-8", errors="replace").read()
    except OSError:
        return [], None
    last = text.rfind("@step render")     # a song made again: only its last run counts
    render, redone = [], None
    for redo, what in LINE.findall(text[max(0, last):]):
        if redo:
            redone = _spans(what)
        else:
            render, redone = _spans(what), None
    return render, redone


def plain(spans):
    """For JSON: null = to the end of the video."""
    return [[a, None if b is None or b >= END else b] for a, b in spans]


def trimmed(spans, start):
    """The same stretches in the time of a video cut at `start`."""
    out = []
    for a, b in spans:
        a, b = float(a), END if b is None else float(b)
        a, b = -FADE if a - start <= 0 else a - start, b if b >= END else b - start
        if b > 0.2:
            out.append([a, b])
    return out


def original(job_dir, job):
    """The stretches where the render kept the video's own sound, in out.mp4's time (a trimmed song's too)."""
    r = job.get("result") or {}
    spans = r["kept"] if isinstance(r.get("kept"), list) else _logged(job_dir)[0]
    return trimmed(spans, float((job.get("trim") or {}).get("start") or 0.0))


def current(job_dir, job):
    """The stretches out.mp4 keeps now: the last new mix's (job["sound"], or its log line), else the render's."""
    s = job.get("sound")
    if isinstance(s, dict) and isinstance(s.get("kept"), list):
        return [[float(a), END if b is None else float(b)] for a, b in s["kept"]]
    redone = None if job.get("trim") else _logged(job_dir)[1]
    return redone if redone is not None else original(job_dir, job)


def sung(lines, offset=0.0):
    """[(from, to)] when somebody sings a line, from its words; backing lines are nobody's to sing."""
    out = []
    for l in lines:
        if l.get("backing") or not l.get("words"):
            continue
        a, b = l["words"][0][0], l["words"][0][1]
        for s, e, _ in l["words"][1:]:
            if s - b > PAUSE:
                out.append((a + offset, b + offset))
                a = s
            b = max(b, e)
        out.append((a + offset, b + offset))
    return sorted(out)


def cut(spans, singing):
    """The kept stretches without the singing (PAD seconds free on both sides); bits under LEAST seconds go."""
    out = []
    for a, b in spans:
        parts = [(a, b)]
        for s, e in singing:
            s, e = s - PAD, e + PAD
            parts = [q for x, y in parts for q in ([(x, y)] if e <= x or s >= y else [(x, s), (e, y)]) if q[1] - q[0] > 0.05]
        out += [[round(x, 2), y if y >= END else round(y, 2)] for x, y in parts if (y if x <= 0 else y - x) >= LEAST]
    return out


def _overlap(a, b, spans):
    return sum(max(0.0, min(b, y) - max(a, x)) for x, y in spans)


def stale(now, want, singing):
    """Is a new mix worth it? Somebody sings under the original sound, or talking that should be heard isn't."""
    under = sum(_overlap(s, e, [(x if x <= 0 else x + PAD, y if y >= END else y - PAD) for x, y in now]) for s, e in singing)
    if under >= HEARD:
        return True
    return any(min(y, x + 600) - max(0.0, x) - _overlap(max(0.0, x), min(y, x + 600), now) >= LEAST for x, y in want)


def gain(spans):
    """ffmpeg expression: 1 where the video's own sound is kept, 0 elsewhere, FADE seconds between."""
    t = [f"clip(({b:.2f}-t)/{FADE:g},0,1)" if a <= 0 else f"clip((t-{a:.2f})/{FADE:g},0,1)" if b >= END
         else f"min(clip((t-{a:.2f})/{FADE:g},0,1),clip(({b:.2f}-t)/{FADE:g},0,1))" for a, b in spans]
    g = t[0] if t else "0"
    for x in t[1:]:
        g = f"max({g},{x})"
    return g


def voice_level(out, voc, sr=22050):
    """How much louder the singer is in the video's own sound than in vocals.m4a (mono samples of the same stretch): 1.0 to
    1.9, None when there's too little singing. The music that leaks into the vocals would pull a plain comparison up, so
    it's the level most of the voice's loud spots (in time and frequency) agree on. Measured on 82 songs against the clean
    instrumental: the singer left after the mix went from -17.7 to -22.4 dB (the best this mix can do)."""
    import numpy as np
    n, hop, m = 2048, 512, min(len(out), len(voc))
    if m < sr:
        return None
    at = np.arange(0, m - n, hop)[:, None] + np.arange(n)
    win, band = np.hanning(n), slice(int(200 * n / sr), int(5000 * n / sr))
    o, v = (np.fft.rfft(x[at] * win, axis=1)[:, band] for x in (np.asarray(out, np.float64), np.asarray(voc, np.float64)))
    p = np.abs(v) ** 2
    q = o * np.conj(v) / (p + 1e-12)
    use = (p > max(0.1 * np.percentile(p, 90), 1e-4 * p.max(), 1e-9)) & (np.abs(q.imag) < 0.06) & (q.real > 0.9) & (q.real < 2.8)
    if use.sum() < 200:
        return None
    h, e = np.histogram(q.real[use], bins=np.arange(0.9, 2.8, 0.01))
    mode = e[int(np.argmax(np.convolve(h, np.exp(-0.5 * (np.arange(-9, 10) / 3.0) ** 2), "same")))] + 0.005
    return round(max(1.0, float(np.median(q.real[use & (np.abs(q.real - mode) < 0.06)]))), 3)


def level_in(video, vocals, kept, most=60.0):
    """voice_level over the stretches where `video` has the singer, up to `most` seconds of them. None: can't tell."""
    import numpy as np
    out, left = ([], []), most
    end = min(length(video), length(vocals))
    for a, b in sorted(kept, key=lambda s: s[0] - min(s[1], end)):
        a, b = max(0.0, a) + FADE, min(b - FADE, end, max(0.0, a) + FADE + left)
        if b - a < 1.0:
            continue
        x = [np.frombuffer(subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{a:.3f}", "-t", f"{b - a:.3f}", "-i", f, "-map", "0:a:0", "-ac", "1",
                                           "-ar", "22050", "-f", "f32le", "-"], capture_output=True).stdout, np.float32) for f in (video, vocals)]
        n = min(map(len, x))
        for y, z in zip(out, x):
            y.append(z[:n])
        left -= b - a
        if left < 1.0:
            break
    return voice_level(np.concatenate(out[0]), np.concatenate(out[1])) if out[0] else None


def length(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path], capture_output=True, text=True)
    return float(r.stdout.strip() or 0)


def mix(video, vocals, now, want, out, source=None, inst=None, voice=1.0):
    """Write `out`: `video`'s picture with the sound that keeps the original only in `want`. source and inst: the downloaded
    video and the separated instrumental, when both are still there; without them voice is the singer's level (level_in).
    Raises RuntimeError when it can't."""
    fmt = "aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo"
    if source and inst:
        args = ["-i", video, "-i", source, "-i", inst]
        g = gain(want)
        graph = (f"[1:a:0]{fmt},volume='{g}':eval=frame:precision=float[o];[2:a:0]{fmt},volume='1-({g})':eval=frame:precision=float[i];"
                 "[o][i]amix=inputs=2:duration=shortest:normalize=0[a]") if want else f"[2:a:0]{fmt}[a]"
    else:
        args = ["-i", video, "-i", vocals]
        graph = (f"[0:a:0]{fmt}[m];[1:a:0]{fmt},volume='{voice:.3f}*(({gain(want)})-({gain(now)}))':eval=frame:precision=float[v];"
                 "[m][v]amix=inputs=2:duration=first:normalize=0[a]")
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", *args, "-filter_complex", graph, "-map", "0:v:0", "-map", "[a]", "-c:v", "copy",
                        "-c:a", "aac", "-b:a", "192k", "-t", f"{length(video):.3f}", "-movflags", "+faststart", out], capture_output=True, text=True)
    if r.returncode or not os.path.exists(out):
        raise RuntimeError("couldn't mix the sound: " + ((r.stderr or "").strip().splitlines() or ["ffmpeg failed"])[-1][:200])
    if abs(length(out) - length(video)) > 0.3:
        os.remove(out)
        raise RuntimeError("couldn't mix the sound: its length came out wrong")
