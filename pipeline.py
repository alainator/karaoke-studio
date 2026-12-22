#!/usr/bin/env python3
"""Make one karaoke song from an official music video (the studio runs this as a subprocess per job).

    python -I pipeline.py <job dir>

Reads <job dir>/job.json {"yt": id, "lrc_id": int, "artist", "title", "lang": "en"} and writes, all inside
the job dir: out.mp4 (video copied + instrumental), vocals.m4a (preview toggle), words.json (word timings),
lyrics.ass, result.json. Downloads and stems are cached in KARAOKE_WORK by YouTube id.
Progress goes to stdout as "@step <name>" / "@info <text>"; failures end with "@error <text>" and exit 1.
Line starts come from LRCLIB's human timing shifted by this video's offset (found with Whisper); words inside
a line come from torchaudio MMS_FA forced alignment on the separated vocal stem.
"""
import json, os, re, shutil, subprocess, sys, time, unicodedata, urllib.parse, urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as C  # noqa: E402
import gpu  # noqa: E402  (no torch: it's imported once a model is needed)
import gpuwatch  # noqa: E402
from assgen import save_lines, write_lyrics  # noqa: E402
import versions  # noqa: E402
import videocheck  # noqa: E402
import earcheck  # noqa: E402
import linecheck  # noqa: E402
import loudness  # noqa: E402
from romanize import sound_key  # noqa: E402

WORK, MODELS, SEP_MODEL = C.WORK, C.MODELS, C.SEP_MODEL
UA = {"User-Agent": C.USER_AGENT}
BIN = os.path.dirname(sys.executable)
SR = 16000


def say(kind, text=""):
    gpuwatch.say(kind, text)   # (one write per line: the GPU report thread prints too)


def fail(text):
    say("error", text)
    sys.exit(1)


def run(*c):
    r = subprocess.run(c, capture_output=True, text=True)
    if r.returncode:
        fail(f"{os.path.basename(c[0])} failed: {(r.stderr or r.stdout).strip()[-400:]}")
    return r.stdout


job_dir = os.path.abspath(sys.argv[1])
job = json.load(open(f"{job_dir}/job.json"))
yt, lrc_id, lang = job["yt"], job["lrc_id"], job.get("lang") or "en"
source = job.get("lyrics_source") or "lrclib"
if not re.fullmatch(r"[A-Za-z0-9_-]{11}", yt):
    fail("bad YouTube id")
os.makedirs(WORK, exist_ok=True); os.makedirs(MODELS, exist_ok=True)
w = f"{WORK}/{yt}"
t0 = time.time()
# Sharing the GPU (gpuwatch.py): this process says how much of the card it holds, so the studio can tell other
# programs' memory from its own; before each model the card must have that step's room, else the song pauses
# (PAUSE_EXIT) and the studio starts it again later. What the GPU steps worked out is kept until the song is made
# (MEMO): a resumed song (job["resume"]: paused, or cut short by a restart) takes it instead of listening again.
gpuwatch.report()
gpuwatch.clean_resume(WORK)
MEMO = gpuwatch.Memo(gpuwatch.resume_dir(WORK, job_dir), job.get("resume"), salt=[versions.VERSION, C.WHISPER_MODEL])
GPU_PEAKS = {}  # step -> the most GPU memory it held (MiB): in result.json, to tune C.GPU_STEP_MIB


def peak(step):
    v = gpu.peak_mib()
    if v:
        GPU_PEAKS[step] = max(v, GPU_PEAKS.get(step, 0))
        gpuwatch.say("gpu-peak", f"{step} {v}")   # (only in the song's pipeline.log)


def no_oom(e):
    """Steps that can do without their result (the transcription, the pitch, the talking check) carry on when they
    fail, but not when the GPU ran out of memory: that pauses the song instead of quietly making a worse one."""
    if gpu.is_oom(e):
        raise e


if job.get("resume"):
    say("info", "carrying on after a pause for the GPU: what was done is reused")

# 1. lyrics first: cheap, and the job is pointless without synced lines
say("step", "lyrics")
KANA = re.compile(r"[\u3040-\u30ff]")


def karamoe_lines(kid):
    """Hand-timed romaji from the Karaoke Mugen database: (sung start, text) per line."""
    if not re.fullmatch(r"[0-9a-f-]{36}", str(kid)):
        fail("bad kara.moe id")
    k = json.load(urllib.request.urlopen(urllib.request.Request(f"https://kara.moe/api/karas/{kid}", headers=UA), timeout=30))
    info = next((l for l in k.get("lyrics_infos") or [] if l.get("default")), (k.get("lyrics_infos") or [None])[0])
    if not info:
        fail("this kara.moe entry has no lyrics")
    url = "https://kara.moe/downloads/lyrics/" + urllib.parse.quote(info["filename"])
    text = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30).read().decode("utf-8-sig")
    import karamoe
    return karamoe.parse(text)


def lrc_lines(text):
    """[mm:ss.xx] timed lines of an LRC text."""
    out = []
    for l in (text or "").splitlines():
        m = re.match(r"\[(\d+):(\d+(?:\.\d+)?)\]\s*(.*)", l.strip())
        if m and m.group(3).strip():
            out.append((int(m.group(1)) * 60 + float(m.group(2)), m.group(3).strip()))
    return out


def plain_lines(text):
    """Lyrics without timing (pasted, or LRCLIB's plain lyrics): one line each, section headers like [Chorus: X] and
    lyrics-site leftovers dropped. Placeholder times 4 s apart; the real ones come from listening (below)."""
    keep, skip = [], 0
    raw = [l.strip() for l in (text or "").splitlines()]
    for n, l in enumerate(raw):
        if not l:
            continue
        if skip:  # Genius's "You might also like" box: three song titles and their artists, until the next header
            if re.fullmatch(r"\[[^\]]*\]", l):
                skip = 0
            else:
                skip -= 1
                continue
        m = re.search(r"\s*You might also like\s*$", l)
        if m:
            l, skip = l[:m.start()].strip(), 6
        l = re.sub(r"\d*\s*Embed$", "", l).strip()  # Genius glues "123Embed" to the last line
        if not l or re.fullmatch(r"\[[^\]]*\]", l) or re.fullmatch(r"See .* Live|Translations|\d+\s+Contributors?.*", l):
            continue
        if n < 3 and re.search(r"\bLyrics$", l):  # the page title ("You Got Beef? Lyrics")
            continue
        keep.append(l)
    return [(4.0 * k, l) for k, l in enumerate(keep)]


album_dur = 0.0  # the album recording's length (LRCLIB gives it): the music video's extra scenes lie outside it
untimed = False   # lyrics without timestamps: each line is placed by listening
if source == "karamoe":
    synced = karamoe_lines(lrc_id)
elif source == "pasted":
    synced = lrc_lines(job.get("lyrics_text"))
    if len(synced) < 4:
        synced, untimed = plain_lines(job.get("lyrics_text")), True
else:
    req = urllib.request.Request(f"https://lrclib.net/api/get/{int(lrc_id)}", headers=UA)
    lyr = json.load(urllib.request.urlopen(req, timeout=30))
    album_dur = float(lyr.get("duration") or 0)
    synced = lrc_lines(lyr.get("syncedLyrics"))
    if len(synced) < 4 and (lyr.get("plainLyrics") or "").strip():
        synced, untimed = plain_lines(lyr["plainLyrics"]), True


def _wkey(x):
    return sound_key(x)


def align_words(a, b):
    """Line up two word lists in order (semi-global: extra words at either end are free; a word only in one list
    costs a little). Returns [(index in a, index in b)] for words that match exactly or share their first 3 letters."""
    import numpy as _np
    voc = {w: n for n, w in enumerate(set(a) | set(b))}
    A_ = _np.array([voc[w] for w in a]); B_ = _np.array([voc[w] for w in b])
    pa = _np.array([hash(w[:3]) for w in a]); pb = _np.array([hash(w[:3]) for w in b])
    n, m = len(a), len(b)
    H = _np.zeros(m + 1); ptr = _np.zeros((n + 1, m + 1), dtype=_np.int8)
    for i in range(1, n + 1):
        sim = _np.where(B_ == A_[i - 1], 2.0, _np.where(pb == pa[i - 1], 1.0, -1.0))
        dg = H[:-1] + sim; up = H - 0.4
        A0 = _np.empty(m + 1); A0[0] = up[0]; A0[1:] = _np.maximum(dg, up[1:])
        src = _np.empty(m + 1, dtype=_np.int8); src[0] = 2; src[1:] = _np.where(dg >= up[1:], 1, 2)
        ix = _np.arange(m + 1)
        rmax = _np.maximum.accumulate(A0 + 0.4 * ix) - 0.4 * ix
        left = rmax > A0 + 1e-9
        H = _np.where(left, rmax, A0); ptr[i] = _np.where(left, 3, src)
    i, j, out = n, int(_np.argmax(H)), []
    while i > 0 and j > 0:
        p_ = ptr[i, j]
        if p_ == 1:
            if B_[j - 1] == A_[i - 1] or pb[j - 1] == pa[i - 1]:
                out.append((i - 1, j - 1))
            i, j = i - 1, j - 1
        elif p_ == 2:
            i -= 1
        else:
            j -= 1
    return out[::-1]


def borrow_timing(lines):
    """Lyrics without timing (pasted, or LRCLIB's plain lyrics): if LRCLIB has timed lyrics for the same song, line the
    words up with the timed version's words and give each line the time where its first words fall — your words,
    their timing, whatever the line breaks (lyrics sites merge and split lines differently). Lines with nothing
    matched go between their neighbours. Returns (timed lines, album length, share of words matched) or None."""
    try:
        q = urllib.parse.urlencode({"track_name": job.get("title") or "", "artist_name": job.get("artist") or ""})
        hits = json.load(urllib.request.urlopen(urllib.request.Request(f"https://lrclib.net/api/search?{q}", headers=UA), timeout=30))
    except Exception:
        return None
    pw = [(li, k, _wkey(w)) for li, (_, x) in enumerate(lines) for k, w in enumerate(x.split()) if _wkey(w)]
    if len(pw) < 10:
        return None
    best = None
    for h in hits[:15]:
        lrc = lrc_lines(h.get("syncedLyrics"))
        if len(lrc) < 4:
            continue
        lw = [(j, k, _wkey(w)) for j, (_, x) in enumerate(lrc) for k, w in enumerate(x.split()) if _wkey(w)]
        pairs = align_words([w for _, _, w in pw], [w for _, _, w in lw])
        if not best or len(pairs) > len(best[2]):
            best = (lrc, lw, pairs, float(h.get("duration") or 0))
    if not best or len(best[2]) < 0.5 * len(pw):
        return None
    lrc, lw, pairs, dur = best
    est = {}  # pasted word -> its time in the timed version (spread evenly inside the timed line)
    for pi, li in pairs:
        j, k, _ = lw[li]
        t0 = lrc[j][0]; t1 = lrc[j + 1][0] if j + 1 < len(lrc) else t0 + 4.0
        est[pi] = t0 + min(6.0, max(0.5, t1 - t0)) * k / max(1, len(lrc[j][1].split()))
    times = [None] * len(lines)
    for pi, (li, k, _) in enumerate(pw):
        if pi in est and times[li] is None:
            times[li] = max(0.0, est[pi] - 0.3 * k)  # its first matched word, minus the words sung before it
    known = [i for i, t in enumerate(times) if t is not None]
    for i in range(len(times)):
        if times[i] is None:
            lo = max([k for k in known if k < i], default=None); hi = min([k for k in known if k > i], default=None)
            times[i] = (times[lo] + (times[hi] - times[lo]) * (i - lo) / (hi - lo) if lo is not None and hi is not None
                        else times[lo] + 3.0 * (i - lo) if lo is not None else max(0.0, times[hi] - 3.0 * (hi - i)))
    for i in range(1, len(times)):
        times[i] = max(times[i], times[i - 1] + 0.3)
    return [(t, x) for t, (_, x) in zip(times, lines)], dur, len(pairs) / len(pw)


if untimed and len(synced) >= 4:
    got = borrow_timing(synced)
    if got:
        synced, album_dur, share = got
        untimed = False
        say("info", f"your lyrics with LRCLIB's timing: {share:.0%} of the words matched a timed version")
if len(synced) < 4:
    fail("these lyrics are empty or too short (fewer than 4 lines)")
# Some uploads give every line two or three times at (almost) the same moment: Japanese, romaji, and/or an English
# translation, often marked with arrows (↓ original, → romaji, ↑ translation). Group lines that start within
# 0.15 s, keep the Japanese, use a human romaji if there is one, drop translations.
DECOR = re.compile(r"[\u2190-\u21ff\u2669-\u266f\u2605\u2606]")
CJK = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7a3]")  # Japanese, Chinese, Korean
EN_HINT = set("the you i and my me is your it's i'm don't can't of in it love all that this what with be are we they "
              "was for on so just know never can will if as at to".split())
_english = lambda x: (lambda t: bool(t) and sum(w in EN_HINT for w in t) / len(t) > 0.12)(re.findall(r"[a-z']+", x.lower()))
_clean = lambda x: re.sub(r"\s+", " ", DECOR.sub(" ", x)).strip()
hand_romaji = {}
if any(CJK.search(x) for _, x in synced):
    groups, cur = [], []
    for t, x in synced:
        if cur and t - cur[0][0] >= 0.15:
            groups.append(cur); cur = []
        cur.append((t, x))
    if cur:
        groups.append(cur)
    merged = []
    for g in groups:
        if len(g) == 1:  # a line on its own is sung, even if it's English ("Stay the night")
            merged.append((g[0][0], _clean(g[0][1])))
            continue
        kinds = []
        for t, x in g:
            mark = "jp" if "\u2193" in x else "ro" if "\u2192" in x else "tr" if "\u2191" in x else None
            if mark is None:
                mark = "jp" if CJK.search(x) else "tr" if _english(x) else "ro"
            kinds.append((mark, t, _clean(x)))
        jp = next(((t, x) for m, t, x in kinds if m == "jp" and x), None)
        if jp is None:  # no Japanese in this group: keep its lines as they are (minus translations)
            merged += [(t, x) for m, t, x in kinds if m != "tr" and x]
            continue
        jpos = next(k for k, (m, t, x) in enumerate(kinds) if m == "jp")
        ro = [x for k, (m, t, x) in enumerate(kinds) if m == "ro" and x and not CJK.search(x)]
        after = [x for k, (m, t, x) in enumerate(kinds) if k > jpos and m == "ro" and x and not CJK.search(x)]
        merged.append(jp)
        if after or ro:
            hand_romaji[len(merged) - 1] = (after or ro)[0]
    if len(merged) < len(synced):
        say("info", f"lyrics came with extra copies of each line: merged {len(synced)} into {len(merged)} lines"
                    + (f", using {len(hand_romaji)} hand-made romaji lines" if hand_romaji else ""))
    synced = merged
