"""From a singer's country to a comic page: which of the comics lab's styles a song's pictures are drawn in (comics/styles.json), and what of that
style goes into the song's print record for players (contract §1 `print`): the page they cut for it, its paper, ink and line, its title's colours.
How a page is cut, a player knows by itself (Encore: static/box-pages.js); here stand only the sizes its pictures are drawn for (ROOM).

    S = Styles()
    style = S.style_of({"id", "lang", "country", "year"})     the same song always gets the same one
    S.params(style)                                           all its parameters (a variation's laid over its parent's)
    page_of(style, S.params(style), turn, title)              {"page", "read", "paper", "ink", "line", "edge", "double", "pair", "title"}

The styles, how they are chosen and what every key means: the lab's STYLES.md (chapters "Which page a song gets" and "Units", appendices A and C).
Pure standard library."""
import colorsys, json, os, re

STYLES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "comics", "styles.json")
LEFT_OUT = {"holzschnitt-okna"}        # (its source is civil-war propaganda)
WHOLE = ("tone", "layout", "alt")      # a variation replaces these whole; everything else goes field by field, None takes a field away
CREAM = "#F2E7CC"
CALM = ("bd", "american")              # the two that suit nearly every picture: thin lines and flat colours; the film's own picture under dots

PAGES = ("manga", "american", "bd", "webtoon", "fumetti", "dostintas", "historieta", "action", "captioned", "book", "hongkong", "cover", "sheet")
# the pictures a page has room for, in pixels of a 1920x1080 TV: its large panel, the smallest scale the large picture (1920x1080) may lie there
# with, its details. The same numbers as Encore's page cuts (tests on both sides)
ROOM = {
    "manga": ((799, 472), 0.42, [(410, 254), (383, 270)]), "american": ((647, 732), 0.68, [(460, 232), (475, 216)]),
    "bd": ((704, 386), 0.37, [(544, 240), (302, 386)]), "webtoon": ((1056, 452), 0.55, [(1056, 110)]),
    "fumetti": ((1030, 438), 0.54, [(508, 198)]), "dostintas": ((690, 396), 0.37, [(310, 396), (420, 228)]),
    "historieta": ((1002, 418), 0.52, [(374, 226)]), "action": ((608, 652), 0.60, [(450, 406)]),
    "captioned": ((628, 440), 0.41, [(362, 230), (362, 230)]), "book": ((482, 636), 0.59, [(310, 198)] * 3),
    "hongkong": ((796, 512), 0.47, [(650, 266)]), "cover": ((1094, 620), 0.57, []), "sheet": ((534, 514), 0.48, [(208, 242)] * 4)}
# where a face stands in the large panel, in shares of its height above the middle: the title lies over a cover's foot, captions stand in a corner
LIFT = {"cover": 0.17, "manga": 0.05, "webtoon": 0.05, "hongkong": 0.03, "american": -0.04, "bd": -0.05, "fumetti": -0.05, "dostintas": -0.05, "historieta": -0.05, "book": -0.04, "sheet": -0.05}
# styles whose page isn't the one of their own name or their parent's
BY = {"shojo": "manga", "fumetti-gekiga": "manga", "manga-yonkoma": "manga", "dostintas-akahon": "manga", "graphicnovel": "american",
      "american-za": "american", "webtoon-cn": "webtoon", "chitrakatha-hero": "action", "kuvasarja": "captioned", "kuvasarja-no": "captioned",
      "tekststrip": "captioned", "bildgeschichte": "captioned", "lianhuanhua-tw": "book", "chitrakatha-te": "book", "cergam": "book",
      "lembaht": "cover", "holzschnitt": "cover", "lubok": "sheet", "zolty-saigon": "fumetti", "majalah-dz": "bd", "sepia": "bd",
      "apaisado": "fumetti", "gibi": "dostintas", "tebeo": "bd", "tebeo-gb": "fumetti", "zolty": "fumetti", "komiks": "dostintas", "qisas": "bd"}
RTL = re.compile("[\u0590-\u08ff\ufb1d-\ufdff\ufe70-\ufefc]")


