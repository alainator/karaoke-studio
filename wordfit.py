"""Word fit: put the words of a moved line back on the singing.

A line that is moved, stretched or copied keeps its words in their old proportions, so they light up at the wrong moment
even when the line itself starts and ends in the right place. Here the aligner that timed the song (torchaudio MMS_FA)
hears the line's words again where the line is now, and each word goes where it is sung.

How sure is it? The line is heard in three windows (WINDOWS seconds more on each side), with a "star" at both ends that
takes whatever isn't these words. A word counts when at least two windows put it within AGREE seconds of each other; the
score is the mean probability of its letters there. Measured 2026-12-21 on 78 timings a person had judged by ear: in 28 of
the 32 they called right, every word lay within 0.26 s of where this finds it; all 14 they called wrong had a word 0.34 s
or more off (OFF_WORD, OFF_LINE). Its weak spot is a held vowel: the letters land somewhere on the note, often at its end.
So a slow line (SLOW seconds a word) needs a higher score, a word is only moved much later when its own score is good, a
long first word keeps its start, and a long note between two words is the word before's ("la-----"), except a very long one
after a word nobody can hold when the next one can: the "I" of "And I-------- will". Checked on 10,445 lines of 332 songs
whose words are where it hears them: none of them is changed.

What is left alone: words somebody timed one by one (the line is marked "timed" then: mark_timed), backing lines, lines of
one word, and lines this isn't sure about. No model is needed here: the app asks the aligner process (wordscore.py), after
the edit is saved, and gives a line its new words only while it's still exactly the line that was saved.
"""
import re

WINDOWS = (0.15, 0.4, 0.8)
AGREE = 0.12
MIN_SCORE, MIN_SHARE = 0.10, 0.6      # below these it isn't sure about the line
FAR, FAR_SCORE = 0.8, 0.2             # a word moved this far needs this score of its own
MOVED = 0.15                          # a line that moved less than this keeps its words
SHIFT_MAX = 0.6                       # how far an agent's line may move as a whole
OFF_WORD, OFF_LINE = 0.30, 0.20       # a word / the whole line this far from the singing: a person hears it
SLOW, SLOW_SCORE = 1.5, 0.3           # seconds a word from which a line is mostly held notes, and the score it needs then
HOLD = 0.6                            # a gap between two words this long and full of voice is a held note
HOLD_NEXT, HOLD_SCORE = 2.0, 0.45     # it can be the next word's when it's this long and that word was heard no surer than this
EDGE = 0.15                           # a word heard this close to the line's start or end is inside it


def text_of(line):
    return " ".join(w[2] for w in line.get("words") or [])


def cant_be_held(word, lang=None):
    """Does the word end in a sound nobody holds (d, t, k, v, s...)? English and French write a silent e after it."""
    t = re.sub(r"[^a-zà-ÿ]", "", word.lower())
    if lang in ("en", "fr") and re.search(r"[aeiouyà-ÿ][bcdfgjkpqstvxz]+e$", t):
        t = t[:-1]
    return bool(re.search(r"[bcdfgjkpqtvxzs]$|[cst]h$", t)) and not t.endswith("ng")


def starts_held(word):
    """Can the word begin with a long note: a vowel, or l, m, n, r, w, y? ("till" can't: its note comes after the t.)"""
    t = re.sub(r"[^a-zà-ÿ]", "", word.lower())
    return bool(re.match(r"[aeiouyà-ÿlmnrw]", t)) and not re.match(r"wh?at|wh?en|w[ei]th|kn", t)


def same(a, b):
    """The same words at the same times (to the millisecond)?"""
    return len(a) == len(b) and all(x[2] == y[2] and abs(x[0] - y[0]) < 0.002 and abs(x[1] - y[1]) < 0.002 for x, y in zip(a, b))


def spread(texts, start, end):
    """New words with no timing of their own, as the editor and ks lay them out: by their length."""
    w = [max(2, len(t)) for t in texts]
    span, tot, t, out = max(0.4, end - start), sum(w), start, []
    for x, k in zip(texts, w):
        d = span * k / tot
        out.append([t, t + d * 0.92, x])
        t += d
    return out


def laid_out(words):
    """Are they as spread() puts them: nobody and nothing has timed them yet?"""
    if len(words) < 2:
        return False
    w, a = [max(2, len(x[2])) for x in words], words[0][0]     # (spread leaves 8% of the last word free at the end)
    s = spread([x[2] for x in words], a, a + (words[-1][1] - a) / (1 - 0.08 * w[-1] / sum(w)))
    return all(abs(x[0] - y[0]) <= 0.06 for x, y in zip(s, words))


