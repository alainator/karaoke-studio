#!/usr/bin/env python3
"""Print the comic pictures of the library's songs (prints.py; contract §1 `print`): for songs published before the Studio printed them, or a whole
library again after a new engine or new styles. Looks through each song's video, chooses frames by rule and draws them in the comic style of the
singer's country. Reads catalog.json and the videos, writes only to --out: prints.json (the records, every song's number), the pictures, and
print-songs.json (its own memory: what it saw in each film). Processor only, no network unless --lookup.

    python -I deploy/print-songs.py --library DIR --out DIR [--limit N] [--songs ID,ID] [--workers 3] [--force] [--dry] [--sheet FILE.jpg]
    ... --lookup                                      also ask MusicBrainz once for singers whose country isn't known (only their names are sent)
    ... --song ID --frame next                        another frame for one song (or 0 to 4) ...
    ... --song ID --style NAME                        ... or another style ("auto": by itself again)
    ... --song ID --remove                            take its pictures away
    --into-library                                    --out may be a folder inside the library (else it's refused)

The most played songs first. Can be stopped (Ctrl-C) and started again: songs whose video, style, title and engine are the same are skipped, the
index is written every 20 songs. About 3 s a song, 200 MB for 740 songs. In a throwaway container of the Studio's image:

    docker run --rm --network none --cpus 8 --memory 6g --user 1000:1000 -v .../studio:/app:ro -v LIBRARY:/library:ro -v OUT:/out \\
        -v .../data/fonts:/fonts:ro -e KARAOKE_FONTS=/fonts -e KARAOKE_DATA=/out/.data --entrypoint python karaoke-studio:local \\
        -I -B deploy/print-songs.py --library /library --out /out
"""
import argparse, json, os, queue, signal, sys, threading, time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import comicpage  # noqa: E402
import country  # noqa: E402
import prints  # noqa: E402


