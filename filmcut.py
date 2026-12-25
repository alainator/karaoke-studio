"""Pictures and film for a song's own comic video (film.py keeps the rules and the state; this only draws, cuts and joins):
sheets to look at, repairs of a take, and the cut on the song's clock. ffmpeg and Pillow on the processor; no model runs here.

A take is an .mp4 of 1280x720 with 16 drawings a second in the file. On the screen they are shown at 12 a second, like drawn
animation, so 81 drawings last 6.75 s. The finished cut is 1920x1080 at 24 frames a second, without sound."""
import json, os, shutil, subprocess

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

W, H, FPS, SHOWN, FILE_FPS = 1920, 1080, 24, 12, 16
TW, TH = 1280, 720
PAPER, INK = (243, 228, 200), (24, 8, 10)
# pages of slanted panels, in 1920x1080, in reading order from left to right (mirrored where a country reads from the right)
LAYOUTS = {
    "two over one": [[(30, 30), (1100, 30), (1010, 525), (30, 525)], [(1133, 30), (1890, 30), (1890, 525), (1043, 525)], [(30, 555), (1890, 555), (1890, 1050), (30, 1050)]],
    "one over two": [[(30, 30), (1890, 30), (1890, 525), (30, 525)], [(30, 555), (1010, 555), (1100, 1050), (30, 1050)], [(1043, 555), (1890, 555), (1890, 1050), (1133, 1050)]],
    "three columns": [[(30, 30), (640, 30), (560, 1050), (30, 1050)], [(672, 30), (1330, 30), (1250, 1050), (592, 1050)], [(1362, 30), (1890, 30), (1890, 1050), (1282, 1050)]],
    "two columns": [[(30, 30), (1010, 30), (910, 1050), (30, 1050)], [(1043, 30), (1890, 30), (1890, 1050), (943, 1050)]],
}


def ff(args, what, timeout=900):
    r = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", *args], capture_output=True, stdin=subprocess.DEVNULL, timeout=timeout)
    if r.returncode:
        raise RuntimeError(f"{what} failed: " + r.stderr.decode("utf-8", "replace").strip()[-300:])
    return r.stdout


def count(path):
    """How many drawings (or frames) a film has."""
    r = subprocess.run(["ffprobe", "-v", "error", "-count_packets", "-select_streams", "v:0", "-show_entries", "stream=nb_read_packets", "-of", "csv=p=0", path], capture_output=True, text=True, timeout=300)
    try:
        return int(r.stdout.strip().strip(",").split(",")[0])
    except (ValueError, IndexError):
        raise RuntimeError("no film in " + os.path.basename(path)) from None


