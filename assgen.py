"""Karaoke .ass from word timings, and the words.json format (shared by the pipeline, the timing slider and
the lyric editor).

words.json, version 2: {"version": 2, "lines": [{"words": [[start, end, "word"], ...], "orig": "原文", "singer": 2}, ...]}
  times in seconds on the video's clock *before* the job's timing offset; "orig" is optional (the original
  Japanese, Korean, Chinese… line: shown above the romaji, under it, or instead of it, depending on the display mode;
  Chinese lines are shown in traditional or simplified characters, see hanzi.py, without changing words.json); "singer" is optional: 1, 2 or 3 (both), each sung in its own colour; "heard"
  (optional) is Whisper's transcription of what is sung on a Japanese line, for the AI romaji check; "syl" (optional)
  is a list parallel to "words": null, or the pieces a word is sung in, [[start, end, "tra"], [start, end, "ge"],
  [start, end, "dies"]], shown joined and each lit at its own time (syllables.py).
  Version 1 (older jobs) was just the list of word lists.
"""
import itertools, json, math, os, re, unicodedata

import rtl as RTL
import syllables as SYL
from romanize import SCRIPT_RE

STYLE_FORMAT = ("Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
                "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
                "MarginL, MarginR, MarginV, Encoding")
# fill colour per singer (ASS &HBBGGRR): 1 = gold (the default), 2 = sky blue, 3 = both = green
SINGER_FILL = {1: "&H00D7FF&", 2: "&HFFB43C&", 3: "&H78E678&"}
# named members ("cast", up to 8, e.g. from Genius section headers): one colour each; lines sung together keep gold
MEMBER_RGB = ["#3cb4ff", "#ff6b6b", "#78e678", "#b98cff", "#ff9a3c", "#ff7ac8", "#3cdcc8", "#c8f050"]
MEMBER_FILL = ["&H%s%s%s&" % (c[5:7], c[3:5], c[1:3]) for c in (x.upper() for x in MEMBER_RGB)]
TOGETHER_FILL = "&H00D7FF&"
LEGEND_STYLE = "Style: Legend,Arial,40,&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,3,1,8,60,60,36,1"


DEFAULT_FILL = "&H00D7FF&"  # the styles' sung colour (gold), for words with no singer set


def who_of(x):
    """A per-word singer override: {"singer": 1-3} or {"members": [indices]}, or None (the line's own singer)."""
    if not isinstance(x, dict):
        return None
    m = [i for i in (x.get("members") or []) if isinstance(i, int) and 0 <= i < 8]
    if m:
        return {"members": sorted(set(m))}
    return {"singer": x["singer"]} if x.get("singer") in (1, 2, 3) else None


def word_fills(line):
    """The sung colour of each word: a word's own singer (lines shared by two singers: "A whole new world" begun by
    one and finished by the other) or else the line's."""
    base = fill_of(line)
    ww = line.get("wwho") or []
    return [(fill_of(ww[j]) or DEFAULT_FILL) if j < len(ww) and ww[j] else base for j in range(len(line["words"]))]


def fill_of(line):
    m = [i for i in (line.get("members") or []) if isinstance(i, int) and 0 <= i < 8]
    if len(m) == 1:
        return MEMBER_FILL[m[0]]
    if len(m) > 1:
        return TOGETHER_FILL
    return SINGER_FILL.get(line.get("singer"))


def header(styles):
    return f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
{STYLE_FORMAT}
{styles}

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def normalize(data):
    """Accept words.json v1 (list of word lists) or v2; return a list of {"words": [...], "orig": str|None}."""
    lines = data["lines"] if isinstance(data, dict) else data
    out = []
    for l in lines:
        if isinstance(l, dict):
            sg = l.get("singer")
            mem = [i for i in (l.get("members") or []) if isinstance(i, int) and 0 <= i < 8]
            words = [list(w) for w in l.get("words", [])]
            ww = l.get("wwho")
            ww = [who_of(x) for x in ww] if isinstance(ww, list) and len(ww) == len(words) else None
            out.append({"words": words, "syl": SYL.fit_line(words, l.get("syl")), "orig": l.get("orig") or None,
                        "singer": sg if sg in (1, 2, 3) else None, "heard": l.get("heard") or None,
                        "members": sorted(set(mem)) or None, "wwho": ww if ww and any(ww) else None,
                        "weak": bool(l.get("weak")), "why": (l.get("why") or None) if l.get("weak") else None,
                        "ok": bool(l.get("ok")), "backing": bool(l.get("backing")),
                        "note": l["note"] if isinstance(l.get("note"), dict) and l["note"].get("text") else None,
                        **({"timed": True} if l.get("timed") else {})})  # (words timed one by one: the word fit leaves them)
        else:
            out.append({"words": [list(w) for w in l], "syl": None, "orig": None, "singer": None, "heard": None, "members": None, "wwho": None})
    return [l for l in out if l["words"]]


def load_lines(path):
    return normalize(json.load(open(path)))


def load_cast(path):
    """Member names (up to 8) stored with the lines, or []."""
    try:
        d = json.load(open(path))
    except Exception:
        return []
    return [str(x)[:40] for x in (d.get("cast") or [])][:8] if isinstance(d, dict) else []


_KEEP = object()


def save_lines(path, lines, cast=_KEEP):
    if cast is _KEEP:
        cast = load_cast(path) if os.path.exists(path) else []
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump({"version": 2, **({"cast": list(cast)[:8]} if cast else {}),
                   "lines": [{"words": l["words"], **({"syl": SYL.fit_line(l["words"], l.get("syl"))}
                                                         if SYL.fit_line(l["words"], l.get("syl")) else {}),
                              **({"orig": l["orig"]} if l.get("orig") else {}),
                              **({"singer": l["singer"]} if l.get("singer") in (1, 2, 3) else {}),
                              **({"members": l["members"]} if l.get("members") else {}),
                              **({"wwho": l["wwho"]} if l.get("wwho") and len(l["wwho"]) == len(l["words"]) else {}),
                              **({"weak": True} if l.get("weak") else {}),
                              **({"why": str(l["why"])[:160]} if l.get("weak") and l.get("why") else {}),
                              **({"ok": True} if l.get("ok") and not l.get("weak") else {}),
                              **({"backing": True} if l.get("backing") else {}),
                              **({"heard": l["heard"]} if l.get("heard") else {}),
                              # a note on the line: {"by", "kind", "text", "at"}, signed by the studio (agents.py)
                              **({"note": l["note"]} if isinstance(l.get("note"), dict) and l["note"].get("text") else {}),
                              **({"timed": True} if l.get("timed") else {})}
                             for l in lines]}, f, ensure_ascii=False)
    os.replace(tmp, path)