else:
    synced = [(t, _clean(x)) for t, x in synced]
from romanize import derune, RUNE_RE as RUNE_CHECK  # noqa: E402
if any(RUNE_CHECK.search(x) for _, x in synced):
    synced = [(t, derune(x)) for t, x in synced]
    say("info", "lines written in runes: spelled in Latin letters")
# lines with nothing to sing go: empty ones, and ones of only punctuation (a lyrics copy marked repeated lines with a
# row of ditto quote marks, which were then timed and shown as lines); hand-made romaji stays with its line
from romanize import drop_unsung  # noqa: E402
synced, hand_romaji, _unsung = drop_unsung(synced, hand_romaji)
if _unsung:
    say("info", f"left out {len(_unsung)} line{'s' if len(_unsung) != 1 else ''} with no words (only punctuation)")
    if len(synced) < 4:
        fail("these lyrics are empty or too short (fewer than 4 lines)")
align_text = [t for _, t in synced]   # what Whisper reads (original script)
origs = [None] * len(synced)          # original line shown above the romaji
from romanize import script_of, SCRIPTS, SCRIPT_RE, is_rtl, romanize_generic, sound_key  # noqa: E402
# the language each script is most often sung in, until Whisper says which it is
SCRIPT_LANG = {"cyrillic": "ru", "greek": "el", "devanagari": "hi", "bengali": "bn", "gurmukhi": "pa", "gujarati": "gu",
               "tamil": "ta", "telugu": "te", "kannada": "kn", "malayalam": "ml", "sinhala": "si", "thai": "th", "lao": "lo",
               "khmer": "km", "myanmar": "my", "georgian": "ka", "armenian": "hy", "ethiopic": "am", "hebrew": "he", "arabic": "ar"}
# English words vs romaji: which a Latin-script upload is (both are Latin letters)
EN = set("the you i and my me is your it's i'm don't can't of in it love all that this what with be are we they "
         "was for on so just know never can will".split())
_en = lambda x: (lambda t: sum(w in EN for w in t) / len(t) if t else 0.0)(re.findall(r"[a-z']+", x.lower()))
ROMAJI_HINT = set("wa wo ni ga kimi boku watashi naka kokoro nai desu dake kara made".split())
_rj = lambda x: (lambda t: sum(w in ROMAJI_HINT for w in t) / len(t) if t else 0.0)(re.findall(r"[a-z']+", x.lower()))
ALIGN_AS = {}  # line index -> spellings for the aligner, when they differ from what's shown (Cantonese)
SCRIPT = script_of([t for _, t in synced])
if any(KANA.search(t) for _, t in synced):
    # Japanese: automatic romaji (cutlet + MeCab), the Japanese line stays on screen above it
    import cutlet  # noqa: E402
    kat = cutlet.Cutlet()
    kat.use_foreign_spelling = False  # the sung reading ("aidoru"), which is also what the aligner hears
    # lines without Japanese (English parts, already-romaji lines) stay as they are and get no line above
    origs = [t if CJK.search(t) else None for _, t in synced]
    # a Japanese song with Korean lines (a JA/KO duet): cutlet turns Hangul into "?", so those lines are romanized as
    # Korean (pronounced), still with the original line above
    from romanize import romanize_korean as _rk_
    _hangul = re.compile(r"[\uac00-\ud7a3]")
    _rom = lambda x: _rk_(x) if _hangul.search(x) and not KANA.search(x) else kat.romaji(x)
    synced = [(t, hand_romaji[k] if k in hand_romaji else
               (re.sub(r"\s+", " ", _rom(x)).strip() or x) if CJK.search(x) else x)
              for k, (t, x) in enumerate(synced)]
    lang = "ja"
    auto_n = sum(1 for k in range(len(synced)) if k not in hand_romaji and CJK.search(origs[k] or ""))
    say("info", "Japanese lyrics: " + ("hand-made romaji from the lyrics" if not auto_n else
             f"automatic romaji for {auto_n} lines" + (f", hand-made for {len(hand_romaji)}" if hand_romaji else "")) + ", Japanese shown above")
elif SCRIPT in ("ko", "zh"):
    # Korean: pronounced romanization (sound changes applied); Mandarin: pinyin, one syllable per character.
    # The original line stays on screen above.
    from romanize import romanize_korean, romanize_mandarin
    conv = romanize_korean if SCRIPT == "ko" else romanize_mandarin
    origs = [t if CJK.search(t) else None for _, t in synced]
    synced = [(t, hand_romaji[k] if k in hand_romaji else (re.sub(r"\s+", " ", conv(x)).strip() or x) if CJK.search(x) else x)
              for k, (t, x) in enumerate(synced)]
    lang = SCRIPT
    say("info", ("Korean lyrics: romanized as pronounced" if SCRIPT == "ko" else "Chinese lyrics: pinyin (Mandarin)")
        + ", original shown above")
elif SCRIPT in SCRIPTS:
    # other scripts: romanized word by word (uroman; PyThaiNLP splits and romanizes Thai), the original line above;
    # Arabic and Hebrew are shown as written, words lighting up right to left (their romanization drops the vowels)
    _sre = SCRIPT_RE[SCRIPT]
    lang = SCRIPT_LANG.get(SCRIPT, "en")  # until the sung language is detected (Cyrillic: Russian, Ukrainian…)
    if is_rtl(SCRIPT):
        say("info", f"{SCRIPTS[SCRIPT][1]} lyrics: shown as written, words light up right to left")
    else:
        origs = [t if _sre.search(t) else None for _, t in synced]
        synced = [(t, hand_romaji[k] if k in hand_romaji else (re.sub(r"\s+", " ", romanize_generic(x, SCRIPT)).strip() or x)
                   if _sre.search(x) else x) for k, (t, x) in enumerate(synced)]
        say("info", f"{SCRIPTS[SCRIPT][1]} lyrics: romanized, original shown above")
elif source == "karamoe":
    # kara.moe is mostly anime songs (romaji), but it has English songs too: those are listened to in English
    # (Footloose, 2026-11-22: heard "in Japanese", only its first verse was recognised and the timing fell apart).
    # A language set on the song wins.
    lang = job.get("lang") or ("en" if videocheck.lyrics_language([t for _, t in synced]) == "en" else "ja")
    align_text = [t for _, t in synced]
# romaji lyrics sometimes carry an English translation in brackets ("Yoru no nioi ni (I'll spend all thirty
# nights)"): drop those, but only in songs whose own lyrics aren't English (in English songs, brackets are
# usually backing vocals)
_romanized = SCRIPT != "latin" or _rj(" ".join(t for _, t in synced)) > 0.05  # romaji uploads (not e.g. Spanish)
if _romanized and _en(" ".join(re.sub(r"\([^)]*\)", " ", t) for _, t in synced)) < 0.05:
    def _strip(t):
        out = re.sub(r"\s*\(([^)]*)\)", lambda m: "" if len(m.group(1).split()) >= 3 and _en(m.group(1)) >= 0.2 else m.group(0), t)
        return out.strip() or t
    stripped = [(x, _strip(t)) for x, t in synced]
    if sum(a != b for (_, a), (_, b) in zip(synced, stripped)):
        say("info", f"removed English translations in brackets from {sum(a != b for (_, a), (_, b) in zip(synced, stripped))} lines")
        synced = stripped
        if not any(origs):
            align_text = [t for _, t in synced]
letters = [c for _, t in synced for c in t if c.isalpha()]
if not is_rtl(SCRIPT) and letters and sum(unicodedata.name(c, "").startswith("LATIN") for c in letters) / len(letters) < 0.85:
    fail("these lyrics are in a script the studio can't read yet")
say("info", f"{len(synced)} lines" + (" (no timing: they'll be placed by listening)" if untimed else " with timing"))

# Backing vocals in brackets, sung over or between the lead: a line that is all brackets ("(What are you waiting for?
# Bury me, bury me)") or a bracketed phrase of 3+ words inside a line comes out of the lead lines before timing, so
# the lead is timed on its own words; each phrase is placed by itself afterwards, free to overlap the lead.
# Short ad-libs ("(yeah)", "(oh)") stay in their line. Lines with an original-script line above are left alone.
backs = []  # {"lead": index of its lead line in synced, "text": "(...)", "whole": the whole lyric line, "t": its time}
_ks, _ka, _ko = [], [], []
for (t_, x_), al_, og_ in zip(synced, align_text, origs):
    w_ = x_.split()
    if og_ is None and len(w_) >= 2 and x_.count("(") == 1 and w_[0].startswith("(") \
            and w_[-1].rstrip(",.!?;:'\"").endswith(")") and _ks:
        backs.append({"lead": len(_ks) - 1, "text": x_, "whole": True, "t": t_})
        continue
    if og_ is None:
        long_g = [g_ for g_ in re.findall(r"\([^()]*\)", x_) if len(g_.split()) >= 3]
        lead_ = x_
        for g_ in long_g:
            lead_ = lead_.replace(g_, " ")
        lead_ = re.sub(r"\s+", " ", lead_).strip(" ,")
        if long_g and len(lead_.split()) >= 2:
            backs += [{"lead": len(_ks), "text": g_, "whole": False, "t": t_} for g_ in long_g]
            x_ = al_ = lead_
    _ks.append((t_, x_)); _ka.append(al_); _ko.append(og_)
if backs:
    synced, align_text, origs = _ks, _ka, _ko
    say("info", f"{len(backs)} backing-vocal phrase{'s' if len(backs) != 1 else ''} in brackets: timed separately from the lead")

# 2. video (H.264 so players and browsers play it as it is)
say("step", "download")
if not os.path.exists(f"{w}.mp4"):
    run(f"{BIN}/yt-dlp", "--js-runtimes", "node", "-q", "--no-playlist", "--no-progress",
        "-f", "bv*[vcodec^=avc1][height<=1080]+ba[ext=m4a]/bv*[vcodec^=avc1]+ba/b[ext=mp4]",
        "--merge-output-format", "mp4", "-o", f"{w}.mp4", "--", f"https://www.youtube.com/watch?v={yt}")
vinfo = run("ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_name,width,height",
            "-of", "csv=p=0", f"{w}.mp4").strip()
duration = float(run("ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", f"{w}.mp4"))
say("info", f"video {vinfo}, {duration:.0f}s")

# 3. separation (cached)
say("step", "separate")
vocals, inst = f"{WORK}/{yt}-vocals.wav", f"{WORK}/{yt}-inst.wav"
if not (os.path.exists(vocals) and os.path.exists(inst)):
    gpuwatch.gate("removing the vocals", "separate")
    run("ffmpeg", "-v", "error", "-y", "-i", f"{w}.mp4", "-map", "0:a:0", "-ac", "2", "-ar", "44100", f"{w}.wav")
    from audio_separator.separator import Separator
    sep = Separator(model_file_dir=MODELS, output_dir=WORK, output_format="WAV")
    sep.load_model(SEP_MODEL)
    # The separator cleans up the names it's given (a video id like "_2hwblQ_I20" or "Uj6jsBb__8I" lost underscores,
    # and the tracks were then never found), so it writes to plain names that are renamed afterwards.
    tmp_ = f"sep{os.getpid()}"
    sep.separate(f"{w}.wav", {"Vocals": f"{tmp_}-vocals", "Instrumental": f"{tmp_}-inst"})
    os.replace(f"{WORK}/{tmp_}-vocals.wav", vocals)
    os.replace(f"{WORK}/{tmp_}-inst.wav", inst)
    del sep
    os.remove(f"{w}.wav")
    peak("separate")