def same_proportions(a, b):
    """Do b's words sit in their line as a's do in theirs (the line was moved or stretched as a whole)?"""
    if len(a) != len(b) or len(a) < 2:
        return False
    sa, sb = a[0][0], b[0][0]
    la, lb = max(0.05, a[-1][1] - sa), max(0.05, b[-1][1] - sb)
    tol = max(0.05, 0.02 * lb)

    def fits(k):
        # every start and end but the last end (a held last note may be pulled longer in the same edit)
        return all(abs((x[0] - sa) * k - (y[0] - sb)) <= tol for x, y in zip(a, b)) and \
            all(abs((x[1] - sa) * k - (y[1] - sb)) <= tol for x, y in zip(a[:-1], b))
    return fits(1.0) or fits(lb / la)


def pieces_moved(o, n):
    """Were pieces of a word (a held syllable's) timed by hand: not where they'd be if they had followed their word?"""
    import syllables
    for w, p, q in zip(n["words"], o.get("syl") or [], n.get("syl") or []):
        if p and q and [x[2] for x in p] == [x[2] for x in q]:
            to = syllables.fit(w, p) or q
            if any(abs(x[i] - y[i]) > 0.03 for x, y in zip(to, q) for i in (0, 1)):
                return True
    return False


def pairs(old, new):
    """[(old index or None, new index)]: each new line with the old one it was (same words: first the untouched ones, then
    the ones that were moved or stretched as a whole, the nearest first, then in order), None for a new one. A repeated
    line that was moved isn't mistaken for its twin that was deleted: the twin's words sit differently."""
    import difflib
    same = lambda o, n: len(o["words"]) == len(n["words"]) and all(
        abs(x[0] - y[0]) <= 0.02 and abs(x[1] - y[1]) <= 0.02 and x[2] == y[2] for x, y in zip(o["words"], n["words"]))
    left, out = [i for i, l in enumerate(old) if l.get("words")], {}
    for j, n in enumerate(new):
        i = next((i for i in left if same(old[i], n)), None)
        if i is not None:
            out[j] = i
            left.remove(i)
    for j in [j for j in range(len(new)) if j not in out]:
        c = [i for i in left if text_of(old[i]) == text_of(new[j]) and same_proportions(old[i]["words"], new[j]["words"])]
        if c:
            out[j] = min(c, key=lambda i: abs(old[i]["words"][0][0] - new[j]["words"][0][0]))
            left.remove(out[j])
    rest = [j for j in range(len(new)) if j not in out]
    sm = difflib.SequenceMatcher(None, [text_of(old[i]) for i in left], [text_of(new[j]) for j in rest], autojunk=False)
    got = [(left[i], rest[j]) for tag, i1, i2, j1, j2 in sm.get_opcodes() if tag == "equal" for i, j in zip(range(i1, i2), range(j1, j2))]
    for i, j in got:
        out[j] = i
    used = {i for i, _ in got}
    left = [i for i in left if i not in used]
    for j in rest:
        if j not in out:
            c = [i for i in left if text_of(old[i]) == text_of(new[j])]
            if c:
                out[j] = min(c, key=lambda i: abs(old[i]["words"][0][0] - new[j]["words"][0][0]))
                left.remove(out[j])
    return [(out.get(j), j) for j in range(len(new))]


def moved_too(n, left):
    """A reworded, split or joined line: were the words it shares with the line it was moved or stretched as a whole as
    well? left: the old lines nothing was paired with."""
    import difflib
    key = lambda w: re.sub(r"[\W_]+", "", w[2].casefold())
    for o in left:
        sm = difflib.SequenceMatcher(None, [key(w) for w in o["words"]], [key(w) for w in n["words"]], autojunk=False)
        both = [(o["words"][a + k], n["words"][b + k]) for a, b, size in sm.get_matching_blocks() for k in range(size)]
        if len(both) >= max(1, 0.5 * len(n["words"])):
            x, y = zip(*both)
            return max(abs(p[0] - q[0]) for p, q in both) >= MOVED and (len(both) < 2 or same_proportions(x, y))
    return False


def to_fit(old, new):
    """The new lines (indexes) whose words nobody has placed yet: moved or stretched as a whole, copied, or typed in."""
    out, pr = [], pairs(old, new)
    left = [o for i, o in enumerate(old) if o.get("words") and i not in {i for i, _ in pr}]
    for i, j in pr:
        n = new[j]
        w = n["words"]
        if n.get("backing") or n.get("timed") or len(w) < 2:
            continue
        if i is not None:
            o = old[i]["words"]
            if max(abs(o[0][0] - w[0][0]), abs(o[-1][1] - w[-1][1])) >= MOVED and same_proportions(o, w):
                # only its end was pulled or pushed (a held last note) and the words before it stayed: nothing to do
                if not all(abs(x[0] - y[0]) <= 0.02 for x, y in zip(o, w)):
                    out.append(j)
        elif laid_out(w) or any(text_of(l) == text_of(n) and same_proportions(l["words"], w) for l in old if l.get("words")) \
                or moved_too(n, left):
            out.append(j)
    return out


