"""The country a singer comes from (two letters, ISO 3166), for the comic page their songs get (comicpage.py) and the catalog's `country`.

    country_of("Some Band")                 what is known here: a person's word for this artist, else what was looked up before
    country_of("Some Band", lookup=True)    ... and asks MusicBrainz once when nothing is known; a miss is kept as well

Kept in <KARAOKE_DATA>/countries.json: {"artist": {"c": "SE" or null, "from": "musicbrainz" | "hand", "at": unix time}}. Only the artist's name
is sent, never more than one request in 1.1 s together with albummeta.py's, with a User-Agent that names no person and no project."""
import json, os, re, threading, time, unicodedata, urllib.error, urllib.parse, urllib.request

import albummeta
import comicpage
import config as C

FILE = os.path.join(C.DATA, "countries.json")
UA = "artist-country-lookup/1.0"
NOWHERE = ("XW", "XE", "XG", "XU", "XC", "SU", "YU", "CS", "DD")      # MusicBrainz' "worldwide" and "Europe", and countries that are gone
SURE = 90                     # MusicBrainz' own score from which a hit counts
# whose singers sing in this language as well: there the first of a name counts
ALSO = {"ja": ("KR",), "de": ("AT", "CH"), "nl": ("BE",), "it": ("CH", "SM"), "sv": ("FI", "NO"), "ru": ("UA", "BY", "KZ", "GE", "AM", "AZ", "MD", "LV", "LT", "EE"),
        "zh": ("TW", "HK", "SG", "MY"), "ms": ("SG", "BN", "ID"), "ro": ("MD",), "el": ("CY",), "tr": ("CY", "DE"), "hi": ("PK",), "ur": ("IN",), "ta": ("LK", "SG", "MY"),
        "bn": ("IN",), "sr": ("BA", "ME", "HR"), "hr": ("BA", "RS"), "fa": ("AF",)}
WAITS = (1.1, 2.5, 5, 10)     # seconds between two requests; longer each time it says it's busy
AGAIN = 90 * 24 * 3600        # a miss is asked again after this long, when somebody asks
WITH = re.compile(r"\s+(?:feat\.?|ft\.?|featuring|with|vs\.?|and his|and her)\s+|\s+[&\u00d7x+]\s+|\s*[,;/]\s*|\s+(?:and|y|e|et|und|con)\s+", re.I)
_lock, _known = threading.Lock(), {"file": None, "kept": {}}


def key(name):
    return " ".join(unicodedata.normalize("NFKC", str(name or "")).casefold().split())


def first_singer(artist):
    """"A & B", "A feat. B", "A, B" -> "A"."""
    return WITH.split(str(artist or "").strip(), maxsplit=1)[0].strip()


def _read(path=None):
    path = path or FILE
    try:
        st = os.stat(path)
        if _known.get("file") != (path, st.st_mtime_ns, st.st_size):
            d = json.load(open(path, encoding="utf-8"))
            _known["kept"], _known["file"] = d if isinstance(d, dict) else {}, (path, st.st_mtime_ns, st.st_size)
        return dict(_known["kept"])
    except (OSError, ValueError):
        return {}


def _keep(artist, c, src, path=None):
    path = path or FILE
    with _lock:
        d = _read(path)
        d[key(artist)] = {"c": c, "from": src, "at": round(time.time())}
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=0, sort_keys=True)
        os.replace(path + ".tmp", path)


def valid(c):
    c = str(c or "").strip().upper()
    return c if re.fullmatch("[A-Z]{2}", c) and c not in NOWHERE else None


def set_country(artist, c):
    """A person says where this artist is from; empty: forget it (what's known by itself counts again)."""
    if c:
        if not valid(c):
            raise ValueError("a country is two letters, like SE or JP")
        _keep(artist, valid(c), "hand")
    else:
        with _lock:
            d = _read()
            if d.pop(key(artist), None) is not None:
                with open(FILE + ".tmp", "w", encoding="utf-8") as f:
                    json.dump(d, f, ensure_ascii=False, indent=0, sort_keys=True)
                os.replace(FILE + ".tmp", FILE)


def known(artist):
    """(country or None, where from or None): from "hand" or "musicbrainz". None, "musicbrainz": asked, not found."""
    kept, names = _read(), [artist, first_singer(artist)]
    hand = next((kept[key(n)] for n in names[:1] if (kept.get(key(n)) or {}).get("from") == "hand"), None)
    if hand:
        return hand["c"], "hand"
    for n in names:
        if key(n) in kept:
            return kept[key(n)]["c"], kept[key(n)]["from"]
    return None, None


