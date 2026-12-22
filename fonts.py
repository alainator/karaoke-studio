"""Fonts for the lyrics: the heavy lyric font, and fonts for scripts the TV's lyric renderer can't draw on its own.

The studio's preview (and players using the same renderer) render lyrics with two fonts: Arial (Latin, Cyrillic, Greek, Hebrew,
Arabic) and Droid Sans Fallback (Chinese, Japanese, Korean). For other scripts (Hindi, Thai, Tamil, Bengali,
Georgian…) the subtitle file carries its own font: just the characters the song uses, cut from the free Noto font
for that script (SIL Open Font License), in the subtitle's [Fonts] section. The same renderer reads embedded fonts.

    section, families = embed_for(texts)   # "[Fonts]\\n..." (or ""), {script name: font family to use}

The lyrics themselves are drawn in a heavy font that reads from across the room: Noto Sans CJK Black (SIL Open Font
License; Latin, kana and kanji in the Japanese cut, Hangul in the Korean one, hanzi in the Chinese ones), downloaded
once and embedded per song as a subset of the characters the song uses (tens of kB, not the 5 MB font):

    fl = lyric_fonts(texts, lang)          # [FontInfo] (main font first) or [] if it can't be had
    fl[0].family, fl[0].bold, fl[0].width("text", size)
    embed_fonts(fl, chars)                 # "[Fonts]\\n..." section with their subsets

Its Latin, Greek and Cyrillic lack many accented letters (Polish, Turkish, Czech, Greek, Ukrainian, Mongolian...) and it
has no Arabic or Hebrew: wide_font() and rtl_font() are the Black weights of Noto Sans that do (same licence), for the
songs that need them.
"""
import functools, hashlib, io, os, re, sys, threading, time, urllib.request

from romanize import SCRIPTS, SCRIPT_RE

FONT_DIR = os.environ.get("KARAOKE_FONTS") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "fonts")
# Every font the Studio fetches: a file of one fixed commit of Google's Noto repositories, used only when its SHA-256 is
# the one written here. ("full" builds have Latin letters, digits and punctuation next to the Arabic or Hebrew ones.)
NOTO = "https://github.com/notofonts/notofonts.github.io/raw/949d4047b178e37fe4d09647acaa064fb86bdbcc/fonts/"
NOTO_CJK = "https://github.com/notofonts/noto-cjk/raw/f8d157532fbfaeda587e826d4cd5b21a49186f7c/Sans/SubsetOTF/"
FILES = {
    "NotoSansJP-Black.otf": (NOTO_CJK + "JP/", "3aa30b0956510f4205f759ab3079a5b658310ebcda2577f290466ea51c948819"),
    "NotoSansKR-Black.otf": (NOTO_CJK + "KR/", "a9977a588488d2a7f544bb2b589b01bed071dca64a4655d438696301b527884b"),
    "NotoSansSC-Black.otf": (NOTO_CJK + "SC/", "ccb496022356b7dd14d117538a472ae40feff8f6e8f3fe8bffc5616785d2f3f9"),
    "NotoSansTC-Black.otf": (NOTO_CJK + "TC/", "3280b221ab7b011c6ae48d38388a0e8c72ddf479992bce62ff589ae932819ce4"),
    "NotoSansHK-Black.otf": (NOTO_CJK + "HK/", "aa7e48349d2c606f0194fd73c3e5fad03d88d851b8a440bd189377dbeaf44f89"),
    "NotoSans-Black.ttf": (NOTO + "NotoSans/unhinted/ttf/", "1da579074c6b238cd77c4b19d3c56c597bdedc764fa9459de1d4ef3f72ee1f83"),
    "NotoSansArabic-Black.ttf": (NOTO + "NotoSansArabic/full/ttf/", "2ad7a30c45a06cc6f19570fc6320ccaf779c9208ef781fe6f80e055a50e4b1ec"),
    "NotoSansHebrew-Black.ttf": (NOTO + "NotoSansHebrew/full/ttf/", "28b01c5ae43e948195c5b21c711a821725eaf56f2912f39d55201cee69944c8c"),
}
FILES.update({f"{name}-Regular.ttf": (f"{NOTO}{name}/hinted/ttf/", sha) for name, sha in {
    "NotoSansArmenian": "720df88c332417a235b4d6209d14ec2e2bf4bfe2a954b7453d869ea593bfce1e",
    "NotoSansBengali": "b55c62ee531e3214da6c0701daecea89a52ba42db7d8206b92e6b51f397a3193",
    "NotoSansDevanagari": "4e3c66638958c3e2ab5d37f47a8deb89fffeb7be9985c665a519bbc7ba762313",
    "NotoSansEthiopic": "f6f7fc379db9438959a2b0527e7a2cf36ea9c84626d56ec444fff37fc24c3c10",
    "NotoSansGeorgian": "d3e33254b09e7bb2c5cf0f17e554b80462056c5a107097f258d495168c3a9346",
    "NotoSansGujarati": "9b5a7aaeeb649a2e75a49d8b006a1f87db1b61c0df3b001609f4e0725d88dbf6",
    "NotoSansGurmukhi": "658d0207da305a1411c539a8b0bbeda64d4146e54fb4827facddb890b6b90d74",
    "NotoSansKannada": "9ad74dc64838c6855b96f671fc08e425a58921b9d0c71712ea79c328a27e6e38",
    "NotoSansKhmer": "e66675f2082788f0511a714bef5a1748928294b38c8e286a96ea73a864b5e605",
    "NotoSansLao": "0a86e5e1ccfe34ca78c43fac6829dc751b42bcc469272a9a55325aae587bfbe7",
    "NotoSansMalayalam": "c08de7fa8d032a5d6a4d120fb82c78cec60b362a4e73fa26360d89759ff2a7f9",
    "NotoSansMyanmar": "fafce4db400bc0b214907ccdbfb0ad2f18a57bfefd08c8a571830b84088cf2fc",
    "NotoSansSinhala": "9e32612d47004552f3125e78648a9e2e7899a216ccd3cefbb93a9b5f4c809feb",
    "NotoSansTamil": "3c0a186feb3c63c7f6d63e1511dcdc144e745ae09b98e217c83f3e317974f6f9",
    "NotoSansTelugu": "b274780b69d1d23fe84b55e809a152cb2ac5306d33864b1f87622f6971871aae",
    "NotoSansThai": "61cf814eec46b294d6ea4401ac295d0cecd5207bd2331dcc5a15e7301d30ee44",
}.items()})