def frames(path, size=(TW, TH)):
    """Every drawing of a take as pictures."""
    w, h = size
    raw = ff(["-i", path, "-an", "-vf", f"scale={w}:{h}:flags=lanczos", "-fps_mode", "passthrough", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"], "reading the take")
    n = w * h * 3
    return [Image.frombytes("RGB", size, raw[i:i + n]) for i in range(0, len(raw) - n + 1, n)]


def write_take(pics, path):
    tmp = path + ".tmp.mp4"
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{TW}x{TH}", "-framerate", str(FILE_FPS), "-i", "-",
                          "-c:v", "libx264", "-crf", "8", "-preset", "medium", "-pix_fmt", "yuv420p", tmp], stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        for f in pics:
            p.stdin.write(f.tobytes())
        p.stdin.close()
    except BrokenPipeError:
        pass
    err = p.stderr.read()
    if p.wait():
        raise RuntimeError("writing the take failed: " + err.decode("utf-8", "replace")[-300:])
    os.replace(tmp, path)


# ---------- looking ----------
def _font(size):
    return ImageFont.load_default(size)


def sheet(pics, labels, cols, width):
    """Pictures side by side, each with its label."""
    cells = [im.convert("RGB").resize((width, max(1, round(width * im.height / im.width))), Image.LANCZOS) for im in pics]
    h = max(c.height for c in cells) + 26
    out = Image.new("RGB", (cols * (width + 6), -(-len(cells) // cols) * h), "white")
    d = ImageDraw.Draw(out)
    for i, (c, l) in enumerate(zip(cells, labels)):
        x, y = i % cols * (width + 6), i // cols * h
        out.paste(c, (x, y + 22))
        d.text((x + 3, y + 2), str(l), fill="black", font=_font(16))
    return out


def crop(im, box, width=None):
    """box: x, y, w, h in 1280x720 units of the picture."""
    k = im.width / TW
    x, y, w, h = box
    c = im.crop((round(x * k), round(y * k), round((x + w) * k), round((y + h) * k)))
    return c.resize((width, max(1, round(width * c.height / c.width))), Image.LANCZOS) if width else c


def look_picture(path, box=None):
    im = Image.open(path).convert("RGB")
    return crop(im, box, 1000) if box else im.resize((TW, TH), Image.LANCZOS)


def look_take(path, which="all", box=None):
    """all: every fifth drawing; end: each drawing of the last second; or every third one, enlarged at box."""
    f = frames(path)
    n = len(f)
    idx = list(range(max(0, n - SHOWN), n)) if which == "end" else sorted({*range(0, n, 3 if box else 5), n - 1})
    pics = [crop(f[i], box) if box else f[i] for i in idx]
    cols = 6 if box else 4
    return sheet(pics, [f"drawing {i}" for i in idx], cols, 300 if box else 460)


# ---------- repairs ----------
def _mask(size, boxes, soft):
    m = Image.new("L", size, 0)
    d = ImageDraw.Draw(m)
    for x, y, w, h in boxes:
        d.rectangle((x, y, x + w - 1, y + h - 1), fill=255)
    return m.filter(ImageFilter.GaussianBlur(soft)) if soft else m


def patch_picture(base, other, boxes, soft, out):
    """The boxes of picture `other` over picture `base`; everything else stays exactly as it was."""
    a = Image.open(base).convert("RGB")
    b = Image.open(other).convert("RGB").resize(a.size, Image.LANCZOS)
    k = a.width / TW
    a.paste(b, (0, 0), _mask(a.size, [[round(v * k) for v in q] for q in boxes], soft * k))
    a.save(out)


def repair_take(src, ops, out, picture=None):
    """ops, in this order: patches [{"boxes", "soft", "from": drawing number | "picture:ID", "drawings": [a, b]}] (a standing spot taken
    from a good drawing), hold {bad drawing: good drawing}, play [[a, b], ...] (runs of drawings, both ends included; b < a plays
    backwards), mirror, crop [x, y, w] (16:9, enlarged to the whole picture). picture(ID) -> a picture's file."""
    f = frames(src)
    n = len(f)

    def at(i):
        i = int(i)
        if not 0 <= i < n:
            raise ValueError(f"the take has drawings 0 to {n - 1}, not {i}")
        return i
    base = list(f)
    for p in ops.get("patches") or []:
        frm = str(p.get("from", 0))
        good = Image.open(picture(frm[8:])).convert("RGB").resize((TW, TH), Image.LANCZOS) if frm.startswith("picture:") else base[at(frm)]
        a, b = p.get("drawings") or (0, n - 1)
        m = _mask((TW, TH), p["boxes"], float(p.get("soft", 3)))
        for i in range(at(a), at(b) + 1):
            f[i] = f[i].copy()
            f[i].paste(good, (0, 0), m)
    held = list(f)
    for bad, good in (ops.get("hold") or {}).items():
        f[at(bad)] = held[at(good)]
    if ops.get("play"):
        f = [f[i] for a, b in ops["play"] for i in (range(at(a), at(b) + 1) if int(b) >= int(a) else range(at(a), at(b) - 1, -1))]
    if ops.get("mirror"):
        f = [ImageOps.mirror(x) for x in f]
    if ops.get("crop"):
        x, y, w = ops["crop"][:3]
        h = w * 9 / 16
        if x < 0 or y < 0 or x + w > TW or y + h > TH + .5 or w < 480:
            raise ValueError("the crop has to lie inside 1280x720 and be at least 480 wide")
        f = [i.crop((round(x), round(y), round(x + w), round(y + h))).resize((TW, TH), Image.LANCZOS) for i in f]
    if len(f) < 12:
        raise ValueError("less than a second is left of it")
    write_take(f, out)
    return len(f)


# ---------- the cut ----------
def segments(shots, end):
    """[{"start", "end", "layout", "shots": [shot, ...]}] of the shots in order: neighbours with the same `page` are one page of panels."""
    out = []
    for s in sorted(shots, key=lambda s: s["at"]):
        if s.get("page") and out and out[-1]["page"] == s["page"]:
            out[-1]["shots"].append(s)
        else:
            out.append({"start": s["at"], "page": s.get("page"), "layout": s.get("layout"), "shots": [s]})
    for i, g in enumerate(out):
        g["end"] = out[i + 1]["start"] if i + 1 < len(out) else end
    return out


def layout_of(g, mirrored=False):
    n = len(g["shots"])
    name = g["layout"] or {2: "two columns", 3: "two over one"}.get(n)
    polys = LAYOUTS.get(name)
    if not polys or len(polys) != n:
        fits = [k for k, v in LAYOUTS.items() if len(v) == n]
        raise ValueError(f"a page of {n} panels: " + (f"its layout can be {', '.join(fits)}" if fits else "pages have two or three panels"))
    return [[(W - x, y) for x, y in reversed(p)] for p in polys] if mirrored else polys


def shows(shot, drawings, need):
    """How long a shot stands still at its end: what it needs on the screen less what its take has."""
    c = shot.get("cut") or {}
    have = max(0, drawings - round(c.get("from", 0) * SHOWN)) / SHOWN * c.get("slow", 1)
    return round(max(0.0, need - have), 2)


def _src(take, shot, dur, wait=0.0):
    c = shot.get("cut") or {}
    slow, first = c.get("slow", 1), round(c.get("from", 0) * SHOWN)
    chain = f"trim=start_frame={first},setpts=(PTS-STARTPTS)*{FILE_FPS}/{SHOWN}*{slow},fps={SHOWN}," \
            f"tpad=start_mode=clone:start_duration={wait:.3f}:stop_mode=clone:stop_duration={dur + 1:.3f},trim=end={dur + .5:.3f},fps={FPS}"
    return ["-i", take], chain


def cut(shots, end, take_of, folder, out, mirrored=False, progress=None, stop=None):
    """The film: shots with "at" (seconds), "page"/"layout" and "cut" {"from", "slow", "x", "y", "zoom"}; take_of(shot) -> its .mp4.
    Every segment is made for itself with its exact number of frames, so nothing drifts from the song's clock."""
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder)
    segs, parts, S = segments(shots, end), [], 2
    for i, g in enumerate(segs):
        if stop and stop():
            raise RuntimeError("stopped")
        if progress:
            progress(f"cutting, part {i + 1} of {len(segs)}")
        N = round(g["end"] * FPS) - round(g["start"] * FPS)
        d, part = N / FPS, os.path.join(folder, f"{i:03d}.mp4")
        parts.append(part)
        enc = ["-an", "-frames:v", str(N), "-c:v", "libx264", "-crf", "15", "-preset", "fast", "-pix_fmt", "yuv420p", "-r", str(FPS), "-video_track_timescale", "12288", part]
        if len(g["shots"]) == 1:
            s = g["shots"][0]
            inp, f = _src(take_of(s), s, d)
            ff(inp + ["-vf", f"{f},scale={W * 2}:-2:flags=lanczos,zoompan=z='1.012+0.03*on/{N}':x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':d=1:s={W}x{H}:fps={FPS}"] + enc, f"cutting shot {s['id']}")
        else:
            polys = layout_of(g, mirrored)
            page = Image.new("RGBA", (W * S, H * S), PAPER + (255,))
            dr = ImageDraw.Draw(page)
            for p in polys:
                dr.polygon([(x * S, y * S) for x, y in p], fill=(0, 0, 0, 0))
            for p in polys:
                q = [(x * S, y * S) for x, y in p]
                dr.line(q + q[:2], fill=INK + (255,), width=10 * S, joint="curve")
            paper = os.path.join(folder, f"page{i}.png")
            page.resize((W, H), Image.LANCZOS).save(paper)
            inp, fl, last = ["-f", "lavfi", "-t", f"{d + 1:.3f}", "-i", f"color=c=0x180a0a:s={W}x{H}:r={FPS}"], [], "0:v"
            for j, (s, p) in enumerate(zip(g["shots"], polys)):
                c = s.get("cut") or {}
                x0, y0 = min(x for x, _ in p), min(y for _, y in p)
                w, h = (max(x for x, _ in p) - x0) // 2 * 2, (max(y for _, y in p) - y0) // 2 * 2
                a, f = _src(take_of(s), s, d, wait=max(0.0, s["at"] - g["start"]))
                z = c.get("zoom", 1)
                inp += a
                # (no mask needed: the paper lies on top; panels are laid down in order, each cut to its own shape)
                m = os.path.join(folder, f"mask{i}-{j}.png")
                mk = Image.new("L", (w * S, h * S), 0)
                ImageDraw.Draw(mk).polygon([((x - x0) * S, (y - y0) * S) for x, y in p], fill=255)
                mk.resize((w, h), Image.LANCZOS).filter(ImageFilter.MaxFilter(9)).save(m)
                inp += ["-loop", "1", "-framerate", str(FPS), "-t", f"{d + 1:.3f}", "-i", m]
                k = 1 + 2 * j
                fl.append(f"[{k}:v]{f},scale={int(w * z) // 2 * 2}:{int(h * z) // 2 * 2}:force_original_aspect_ratio=increase:flags=lanczos,"
                          f"crop={w}:{h}:(iw-ow)*{c.get('x', .5)}:(ih-oh)*{c.get('y', .5)},setsar=1,format=rgba[c{j}];[{k + 1}:v]format=gray[a{j}];"
                          f"[c{j}][a{j}]alphamerge[e{j}];[{last}][e{j}]overlay=x={x0}:y={y0}:eof_action=repeat[o{j}]")
                last = f"o{j}"
            inp += ["-loop", "1", "-framerate", str(FPS), "-t", f"{d + 1:.3f}", "-i", paper]
            fl.append(f"[{last}][{1 + 2 * len(polys)}:v]overlay=0:0[z]")
            ff(inp + ["-filter_complex", ";".join(fl), "-map", "[z]"] + enc, "cutting a page")
        got = count(part)
        if got != N:
            raise RuntimeError(f"part {i + 1} has {got} pictures instead of {N}")
    lst = os.path.join(folder, "list.txt")
    with open(lst, "w") as f:
        f.writelines(f"file '{os.path.basename(p)}'\n" for p in parts)
    tmp = out + ".tmp.mp4"
    ff(["-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", "-movflags", "+faststart", tmp], "joining the film")
    os.replace(tmp, out)
    shutil.rmtree(folder, ignore_errors=True)
    return count(out) / FPS


def watch(film, times, ass=None, fonts=None, cols=4, width=640):
    """What somebody sees at these moments of the finished film, with the words of the song over it when `ass` is given."""
    pics = []
    for t in times:
        vf = []
        if ass:
            esc = lambda p: p.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")
            vf = ["-vf", f"setpts=PTS+{t:.3f}/TB,ass='{esc(ass)}'" + (f":fontsdir='{esc(fonts)}'" if fonts else "")]
        raw = ff(["-ss", f"{t:.3f}", "-i", film, *vf, "-frames:v", "1", "-s", "1280x720", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"], "looking at the film")
        if len(raw) >= TW * TH * 3:
            pics.append((t, Image.frombytes("RGB", (TW, TH), raw[:TW * TH * 3])))
    if not pics:
        raise RuntimeError("the film has nothing there")
    return sheet([p for _, p in pics], [f"{int(t // 60)}:{t % 60:05.2f}" for t, _ in pics], min(cols, len(pics)), width)
