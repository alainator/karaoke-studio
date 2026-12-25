"""A comic music video of its own for a song that has none: the whole way from a story to a film, with the rules of
docs/VIDEO-RULES.md built in. Who thinks (writes the story, judges the pictures) is an agent, through `ks film`; who decides is
a person; this keeps the state, runs the models one after the other and refuses to skip a step.

    wanted -> story? -> making -> film? -> approved          (a "no" from the person goes back, with what was wrong as notes)

- wanted:   somebody asked for a film. The agent writes the story as shots (story()). Nothing is drawn yet.
- story?:   the person reads it: yes, or no with notes (answer()).
- making:   reference pictures first, then a still picture per shot, then takes that move, then the cut. Every picture and take is looked
            at and checked in words (check()), hand by hand, before the next step may use it. Two failed rounds: the shot itself has to change.
            Then somebody who made nothing of it watches the finished cut, somebody compares what appears twice (audit()).
- film?:    the person watches it: yes, or no with notes, each of which becomes a rule for the next films (own_rules()).
- approved: app.py adds it to the song as a version; publishing is the usual button.

Everything is in <job>/film/: film.json, pictures/, takes/, cut.mp4. No web code here."""
import hashlib, json, os, re, shutil, threading, time

import comfy
import config as C
import filmcut
import videoswap

HERE = os.path.dirname(os.path.abspath(__file__))
RULES = os.path.join(HERE, "docs", "VIDEO-RULES.md")
NAME = "KaraPOW comic"
LOOK_NOT = "Full-bleed comic book illustration filling the whole image. No text, no letters, no signs, no speech bubbles, no border, no frame."
TRIES = 2             # so many failed rounds on one spot, then the shot has to change (rules 2 and 3)
SIZE_OFF = 0.25       # a prop may measure this much more or less than the story says
STILL_MOST = 0.5      # a shot stands still at its end for at most so long
SLOW_MOST = 1.6
MOST_SHOTS, MOST_AT_ONCE = 80, 8
# what the local models can't draw well (rule 1.2): such a shot counts as the film's one risky shot
HARD = {"a mirror": r"mirrors?|reflections?", "smoke": r"smoke|smoking|cigarettes?", "drawn tears": r"tears?|teardrops?|cry|cries|crying|weeps?|weeping|sobs?|sobbing",
        "writing in the picture": r"letters? on|a sign|signs|written|writes|writing|newspaper", "a thin line that must join": r"threads?|strings?|needles?|seams?|sews|sewing|knits?|knitting|ribbons?",
        "a hand doing something small": r"typing|types on|strums?|strumming|plays (?:the |a |his |her |their )?(?:guitar|piano|violin)|lights a|ties|tying|holds hands|holding hands|hand in hand"}
_NOT = re.compile(r"\b(?:no|not|without|never|nor)\s+(?:\w+\s+){0,2}$")
_LOCK = threading.RLock()
ID = re.compile(r"[a-z0-9][a-z0-9-]{0,23}")


class FilmError(Exception):
    def __init__(self, text, status=400):
        super().__init__(text)
        self.status = status


# ---------- state ----------
def folder(job_dir, *more):
    return os.path.join(job_dir, "film", *more)