def family_name(file_name):
    """NotoSansDevanagari -> Noto Sans Devanagari"""
    return re.sub(r"(?<!^)(?=[A-Z])", " ", file_name)


def font_path(file_name):
    """One of FILES, downloaded once and kept only when it's exactly the listed file (None if it can't be had)."""
    path = os.path.join(FONT_DIR, file_name)
    if os.path.exists(path) and os.path.getsize(path) > 1000:
        return path
    if file_name not in FILES or _failed.get(path, 0) > time.time() - 600:  # don't retry a failed download on every save
        return None
    try:
        os.makedirs(FONT_DIR, exist_ok=True)
        folder, sha = FILES[file_name]
        req = urllib.request.Request(folder + file_name, headers={"User-Agent": "karaoke-studio"})
        data = urllib.request.urlopen(req, timeout=10).read()   # (a save waits for it)
        if hashlib.sha256(data).hexdigest() != sha:
            raise ValueError("the download isn't the expected file (its SHA-256 differs)")
        tmp = f"{path}.{os.getpid()}-{threading.get_ident()}.tmp"   # (two renders may fetch it at the same time)
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
        return path
    except Exception as e:
        print(f"fonts: no {file_name} ({str(e)[:120]})", file=sys.stderr)
        _failed[path] = time.time()
        return None


_failed = {}


def _uuencode(data):
    """The ASS [Fonts] encoding: 3 bytes -> 4 characters (6 bits + 33), lines of 80."""
    out, line = [], []
    for i in range(0, len(data), 3):
        b = data[i:i + 3]
        n = int.from_bytes(b + bytes(3 - len(b)), "big")
        line.append("".join(chr(((n >> s) & 63) + 33) for s in (18, 12, 6, 0))[: len(b) + 1])
    text = "".join(line)
    return [text[i:i + 80] for i in range(0, len(text), 80)]