def merge(parent, variation):
    """A variation's parameters laid over its parent's."""
    if not isinstance(parent, dict) or not isinstance(variation, dict):
        return variation
    out = dict(parent)
    for k, v in variation.items():
        if v is None:
            out.pop(k, None)
        else:
            out[k] = v if k in WHOLE else merge(out.get(k), v)
    return out


def draw_of(text, n=1000):
    """0..n-1 for a text, the same everywhere and for ever (FNV-1a, as Encore's screensaver draws)."""
    h = 2166136261
    for c in str(text):
        h = ((h ^ ord(c)) * 16777619) & 0xffffffff
    return h % n


class Styles:
    def __init__(self, path=STYLES):
        d = json.load(open(path, encoding="utf-8"))
        self.by = {s["id"]: s for s in d["styles"]}
        self.rule = d["choose"]
        self.by_hand = d.get("by_hand") or []       # styles no song gets by itself (the American comics the lab had drawn)

    def params(self, style):
        """All parameters of a style as they are printed: a loud yellow paper is a quiet one (yellow says "your turn" in the look)."""
        s = self.by[style]
        p = merge(self.by[s["variation_of"]]["params"], s["params"]) if s.get("variation_of") else s["params"]
        look, page, t = p["look"], p["page"], p["look"]["tone"]
        look = dict(look, paper=dict(look["paper"], colors=[quiet(c) for c in look["paper"]["colors"]]))
        if t["mode"] == "spot" and style.startswith("zolty"):
            look["tone"] = dict(t, sets=[[dict(q, color=quiet(q["color"])) for q in one] for one in t["sets"]])
        return dict(p, look=look, page=dict(page, background=[quiet(c) for c in page["background"]]))

    def name(self, style):
        return self.by[style]["name"]

    def candidates(self, lang, country):
        """[[style, weight, [from year, to year]?], ...]: the singer's country, else the language's region (pt-BR), else its home country."""
        r, parts = self.rule, str(lang or "").lower().replace("_", "-").split("-")
        l, region = parts[0], next((p for p in parts[1:] if re.fullmatch("[a-z]{2}", p)), None)
        c = (country or region or "").upper() or None
        home = r["home"].get(l)
        use = c or home
        if use and f"{l}-{use}" in r["pairs"]:
            return r["pairs"][f"{l}-{use}"]
        if use in r["countries"]:
            return r["countries"][use]
        if c and home and home != c and home in r["countries"]:      # a country nobody described: the language's own
            return r["pairs"].get(f"{l}-{home}") or r["countries"][home]
        return r["no_country"].get(l) or [[r["default"], 1]]

    def _list(self, song):
        return [e for e in self.candidates(song.get("lang"), song.get("country")) if e[0] not in LEFT_OUT] or [[self.rule["default"], 1]]

    def style_of(self, song):
        """The style of a song {"id", "lang", "country", "year"}: drawn by weight with its id; its year counts where the list says so."""
        full, year = self._list(song), song.get("year")
        dated = [e for e in full if len(e) > 2 and e[2] and (e[2][0] is None or year >= e[2][0]) and (e[2][1] is None or year <= e[2][1])] if year else []
        pool = dated or [e for e in full if len(e) < 3 or not e[2]] or full
        n = draw_of(song.get("id")) / 1000 * sum(e[1] for e in pool)
        for e in pool:
            n -= e[1]
            if n < 0:
                return e[0]
        return pool[0][0]

    def fitting(self, song):
        """The styles a person may choose from for this song: its own first, then its country's and its language's, an American song's also
        those that only come by hand, then the two calm ones."""
        own = self.style_of(song)
        lists = [self._list(song), self._list(dict(song, country=None)), [[s] for s in self.by_hand if own == "american"], [[c] for c in CALM]]
        return list(dict.fromkeys([own] + [e[0] for lst in lists for e in lst]))

    def turns(self, style):
        """The papers, or sets of inks, a style takes turns with: their numbers, without the ones that flood a page with yellow."""
        p = self.params(style)
        t, papers = p["look"]["tone"], p["look"]["paper"]["colors"]
        back = [] if p["page"].get("turn") == "along" else p["page"]["background"]      # (a strip's space gets lighter on the way: no turns)
        n = max([len(back), len(papers)] + [len(t[k]) for k in ("sets", "grounds", "swings") if isinstance(t.get(k), list)])
        wide = lambda i: [papers[i % len(papers)]] + [c for _, c in (t["grounds"][i % len(t["grounds"])] if t.get("grounds") else [])]      # noqa: E731
        return [i for i in range(n) if not any(loud(c) for c in wide(i))] or list(range(n))

    def turn_of(self, song_id, style):
        r = self.turns(style)
        return r[draw_of(f"{song_id}/turn", len(r))]


