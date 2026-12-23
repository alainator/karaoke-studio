"""Where a song's chorus is, where nobody sings, and where a short version ends: worked out from the words' timing
(<base>.words.json), by rule. Pure standard library; the same file in Encore and in the Studio (a test keeps them equal).

    marks(words, dur=None) -> {"v": 1,
        "chorus": [from, to] or None          the first time the chorus is sung, seconds of the video
        "times":  [[from, to], ...]           every time it is sung (at least two), in order
        "breaks": [[from, to], ...]           nobody sings for BREAK seconds or more, between two sung lines
        "short_end": t or None}               a short version is over here (the music fades out over the last FADE seconds)

The chorus is the block of 2 to 10 lines one after the other that comes back word for word (NEAR: nearly), 10 to 45 s
long. Of all there are, the one with the most singing in it that comes back most often wins. Only lines somebody sings in
front count: backing vocals are left out, unless a song has nothing else.
short_end: FADE seconds after the end of the chorus' second time, and only if that saves SAVE seconds and leaves LEAST.
"""
import difflib, re, unicodedata

LINES = (2, 10)            # lines a chorus may have
SECONDS = (10.0, 45.0)     # ... and seconds
NEAR = 0.86                # a line that comes back with a word or two changed is the same line
WHOLE = 0.8                # ... and a whole chorus whose lines are cut another way
BREAK = 20.0               # nobody sings for this long: a break worth jumping over
FADE = 4.0                 # a short version fades out over this many seconds
SAVE, LEAST = 40.0, 75.0   # a short version saves at least this much and is at least this long
HOLE = 12.0                # two lines this far apart don't belong to one chorus


def fold(s):
    """A line as it's compared: no case, no accents, no signs; letters of every script stay."""
    s = unicodedata.normalize("NFKD", unicodedata.normalize("NFKC", str(s or "")).casefold())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return " ".join(re.sub(r"[\W_]+", " ", unicodedata.normalize("NFKC", s)).split())


def sung_lines(words):
    """[(start, end, text)] of the lines sung in front, in order."""
    out = []
    for l in (words or {}).get("lines") or []:
        try:
            ws = [w for w in l.get("words") or [] if len(w) >= 3]
            a, b = (float(ws[0][0]), float(ws[-1][1])) if ws else (float(l["start"]), float(l["end"]))
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        t = fold(" ".join(str(w[2]) for w in ws))
        if b > a and t:
            out.append((a, b, t, bool(l.get("backing"))))
    front = [x[:3] for x in out if not x[3]] or [x[:3] for x in out]
    return sorted(front)


def _classes(lines):
    """A number per line: the same for lines that are (nearly) the same text."""
    seen, out, near = {}, [], {}
    for _, _, t in lines:
        if t not in seen:
            k = next((k for o, k in near.items() if abs(len(o) - len(t)) <= 0.3 * max(len(o), len(t)) and min(len(o), len(t)) >= 8
                      and difflib.SequenceMatcher(None, o, t, autojunk=False).ratio() >= NEAR), None)
            seen[t] = k if k is not None else len(near)
            near.setdefault(t, seen[t])
        out.append(seen[t])
    return out


def _times(cls, lines, i, n):
    """Where the block of n lines from i on is sung: the first line's index each time, not overlapping."""
    want, out, k = cls[i:i + n], [], 0
    while k + n <= len(cls):
        if cls[k:k + n] == want and all(lines[j + 1][0] - lines[j][1] < HOLE for j in range(k, k + n - 1)):
            out.append(k)
            k += n
        else:
            k += 1
    return out


def chorus(lines):
    """(times: [first line index], n lines) or None."""
    cls, best, done = _classes(lines), None, set()
    for n in range(LINES[1], LINES[0] - 1, -1):
        for i in range(0, len(cls) - n + 1):
            key = tuple(cls[i:i + n])
            if key in done:
                continue
            done.add(key)
            at = _times(cls, lines, i, n)
            if len(at) < 2:
                continue
            secs = [lines[k + n - 1][1] - lines[k][0] for k in at]
            if not SECONDS[0] <= secs[0] <= SECONDS[1] or len(set(key)) == 1 and n > 4:
                continue
            letters = sum(len(lines[k][2]) for k in range(at[0], at[0] + n))
            score = letters * (1 + 0.35 * min(3, len(at) - 2)) * (1.0 if len(set(key)) > 1 else 0.6)
            if best is None or score > best[0]:
                best = (score, at, n)
    return best and (best[1], best[2])


def _again(lines, at, n):
    """The same chorus where its lines are cut another way or changed a little: windows of about as many lines whose whole
    text is nearly the chorus'. [(first line, lines)], every time it's sung, in order."""
    text = " ".join(lines[k][2] for k in range(at[0], at[0] + n))
    long = lines[at[0] + n - 1][1] - lines[at[0]][0]
    got = [(k, n) for k in at]
    free = lambda i, m: all(i + m <= k or i >= k + q for k, q in got)   # noqa: E731
    cand = []
    for m in range(max(1, n - 2), n + 3):
        for i in range(0, len(lines) - m + 1):
            if not free(i, m) or any(lines[j + 1][0] - lines[j][1] >= HOLE for j in range(i, i + m - 1)):
                continue
            secs, t = lines[i + m - 1][1] - lines[i][0], " ".join(x[2] for x in lines[i:i + m])
            if not 0.7 * long <= secs <= 1.4 * long or not 0.75 <= len(t) / max(1, len(text)) <= 1.33:
                continue
            q = difflib.SequenceMatcher(None, text, t, autojunk=False)
            if q.quick_ratio() >= WHOLE and q.ratio() >= WHOLE:
                cand.append((q.ratio(), i, m))
    for _, i, m in sorted(cand, reverse=True):
        if free(i, m):
            got.append((i, m))
    return sorted(got)


def marks(words, dur=None):
    lines = sung_lines(words)
    dur = dur or (words or {}).get("duration") or (lines[-1][1] if lines else 0)
    out = {"v": 1, "chorus": None, "times": [], "breaks": [], "short_end": None}
    end = None
    for a, b, _ in lines:
        if end is not None and a - end >= BREAK:
            out["breaks"].append([round(end, 2), round(a, 2)])
        end = b if end is None else max(end, b)
    c = chorus(lines) if len(lines) >= 4 else None
    if c:
        out["times"] = [[round(lines[k][0], 2), round(max(x[1] for x in lines[k:k + n]), 2)] for k, n in _again(lines, *c)]
        out["chorus"] = list(out["times"][0])
        stop = out["times"][1][1]
        nxt = next((a for a, _, _ in lines if a > stop - 0.05), None)
        e = stop + FADE if nxt is None or nxt >= stop + FADE else max(stop + 1.5, nxt)
        if dur and dur - e >= SAVE and e >= LEAST:
            out["short_end"] = round(e, 2)
    return out