def embed_for(texts):
    """[Fonts] section with subsets of the Noto fonts the texts need, and {script: family} for those scripts."""
    from fontTools import subset
    from fontTools.ttLib import TTFont
    joined = "".join(texts)
    lines, families = [], {}
    for script, (_rng, _label, noto, _rtl) in SCRIPTS.items():
        if not noto or not SCRIPT_RE[script].search(joined):
            continue
        path = font_path(f"{noto}-Regular.ttf")
        if not path:
            continue
        try:
            font = TTFont(path, recalcTimestamp=False)
            opts = subset.Options()
            opts.layout_features = ["*"]  # shaping (conjuncts, vowel signs) needs every layout feature
            opts.name_IDs = ["*"]
            opts.notdef_outline = True
            sub = subset.Subsetter(opts)
            sub.populate(text="".join(sorted(set(joined))) + " ")
            sub.subset(font)
            buf = io.BytesIO()
            font.save(buf)
        except Exception:
            continue
        lines.append(f"fontname: {noto}_0.ttf")
        lines += _uuencode(buf.getvalue())
        families[script] = family_name(noto)
    return ("[Fonts]\n" + "\n".join(lines) + "\n") if lines else "", families


# ---- the heavy lyric font ----
LYRIC_WEIGHT = "Black"
_CJK_RE = re.compile(r"[\u2e80-\u9fff\uac00-\ud7a3\uf900-\ufaff\uff00-\uffef]")
_HAN_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]")
_HANGUL_RE = re.compile(r"[\uac00-\ud7a3]")
_KANA_RE = re.compile(r"[\u3040-\u30ff]")


class FontInfo:
    """A font file with what the subtitle needs: its family name (as libass matches it), whether that face is the
    family's bold, and advance widths for measuring lines."""

    def __init__(self, path):
        from fontTools.ttLib import TTFont
        f = TTFont(path, lazy=True)
        name = f["name"]
        self.path, self._pil = path, None
        self.family = name.getDebugName(1)
        self.bold = (name.getDebugName(2) or "").lower() == "bold"
        os2, hhea = f["OS/2"], f["hhea"]
        # libass sizes a font so that its OS/2 win ascent + descent fills the font size
        self.height = (os2.usWinAscent + os2.usWinDescent) or (hhea.ascent - hhea.descent) or f["head"].unitsPerEm
        self.ascent = os2.usWinAscent or hhea.ascent
        self.descent = self.height - self.ascent
        self.upem = f["head"].unitsPerEm
        cmap = f.getBestCmap() or {}
        hmtx = f["hmtx"].metrics
        self.adv = {cp: hmtx[g][0] for cp, g in cmap.items() if g in hmtx}
        self.file_name = os.path.basename(path)

    def has(self, ch):
        return ord(ch) in self.adv

    def units(self, ch):
        a = self.adv.get(ord(ch))
        if a is None:
            return None
        return a

    def width(self, text, size, others=()):
        """Width in pixels of text at this ASS font size (characters it lacks are measured in the other fonts, or
        guessed: a full em for CJK, half an em for the rest)."""
        tot = 0.0
        for ch in text:
            a = self.adv.get(ord(ch))
            if a is not None:
                tot += a / self.height
                continue
            for o in others:
                b = o.adv.get(ord(ch))
                if b is not None:
                    tot += b / o.height
                    break
            else:
                tot += (1.0 if _CJK_RE.match(ch) else 0.55) * self.upem / self.height
        return tot * size

    def shaped(self, text, size, rtl=False):
        """Width in pixels of a run of text in one direction, drawn at this ASS font size: with its letters joined and its
        ligatures, which width() doesn't know (HarfBuzz through Pillow: libass shapes with HarfBuzz too, and like it
        without kerning)."""
        try:
            if self._pil is None:
                from PIL import ImageFont
                self._pil = ImageFont.truetype(self.path, self.upem, layout_engine=ImageFont.Layout.RAQM)
            return self._pil.getlength(text, direction="rtl" if rtl else "ltr", features=["-kern"]) / self.height * size
        except Exception:  # (a Pillow without its shaping library)
            return self.width(text, size)

    def em(self, size):
        """Pixels per em at this ASS font size."""
        return size * self.upem / self.height


@functools.lru_cache(maxsize=16)
def font_info(path):
    return FontInfo(path)


def _info(file_name):
    p = font_path(file_name)
    try:
        return font_info(p) if p else None
    except Exception:
        return None


def cjk_font(reg):
    """FontInfo of Noto Sans CJK for a region (JP, KR, SC, TC, HK), downloaded once; None if it can't be had."""
    return _info(f"NotoSans{reg}-{LYRIC_WEIGHT}.otf")