def load(job_dir, must=True):
    try:
        with open(folder(job_dir, "film.json"), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        if must:
            raise FilmError("this song has no film of its own being made", 404) from None
        return None


def _save(job_dir, d):
    p = folder(job_dir, "film.json")
    d["changed"] = time.time()
    with open(p + ".tmp", "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(p + ".tmp", p)


class change:
    """with change(job_dir) as d: ...   the state, under the lock, saved when nothing went wrong."""
    def __init__(self, job_dir):
        self.dir = job_dir

    def __enter__(self):
        _LOCK.acquire()
        try:
            self.d = load(self.dir)
        except BaseException:
            _LOCK.release()
            raise
        return self.d

    def __exit__(self, kind, *a):
        try:
            if kind is None:
                if self.d.get("stuck") and self.d["stuck"].get("new") is None:
                    self.d["stuck"] = None              # (something changed: it can go on)
                elif self.d.get("stuck"):
                    del self.d["stuck"]["new"]
                _save(self.dir, self.d)
        finally:
            _LOCK.release()


def _next(d, letter):
    d["n"][letter] = d["n"].get(letter, 0) + 1
    return f"{letter}{d['n'][letter]}"


def _text(v, name, least=0, most=2000):
    v = re.sub(r"\s+", " ", str(v if v is not None else "")).strip()
    if len(v) < least:
        raise FilmError(f"{name}: say it in words" if v else f"{name} is missing")
    if len(v) > most:
        raise FilmError(f"{name} is too long ({most} letters at most)")
    return v


def _state(d, *want):
    if d["state"] not in want:
        now = {"wanted": "its story isn't written yet", "story?": "the person hasn't said yes to the story yet", "making": "it's being made",
               "film?": "the person is asked about the finished film", "approved": "the person said yes to the film"}[d["state"]]
        raise FilmError(f"not now: {now}", 409)


def shot_of(d, n):
    s = next((s for s in d["shots"] if str(s["id"]) == str(n)), None)
    if not s:
        raise FilmError(f"there's no shot {n}", 404)
    return s


def new(job_dir, song, idea, by):
    """song: {"artist", "title", "length", "look", "rtl", "country"} as app.py knows it."""
    with _LOCK:
        d = load(job_dir, must=False)
        if d and d["state"] != "approved":
            raise FilmError("a film for this song is already being made", 409)
        if d:                                    # (another one after an approved one: the old one's work is put aside, its version stays)
            shutil.rmtree(folder(job_dir) + ".old", ignore_errors=True)
            os.replace(folder(job_dir), folder(job_dir) + ".old")
        for x in ("pictures", "takes"):
            os.makedirs(folder(job_dir, x), exist_ok=True)
        d = {"v": 1, "state": "wanted", "song": song, "idea": _text(idea, "the idea"), "by": by, "at": time.time(), "name": NAME, "gpu": "auto", "n": {}, "makers": [], "story": None, "shots": [],
             "pictures": {}, "takes": {}, "tasks": [], "notes": [], "cut": None, "audits": {}, "answers": []}
        _save(job_dir, d)
        return d


def remove(job_dir):
    with _LOCK:
        shutil.rmtree(folder(job_dir), ignore_errors=True)


def _maker(d, by):
    if by not in d["makers"]:
        d["makers"].append(by)


# ---------- 1. the story ----------
def hard(text):
    """What of HARD a text asks for ("no tears" doesn't)."""
    t = str(text or "").lower()
    return [what for what, rx in HARD.items() if any(not _NOT.search(t[:m.start()]) for m in re.finditer(rf"\b(?:{rx})\b", t))]


def _things(story, kind, sized=False):
    out, seen = [], set()
    for x in story.get(kind) or []:
        i = str(x.get("id") or "").lower()
        if not ID.fullmatch(i) or i in seen:
            raise FilmError(f"{kind}: every one needs its own short id (letters, digits, -), not “{i}”")
        seen.add(i)
        t = {"id": i, "name": _text(x.get("name") or i, f"{kind} {i}: the name", most=60), "looks": _text(x.get("looks"), f"{kind} {i}: how it looks", 15)}
        if sized and x.get("size"):
            try:
                t["size"] = [round(float(v), 2) for v in x["size"]]
                assert len(t["size"]) == 2 and min(t["size"]) > 0
            except (TypeError, ValueError, AssertionError):
                raise FilmError(f"props {i}: the size is [width, height], counted in heads") from None
        out.append(t)
    return out


def _shot(x, d_story, length, i):
    n = f"shot {x.get('id', i + 1)}"
    try:
        at = round(float(x.get("at")), 3)
    except (TypeError, ValueError):
        raise FilmError(f"{n}: “at” is the second of the song it begins") from None
    if not 0 <= at < length:
        raise FilmError(f"{n} begins outside the song ({length:.1f} s)")
    s = {"id": str(x.get("id", i + 1)).lower(), "at": at, "line": _text(x.get("line"), f"{n}: what happens", 12, 300), "feel": _text(x.get("feel"), f"{n}: what the viewer should feel", 3, 200),
         "seen": _text(x.get("seen"), f"{n}: how it is seen (from behind, wide, faces only...)", 3, 200), "place": None, "time": _text(x.get("time"), f"{n}: day or night", 2, 40),
         "risky": bool(x.get("risky")), "why": _text(x.get("why"), "why", 0, 300), "rounds": {"picture": [], "take": []}, "picture": None, "take": None, "cut": {}}
    if not ID.fullmatch(s["id"]):
        raise FilmError(f"{n}: the id is a number or a short name")
    for key, kind in (("who", "people"), ("props", "props")):
        s[key] = [str(v).lower() for v in x.get(key) or []]
        known = {t["id"] for t in d_story[kind]}
        if set(s[key]) - known:
            raise FilmError(f"{n}: {', '.join(sorted(set(s[key]) - known))} isn't among the story's {kind}")
    if x.get("place"):
        s["place"] = str(x["place"]).lower()
        if s["place"] not in {t["id"] for t in d_story["places"]}:
            raise FilmError(f"{n}: the place {s['place']} isn't among the story's places")
    if x.get("page"):
        s["page"] = str(x["page"])[:20]
        if x.get("layout"):
            if x["layout"] not in filmcut.LAYOUTS:
                raise FilmError(f"{n}: a page's layout is one of {', '.join(filmcut.LAYOUTS)}")
            s["layout"] = x["layout"]
    if x.get("again") is not None:
        s["again"] = str(x["again"]).lower()     # the same take as another shot, seen again (in a page, cropped)
    return s


def _risk(s):
    h = hard(s["line"] + ". " + s["seen"])
    if h and not s["risky"]:
        raise FilmError(f"shot {s['id']} asks for {', '.join(h)}: the models don't draw that well. Show it in an easier way (from behind, its result, faces, through a window), "
                        "or call it the film's one risky shot (“risky”: true, with “why”)")
    if s["risky"] and len(s["why"]) < 10:
        raise FilmError(f"shot {s['id']} is risky: say in “why” what the story loses without it")


def story(job_dir, x, by):
    """The story as shots, for the person to read. x: {"told", "look"?, "people", "props", "places", "shots"}."""
    with change(job_dir) as d:
        _state(d, "wanted", "story?")
        if not isinstance(x, dict) or not isinstance(x.get("shots"), list):
            raise FilmError("a story is an object with people, props, places and shots")
        length = float(d["song"]["length"])
        st = {"told": _text(x.get("told"), "told: the whole story in a few sentences", 40, 3000), "look": _text(x.get("look") or d["song"]["look"], "the look", 10, 800),
              "people": _things(x, "people"), "props": _things(x, "props", sized=True), "places": _things(x, "places")}
        if not 1 <= len(x["shots"]) <= MOST_SHOTS:
            raise FilmError(f"a film has 1 to {MOST_SHOTS} shots")
        shots = sorted((_shot(s, st, length, i) for i, s in enumerate(x["shots"])), key=lambda s: s["at"])
        ids = [s["id"] for s in shots]
        if len(set(ids)) != len(ids):
            raise FilmError("two shots have the same id")
        if shots[0]["at"] > 0.01:
            raise FilmError("the first shot begins at 0: the picture never waits for the song")
        for s in shots:
            _risk(s)
            if s.get("again") and (s["again"] not in ids or shot_of({"shots": shots}, s["again"]).get("again")):
                raise FilmError(f"shot {s['id']}: “again” names another shot of the story")
        risky = [s["id"] for s in shots if s["risky"]]
        if len(risky) > 1:
            raise FilmError(f"at most one risky shot in a film, and these are {len(risky)}: {', '.join(risky)}")
        for t in st["props"]:
            if not t.get("size") and sum(t["id"] in s["props"] for s in shots) > 1:
                raise FilmError(f"the prop {t['id']} appears more than once: give its size in heads, [width, height]")
        segs = filmcut.segments(shots, length)
        for g, after in zip(segs, segs[1:] + [None]):
            if g["end"] - g["start"] < 1:
                raise FilmError(f"shot {g['shots'][0]['id']} is shorter than a second")
            if len(g["shots"]) > 1 or g["page"]:
                try:
                    filmcut.layout_of(g)
                except ValueError as e:
                    raise FilmError(f"page {g['page']}: {e}") from None
        d.update(story=st, shots=shots, state="story?", pictures={}, takes={}, cut=None, audits={})
        for n in d["notes"]:
            n["done"] = n.get("done") or "the story was written again"
        _maker(d, by)
        return d


def answer(job_dir, yes, notes, by):
    """The person's yes or no, to the story or to the finished film. notes: [{"shot": id or None, "text"}]. -> the state."""
    with change(job_dir) as d:
        _state(d, "story?", "film?", *([] if yes else ["approved"]))      # (after a yes something can still turn up)
        what = "story" if d["state"] == "story?" else "film"
        got = [{"shot": str(n["shot"]) if n.get("shot") not in (None, "") else None, "text": _text(n.get("text"), "what's wrong", 2, 1000)} for n in notes or [] if str(n.get("text") or "").strip()]
        if not yes and not got:
            raise FilmError("say what's wrong, so it can be made right")
        for n in got:
            if n["shot"]:
                shot_of(d, n["shot"])
        d["answers"].append({"to": what, "yes": bool(yes), "by": by, "at": time.time(), "notes": got, "cut": (d["cut"] or {}).get("sha")})
        for n in got:
            _note(d, n["shot"], n["text"], by, "person")
        if yes:
            d["state"] = "making" if what == "story" else "approved"
        else:
            d["state"] = "wanted" if what == "story" else "making"
        if what == "film" and got:
            own_rule(d["song"], got)
        return d


def _note(d, shot, text, by, kind):
    d["notes"].append({"id": _next(d, "n"), "shot": shot, "text": text, "by": by, "kind": kind, "at": time.time(), "done": None})
    if shot:            # what was turned down is a new spot: its tries count from here
        s = shot_of(d, shot)
        s["rounds"] = {"picture": [], "take": []}


def say(job_dir, shot, text, by):
    """The person says something about a film while it's being made: it has to be dealt with before they are asked again."""
    with change(job_dir) as d:
        _state(d, "making")
        shot = str(shot) if shot not in (None, "") else None
        text = _text(text, "what's wrong", 2, 1000)
        _note(d, shot, text, by, "person")
        own_rule(d["song"], [{"shot": shot, "text": text}])
        return d


def stuck(job_dir, why):
    """The agent gives up for now: the film waits for the person, until anything about it changes."""
    with change(job_dir) as d:
        d["stuck"] = {"why": _text(why, "why", 3, 400), "at": time.time(), "new": True}
        return d


def go_on(job_dir):
    with change(job_dir) as d:
        return d


def set_gpu(job_dir, gpu, names):
    """Which graphics card draws this film: "auto" (whichever is free) or one by name."""
    with change(job_dir) as d:
        if gpu != "auto" and gpu not in names:
            raise FilmError("the card is auto or one of: " + ", ".join(names))
        d["gpu"] = gpu
        return d


def note_done(job_dir, nid, how, by):
    with change(job_dir) as d:
        n = next((n for n in d["notes"] if n["id"] == nid), None)
        if not n:
            raise FilmError(f"there's no note {nid}", 404)
        n.update(done=_text(how, "what was done about it", 8, 600), done_by=by)
        return d


# ---------- the person's own rules ----------
def own_path():
    return os.path.join(C.DATA, "video-rules.md")


def own_rule(song, notes):
    """What a person turned down in a film is kept as a rule for all films (docs/VIDEO-RULES.md, 6.4)."""
    p = own_path()
    first = not os.path.exists(p)
    with open(p, "a", encoding="utf-8") as f:
        if first:
            f.write("# What was turned down in earlier films\n\nEvery line was somebody's reason to send a film back. Don't make the same mistake again.\n\n")
        for n in notes:
            f.write(f"- {n['text']} ({song['title']}" + (f", shot {n['shot']}" if n["shot"] else "") + f", {time.strftime('%Y-%m-%d')})\n")


def rules():
    out = open(RULES, encoding="utf-8").read()
    try:
        out += "\n" + open(own_path(), encoding="utf-8").read()
    except OSError:
        pass
    return out


# ---------- 2. pictures ----------
def owner(d, of):
    """("shot"|"people"|"props"|"places", the shot or thing) for "4", "person:mae", "prop:box", "place:shop"."""
    of = str(of or "").lower()
    kind, colon, i = of.partition(":")
    if not colon or kind == "shot":
        return "shot", shot_of(d, i if colon else of)
    kinds = {"person": "people", "prop": "props", "place": "places"}
    t = next((t for t in (d["story"] or {}).get(kinds.get(kind), []) if t["id"] == i), None)
    if not t:
        raise FilmError(f"there's no {of} in the story", 404)
    return kinds[kind], t


def _of(kind, x):
    return x["id"] if kind == "shot" else {"people": "person", "props": "prop", "places": "place"}[kind] + ":" + x["id"]


def needs_ref(d):
    """The people, and the props and places that appear in more than one shot: they get a checked picture before any shot is drawn."""
    real = [s for s in d["shots"] if not s.get("again")]
    out = [("people", t) for t in d["story"]["people"] if any(t["id"] in s["who"] for s in real)]
    out += [("props", t) for t in d["story"]["props"] if sum(t["id"] in s["props"] for s in real) > 1]
    return out + [("places", t) for t in d["story"]["places"] if sum(t["id"] == s["place"] for s in real) > 1]


def _refs(d, s):
    """The reference pictures a shot is drawn from: its people, then its props, then its place."""
    must = {(k, t["id"]) for k, t in needs_ref(d)}
    out = []
    for kind, ids in (("people", s["who"]), ("props", s["props"]), ("places", [s["place"]] if s["place"] else [])):
        for i in ids:
            t = next(t for t in d["story"][kind] if t["id"] == i)
            if (kind, i) in must:
                if not t.get("picture"):
                    raise FilmError(f"shot {s['id']} needs the reference picture of {_of(kind, t)} first (draw it, look at it, check it)", 409)
                out.append(t["picture"])
    return out


def _round(d, s, what, items):
    """A new round on a shot's picture or take: refused after TRIES rounds without a good one."""
    r = s["rounds"][what]
    made = [items[i] for t in r for i in _made(d, t) if i in items]
    if any((x["check"] or {}).get("ok") for x in made):
        return
    if any(not x["check"] for x in made):
        raise FilmError(f"shot {s['id']}: look at the last round first (check every {what}; of a bad one only say what's wrong: ks film bad)", 409)
    if len(r) >= TRIES:
        raise FilmError(f"shot {s['id']}: {len(r)} rounds failed. Don't try a third time: change the shot to an easier one (ks film shot), then draw again", 409)


def _made(d, task):
    t = next((t for t in d["tasks"] if t["id"] == task), None)
    return t["made"] if t else []


def _task(d, kind, by, **more):
    t = {"id": _next(d, "k"), "kind": kind, "by": by, "at": time.time(), "state": "queued", "made": [], "error": None, **more}
    d["tasks"].append(t)
    d["tasks"] = d["tasks"][-400:]
    return t


def _new_picture(d, of, by, **more):
    i = _next(d, "p")
    d["pictures"][i] = {"id": i, "shot": of, "file": None, "by": by, "at": time.time(), "zooms": [], "check": None, **more}
    return i


def draw(job_dir, of, prompt, by, n=4, seed=None, refs=None, base=None):
    """Queue n pictures of a shot, or of a person, prop or place for the reference sheet. A shot is drawn from its reference
    pictures by itself; refs: other pictures to draw from instead; base: change this picture by instruction."""
    with change(job_dir) as d:
        _state(d, "making")
        kind, x = owner(d, of)
        prompt = _text(prompt, "the picture in words", 20, 4000)
        n = max(1, min(MOST_AT_ONCE, int(n or 4)))
        if kind == "shot":
            if x.get("again"):
                raise FilmError(f"shot {x['id']} shows shot {x['again']} again: draw that one")
            h = [] if x["risky"] else hard(prompt)
            if h:
                raise FilmError(f"the picture asks for {', '.join(h)}, and shot {x['id']} isn't the risky one: leave it out or show it another way")
            use = [base] + list(refs or []) if base else list(refs) if refs else _refs(d, x)
            _refs(d, x)                 # (also with refs of its own: the sheet has to be there)
            _round(d, x, "picture", d["pictures"])
        else:
            use = ([base] if base else []) + list(refs or [])
        for p in use:
            if not (d["pictures"].get(p) or {}).get("file"):
                raise FilmError(f"there's no picture {p}", 404)
        seed = comfy.seed_of(seed)
        names = {p["picture"]: p["name"] for k in ("people", "props", "places") for p in d["story"][k] if p.get("picture")}
        known = [names[p] for p in use[:3] if p in names]
        first = f"Draw a new scene with exactly these, as in the reference pictures, in this order: {', '.join(known)}. " if known and not base else ""
        t = _task(d, "draw", by, of=_of(kind, x), prompt=prompt if base else f"{first}{prompt} {LOOK_NOT} {d['story']['look']}", refs=use[:3], left_out=use[3:], seed=seed)
        t["made"] = [_new_picture(d, _of(kind, x), by, seed=seed + i, base=base, prompt=prompt) for i in range(n)]
        if kind == "shot":
            x["rounds"]["picture"].append(t["id"])
        _maker(d, by)
        return t


def fix_picture(job_dir, pid, other, boxes, by, soft=4):
    """The boxes of picture `other` laid over picture pid: only the repaired spot, the rest stays the original."""
    with change(job_dir) as d:
        _state(d, "making")
        a, b = _item(d, pid), _item(d, other)
        i = _new_picture(d, a["shot"], by, patched=[pid, other])
        p = f"pictures/{i}.png"
        filmcut.patch_picture(folder(job_dir, a["file"]), folder(job_dir, b["file"]), _boxes(boxes), float(soft), folder(job_dir, p))
        d["pictures"][i]["file"] = p
        return i


def _boxes(v):
    try:
        out = [[float(a) for a in b] for b in v]
        assert out and all(len(b) == 4 and b[0] >= 0 and b[1] >= 0 and b[2] >= 4 and b[3] >= 4 and b[0] + b[2] <= filmcut.TW and b[1] + b[3] <= filmcut.TH for b in out)
        return out
    except (TypeError, ValueError, AssertionError):
        raise FilmError("a box is x,y,width,height inside 1280x720") from None


def _item(d, i):
    x = d["pictures"].get(i) or d["takes"].get(i)
    if not x:
        raise FilmError(f"there's no picture or take {i}", 404)
    if not x["file"]:
        raise FilmError(f"{i} isn't there yet" if not x.get("error") else f"{i} failed: {x['error']}", 409)
    return x


# ---------- 3. takes ----------
def move(job_dir, n, motion, by, takes=2, seed=None):
    """Queue takes of a shot: its checked picture, moving."""
    with change(job_dir) as d:
        _state(d, "making")
        s = shot_of(d, n)
        if s.get("again"):
            raise FilmError(f"shot {s['id']} shows shot {s['again']} again: animate that one")
        if not s["picture"]:
            raise FilmError(f"shot {s['id']} has no picture that passed its check: only a good picture is animated", 409)
        motion = _text(motion, "what moves, and what must not", 20, 2000)
        if not re.search(r"\b(?:still|not move|don't move|doesn't move|locked|stays?|nothing else)\b", motion.lower()):
            raise FilmError("say as well what must not move (“both hands stay where they are”, “the camera is locked”)")
        _round(d, s, "take", d["takes"])
        seed = comfy.seed_of(seed)
        t = _task(d, "move", by, of=s["id"], prompt=motion, refs=[s["picture"]], seed=seed)
        for i in range(max(1, min(4, int(takes or 2)))):
            k = _next(d, "t")
            d["takes"][k] = {"id": k, "shot": s["id"], "file": None, "by": by, "at": time.time(), "seed": seed + i, "picture": s["picture"], "prompt": motion, "zooms": [], "seen": [], "check": None}
            t["made"].append(k)
        s["rounds"]["take"].append(t["id"])
        _maker(d, by)
        return t


def fix_take(job_dir, tid, ops, by):
    """A repaired copy of a take (filmcut.repair_take); it is looked at and checked like any other."""
    with change(job_dir) as d:
        _state(d, "making")
        a = _item(d, tid)
        if tid not in d["takes"] or not isinstance(ops, dict) or not ops:
            raise FilmError("say what to repair: patches, hold, play, mirror or crop")
        for p in ops.get("patches") or []:
            p["boxes"] = _boxes(p.get("boxes"))
        k = _next(d, "t")
        rec = {"id": k, "shot": a["shot"], "file": f"takes/{k}.mp4", "by": by, "at": time.time(), "from": tid, "ops": ops, "picture": a.get("picture"), "zooms": [], "seen": [], "check": None}
        try:
            rec["drawings"] = filmcut.repair_take(folder(job_dir, a["file"]), ops, folder(job_dir, rec["file"]), lambda i: folder(job_dir, _item(d, i)["file"]))
        except (ValueError, TypeError, KeyError) as e:
            raise FilmError(str(e) or "that repair isn't understood") from None
        d["takes"][k] = rec
        return k


# ---------- looking and checking ----------
def look(job_dir, i, which="all", box=None):
    """A picture to look at; what was looked at is remembered, because a check has to rest on it."""
    with change(job_dir) as d:
        x = _item(d, i)
        b = _boxes([box])[0] if box else None
        path = folder(job_dir, x["file"])
        im = filmcut.look_take(path, which if which in ("all", "end") else "all", b) if i in d["takes"] else filmcut.look_picture(path, b)
        if b:
            if b not in x["zooms"]:
                x["zooms"].append(b)
        elif i in d["takes"] and which not in x["seen"]:
            x["seen"].append(which)
        return im


PICTURE_ASKS = {"story": "it shows the line of the story, also to somebody who never read the prompt", "real": "a real person would do it like this", "through": "nothing goes through anything",
                "joins": "lines that must join do join (or there are none)", "same": "hair, clothes, nails, jewelry, props and place are as on the reference sheet", "background": "the people and things in the background are right as well (or there are none)"}
TAKE_ASKS = {"story": "moving, it still means the line of the story", "faces": "eyes and mouths stay right and fit the mood", "props": "things keep their shape and place; nothing opens, appears or vanishes",
             "background": "light, water, people and things behind stay right", "end": "the last second is as good as the rest"}


def check(job_dir, i, c, by):
    """The check of a picture or take, in words. c: {"what", "arms": [{"whose", "fingers", "zoom", "ok"}] or "no_hands": true, "sizes": {prop: [w, h] or null},
    every key of PICTURE_ASKS / TAKE_ASKS: true or false, "wrong": what's wrong}. -> (passed, why not)."""
    with change(job_dir) as d:
        _state(d, "making")
        x, take = _item(d, i), i in d["takes"]
        kind, own = owner(d, x["shot"])
        if not isinstance(c, dict):
            raise FilmError("a check is an object")
        asks = TAKE_ASKS if take else PICTURE_ASKS if kind == "shot" else {k: v for k, v in PICTURE_ASKS.items() if k in ("real", "through", "joins")}
        if c.get("bad") is True:                 # turned down at once: what's wrong is all there is to say
            x["check"] = {"ok": False, "wrong": _text(c.get("wrong"), "wrong: what's wrong with it", 5, 600), "by": by, "at": time.time()}
            _unpick(own, i, kind, take)
            _maker(d, by)
            return False, [x["check"]["wrong"]]
        out = {"what": _text(c.get("what"), "what: say what you see happening, in your own words", 15, 600), "by": by, "at": time.time(), "wrong": _text(c.get("wrong"), "wrong", 0, 600)}
        bad = []
        for k, means in asks.items():
            if not isinstance(c.get(k), bool):
                raise FilmError(f"{k}: true or false? ({means})")
            out[k] = c[k]
            if not c[k]:
                bad.append("not so: " + means)
        if take and bad == [] and not {"all", "end"} <= set(x["seen"]):
            raise FilmError(f"look at {i} first: the whole take and its last second (ks film look {i}, ks film look {i} --end)", 409)
        arms = c.get("arms") or []
        if not arms and c.get("no_hands") is not True:
            raise FilmError("arms: follow every arm in the picture to its fingertips, each hand enlarged on its own; or “no_hands”: true when there really is none")
        out["arms"], used = [], []
        for a in arms:
            who = _text(a.get("whose"), "arms: whose arm", 2, 80)
            if not isinstance(a.get("ok"), bool):
                raise FilmError(f"{who}: ok true or false?")
            z = _boxes([a.get("zoom")])[0]
            if z not in x["zooms"]:
                raise FilmError(f"{who}: enlarge that hand first (ks film look {i} --zoom {','.join(f'{v:g}' for v in z)})", 409)
            if z in used:
                raise FilmError(f"{who}: every hand is enlarged on its own; two of them name the same spot")
            used.append(z)
            out["arms"].append({"whose": who, "fingers": _text(a.get("fingers"), f"{who}: the fingers in words", 3, 200), "zoom": z, "ok": a["ok"]})
            if not a["ok"]:
                bad.append(f"{who}: {out['arms'][-1]['fingers']}")
        if kind == "shot" and not take:
            out["sizes"] = {}
            for t in d["story"]["props"]:
                if t["id"] in own["props"] and t.get("size"):
                    if t["id"] not in (c.get("sizes") or {}):
                        raise FilmError(f"sizes: measure {t['id']} against a head ([width, height]; null when it isn't seen whole)")
                    m = c["sizes"][t["id"]]
                    if m is None:
                        out["sizes"][t["id"]] = None
                        continue
                    try:
                        m = [round(float(v), 2) for v in m]
                        off = max(abs(a / b - 1) for a, b in zip(m, t["size"], strict=True))
                    except (TypeError, ValueError):
                        raise FilmError(f"sizes: {t['id']} is [width, height] in heads") from None
                    out["sizes"][t["id"]] = m
                    if off > SIZE_OFF:
                        bad.append(f"{t['id']} is {m[0]:g} x {m[1]:g} heads, not {t['size'][0]:g} x {t['size'][1]:g}")
        if bad and len(out["wrong"]) < 5:
            raise FilmError("wrong: say what's wrong, the next try learns from it")
        if out["wrong"] and not bad:
            raise FilmError("something is wrong, but every answer says it's fine: which one isn't?")
        out["ok"] = not bad
        x["check"] = out
        _maker(d, by)
        slot = "take" if take else "picture"
        if out["ok"]:
            if not take and own.get("picture") != i and kind == "shot":
                own["take"] = None               # (another picture: its old takes show something else)
            own[slot] = i
        else:
            _unpick(own, i, kind, take)
        return out["ok"], bad


def _unpick(own, i, kind, take):
    if own.get("take" if take else "picture") == i:
        own["take" if take else "picture"] = None
        if not take and kind == "shot":
            own["take"] = None


def pick(job_dir, i, by):
    """Use another picture or take that passed its check."""
    with change(job_dir) as d:
        _state(d, "making")
        x = _item(d, i)
        if not (x["check"] or {}).get("ok"):
            raise FilmError(f"{i} hasn't passed its check", 409)
        kind, own = owner(d, x["shot"])
        slot = "take" if i in d["takes"] else "picture"
        if slot == "picture" and kind == "shot" and own.get("picture") != i:
            own["take"] = None
        own[slot] = i
        return d


def change_shot(job_dir, n, x, by):
    """Another way to show a shot (after two failed rounds it has to be one), or its place in the cut. The person sees later what changed."""
    with change(job_dir) as d:
        _state(d, "making")
        s = shot_of(d, n)
        new_look = False
        if x.get("line") or x.get("seen"):
            t = dict(s, line=_text(x.get("line") or s["line"], "what happens", 12, 300), seen=_text(x.get("seen") or s["seen"], "how it is seen", 3, 200), risky=bool(x.get("risky", s["risky"])), why=_text(x.get("why") or s["why"], "why", 0, 300))
            if (t["line"], t["seen"]) == (s["line"], s["seen"]):
                raise FilmError("that is the same shot as before")
            for key, kind in (("who", "people"), ("props", "props")):
                if key in x:
                    t[key] = [str(v).lower() for v in x[key]]
                    if set(t[key]) - {q["id"] for q in d["story"][kind]}:
                        raise FilmError(f"{key}: only what the story has")
            _risk(t)
            if t["risky"] and any(o["risky"] for o in d["shots"] if o is not s):
                raise FilmError("the film has its one risky shot already")
            t.setdefault("was", {"line": s["line"], "seen": s["seen"]})
            t.update(rounds={"picture": [], "take": []}, picture=None, take=None, cut={})
            s.clear()
            s.update(t)
            new_look = True
        if x.get("cut"):
            c = dict(s.get("cut") or {})
            for k, lo, hi in (("from", 0, 30), ("slow", .7, SLOW_MOST), ("x", 0, 1), ("y", 0, 1), ("zoom", 1, 3)):
                if k in x["cut"]:
                    try:
                        v = float(x["cut"][k])
                    except (TypeError, ValueError):
                        raise FilmError(f"cut: {k} is a number") from None
                    if not lo <= v <= hi:
                        raise FilmError(f"cut: {k} lies between {lo} and {hi}")
                    c[k] = round(v, 3)
            s["cut"] = c
        if x.get("at") is not None:
            order = sorted(d["shots"], key=lambda q: q["at"])
            i, at = order.index(s), float(x["at"])
            if i == 0 and at != 0 or i and at <= order[i - 1]["at"] or at >= (order[i + 1]["at"] if i + 1 < len(order) else d["song"]["length"]):
                raise FilmError("a shot can only move between its neighbours")
            s["at"] = round(at, 3)
        if not (new_look or x.get("cut") or x.get("at") is not None):
            raise FilmError("say what changes: line, seen, at or cut")
        _maker(d, by)
        return s


# ---------- 5. the cut ----------
def source(d, s):
    """The shot whose take a shot shows."""
    return shot_of(d, s["again"]) if s.get("again") else s


def signature(d, s):
    """What of a shot is seen in the film: when this changes, somebody has to watch it again."""
    g = next(g for g in filmcut.segments(d["shots"], d["song"]["length"]) if any(q["id"] == s["id"] for q in g["shots"]))
    return hashlib.sha1(json.dumps([source(d, s)["take"], s.get("cut"), s["at"], g["start"], g["end"], g["layout"], [q["id"] for q in g["shots"]]], sort_keys=True).encode()).hexdigest()[:12]


def cut_signature(d):
    return hashlib.sha1("".join(signature(d, s) for s in d["shots"]).encode()).hexdigest()[:12]


def problems(d):
    """What a machine can see of the cut: shots that stand still at the end, or are over before they begin."""
    out = []
    for g in filmcut.segments(d["shots"], d["song"]["length"]):
        for s in g["shots"]:
            t = d["takes"].get(source(d, s)["take"] or "")
            if t:
                still = filmcut.shows(s, t["drawings"], g["end"] - max(g["start"], s["at"]))
                if still > STILL_MOST:
                    out.append(f"shot {s['id']} stands still for {still:.1f} s at its end: slow it down ({SLOW_MOST} at most), begin earlier in the take, move its neighbour, or make a longer one by playing it back")
    return out


def cut(job_dir, by):
    with change(job_dir) as d:
        _state(d, "making")
        no = [s["id"] for s in d["shots"] if not s.get("again") and not s["take"]]
        if no:
            raise FilmError(f"these shots have no take that passed its check: {', '.join(no)}", 409)
        p = problems(d)
        if p:
            raise FilmError("; ".join(p), 409)
        if any(t["kind"] == "cut" and t["state"] in ("queued", "running") for t in d["tasks"]):
            raise FilmError("it's being cut already", 409)
        return _task(d, "cut", by, of="film")


# ---------- 6. the final check ----------
def compared(d):
    """What appears in more than one shot: {"person:mae": [shot ids], ...}."""
    out = {}
    for kind, key in (("people", "who"), ("props", "props"), ("places", "place")):
        for t in d["story"][kind]:
            ids = [s["id"] for s in d["shots"] if (t["id"] in s[key] if key != "place" else s["place"] == t["id"])]
            if len(ids) > 1:
                out[_of(kind, t)] = ids
    return out


def _sig_of(d, role, key):
    return signature(d, shot_of(d, key)) if role == "watch" else hashlib.sha1("".join(str(source(d, shot_of(d, i))["take"]) for i in compared(d)[key]).encode()).hexdigest()[:12]


def _fresh_cut(d):
    if not d["cut"] or d["cut"]["sig"] != cut_signature(d):
        raise FilmError("cut the film first (ks film cut): the last cut isn't what the shots are now", 409)


def left(d, role):
    """What this role still has to look at in the film as it is now."""
    keys = [s["id"] for s in d["shots"]] if role == "watch" else list(compared(d))
    have = d["audits"].get(role) or {}
    return [k for k in keys if (have.get(k) or {}).get("sig") != _sig_of(d, role, k)]


KNOW = "It is a comic: a page of panels shows several moments side by side, a panel stands still until its turn comes, little moves, and a hand outside the picture is no mistake. " \
       "odd: what somebody watching it once at normal speed would notice or not understand. small: what only a close look finds."


def audit_task(job_dir, role):
    """What a checker is given: times and questions, never the prompts, the story's lines or what was hard."""
    d = load(job_dir)
    _state(d, "making")
    _fresh_cut(d)
    if role not in ("watch", "compare"):
        raise FilmError("a checker watches or compares")
    segs, times = filmcut.segments(d["shots"], d["song"]["length"]), {}
    for g in segs:
        for j, s in enumerate(g["shots"]):
            times[s["id"]] = [round(max(g["start"], s["at"]), 2), round(g["end"], 2), f"panel {j + 1} of {len(g['shots'])}" if len(g["shots"]) > 1 else None]
    if role == "watch":
        return {"role": role, "ask": "What is happening here, and is anything odd? Look also at every hand, and at what moves.", "know": KNOW, "items": [{"key": k, "from": times[k][0], "to": times[k][1], "panel": times[k][2]} for k in left(d, role)]}
    by = compared(d)
    names = {_of(kind, t): t["name"] for kind in ("people", "props", "places") for t in d["story"][kind]}
    return {"role": role, "ask": "Is it the same person, thing or place each time: face, hair, clothes, jewelry, shape, color, size against a head, light?", "know": KNOW,
            "items": [{"key": k, "name": names[k], "shots": [{"shot": i, "from": times[i][0], "to": times[i][1], "panel": times[i][2]} for i in by[k]]} for k in left(d, role)]}


def audit(job_dir, role, answers, by):
    """A checker's answers: {key: {"what", "odd", "small"}}; anything odd becomes a note that has to be dealt with, small remarks are only kept."""
    with change(job_dir) as d:
        _state(d, "making")
        _fresh_cut(d)
        if by in d["makers"]:
            raise FilmError(f"{by} made this film: somebody who didn't has to do the final check (another agent, with its own name: --as)", 403)
        if role not in ("watch", "compare") or not isinstance(answers, dict) or not answers:
            raise FilmError("answers: {shot or thing: {what, odd}}")
        known = {s["id"] for s in d["shots"]} if role == "watch" else set(compared(d))
        for k, a in answers.items():
            if k not in known:
                raise FilmError(f"there's no {k} to check", 404)
            if not isinstance(a, dict) or "odd" not in a:
                raise FilmError(f"{k}: “odd” is missing (what's odd, or an empty text when nothing is)")
            odd = _text(a["odd"], "odd", 0, 600)
            rec = {"what": _text(a.get("what"), f"{k}: what you saw, in your own words", 10, 600), "odd": odd, "small": _text(a.get("small"), "small", 0, 600), "by": by, "at": time.time(), "sig": _sig_of(d, role, k)}
            d["audits"].setdefault(role, {})[k] = rec
            if odd:
                shot = k if role == "watch" else None
                _note(d, shot, odd if shot else f"{k}: {odd}", by, "check")
        return left(d, role)


def submit(job_dir, unchecked, by):
    """Show the finished film to the person. unchecked: what nobody could check, honestly said."""
    with change(job_dir) as d:
        _state(d, "making")
        _fresh_cut(d)
        for role in ("watch", "compare"):
            if left(d, role):
                raise FilmError(f"the final check isn't done ({role}): {', '.join(left(d, role))}", 409)
        o = [n["id"] for n in d["notes"] if not n["done"]]
        if o:
            raise FilmError(f"open notes: {', '.join(o)}. Each is put right, or answered with a reason (ks film done)", 409)
        d["unchecked"] = _text(unchecked, "unchecked: say what wasn't checked (for example that nobody heard it with the sound)", 15, 1000)
        d["state"] = "film?"
        return d


# ---------- what's next ----------
def todo(d):
    """The next steps for whoever makes the film, in order; empty while a person or the machine has to do something first."""
    if d["state"] == "wanted":
        return ["write the story as shots" + (" again; the person's notes say what was wrong" if d["answers"] else "") + " (ks film rules, ks film story SONG FILE)"]
    if d["state"] != "making":
        return []
    out = [f"note {n['id']}" + (f" on shot {n['shot']}" if n["shot"] else "") + f": {n['text']}" for n in d["notes"] if not n["done"]]
    busy = {t["of"] for t in d["tasks"] if t["state"] in ("queued", "running")}
    unseen = lambda items, of: [i for i, x in items.items() if x["shot"] == of and x["file"] and not x["check"]]
    for kind, t in needs_ref(d):
        of = _of(kind, t)
        if not t.get("picture") and of not in busy:
            u = unseen(d["pictures"], of)
            out.append(f"{of}: look at {', '.join(u)} and check them" if u else f"{of}: draw its reference picture")
    if any(not t.get("picture") for _, t in needs_ref(d)):
        return out
    for s in d["shots"]:
        if s.get("again") or s["id"] in busy or s["take"]:
            continue
        what, items = ("take", d["takes"]) if s["picture"] else ("picture", d["pictures"])
        u = [i for i in unseen(items, s["id"]) if what == "picture" or items[i].get("picture") == s["picture"]]
        rounds = len(s["rounds"][what])
        out.append(f"shot {s['id']}: " + (f"look at {', '.join(u)} and check them" if u else f"{rounds} rounds of {what}s failed: change the shot" if rounds >= TRIES
                                         else "draw its picture" if what == "picture" else "make its takes"))
    if any(not s.get("again") and not s["take"] for s in d["shots"]):
        return out
    p = problems(d)
    if p:
        return out + p
    if not d["cut"] or d["cut"]["sig"] != cut_signature(d):
        return out + ([] if "film" in busy else ["cut the film"])
    for role, who in (("watch", "somebody who made nothing of it watches the film"), ("compare", "somebody else compares what appears twice")):
        if left(d, role):
            out.append(f"{who}: {len(left(d, role))} left (ks film audit SONG {role} --as NAME)")
    return out or ["show it to the person (ks film submit)"]


def waits(d):
    """What a film waits for, in words for the page."""
    run = [t for t in d["tasks"] if t["state"] in ("queued", "running")]
    if d.get("stuck") and not run and d["state"] in ("wanted", "making"):
        return "stuck", "The AI got stuck: " + d["stuck"]["why"]
    if d["state"] == "story?":
        return "you", "Read the story and say yes, or what should be different"
    if d["state"] == "film?":
        return "you", "Watch the film and say yes, or what's wrong"
    if d["state"] == "approved":
        return None, "Done"
    if run:
        made = sum(len(t["made"]) or 1 for t in run)
        return "machine", next((t["text"] for t in run if t.get("text")), None) or f"{made} picture{'s' if made != 1 else ''} or takes to make"
    return "agent", (todo(d) or ["nothing"])[0]


def public(d):
    """The state for the page and for ks."""
    who, text = waits(d)
    real = [s for s in d["shots"] if not s.get("again")]
    return dict(d, waits={"for": who, "text": text}, todo=todo(d), progress={"shots": len(real), "pictures": sum(bool(s["picture"]) for s in real), "takes": sum(bool(s["take"]) for s in real)},
                tasks=[t for t in d["tasks"] if t["state"] in ("queued", "running")] + [t for t in d["tasks"] if t["state"] == "failed"][-5:])


# ---------- the machine's side ----------
def recover(job_dir):
    """After a restart: what was running begins again."""
    with _LOCK:
        d = load(job_dir, must=False)
        if d and any(t["state"] == "running" for t in d["tasks"]):
            for t in d["tasks"]:
                if t["state"] == "running":
                    t["state"] = "queued"
            _save(job_dir, d)


def _first(d, graphics, name):
    if not d or graphics and name and d.get("gpu", "auto") not in ("auto", name):
        return None
    return next((t for t in d["tasks"] if t["state"] == "queued" and (t["kind"] != "cut") == graphics), None)


def wants(job_dir, graphics=True, name=None):
    return _first(load(job_dir, must=False), graphics, name) is not None


def claim(job_dir, graphics=True, name=None):
    """The next task of a film, marked as running, for the card called `name`; a cut needs no graphics card. None: nothing to do."""
    with _LOCK:
        d = load(job_dir, must=False)
        t = _first(d, graphics, name)
        if t:
            t.update(state="running", started=time.time(), on=name)
            _save(job_dir, d)
        return t and dict(t)


def _set(job_dir, tid, **kw):
    with change(job_dir) as d:
        t = next((t for t in d["tasks"] if t["id"] == tid), None)
        if t:
            t.update(kw)


def put_back(job_dir, tid):
    _set(job_dir, tid, state="queued", text=None)


def cancel(job_dir):
    """Take back everything that's queued or running (a running one stops at its next look)."""
    with change(job_dir) as d:
        for t in d["tasks"]:
            if t["state"] in ("queued", "running"):
                t.update(state="cancelled", text=None)
                for i in t["made"]:
                    if not (d["pictures"].get(i) or d["takes"].get(i))["file"]:
                        d["pictures"].pop(i, None), d["takes"].pop(i, None)
                t["made"] = [i for i in t["made"] if i in d["pictures"] or i in d["takes"]]
                if not t["made"]:       # (a round nobody got anything from doesn't count)
                    for s in d["shots"]:
                        for r in s["rounds"].values():
                            if t["id"] in r:
                                r.remove(t["id"])


def stopped(job_dir, tid):
    d = load(job_dir, must=False)
    t = next((t for t in (d or {}).get("tasks", []) if t["id"] == tid), None)
    return t is None or t["state"] != "running"


def work(job_dir, t, engine, stop=None):
    """Do a claimed task. engine: comfy.Comfy (not needed for a cut). stop() -> True: somebody else needs the machine; what's
    done is kept and the rest waits. Raises nothing: the task says how it went."""
    halt = lambda: stopped(job_dir, t["id"])            # taken back: at once; for others (stop): what's begun is finished first
    try:
        if t["kind"] == "cut":
            _work_cut(job_dir, t, halt)
        else:
            for n, i in enumerate(t["made"]):
                d = load(job_dir)
                items = d["pictures"] if t["kind"] == "draw" else d["takes"]
                if i not in items or items[i]["file"]:
                    continue
                if halt() or stop and stop():
                    raise comfy.Stopped("stopped")
                _set(job_dir, t["id"], text=f"{'drawing' if t['kind'] == 'draw' else 'moving'} {t['of'] if ':' in t['of'] else 'shot ' + t['of']}, {n + 1} of {len(t['made'])}")
                rel = f"pictures/{i}.png" if t["kind"] == "draw" else f"takes/{i}.mp4"
                tmp = folder(job_dir, rel + ".part")
                refs = [folder(job_dir, d["pictures"][p]["file"]) for p in t["refs"]]
                if t["kind"] == "move":
                    engine.animate(refs[0], t["prompt"], tmp, items[i]["seed"], stop=halt)
                elif refs:
                    engine.edit(t["prompt"], refs, tmp, items[i]["seed"], stop=halt)
                else:
                    engine.draw(t["prompt"], tmp, items[i]["seed"], stop=halt)
                more = {"drawings": filmcut.count(tmp)} if t["kind"] == "move" else {}
                os.replace(tmp, folder(job_dir, rel))
                with change(job_dir) as d:
                    x = d["pictures"].get(i) or d["takes"].get(i)
                    if x:
                        x.update(file=rel, **more)
        with change(job_dir) as d:
            q = next((q for q in d["tasks"] if q["id"] == t["id"]), None)
            if q and q["state"] == "running":
                q.update(state="done", text=None, done=time.time())
    except comfy.Stopped:
        if not stopped(job_dir, t["id"]):
            put_back(job_dir, t["id"])
    except FilmError:
        pass                                    # (removed meanwhile)
    except Exception as e:
        try:
            with change(job_dir) as d:
                q = next((q for q in d["tasks"] if q["id"] == t["id"]), None)
                if q and q["state"] == "running":
                    q.update(state="failed", text=None, error=str(e)[:400] or e.__class__.__name__)
                    for i in q["made"]:
                        x = d["pictures"].get(i) or d["takes"].get(i)
                        if x and not x["file"]:
                            d["pictures"].pop(i, None), d["takes"].pop(i, None)
                    q["made"] = [i for i in q["made"] if i in d["pictures"] or i in d["takes"]]
                    if not q["made"]:            # (the machine failed, not the shot)
                        for s in d["shots"]:
                            for r in s["rounds"].values():
                                if q["id"] in r:
                                    r.remove(q["id"])
        except FilmError:
            pass


def _work_cut(job_dir, t, halt):
    d = load(job_dir)
    sig = cut_signature(d)
    out = folder(job_dir, "cut.new.mp4")
    length = filmcut.cut(d["shots"], d["song"]["length"], lambda s: folder(job_dir, d["takes"][source(d, s)["take"]]["file"]), folder(job_dir, "cutting"), out,
                         mirrored=bool(d["song"].get("rtl")), progress=lambda x: _set(job_dir, t["id"], text=x), stop=halt)
    heard = out + ".sound.mp4"          # with the song's own sound, to watch it as it will be
    filmcut.ff(["-i", out, "-i", videoswap.official_file(job_dir), "-map", "0:v:0", "-map", "1:a:0", "-c", "copy", "-t", f"{length:.3f}", "-movflags", "+faststart", heard], "adding the song")
    os.replace(heard, out)
    with open(out, "rb") as f:
        sha = hashlib.file_digest(f, "sha256").hexdigest()[:16]
    with change(job_dir) as d:
        os.replace(out, folder(job_dir, "cut.mp4"))
        d["cut"] = {"sig": sig, "sha": sha, "length": round(length, 3), "at": time.time(), "n": (d["cut"] or {}).get("n", 0) + 1}
