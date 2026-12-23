"""A song's pictures for the TV, printed once: frames of its own video, chosen by rule, drawn in the comic style of the singer's country (comicpage.py,
comics/) and kept with the song. Players only show them (contract §1 `print`; Encore's Karaoke box look); nothing is ever drawn on a TV.

    rec = make(song, video, out, frame=None, style=None)      writes <id>.<rev>.<kind>.webp|woff into `out` and returns the song's record
    write_index(out, {id: rec}, numbers)                       prints.json, written last and at once: the records and every song's number
    read_index(out), remove(out, song_id)

    kinds: big 1920x1080 (the page's large panel, and the whole screen when the page opens), card 960x540, row 520x188, d1..d4 (the page's
    details: comicpage.ROOM), and the title's own letters where the look's fonts lack them: sign.woff, words.woff.
    rev: another one for every other frame, style, title or engine. A file never changes, so a player may keep it for ever.

One song: about 4 s of looking through its film (key frames only) and 5 s of drawing, on the processor alone; no network. How a frame is chosen:
bright, sharp, full of contrast and best with a face of the right size near the middle, seen from the front (YuNet, comics/README.md); the next ones
as unlike it as can be. Then the best few are drawn and looked at: where a frame drowns in ink or fades into the paper, or its face gets lost,
another one is taken. make() returns more than players get (public() keeps their part): what was seen in the film, so that another frame or style
needs no second look through it."""
import hashlib, io, json, os, re, shutil, subprocess, threading, time

import numpy as np
from PIL import Image, ImageFilter

import comicpage
import config as C
import fonts

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "comics")
V, ENGINE = 1, 1               # the record's version; ENGINE is counted up when choosing, cutting or drawing changes (then everything is printed again)
INDEX = "prints.json"
FIELDS = ("v", "id", "rev", "style", "country", "turn", "page", "read", "paper", "ink", "line", "edge", "double", "pair", "title", "hue", "big", "d", "letters", "seen", "frame")
BIG, CARD, ROW = (1920, 1080), (960, 540), (520, 188)
TRY = (640, 360)               # the size a frame is tried out in (a third of the card's time)
STILL_ZOOM = (1.0, 1.3, 1.7, 2.2, 1.15)    # a film that is one standing picture: its "other frames" are closer cuts of it
ROOM_FACE = 0.55                           # the most of a cut's height a face takes, where the picture has room above and below
ROW_K, ROW_DOTS = 2.1, 3.0     # pixels of a row picture for one of the lab's: finer lines than on the page, but the film's dots as large as there (a TV shows it at half size)
FEW = {"bands": 32, "cut": 32, "spot": 48, "separate": 64}   # drawn with few inks: brought down to so many colours (inks and the soft edges between them) and kept without loss; a lossy file smears dots

SMALL, MOST = 640, 80          # the copies the choosing works with are this wide; at most so many are looked at
FACE, FACE_H = 0.7, 0.08       # a face counts from this score (at 0.62 shoulders have faces) and from this share of the height
ALIKE, UNLIKE = 9.0, 34.0      # frames whose small copies differ by less are the same picture; from UNLIKE on they are as good as can be
READS, READS_LINE = 0.5, 0.45  # likeness of drawing and frame from which a picture counts as readable (a style of lines alone: a little less) ...
DRAWN_FACE = 0.55              # ... or the face model finds the face in the drawing as well, with this score
COMBS = 0.008                  # a frame with combs in so much of it may come from an interlaced film
TWICE = 16                     # so many of the best frames have their face looked at again, closer
TRIED = 4                      # so many of the best frames are drawn before one is taken; when none of them reads, the others too
PLAIN = "#8a6a5a"              # the hue of a film without colours (Encore's own for songs without one)


# ---------- the film ----------
def _run(cmd):
    if shutil.which("nice") and os.nice(0) < 10:       # (never in the way of the Studio itself)
        cmd = ["nice", "-n", "10"] + cmd
    return subprocess.run(cmd, capture_output=True, stdin=subprocess.DEVNULL, timeout=300)


def probe(path):
    """{"w", "h", "dur", "fields": flagged as interlaced} of a video; ValueError when there's no picture in it."""
    r = _run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,field_order:format=duration", "-of", "json", path])
    try:
        d = json.loads(r.stdout or b"{}")
        s = d["streams"][0]
        return {"w": int(s["width"]), "h": int(s["height"]), "dur": float(d["format"]["duration"]), "fields": s.get("field_order") not in (None, "progressive", "unknown")}
    except (KeyError, IndexError, TypeError, ValueError):
        raise ValueError("no video in " + os.path.basename(path)) from None