# 3b. "Keep backing vocals" (the song's switch, job["keep_backing"]): a karaoke model splits the separated vocals into the
# lead and the backing voices (cached per model). The music gets the backing back (choirs, "aah"s, harmonies stay); the
# guide vocals are the lead only. The lyrics are still timed on the whole vocal track, as without it.
# Swaps (job["voice_swaps"]: [[start, end], ...] in the original video's time): where the model took the wrong voice for
# the lead (a singer layered over himself), the two trade places: the music keeps the "lead" track there and the guide
# vocals (what the singer sings) get the "backing" one; 0.15 s fades at each edge.
inst_out, voc_out, backing_kept, swaps_used = inst, vocals, False, []
if job.get("keep_backing"):
    import hashlib  # noqa: E402
    _tag = hashlib.sha1(C.BACKING_MODEL.encode()).hexdigest()[:8]
    lead, backing, inst_bk = f"{WORK}/{yt}-lead.{_tag}.wav", f"{WORK}/{yt}-backing.{_tag}.wav", f"{WORK}/{yt}-inst-backing.{_tag}.wav"
    if not (os.path.exists(lead) and os.path.exists(backing)):
        gpuwatch.gate("splitting the backing vocals", "backing")
        say("info", "splitting the backing vocals from the lead")
        from audio_separator.separator import Separator
        sep = Separator(model_file_dir=MODELS, output_dir=WORK, output_format="WAV")
        sep.load_model(C.BACKING_MODEL)
        tmp_ = f"bk{os.getpid()}"
        sep.separate(vocals, {"Vocals": f"{tmp_}-lead", "Instrumental": f"{tmp_}-backing"})
        os.replace(f"{WORK}/{tmp_}-lead.wav", lead)
        os.replace(f"{WORK}/{tmp_}-backing.wav", backing)
        del sep
        peak("backing")
    swaps_used = sorted([round(float(a), 2), round(float(b), 2)] for a, b in (job.get("voice_swaps") or [])
                        if isinstance(a, (int, float)) and isinstance(b, (int, float)) and b - a >= 0.3)
    if swaps_used:
        _sw = hashlib.sha1(json.dumps(swaps_used).encode()).hexdigest()[:8]
        inst_bk, guide = f"{WORK}/{yt}-inst-backing.{_tag}.{_sw}.wav", f"{WORK}/{yt}-guide.{_tag}.{_sw}.wav"
        F_ = 0.15
        s_ = "+".join(f"min(clip((t-{a:.2f})/{F_},0,1),clip(({b:.2f}-t)/{F_},0,1))" for a, b in swaps_used)
        s_ = f"min(1,{s_})"   # (ranges don't overlap after the app's checks; min keeps it 0..1 anyway)
        if not os.path.exists(inst_bk):
            run("ffmpeg", "-v", "error", "-y", "-i", inst, "-i", backing, "-i", lead, "-filter_complex",
                f"[1:a]volume='1-({s_})':eval=frame[bk];[2:a]volume='{s_}':eval=frame[ld];"
                "[0:a][bk][ld]amix=inputs=3:duration=longest:normalize=0", "-c:a", "pcm_f32le", f"{inst_bk}.tmp.wav")
            os.replace(f"{inst_bk}.tmp.wav", inst_bk)
        if not os.path.exists(guide):
            run("ffmpeg", "-v", "error", "-y", "-i", lead, "-i", backing, "-filter_complex",
                f"[0:a]volume='1-({s_})':eval=frame[ld];[1:a]volume='{s_}':eval=frame[bk];"
                "[ld][bk]amix=inputs=2:duration=longest:normalize=0", "-c:a", "pcm_f32le", f"{guide}.tmp.wav")
            os.replace(f"{guide}.tmp.wav", guide)
        lead = guide
        say("info", "voices swapped at " + ", ".join(f"{a:.0f}-{b:.0f}s" for a, b in swaps_used))
    elif not os.path.exists(inst_bk):
        # float samples: the music and the backing together never clip before the AAC encode
        run("ffmpeg", "-v", "error", "-y", "-i", inst, "-i", backing, "-filter_complex", "amix=inputs=2:duration=longest:normalize=0",
            "-c:a", "pcm_f32le", f"{inst_bk}.tmp.wav")
        os.replace(f"{inst_bk}.tmp.wav", inst_bk)
    inst_out, voc_out, backing_kept = inst_bk, lead, True
    say("info", "backing vocals kept in the music (only the lead singer is taken out)")
import gc, torch  # noqa: E402
DEV = gpu.device(cpu_ok=False)  # cuda on NVIDIA (and AMD ROCm builds of PyTorch); see gpu.py
gc.collect(); gpu.empty_cache(DEV)

# 4. alignment
# Meanwhile, in its own process (CPU and network, so it runs alongside Whisper on the GPU): find the album recording
# and map the video's timeline onto it — skits, scenes and cuts found by matching the music (albumsync.py).
album_proc = None
ALBUM = {"state": "skipped", "why": "lyrics from kara.moe carry no album timing" if source == "karamoe" else
         "lyrics without timestamps" if untimed else "fewer than 4 lyric lines" if len(synced) < 4 else None}
if ALBUM["why"]:
    say("info", f"album recording not looked for: {ALBUM['why']}")
if source != "karamoe" and not untimed and len(synced) >= 4:
    try:
        album_proc = subprocess.Popen([sys.executable, "-I", os.path.join(os.path.dirname(os.path.abspath(__file__)), "albumsync.py"),
                                       f"{w}.mp4", job.get("artist") or "", job.get("title") or "", str(album_dur or 0),
                                       str(synced[-1][0]), WORK, f"{BIN}/yt-dlp", yt],
                                      stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env=C.tool_env())
    except Exception:
        album_proc = None
say("step", "align")
import numpy as np, stable_whisper  # noqa: E402
_WM = {}


def wmodel():
    """Whisper, loaded the first time it's needed (a resumed song may have everything it would say already)."""
    if "m" not in _WM:
        gpuwatch.gate("listening to the vocals (Whisper)", "whisper")
        _WM["m"] = stable_whisper.load_model(C.WHISPER_MODEL, device=DEV)
    return _WM["m"]


audio = stable_whisper.audio.load_audio(vocals)  # 16 kHz mono
AUDIO_ID = [os.path.basename(vocals), os.path.getsize(vocals), int(os.path.getmtime(vocals)), len(audio)]
SUNG = None  # the language Whisper hears in the singing (set when the lyrics' script leaves it open)
_txt = " ".join(t for _, t in synced)
_accented = sum(1 for c in _txt if c.isalpha() and not c.isascii()) / max(1, sum(c.isalpha() for c in _txt))
# Taken for English without listening only when enough words are clearly English. German, Dutch, French, Spanish or Italian
# lyrics share short words with it ("in", "so", "was", "me"): thirteen such songs went for English, so Whisper wrote
# nonsense for them and most of their lines were marked. Measured 2026-12-21 on 524 songs: English lyrics have 8 % or
# more clearly English words, the others 3 % or less (but for songs that mix the two).
SHARED = set("i me is in it all be we was on so can will for".split())
ENGLISH_MIN = 0.06
_clearly_en = lambda x: (lambda t: sum(w in EN and w not in SHARED for w in t) / len(t) if t else 0.0)(re.findall(r"[a-z']+", x.lower()))
if SCRIPT == "zh" or SCRIPT in SCRIPTS or (SCRIPT == "latin" and (_clearly_en(_txt) < ENGLISH_MIN or _accented > 0.03)):
    # which language is actually sung? (the lyrics' letters can't tell Spanish from Portuguese, or Mandarin from Cantonese)
    # Only the languages the script allows are compared (Greek letters can't be Hindi; Chinese characters are Mandarin
    # or Cantonese), over three 30 s stretches of the song: one stretch alone can be instrumental or misheard.
    ALLOWED = {"zh": ["zh", "yue"], "cyrillic": ["ru", "uk", "be", "bg", "sr", "mk", "kk", "mn", "tg", "ky", "tt", "ba"],
               "arabic": ["ar", "fa", "ur", "ps", "sd"], "devanagari": ["hi", "mr", "ne", "sa"], "bengali": ["bn", "as"]}
    allowed = ALLOWED.get(SCRIPT) or ([SCRIPT_LANG[SCRIPT]] if SCRIPT in SCRIPT_LANG else None)
    det = None

    def _votes():
        import whisper as _wh
        votes = {}
        for frac in (0.3, 0.5, 0.7):
            c_ = int(len(audio) * frac)
            seg_ = _wh.pad_or_trim(audio[max(0, c_ - 15 * SR):c_ + 15 * SR])
            mel_ = _wh.log_mel_spectrogram(seg_, n_mels=wmodel().dims.n_mels).to(wmodel().device)
            _, probs_ = wmodel().detect_language(mel_)
            for k_, p_ in probs_.items():
                votes[k_] = votes.get(k_, 0.0) + float(p_)
        return votes
    try:
        votes = MEMO.get("detect", AUDIO_ID, _votes)
        pool = allowed or list(votes)
        det = max(pool, key=lambda k_: votes.get(k_, 0.0)) if votes else None
        if allowed and len(allowed) == 1:
            det = allowed[0]
    except Exception as e:
        no_oom(e)
        try:
            mid = len(audio) // 2
            det = wmodel().transcribe(audio[max(0, mid - 15 * SR):mid + 15 * SR], language=None, vad=True, verbose=None).language
        except Exception as e2:
            no_oom(e2)
            det = None
    if SCRIPT == "zh":
        # Mandarin or Cantonese? Whisper can't tell (it gives Cantonese under 1.5 % even on Cantonese songs, and
        # writes the same characters either way), and neither can the aligner. So: Cantonese when the job says so
        # (the song page has a Pinyin/Jyutping switch) or when the lyrics are written in spoken Cantonese.
        _txt_zh = "".join(o for o in origs if o)
        det = "yue" if job.get("lang") == "yue" or job.get("lang") != "zh" and sum(_txt_zh.count(c_) for c_ in "唔嘅咗冇喺佢哋啲嚟乜嘢") >= 3 else "zh"
    if SCRIPT == "zh" and det == "yue":
        # the aligner was trained on uroman spellings, which are Mandarin-style for Chinese characters in any dialect:
        # it keeps hearing the lines as pinyin, while the screen shows jyutping
        ALIGN_AS.update({k: x.split() for k, (t, x) in enumerate(synced) if origs[k]})
        # Cantonese: jyutping instead of pinyin (the Chinese characters are the same, the sounds aren't)
        from romanize import romanize_cantonese
        synced = [(t, hand_romaji[k] if k in hand_romaji else (re.sub(r"\s+", " ", romanize_cantonese(origs[k])).strip() or x)
                   if origs[k] else x) for k, (t, x) in enumerate(synced)]
        lang = "yue"
        say("info", "Cantonese: jyutping instead of pinyin")
    if SCRIPT in SCRIPTS and det and (allowed is None or det in allowed):
        lang = det  # which language this script is sung in (Cyrillic: Russian, Ukrainian, Serbian…)
    if SCRIPT == "latin" and det and det not in ("ja", "ko", "zh", "yue"):
        lang = det
    say("info", f"sung language: {det or 'unknown'}")
    SUNG = det
# a language set on the song by hand wins over detection for Latin-script lyrics (detection can hear a spoken intro
# or a crowd: Croatian "Cesarica" was heard as English)
if SCRIPT == "latin" and job.get("lang") and job["lang"] not in ("ja", "ko", "zh", "yue") and lang != job["lang"]:
    lang = job["lang"]
    say("info", f"language set on the song: {lang}")
# Mostly-English songs with a Japanese/Korean/Chinese chorus (Fear, and Loathing in Las Vegas: 48 English lines, 5
# Japanese): Whisper listens in English. Told "Japanese", it hears nothing in the English verses, so they got no help
# from listening and drifted. The native lines keep their romaji and their original line on screen.
mixed = (lang in ("ja", "ko", "zh", "yue") or (SCRIPT in SCRIPTS and not is_rtl(SCRIPT))) and any(origs) \
    and sum(1 for o in origs if o) < 0.4 * len(origs)
wlang = "en" if mixed else lang
# Romanized lyrics of a song sung in Japanese, Korean or Chinese (romaji from LRCLIB, no original lines): told
# "English", Whisper writes nonsense for the whole song, and the check by ear then compares the lines with nonsense
# (a clean song showed 12 of 63 lines heard). So it listens in the language that is sung; linecheck romanizes what
# it hears the same way the lyrics are written. The word-by-word steps (lyrics check, transcription-first) are
# skipped for these songs: native-script words can't be matched word for word against romanized ones.
hear_lang = SUNG if (SCRIPT == "latin" and not any(origs) and SUNG in ("ja", "ko", "zh")) else wlang
if mixed:
    say("info", f"mostly English with {sum(1 for o in origs if o)} "
                f"{dict(ja='Japanese', ko='Korean', zh='Chinese', yue='Cantonese').get(lang) or SCRIPTS[SCRIPT][1]} lines: listening in English")


def _align():
    res = wmodel().align(audio, "\n".join(align_text), language=wlang, original_split=True)
    return [[(x.start, x.end) for x in s.words if x.word.strip()] for s in res.segments if s.words]


wsegs = [[tuple(x) for x in sg] for sg in MEMO.get("align", [AUDIO_ID, align_text, wlang], _align)]
heard_words = []
heard_spans = []  # the same words with start and end times (saved as heard.json for checking by ear)
listen_ja = lang == "ja" and not mixed and any(origs) and len(hand_romaji) < 0.8 * sum(1 for o in origs if o)
listen_latin = (SCRIPT == "latin" and not any(origs)) or mixed
listen_other = SCRIPT in SCRIPTS and not mixed
if True:  # every song is transcribed: the lyrics checks use it where they apply, and the lines to check are found by ear
    # what the singer actually sings. Japanese lyrics often write one word and sing another (幻 sung "yume");
    # crowd-sourced lyrics of any language drop or swap words. The AI checks compare this with the written line.
    try:
        # no voice-activity filter: it drops everything after a long non-singing scene (The Kill's video stopped being
        # transcribed at 224 s); each stretch is transcribed on its own so silence can't make it loop
        def _hear():
            tr = wmodel().transcribe(audio, language=hear_lang, word_timestamps=True, vad=False, verbose=None,
                                     condition_on_previous_text=False)
            return [[w.start, w.end, w.word] for sg in tr.segments for w in sg.words]
        _heard = MEMO.get("transcribe", [AUDIO_ID, hear_lang], _hear)
        heard_words = [((a_ + b_) / 2, w_) for a_, b_, w_ in _heard]
        heard_spans = [[round(a_, 2), round(b_, 2), w_] for a_, b_, w_ in _heard]
        if hear_lang != wlang:
            say("info", f"romanized lyrics, sung in {hear_lang}: listened in that language for the check by ear ({len(heard_spans)} words heard)")
            heard_words = []
        if listen_other and not is_rtl(SCRIPT):  # heard in the script: romanized the way the lyrics were (Thai split into words)
            heard_words = [(t_, pc_) for t_, w_ in heard_words
                           for pc_ in (romanize_generic(w_, SCRIPT).split() if SCRIPT_RE[SCRIPT].search(w_) else [w_])]
        if heard_words:
            say("info", f"listened to the vocals for the lyrics check ({len(heard_words)} words heard)")
    except Exception as e:
        no_oom(e)
        say("info", f"couldn't transcribe the vocals ({str(e)[:60]})")
if _WM:
    peak("whisper")
_WM.clear(); gc.collect(); gpu.empty_cache(DEV)
# Pitch (CREPE): which 10 ms frames of the vocals hold a sung note. A held last word ends where its note does, which
# loudness alone can't tell from a breath, a backing voice or separation leftovers in the gap after it.
VOICED = MELODY = None