def ts(t):
    t = max(0.0, t)
    cs = int(round(t * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def clean(text):
    # braces and backslashes are ASS override syntax
    return text.replace("{", "(").replace("}", ")").replace("\\", "/")


def scaled(styles, k):
    """Shrink font sizes, outlines and vertical margins by k (for videos narrower than 16:9)."""
    if k >= 0.999:
        return styles
    out = []
    for line in styles.splitlines():
        f = line.split(",")
        f[2] = str(round(int(f[2]) * k))                                   # Fontsize
        f[16], f[17] = (str(round(float(x) * k, 1)) for x in (f[16], f[17]))  # Outline, Shadow
        f[21] = str(round(int(f[21]) * k))                                 # MarginV
        out.append(",".join(f))
    return "\n".join(out)


KANA_RE = re.compile(r"[\u3040-\u30ff]")
_MARKS_RE = re.compile(r"[\u0300-\u036f]")
_FANCY_RE = re.compile("[\u2100-\u214f\U0001d400-\U0001d7ff]")
# Latin, Greek and Cyrillic letters beyond plain a-z: the lyric font (a CJK font) lacks many of them
ACCENTED_RE = re.compile(r"[\u00c0-\u052f\u1d00-\u1fff\u2c60-\u2c7f\ua640-\ua69f\ua720-\ua7ff]")


def tidy(text):
    """A text as it's drawn: a letter with a separate accent as the one letter fonts have, letters in a fancy style (script,
    bold, double-struck: signs for formulas, which the fonts don't have) as plain ones, no typed direction marks."""
    if _FANCY_RE.search(text):
        plain = lambda c: unicodedata.normalize("NFKC", c)
        text = _FANCY_RE.sub(lambda m: plain(m[0]) if len(plain(m[0])) == 1 and plain(m[0]).isascii() else m[0], text)
    return RTL.plain(unicodedata.normalize("NFC", text) if _MARKS_RE.search(text) else text)


LEAD = 2.0    # a line appears up to this long before its first word (when its row is free)
LINGER = 2.0  # and stays up to this long after its last word (when the row isn't needed yet)
# when lines are sung so close together (or at once) that the next one needs a row before the line in it is gone: the
# finished line goes this soon after its last word, and the new one shows at least this long before its first word. If
# there isn't time for both, the new line takes another row.
LINGER_MIN, LEAD_MIN = 0.1, 0.25
BACK_LEAD, BACK_LINGER = 0.8, 0.3   # a backing line shows this long before its first word and after its last

# ---- how the lyrics look (settings: config.py, KARAOKE_LYRICS_*) ----
# display modes for songs with an original-script line ("orig"): both = the original above the romanized line (the
# romanized line is the main one), original = only the original, romaji = only the romanized line, kana = Japanese
# written all in hiragana, both_original = the original as the main line with the romanized line small above it
# (like ruby / pinyin over the characters). Every place that lists modes takes them from here (the library files
# <base>.<mode>.ass, the catalog's lyrics.modes, publish and remove-from-library), except the web app's names
# (static/index.html DISPLAY_NAMES).
MODES = ("both", "original", "romaji", "kana", "both_original")
STYLE_DEFAULTS = {"sweep": True, "countdown": True, "stagger": True, "cards": True, "font": "heavy", "display": "both",
                  "hanzi": "traditional"}
COUNT_GAP = 4.0      # a line after a gap at least this long (and the first line) gets countdown dots
COUNT_STEP = 0.6     # one dot goes every this many seconds: four dots = the last 2.4 s
INTERLUDE = 8.0      # instrumental gaps longer than this show "♪ seconds left"
H, W_ = 1080, 1920
MX = 110             # left / right margin (the TV's title-safe area is ~5 %)
MB = 52              # bottom margin
ROW_GAP = 28         # between the two rows
SUB_GAP = 6          # between the original line and its romanized line
PITCH = 0.86         # how far apart stacked lines are, as a share of the font size (Noto's line box has room to spare)
MAX_ROWS = 6         # rows of main lines at most (more than two only while more lines are sung at once)
RTL_EM = 1.12        # Arabic and Hebrew letters are this much bigger (at the same size they look smaller than Latin ones)
# text sizes as pixels per em (the font size in the file is bigger: Noto's line box is 1.448 em)
EM = {"plain": 68, "romaji": 66, "both_main": 58, "both_orig": 58, "original": 70, "kana": 64, "latin_in_mode": 62,
      "bo_main": 64, "bo_sub": 42}


def style_settings():
    """The lyric style settings from config.py (environment / .env), or the defaults."""
    try:
        import config as C
        return {"sweep": C.LYRICS_SWEEP, "countdown": C.LYRICS_COUNTDOWN, "stagger": C.LYRICS_STAGGER,
                "cards": C.LYRICS_CARDS, "font": C.LYRICS_FONT, "display": C.LYRICS_DISPLAY,
                "hanzi": getattr(C, "LYRICS_HANZI", "traditional")}
    except Exception:
        return dict(STYLE_DEFAULTS)


def display_modes(lines):
    """The display modes this song can use: [] for songs with no original-script lines, kana only for Japanese."""
    lines = normalize(lines)
    if not any(l.get("orig") for l in lines):
        return []
    japanese = any(KANA_RE.search(l["orig"] or "") for l in lines)
    return [m for m in MODES if m != "kana" or japanese]


class _Fonts:
    """The fonts a subtitle uses: the main (heavy, embedded) font for everything, or the TV's own Arial and Droid
    Sans Fallback when it can't be had. A song with accented letters the heavy font lacks has all its Latin, Greek and
    Cyrillic lines in Noto Sans instead (a word with one letter in another font reads badly). Lines from right to left
    have their own font (rtl), and a title or a name with letters the main one lacks (other). lyrics: the texts the
    song's lines show, out of texts (everything there is to draw)."""

    def __init__(self, texts, lang, heavy, embed, lyrics=()):
        self.heavy, self.wide, self.embed, self.extra = [], None, embed, {}
        if heavy and embed:
            try:
                from fonts import lyric_fonts
                self.heavy = lyric_fonts(texts, lang)
            except Exception:
                self.heavy = []
        if self.heavy:
            m = self.heavy[0]
            self.main = self.cjk = m.family
            self.bold = 0 if m.family.lower().endswith(("black", "heavy", "extrabold")) else -1
            self.measure_main = self.measure_cjk = m
            self.others = self.heavy[1:]
            self.wide = self._wide("".join(lyrics))
            if self.wide:
                self.main, self.measure_main, self.others = self.wide.family, self.wide, self.heavy
                self._use(self.wide, "".join(texts))
        else:
            arial, droid = self._classic()
            self.main, self.cjk, self.bold = "Arial", "Droid Sans Fallback", -1
            self.measure_main, self.measure_cjk = arial, droid
            self.others = [x for x in (droid,) if x]
        if embed:   # (Thai, Hindi, Tamil...: measured in the font they're drawn in)
            from fonts import script_infos
            self.others = [*self.others, *script_infos(texts)]

    @staticmethod
    def _classic():
        try:
            from fonts import classic_fonts
            return classic_fonts()
        except Exception:
            return None, None

    def _wide(self, text):
        """Noto Sans, for a text with accented letters the main heavy font lacks; None when it needs none."""
        lacks = {c for c in text if ACCENTED_RE.match(c) and not self.heavy[0].has(c)} if self.heavy else None
        if not lacks:
            return None
        from fonts import wide_font
        f = wide_font()
        return f if f and any(f.has(c) for c in lacks) else None

    def _use(self, f, text):
        self.extra.setdefault(f.path, (f, set()))[1].update(text)
        return f

    def rtl(self, text):
        """The font of a line with Arabic or Hebrew letters: the heavy one for its script, or the TV's Arial (for the
        classic look, and when the heavy one can't be had); None when there's no font file to measure with either."""
        arial = self._classic()[0]
        if self.embed and (self.heavy or not (arial and all(arial.has(c) for c in text if RTL.has_rtl(c)))):
            from fonts import rtl_font
            f = rtl_font(text)
            if f:
                pairs = "".join(p for p in ("()", "[]", "<>", "\u00ab\u00bb", "\u2039\u203a") if p[0] in text or p[1] in text)
                return self._use(f, text + RTL.NBSP + pairs + RTL.joined_forms(text))   # (a bracket is drawn as the other one of its pair)
        return arial

    def other(self, text):
        """The font a title or a name needs instead of the main one, or None."""
        if RTL.has_rtl(text):
            return self.rtl(text)
        if self.wide:  # (a Chinese title in a song set in Noto Sans)
            return self.heavy[0] if _is_cjk_text(text) else None
        f = self._wide(text)
        return self._use(f, text) if f else None

    def cut(self, text, family):
        """The font for a word with Chinese, Japanese or Korean letters that its row's font (family) lacks: the cut of the
        lyric font that has them all (a Korean word in a Japanese song), or None. (Left alone, the renderer takes the
        TV's thin fallback font for them, not the other heavy font in the same file.)"""
        row = next((f for f in [*self.heavy, self.wide] if f and f.family == family), None)
        lacks = [c for c in text if _is_cjk_text(c) and not row.has(c)] if row else []
        return next((f.family for f in self.heavy if all(f.has(c) for c in lacks)), None) if lacks else None

    def heavy_chars(self, texts):
        """The characters the heavy font is embedded with: all there are, or what Noto Sans leaves to it."""
        if not self.wide:
            return "".join(texts)
        return "♪●0123456789 " + "".join(t if _is_cjk_text(t) else "".join(c for c in t if not self.wide.has(c)) for t in texts)

    def size(self, em, cjk=False, font=None):
        """ASS font size for this many pixels per em."""
        m = font or (self.measure_cjk if cjk else self.measure_main)
        return round(em * (m.height / m.upem if m else 1.15))

    def em(self, size, cjk=False):
        """Pixels per em at this ASS font size (not rounded: size() of it is the size again)."""
        m = self.measure_cjk if cjk else self.measure_main
        return size / (m.height / m.upem if m else 1.15)

    def descent(self, size, cjk=False, font=None):
        """How far below the letters' base line the font's box ends (libass puts a line by its box)."""
        m = font or (self.measure_cjk if cjk else self.measure_main)
        return size * (m.descent / m.height if m else 0.2)

    def width(self, text, size, cjk=False):
        m = self.measure_cjk if cjk else self.measure_main
        if m is None:
            return sum((1.0 if ord(c) > 0x2e80 else 0.55) for c in text) * size / 1.15
        return m.width(text, size, self.others)


def _is_cjk_text(t):
    return bool(re.search(r"[\u2e80-\u9fff\uac00-\ud7a3]", t or ""))


def _lines_of(pieces, widths, maxw):
    """Break a row of pieces into 1-3 lines that fit maxw, condensing a little before breaking.
    Returns (list of piece-index lists, scale_x percent)."""
    total = sum(widths)
    n = len(pieces)
    if total <= maxw or n == 1:
        return [list(range(n))], (100 if total <= maxw else max(60, int(maxw / total * 100)))
    if total * 0.82 <= maxw:
        return [list(range(n))], int(maxw / total * 100)
    best = None
    for parts in (2, 3):
        if n < parts:
            break
        # balanced split: the cut points that make the widest line narrowest (lines may only break between pieces)
        cum = [0.0]
        for w in widths:
            cum.append(cum[-1] + w)
        for cuts in itertools.combinations(range(1, n), parts - 1):
            b = (0,) + cuts + (n,)
            wid = max(cum[b[i + 1]] - cum[b[i]] for i in range(parts))
            if best is None or wid < best[0] - 1e-6 or (abs(wid - best[0]) < 1e-6 and parts < len(best[1]) - 1):
                best = (wid, b)
        if best and best[0] * 0.82 <= maxw:
            break
    wid, b = best
    return [list(range(b[i], b[i + 1])) for i in range(len(b) - 1)], (100 if wid <= maxw else max(60, int(maxw / wid * 100)))


def _script_runs(text, families, main, cut=None):
    """clean(text), with the letters of scripts the main font lacks (Thai, Devanagari…) set in their own embedded font
    and the rest back in the main font. cut: _Fonts.cut, for a word another cut of the lyric font has."""
    other = cut(text, main) if cut else None
    if other:
        return "{\\fn" + other + "}" + clean(text) + "{\\fn" + main + "}"
    if not families:
        return clean(text)
    out, cur = [], None
    for ch in text:
        fam = next((f for sc, f in families.items() if SCRIPT_RE[sc].match(ch)), None)
        # spaces and marks stay in the run they're in
        if fam != cur and not (fam is None and cur is not None and (ch.isspace() or not ch.isalnum())):
            out.append("{\\fn" + (fam or main) + "}")
            cur = fam
        out.append(clean(ch))
    if cur is not None:
        out.append("{\\fn" + main + "}")
    s = "".join(out)
    return s[len("{\\fn" + main + "}"):] if s.startswith("{\\fn" + main + "}") else s


def _row_text(pieces, groups, lead_cs, kt, base_fill, families=None, main=None, cut=None):
    """ASS text for one row: the lead-in wait, then each piece with its sweep time and colour, broken into lines.
    A piece may carry the parts of a word sung in syllables (syllables.ass_parts): those are written one after the
    other with no space, a held one with kf (it fills while it's held, even when the row uses k)."""
    out = [f"{{\\k{lead_cs}}}"]
    cur = base_fill
    for gi, grp in enumerate(groups):
        for pi in grp:
            text, cs, fill = pieces[pi][:3]
            parts = pieces[pi][3] if len(pieces[pi]) > 3 else None   # a word sung in pieces (syllables.ass_parts)
            last_in_line = pi == grp[-1]
            if last_in_line and gi + 1 < len(groups):
                text = text.rstrip()
                if parts:  # (the space is on its last piece with text)
                    q = max(k for k, x in enumerate(parts) if x[0])
                    parts = parts[:q] + [(parts[q][0].rstrip(),) + tuple(parts[q][1:])] + parts[q + 1:]
            if not text:  # a word with no piece of its own (the original line split unevenly): just wait
                out.append(f"{{\\k{cs}}}")
                continue
            col = ""
            if fill != cur:
                col = "\\1c" + (fill or DEFAULT_FILL)
                cur = fill
            if parts:  # its pieces joined, each lit at its own time; the colour goes on the first
                for q, (pt, pcs, kind) in enumerate(parts):
                    ptag = "k" if kind == "gap" else "kf" if kind == "held" else kt
                    out.append(f"{{{col if q == 0 else ''}\\{ptag}{pcs}}}{_script_runs(pt, families, main, cut) if pt else ''}")
                continue
            out.append(f"{{{col}\\{kt}{cs}}}{_script_runs(text, families, main, cut)}")
        if gi + 1 < len(groups):
            out.append("\\N")
    return "".join(out)


def after(a, b):
    """Is time a later than b, in the 1/100 s the .ass counts in (one more or less is only rounding)?"""
    return int(round(a * 100)) > int(round(b * 100)) + 1


def plan_rows(starts, ends, leads, twins=()):
    """When each main line shows and hides, and in which row: (shows, hides, rows). Row 0 is the upper one, 1 the lower
    one; 2 and up stand above them, used only while more lines are sung at once.

    Lines take turns in the two rows. One shows up to its lead before its first word, as soon as the line before it in
    its row is gone, and that one stays up to LINGER after its last word (at least 0.4 s) when the row isn't needed. When
    a line begins before that: the finished one goes LINGER_MIN after its last word, if the new one can still show
    LEAD_MIN before its first; else the new line takes the other row, and only when that's busy too a row above.
    twins: per line the number of an earlier one with the same words at the same moment (or None): where the later one
    would need another row it isn't shown (row None), the words are up already."""
    n, ends = len(starts), list(ends)
    shows, hides, rows = [0.0] * n, [0.0] * n, [0] * n
    held = {}               # row -> the last line put there
    swapped, over = 0, 0.0  # the turns are swapped since a line took the other row; when all lines so far have ended
    linger = lambda r: LINGER if r < 2 else 0.4   # (back to two rows soon)
    for i in range(n):
        want = starts[i] - leads[i]
        if swapped and over + LINGER + 0.05 <= want:
            swapped = 0     # the screen is empty: the usual turns again
        over = max(over, ends[i])
        row = own = (i + swapped) % 2
        close = own in held and after(ends[held[own]] + 0.45 + LEAD_MIN, starts[i])
        twin = twins[i] if twins else None
        if close and twin is not None and rows[twin] is not None:
            rows[i], ends[twin] = None, max(ends[twin], ends[i])
            swapped ^= 1    # (the next line takes this one's turn)
            continue
        if close:
            free = [r for r in (own, 1 - own, *range(2, MAX_ROWS))
                    if r not in held or ends[held[r]] + LINGER_MIN + LEAD_MIN <= starts[i] + 1e-6]
            row = free[0] if free else min(held, key=lambda r: ends[held[r]])
            swapped ^= row == 1 - own
        show, p = want, held.get(row)
        if p is not None:
            # stay up after the last word for as long as the row is free: timing that is a little early, or a held last
            # note, still leaves the words there to sing
            hides[p] = max(ends[p] + 0.4, min(ends[p] + linger(row), want - 0.05))
            show = max(show, hides[p] + 0.05)     # the row must be free
            if close and show > starts[i] - LEAD_MIN:
                hides[p] = show = min(ends[p] + LINGER_MIN, starts[i])
                show = max(show, want)
        if i >= 1:
            # don't appear before the previous line starts (one that begins with it shows with it)
            show = max(show, starts[i - 1] - 0.2 if starts[i] - starts[i - 1] > 0.5 else shows[i - 1])
        shows[i], rows[i], held[row] = max(0.0, min(show, starts[i])), row, i
    for r, p in held.items():
        hides[p] = ends[p] + linger(r)
    return shows, hides, rows


def make_ass(lines, offset=0.0, show_orig=True, video_size=None, cast=None, embed_fonts=True, title=None, artist=None,
             mode=None, style=None, lang=None, backing_faint=False, hanzi=None):
    """lines: words.json content (v1 or v2). offset shifts everything (+ = later).
    backing_faint: the music keeps the backing vocals ("Keep backing vocals"): their row is drawn see-through, so
    singers can tell the music sings it (they may join in, or leave it).
    video_size (w, h): on videos narrower than 16:9 the text is scaled down so lines don't wrap as much.
    title/artist: shown during a long intro. mode: both | original | romaji | kana | both_original (songs with
    original-script lines; default both, or romaji when show_orig is False). style: overrides of the settings (see
    STYLE_DEFAULTS). lang: the song's language. hanzi: Chinese songs' characters as shown, traditional | simplified |
    lyrics (hanzi.py; default: the setting); only the shown rows change, the words and their timing don't."""
    lines = normalize(lines)
    st = dict(STYLE_DEFAULTS); st.update(style_settings()); st.update(style or {})
    modes = display_modes(lines)
    mode = mode or ("both" if show_orig else "romaji")
    if not modes:
        mode = "plain"
    elif mode not in modes:
        mode = "both" if mode != "romaji" else "romaji"
    japanese = "kana" in modes
    has_orig = lambda i: bool(lines[i]["orig"]) and mode not in ("plain", "romaji")   # (this mode shows its original line)
    k = ax = 1.0
    if video_size and video_size[0] and video_size[1]:
        k = max(0.7, min(1.0, (video_size[0] / video_size[1]) / (16 / 9)) ** 0.5)
        # libass spreads the 1920 x-units over the video's width but keeps letters their shape: on a video narrower than
        # 16:9 every letter takes this many times more x-units (fewer on a wider one)
        ax = (16 / 9) / (video_size[0] / video_size[1])
    segs = [[(a + offset, b + offset, tidy(w)) for a, b, w in l["words"]] for l in lines]

    # what each line shows: the original line split per word (and its kana), for the modes that light it up
    from lyricmap import line_maps
    spans, kanas = [None] * len(lines), [None] * len(lines)
    for i, l in enumerate(lines):
        if l["orig"]:
            spans[i], _, kanas[i], _ = line_maps(l["orig"], tuple(w for _, _, w in l["words"]), japanese)
    # Chinese lines in the characters the song shows: split where the line as written splits (same length, one
    # character per syllable), so each character still lights up with its own pinyin / jyutping
    shown, script, title_shown = [l["orig"] for l in lines], None, title
    if lang in ("zh", "yue"):
        try:
            import hanzi as HZ
            choice = hanzi if hanzi in HZ.CHOICES else (st.get("hanzi") if st.get("hanzi") in HZ.CHOICES else HZ.studio_choice())
            shown, script = HZ.show_lines(shown, lang, choice)
            title_shown = HZ.show_text(title, lang, choice)
        except Exception:
            shown, script, title_shown = [l["orig"] for l in lines], None, title
        for i, l in enumerate(lines):
            if spans[i] and shown[i] != l["orig"] and len(shown[i]) == len(l["orig"]):
                pos, cut = 0, []
                for piece in spans[i]:
                    cut.append(shown[i][pos:pos + len(piece)])
                    pos += len(piece)
                spans[i] = cut
    title, artist, cast = tidy(title_shown or ""), tidy(artist or ""), [tidy(n) for n in cast or []]
    spans = [x and [tidy(p) for p in x] for x in spans]

    # fonts: the heavy lyric font (subset of every character any mode of this song shows), plus Noto fonts for
    # scripts it lacks (Devanagari, Thai…)
    all_text = [tidy(o or "") for o in shown] + [w for ws in segs for _, _, w in ws] + \
               ["".join(x) for x in kanas if x] + [title, artist, "♪●0123456789 "] + cast
    # what the lines show in this mode: does the lyric font have all of its letters?
    drawn = [w for i, ws in enumerate(segs) for _, _, w in ws if mode in ("both", "both_original") or not has_orig(i)] + \
            ["".join(kanas[i] if mode == "kana" and kanas[i] else spans[i]) for i in range(len(lines)) if has_orig(i)]
    font_lang = lang
    if lang in ("zh", "yue"):
        try:
            import hanzi as HZ
            font_lang = HZ.font_lang(lang, script)
        except Exception:
            pass
    F = _Fonts(all_text, font_lang, st.get("font", "heavy") != "classic", embed_fonts, drawn)
    script_fonts, families = "", {}
    if embed_fonts:
        try:
            from fonts import embed_for
            script_fonts, families = embed_for(all_text)
        except Exception:
            pass

    # sizes per row kind
    if mode == "plain":
        em_main, em_top, em_solo = EM["plain"], None, EM["plain"]
    elif mode == "romaji":
        em_main, em_top, em_solo = EM["romaji"], None, EM["romaji"]
    elif mode == "both":
        em_main, em_top, em_solo = EM["both_main"], EM["both_orig"], EM["both_main"]
    elif mode == "both_original":  # em_top: the small romanized row above the original
        em_main, em_top, em_solo = EM["bo_main"], EM["bo_sub"], EM["latin_in_mode"]
    else:  # original / kana: the line in that script; lines that have no original (English parts) as they are
        em_main, em_top, em_solo = EM[mode], None, EM["latin_in_mode"]
    sz = lambda em, cjk=False: max(10, round(F.size(em, cjk) * k))
    width = lambda text, size, cjk=False: F.width(text, size, cjk) * ax  # in x-units
    maxw = W_ - 2 * MX
    sweep = "kf" if st.get("sweep", True) else "k"
    stagger = bool(st.get("stagger", True))

    def row_pieces(i, kind, words, fills):
        """[(text, centiseconds, fill[, parts])] per word for one row of line i: kind words | orig | kana. A word
        sung in syllables (words row only) has its parts too (syllables.ass_parts); the other rows stay per word,
        and the parts add up to the word's time, so the rows stay in step."""
        out = []
        syl = lines[i].get("syl") if kind == "words" else None
        for j, (a, b, w) in enumerate(words):
            nxt = words[j + 1][0] if j + 1 < len(words) else b
            cs = max(1, round((nxt - a) * 100))
            t = w + (" " if j + 1 < len(words) else "") if kind == "words" else (spans[i][j] if kind == "orig" else kanas[i][j])
            if syl and syl[j]:
                parts = [list(x) for x in SYL.ass_parts((a, b, w), [(x + offset, y + offset, tidy(pt)) for x, y, pt in syl[j]], nxt)]
                if t.endswith(" "):
                    q = max(k for k, x in enumerate(parts) if x[0])
                    parts[q][0] += " "
                out.append([t, cs, fills[j], [tuple(x) for x in parts]])
                continue
            out.append([t, cs, fills[j]])
        if kind != "words" and out:
            out[-1][0] = out[-1][0].rstrip()
        return out

    def rows_for(i):
        """The rows line i shows, top to bottom: [(kind, pieces, size, cjk, family override)]."""
        l, words = lines[i], segs[i]
        fills = word_fills(l)
        cjk_o = _is_cjk_text(l["orig"])
        # (letters of scripts the main font lacks get their font in _script_runs)
        fam = F.main if F.wide and not cjk_o else None
        if not has_orig(i):
            return [("words", row_pieces(i, "words", words, fills), sz(em_solo), False, None)]
        if mode == "both":
            return [("orig", row_pieces(i, "orig", words, fills), sz(em_top, cjk_o), cjk_o, fam),
                    ("words", row_pieces(i, "words", words, fills), sz(em_main), False, None)]
        if mode == "both_original":  # the mirror of both: the original is the main (lower, bigger) row
            return [("words", row_pieces(i, "words", words, fills), sz(em_top), False, None),
                    ("orig", row_pieces(i, "orig", words, fills), sz(em_main, cjk_o), cjk_o, fam)]
        if mode == "kana" and kanas[i]:
            return [("kana", row_pieces(i, "kana", words, fills), sz(em_main, True), True, None)]
        return [("orig", row_pieces(i, "orig", words, fills), sz(em_main, cjk_o), cjk_o, fam)]

    # is the song written from right to left: its words, its original lines?
    song_rtl = {"words": RTL.mostly_rtl(w for ws in segs for _, _, w in ws), "orig": RTL.mostly_rtl(shown)}

    def rtl_row(text, kind, size, cjk):
        """How a row with Arabic or Hebrew letters is drawn (rtl.py): which way it runs, its font and what measures it."""
        f, base = F.rtl(text), RTL.base_rtl(text, song_rtl.get(kind))
        grow = RTL_EM if base else 1   # (a Latin line with a few such words stays as big as the other lines)
        fs = F.size(F.em(size, cjk) * grow, font=f) if f else round(size * grow)
        return {"base": base, "font": f, "fs": fs, "grow": grow,
                "measure": lambda t, r=False: (f.shaped(t, fs, r) if f else F.width(t, fs, cjk)) * ax}

    def layout(rows):
        """Each row broken into lines that fit, with its width (of its first line) and height."""
        out = []
        for kind, pieces, size, cjk, fam in rows:
            text = "".join(p[0] for p in pieces)
            rtl = rtl_row(text, kind, size, cjk) if RTL.has_rtl(text) else None
            widths = [rtl["measure"](p[0], RTL.has_rtl(p[0])) if rtl else width(p[0], size, cjk) for p in pieces]
            groups, sx = _lines_of(pieces, widths, maxw)
            first_w = sum(widths[x] for x in groups[0]) * sx / 100
            if len(groups) > 1:  # a broken line's last piece loses its trailing space
                last = pieces[groups[0][-1]][0]
                tail = last[len(last.rstrip()):]
                first_w -= (rtl["measure"](tail) if rtl else width(tail, size, cjk)) * sx / 100
            out.append({"kind": kind, "pieces": pieces, "size": size, "cjk": cjk, "fam": fam, "groups": groups,
                        "sx": sx, "first_w": first_w, "h": size * PITCH * len(groups) * (rtl["grow"] if rtl else 1), "rtl": rtl})
        return out

    events = []

    def draw(r, style, an, x, y, show, hide, start, base_fill, extra=""):
        """The events of one row of a line, its words lighting up as they're sung. y: its bottom."""
        lead_cs = round((start - show) * 100)
        fx = "" if r["sx"] == 100 else "\\fscx%d" % r["sx"]
        rtl = r["rtl"]
        if not rtl:
            fc = "" if base_fill is None else "\\1c" + base_fill
            fn = "\\fn" + r["fam"] if r["fam"] else ""
            font = r["fam"] or (F.cjk if F.wide and r["kind"] != "words" else F.main)
            head = f"{{\\an{an}\\pos({x},{round(y)}){fx}\\fs{r['size']}{fc}{fn}{extra}}}"
            events.append((show, f"Dialogue: 0,{ts(show)},{ts(hide)},{style},,0,0,0,,{head}"
                                 f"{_row_text(r['pieces'], r['groups'], lead_cs, sweep, base_fill, families, font, F.cut)}"))
            return
        # a line with words from right to left: drawn whole, the light cut out of it (rtl.py)
        fs, f = rtl["fs"], rtl["font"]
        tags = f"{fx}\\fs{fs}" + (f"\\fn{f.family}" if f else "") + extra
        y += F.descent(fs, font=f) - F.descent(r["size"], r["cjk"])   # (on the same base line as any other row's letters)
        t = round(show, 2) + lead_cs / 100
        for g, grp in enumerate(r["groups"]):
            texts, words = [], []
            for pi in grp:
                text, cs, fill = r["pieces"][pi][:3]
                steps, c, u = [], 0, t
                for pt, pcs, kind in (r["pieces"][pi][3] if len(r["pieces"][pi]) > 3 else [(text, cs, "sweep")]):
                    if pt:
                        steps.append((u, u + pcs / 100, c, c + len(pt), sweep == "k" and kind != "held"))
                    c, u = c + len(pt), u + pcs / 100
                texts.append(clean(text.rstrip() if pi == grp[-1] else text))
                words.append((fill or DEFAULT_FILL, steps))
                t += cs / 100
            for a, b, text in RTL.events(texts, words, rtl["base"], lambda t_, d=False: rtl["measure"](t_, d) * r["sx"] / 100,
                                         x, y - (len(r["groups"]) - 1 - g) * r["size"] * rtl["grow"], an, tags, show, hide,
                                         "&HFFFFFF&", (W_, H)):
                events.append((a, f"Dialogue: 0,{ts(a)},{ts(b)},{style},,0,0,0,,{text}"))

    # ---- timing: when each line shows, and the countdown dots before lines that come after a gap ----
    lead_idx = [i for i in range(len(lines)) if not lines[i].get("backing")]
    lead_starts = [segs[i][0][0] for i in lead_idx]
    dots = {}      # lead number -> number of dots
    lead_of = []   # lead number -> how long before its first word it may appear
    run_end = None
    for n_, i in enumerate(lead_idx):
        start = segs[i][0][0]
        gap = start - (run_end if run_end is not None else 0.0)
        nd = 0
        if st.get("countdown", True) and (run_end is None or gap >= COUNT_GAP):
            room = start - (run_end + 0.6 if run_end is not None else 0.25)
            nd = max(0, min(4, int(room // COUNT_STEP)))
        dots[n_] = nd
        lead_of.append(max(LEAD, nd * COUNT_STEP + 0.6) if nd else LEAD)
        run_end = max(run_end or 0.0, segs[i][-1][1])

    def twin(i, j, end=1e9):
        """Are lines i and j the same words, sung at the same moment in the same colours (several voices, or a phrase the
        lyrics repeat in one breath)? Then one of them is enough. end: how far apart they may end."""
        a, b = segs[i], segs[j]
        sung = lambda ws: re.sub(r"\W+", "", "".join(w for _, _, w in ws)).lower()
        return abs(a[0][0] - b[0][0]) <= 0.25 and abs(a[-1][1] - b[-1][1]) <= end and sung(a) == sung(b) \
            and set(word_fills(lines[i])) == set(word_fills(lines[j]))
    twins = [next((n - m for m in (1, 2) if n >= m and twin(i, lead_idx[n - m], 1.0)), None) for n, i in enumerate(lead_idx)]
    shows, hide, rows = plan_rows(lead_starts, [segs[i][-1][1] for i in lead_idx], lead_of, twins)
    blocks = [layout(rows_for(i)) for i in lead_idx]

    # ---- placement: the upper row (at the left) and the lower one (at the right), each line a block of its rows ----
    def block_h(b):
        return sum(r["h"] for r in b) + SUB_GAP * k * (len(b) - 1)
    # the height of a one-line block in this mode (the upper row sits above it unless a taller lower line is up)
    grow = lambda kind: RTL_EM if song_rtl[kind] else 1
    if mode == "both":
        std = (sz(em_top, True) * grow("orig") + sz(em_main) * grow("words")) * PITCH + SUB_GAP * k
    elif mode == "both_original":
        std = (sz(em_top) * grow("words") + sz(em_main, True) * grow("orig")) * PITCH + SUB_GAP * k
    elif mode in ("original", "kana"):
        std = sz(em_main, True) * grow("orig") * PITCH
    else:
        std = sz(em_main) * grow("words") * PITCH
    bottom_b = H - MB * k
    together = lambda m, n: shows[m] < hide[n] and shows[n] < hide[m]
    bottoms = [bottom_b] * len(lead_idx)
    for row in sorted(set(rows) - {1, None}):
        for n_ in (n for n in range(len(rows)) if rows[n] == row):
            if row == 0:  # above the tallest lower-row line that is on screen with it
                hb = max([std] + [block_h(blocks[m]) for m in range(len(rows)) if rows[m] == 1 and together(m, n_)])
                bottoms[n_] = bottom_b - hb - ROW_GAP * k
            else:         # above everything in the rows below
                below = [bottoms[m] - block_h(blocks[m]) for m in range(len(rows)) if rows[m] in range(row) and together(m, n_)]
                bottoms[n_] = min([bottom_b - std - ROW_GAP * k - std] + below) - ROW_GAP * k
    tops = {}
    for n_, i in enumerate(lead_idx):
        b = blocks[n_]
        if rows[n_] is None or hide[n_] - shows[n_] < 0.01:  # (its words are up already; or a broken song, with no room at all)
            continue
        # the upper row at the left, the lower one at the right (further rows in turns), and the other way round for
        # lines read from the right
        mirrored = all(r["rtl"] and r["rtl"]["base"] for r in b)
        if stagger:
            an, x = (1, MX) if (rows[n_] == 0 or rows[n_] > 1 and rows[n_] % 2 == 1) != mirrored else (3, W_ - MX)
        else:
            an, x = 2, W_ // 2
        start, show = segs[i][0][0], shows[n_]
        base_fill = fill_of(lines[i])
        yy = bottoms[n_]
        for r in reversed(b):  # bottom row first, then upwards
            style = "Main" if r["kind"] == "words" else ("Orig" if r["kind"] == "orig" else "Kana")
            draw(r, style, an, x, yy, show, hide[n_], start, base_fill)
            yy -= r["h"] + SUB_GAP * k
        top = yy + SUB_GAP * k
        tops[n_] = (top, show, hide[n_])
        # countdown dots, just above where the line starts, one going every COUNT_STEP until its first word
        nd = min(dots[n_], int((start - show) // COUNT_STEP + 1e-6))
        if nd:
            tr = b[0]
            left = x if an == 1 else x - tr["first_w"] if an == 3 else x - tr["first_w"] / 2
            # where the line starts: its left end, or its right end for Arabic and Hebrew
            dan, dx = (3, left + tr["first_w"]) if tr["rtl"] and tr["rtl"]["base"] else (1, left)
            col = base_fill or DEFAULT_FILL
            for q in range(nd):
                t0 = start - (nd - q) * COUNT_STEP
                t1 = t0 + COUNT_STEP
                events.append((t0, f"Dialogue: 1,{ts(t0)},{ts(t1)},Dots,,0,0,0,,{{\\an{dan}\\pos({round(dx)},{round(top + 0.02 * sz(40))})"
                                   f"\\1c{col}}}{'●' * (nd - q)}"))

    # ---- backing vocals: their own row above the lyrics, shown shortly before they're sung ----
    def free_top(t0, t1):
        y = bottom_b - std - ROW_GAP * k - std
        for top, s0, s1 in tops.values():
            if s0 < t1 and t0 < s1:
                y = min(y, top)
        return y

    def backing_lines():
        """The backing lines to draw, by start: of twins only the one that lasts longest."""
        kept = []
        for i in sorted((i for i, l in enumerate(lines) if l.get("backing")), key=lambda i: segs[i][0][0]):
            n = next((n for n, j in enumerate(kept) if twin(i, j)), None)
            if n is None:
                kept.append(i)
            elif segs[i][-1][1] > segs[kept[n]][-1][1]:
                kept[n] = i
        return kept
    backs, back_gap = [], ROW_GAP * k * 0.5
    for i in backing_lines():
        words = segs[i]
        start, end = words[0][0], words[-1][1]
        show, h = max(0.0, start - BACK_LEAD), end + BACK_LINGER
        r = layout([("words", row_pieces(i, "words", words, word_fills(lines[i])), sz(round(em_solo * 0.8)), False, None)])[0]
        y, raised = free_top(show, h) - back_gap, False
        in_the_way = lambda: [q for q in backs if after(h, q["show"]) and after(q["hide"], show)
                              and y - r["h"] < q["y"] and q["y"] - q["h"] < y]
        while in_the_way():  # backing lines on screen at the same time never share a row either
            at_once = [q for q in in_the_way() if start - q["end"] < LINGER_MIN + LEAD_MIN - 1e-6]
            if at_once:      # sung together, or too close: above the other one
                y, raised = min(q["y"] - q["h"] for q in at_once) - back_gap, True
                if y - r["h"] < MB * k:    # (no room left up there: the older ones make way)
                    y = free_top(show, h) - back_gap
                    for q in in_the_way():
                        q["hide"] = min(q["hide"], show)
                continue
            for q in in_the_way():  # one after the other: the sung one goes sooner, this one shows later
                q["hide"] = min(q["hide"], q["end"] + min(BACK_LINGER, max(LINGER_MIN, start - BACK_LEAD - q["end"])))
                show = max(show, q["hide"])
            if not raised:
                y = free_top(show, h) - back_gap
        backs.append({"i": i, "row": r, "y": y, "h": r["h"], "show": show, "hide": h, "end": end})
    for q in backs:
        i, r = q["i"], q["row"]
        if q["hide"] - q["show"] >= 0.01:
            extra = ("\\i0" if r["rtl"] else "\\i1") + ("\\alpha&H80&" if backing_faint else "")   # (Arabic and Hebrew don't slant)
            draw(r, "Back", 2, W_ // 2, q["y"], q["show"], q["hide"], segs[i][0][0], fill_of(lines[i]), extra)

    # ---- title card in the intro, and "♪ seconds left" in long instrumental parts ----
    def own_font(txt):
        """The font of a title or a name the main font has no letters for, or None."""
        return F.other(txt) if F.heavy else None

    def name_text(txt, f):
        if RTL.has_rtl(txt) and RTL.base_rtl(txt):
            return RTL.RLE + clean(txt) + RTL.PDF
        return clean(txt) if f else _script_runs(txt, families, F.main, F.cut)

    if st.get("cards", True) and lead_idx:
        back_spans = [(segs[i][0][0] - BACK_LEAD, segs[i][-1][1] + BACK_LINGER) for i in range(len(lines)) if lines[i].get("backing")]
        busy = lambda t0, t1: any(a < t1 and t0 < b_ for a, b_ in back_spans)
        card_y = bottom_b - std * 0.55
        note_size = sz(46, bool(F.wide))

        def countdown(t0, t1, until):
            if t1 - t0 < 2.0 or busy(t0, t1):
                return
            t = t0
            while t < t1 - 0.05:
                left = math.ceil(until - t - 1e-6)
                nxt = min(t1, until - (left - 1))
                if nxt - t >= 0.05:
                    events.append((t, f"Dialogue: 1,{ts(t)},{ts(nxt)},Note,,0,0,0,,{{\\an2\\pos({W_ // 2},{round(card_y)})"
                                      f"\\fs{note_size}}}♪ {left}"))
                t = nxt
        first_show = shows[0]
        intro_end = 0.0
        if (title or artist) and first_show >= 4.5 and not busy(0.0, first_show):
            c0, c1 = 0.4, min(first_show - 0.5, 0.4 + 9.0)
            parts = []
            texts = [(txt, em, own_font(txt)) for txt, em in ((title, 80), (artist, 50)) if txt]
            for txt, em, f in texts:
                size = max(10, round(F.size(em, font=f) * k)) if f else sz(em)
                w = f.shaped(txt, size, RTL.has_rtl(txt)) * ax if f else width(txt, size, _is_cjk_text(txt))
                sx = 100 if w <= maxw else max(55, int(maxw / w * 100))
                fn = "\\fn" + (f.family if f else F.main) if any(x[2] for x in texts) else ""
                parts.append(f"{{{fn}\\fs{size}\\fscx{sx}}}{name_text(txt, f)}")
            events.append((c0, f"Dialogue: 2,{ts(c0)},{ts(c1)},Card,,0,0,0,,{{\\an5\\pos({W_ // 2},{round(H * 0.42)})\\fad(500,500)}}"
                               + "\\N".join(parts)))
            intro_end = c1
        if first_show - intro_end >= INTERLUDE * 0.5 + 1.0:
            countdown(intro_end + (0.3 if intro_end else 1.0), first_show - 0.3, lead_starts[0])
        run = None
        for n_ in range(1, len(lead_idx)):
            i_prev = lead_idx[n_ - 1]
            run = max(run or 0.0, segs[i_prev][-1][1])
            gap = lead_starts[n_] - run
            if gap > INTERLUDE:
                t0 = max(hide[m] for m in range(n_)) + 0.25
                countdown(t0, shows[n_] - 0.25, lead_starts[n_])

    # ---- styles ----
    def style(name, size, primary="&H0000D7FF", secondary="&H00FFFFFF", outline=None, shadow=2, italic=0, font=None):
        ol = outline if outline is not None else max(2.0, round(size * 0.068, 1))
        return (f"Style: {name},{font or F.main},{size},{primary},{secondary},&H00000000,&H80000000,{F.bold},{italic},0,0,"
                f"100,100,0,0,1,{round(ol * 1, 1)},{round(shadow * k, 1)},7,0,0,0,1")
    s_main = sz(em_main if mode not in ("original", "kana", "both_original") else em_solo)
    s_orig = sz(em_main if mode == "both_original" else (em_top or em_main), True)
    styles = [style("Main", s_main), style("Orig", s_orig, font=F.cjk),
              style("Kana", sz(em_main, True), font=F.cjk),
              style("Back", sz(round(em_solo * 0.8)), italic=-1),
              # (the dot and the note are the heavy font's: Noto Sans has neither)
              style("Dots", sz(40, bool(F.wide)), primary="&H0000D7FF", secondary="&H0000D7FF", font=F.wide and F.cjk),
              style("Note", sz(46, bool(F.wide)), primary="&H00FFFFFF", secondary="&H00FFFFFF", font=F.wide and F.cjk),
              style("Card", sz(80), primary="&H00FFFFFF", secondary="&H00FFFFFF")]
    if cast:  # who's who: each name in its colour, at the top for the first seconds of the song
        styles.append(scaled(LEGEND_STYLE.replace(",Arial,", f",{F.main},"), k))
        own = [own_font(n) for n in cast[:8]]
        fn = lambda f: "\\fn" + (f.family if f else F.main) if any(own) else ""
        names = "   ".join(f"{{\\1c{MEMBER_FILL[i]}{fn(own[i])}}}{name_text(n, own[i]) if own[i] else clean(n)}" for i, n in enumerate(cast[:8]))
        until = max(8.0, min(20.0, (segs[0][0][0] if segs else 8.0)))
        events.insert(0, (0.0, f"Dialogue: 1,{ts(0)},{ts(until)},Legend,,0,0,0,,{names}"))
    events.sort(key=lambda e: e[0])
    out = header("\n".join(styles)) + "\n".join(e for _, e in events) + "\n"
    font_lines = []
    if embed_fonts and (F.heavy or F.extra):
        try:
            from fonts import embed_fonts as embed_heavy
            font_lines = list(embed_heavy(F.heavy, F.heavy_chars(all_text), [(f, "".join(t)) for f, t in F.extra.values()]))
        except Exception:
            pass
    if script_fonts:
        font_lines += script_fonts.split("\n", 1)[1].rstrip("\n").split("\n")
    if font_lines:  # libass reads embedded fonts from a [Fonts] section placed before [Events]
        out = out.replace("\n[Events]", "\n[Fonts]\n" + "\n".join(font_lines) + "\n\n[Events]", 1)
    return out


# ---- the song's subtitle files ----
def video_size_of(job):
    r = (job or {}).get("result") or {}
    if r.get("width"):
        return (r["width"], r["height"])
    m = re.match(r"[^,]*,(\d+),(\d+)", r.get("video") or "")
    return (int(m.group(1)), int(m.group(2))) if m else None


def job_display(job, lines=None, modes=None):
    """The display mode a song's lyrics.ass uses: the song's own choice, else the studio's default."""
    modes = display_modes(lines) if modes is None else modes
    want = (job or {}).get("lyrics_display") or style_settings().get("display") or "both"
    return want if want in modes else ("both" if modes else None)


def variant_name(mode):
    return f"lyrics.{mode}.ass"


def song_hanzi(job):
    """How a Chinese song shows its characters: its own choice, else the Studio's (hanzi.py)."""
    try:
        import hanzi as HZ
        return HZ.song_choice(job)
    except Exception:
        return None


def write_lyrics(job_dir, job=None, lines=None, cast=None, offset=None, style=None, dry=False, report=None):
    """Write the song's lyrics.ass (in its display mode) and one lyrics.<mode>.ass per display mode the song has
    (for players that let the singer pick). Returns True if lyrics.ass changed. dry: only tell, write nothing.
    report: a list that gets the name of every file that changed (or would: dry), the mode files too."""
    if job is None:
        job = json.load(open(os.path.join(job_dir, "job.json")))
    wp = os.path.join(job_dir, "words.json")
    if lines is None:
        lines = load_lines(wp)
    if cast is None:
        cast = load_cast(wp) if os.path.exists(wp) else []
    lines = normalize(lines)
    off = job.get("offset", 0.0) if offset is None else offset
    kw = dict(offset=off or 0.0, video_size=video_size_of(job), cast=cast or None, title=job.get("title"),
              artist=job.get("artist"), style=style, lang=((job.get("result") or {}).get("lang") or job.get("lang")),
              backing_faint=bool((job.get("result") or {}).get("backing")), hanzi=song_hanzi(job))
    modes = display_modes(lines)
    default = job_display(job, lines, modes)
    texts = {m: make_ass(lines, mode=m, **kw) for m in modes}
    main = texts[default] if modes else make_ass(lines, **kw)
    p = os.path.join(job_dir, "lyrics.ass")
    try:
        same = open(p, encoding="utf-8").read() == main
    except OSError:
        same = False
    if report is not None:
        if not same:
            report.append("lyrics.ass")
        for m in MODES:
            vp = os.path.join(job_dir, variant_name(m))
            if m in texts:
                try:
                    if open(vp, encoding="utf-8").read() == texts[m]:
                        continue
                except OSError:
                    pass
                report.append(variant_name(m))
            elif os.path.exists(vp):
                report.append(variant_name(m))
    if dry:
        return not same

    def put(path, text):
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(path + ".tmp", path)
    if not same:
        put(p, main)
    for m in MODES:
        vp = os.path.join(job_dir, variant_name(m))
        if m in texts:
            try:
                if open(vp, encoding="utf-8").read() == texts[m]:
                    continue
            except OSError:
                pass
            put(vp, texts[m])
        elif os.path.exists(vp):
            os.remove(vp)
    return not same