def arguments(argv=None):
    a = argparse.ArgumentParser(description=__doc__.split("\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--library", required=True)
    a.add_argument("--out", required=True)
    a.add_argument("--limit", type=int, default=0)
    a.add_argument("--songs", default="")
    a.add_argument("--song", default="")
    a.add_argument("--frame", default=None)
    a.add_argument("--style", default=None)
    a.add_argument("--remove", action="store_true")
    a.add_argument("--workers", type=int, default=3)
    for f in ("force", "lookup", "dry", "into-library"):
        a.add_argument("--" + f, action="store_true")
    a.add_argument("--sheet", default="")
    return a.parse_args(argv)


def inside(folder, of):
    a, b = os.path.realpath(folder), os.path.realpath(of)
    return a == b or a.startswith(b.rstrip(os.sep) + os.sep)


def load(path):
    try:
        d = json.load(open(path, encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def song_of(e, c):
    return {"id": e["id"], "title": e.get("title"), "title_orig": e.get("title_orig"), "lang": e.get("lang"), "year": e.get("year"), "country": c}


class Run:
    def __init__(self, a):
        self.a, self.S = a, comicpage.Styles()
        self.lib, self.out = os.path.abspath(a.library), os.path.abspath(a.out)
        cat = load(os.path.join(self.lib, "catalog.json"))
        self.catalog = [e for e in cat.get("songs") or [] if isinstance(e, dict) and e.get("id") and e.get("base")]
        self.by = {e["id"]: e for e in self.catalog}
        old = prints.read_index(self.out)
        self.jobs = load(os.path.join(self.out, prints.MEMORY)).get("songs") or {}
        self.records = {k: r for k, r in old["songs"].items() if k in self.by}
        self.numbers = prints.give_numbers(old["numbers"], self.catalog)
        self.lock, self.stop, self.new, self.failed = threading.Lock(), threading.Event(), 0, {}

    def video(self, e):
        return os.path.join(self.lib, e.get("folder") or "", e["base"] + ".mp4")

    def wish(self, sid):
        """What a person chose for this song (frame, style) lasts."""
        return dict((self.jobs.get(sid) or {}).get("hand") or {})

    def ready(self, e, c):
        """Its pictures are there and nothing they depend on changed."""
        j, r = self.jobs.get(e["id"]), self.records.get(e["id"])
        return bool(j and r) and j.get("rev") == r.get("rev") and prints.up_to_date(j, song_of(e, c), self.video(e), self.S) and prints.whole(self.out, r)

    def save(self):
        with self.lock:
            prints.write_index(self.out, self.records, self.numbers)
            p = os.path.join(self.out, prints.MEMORY)
            with open(p + ".tmp", "w", encoding="utf-8") as f:
                json.dump({"version": 1, "songs": self.jobs}, f, ensure_ascii=False, separators=(",", ":"))
            os.replace(p + ".tmp", p)
            self.new = 0

    def one(self, e, c, pen, frame=None, style=None):
        rec = prints.make(song_of(e, c), self.video(e), self.out, frame, style, self.jobs.get(e["id"]), pen, self.S)
        with self.lock:
            self.records[e["id"]] = rec
            self.jobs[e["id"]] = {k: rec[k] for k in ("rev", "style", "look", "engine", "weak", "like", "face", "bytes", "title_drawn", "hand", "film")}
            self.new += 1
        return rec


def print_all(R):
    a, todo, t0 = R.a, [], time.time()
    want = [x.strip() for x in a.songs.split(",") if x.strip()]
    order = [R.by[i] for i in want if i in R.by] if want else sorted(R.catalog, key=lambda e: (-(e.get("plays") or 0), -(e.get("published") or 0)))
    for i in want:
        if i not in R.by:
            print("no such song:", i)
    lands, land = {}, {}      # singer -> country, song -> country
    for e in order:      # (countries first, one after the other: MusicBrainz wants one request a second)
        n = e.get("artist") or ""
        land[e["id"]] = country.valid(e.get("country"))      # (the catalog's first: a person may have set it for this one song)
        if not land[e["id"]] and n not in lands:
            asked = a.lookup and not a.dry and country.known(n)[1] is None
            lands[n] = country.country_of(n, a.lookup and not a.dry, e.get("lang"))
            if asked:
                print(f"country: {n}: {lands[n] or 'not found'}", flush=True)
        c = land[e["id"]] = land[e["id"]] or lands[n]
        if a.force or not R.ready(e, c):
            todo.append(e)
        elif (R.records[e["id"]].get("country") or None) != c:      # (the same style: only the record changes)
            R.records[e["id"]] = dict(R.records[e["id"]], country=c)
    todo = todo[:a.limit] if a.limit else todo
    print(f"library: {R.lib} ({len(R.catalog)} songs)\nout:     {R.out} ({len(R.records)} printed)\n{len(todo)} to print" + (" (dry run: nothing is written)" if a.dry else ""), flush=True)
    if a.dry:
        for e in todo:
            print(f"  {R.numbers[e['id']]:4d} {R.S.style_of(song_of(e, land[e['id']])):18s} {e['base']}")
        return
    R.save()             # (every song's number stands from the start)
    line, done = queue.Queue(), [0]
    for e in todo:
        line.put(e)

    def work():
        with prints.Pen() as pen:
            while not R.stop.is_set():
                try:
                    e = line.get_nowait()
                except queue.Empty:
                    return
                hand, t = R.wish(e["id"]), time.time()
                try:
                    rec = R.one(e, lands[e.get("artist") or ""], pen, hand.get("frame"), hand.get("style"))
                    said = f"{rec['page']:10s} {rec['style']:18s} {'face' if rec['face'] else '----'} like {rec['like']:.2f}{' WEAK' if rec['weak'] else ''} {rec['bytes'] // 1024:4d} KB"
                except Exception as x:      # noqa: BLE001  (one bad film doesn't stop the others)
                    R.failed[e["id"]] = str(x)[:200]
                    said = "FAILED " + str(x)[:160]
                with R.lock:
                    done[0] += 1
                    print(f"[{done[0]}/{len(todo)}] {said} {time.time() - t:4.1f} s  {e['base'][:60]}", flush=True)
                if R.new >= 20:
                    R.save()
    ts = [threading.Thread(target=work, daemon=True) for _ in range(max(1, a.workers))]
    for t in ts:
        t.start()
    for t in ts:
        while t.is_alive():
            t.join(0.5)
    R.save()
    weak = [i for i, j in R.jobs.items() if j.get("weak") and i in R.records]
    mb = sum(j.get("bytes") or 0 for i, j in R.jobs.items() if i in R.records) / 1e6
    print(f"{'stopped' if R.stop.is_set() else 'done'}: {done[0]} printed in {time.time() - t0:.0f} s, {len(R.failed)} failed; {len(R.records)} of {len(R.catalog)} songs have pictures ({mb:.0f} MB), {len(weak)} weak")
    for i, why in R.failed.items():
        print("  failed:", i, why)


def one_song(R):
    a, e = R.a, R.by.get(R.a.song)
    if not e:
        sys.exit("no such song: " + a.song)
    if a.remove:
        R.records.pop(a.song, None)
        R.jobs.pop(a.song, None)
        print("removed" if prints.remove(R.out, a.song) else "it had none")
        return R.save()
    c, old, hand = country.valid(e.get("country")) or country.country_of(e.get("artist"), a.lookup, e.get("lang")), R.records.get(a.song) or {}, R.wish(a.song)
    if a.frame is not None:
        if a.frame != "next" and not (a.frame.isdigit() and int(a.frame) < 5):
            sys.exit("--frame next, or 0 to 4")
        hand["frame"] = ((old.get("frame") or 0) + 1) % 5 if a.frame == "next" else int(a.frame)
    if a.style is not None:
        if a.style == "auto":
            hand.pop("style", None)
        elif a.style in R.S.by and a.style not in comicpage.LEFT_OUT:
            hand["style"] = a.style
        else:
            sys.exit("no such style: " + a.style + "; for this song: " + ", ".join(R.S.fitting(song_of(e, c))))
    with prints.Pen() as pen:
        rec = R.one(e, c, pen, hand.get("frame"), hand.get("style"))
    R.save()
    print(f"{e['base']}: {rec['style']} ({rec['page']}), frame {rec['frame']}, likeness {rec['like']}, {rec['bytes'] // 1024} KB, {rec['rev']}")


def sheet(R, path, only=()):
    """Contact sheets to look through, 40 songs on each (FILE.jpg, FILE-2.jpg, ...): the frame, its drawing in the page's large panel, the details,
    the row picture."""
    from PIL import Image, ImageDraw, ImageFont
    ids = [i for i in (only or sorted(R.records, key=lambda i: R.numbers.get(i, 0))) if i in R.records]
    font, H, W, GAP = ImageFont.load_default(15), 150, 1240, 24
    name, ext = os.path.splitext(path)
    for n in range(0, len(ids), 40):
        part = ids[n:n + 40]
        im = Image.new("RGB", (W * 2, (H + GAP) * ((len(part) + 1) // 2)), "#1a1214")
        pen = ImageDraw.Draw(im)
        for k, i in enumerate(part):
            r, j, e, x, y = R.records[i], R.jobs.get(i) or {}, R.by[i], (k % 2) * W, (k // 2) * (H + GAP)
            words = f"{R.numbers.get(i)}  {e.get('title')} / {e.get('artist')}   {r['style']} ({r['page']}, {r['turn']})  frame {r['frame']}  {j.get('like')}{'  WEAK' if j.get('weak') else ''}{'' if j.get('face') else '  no face'}"
            pen.text((x + 4, y + 3), "".join(c if ord(c) < 0x250 else "?" for c in words)[:150], font=font, fill="#ff7fa8" if j.get("weak") else "#fff1dc")
            y, at = y + GAP, x + 4
            film = j.get("film") or {}
            if film.get("picks"):
                try:
                    px, face = prints._frame(R.video(e), film, 0 if film["still"] else r["frame"])
                    q, _ = prints.cut(px, face, 960, 540)
                    im.paste(q.resize((256, 144), Image.LANCZOS), (at, y))
                except Exception:      # noqa: BLE001
                    pass
            at += 262
            (w, h), _, details = comicpage.ROOM[r["page"]]
            big = Image.open(os.path.join(R.out, f"{i}.{r['rev']}.big.webp")).convert("RGB")
            s, (ax, ay) = max(r["big"]["s"], w / 1920, h / 1080), r["big"]["at"]
            x0, y0 = min(max(ax * 1920 - w / s / 2, 0), 1920 - w / s), min(max(ay * 1080 - h / s / 2, 0), 1080 - h / s)
            big = big.crop((round(x0), round(y0), round(x0 + w / s), round(y0 + h / s))).resize((round(w * 144 / h), 144), Image.LANCZOS)
            im.paste(big, (at, y))
            at += big.width + 6
            for d in range(r["d"]):
                q = Image.open(os.path.join(R.out, f"{i}.{r['rev']}.d{d + 1}.webp")).convert("RGB")
                q = q.resize((round(q.width * 70 / q.height), 70), Image.LANCZOS)
                im.paste(q.crop((0, 0, min(q.width, 330), 70)), (at, y + (d % 2) * 74))
                at += 0 if d % 2 == 0 and d + 1 < r["d"] else min(q.width, 330) + 6
            q = Image.open(os.path.join(R.out, f"{i}.{r['rev']}.row.webp")).convert("RGB").resize((260, 94), Image.LANCZOS)
            im.paste(q, (x + W - 270, y + 24))
            pen.rectangle((x + W - 282, y + 24, x + W - 272, y + 118), fill=r["hue"])
        file = path if n == 0 else f"{name}-{n // 40 + 1}{ext}"
        im.save(file, quality=88)
        print("sheet:", file)


def main():
    a = arguments()
    if inside(a.out, a.library) and not a.into_library:
        sys.exit("--out lies inside the library; pictures go there only with --into-library")
    if not os.path.isfile(os.path.join(a.library, "catalog.json")):
        sys.exit("no catalog.json in " + a.library)
    if os.nice(0) < 10:
        os.nice(10)
    R = Run(a)
    for s in (signal.SIGINT, signal.SIGTERM):
        signal.signal(s, lambda *_: R.stop.set())
    if a.song:
        one_song(R)
    else:
        print_all(R)
    if a.sheet and not a.dry:
        sheet(R, a.sheet, [a.song] if a.song else [x.strip() for x in a.songs.split(",") if x.strip()])


if __name__ == "__main__":
    main()