def _voiced():
    import torchcrepe
    gpuwatch.gate("tracking the pitch", "pitch")
    _a = torch.from_numpy(audio).float().unsqueeze(0).to(DEV)
    _f0, _per = torchcrepe.predict(_a, SR, hop_length=SR // 100, fmin=65, fmax=1100, model="tiny", batch_size=4096,
                                   device=DEV, return_periodicity=True)
    v_ = (torchcrepe.filter.median(_per, 5)[0].float().cpu().numpy() > 0.45)
    f_ = _f0[0].float().cpu().numpy().astype(np.float16)    # the melody itself (f0, periodicity), for syllables below
    p_ = _per[0].float().cpu().numpy().astype(np.float16)
    del _a, _f0, _per; gpu.empty_cache(DEV)
    peak("pitch")
    # kept as text for resuming: the voiced frames (1 bit a frame), then f0 and periodicity (float16)
    return np.packbits(v_).tobytes().hex() + f":{len(v_)}:" + f_.tobytes().hex() + ":" + p_.tobytes().hex()


try:
    _vp = MEMO.get("pitch", AUDIO_ID, _voiced).split(":")
    VOICED = np.unpackbits(np.frombuffer(bytes.fromhex(_vp[0]), dtype=np.uint8))[:int(_vp[1])].astype(bool)
    if len(_vp) >= 4:   # (a cache kept before the melody was: no automatic syllables for this make)
        MELODY = (np.frombuffer(bytes.fromhex(_vp[2]), dtype=np.float16).astype(np.float32),
                  np.frombuffer(bytes.fromhex(_vp[3]), dtype=np.float16).astype(np.float32))
except Exception as e:
    no_oom(e)
    say("info", f"couldn't track the pitch ({str(e)[:60]}); held notes end by loudness")
# Where does the video's singing sit relative to LRCLIB's (album) timing? Candidates:
#  - Whisper: median and most common difference of line starts (repeated choruses can fool the median)
#  - vocal activity: slide all line starts over the vocal stem; best match of "singing right after a line
#    start, silence just before one that follows a pause"
# Each candidate is scored on the vocal stem; Whisper's is kept unless activity is clearly better.
if untimed:
    # no timestamps: Whisper's placement of each line on the vocals becomes the line's time (offset ~0); everything
    # after (word timing, the transcription check, timing jumps) works from there as for timed lyrics
    if len(wsegs) == len(synced):
        times = [sg[0][0] for sg in wsegs]
    else:  # shouldn't happen (one segment per line); spread the lines over the sung part instead
        t_a = wsegs[0][0][0] if wsegs else 0.0
        t_b = wsegs[-1][-1][1] if wsegs else len(audio) / SR
        times = [t_a + (t_b - t_a) * k / len(synced) for k in range(len(synced))]
    for k in range(1, len(times)):  # keep lines in order
        times[k] = max(times[k], times[k - 1] + 0.3)
    synced = [(tk, x) for tk, (_, x) in zip(times, synced)]
    say("info", f"the lyrics have no timing: placed {len(synced)} lines by listening")
if len(wsegs) == len(synced):
    diffs = np.array([s[0][0] - t for s, (t, _) in zip(wsegs, synced)])
else:
    n = min(len(wsegs), len(synced), 8)
    diffs = np.array([wsegs[i][0][0] - synced[i][0] for i in range(n)]) if n else np.array([0.0])
    say("info", f"whisper found {len(wsegs)} lines vs {len(synced)}; using the first {n}")
w_median = float(np.median(diffs))
bins = np.round(diffs * 4) / 4
vals, counts = np.unique(bins, return_counts=True)
top = vals[counts == counts.max()]
mode_bin = float(top[np.argmin(np.abs(top - w_median))])
w_mode = float(np.median(diffs[np.abs(diffs - mode_bin) <= 0.5]))