def of_job(job):
    """A song's country and where it's from: what a person set for this one song ("song"), else what is known about its singer now
    ("hand": set for all their songs, "musicbrainz"), else what was kept with the job when it was looked up."""
    m = job.get("album_meta") or {}
    c, src = valid(m.get("country")), m.get("country_from")
    if c and src == "song":
        return c, src
    now, by = known(job.get("artist"))
    return (now, by) if now else (c, src if c else None)


def keep_with(job, meta, lookup=False):
    """The country in a job's album_meta (`country`, `country_from`), as of_job() has it; lookup: asks MusicBrainz once when nothing is known."""
    if lookup and of_job(dict(job, album_meta=meta))[0] is None:
        country_of(job.get("artist"), True, (job.get("result") or {}).get("lang") or job.get("lang"))
    meta["country"], meta["country_from"] = of_job(dict(job, album_meta=meta))
    return meta


def _get(url, timeout=15):
    r = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(r, timeout=timeout) as f:
        return json.loads(f.read().decode("utf-8"))


FETCH = _get   # (tests swap it)


def _ask(path, **q):
    """One MusicBrainz request, paced together with albummeta's. Busy (503): wait and try again, a few times."""
    url = f"{albummeta.MB}/{path}?" + urllib.parse.urlencode(dict(q, fmt="json"))
    for k in range(len(WAITS)):
        with albummeta._lock:
            wait = WAITS[k] - (time.time() - albummeta._last[0])
            if wait > 0:
                time.sleep(wait)
            albummeta._last[0] = time.time()
        try:
            return FETCH(url)
        except urllib.error.HTTPError as e:
            if e.code not in (429, 503) or k == len(WAITS) - 1:
                raise


def _area(a):
    codes = (a or {}).get("iso-3166-1-codes") or [c.split("-")[0] for c in (a or {}).get("iso-3166-2-codes") or []]
    return valid(codes[0]) if codes else None


def ask(artist, lang=None):
    """The artist's country by MusicBrainz, or None. Several with this name: the one from the home of the song's language, else the
    first. Raises OSError when it can't be reached (then nothing is kept)."""
    name = " ".join(str(artist).replace("\\", " ").replace('"', " ").split())
    this, home = f'(artist:"{name}" OR alias:"{name}")', _home(lang)
    hits = _hits(_ask("artist", query=this, limit=8), artist)
    if home and any(c == home for c, _ in hits):
        return home
    if home and hits and hits[0][0] not in ALSO.get(_lang(lang), ()) and _hits(_ask("artist", query=f"{this} AND country:{home}", limit=5), artist):
        return home                                      # (Eve from Tokyo, not the one from Philadelphia)
    for c, area in hits:
        c = c or (_part_of(area) if area else None)      # (a town: its own page names no country, the area it lies in does)
        if c:
            return c
    return None


def _hits(res, artist):
    """[(country or None, area's id or None)] of the artists in an answer that surely have this name."""
    want, out = albummeta.norm(artist), []
    for a in (res or {}).get("artists") or []:
        names = [a.get("name"), a.get("sort-name")] + [x.get("name") for x in a.get("aliases") or [] if isinstance(x, dict)]
        if int(a.get("score") or 0) >= SURE and want in [albummeta.norm(n) for n in names if n]:
            out.append((valid(a.get("country")) or _area(a.get("area")) or _area(a.get("begin-area")), (a.get("area") or {}).get("id")))
    return out


def _lang(lang):
    return str(lang or "").lower().replace("_", "-").split("-")[0]


def _home(lang):
    l = _lang(lang)
    return None if l in ("", "en", "es", "pt", "fr", "ar") else comicpage.Styles().rule["home"].get(l)      # (languages of many countries say little)


def _part_of(area, deep=3):
    for _ in range(deep):
        d = _ask(f"area/{area}", inc="area-rels")
        c = _area(d)
        up = [r["area"] for r in (d or {}).get("relations") or [] if r.get("type") == "part of" and r.get("direction") == "backward" and r.get("area")]
        c = c or next((x for x in map(_area, up) if x), None)
        if c or not up:
            return c
        area = up[0]["id"]
    return None


def country_of(artist, lookup=False, lang=None):
    """Two letters or None. lang: the song's language, for names more than one artist has."""
    c, src = known(artist)
    if c or not lookup or not str(artist or "").strip():
        return c
    name = first_singer(artist)
    row = _read().get(key(artist)) or _read().get(key(name))
    if src and row and time.time() - row.get("at", 0) < AGAIN:
        return None
    tried = {}
    for n in dict.fromkeys([artist, name]):      # (the whole name first: "Earth, Wind & Fire" is one band)
        try:
            tried[n] = ask(n, lang)
        except (OSError, ValueError):
            return None
        if tried[n]:
            break
    for n, c in tried.items():
        _keep(n, c, "musicbrainz")
    return next((c for c in tried.values() if c), None)
