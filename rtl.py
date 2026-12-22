"""Lines with words written from right to left: Arabic, Persian, Urdu, Hebrew, also mixed with Latin words and numbers.

libass (as VSFilter) lays out every tagged run of a line on its own, one after the other from left to right. With a
karaoke tag before each word, as assgen.py writes other lines, the first word of such a line stood at the left and the
line read backwards. So these lines are written without a tag between their words: the renderer then orders the words,
joins their letters and puts commas and brackets on the right side by itself, as Unicode says (UAX #9), and the words
can't overlap or drift apart, whatever font it ends up with. What's lit is cut out of the line (\\clip): the line is
drawn twice, once as the words still to come and once as what has been sung, and the edge between the two moves from
right to left (from left to right through Latin words and numbers inside the line).

For that edge we need to know where each word stands: levels() finds the order the renderer uses, and the words are
measured as it draws them (fonts.FontInfo.shaped).
"""
import re
import unicodedata

RTL_RE = re.compile("[\u0590-\u05ff\u0600-\u06ff\u0750-\u077f\u08a0-\u08ff\ufb1d-\ufdff\ufe70-\ufeff]")
NBSP, ZWJ = "\u00a0", "\u200d"
RLE, PDF = "\u202b", "\u202c"
END = NBSP * 5
# direction marks typed into the lyrics: each line's direction is ours to say
_MARKS = re.compile("[\u200e\u200f\u061c\u202a-\u202e\u2066-\u2069]")
FAR = 1e5


def has_rtl(text):
    return bool(text) and bool(RTL_RE.search(text))


def joined_forms(text):
    """The joined shapes of a text's Arabic letters as characters of their own (U+FB50-FEFF): what a renderer that shapes
    without HarfBuzz (ffmpeg's subtitles= filter) asks the font for."""
    have, out = set(text), ["\ufeff"] if "\u0644" in text else []   # (FEFF: what is left where l and a became one)
    for c in map(chr, [*range(0xfb50, 0xfe00), *range(0xfe70, 0xff00)]):
        d = unicodedata.normalize("NFKC", c)
        if d != c and (len(d) == 1 or len(d) == 2 and d[0] == "\u0644") and set(d) <= have:
            out.append(c)
    return "".join(out)


def plain(text):
    return _MARKS.sub("", text)


def mostly_rtl(texts):
    """Is the song written from right to left (more than half of its letters)?"""
    letters = [c for t in texts for c in t or "" if c.isalpha()]
    return 2 * sum(bool(RTL_RE.match(c)) for c in letters) > len(letters)


def base_rtl(text, song_rtl=False):
    """Does this line run from right to left? In an Arabic or Hebrew song every line with such words does; in another
    song (a French one with some Arabic lines) its first letter says."""
    if song_rtl:
        return has_rtl(text)
    kinds = (unicodedata.bidirectional(c) for c in text)
    return next((k != "L" for k in kinds if k in ("L", "R", "AL")), False)


def wrap(text, rtl):
    """The line for the .ass, told which way it runs. The no-break spaces at its ends (END, 1.3 em) keep it where it's put:
    libass aligns a line by its outermost letters, and takes one whose dots are a glyph of their own (as in most Arabic
    fonts) to be where its dots are, up to 1.1 em off (measured in Noto Sans Arabic: a dad)."""
    return END + (RLE + text + PDF if rtl else text) + END