def mark_timed(old, new):
    """Mark the new lines whose words somebody timed one by one: same words as before, but no longer in the line's old
    proportions. A line keeps its mark until its words are fitted or typed anew. "timed" True or False from the client
    wins (ks word; Fit words)."""
    for i, j in pairs(old, new):
        n = new[j]
        if i is None and laid_out(n["words"]):
            n["timed"] = False
        if isinstance(n.get("timed"), bool) or i is None:
            continue
        o, w = old[i]["words"], n["words"]
        n["timed"] = bool(old[i].get("timed")) or not (len(w) < 2 or same_proportions(o, w)) or pieces_moved(old[i], n)


def stale(fits, old, new, on=True):
    """A page that was open while a line's words were fitted still has the ones from before. fits: [(words before, after)],
    the song's last ones. A line sent with exactly those gets the fitted words the song has. Off (on=False: the person
    wants the words as they are on the page): it keeps its words, which isn't timing them one by one. A line the client
    says was timed by hand is just that, also when a word was put back where it was before the fit. new is changed in
    place. Returns the lines (indexes) that were moved on from there: they need a new fit."""
    again = set()
    for was, now in reversed(fits):
        if not any(same(o["words"], now) for o in old if o.get("words")):
            continue
        for j, n in enumerate(new):
            w = n["words"]
            if j in again or n.get("timed") is True or [x[2] for x in w] != [x[2] for x in was] or any(same(o["words"], w) for o in old if o.get("words")):
                continue
            if same(w, was) and on:
                n["words"] = [list(x) for x in now]
                if n.get("syl"):   # pieces of a word follow it (else mark_timed takes them for moved by hand)
                    import syllables
                    n["syl"] = [syllables.fit(x, p) if p else None for x, p in zip(n["words"], n["syl"])]
            elif same(w, was) or (same_proportions(was, w) and not same_proportions(now, w)):
                n["timed"] = False
                if on:
                    again.add(j)
    return again


def still_waiting(waiting, old, new):
    """The new lines (indexes) that were waiting for a word fit and were changed again before it came (nudged, a word
    respelled, the last note pulled): the running one won't know them any more. waiting: the words it listens to."""
    out = set()
    for o in old:
        w = o.get("words")
        if not w or not any(same(w, x) for x in waiting) or any(same(w, n["words"]) for n in new):
            continue
        c = [j for j, n in enumerate(new) if not n.get("timed") and not n.get("backing") and len(n["words"]) > 1
             and not any(same(n["words"], q["words"]) for q in old)
             and min(n["words"][-1][1], w[-1][1]) - max(n["words"][0][0], w[0][0]) >= 0.5 * (w[-1][1] - w[0][0])]
        if c:
            out.add(min(c, key=lambda j: abs(new[j]["words"][0][0] - w[0][0])))
    return out


def before_fit(fits, o, w):
    """The words of a line that was moved on as a whole (o -> w), in the spacing they had before their last fit (at a wrong
    place a fit squeezes them); None when they didn't come from one."""
    if not same_proportions(o, w):
        return None
    was = next((a for a, b in reversed(fits) if same(o, b)), None)
    if not was:
        return None
    a, b = w[0][0], w[-1][1]
    k = (b - a) / max(0.05, was[-1][1] - was[0][0])
    return [[round(a + (x - was[0][0]) * k, 3), round(a + (y - was[0][0]) * k, 3), t] for x, y, t in was]


def windows(words, end_at=None):
    """The stretches to hear a line in: [(from, to)] in seconds."""
    a, b = words[0][0], words[-1][1]
    return [(max(0.0, a - p), min(end_at, b + p) if end_at else b + p) for p in WINDOWS]