def looks(path, info):
    """Key frames from all over the film, SMALL wide: [(second, picture)]. Not its first and last moments: fades, titles, the label's logo."""
    H, dur = max(2, round(SMALL * info["h"] / info["w"] / 2) * 2), info["dur"]
    a, b = max(1.0, dur * 0.02), dur - max(3.0, dur * 0.05)
    if b - a < 1:
        a, b = 0.0, dur

    def frames(only_keys, pick):
        r = _run(["ffmpeg", "-v", "info", "-nostdin"] + (["-skip_frame", "nokey"] if only_keys else []) + ["-i", path, "-an", "-vf",
                  f"{pick},scale={SMALL}:{H}:flags=area,showinfo", "-fps_mode", "passthrough", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"])
        t = [float(x) for x in re.findall(rb"pts_time:\s*([\d.]+)", r.stderr)]
        n = min(len(t), len(r.stdout) // (SMALL * H * 3))
        px = np.frombuffer(r.stdout, np.uint8)[:n * SMALL * H * 3].reshape(n, H, SMALL, 3)
        return [(t[i], px[i]) for i in range(n)]
    got = frames(True, f"select='between(t,{a:.2f},{b:.2f})'")
    if len(got) < 8:                                    # (hardly any key frames: a look every so often)
        got = frames(False, f"select='between(t,{a:.2f},{b:.2f})',fps={max(0.1, 40 / max(1.0, b - a)):.4f}")
    return got if len(got) <= MOST else [got[int(i * len(got) / MOST)] for i in range(MOST)]


def first_sight(path):
    """The second of the film's first visible picture (many begin black): 5 looks a second over the first 12 s."""
    r = _run(["ffmpeg", "-v", "error", "-nostdin", "-t", "12", "-i", path, "-an", "-vf", "fps=5,scale=64:36:flags=area,format=gray", "-f", "rawvideo", "-"])
    px = np.frombuffer(r.stdout, np.uint8)
    n = px.size // 2304
    px = px[:n * 2304].reshape(n, 2304).astype(np.float32)
    ok = (px.mean(1) > 20) & (px.std(1) > 9)
    return next((round(i / 5, 1) for i in range(n) if ok[i:i + 3].all()), 12.0 if n >= 55 else 0.0)


def _bar(lit, most=0.35):
    """How many rows from the edge belong to a black bar, given each row's share of light. Writing in the bar (subtitles) is part of it."""
    n, k, end = 0, 0, int(len(lit) * most)
    while k < end and lit[k] <= 0.6:            # (writing never fills a row; the picture does)
        if lit[k] <= 0.03:
            n = k + 1
        k += 1
    return n + 1 if n > 1 else n                # (a hair inside: soft edges)


def bars(frames, light=40):
    """(x0, y0, x1, y1) of the picture without the film's black bars, over all its bright frames together (a dark scene has none)."""
    m = np.max([f.max(2) for f in frames if f.mean() > 30] or [frames[0].max(2)], 0) > light
    H, W = m.shape
    rows, cols = m.mean(1), m.mean(0)
    if rows.max() <= 0.03:
        return 0, 0, W, H
    return _bar(cols), _bar(rows), W - _bar(cols[::-1]), H - _bar(rows[::-1])


def _own_bars(px):
    """A frame's own black edges (a film that changes its shape), as its box; only when they are really black."""
    x0, y0, x1, y1 = box = bars([px], 24)
    H, W = px.shape[:2]
    return box if (x1 - x0) * (y1 - y0) >= 0.4 * W * H and px.mean() > 30 else (0, 0, W, H)


def combs(px):
    """The share of a frame that shows combs: rows of two moments in one frame, so a row is less like its neighbours than they are like
    each other. Eight pixels of a row together, or grain would count."""
    w = px.shape[1] // 8 * 8
    g = px[:, :w, 1].reshape(px.shape[0], -1, 8).mean(2)
    up, mid, down = g[:-2], g[1:-1], g[2:]
    return float((((up - mid) * (down - mid) > 100) & (np.abs(up - down) < 10)).mean())


def uncombed(px, again):
    """A frame, its two moments taken apart when it has them. again() -> the same frame through ffmpeg's bwdif. Cloth, grass and scan lines drawn on
    purpose look like combs too: they stay when the moments are taken apart, real ones go."""
    c = combs(px)
    if c > COMBS:
        other = again()
        if other is not None and combs(other) < 0.2 * c:
            return other
    return px


def grab(path, t, box, info, fields=False):
    """One frame at full size, without its bars, or None."""
    k = info["w"] / SMALL
    x0, y0, x1, y1 = [int(v * k) for v in box]
    w, h = (min(x1, info["w"]) - x0) // 2 * 2, (min(y1, info["h"]) - y0) // 2 * 2
    r = _run(["ffmpeg", "-v", "error", "-nostdin", "-ss", f"{max(0.0, t):.3f}", "-i", path, "-frames:v", "1", "-vf",
              ("bwdif=mode=send_frame:deint=all," if fields else "") + f"crop={w}:{h}:{x0}:{y0}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
    return np.frombuffer(r.stdout, np.uint8)[:w * h * 3].reshape(h, w, 3) if len(r.stdout) >= w * h * 3 else None


# ---------- faces ----------
class Faces:
    """Where faces are, by YuNet (a small face model), on the processor. One for all threads."""
    _one, _lock = None, threading.Lock()

    def __init__(self, path=os.path.join(HERE, "faces.onnx")):
        import onnxruntime as ort
        ort.set_default_logger_severity(3)
        o = ort.SessionOptions()
        o.intra_op_num_threads = 4
        self.net = ort.InferenceSession(path, o, providers=["CPUExecutionProvider"])
        self.names, self.input = [x.name for x in self.net.get_outputs()], self.net.get_inputs()[0].name

    @classmethod
    def get(cls):
        with cls._lock:
            cls._one = cls._one or cls()
            return cls._one

    def find(self, px, least=FACE):
        """[(x, y, w, h, score, front, eyes)], the surest first, in shares of the picture. front: 1 = upright with both eyes well apart, 0 = from
        the side or upside down; eyes: how high they stand (y)."""
        h, w = px.shape[:2]
        k = 640 / max(w, h)
        im = np.asarray(Image.fromarray(px).resize((round(w * k), round(h * k)), Image.BILINEAR), np.float32)[:, :, ::-1]
        a = np.zeros((640, 640, 3), np.float32)
        a[:im.shape[0], :im.shape[1]] = im
        out, got = dict(zip(self.names, self.net.run(None, {self.input: a.transpose(2, 0, 1)[None]}))), []
        for s in (8, 16, 32):
            n, box, at = 640 // s, out[f"bbox_{s}"].reshape(-1, 4), out[f"kps_{s}"].reshape(-1, 10)
            sure = np.sqrt(np.clip(out[f"cls_{s}"].reshape(-1), 0, 1) * np.clip(out[f"obj_{s}"].reshape(-1), 0, 1))
            for i in np.where(sure >= least)[0]:
                r, c = divmod(int(i), n)
                fw, fh = float(np.exp(box[i, 2]) * s), float(np.exp(box[i, 3]) * s)
                dx, dy = float(at[i, 2] - at[i, 0]) * s, float(at[i, 3] - at[i, 1]) * s
                lean = abs(float(np.degrees(np.arctan2(dy, dx))))
                front = min(1.0, max(0.0, (float(np.hypot(dx, dy)) / fw - 0.16) / 0.2)) * (1 if lean < 25 else max(0.2, 1 - (lean - 25) / 40))
                got.append((float((c + box[i, 0]) * s) - fw / 2, float((r + box[i, 1]) * s) - fh / 2, fw, fh, float(sure[i]), front, float((at[i, 1] + at[i, 3]) / 2 + r) * s))
        got.sort(key=lambda f: -f[4])
        keep = []
        for f in got:
            over = lambda g: max(0, min(f[0] + f[2], g[0] + g[2]) - max(f[0], g[0])) * max(0, min(f[1] + f[3], g[1] + g[3]) - max(f[1], g[1]))   # noqa: E731, B023
            if all(over(g) / (f[2] * f[3] + g[2] * g[3]) < 0.18 for g in keep):
                keep.append(f)
        return [(f[0] / k / w, f[1] / k / h, f[2] / k / w, f[3] / k / h, f[4], f[5], f[6] / k / h) for f in keep[:8] if f[3] / k / h >= FACE_H]


# ---------- choosing ----------
def _edge(px):
    """The strength of a picture's sharpest edges."""
    g = px.astype(np.float32) @ np.array([0.299, 0.587, 0.114], np.float32)
    return g, float(np.percentile(np.abs(4 * g[1:-1, 1:-1] - g[:-2, 1:-1] - g[2:, 1:-1] - g[1:-1, :-2] - g[1:-1, 2:]), 95)) if min(g.shape) > 2 else 0.0


def rate(px):
    """How well a frame will draw, 0..1: light, contrast, sharp edges."""
    g, edge = _edge(px)
    m, s = float(g.mean()), float(g.std())
    light = min(1, max(0, (m - 24) / 50)) * min(1, max(0, (232 - m) / 50))
    return light * (0.35 + 0.65 * min(1, s / 52)) * min(1, edge / 42)


def lettered(px):
    """A card with writing on it (a title, credits): nearly all of it in two or three plain tones."""
    n = np.sort(np.bincount(px[:, :, 1].ravel() >> 3, minlength=32))[::-1]
    return bool(n[:3].sum() > 0.82 * n.sum())


def _tiny(px):
    return np.asarray(Image.fromarray(px).resize((16, 9), Image.BOX), np.float32)


def _differ(a, b):
    return float(np.abs(a - b).mean())


def face_worth(f, edge=25.0):
    """What a face adds to its frame, 0..1: best at 28 % of the height or more, near the middle, seen from the front, sharp, with its forehead."""
    x, y, h = f[0] + f[2] / 2, f[1] + f[3] / 2, f[3]
    size = min(1, h / 0.28) * (1 if h < 0.6 else 0.9 if h < 0.8 else 0.75 if h < 1.15 else 0.5)
    where = (1 if 0.15 < x < 0.85 and 0.1 < y < 0.78 else 0.55) * (1 if f[1] > 0.01 or h > 0.8 else 0.7)
    sure = min(1, max(0.2, (f[4] - 0.65) / 0.23))
    return size * where * (0.45 + 0.55 * f[5]) * min(1, 0.25 + 0.75 * edge / 25) * sure


def really(px, f, find):
    """Is there still a face when the model looks closer? 1 = yes, less for what may be a wheel or a heap of glasses (or a drawn face: some of
    those it knows only from afar)."""
    H, W = px.shape[:2]
    x0, y0, x1, y1 = [int(v) for v in (max(0, (f[0] - 0.6 * f[2]) * W), max(0, (f[1] - 0.6 * f[3]) * H), min(W, (f[0] + 1.6 * f[2]) * W), min(H, (f[1] + 1.6 * f[3]) * H))]
    near = [g[4] for g in find(px[y0:y1, x0:x1], 0.3) if g[3] > 0.25]
    return 0.5 + 0.5 * min(1, max(near, default=0) / 0.65)


def _best_face(px, faces):
    """(the face a cut is made around, its worth): the one worth most, a larger one before a smaller."""
    H, W, best = px.shape[0], px.shape[1], (None, 0.0)
    for f in faces:
        x0, y0, x1, y1 = [int(max(0, v)) for v in (f[0] * W, f[1] * H, min(W, (f[0] + f[2]) * W), min(H, (f[1] + f[3]) * H))]
        w = face_worth(f, _edge(px[y0:y1, x0:x1])[1])
        if best[0] is None or w * (f[2] * f[3]) ** 0.25 > best[1] * (best[0][2] * best[0][3]) ** 0.25:
            best = (f, w)
    return best


def choose(frames, box, find):      # find(picture, least score): Faces.find
    """Up to five frames for a song's page, the best first and the others unlike it: ([{"t", "px", "box", "face", "score"}], still: the film is one picture)."""
    x0, y0, x1, y1 = box
    c = []
    for t, f in frames:
        px = f[y0:y1, x0:x1]
        a, b, w, h = _own_bars(px)
        c.append({"t": t, "px": px[b:h, a:w], "box": [x0 + a, y0 + b, x0 + w, y0 + h], "face": None, "worth": 0.0})
    for x in c:
        x["rate"], x["tiny"] = rate(x["px"]), _tiny(x["px"])
    c = [x for x in c if x["rate"] > 0.12] or c
    for x in c:
        x["face"], x["worth"] = _best_face(x["px"], find(x["px"]))

    def score(x):                               # (the engine evens out light and contrast itself: they count less than a good face)
        return max(x["rate"], 0.01) ** 0.7 * (1 + 2 * x["worth"] if x["face"] else 0.3 if lettered(x["px"]) else 0.75)
    for x in c:
        x["score"] = score(x)
    c.sort(key=lambda x: -x["score"])
    twice = [(x, really(x["px"], x["face"], find)) for x in c[:TWICE] if x["face"]]
    people = sum(r > 0.95 for _, r in twice) >= 3         # (a film with real people in it: there, what is no face from close by is none)
    for x, r in twice:
        x["worth"] *= r
        if people and r < 0.6:
            x["face"] = None
        x["score"] = score(x)
    c.sort(key=lambda x: -x["score"])
    pick, still = [c[0]], max([_differ(c[0]["tiny"], x["tiny"]) for x in c[1:]] or [0]) < ALIKE
    while len(pick) < 5 and not still:
        far = lambda x: min(_differ(x["tiny"], p["tiny"]) for p in pick)   # noqa: E731, B023
        best = max((x for x in c if not any(x is p for p in pick)), key=lambda x: x["score"] * min(1, far(x) / UNLIKE) ** 1.2, default=None)
        if best is None or far(best) < ALIKE:
            break
        pick.append(best)
    return pick, still


# ---------- cutting and drawing ----------
def place(size, face, w, h, zoom=1.0, up=0.42, room=0.0, tall=1.0):
    """Where a cut of the shape w x h lies in a picture of this size: ((x0, y0, x1, y1), (x, y): the face's place in it, 0..1).
    The face (of one larger than the cut: the eyes) stands in the middle, at 42 % of the height. A picture narrower than the cut (a cover, an old film) is cut over its whole width; where
    that leaves too little of it, the cut reaches out over its sides: room = the most of the cut's height its face may take (0: any), tall = how much
    higher than its whole width allows it is cut at least."""
    W, H = size
    cw, ch = (H * w / h, H) if W / H > w / h else (W, W * h / w)
    cw, ch = cw / zoom, ch / zoom
    if ch < H:
        ch = min(H, max(ch * tall, face[3] * H / room if face and room else 0))
        cw = ch * w / h
    cx, cy = (face[0] + face[2] / 2, face[1] + face[3] / 2) if face else (0.5, 0.38)
    if face and face[3] * H > 0.8 * ch:                  # (larger than the cut: its eyes and nose, never a mouth alone)
        cy = face[6] + min(0.1 * face[3], 0.12 * ch / H)
    x = min(max(cx * W - cw / 2, 0), W - cw) if cw <= W else (W - cw) / 2
    y = min(max(cy * H - ch * up, 0), H - ch)
    return (x, y, x + cw, y + ch), ((cx * W - x) / cw, (cy * H - y) / ch)


def _reach(im, box):
    """The part of a picture in this box, also where it reaches out over the sides: there it goes on mirrored, soft and a little darker."""
    x0, y0, x1, y1 = [round(v) for v in box]
    out = max(0, -x0, x1 - im.width)
    if not out:
        return im.crop((x0, y0, x1, y1))
    a = np.asarray(im.crop((0, y0, im.width, y1)))
    wide = Image.fromarray(np.pad(a, ((0, 0), (out, out), (0, 0)), mode="symmetric")).filter(ImageFilter.GaussianBlur(a.shape[0] * 0.035)).point(lambda v: v * 0.86)
    wide.paste(Image.fromarray(a), (out, 0))
    return wide.crop((x0 + out, 0, x1 + out, wide.height))


def cut(px, face, w, h, zoom=1.0, room=0.0, tall=1.0):
    im = Image.fromarray(px)
    box, at = place(im.size, face, w, h, zoom, room=room, tall=tall)
    return _reach(im, box).resize((w, h), Image.LANCZOS), at


def detail(px, face, w, h):
    """A frame cut for one of the page's small panels; a narrow strip shows the eyes."""
    if face and w > 4 * h:
        return cut(px, (face[0], face[6], face[2], 0.0, 1.0, 1.0, face[6]), w, h)[0]
    return cut(px, face, w, h, room=1.1 if w < 3 * h else 0)[0]


def closer(px, face, w, h, n):
    """The n-th detail (from 0) of a film that is one standing picture: first the eyes, then its best other corners."""
    H, W = px.shape[:2]
    if face and n == 0:
        ch = face[3] * H * (0.7 if w > h * 1.25 else 1.25)
        cw = ch * w / h
        k = min(1.0, W / cw, H / ch)
        cw, ch, cx, cy = cw * k, ch * k, (face[0] + face[2] / 2) * W, face[6] * H
        x, y = min(max(cx - cw / 2, 0), W - cw), min(max(cy - ch * 0.45, 0), H - ch)
        return Image.fromarray(px).crop([round(v) for v in (x, y, x + cw, y + ch)]).resize((w, h), Image.LANCZOS)
    had = [(face[0] + face[2] / 2, face[1] + face[3] / 2)] if face else [(0.5, 0.38)]
    small, k = Image.fromarray(px).resize((320, max(1, round(320 * H / W))), Image.BOX), 320 / W
    for _ in range(n if face else n + 1):
        best = None
        for z in (1.7, 2.2):
            for x in (0.2, 0.35, 0.5, 0.65, 0.8):
                for y in (0.2, 0.35, 0.5, 0.65, 0.8):
                    box, _ = place((W, H), (x, y, 0, 0), w, h, z)
                    at = ((box[0] + box[2]) / 2 / W, (box[1] + box[3]) / 2 / H)
                    far = min(np.hypot(at[0] - a, at[1] - b) for a, b in had)
                    q = rate(np.asarray(small.crop([round(v * k) for v in box]))) * min(1, far / 0.33)
                    if best is None or q > best[0]:
                        best = (q, box, at)
        had.append(best[2])
    return Image.fromarray(px).crop([round(v) for v in best[1]]).resize((w, h), Image.LANCZOS)


class Pen:
    """The lab's engine in a node process (comics/draw.js): one picture after another."""
    def __init__(self):
        self.p = None

    def _node(self):
        if self.p is None or self.p.poll() is not None:
            node = shutil.which("node", path=C.tool_env().get("PATH")) or "node"
            self.p = subprocess.Popen([node, os.path.join(HERE, "draw.js")], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        return self.p

    def draw(self, im, look, k, turn=0):
        w, h = im.size
        px = np.dstack([np.asarray(im.convert("RGB")), np.full((h, w), 255, np.uint8)]).tobytes()
        p = self._node()
        try:
            p.stdin.write(json.dumps({"w": w, "h": h, "k": round(k, 3), "turn": turn, "look": look}).encode() + b"\n")
            p.stdin.write(px)
            p.stdin.flush()
            out = p.stdout.read(w * h * 4)
        except OSError:
            out = b""
        if len(out) < w * h * 4:
            self.close()
            raise RuntimeError("the drawing engine stopped (is node there?)")
        return Image.fromarray(np.frombuffer(out, np.uint8).reshape(h, w, 4)[:, :, :3].copy())

    def close(self):
        if self.p is not None:
            for f in (self.p.stdin, self.p.stdout):
                try:
                    f.close()
                except OSError:
                    pass
            if self.p.poll() is None:
                self.p.terminate()
            self.p.wait()
            self.p = None

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def likeness(a, b):
    """Is it still the picture? The two as small grey copies, 1 = the same, 0 = nothing in common."""
    g = [np.asarray(x.convert("L").resize((48, 27), Image.BOX), np.float32).ravel() for x in (a, b)]
    return float(np.corrcoef(*g)[0, 1]) if min(x.std() for x in g) > 1 else 0.0


def red_face(drawn, box, size, face):
    """Did a film's red light turn the face into plain red ink? box: where the drawn cut lies in the frame of this size."""
    k, l = drawn.width / (box[2] - box[0]), drawn.height / (box[3] - box[1])
    x0, y0, x1, y1 = [int(max(0, v)) for v in ((face[0] * size[0] - box[0]) * k, (face[1] * size[1] - box[1]) * l,
                                               ((face[0] + face[2]) * size[0] - box[0]) * k, ((face[1] + face[3]) * size[1] - box[1]) * l)]
    a = np.asarray(drawn.convert("RGB"), np.float32)[y0:y1, x0:x1]
    return a.size > 300 and float(((a[..., 0] > 100) & (a[..., 0] > 1.8 * a[..., 1]) & (a[..., 0] > 1.8 * a[..., 2])).mean()) > 0.4


def line_only(look):
    """A style that draws lines and blacks and leaves the rest to the paper."""
    t = look["tone"]
    return t["mode"] == "bands" and all(b.get("fill") in ("solid", "paper") for b in t["bands"])


def hue(im):
    """The strongest hue of a picture as #rrggbb, one brightness for all: 36 steps in OKLab, skin counted a third."""
    a = np.asarray(im.convert("RGB").resize((96, 54), Image.BOX), np.float64) / 255
    a = np.where(a <= 0.04045, a / 12.92, ((a + 0.055) / 1.055) ** 2.4)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    l, m, s = np.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b), np.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b), np.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b)
    L, A, B = 0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s, 1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s, 0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s
    ch, h = np.hypot(A, B), np.degrees(np.arctan2(B, A)) % 360
    w = np.where((L < 0.12) | (ch < 0.02), 0, ch * np.where((h > 25) & (h < 95) & (ch < 0.15), 0.33, 1))
    n = np.bincount((h / 10).astype(int).ravel() % 36, w.ravel(), 36)
    n = n + 0.7 * (np.roll(n, 1) + np.roll(n, -1))
    if n.max() <= w.size * 0.0015:
        return PLAIN
    deg = int(n.argmax()) * 10 + 5
    for c in np.arange(0.15, 0.02, -0.01):       # oklch(.68 c h), pulled in until a screen has it
        q = _rgb(0.68, c, deg)
        if min(q) >= -0.001 and max(q) <= 1.001:
            break
    return "#%02x%02x%02x" % tuple(round(255 * max(0.0, min(1.0, 12.92 * v if v <= 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055))) for v in q)


def _rgb(L, c, h):
    a, b = c * np.cos(np.radians(h)), c * np.sin(np.radians(h))
    l, m, s = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3, (L - 0.1055613458 * a - 0.0638541728 * b) ** 3, (L - 0.0894841775 * a - 1.291485548 * b) ** 3
    return 4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s, -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s, -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s


# ---------- the title's own letters ----------
# what the look's fonts have (Encore: static/look.css, unicode-range of "Encore Sign" and "Encore Words"); Chinese and Japanese come in slices there,
# for names people type: a title brings its own letters, a few KB instead of several slices
SIGN_HAS = ((0x20, 0x7E), (0xA0, 0x24F), (0x300, 0x36F), (0x370, 0x52F), (0x600, 0x6FF), (0x750, 0x77F), (0x900, 0x97F), (0xE00, 0xE7F), (0x1100, 0x11FF),
            (0x1CD0, 0x1CFF), (0x1E00, 0x1EFF), (0x2010, 0x203A), (0x20A0, 0x20BF), (0x2116, 0x2116), (0x2122, 0x2122), (0x2190, 0x2193), (0x2212, 0x2212),
            (0x3130, 0x318F), (0xA8E0, 0xA8FF), (0xAC00, 0xD7A3), (0xFB50, 0xFDFF), (0xFE70, 0xFEFF))
WORDS_HAS = ((0x20, 0x7E), (0xA0, 0x2FF), (0x300, 0x36F), (0x370, 0x52F), (0x1D00, 0x1DBF), (0x1E00, 0x1EFF), (0x2000, 0x206F), (0x20A0, 0x20C4), (0x2113, 0x2113),
             (0x2122, 0x2122), (0x2191, 0x2193), (0x2212, 0x2215), (0x2C60, 0x2C7F), (0xA720, 0xA7FF),
             (0x600, 0x6FF), (0x750, 0x77F), (0x900, 0x97F), (0xE00, 0xE7F), (0xFB50, 0xFDFF), (0xFE70, 0xFEFF))      # (Arabic, Hindi and Thai are set in the sign face there)
HAN_KANA = re.compile("[\u2e80-\u2fdf\u3005-\u30ff\u3400-\u9fff\uf900-\ufaff]")
BLACK = {"ja": "NotoSansJP-Black.otf", "ko": "NotoSansKR-Black.otf", "yue": "NotoSansTC-Black.otf", "nan": "NotoSansTC-Black.otf", "zh": "NotoSansTC-Black.otf"}
DELA = os.path.join(HERE, "fonts", "DelaGothicOne-Regular.ttf")


def _lacks(text, has):
    return any(not c.isspace() and not any(a <= ord(c) <= b for a, b in has) for c in text)


def _black_font(text, lang):
    """The Studio's heavy font for a title's script (fonts.py), or None when it isn't here."""
    if re.search("[\u0590-\u05ff]", text):
        return fonts.font_path("NotoSansHebrew-Black.ttf")
    if HAN_KANA.search(text) or re.search("[\uac00-\ud7a3]", text):
        kana = re.search("[\u3040-\u30ff]", text)
        name = BLACK["ja"] if kana else BLACK["ko"] if re.search("[\uac00-\ud7a3]", text) else BLACK.get(str(lang or "").split("-")[0], "NotoSansSC-Black.otf")
        if str(lang or "").lower() in ("zh-cn", "zh-hans", "zh-sg"):
            name = "NotoSansSC-Black.otf"
        return fonts.font_path(name)
    for script, (_rng, _label, noto, _rtl) in fonts.SCRIPTS.items():
        if noto and fonts.SCRIPT_RE[script].search(text):
            return fonts.font_path(noto + "-Black.ttf") if noto + "-Black.ttf" in fonts.FILES else fonts.font_path(noto + "-Regular.ttf")
    return fonts.font_path("NotoSans-Black.ttf")


def letters(title, lang, path):
    """Writes <path>.sign.woff and .words.woff where the look's own fonts lack the title's letters -> ["sign", "words"], one of them or []."""
    from fontTools import subset
    text, out = "".join(sorted(set(title or ""))), []
    want = [k for k, has in (("sign", SIGN_HAS), ("words", WORDS_HAS)) if _lacks(text, has)]
    for kind in want:
        src = _black_font(text, lang)
        if kind == "sign":
            from fontTools.ttLib import TTFont
            have = TTFont(DELA, lazy=True).getBestCmap()
            src = DELA if all(ord(c) in have for c in text if not c.isspace()) else src
        if not src:
            continue
        o = subset.Options()
        o.layout_features, o.name_IDs, o.hinting, o.notdef_outline = ["*"], [], False, True
        f = subset.load_font(src, o)
        s = subset.Subsetter(o)
        s.populate(text=text + " ")
        s.subset(f)
        f.flavor = "woff"
        b = io.BytesIO()
        f.save(b)
        _put(f"{path}.{kind}.woff", b.getvalue())
        out.append(kind)
    return out


# ---------- one song ----------
def _put(path, data):
    tmp = path + ".part"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)
    return len(data)


def _save(im, look, path):
    b, inks = io.BytesIO(), FEW.get(look["tone"]["mode"])
    if inks and not look["paper"].get("grain") and not look["paper"].get("mottle"):
        im.quantize(inks, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE).convert("RGB").save(b, "WEBP", lossless=True, quality=60, method=4)
    else:
        im.save(b, "WEBP", quality=82, method=4)
    return _put(path + ".webp", b.getvalue())


_engine = {}


def engine():
    """What the drawing depends on besides the song: this file's ENGINE and the lab's engine as it lies here."""
    if not _engine:
        code = b"".join(open(os.path.join(HERE, f), "rb").read() for f in ("comic-gl.js", "comic-cpu.js"))
        _engine["id"] = f"{ENGINE}-" + hashlib.sha1(code).hexdigest()[:6]
    return _engine["id"]


def look_at(video):
    """What the choosing finds in a film; small, kept with the job, so another frame or style needs no second look through it."""
    info = probe(video)
    frames = looks(video, info)
    if not frames:
        raise ValueError("no frames in " + os.path.basename(video))
    box = bars([f for _, f in frames])
    picks, still = choose(frames, box, Faces.get().find)
    st = os.stat(video)
    return {"size": st.st_size, "mtime": round(st.st_mtime, 3), "engine": ENGINE, "w": info["w"], "h": info["h"], "dur": round(info["dur"], 2), "fields": info["fields"],
            "still": still, "seen": first_sight(video),
            "picks": [{"t": round(p["t"], 3), "box": [int(v) for v in p["box"]], "face": [round(v, 4) for v in p["face"]] if p["face"] else None, "score": round(p["score"], 3)} for p in picks]}


def same_film(seen, video):
    """Was this film looked at already, with today's rules?"""
    try:
        st = os.stat(video)
    except OSError:
        return False
    return bool(seen) and seen.get("engine") == ENGINE and seen.get("size") == st.st_size and abs(seen.get("mtime", 0) - st.st_mtime) < 1


def _frame(video, seen, n):
    """The chosen frame n at full size (another moment close by when it can't be read), its interlacing taken apart."""
    p, info = seen["picks"][n], {"w": seen["w"], "h": seen["h"]}
    for back in (0.02, 0.6, 1.5):
        f = grab(video, p["t"] - back, p["box"], info, seen["fields"])
        if f is not None and not seen["fields"]:
            f = uncombed(f, lambda: grab(video, p["t"] - back, p["box"], info, True))      # noqa: B023
        if f is not None:
            return f, p["face"] if back < 0.1 else max(Faces.get().find(f), key=lambda q: q[2] * q[3], default=None)
    r = _run(["ffmpeg", "-v", "error", "-nostdin", "-skip_frame", "nokey", "-ss", f"{max(0.0, p['t'] - 4):.3f}", "-i", video, "-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "-"])
    im = Image.open(io.BytesIO(r.stdout)).convert("RGB")
    k = im.width / SMALL
    return np.asarray(im.crop([round(v * k) for v in p["box"]])), None


def make(song, video, out, frame=None, style=None, job=None, pen=None, styles=None):
    """Print one song. song: {"id", "title", "title_orig", "lang", "year", "country"}; frame: 0..4, which of the chosen frames is the large picture
    (None: the best one that still reads when it's drawn); style: a style's id (None: by the singer's country). job: what make() returned for this
    song before. Its files are written, no older ones removed."""
    S = styles or comicpage.Styles()
    seen = (job or {}).get("film")
    if not same_film(seen, video):
        seen = look_at(video)
    own_pen = None if pen else Pen()
    pen = pen or own_pen
    try:
        return _print(song, video, out, frame, style, seen, pen, S)
    finally:
        if own_pen:
            own_pen.close()


def _print(song, video, out, frame, style, seen, pen, S):
    sid, title = song["id"], song.get("title_orig") or song.get("title") or ""
    st = style if style in S.by and style not in comicpage.LEFT_OUT else S.style_of(song)
    params, n = S.params(st), len(seen["picks"])
    film = params["look"]["tone"]["mode"] == "film"     # (American songs: the film's own picture under dots, nothing drawn)
    still = seen["still"] or n == 1
    near = STILL_ZOOM[(frame or 0) % 5] if still else 1.0
    turn = S.turn_of(sid, st)
    look, page = params["look"], comicpage.page_of(st, params, turn, title)
    got = {}

    def shot(i):
        i %= n
        if i not in got:
            got[i] = _frame(video, seen, i)
        return got[i]

    wide = {"zoom": near} if near > 1 else {"room": ROOM_FACE, "tall": 1.35 if still else 1.0}

    def try_out(i, how, k, im):
        """One frame's drawing and how it reads: like its frame, or with its face still a face."""
        drawn, face = pen.draw(im, how, k, turn), shot(i)[1]
        like = likeness(im, drawn)
        found = max([f[4] for f in Faces.get().find(np.asarray(drawn), 0.3)] or [0]) if face else 0
        return {"i": i, "drawn": drawn, "like": like, "face": found, "reads": like >= least or found >= DRAWN_FACE,
                "worth": seen["picks"][i]["score"] * (0.4 + 0.6 * min(1, max(like, found) / 0.8))}

    def try_frame(i, how):
        px, face = shot(i)
        t = try_out(i, how, 1.7 * TRY[0] / CARD[0], cut(px, face, *TRY, **wide)[0])
        size = (px.shape[1], px.shape[0])
        if face and red_face(t["drawn"], place(size, face, *TRY, **wide)[0], size, face):
            t["worth"] *= 0.5
        return t
    least = READS_LINE if line_only(look) else READS
    tries = []
    for i in ([frame % n] if frame is not None else range(n)):
        if i >= TRIED and any(x["reads"] for x in tries):
            break
        tries.append(try_frame(i, look))
    if max(x["face"] for x in tries) >= DRAWN_FACE:     # (in some styles the model finds no face at all; where it does, a face that got lost counts less)
        for x in tries:
            x["worth"] *= 0.45 + 0.55 * min(1, x["face"] / 0.7) if shot(x["i"])[1] else 0.7
    best = max([x for x in tries if x["reads"]] or tries, key=lambda x: x["worth"])
    weak = frame is None and not best["reads"]
    if weak and not film:                               # nothing reads in this style: the best frames once more, drawn in its calm relative
        calm = S.params("bd" if line_only(look) or (look.get("outline") or {}).get("pen", 3) <= 2 else "american-silver")["look"]
        soft = dict(calm, paper=look["paper"], black=dict(calm["black"], color=look["black"]["color"]))
        again = max((try_frame(x["i"], soft) for x in sorted(tries, key=lambda x: -x["worth"])[:2]), key=lambda x: x["worth"])
        if again["worth"] > best["worth"]:
            best, look = again, soft
    first, like = best["i"], best["like"]
    order = [(first + i) % n for i in range(n)]
    room, floor, details = comicpage.ROOM[page["page"]]
    px, face = shot(first)
    im, at = cut(px, face, *BIG, **wide)
    box, _ = place((px.shape[1], px.shape[0]), face, *BIG, **wide)
    fh, across = face[3] * px.shape[0] / (box[3] - box[1]) * BIG[1] if face else 0, min(1, px.shape[1] / (box[2] - box[0])) * BIG[0]
    s = min(0.75, max(floor, room[0] / BIG[0], room[1] / BIG[1], 0.42 * room[1] / fh if fh else 0, room[0] / across))
    if face:                                            # the point in the middle of the panel: the face, or its eyes and nose when it is larger than the panel
        eyes = (face[6] * px.shape[0] - box[1]) / (box[3] - box[1])
        y = at[1] + comicpage.LIFT.get(page["page"], 0) * room[1] / (s * BIG[1]) if fh * s < 0.8 * room[1] else eyes + 0.1 * fh / BIG[1]
        at = [round(min(0.9, max(0.1, v)), 3) for v in (at[0], y)]
    else:
        at = [0.5, 0.45]
    rev = hashlib.sha1(json.dumps([engine(), sid, st, look, turn, page["page"], seen["size"], [seen["picks"][i]["t"] for i in order], near, title], sort_keys=True).encode()).hexdigest()[:8]
    path = os.path.join(out, f"{sid}.{rev}")
    os.makedirs(out, exist_ok=True)
    size = _save(pen.draw(im, look, 1.5 / s, turn), look, path + ".big")
    size += _save(pen.draw(cut(px, face, *CARD, **wide)[0], look, 1.7, turn), look, path + ".card")
    row, _ = cut(px, face, *ROW, near * (1.35 if face and face[3] * near < 0.3 else 1.0), room=0.95)
    size += _save(pen.draw(row, look, ROW_DOTS if film else ROW_K, turn), look, path + ".row")
    left, spare = [i for i in order if i != first] or [first], []
    for i, (w, h) in enumerate(details):                # the details: other moments of the film, those that read first
        d = pen.draw(closer(px, face, w, h, i), look, 1.5, turn) if still else None
        while left and d is None:
            j = left.pop(0)
            t = try_out(j, look, 1.5, detail(*shot(j), w, h))
            if t["reads"] or len(left) + len(spare) < len(details) - i:
                d = t["drawn"]
            else:
                spare.append(t["i"])
        d = d or pen.draw(detail(*shot((spare or order)[i % len(spare or order)]), w, h), look, 1.5, turn)
        size += _save(d, look, f"{path}.d{i + 1}")
    rec = {"v": V, "id": sid, "rev": rev, "style": st, "country": song.get("country"), "turn": turn, **page, "hue": hue(im),
           "big": {"at": at, "s": round(s, 3)}, "d": len(details),
           "letters": letters(title, song.get("lang"), path), "seen": seen["seen"], "frame": (frame or 0) % 5 if still else first}
    return dict(rec, look=look_id(S, st), weak=weak, like=round(like, 2), drawn_face=round(best["face"], 2), face=bool(face), bytes=size, film=seen, engine=engine(), title_drawn=title,
                hand={k: v for k, v in (("frame", frame), ("style", style)) if v is not None})


def look_id(S, style):
    """A style's numbers in eight characters: another one when the lab changes them."""
    p = S.params(style)
    return hashlib.sha1(json.dumps([p["look"], p["page"]], sort_keys=True).encode()).hexdigest()[:8]


def up_to_date(rec, song, video, S=None):
    """Would printing this song again give the same pictures? Its film, style, title and the engine are what they were."""
    S = S or comicpage.Styles()
    if not rec or rec.get("engine") != engine() or not same_film(rec.get("film"), video):
        return False
    style = (rec.get("hand") or {}).get("style") or S.style_of(song)
    return style == rec.get("style") and rec.get("look") == look_id(S, style) and rec.get("title_drawn") == (song.get("title_orig") or song.get("title") or "")


def public(rec):
    """The part of a record that players get (contract §1 `print`)."""
    return {k: rec.get(k) for k in FIELDS}


def kinds(rec):
    return ["big.webp", "card.webp", "row.webp"] + [f"d{i + 1}.webp" for i in range(rec.get("d") or 0)] + [f"{k}.woff" for k in rec.get("letters") or []]


def files(rec):
    """The names of a record's files."""
    return [f"{rec['id']}.{rec['rev']}.{k}" for k in kinds(rec)]


def whole(out, rec):
    return bool(rec) and all(os.path.isfile(os.path.join(out, f)) for f in files(rec))


# ---------- the index ----------
_NAME = re.compile(r"(.+)\.([0-9a-f]{8})\.(?:big|card|row|d[1-4]|sign|words)\.(?:webp|woff)(?:\.part)?")
_ID_TIME = re.compile(r"\d{8}-\d{6}")
_index_lock = threading.Lock()


_kept = {}


def _load(path):
    """A JSON object from a file, read again only when it changed; {} when it can't be."""
    try:
        st = os.stat(path)
        if _kept.get(path, (None,))[0] != (st.st_mtime_ns, st.st_size):
            d = json.load(open(path, encoding="utf-8"))
            _kept[path] = ((st.st_mtime_ns, st.st_size), d if isinstance(d, dict) else {})
        return _kept[path][1]
    except (OSError, ValueError):
        return {}


def read_index(out):
    """{"version", "numbers": {id: no}, "songs": {id: record}}; an empty one when there's none that can be read."""
    d = _load(os.path.join(out, INDEX))
    if not isinstance(d.get("songs"), dict) or not isinstance(d.get("numbers"), dict):
        d = {}
    return dict(d, version=1, numbers=dict(d.get("numbers") or {}), songs=dict(d.get("songs") or {}))


def write_index(out, records, numbers, by="print-songs 1", now=None):
    """prints.json, all at once and only when something in it changed; files no record names any more go after it."""
    d = {"version": 1, "generated": round(time.time() if now is None else now, 1), "by": by, "numbers": dict(sorted(numbers.items(), key=lambda x: x[1])),
         "songs": {k: public(records[k]) for k in sorted(records)}}
    with _index_lock:
        old = read_index(out)
        if (old["numbers"], old["songs"], old.get("by")) != (d["numbers"], d["songs"], by):
            os.makedirs(out, exist_ok=True)
            _put(os.path.join(out, INDEX), json.dumps(d, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        sweep(out, d["songs"])
    return d


def sweep(out, songs, now=None):
    """Remove pictures the index doesn't name: a song's older ones (newer ones are a print that is being made just now), and what is left of
    songs it doesn't have after an hour. Only files with names of our own making."""
    keep, gone, now = {f for r in songs.values() for f in files(r)}, 0, time.time() if now is None else now
    made = {}
    for f in os.listdir(out):
        m = _NAME.fullmatch(f)
        if not m or f in keep:
            continue
        p, r = os.path.join(out, f), songs.get(m[1])
        try:
            if r and m[1] not in made:
                made[m[1]] = min(os.path.getmtime(os.path.join(out, x)) for x in files(r))
            if os.path.getmtime(p) < (made[m[1]] if r else now - 3600):
                os.remove(p)
                gone += 1
        except OSError:
            continue
    return gone


def remove(out, song_id):
    """Take a song's print away (its number stays its own)."""
    d = read_index(out)
    if d["songs"].pop(song_id, None) is None:
        return False
    write_index(out, d["songs"], d["numbers"], d.get("by") or "print-songs 1")
    for f in os.listdir(out):
        m = _NAME.fullmatch(f)
        if m and m[1] == song_id:
            os.remove(os.path.join(out, f))
    return True


def give_numbers(numbers, songs):
    """Every song's number, 1 and up: a number once given stays, new songs get the next ones in the order they were made (the time in their id)."""
    out, n = dict(numbers), max(numbers.values(), default=0)
    when = lambda s: (_ID_TIME.match(s["id"]).group() if _ID_TIME.match(s["id"]) else time.strftime("%Y%m%d-%H%M%S", time.localtime(s.get("published") or 0)), s["id"])   # noqa: E731
    for s in sorted((s for s in songs if s["id"] not in out), key=when):
        n += 1
        out[s["id"]] = n
    return out


# ---------- in the Studio: a song's job keeps its print, the library gets a copy when the song is published ----------
JOB, JOB_DIR, LIB_DIR = "print.json", "print", "prints"
MEMORY = "print-songs.json"      # deploy/print-songs.py's own memory beside the index: what make() returned besides the record
SMALL_FRAME = (320, 180)


def read_job(job_dir):
    """What make() returned for this job, or None."""
    try:
        d = json.load(open(os.path.join(job_dir, JOB), encoding="utf-8"))
        return d if isinstance(d, dict) and d.get("rev") else None
    except (OSError, ValueError):
        return None


def from_library(lib_dir, song_id):
    """The same for a song deploy/print-songs.py printed: the library's record and what the tool remembers, or None."""
    out = os.path.join(lib_dir, LIB_DIR)
    rec = _load(os.path.join(out, INDEX)).get("songs", {}).get(song_id)
    return dict(_load(os.path.join(out, MEMORY)).get("songs", {}).get(song_id) or {}, **rec) if rec else None


def write_job(job_dir, rec):
    _put(os.path.join(job_dir, JOB), json.dumps(rec, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def drop_job(job_dir):
    """Forget a job's print and its pictures."""
    shutil.rmtree(os.path.join(job_dir, JOB_DIR), ignore_errors=True)
    if os.path.exists(os.path.join(job_dir, JOB)):
        os.remove(os.path.join(job_dir, JOB))


def make_job(job_dir, song, video, frame=None, style=None, old=None):
    """Print a job's song into <job>/print/ (its older pictures go) and keep the record in <job>/print.json. old: its last record,
    when that isn't in the job folder."""
    out, old = os.path.join(job_dir, JOB_DIR), read_job(job_dir) or old
    rec = make(song, video, out, frame, style, old)
    if old and old.get("film") != rec["film"]:
        for f in os.listdir(out):
            if f.startswith("frame-"):          # (the small copies of the frames it had)
                os.remove(os.path.join(out, f))
    write_job(job_dir, rec)
    sweep(out, {rec["id"]: rec})
    return rec


def job_frame(job_dir, rec, video, n):
    """The small copy of a song's n-th chosen frame (as filmed), made when it's first asked for: its path, or None."""
    if not rec or not rec.get("film") or not 0 <= n < 5:
        return None
    film, p = rec["film"], os.path.join(job_dir, JOB_DIR, f"frame-{n}.jpg")
    still = film["still"] or len(film["picks"]) == 1
    if not still and n >= len(film["picks"]):
        return None
    if not os.path.isfile(p):
        px, face = _frame(video, film, 0 if still else n)
        im, _ = cut(px, face, *SMALL_FRAME, **({"zoom": STILL_ZOOM[n]} if still else {}))
        b = io.BytesIO()
        im.save(b, "JPEG", quality=82)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        _put(p, b.getvalue())
    return p


def put_in_library(job_dir, lib_dir, songs):
    """Copy a job's print into <library>/prints and name it in the index there. songs: every song that should have a number."""
    import libfile
    rec, out = read_job(job_dir), os.path.join(lib_dir, LIB_DIR)
    os.makedirs(out, exist_ok=True)
    d = read_index(out)
    if rec and whole(os.path.join(job_dir, JOB_DIR), rec):
        for f in files(rec):
            libfile.put(os.path.join(job_dir, JOB_DIR, f), os.path.join(out, f))
        d["songs"][rec["id"]] = public(rec)
    write_index(out, d["songs"], give_numbers(d["numbers"], songs), by="karaoke-studio 1")
    return rec