def levels(text, rtl):
    """The direction level of each character: even = left to right, odd = right to left (UAX #9 without explicit
    embeddings and with brackets as plain punctuation, as libass does it)."""
    base, edge = (1, "R") if rtl else (0, "L")
    t = [unicodedata.bidirectional(c) or "L" for c in text]
    if "BN" in t:  # (a zero-width non-joiner: as if it weren't there; it goes with the letter before it)
        keep = [i for i, x in enumerate(t) if x != "BN"]
        got, out = dict(zip(keep, levels("".join(text[i] for i in keep), rtl))), []
        for i in range(len(text)):
            out.append(got.get(i, out[-1] if out else base))
        return out
    n = len(t)
    for i in range(n):                                             # W1: a mark goes with its letter
        if t[i] == "NSM":
            t[i] = t[i - 1] if i else edge
    strong = edge
    for i in range(n):                                             # W2: digits after an Arabic letter
        if t[i] in ("L", "R", "AL"):
            strong = t[i]
        elif t[i] == "EN" and strong == "AL":
            t[i] = "AN"
    t = ["R" if x == "AL" else x for x in t]                       # W3
    for i in range(1, n - 1):                                      # W4: 1.5 and 3-0 are one number
        if t[i - 1] == t[i + 1] and (t[i - 1] == "EN" and t[i] in ("ES", "CS") or t[i - 1] == "AN" and t[i] == "CS"):
            t[i] = t[i - 1]
    i = 0
    while i < n:                                                   # W5: 100% and $5
        j = i
        while j < n and t[j] == "ET":
            j += 1
        if j > i and ((i and t[i - 1] == "EN") or (j < n and t[j] == "EN")):
            t[i:j] = ["EN"] * (j - i)
        i = j + 1
    strong = edge
    for i in range(n):                                             # W7: digits after a Latin letter
        if t[i] in ("L", "R"):
            strong = t[i]
        elif t[i] == "EN" and strong == "L":
            t[i] = "L"
    side = {"EN": "R", "AN": "R", "L": "L", "R": "R"}
    i = 0
    while i < n:                                                   # N1, N2 (with W6): punctuation and spaces
        j = i
        while j < n and t[j] not in side:
            j += 1
        if j > i:
            a, b = side[t[i - 1]] if i else edge, side[t[j]] if j < n else edge
            t[i:j] = [a if a == b else edge] * (j - i)
        i = j + 1
    out = [{"R": 1, "L": 0 if base == 0 else 2}.get(x, 2) for x in t]     # I1, I2
    while n and text[n - 1].isspace():                             # L1: spaces at the end of the line
        n -= 1
        out[n] = base
    return out


def visual_order(lv):
    """The order things with these levels stand in, from the left (UAX #9 L2): a list of their numbers."""
    order = list(range(len(lv)))
    for cut in range(max(lv, default=0), 0, -1):
        i = 0
        while i < len(order):
            j = i
            while j < len(order) and lv[order[j]] >= cut:
                j += 1
            order[i:j] = order[i:j][::-1]
            i = j + 1
    return order