def consensus(heard):
    """heard: per window, per word [start, end, score] or None -> per word (start, end, score, windows that agree)."""
    heard = [h for h in heard if h]
    out = []
    for k in range(len(heard[0]) if heard else 0):
        v = [h[k] for h in heard if h[k]]
        if not v:
            out.append(None)
            continue
        s = sorted(x[0] for x in v)
        mid = s[len(s) // 2] if len(s) % 2 else (s[len(s) // 2 - 1] + s[len(s) // 2]) / 2
        g = [x for x in v if abs(x[0] - mid) <= AGREE]
        out.append(tuple(sum(x[i] for x in g) / len(g) for i in range(3)) + (len(g),) if g else None)
    return out


def _median(v):
    v = sorted(v)
    return v[len(v) // 2] if len(v) % 2 else (v[len(v) // 2 - 1] + v[len(v) // 2]) / 2


def report(words, spots):
    """How far the line's words are from the singing: {"sure", "score", "shift" (the line as a whole, + = sung later),
    "most" (the worst word after the first), "off" (a person would hear it)}."""
    ok = [k for k, s in enumerate(spots) if s and s[3] >= 2]
    if not ok:
        return {"sure": False, "score": 0.0, "shift": None, "most": None, "off": False}
    score = sum(spots[k][2] for k in ok) / len(ok)
    d = {k: spots[k][0] - words[k][0] for k in ok}
    shift, most = _median(d.values()), max((abs(d[k]) for k in ok if k), default=0.0)
    sure = score >= MIN_SCORE and len(ok) >= MIN_SHARE * len(words)
    return {"sure": sure, "score": round(score, 2), "shift": round(shift, 2), "most": round(most, 2),
            "off": sure and (abs(shift) >= OFF_LINE or most >= OFF_WORD)}


def fit(words, spots, free=False, loud=None, lang=None):
    """The line's words on the singing, or None (not sure, or they are there already). The line keeps its start and end;
    free (an agent placed it, nobody listened): it may also move as a whole, up to SHIFT_MAX, when the aligner is sure.
    loud(a, b) -> the share of a stretch with voice in it (for held notes); None: unknown."""
    n = len(words)
    r = report(words, spots)
    if n < 2 or len(spots) != n or not r["sure"] or (words[-1][1] - words[0][0]) / n > SLOW and r["score"] < SLOW_SCORE:
        return None
    a, b = words[0][0], words[-1][1]
    at = [s[0] if s and s[3] >= 2 else None for s in spots]
    until = [s[1] if s and s[3] >= 2 else None for s in spots]
    for k in range(n):    # much later (it may only be the end of a held note): only with a good score of its own
        if at[k] is not None and at[k] - words[k][0] >= FAR and spots[k][2] < FAR_SCORE:
            at[k] = until[k] = None
    if all(x is None or abs(x - w[0]) < 0.08 for x, w in zip(at, words)) and not (free and abs(r["shift"]) >= OFF_LINE):
        return None       # every word it's sure about is where it's sung (what follows is for words that aren't)
    if free and at[0] is not None and abs(r["shift"]) >= OFF_LINE and abs(at[0] - a) <= SHIFT_MAX and r["score"] >= 0.15 \
            and (at[0] - a) * r["shift"] > 0:
        a = at[0]
        b = max(b, (until[-1] or b)) if at[-1] is None or at[-1] < b - 0.1 else max(b, until[-1])
    at[0] = a
    if loud:              # a note held between two words: the next word's when only that one can be held, else the one before's
        for k in range(1, n):
            if at[k] is None or until[k - 1] is None or at[k] - until[k - 1] < HOLD or loud(until[k - 1], at[k]) < 0.8:
                continue
            if at[k] - until[k - 1] >= HOLD_NEXT and spots[k][2] < HOLD_SCORE and cant_be_held(words[k - 1][2], lang) and starts_held(words[k][2]):
                at[k] = until[k - 1] + 0.02
            else:
                until[k - 1] = at[k] - 0.01
    for k in range(1, n):   # heard at the very edge of the line ("I" is a moment long): inside it, in order; further out: not it
        if at[k] is not None:
            lo, hi = a + 0.05 * k, b - 0.05 * (n - k)
            at[k] = at[k] if lo <= at[k] <= hi else lo if lo - EDGE - 0.05 * k <= at[k] < lo else hi if hi < at[k] <= hi + EDGE + 0.05 * (n - k) else None
    k = 1
    while k < n:          # words it isn't sure about: where they were if that still fits, else spread between the others
        if at[k] is None:
            j = k
            while j < n and at[j] is None:
                j += 1
            lo, hi = at[k - 1], at[j] if j < n else b
            for i in range(k, j):
                now, until[i] = words[i][0], None
                at[i] = now if at[i - 1] + 0.06 < now < hi - 0.06 * (j - i) else lo + (hi - lo) * (i - k + 1) / (j - k + 1)
            k = j
        k += 1
    if any(y - x < 0.03 for x, y in zip(at, at[1:])) or at[-1] > b - 0.03:
        return None
    if a == words[0][0] and all(abs(x - w[0]) < 0.08 for x, w in zip(at, words)):
        return None
    out = []
    for k in range(n):
        if k == n - 1:
            e = b
        else:
            e = until[k] if until[k] and until[k] > at[k] else at[k] + (words[k][1] - words[k][0])
            e = max(e, at[k] + 0.04)
            e = at[k + 1] - 0.01 if at[k + 1] - e < 0.25 else e     # (a real pause between two words stays one)
        out.append([round(at[k], 3), round(max(e, at[k] + 0.03), 3), words[k][2]])
    return out