HOP = 0.05
_n = int(HOP * SR)
_r = np.sqrt((audio[: len(audio) // _n * _n].reshape(-1, _n) ** 2).mean(1))
_act = (_r > 0.3 * np.percentile(_r, 90)).astype(float)
_cs = np.concatenate([[0.0], np.cumsum(_act)])
_starts = np.array([t for t, _ in synced])


def _mean_act(a, b):
    a, b = int(round(a / HOP)), int(round(b / HOP))
    if b <= 0 or a >= len(_act):
        return 0.0
    a, b = max(a, 0), min(b, len(_act))
    return (_cs[b] - _cs[a]) / max(1, b - a)


def fit_offs(offs):
    """fit(), with one offset per line (for a timing that changes along the song)."""
    sc = 0.0
    for i, ti in enumerate(_starts):
        o_ = offs[i]
        nxt = _starts[i + 1] if i + 1 < len(_starts) else ti + 4
        sc += _mean_act(ti + o_, ti + o_ + min(2.0, nxt - ti))
        if i == 0 or ti - _starts[i - 1] > 3.5:
            sc -= _mean_act(ti + o_ - 0.8, ti + o_ - 0.15)
    return sc / len(_starts)


def fit(o):
    sc = 0.0
    for i, ti in enumerate(_starts):
        nxt = _starts[i + 1] if i + 1 < len(_starts) else ti + 4
        sc += _mean_act(ti + o, ti + o + min(2.0, nxt - ti))
        if i == 0 or ti - _starts[i - 1] > 3.5:
            sc -= _mean_act(ti + o - 0.8, ti + o - 0.15)
    return sc / len(_starts)


_span = len(audio) / SR
_grid = np.arange(-min(120.0, _starts[-1]), min(120.0, _span), 0.1)
_g = np.array([fit(o) for o in _grid])
_best = _grid[_g.argmax()]
_fine = np.arange(_best - 0.3, _best + 0.3, 0.02)
e_off = float(_fine[np.argmax([fit(o) for o in _fine])])
cands = {"whisper": w_median, "whisper-mode": w_mode, "activity": e_off}
scores = {k: fit(v) for k, v in cands.items()}
say("info", "offset candidates " + ", ".join(f"{k} {v:+.2f}s (activity fit {scores[k]:.2f})" for k, v in cands.items()))

import torchaudio  # noqa: E402
fa = torchaudio.pipelines.MMS_FA
gpuwatch.gate("timing the words", "words")
fa_model = fa.get_model(with_star=False).to(DEV)
tokenizer, aligner = fa.get_tokenizer(), fa.get_aligner()
VOCAL_RMS = float(np.sqrt(np.mean(audio ** 2)))
end_all = len(audio) / SR
import unicodedata  # noqa: E402


def align_at(off, only=None):
    """Place every line at LRCLIB time + off (one offset, or one per line) and align its words;
    returns (lines, skipped, fit score)."""
    offs = np.broadcast_to(np.asarray(off, dtype=float), (len(synced),))
    out_lines, skipped, total, per = [], [], 0.0, []
    for i, (t, text) in enumerate(synced):
        per.append(0.0)
        if only is not None and i not in only:  # (a quick look at some lines only, for fine-tuning a part)
            continue
        a = max(0.0, t + offs[i] - 0.3)
        b = (synced[i + 1][0] + offs[i + 1] - 0.05) if i + 1 < len(synced) else min(end_all, a + 12)
        if a >= end_all - 0.5:
            skipped.append(text); continue
        orig = text.split()
        b_al = min(b, a + 0.3 + max(3.0, 0.9 * len(orig) + 2.5))
        b_al = max(b_al, a + 0.3 + len(re.sub(r"[^a-z]", "", text.lower())) / 22)  # fast rap: ~22 letters a second max
        clip = audio[int(a * SR):int(b_al * SR)]
        if len(clip) == 0 or float(np.sqrt(np.mean(clip ** 2))) < 0.08 * VOCAL_RMS:
            skipped.append(text); continue
        norm = [sound_key(x) for x in (ALIGN_AS[i] if len(ALIGN_AS.get(i, ())) == len(orig) else orig)]
        keep = [k for k, x in enumerate(norm) if x]
        words = []
        try:
            with torch.inference_mode():
                em, _ = fa_model(torch.from_numpy(clip).float().unsqueeze(0).to(DEV))
            spans = aligner(em[0], tokenizer([norm[k] for k in keep]))
            fps = len(clip) / SR / em.size(1)
            words = [[a + sp[0].start * fps, a + sp[-1].end * fps, orig[k]] for k, sp in zip(keep, spans)]
            per[-1] = float(np.mean([np.mean([x.score for x in sp]) for sp in spans])) if spans else 0.0
            total += per[-1]
            # words without letters (e.g. "&") ride along with the previous word
            if len(keep) != len(orig) and words:
                full, wi = [], 0
                for k, x in enumerate(orig):
                    if k in keep:
                        full.append(words[wi]); wi += 1
                    elif full:
                        full[-1][2] += " " + x
                words = full
        except Exception as e:
            no_oom(e)
            say("info", f"line {i + 1}: aligner failed ({str(e)[:80]}); words spread evenly")
        if not words:
            step = max(0.2, (b_al - a - 0.3) / len(orig))
            words = [[a + 0.3 + k * step, a + 0.3 + (k + 1) * step, x] for k, x in enumerate(orig)]
        # the last word is often a held note: end it where the singing actually stops
        s0, s1 = int(words[-1][0] * SR), int(b * SR)
        seg = audio[s0:s1]
        if len(seg) > SR // 10:
            held = None
            if VOICED is not None:  # follow the note: voiced frames from the last word on, until 0.12 s without one
                f0_, f1_ = int(words[-1][0] * 100), min(len(VOICED), int(b * 100))
                last_, gap_ = None, 0
                for k_ in range(f0_, f1_):
                    if VOICED[k_]:
                        last_, gap_ = k_, 0
                    elif last_ is not None:
                        gap_ += 1
                        if gap_ > 12:
                            break
                if last_ is not None:
                    held = (last_ + 1) / 100 + 0.05
            if held is None:  # no pitch: the last loud moment before the next line
                fr = SR // 50
                rms = np.sqrt(np.mean(seg[: len(seg) // fr * fr].reshape(-1, fr) ** 2, axis=1))
                loud = np.nonzero(rms > max(rms.max() * 0.12, 0.2 * VOCAL_RMS, 1e-4))[0]
                if len(loud):
                    held = words[-1][0] + (loud[-1] + 1) * fr / SR
            if held is not None:
                words[-1][1] = max(words[-1][1], min(held, words[-1][1] + 5.0, b))
        out_lines.append({"words": [[round(x, 3), round(y, 3), z] for x, y, z in words], "orig": origs[i], "fit": per[-1], "_i": i})
    return out_lines, skipped, total / len(synced), per


# judge each offset candidate by how well the words actually fit the vocals (skipped lines count as 0)
tried = {}
for name in ("whisper", "whisper-mode", "activity"):
    v = cands[name]
    if any(abs(v - cands[n]) < 0.25 for n in tried):
        continue
    tried[name] = align_at(v)
fit_words = {n: r[2] for n, r in tried.items()}
best = max(fit_words.values())
pick = next(n for n in tried if fit_words[n] >= best - 0.01)  # near-tie: keep the earlier (Whisper) candidate
off = cands[pick]
out_lines, skipped = tried[pick][0], tried[pick][1]
say("info", "word fit " + ", ".join(f"{n} {cands[n]:+.2f}s = {fit_words[n]:.3f}" for n in tried))
say("info", f"video offset vs album timing {off:+.2f}s ({pick})")
# Music videos sometimes stop the song for a scene, or cut part of it: from there on, the album timing shifts by
# that much. Score every line at every offset near the chosen one (vocal activity), then find the best piecewise-
# constant path (Viterbi): changing offset costs a penalty and must be a real jump (>= 2 s), each part >= 4 lines.
# The result is kept only if the words then fit the vocals better than with one offset (the same judge as above).
off_first = off_last = off  # the offset at the song's start and end (they differ when the video's timing jumps)
cur_fit = fit_words[pick]  # word fit of the timing in use; later methods must beat it
scenes = []  # video times where a part with a later offset starts (the song was stopped for a scene before it)
talk_times = []  # video times of heard words that aren't lyrics (set by the transcription matching below)
_raw = None  # each line's own heard shift (set by the transcription matching)
TRANSCRIPT_FOUND = 0.0  # share of the lyric lines found in the transcription (0: no transcription to compare with)

# The album map (if one was found): each line goes where the album says, plus one small shift for how LRCLIB's
# timestamps sit against the album recording (they are often a second or so off it). Used unless its words fit the
# vocals clearly worse than the timing found above; then the timing-jump search below isn't needed.
album_used = False
if album_proc is not None:
    try:
        _aout, _ = album_proc.communicate(timeout=300)
    except Exception:
        album_proc.kill(); _aout = ""
    _segs = None
    ALBUM = {"state": "none"}
    for _ln in (_aout or "").splitlines():
        if _ln.startswith("@say "):
            say("info", _ln[5:])
        elif _ln.startswith("@segs "):
            _segs = json.loads(_ln[6:])
    if _segs:
        ALBUM = {"state": "found", "parts": len(_segs)}
        import albumsync  # noqa: E402
        _aoffs = lambda c_: np.array([c_ + albumsync.seg_off(_segs, t_ + c_) for t_, _ in synced])
        _byact = sorted(((fit_offs(_aoffs(c_)), c_) for c_ in np.arange(-3.0, 3.01, 0.25)), reverse=True)[:3]
        _abest = None
        for _, c_ in _byact:
            _ar = align_at(_aoffs(c_))
            if not _abest or _ar[2] > _abest[0][2]:
                _abest = (_ar, float(c_))
        _ar, _c = _abest
        # lines near a part boundary (a scene or cut): try both parts' offsets, keep the one the words fit better
        _bounds = [s_["a0"] for s_ in _segs[1:]]
        _o = _aoffs(_c)
        _fixed = 0
        for i_, (t_, _) in enumerate(synced):
            near_ = [b_ for b_ in _bounds if abs(t_ + _c - b_) < 4.0]
            if not near_:
                continue
            k_ = next(k for k, s_ in enumerate(_segs) if abs(s_["a0"] - near_[0]) < 1e-6)
            alts_ = {_c + _segs[k_ - 1]["off"], _c + _segs[k_]["off"]}
            fits_ = {}
            for o_ in alts_:
                tr_ = _o.copy(); tr_[i_] = o_
                fits_[o_] = align_at(tr_, only={i_})[3][i_]
            o_best = max(fits_, key=fits_.get)
            if abs(o_best - _o[i_]) > 0.01:
                _o[i_] = o_best; _fixed += 1
        if _fixed:
            _ar = align_at(_o)
            say("info", f"album map: {_fixed} line{'s' if _fixed != 1 else ''} next to a scene or cut moved to the other side")
        _aoffs_final = _o
        say("info", f"album map: lyrics sit {_c:+.2f}s off the album; word fit {_ar[2]:.3f} vs {cur_fit:.3f}")
        if _ar[2] >= cur_fit - 0.01:
            _o = _aoffs_final
            out_lines, skipped, cur_fit = _ar[0], _ar[1], _ar[2]
            off_first, off_last = float(_o[0]), float(_o[-1])
            album_dur = float(_segs[-1]["a1"])  # the real album length (LRCLIB's can be wrong)
            scenes = [s_["a0"] + s_["off"] + _c for k_, s_ in enumerate(_segs) if k_ and s_["off"] > _segs[k_ - 1]["off"] + 1.0]
            album_used = True
            ALBUM = {"state": "used", "parts": len(_segs)}
            say("info", "using the album map for the timing" + (f" ({len(_segs)} parts: " + ", ".join(f"{s_['off'] + _c:+.1f}s" for s_ in _segs) + ")" if len(_segs) > 1 else ""))
STEP, JUMP, PENALTY = 0.25, 2.0, 2.0
grid = off + np.arange(-60.0, 60.0 + STEP / 2, STEP)
n_l = len(_starts)
S = np.zeros((n_l, len(grid)))
for i, ti in enumerate(_starts):
    nxt = _starts[i + 1] if i + 1 < n_l else ti + 4
    S[i] = [_mean_act(ti + o, ti + o + min(2.0, nxt - ti)) for o in grid]
    if i == 0 or ti - _starts[i - 1] > 3.5:
        S[i] -= [_mean_act(ti + o - 0.8, ti + o - 0.15) for o in grid]
far = int(round(JUMP / STEP))
dp, back = S[0].copy(), np.zeros((n_l, len(grid)), dtype=int)
G = len(grid); idx = np.arange(G)
for i in range(1, n_l):
    # best earlier state at least `far` bins below / above each state (running max with its position)
    pre_v, pre_i = np.maximum.accumulate(dp), np.zeros(G, dtype=int)
    suf_v, suf_i = np.maximum.accumulate(dp[::-1])[::-1], np.zeros(G, dtype=int)
    for k in range(1, G):
        pre_i[k] = k if dp[k] > pre_v[k - 1] else pre_i[k - 1]
    suf_i[G - 1] = G - 1
    for k in range(G - 2, -1, -1):
        suf_i[k] = k if dp[k] >= suf_v[k + 1] else suf_i[k + 1]
    lo, hi = idx - far, idx + far
    from_lo = np.where(lo >= 0, pre_v[np.clip(lo, 0, G - 1)], -1e9)
    from_hi = np.where(hi < G, suf_v[np.clip(hi, 0, G - 1)], -1e9)
    jump = np.maximum(from_lo, from_hi) - PENALTY
    src = np.where(from_lo >= from_hi, pre_i[np.clip(lo, 0, G - 1)], suf_i[np.clip(hi, 0, G - 1)])
    take = jump > dp
    back[i] = np.where(take, src, idx)
    dp = S[i] + np.maximum(dp, jump)
path = [int(np.argmax(dp))]
for i in range(n_l - 1, 0, -1):
    path.append(int(back[i][path[-1]]))
path = path[::-1]
# candidate offsets: the chosen one plus each part of that path (fine-tuned); now judge them by the words
def _line_act(i, x):
    nxt = _starts[i + 1] if i + 1 < n_l else _starts[i] + 4
    return _mean_act(_starts[i] + x, _starts[i] + x + min(2.0, nxt - _starts[i]))


MAX_C = 8
cands_o = [off]
path_c = []  # the activity path's offsets (coarse: they join after the transcription's)
for g in dict.fromkeys(path):
    o = float(grid[g])
    mine = [i for i, h in enumerate(path) if abs(float(grid[h]) - o) < STEP / 2]  # fine-tune on its own lines
    fine = np.arange(o - 0.3, o + 0.3, 0.02)
    path_c.append(float(fine[int(np.argmax([np.mean([_line_act(i, x) for i in mine]) for x in fine]))]))
# the most direct evidence: find the lyric lines in the free transcription of the vocals (Latin and Japanese songs)
# and see how far each sits from its album time; shifts several lines agree on become candidates too
if heard_words and (not any(origs) or mixed or listen_other):
    import difflib
    hw = [(t, re.sub(r"[^a-z']", "", x.lower())) for t, x in heard_words]
    hw = [x for x in hw if x[1]]
    hws = [x for _, x in hw]
    pairs = []
    for i, (t, text) in enumerate(synced):
        lw = [x for x in (re.sub(r"[^a-z']", "", y.lower()) for y in text.split()) if x]
        if len(lw) < 3:
            continue
        for j in range(len(hw) - len(lw) + 1):
            if difflib.SequenceMatcher(None, lw, hws[j:j + len(lw)]).ratio() >= 0.75:
                pairs.append((hw[j][0] - 0.2 - t, i))
    # densest shifts first: a 3 s window (lyric timestamps drift within a part), counted in distinct lines;
    # after taking one, drop everything within JUMP of it and look again
    pairs.sort()
    clusters, left = [], list(pairs)
    while left:
        xs = np.array([x for x, _ in left])
        sup = [len({i for x, i in left if abs(x - c) <= 1.5}) for c in xs]
        k = int(np.argmax(sup))
        grp = [x for x, _ in left if abs(x - xs[k]) <= 1.5]
        clusters.append((sup[k], float(np.median(grp))))
        left = [(x, i) for x, i in left if abs(x - clusters[-1][1]) >= JUMP]
        if sup[k] < 3:
            break
    for support, o in sorted(clusters, reverse=True):
        if len(cands_o) >= 5 or support < 3:
            break
        if abs(o - off) <= 120 and all(abs(o - c) >= JUMP for c in cands_o):
            cands_o.append(o)
for o in path_c:
    if len(cands_o) < MAX_C and all(abs(o - c) >= JUMP for c in cands_o):
        cands_o.append(o)
# the path above can overlook a section (a coarse signal, one global trade-off): also let every run of 6 lines
# propose the offset that suits it best, when that is clearly better for it than every candidate so far
W = 6
props = []
for a0 in range(0, max(1, n_l - W + 1), 2):
    m = S[a0:a0 + W].mean(0)
    g = int(np.argmax(m))
    have = max(m[int(np.argmin(np.abs(grid - c)))] for c in cands_o)
    props.append((m[g] - have, float(grid[g]), list(range(a0, min(n_l, a0 + W)))))
for gain, o, mine in sorted(props, reverse=True):
    if len(cands_o) >= MAX_C or gain < 0.25:
        break
    if all(abs(o - c) >= JUMP for c in cands_o):
        fine = np.arange(o - 0.3, o + 0.3, 0.02)
        cands_o.append(float(fine[int(np.argmax([np.mean([_line_act(i, x) for i in mine]) for x in fine]))]))
say("info", "timing candidates " + ", ".join(f"{o:+.1f}s" for o in cands_o))
if len(cands_o) > 1:
    runs = {o: (tried[pick] if o == off else align_at(o)) for o in cands_o[:MAX_C]}
    CO = list(runs)
    F = np.array([runs[o][3] for o in CO]).T  # lines x candidates: word fit of each line at each offset
    if os.environ.get("KARAOKE_DEBUG_FIT"):
        json.dump({"CO": CO, "F": F.tolist(), "starts": _starts.tolist()}, open(f"{job_dir}/fitdebug.json", "w"))
    # cost of a jump, in this song's own scale: rough vocals give every line a low fit (The Kill ~0.15), clean ones high
    WP = 2.5 * float(np.median(F.max(1)))
    dp2, back2 = F[0].copy(), np.zeros((n_l, len(CO)), dtype=int)
    for i in range(1, n_l):
        new, bk = np.zeros(len(CO)), np.zeros(len(CO), dtype=int)
        for c in range(len(CO)):
            best_v, best_k = dp2[c], c
            for k in range(len(CO)):
                ok = _starts[i] + CO[c] > _starts[i - 1] + CO[k] + 0.3  # lines stay in order
                if k != c and ok and dp2[k] - WP > best_v:
                    best_v, best_k = dp2[k] - WP, k
            new[c], bk[c] = F[i, c] + best_v, best_k
        dp2, back2[i] = new, bk
    p2 = [int(np.argmax(dp2))]
    for i in range(n_l - 1, 0, -1):
        p2.append(int(back2[i][p2[-1]]))
    p2 = p2[::-1]
    parts = []
    for i, c in enumerate(p2):
        if parts and p2[i - 1] == c:
            parts[-1][1] = i
        else:
            parts.append([i, i, CO[c]])
    if len(parts) > 1 and all(b - a + 1 >= 4 for a, b, _ in parts) and not album_used:
        offs = np.array([CO[c] for c in p2])
        # fine-tune each part's shift by its own lines (the candidates can be a few seconds off: The Kill's last part
        # needs +88 s, the nearest candidate was +92): within ±5 s, 1 s steps, then 0.25 s around the best
        for k_, (a_, b_, o_) in enumerate(parts):
            idx_ = set(range(a_, b_ + 1))
            def _pf(x_):
                tr_ = offs.copy(); tr_[a_:b_ + 1] = x_
                pp_ = align_at(tr_, only=idx_)[3]
                return float(np.mean([pp_[q_] for q_ in idx_]))
            coarse_ = {o_ + d_: _pf(o_ + d_) for d_ in np.arange(-5.0, 5.01, 1.0)}
            c0_ = max(coarse_, key=coarse_.get)
            fine_ = {c0_ + d_: _pf(c0_ + d_) for d_ in np.arange(-0.75, 0.76, 0.25)}
            f0_ = max(fine_, key=fine_.get)
            if fine_[f0_] > coarse_.get(o_, -1) + 0.005:
                offs[a_:b_ + 1] = f0_
                parts[k_][2] = float(f0_)
        pw = align_at(offs)
        desc = " | ".join(f"lines {a + 1}-{b + 1} {o:+.1f}s" for a, b, o in parts)
        if pw[2] > fit_words[pick] + 0.005:
            out_lines, skipped, cur_fit = pw[0], pw[1], pw[2]
            off_first, off_last = float(offs[0]), float(offs[-1])
            scenes = [_starts[a] + o for k, (a, b, o) in enumerate(parts) if k and o > parts[k - 1][2]]
            say("info", f"the video's timing jumps partway (a scene or a cut): {desc}; word fit {pw[2]:.3f} vs {fit_words[pick]:.3f}")
        else:
            say("info", f"a timing jump looked possible ({desc}) but fit the words no better; kept one offset")


# Transcription first: line the lyrics up with what Whisper heard, word by word and in order (like aligning two
# texts). Heard words that match no lyric are talking (a skit, a scene) or mishearings and are skipped cheaply; each
# lyric line that is clearly found gets an anchor "sung here". Lines Whisper missed take their neighbours' shift.
# The words are then timed inside those windows, and the result is kept only if it fits the vocals better than the
# timing found so far.
def _tw(x):
    return sound_key(x)


if heard_words and (not any(origs) or mixed or listen_other) and len(synced) >= 4:
    _hw = [(t, _tw(x)) for t, x in heard_words]
    _hw = [x for x in _hw if x[1]]
    _lw = [(_i, k, _tw(y)) for _i, (t, text) in enumerate(synced) if not (origs[_i] and mixed) for k, y in enumerate(text.split()) if _tw(y)]
    if os.environ.get("KARAOKE_DEBUG_FIT"):
        json.dump({"heard": _hw, "lyrics": _lw}, open(f"{job_dir}/hearddebug.json", "w"))
    if len(_hw) >= 10 and len(_lw) >= 10:
        _voc = {w: _n for _n, w in enumerate({x for _, _, x in _lw} | {x for _, x in _hw})}
        _la = np.array([_voc[x] for _, _, x in _lw]); _ha = np.array([_voc[x] for _, x in _hw])
        _lp = np.array([hash(x[:3]) for _, _, x in _lw]); _hp = np.array([hash(x[:3]) for _, x in _hw])
        _MATCH, _NEAR, _MISS, _GAP_L, _GAP_H = 2.0, 1.0, -1.0, -0.4, -0.2  # skipping heard words (talking) is cheap
        _n, _m = len(_lw), len(_hw)
        _H = np.zeros(_m + 1)  # semi-global: heard words before the first lyric cost nothing
        _ptr = np.zeros((_n + 1, _m + 1), dtype=np.int8)  # 1 diagonal, 2 lyric word unheard, 3 heard word skipped
        for _i in range(1, _n + 1):
            _sim = np.where(_ha == _la[_i - 1], _MATCH, np.where(_hp == _lp[_i - 1], _NEAR, _MISS))
            _dg = _H[:-1] + _sim
            _up = _H + _GAP_L
            _A = np.empty(_m + 1); _A[0] = _up[0]; _A[1:] = np.maximum(_dg, _up[1:])
            _src = np.empty(_m + 1, dtype=np.int8); _src[0] = 2; _src[1:] = np.where(_dg >= _up[1:], 1, 2)
            # left moves (skipping heard words) via a running max: best over k<=j of A[k] + _GAP_H*(j-k)
            _ix = np.arange(_m + 1)
            _rmax = np.maximum.accumulate(_A - _GAP_H * _ix) + _GAP_H * _ix
            _lft = _rmax > _A + 1e-9
            _H = np.where(_lft, _rmax, _A)
            _ptr[_i] = np.where(_lft, 3, _src)
        # trace back from the best end (heard words after the last lyric cost nothing)
        _i, _j = _n, int(np.argmax(_H))
        _pairs = []
        while _i > 0 and _j > 0:
            _p_ = _ptr[_i, _j]
            if _p_ == 1:
                if _ha[_j - 1] == _la[_i - 1] or _hp[_j - 1] == _lp[_i - 1]:
                    _pairs.append((_i - 1, _j - 1))
                _i, _j = _i - 1, _j - 1
            elif _p_ == 2:
                _i -= 1
            else:
                _j -= 1
        # heard words that matched no lyric: talking (a skit, an intro, a scene) or mishearings; where several of
        # them fall between lyric lines, the render keeps the video's own sound there
        # (only words that appear nowhere in the lyrics: a repeated chorus the lyrics left out is still singing)
        _matched = {_hj for _, _hj in _pairs}
        _vocab = {x for _, _, x in _lw} | {_tw(y) for bk in backs for y in bk["text"].split()}
        talk_times = [_hw[_hj][0] for _hj in range(len(_hw)) if _hj not in _matched and _hw[_hj][1] not in _vocab]
        _found = {}
        for _li, _hj in _pairs:
            _found.setdefault(_lw[_li][0], []).append((_lw[_li][1], _hw[_hj][0]))
        _nw = {}
        for i_, k_, _ in _lw:
            _nw[i_] = _nw.get(i_, 0) + 1
        _shift = np.full(n_l, np.nan)
        for i_, _got in _found.items():
            if len(_got) >= max(2, 0.4 * _nw[i_]):
                _t_i = synced[i_][0]
                # a line starts no later than its earliest heard word (words can be held for seconds: "Loooook in my
                # eyes"), so anchor on that word, allowing a quick 0.3 s for each unheard word before it
                _shift[i_] = float(min(_th - 0.15 - _kk * 0.3 for _kk, _th in _got)) - _t_i
        # an anchor that disagrees by > 2 s with both neighbours, which agree with each other, is a stray match
        for i_ in range(1, n_l - 1):
            a_, b_, c_ = _shift[i_ - 1], _shift[i_], _shift[i_ + 1]
            if not np.isnan(a_) and not np.isnan(b_) and not np.isnan(c_) and abs(a_ - c_) < 1.0 and abs(b_ - a_) > 2.0:
                _shift[i_] = np.nan
        _anch = int(np.sum(~np.isnan(_shift)))
        TRANSCRIPT_FOUND = _anch / max(1, n_l)
        _raw = _shift.copy()  # each heard line's own shift (NaN: not heard clearly), before filling in the rest
        if _anch >= max(4, 0.3 * n_l):
            _known = np.where(~np.isnan(_shift))[0]
            for i_ in range(n_l):  # lines Whisper missed: the shift of the nearest anchored line (in album time)
                if np.isnan(_shift[i_]):
                    _shift[i_] = _shift[_known[np.argmin(np.abs(_starts[_known] - _starts[i_]))]]
            for i_ in range(1, n_l):  # lines stay in order
                if _starts[i_] + _shift[i_] < _starts[i_ - 1] + _shift[i_ - 1] + 0.3:
                    _shift[i_] = _shift[i_ - 1]
            _used = {_hj for _, _hj in _pairs}
            _talk = sum(1 for j_ in range(len(_hw)) if j_ not in _used)
            _ta = align_at(_shift)
            say("info", f"transcription first: {_anch} of {n_l} lines found in what was heard, {_talk} heard words "
                        f"aren't lyrics (talking or mishearings); word fit {_ta[2]:.3f} vs {cur_fit:.3f}")
            if os.environ.get("KARAOKE_DEBUG_FIT"):
                save_lines(f"{job_dir}/words.transcription.json", _ta[0])
            if _ta[2] > cur_fit + 0.005:
                out_lines, skipped, cur_fit = _ta[0], _ta[1], _ta[2]
                off_first, off_last = float(_shift[0]), float(_shift[-1])
                scenes = [_starts[i_] + _shift[i_] for i_ in range(1, n_l) if _shift[i_] - _shift[i_ - 1] >= 2.0]
                say("info", "using the transcription's timing")
            else:
                # Transcription veto. Word fit can't see a line put on the wrong repeat of a chorus (the words fit there
                # too) or on the wrong side of a jump; the ORDER of the heard words can. Where heard lines agree on a
                # shift more than 3 s away from the timing in use, that timing is wrong there (Dance, Dance: its lyrics
                # entry jumps +44 → +52 → +67 s; the last part had been put at +44.7 s, 22 s early).
                _cur = {l["_i"]: l["words"][0][0] - synced[l["_i"]][0] for l in out_lines if l.get("_i") is not None}
                _new = np.array([_cur.get(i_, np.nan) for i_ in range(n_l)])
                _bad = [i_ for i_ in range(n_l) if not np.isnan(_raw[i_]) and i_ in _cur and abs(_cur[i_] - _raw[i_]) > 3.0]
                _runs, _run = [], []
                for i_ in _bad:  # runs of such lines (a gap of up to 2 lines allowed)
                    if _run and i_ - _run[-1] > 3:
                        _runs.append(_run); _run = []
                    _run.append(i_)
                if _run:
                    _runs.append(_run)
                _vfix = 0
                if os.environ.get("KARAOKE_DEBUG_FIT"):
                    json.dump({"raw": [None if np.isnan(x) else round(float(x), 2) for x in _raw],
                               "cur": [None if np.isnan(x) else round(float(x), 2) for x in _new], "bad": _bad, "runs": _runs},
                              open(f"{job_dir}/vetodebug.json", "w"))
                # a stretch can hold more than one shift (Dance, Dance's lyrics entry jumps again near the end: +67 s,
                # then +75 s): split it wherever the heard shift moves by more than 1.5 s, and judge each part alone
                _subs = []
                for r_ in _runs:
                    cur_ = [r_[0]]
                    for k_ in r_[1:]:
                        if abs(_raw[k_] - float(np.median(_raw[cur_]))) > 1.5 and len(cur_) >= 2 and \
                                (r_.index(k_) + 1 < len(r_) and abs(_raw[r_[r_.index(k_) + 1]] - _raw[k_]) <= 1.5):
                            _subs.append(cur_); cur_ = []
                        cur_.append(k_)
                    _subs.append(cur_)
                _runs = _subs
                for r_ in _runs:
                    v_ = _raw[r_]
                    med_ = float(np.median(v_))
                    core_ = [k_ for k_ in r_ if abs(_raw[k_] - med_) <= 1.5]  # one odd line mustn't void the stretch
                    if len(core_) >= 4 and len(core_) >= 0.7 * len(r_):
                        end_ = r_[-1]
                        while end_ + 1 < n_l and np.isnan(_raw[end_ + 1]):  # unheard lines after it follow it
                            end_ += 1
                        for k_ in range(r_[0], end_ + 1):
                            _new[k_] = _raw[k_] if k_ in core_ else med_
                        _vfix += end_ - r_[0] + 1
                    elif len(r_) <= 3:  # a line or a few at a part boundary: take the neighbour's shift if that's what it heard
                        for k_ in r_:
                            for nb_ in (k_ - 1, k_ + 1):
                                if 0 <= nb_ < n_l and nb_ not in r_ and not np.isnan(_new[nb_]) and abs(_new[nb_] - _raw[k_]) < 1.5:
                                    _new[k_] = _new[nb_]; _vfix += 1
                                    break
                            else:
                                # a lone line whose own timestamp is off (The Kill's last line, 4 s late): move it to where
                                # it's clearly heard (4+ words matched in order), if that keeps the lines in order
                                at_ = _starts[k_] + _raw[k_]
                                prev_ = _starts[k_ - 1] + _new[k_ - 1] if k_ > 0 and not np.isnan(_new[k_ - 1]) else -1e9
                                next_ = _starts[k_ + 1] + _new[k_ + 1] if k_ + 1 < n_l and not np.isnan(_new[k_ + 1]) else 1e9
                                if len(_found.get(k_, [])) >= 4 and prev_ + 0.3 < at_ < next_ - 0.3:
                                    _new[k_] = _raw[k_]; _vfix += 1
                if _vfix:
                    _kn = np.where(~np.isnan(_new))[0]
                    for i_ in range(n_l):  # lines not placed now: their nearest neighbour's shift
                        if np.isnan(_new[i_]) and len(_kn):
                            _new[i_] = _new[_kn[np.argmin(np.abs(_kn - i_))]]
                    for i_ in range(1, n_l):  # lines stay in order
                        if _starts[i_] + _new[i_] < _starts[i_ - 1] + _new[i_ - 1] + 0.3:
                            _new[i_] = _new[i_ - 1]
                    _tv = align_at(_new)
                    say("info", f"transcription veto: {_vfix} line{'s' if _vfix != 1 else ''} heard more than 3 s from where "
                                f"they were placed; word fit {_tv[2]:.3f} vs {cur_fit:.3f}")
                    if _tv[2] >= cur_fit - 0.03:
                        out_lines, skipped, cur_fit = _tv[0], _tv[1], _tv[2]
                        off_first, off_last = float(_new[0]), float(_new[-1])
                        scenes = [_starts[i_] + _new[i_] for i_ in range(1, n_l) if _new[i_] - _new[i_ - 1] >= 2.0]
                        say("info", "moved them to where they were heard")


_SPEECH = None
# Talking found by sound: an AudioSet classifier (AST) scores "Speech" every second on the video's own audio. A skit
# scores ~0.3, singing ~0.03 (The Kill), in any language, so this also works when Whisper can't follow the words.
def _talk():
    from transformers import ASTFeatureExtractor, ASTForAudioClassification
    gpuwatch.gate("checking the video's sound for talking", "talk")
    name, cache = "MIT/ast-finetuned-audioset-10-10-0.4593", os.path.join(MODELS, "hf")
    fe_ = ASTFeatureExtractor.from_pretrained(name, token=False, cache_dir=cache)
    m_ = ASTForAudioClassification.from_pretrained(name, token=False, cache_dir=cache).eval().to(DEV)
    sp_i = {v: k for k, v in m_.config.id2label.items()}["Speech"]
    y_ = np.frombuffer(subprocess.run(["ffmpeg", "-v", "error", "-i", f"{w}.mp4", "-map", "0:a:0", "-ac", "1", "-ar", "16000",
                                       "-f", "f32le", "-"], capture_output=True, check=True).stdout, dtype=np.float32)
    st_ = list(range(0, max(1, len(y_) - 32000), 16000))
    out_ = []
    for b0 in range(0, len(st_), 32):
        x_ = fe_([y_[s0:s0 + 32000] for s0 in st_[b0:b0 + 32]], sampling_rate=16000, return_tensors="pt").to(DEV)
        with torch.inference_mode():
            out_ += torch.sigmoid(m_(**x_).logits)[:, sp_i].float().cpu().tolist()
    del m_; gc.collect(); gpu.empty_cache(DEV)
    peak("talk")
    spans_, cur_ = [], None
    for s0, p_ in zip(st_, out_):
        t_ = s0 / 16000 + 1.0  # window centre
        if p_ >= 0.15:
            cur_ = [t_ - 0.5, t_ + 0.5] if cur_ is None else [cur_[0], t_ + 0.5]
        elif cur_:
            spans_.append(cur_); cur_ = None
    if cur_:
        spans_.append(cur_)
    return [(a_, b_) for a_, b_ in spans_ if b_ - a_ >= 3.0]


def speech_spans():
    global _SPEECH
    if _SPEECH is not None:
        return _SPEECH
    _SPEECH = []
    try:
        _SPEECH = [tuple(x) for x in MEMO.get("talk", [os.path.getsize(f"{w}.mp4"), int(os.path.getmtime(f"{w}.mp4"))], _talk)]
        return _SPEECH
    except Exception as e:
        no_oom(e)
        say("info", f"couldn't check the video's sound for talking ({str(e)[:60]})")
        return []



# Lines nobody heard, placed on top of talking: a video often stops the song for one more scene before its last lines.
# Unheard lines take their neighbour's shift, which then puts them inside that scene (Dance, Dance: its last four short
# lines landed 9 s early, over dialogue, on most runs). If the lines at the end weren't found in the transcription and
# they sit on a stretch that sounds like talking, they start when that talking ends.
if _raw is not None and out_lines and len(out_lines) == len(synced):
    _tl = []
    while len(_tl) < len(synced) - 1 and np.isnan(_raw[len(synced) - 1 - len(_tl)]):
        _tl.insert(0, len(synced) - 1 - len(_tl))
    if 1 <= len(_tl) <= 8:
        _t0 = out_lines[_tl[0]]["words"][0][0]
        _te = out_lines[_tl[-1]]["words"][-1][1]
        _prev_end = out_lines[_tl[0] - 1]["words"][-1][1]
        for a_, b_ in reversed(speech_spans()):  # the last stretch of talking that these lines sit on
            d_ = b_ + 0.2 - _t0
            if min(b_, _te) - max(a_, _t0) >= min(3.0, b_ - a_) and a_ >= _prev_end - 1.0 and d_ >= 2.0 and _te + d_ < end_all - 0.5:
                # only these lines are aligned again, each from where it started plus the move (word fit can't judge
                # this: a couple of repeated words fit about equally well in several places)
                _offs = np.array([l["words"][0][0] - synced[l["_i"]][0] for l in out_lines])
                _offs[_tl] += d_
                _tk = align_at(_offs, only=set(_tl))[0]
                if len(_tk) == len(_tl) and all(l["_i"] == k_ for l, k_ in zip(_tk, _tl)):
                    for l_ in _tk:
                        l_["_guess"] = "wasn't heard, and sat on talking: moved to where the talking ends (a guess)"
                    out_lines[_tl[0]:] = _tk
                    off_last = float(_offs[-1])
                    say("info", f"the last {len(_tl)} line{'s' if len(_tl) != 1 else ''} weren't heard and sat on talking: "
                                f"moved {d_:.1f}s later, to where the talking ends")
                break


# Close the loop: check the finished timing by ear (the same check that marks lines for the user) and fix what it
# clearly hears. A line heard well away from where it sits (over 1 s late, or 2.5 s early) is moved to where it was
# heard and its words aligned again; the move is kept only if a second check then hears the line in place and the
# lines stay in order. (Dance, Dance: its last four lines were heard 8-10 s later than placed, and the earlier
# steps, which work on runs of lines, sometimes let that through.)
# First the whole song: when most of the lines that were heard are heard the same distance away (2 s or more), the
# offset between the lyrics and the video is wrong, not the lines. Everything moves by that much and is aligned again;
# kept only if the lines are then heard in place. (A song whose offset search went wrong sat 28 s late like this.)
if heard_spans and out_lines and all(l.get("_i") is not None for l in out_lines):
    _ho = linecheck.heard_offsets(out_lines, heard_spans, hear_lang)
    _hv = [x_ for x_ in _ho if x_ is not None]
    if len(_hv) >= max(6, 0.3 * len(out_lines)):
        _gm = float(np.median(_hv))
        if abs(_gm) >= 2.0 and float(np.mean([abs(x_ - _gm) <= 1.5 for x_ in _hv])) >= 0.7:
            _goff = np.full(len(synced), np.nan)
            for l_ in out_lines:
                _goff[l_["_i"]] = l_["words"][0][0] - synced[l_["_i"]][0]
            _gk = np.where(~np.isnan(_goff))[0]
            for i_ in range(len(synced)):  # lines that were left out: their nearest neighbour's offset
                if np.isnan(_goff[i_]):
                    _goff[i_] = _goff[_gk[np.argmin(np.abs(_gk - i_))]]
            _gt = align_at(_goff + _gm)
            _gh = linecheck.heard_offsets(_gt[0], heard_spans, hear_lang) if _gt[0] else []
            _before = sum(1 for x_ in _hv if abs(x_) <= 1.0)
            _after = sum(1 for x_ in _gh if x_ is not None and abs(x_) <= 1.0)
            if _after >= max(_before + 3, 0.6 * len(_hv)):
                out_lines, skipped = _gt[0], _gt[1]
                off, off_first, off_last = off + _gm, off_first + _gm, off_last + _gm
                scenes = [v_ + _gm for v_ in scenes]
                say("info", f"checked by ear: the whole song sat {abs(_gm):.1f}s {'early' if _gm > 0 else 'late'}; "
                            f"moved it ({_after} of {len(_gt[0])} lines now heard in place, {_before} before)")
if heard_spans and out_lines and len(out_lines) == len(synced) and all(l.get("_i") == k_ for k_, l in enumerate(out_lines)):
    _fixed = 0
    for _pass in range(2):
        _ho = linecheck.heard_offsets(out_lines, heard_spans, hear_lang)
        _st = [l["words"][0][0] for l in out_lines]
        _mv = {}
        for k_, x_ in enumerate(_ho):
            if x_ is None or not (x_ < -earcheck.LATE or x_ > earcheck.EARLY) or abs(x_) > 15.0:
                continue
            _mv[k_] = x_
        # a line that wasn't heard goes along with a neighbour that moves a lot, if the lyrics put the two close
        # together (within 4 s) and closer than its other neighbour: they were sung together (marked as a guess)
        _fol = {}
        for k_, x_ in enumerate(_ho):
            if x_ is not None or k_ in _mv:
                continue
            gp_ = synced[k_][0] - synced[k_ - 1][0] if k_ > 0 else 1e9
            gn_ = synced[k_ + 1][0] - synced[k_][0] if k_ + 1 < len(synced) else 1e9
            nb_ = k_ + 1 if gn_ <= gp_ else k_ - 1
            if min(gp_, gn_) <= 4.0 and nb_ in _mv and abs(_mv[nb_]) > 2.5:
                _fol[k_] = nb_
        for k_, nb_ in _fol.items():
            _mv[k_] = _mv[nb_]
        for k_ in sorted(_mv):  # a moved line must still come after the line before it and before the line after it
            pv_ = _st[k_ - 1] + _mv.get(k_ - 1, 0.0) if k_ > 0 else -1e9
            nx_ = _st[k_ + 1] + _mv.get(k_ + 1, 0.0) if k_ + 1 < len(_st) else 1e9
            if not (pv_ + 0.3 < _st[k_] + _mv[k_] < nx_ - 0.3):
                del _mv[k_]
        if not _mv:
            break
        _offs = np.array([l["words"][0][0] - synced[l["_i"]][0] for l in out_lines])
        for k_, x_ in _mv.items():
            _offs[k_] += x_
        _cand = list(out_lines)
        for l_ in align_at(_offs, only=set(_mv))[0]:
            _cand[l_["_i"]] = dict(l_, **{g_: out_lines[l_["_i"]][g_] for g_ in ("_guess",) if g_ in out_lines[l_["_i"]]})
        _h2 = linecheck.heard_offsets(_cand, heard_spans, hear_lang)
        if os.environ.get("KARAOKE_DEBUG_FIT"):
            say("info", f"debug ear pass {_pass}: tail offsets {[None if x is None else round(x, 1) for x in _ho[-6:]]} move {dict((k, round(v, 1)) for k, v in _mv.items())} "
                        f"followers {_fol} realigned {[k for k in _mv if _cand[k] is not out_lines[k]]} after {[(k, None if _h2[k] is None else round(_h2[k], 1)) for k in _mv]} "
                        f"new starts {[round(_cand[k]['words'][0][0], 1) for k in sorted(_mv)]}")
        _prev_lines = list(out_lines)
        _ok = [k_ for k_ in _mv if k_ not in _fol and _cand[k_] is not out_lines[k_] and _h2[k_] is not None and abs(_h2[k_]) <= 1.0]
        for k_ in _ok:
            out_lines[k_] = _cand[k_]
            out_lines[k_].pop("_guess", None)  # heard in place now: no longer a guess
        for k_, nb_ in _fol.items():  # followers go only if their neighbour's move held
            if nb_ in _ok and k_ in _mv and _cand[k_] is not out_lines[k_]:
                out_lines[k_] = dict(_cand[k_], _guess="wasn't heard: moved along with the line next to it (a guess)")
                _ok.append(k_)
        for k_ in sorted(_ok):  # any accepted move that ended up out of order with its neighbours is undone
            st_ = out_lines[k_]["words"][0][0]
            if (k_ > 0 and st_ <= out_lines[k_ - 1]["words"][0][0]) or (k_ + 1 < len(out_lines) and st_ >= out_lines[k_ + 1]["words"][0][0]):
                out_lines[k_] = _prev_lines[k_]
                _ok.remove(k_)
        _fixed += len(_ok)
        if not _ok:
            break
    if _fixed:
        off_last = float(out_lines[-1]["words"][0][0] - synced[-1][0])
        say("info", f"checked by ear: {_fixed} line{'s' if _fixed != 1 else ''} moved to where they were heard")


def _fa_words(a, b, texts):
    """Align words (each must have letters) in audio [a, b]: (start, end) per word and its mean token score."""
    clip = audio[int(a * SR):int(b * SR)]
    with torch.inference_mode():
        em, _ = fa_model(torch.from_numpy(clip).float().unsqueeze(0).to(DEV))
    spans = aligner(em[0], tokenizer([_nz(t) for t in texts]))
    fps = len(clip) / SR / em.size(1)
    return [(a + sp[0].start * fps, a + sp[-1].end * fps) for sp in spans], [float(np.mean([x.score for x in sp])) for sp in spans]


_nz = sound_key
# Repeats: a chorus sung again has the same melody. For each block of 3+ lines that the lyrics repeat, compare the
# vocals (chroma) where the first copy is placed with where the second is placed; if they only match at a shifted
# position, one copy is misplaced: shift the one whose words fit worse, and keep it only if they then fit better.
# Works by music, in any language (also where the transcription can't follow the words).
def repeat_check():
    global out_lines, skipped, cur_fit
    # Only where the transcription couldn't follow the lyrics (under 30 % of the lines found in it). Where it can, its
    # own check is the better judge: on Welcome to the Black Parade this check moved 7 lines that were right
    # (64 → 59 of 68 lines within 1 s of the singing), because a slightly better word fit isn't proof.
    if TRANSCRIPT_FOUND >= 0.3:
        return
    try:
        import librosa
        keys = [" ".join(k_ for k_ in (sound_key(w_) for w_ in x.split()) if k_) for _, x in synced]
        n = len(keys)
        pairs = []
        for a in range(n):
            for b in range(a + 1, n):
                L = 0
                while b + L < n and a + L < b and keys[a + L] and keys[a + L] == keys[b + L]:
                    L += 1
                if L >= 3 and (a == 0 or keys[a - 1] != keys[b - 1]):
                    pairs.append((a, b, L))
        if not pairs:
            return
        chroma = librosa.feature.chroma_cens(y=audio, sr=SR, hop_length=SR // 10).T  # 10 frames a second
        chroma = chroma / (np.linalg.norm(chroma, axis=1, keepdims=True) + 1e-6)
        placed = {l["_i"]: l for l in out_lines if l.get("_i") is not None}
        shift = {i: placed[i]["words"][0][0] - synced[i][0] for i in placed}
        moves = {}
        for a, b, L in pairs:
            if not all(i in placed for i in list(range(a, a + L)) + list(range(b, b + L))):
                continue
            tA, eA, tB = placed[a]["words"][0][0], placed[a + L - 1]["words"][-1][1], placed[b]["words"][0][0]
            dur = eA - tA
            if dur < 3.0:
                continue
            fa_, fl_ = int(tA * 10), int(dur * 10)
            if fa_ + fl_ > len(chroma):
                continue
            A_ = chroma[fa_:fa_ + fl_]
            def sim(d):
                fb_ = int(round((tB + d) * 10))
                if fb_ < 0 or fb_ + fl_ > len(chroma):
                    return -1.0
                return float(np.mean(np.sum(A_ * chroma[fb_:fb_ + fl_], axis=1)))
            grid_ = np.arange(-12.0, 12.01, 0.1)
            sims = np.array([sim(d) for d in grid_])
            d_best = float(grid_[int(np.argmax(sims))])
            if abs(d_best) < 1.0 or sims.max() < 0.8 or sims.max() - sim(0.0) < 0.1:
                continue
            fitA = np.mean([placed[i].get("fit", 0.0) for i in range(a, a + L)])
            fitB = np.mean([placed[i].get("fit", 0.0) for i in range(b, b + L)])
            if fitB <= fitA:   # the second copy is the doubtful one: move it toward the first
                for i in range(b, b + L): moves[i] = shift[i] + d_best
            else:              # or the other way round
                for i in range(a, a + L): moves[i] = shift[i] - d_best
        if not moves:
            return
        offs = np.array([moves.get(i, shift.get(i, np.nan)) for i in range(n)])
        kn = np.where(~np.isnan(offs))[0]
        for i in range(n):  # unplaced lines: their nearest neighbour's shift
            if np.isnan(offs[i]) and len(kn):
                offs[i] = offs[kn[np.argmin(np.abs(kn - i))]]
        for i in range(1, n):
            if synced[i][0] + offs[i] < synced[i - 1][0] + offs[i - 1] + 0.3:
                offs[i] = offs[i - 1]
        r_ = align_at(offs)
        say("info", f"repeats: {len(moves)} line{'s' if len(moves) != 1 else ''} in repeated sections sit off their "
                    f"melody's repeat; word fit {r_[2]:.3f} vs {cur_fit:.3f}")
        if r_[2] > cur_fit + 0.02:
            out_lines, skipped, cur_fit = r_[0], r_[1], r_[2]
            say("info", "moved them to where the melody repeats")
    except Exception as e:
        no_oom(e)
        say("info", f"repeat check skipped ({str(e)[:60]})")


repeat_check()

# Lines are aligned one by one inside the slot LRCLIB's timestamps give them, so one wrong timestamp squeezes a line
# ("we'll carry on, we'll carry on" crammed into the time before a too-early next line). Re-check every pair of
# touching lines aligned together, the boundary free to move; keep the joint timing when it clearly fits the vocals
# better. Tested: Welcome to the Black Parade's choruses fixed, wrong moves on other songs score lower and are refused.
moved = 0
for i in range(len(out_lines) - 1):
    A, B = out_lines[i]["words"], out_lines[i + 1]["words"]
    if B[0][0] - A[-1][1] > 0.6 or any(not _nz(wd[2]) for wd in A + B):
        continue
    try:
        _, sa = _fa_words(A[0][0] - 0.15, A[-1][1] + 0.15, [wd[2] for wd in A])
        _, sb = _fa_words(B[0][0] - 0.15, B[-1][1] + 0.15, [wd[2] for wd in B])
        tj, sj = _fa_words(A[0][0] - 0.15, B[-1][1] + 0.15, [wd[2] for wd in A + B])
    except Exception as e:
        no_oom(e)
        continue
    if abs(tj[len(A)][0] - B[0][0]) >= 0.5 and np.mean(sj) - np.mean(sa + sb) >= 0.09:
        held = B[-1][1]  # the second line's held last note (measured earlier) isn't affected by the boundary
        for wd, (x, y) in zip(A + B, tj):
            wd[0], wd[1] = round(x, 3), round(y, 3)
        B[-1][1] = max(B[-1][1], held)
        moved += 1
if moved:
    say("info", f"{moved} line boundar{'y' if moved == 1 else 'ies'} moved where the lyrics' timestamps squeezed a line")

# place the backing phrases: slide a window the phrase's length over the stretch around its lead line and keep the
# position where the words fit the vocals best (aligning over the whole stretch smeared a phrase across 9 s)
_placed_b = 0
if backs:
    _by_i = {l["_i"]: l for l in out_lines if l.get("_i") is not None}
    _lead_st = sorted(l["words"][0][0] for l in out_lines)
    for bk in backs:
        ld = _by_i.get(bk["lead"])
        words_b = bk["text"].split()
        if not ld or any(not _nz(w_) for w_ in words_b):
            continue
        ls_, le_ = ld["words"][0][0], ld["words"][-1][1]
        nxt_ = next((t_ for t_ in _lead_st if t_ > ls_ + 0.2), le_ + 4.0)
        lk_, bk_ = " ".join(_nz(w_[2]) for w_ in ld["words"]), " ".join(_nz(w_) for w_ in words_b)
        if len(words_b) >= 2 and bk_ in lk_:  # an echo of the lead's own words ("They were born (they were born)"):
            ra = le_ - 0.4                      # it answers after the lead, so don't let it land on the lead itself
            rb = max(ra + 0.45 * len(words_b) + 3.5, nxt_ + 1.0)
        elif bk["whole"]:  # its own lyric line, after the lead: from its own time (shifted like the lead) on
            ra = max(ls_, bk["t"] + (ls_ - synced[bk["lead"]][0]) - 1.0)
            rb = max(ra + 3.0, nxt_ + 3.0)
        else:              # inside the lead line: sung with it or right after
            ra, rb = ls_ - 1.0, max(le_ + 1.0, nxt_)
        ra, rb = max(0.0, ra), min(rb, ra + 15.0, len(audio) / SR)
        span_ = min(rb - ra, 0.45 * len(words_b) + 1.2)
        best_ = None
        st_ = ra
        while st_ + span_ <= rb + 1e-6:
            try:
                tb_, sc_ = _fa_words(st_, st_ + span_, words_b)
                m_ = float(np.mean(sc_))
                if not best_ or m_ > best_[0]:
                    best_ = (m_, tb_)
            except Exception as e:
                no_oom(e)
            st_ += 0.25
        if best_:
            out_lines.append({"words": [[round(x_, 3), round(y_, 3), w_] for w_, (x_, y_) in zip(words_b, best_[1])],
                              "orig": None, "backing": True, "singer": ld.get("singer"), "members": ld.get("members")})
            _placed_b += 1
    out_lines.sort(key=lambda l: l["words"][0][0])
    if _placed_b:
        say("info", f"placed {_placed_b} backing-vocal phrase{'s' if _placed_b != 1 else ''} by ear (they may overlap the lead)")
del fa_model; gc.collect(); gpu.empty_cache(DEV)
peak("words")
if heard_words:
    for l in out_lines:
        if (l.get("orig") and listen_ja) or (not l.get("orig") and listen_latin):
            s0, s1 = l["words"][0][0] - 0.3, l["words"][-1][1] + 0.3
            ws = [w for t, w in heard_words if s0 <= t <= s1]
            text = "".join(ws) if l.get("orig") else " ".join(w.strip() for w in ws)
            l["heard"] = re.sub(r"\s+", " ", text).strip()[:200] or None
# How sure is each line? The best evidence is the transcription: a line heard where it sits is right even when the
# aligner's word fit is poor (measured on 10 songs: fit alone marked 57 lines, 47 of them fine, and missed 23 of the
# 33 that were more than 1.5 s off). earcheck.py compares every line with what was heard, letter by letter, in any
# language; the transcription is saved so the song can be checked again later without the GPU.
_fits = [l.get("fit", 0.0) for l in out_lines if l.get("fit")]
_med = float(np.median(_fits)) if _fits else 0.0
for l in out_lines:
    l["_lowfit"] = bool(_fits and l.get("fit") is not None and l["fit"] < 0.5 * _med)
if heard_spans:
    json.dump({"lang": hear_lang, "words": heard_spans}, open(f"{job_dir}/heard.json", "w"), ensure_ascii=False)
elif os.path.exists(f"{job_dir}/heard.json"):
    os.remove(f"{job_dir}/heard.json")
CONF = earcheck.mark(out_lines, heard_spans, hear_lang)
if CONF["check"]:
    say("info", f"{CONF['check']} line{'s' if CONF['check'] != 1 else ''} to check"
                + (f"; {CONF['sure']} of {CONF['lines']} heard right where they sit" if CONF["sure"] is not None else ""))
elif CONF["sure"] is not None:
    say("info", f"{CONF['sure']} of {CONF['lines']} lines heard right where they sit; none marked to check")
# Syllables: a word sung over several separate notes (a held or stretched syllable) lights up piece by piece
# (syllables.py: Latin-script lines only, and only where the notes and the word's syllables agree)
if MELODY is not None:
    try:
        import pitch as _pitch, syllables as _syl
        _notes, _ = _pitch.notes(MELODY[0], MELODY[1], [(w[0], w[1]) for l in out_lines for w in l["words"]], hop=0.01)
        _nsyl = _syl.auto(out_lines, _notes, 0.0, lang)
        if _nsyl:
            say("info", f"{_nsyl} word{'s' if _nsyl != 1 else ''} timed by syllable from the melody (held or stretched)")
    except Exception as e:
        say("info", f"couldn't time syllables ({str(e)[:60]})")
save_lines(f"{job_dir}/words.json", out_lines)
vw, vh = (int(x) for x in vinfo.split(",")[1:3])
write_lyrics(job_dir, dict(job, result=dict(job.get("result") or {}, width=vw, height=vh, lang=lang)), lines=out_lines)
say("info", f"{len(out_lines)} lines aligned" + (f", {len(skipped)} not sung in this video" if skipped else ""))
if MEMO.used:
    say("info", "reused from before the pause: " + ", ".join(MEMO.used))

# 5. render: video copied + instrumental; vocals separately for the preview toggle
say("step", "render")
# Music videos often add scenes before or after the song (a skit, dialogue). The album recording starts at `off` in
# the video and lasts album_dur; outside it, keep the video's own sound (with its talking) instead of the
# instrumental, crossfading over a second. Only when the extra part is clear: >3 s, and no lyric line inside it.
# The video is re-encoded, not copied: YouTube's H.264 as downloaded plays in ffmpeg, but Chrome-based browsers
# (Chrome, Brave, Edge) hit a decode error after jumping backwards in it and the picture freezes for good (The Kill:
# frozen at 148 s on the first jump). x264 with a keyframe every 2 s fixes that, makes jumping fast, and costs
# ~15 s for a 5-minute 1080p video.
VENC = C.VENC
FADE = 1.0
first_t = min(l["words"][0][0] for l in out_lines)
last_t = max(l["words"][-1][1] for l in out_lines)
pre = off_first - 0.2 if 3.0 < off_first < first_t - 0.5 else None
post = off_last + album_dur + 0.2 if album_dur and last_t + 0.5 < off_last + album_dur < duration - 3.0 else None
# scenes inside the song: the silence-of-the-song between the last word before a jump and the first word after it
mids = []
for v in scenes:
    s0 = max([l["words"][-1][1] for l in out_lines if l["words"][0][0] < v - 0.3], default=None)
    e0 = min([l["words"][0][0] for l in out_lines if l["words"][0][0] >= v - 0.3], default=None)
    if s0 is not None and e0 is not None and e0 - s0 >= 3.0:
        mids.append((s0 + 0.3, e0 - 0.3))
# Talking anywhere outside the sung lines (an intro before the first line, a skit between lines, an outro): clusters
# of heard words that appear nowhere in the lyrics (3+ words, under 2.5 s apart) keep the video's own sound around
# them, unless they overlap the singing. Works for every song, including pasted lyrics, which have no album timing.
if os.environ.get("KARAOKE_DEBUG_FIT"):
    say("info", f"debug talk words: {len(talk_times)}: " + " ".join(f"{t_:.1f}" for t_ in sorted(talk_times)[:40]))
if out_lines:
    _sp2 = sorted((l["words"][0][0], l["words"][-1][1]) for l in out_lines)
    _added = 0
    for a_, b_ in speech_spans():
        inside = [(ls, le) for ls, le in _sp2 if min(b_, le) - max(a_, ls) > 0.3]
        if inside:  # stop before the first sung line it runs into (or start after it)
            if inside[0][0] - a_ >= 2.5:
                b_ = inside[0][0] - 0.2
            elif b_ - inside[-1][1] >= 2.5:
                a_ = inside[-1][1] + 0.2
            else:
                continue
        if b_ <= _sp2[0][0]:
            a_ = -FADE  # talking before the song: from the very start
        a_, b_ = max(-FADE, a_), min(duration, b_)
        if b_ - a_ >= 2.0 and not any(x <= a_ + 0.5 and b_ - 0.5 <= y for x, y in mids):
            mids.append((a_, b_)); _added += 1
    if _added:
        say("info", f"talking found by sound in {_added} place{'s' if _added != 1 else ''}")
if len(talk_times) >= 3 and out_lines:
    _sp = sorted((l["words"][0][0], l["words"][-1][1]) for l in out_lines)
    _cl = []
    for t_ in sorted(talk_times):
        if _cl and t_ - _cl[-1][-1] <= 2.5:
            _cl[-1].append(t_)
        else:
            _cl.append([t_])
    _win = []
    for c_ in _cl:
        if len(c_) < 3:
            continue
        a_, b_ = c_[0] - 0.5, c_[-1] + 0.8
        # a talking stretch running into a sung line (often just a misheard word in it) stops before that line
        inside = [(ls, le) for ls, le in _sp if min(b_, le) - max(a_, ls) > 0.3]
        if inside:
            if inside[0][0] - 0.2 - a_ < 2.0:
                continue  # talking over the singing: can't keep the original there
            b_ = inside[0][0] - 0.2
        if b_ <= _sp[0][0]:
            a_ = -FADE  # talking before the first sung line: an intro; keep the video's sound from the start
        # join with the previous talking stretch when no lyric line lies between them
        if _win and a_ - _win[-1][1] < 6.0 and not any(_win[-1][1] < ls < a_ for ls, _ in _sp):
            _win[-1] = (_win[-1][0], b_)
        else:
            _win.append((a_, b_))
    for a_, b_ in _win:
        a_, b_ = max(-FADE, a_), min(duration, b_)
        if b_ - a_ >= 2.0 and not any(x <= a_ and b_ <= y for x, y in mids):
            mids.append((a_, b_))
# one tidy list: overlapping stretches joined, and those already inside the before/after-the-song parts dropped
_mg = []
for a_, b_ in sorted(mids):
    if _mg and a_ <= _mg[-1][1] + 0.5:
        _mg[-1] = (_mg[-1][0], max(_mg[-1][1], b_))
    else:
        _mg.append((a_, b_))
if pre and _mg and _mg[0][0] <= 0.5:  # talking from the start joins the part before the song
    pre = max(pre, _mg.pop(0)[1])
mids = [(a_, b_) for a_, b_ in _mg if not (pre and b_ <= pre + 0.5) and not (post and a_ >= post - 0.5)]
if pre or post or mids:
    terms = ([f"clip(({pre:.2f}-t)/{FADE},0,1)"] if pre else []) + ([f"clip((t-{post:.2f})/{FADE},0,1)"] if post else []) + \
            [f"min(clip((t-{a:.2f})/{FADE},0,1),clip(({b:.2f}-t)/{FADE},0,1))" for a, b in mids]
    g = terms[0]
    for x in terms[1:]:
        g = f"max({g},{x})"
    say("info", "kept the video's own sound " + ", ".join(x for x in (
        f"for its first {pre:.0f}s (before the song)" if pre else "",
        *[f"at {max(0, a):.0f}-{b:.0f}s (talking or a scene)" for a, b in mids],
        f"after {post:.0f}s (after the song)" if post else "") if x))
    mix = (f"[0:a:0]aformat=sample_rates=44100:channel_layouts=stereo,volume='{g}':eval=frame[o];"
           f"[1:a:0]aformat=sample_rates=44100:channel_layouts=stereo,volume='1-{g}':eval=frame[i];"
           "[o][i]amix=inputs=2:duration=shortest:normalize=0[a]")
    run("ffmpeg", "-v", "error", "-y", "-i", f"{w}.mp4", "-i", inst_out, "-filter_complex", mix, "-map", "0:v:0", "-map", "[a]",
        *VENC, "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", f"{job_dir}/out.tmp.mp4")
else:
    run("ffmpeg", "-v", "error", "-y", "-i", f"{w}.mp4", "-i", inst_out, "-map", "0:v:0", "-map", "1:a:0", *VENC,
        "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", f"{job_dir}/out.tmp.mp4")
os.replace(f"{job_dir}/out.tmp.mp4", f"{job_dir}/out.mp4")
SOUND = loudness.level(f"{job_dir}/out.mp4")   # (LUFS, about a second: the video check stops a song with nothing to hear)
if SOUND is not None and SOUND <= videocheck.SILENT:
    say("info", "the song's sound is silence: does its video have sound?")
run("ffmpeg", "-v", "error", "-y", "-i", voc_out, "-c:a", "aac", "-b:a", "128k", f"{job_dir}/vocals.tmp.m4a")
os.replace(f"{job_dir}/vocals.tmp.m4a", f"{job_dir}/vocals.m4a")
json.dump({"offset": round(off, 2), "lines": len(out_lines), "skipped": skipped, "video": vinfo, "width": vw, "height": vh,
           "lang": lang, "script": SCRIPT, "rtl": is_rtl(SCRIPT), "romaji": ("hand" if len(hand_romaji) >= 0.8 * sum(1 for o in origs if o) else "automatic") if any(origs)
           else ("kara.moe" if source == "karamoe" else None),
           "duration": round(duration, 1), "seconds": round(time.time() - t0), "encoded": "x264",
           "confidence": CONF, "pipeline": versions.VERSION, "backing": backing_kept, "voice_swaps": swaps_used,
           "gpu_peaks": GPU_PEAKS or None, "resumed": MEMO.used or None,
           # where the video's own sound stays (null: to the end); soundmix.py mixes again when lines move into it
           "kept": ([[-FADE, round(pre, 2)]] if pre else []) + [[round(a, 2), round(b, 2)] for a, b in mids] + ([[round(post, 2), None]] if post else []),
           "video_check": {"lyrics_lang": videocheck.lyrics_language([t for _, t in synced]) if SCRIPT == "latin" else None,
                           "sung": SUNG, "album": ALBUM, "source": source, "sound": SOUND,
                           "lyrics_end": round(float(synced[-1][0]), 1) if synced and not untimed else None}},
          open(f"{job_dir}/result.json", "w"))
# a song the user trimmed (ads or an intro cut off): the new render is cut the same way, lines and all
# (the GPU helper never gets the trim: the studio cuts a song made there the same way when it comes back, app.run_remote)
_trim = job.get("trim") or {}
if _trim.get("start") or _trim.get("end"):
    import trimtools  # noqa: E402
    say("info", trimtools.reapply(job_dir, _trim))
MEMO.clear()   # made: nothing left to resume
say("step", "done")