class Placed:
    """Where the words of one line stand. texts: its pieces in the order they're sung, spaces included; measure(text,
    rtl) -> the width of a run of text. x goes from 0 (the line's left end) to width."""

    def __init__(self, texts, rtl, measure):
        self.rtl, self.text, self.measure = rtl, "".join(texts), measure
        self.pieces, pos = [], 0
        for t in texts:
            self.pieces.append(pos)
            pos += len(t)
        # tokens: characters next to each other in one direction, the spaces apart: [start, end, level, space, width, x]
        self.tokens = []
        for i, (c, lv) in enumerate(zip(self.text, levels(self.text, rtl))):
            if self.tokens and self.tokens[-1][2:4] == [lv, c.isspace()]:
                self.tokens[-1][1] = i + 1
            else:
                self.tokens.append([i, i + 1, lv, c.isspace(), 0.0, 0.0])
        x = 0.0
        for k in visual_order([k[2] for k in self.tokens]):
            tok = self.tokens[k]
            tok[4], tok[5] = measure(self.text[tok[0]:tok[1]], bool(tok[2] % 2)), x
            x += tok[4]
        self.width = x

    def _within(self, tok, i):
        """How far into a token the character i begins, in the direction it's read (letters stay joined at the cut)."""
        a, b, lv, _, w, _ = tok
        if not a < i < b:
            return 0.0 if i <= a else w
        r = bool(lv % 2)
        j = ZWJ if r else ""
        head, tail = self.measure(self.text[a:i] + j, r), self.measure(j + self.text[i:b], r)
        return w * head / (head + tail) if head + tail > 0 else 0.0

    def _window(self, k):
        """The part of the line that's token k's: up to the middle of the spaces around it, or to the line's end and
        beyond (its outline, a letter's tail)."""
        x0, x1 = self.tokens[k][5], self.tokens[k][5] + self.tokens[k][4]
        others = [(t[5], t[5] + t[4]) for m, t in enumerate(self.tokens) if m != k and not t[3]]
        return (max([(b + x0) / 2 for a, b in others if b <= x0 + 1e-6], default=-FAR),
                min([(a + x1) / 2 for a, b in others if a >= x1 - 1e-6], default=FAR))

    def light(self, words):
        """The stretches of the line that light up in one direction and one colour, in the order they're sung. words: per
        piece (its colour, [(start, end, first character, end character, at once)]): the parts it's lit in, the
        characters counted from the piece's own. Returns [{"rtl", "fill", "left", "right", "path"}]: the stretch, and
        [(time, x)], where the edge of the light is; two entries with the same time are a jump."""
        out, last = [], None
        for pos, (fill, parts) in zip(self.pieces, words):
            for t0, t1, c0, c1, at_once in parts:
                spans = []
                for k, tok in enumerate(self.tokens):
                    i, j = max(pos + c0, tok[0]), min(pos + c1, tok[1])
                    if not tok[3] and i < j:
                        u, v = self._within(tok, i), self._within(tok, j)
                        r = tok[2] % 2 == 1
                        spans.append((k, r, tok[5] + (tok[4] - u if r else u), tok[5] + (tok[4] - v if r else v)))
                total, t = sum(abs(v - u) for _, _, u, v in spans) or 1.0, t0
                for k, r, u, v in spans:
                    dt = (t1 - t0) * abs(v - u) / total
                    lo, hi = self._window(k)
                    run = out[-1] if out else None
                    # the same stretch goes on: same direction and colour, and only a space (if anything) in between
                    if run and run["rtl"] == r and run["fill"] == fill and all(
                            self.tokens[m][3] and self.tokens[m][2] % 2 == r for m in range(last + 1, k)):
                        run["left"], run["right"] = min(run["left"], lo), max(run["right"], hi)
                        run["path"][-1] = (run["path"][-1][0], u)  # (over the space with the word before it)
                    else:
                        run = {"rtl": r, "fill": fill, "left": lo, "right": hi, "path": [(t, u)]}
                        out.append(run)
                    if t > run["path"][-1][0]:                     # a pause: the edge waits here
                        run["path"].append((t, u))
                    run["path"].append((t, v) if at_once else (t + dt, v))
                    t, last = t + dt, k
        return out


def events(texts, words, rtl, measure, x, y, an, tags, show, hide, unsung, size=(1920, 1080)):
    """One line of an .ass, lit as it's sung: [(start, end, text)]. texts and words: see Placed and light(), the times
    in seconds; x, y, an: where the line goes (\\an 1, 2 or 3; y is the bottom of its font's box); tags: its font and size;
    unsung: the colour of words to come; show, hide: when it's on screen; size: the script's resolution."""
    p = Placed(texts, rtl, measure)
    left = x - {1: 0.0, 2: 0.5, 3: 1.0}[an] * p.width
    at = f"\\q2\\an2\\pos({left + p.width / 2:.1f},{y:.1f})"   # (by its middle; q2: the renderer never breaks it in two)
    text = wrap(p.text, rtl)
    px = lambda v: round(min(max(left + v, 0), size[0]))
    out = []
    for run in p.light(words):
        r, a, b = run["rtl"], px(run["left"]), px(run["right"])
        path = [(max(t, show), px(v)) for t, v in run["path"]]
        path.append((path[-1][0], a if r else b))   # and on over the last letter's outline
        # what has been sung (from where the stretch begins to the edge) on top of nothing: what's still to come (from the
        # edge on) is cut away under it
        for sung, start, end in ((False, show, min(path[-1][0], hide)), (True, path[0][0], hide)):
            start = round(start, 2)                 # (as the .ass has it)
            cut = lambda v: "\\clip(%d,0,%d,%d)" % ((v, b, size[1]) if sung == r else (a, v, size[1]))
            t0, v0 = path[0] if sung else (show, b if r else a)
            tags_ = [cut(v0)]
            for t, v in path[1:] if sung else [(path[0][0], v0)] + path:
                if v != v0:
                    m = max(0, round((t0 - start) * 1000))
                    tags_.append(f"\\t({m},{max(m + 1, round((t - start) * 1000))},{cut(v)})")
                t0, v0 = t, v
            out.append((start, end, f"{{{at}{tags}\\1c{run['fill'] if sung else unsung}{''.join(tags_)}}}{text}"))
    return [e for e in out if e[1] - e[0] >= 0.01]