# ---------- colours ----------
def rgb(c):
    return [int(c[i:i + 2], 16) for i in (1, 3, 5)]


def lum(c):
    v = [x / 255 for x in rgb(c)]
    v = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in v]
    return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]


def contrast(a, b):
    a, b = lum(a), lum(b)
    return (max(a, b) + 0.05) / (min(a, b) + 0.05)


def _hsv(c):
    h, s, v = colorsys.rgb_to_hsv(*[x / 255 for x in rgb(c)])
    return h * 360, s, v


def _hex(v):
    return "#" + "".join("%02x" % round(min(255, max(0, x))) for x in v)


def loud(c):
    """A yellow that could be taken for the look's own ("your turn")."""
    if not re.fullmatch("#[0-9A-Fa-f]{6}", str(c)):
        return False
    h, s, v = _hsv(c)
    return 38 <= h <= 64 and s >= 0.4 and v >= 0.7


def quiet(c):
    """A loud yellow as old paper; every other colour as it is."""
    if not loud(c):
        return c
    h, s, v = _hsv(c)
    return _hex([x * 255 for x in colorsys.hsv_to_rgb((h - 4) / 360, 0.3, min(v, 0.84))])


def title_colors(ground, letters, least=4.6):
    """A title's board: light letters on a ground dark enough for them (the letters wear a dark edge: dark ones would clot)."""
    if lum(ground) > lum(letters):
        ground, letters = (ground, CREAM) if _hsv(ground)[1] > 0.45 else (letters, ground)
    letters = quiet(letters)
    for _ in range(40):
        if contrast(ground, letters) >= least:
            break
        if lum(ground) > 0.02:
            ground = _hex([v * 0.93 for v in rgb(ground)])
        else:
            letters = _hex([v + (255 - v) * 0.08 for v in rgb(letters)])
    return {"ground": ground, "ink": letters}


# ---------- the page ----------
def page_name(style, params):
    if style in PAGES:
        return style
    if style in BY:
        return BY[style]
    own = style.split("-")[0]
    if own in PAGES:
        return own
    if own in BY:
        return BY[own]
    family = (params["page"].get("layout") or {}).get("family")
    return "captioned" if family == "captioned" else "webtoon" if family == "strip" else "bd"


def page_of(style, params, turn=0, title=""):
    """The half of a print record that says how the page looks."""
    p, look = params["page"], params["look"]
    border, back, page = p.get("border") or {}, p["background"], page_name(style, params)
    ink = border.get("color") or look["black"]["color"]
    paper = min(back, key=lum) if page == "webtoon" else back[turn % len(back)]      # (its title stands light in the space between two pictures)
    line = 0 if border.get("kind") == "none" else max(3.4, (border.get("width") or 0.2) * 19.2)      # (its width is in hundredths of the screen)
    sets = look["tone"].get("sets") or []
    pair = [q["color"] for q in sets[turn % len(sets)] if isinstance(q, dict) and q.get("color")] if sets else []
    own, board = (params.get("text") or {}).get("title") or {}, None
    if page == "fumetti" and style != "fumetti":
        board = title_colors(ink, paper) if contrast(ink, paper) >= 3 else title_colors(own.get("fill") or ink, own.get("color") or CREAM)
    elif page == "bd" and style != "bd" and own.get("fill") and own.get("color"):
        board = title_colors(own["fill"], own["color"])
    return {"page": page, "read": "rtl" if p.get("order") == "rtl" or p.get("order") == "words" and RTL.search(title or "") else "ltr",
            "paper": paper, "ink": ink, "line": round(line, 1),
            "edge": "brush" if border.get("kind") == "rough" else "pen" if line > 5 and style != "fumetti" else "ruled",
            "double": bool(border.get("double")), "pair": pair[:3], "title": board}