def wide_font():
    """FontInfo of Noto Sans Black: Latin, Greek and Cyrillic with all their accents; None if it can't be had."""
    return _info(f"NotoSans-{LYRIC_WEIGHT}.ttf")


def rtl_font(text):
    """FontInfo of the heavy font for a line in Arabic (Persian, Urdu) or Hebrew letters; None if it can't be had."""
    he, ar = len(SCRIPT_RE["hebrew"].findall(text)), len(SCRIPT_RE["arabic"].findall(text))
    return _info(f"NotoSans{'Hebrew' if he > ar else 'Arabic'}-{LYRIC_WEIGHT}.ttf") if he or ar else None


def script_infos(texts):
    """FontInfo of the Noto fonts embed_for() adds for these texts (Thai, Tamil...), to measure those letters with."""
    joined = "".join(texts)
    return [f for s, (_, _, noto, _) in SCRIPTS.items() if noto and SCRIPT_RE[s].search(joined) for f in [_info(f"{noto}-Regular.ttf")] if f]


def lyric_fonts(texts, lang=None):
    """The heavy fonts for these lyrics: the main one first (Japanese cut for Japanese and Latin songs, Korean for
    Korean, Chinese for Chinese), then any others needed for characters the main one lacks. [] if unavailable."""
    joined = "".join(texts)
    if _KANA_RE.search(joined):
        order = ["JP", "KR", "TC", "SC"]
    elif len(_HANGUL_RE.findall(joined)) >= 10:
        order = ["KR", "JP", "TC", "SC"]
    elif _HAN_RE.search(joined):
        order = (["TC", "SC"] if lang in ("yue", "zh-hant") else ["SC", "TC"]) + ["JP", "KR"]
    else:
        order = ["JP"]
    main = cjk_font(order[0])
    if main is None:
        return []
    out = [main]
    need = {ch for ch in joined if _CJK_RE.match(ch) and not main.has(ch)}
    for reg in order[1:]:
        if not need:
            break
        # only fetch another cut when it would draw something the ones we have can't
        f = cjk_font(reg)
        if f is None:
            continue
        got = {ch for ch in need if f.has(ch)}
        if got:
            out.append(f)
            need -= got
    return out


def classic_fonts():
    """The TV's own fonts (Arial; Droid Sans Fallback for CJK), for measuring when the heavy font isn't used."""
    out = []
    for name in ("Arial.ttf", "DroidSansFallback.ttf"):
        p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "octopus", name)
        try:
            out.append(font_info(p) if os.path.exists(p) else None)
        except Exception:
            out.append(None)
    return out


_EMBED_CACHE = {}


def embed_fonts(infos, chars, extra=()):
    """[Fonts] section lines (no header) with subsets of these fonts for these characters. extra: more fonts, each with
    the characters set in it, [(FontInfo, characters)]. The same input gives the same bytes (no timestamps), so an
    unchanged song gives an unchanged subtitle file."""
    from fontTools import subset
    from fontTools.ttLib import TTFont
    chars = "".join(sorted(set(chars) | {" "}))
    extra = [(i, "".join(sorted(c for c in set(t) | {" "} if i.has(c)))) for i, t in extra]
    key = (tuple(i.path for i in infos), chars, tuple((i.path, t) for i, t in extra))
    if key in _EMBED_CACHE:
        return _EMBED_CACHE[key]
    lines = []
    for n, (info, use) in enumerate([(i, None) for i in infos] + extra):
        lean = use is not None
        if not lean:
            use = "".join(c for c in chars if info.has(c)) if n else chars  # other cuts: only what they're there for
        if (n or lean) and not use.strip():
            continue
        try:
            font = TTFont(info.path, recalcTimestamp=False)
            opts = subset.Options()
            if lean:  # only what the renderer uses: no hints, no alternates it would have to be asked for
                opts.hinting = False
            else:
                opts.layout_features = ["*"]
            opts.name_IDs = ["*"]
            opts.notdef_outline = True
            opts.recalc_timestamp = False
            sub = subset.Subsetter(opts)
            sub.populate(text=use)
            sub.subset(font)
            buf = io.BytesIO()
            font.save(buf)
        except Exception:
            continue
        base, ext = os.path.splitext(info.file_name)
        lines.append(f"fontname: {base}_0{ext}")
        lines += _uuencode(buf.getvalue())
    if len(_EMBED_CACHE) > 32:
        _EMBED_CACHE.clear()
    _EMBED_CACHE[key] = lines
    return lines
