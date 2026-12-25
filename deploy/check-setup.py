#!/usr/bin/env python3
"""Is everything set up? Looks at every part of the Studio, says what works, what's missing and what to do about it. Changes nothing.

    venv/bin/python -I deploy/check-setup.py                                    (in Docker: docker compose exec karaoke-studio python -I deploy/check-setup.py)

The needed parts come first; the optional ones say "off" when they aren't set up. Ends with 1 when a needed part is missing."""
import importlib.util, json, os, shutil, sys, urllib.request

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import comfy  # noqa: E402
import config as C  # noqa: E402
import gpu  # noqa: E402

BAD = [0]


def say(state, part, text):
    print(f"{ {'ok': '  ok  ', 'bad': ' FIX  ', 'off': ' off  ', 'look': ' look '}[state] } {part}: {text}")
    BAD[0] += state == "bad"


def get(url, timeout=6):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": C.USER_AGENT}), timeout=timeout) as r:
        return r.read()


def writable(p):
    while p and not os.path.exists(p):
        p = os.path.dirname(p)
    return os.access(p or "/", os.W_OK)


def main():
    print("Needed")
    path = C.tool_env().get("PATH")
    for tool, why in (("ffmpeg", "cuts and encodes the videos"), ("ffprobe", "comes with ffmpeg"), ("node", "yt-dlp needs it for YouTube (NODE_BIN when it isn't on PATH)")):
        say("ok" if shutil.which(tool, path=path) else "bad", tool, "found" if shutil.which(tool, path=path) else f"not found: {why}")
    lost = [m for m in ("torch", "torchaudio", "stable_whisper", "audio_separator", "fastapi", "uvicorn", "numpy", "PIL") if importlib.util.find_spec(m) is None]
    say("bad" if lost else "ok", "Python packages", "missing: " + ", ".join(lost) + " (pip install -r requirements.txt, and PyTorch: README, Setup)" if lost else "installed")
    snap = gpu.snapshot()
    if snap:
        say("ok" if snap["total"] >= C.MIN_GPU_FREE_MIB else "bad", "Graphics card", f"{gpu.name()}, {snap['free'] / 1024:.0f} of {snap['total'] / 1024:.0f} GB free; a song needs {C.MIN_GPU_FREE_MIB / 1024:.0f}")
    else:
        say("bad", "Graphics card", "none seen: is the NVIDIA driver there (nvidia-smi), and in Docker the NVIDIA Container Toolkit?")
    ok = os.path.isdir(C.LIBRARY) and os.access(C.LIBRARY, os.W_OK)
    say("ok" if ok else "bad", "Song library", C.LIBRARY if ok else f"{C.LIBRARY} isn't a folder the Studio may write to (KARAOKE_LIBRARY; in Docker the volume at /library, writable for user 1000)")
    for name, p in (("Songs being made", C.JOBS), ("Downloads", C.WORK), ("Models", C.MODELS)):
        if not writable(p):
            say("bad", name, f"{p} can't be written to")
    q = C.WORK
    while not os.path.exists(q):
        q = os.path.dirname(q)
    free = shutil.disk_usage(q).free / 1e9
    say("ok" if free > 20 else "look", "Disk", f"{free:.0f} GB free" + ("" if free > 20 else ": tight; a song takes about 0.3 GB, the models 4"))
    r = os.path.exists(os.path.join(HERE, "static", "octopus", "subtitles-octopus-worker.wasm"))
    say("ok" if r else "bad", "Lyrics preview", "installed" if r else "missing: python -I get_renderer.py")
    for name, url in (("LRCLIB (lyrics)", "https://lrclib.net/api/search?q=test"), ("YouTube", "https://www.youtube.com/generate_204")):
        try:
            get(url, 10)
            say("ok", name, "answers")
        except Exception as e:
            say("look", name, f"doesn't answer now ({e})")

    print("\nOptional")
    if C.OLLAMA_URL:
        try:
            have = [m["name"] for m in json.loads(get(C.OLLAMA_URL + "/api/tags"))["models"]]
            good = C.OLLAMA_MODEL in have or C.OLLAMA_MODEL + ":latest" in have
            say("ok" if good else "look", "Lyrics check (Ollama)", C.OLLAMA_MODEL if good else f"answers, but {C.OLLAMA_MODEL} isn't there: ollama pull {C.OLLAMA_MODEL}")
        except Exception as e:
            say("look", "Lyrics check (Ollama)", f"{C.OLLAMA_URL} doesn't answer ({e})")
    else:
        say("off", "Lyrics check (Ollama)", "OLLAMA_URL is empty")
    if C.GPU_HELPER_URL:
        try:
            req = urllib.request.Request(C.GPU_HELPER_URL + "/health", headers={"X-Helper-Token": C.HELPER_TOKEN})
            urllib.request.urlopen(req, timeout=6).read()
            say("ok", "Second graphics card", C.GPU_HELPER_NAME + " answers")
        except Exception as e:
            say("look", "Second graphics card", f"{C.GPU_HELPER_NAME} doesn't answer ({e}): songs are made here meanwhile")
    else:
        say("off", "Second graphics card", "no helper PC (README: A second GPU)")
    if not C.COMFYUI_URL:
        say("off", "Films for songs without a video", "COMFYUI_URL is empty (README: A video of its own)")
    for s in comfy.servers():
        try:
            miss = sorted({f for v in comfy.Comfy(s["url"]).missing().values() for f in v})
            say("look" if miss else "ok", f"Films: {s['name']}", f"answers, {len(miss)} models missing: python3 deploy/get-film-models.py <ComfyUI's models folder>" if miss else "answers, every model is there")
        except comfy.ComfyError as e:
            say("look", f"Films: {s['name']}", str(e))
    db = lambda name, sql: _count(os.path.join(C.DATA, name), sql)
    n = db("agents.db", "select count(*) from keys")
    say("ok" if n else "off", "Agents", f"{n} key{'s' if n != 1 else ''}" if n else "no key made yet (Agents tab): needed for films and for `ks`")
    n = db("encore.db", "select count(*) from players")
    say("ok" if n else "off", "KaraPOW! (the player)", f"{n} linked" if n else "no player linked (Players tab, Connect a player)")
    say("ok" if C.PRINTS else "off", "Comic pictures of the songs", "on" if C.PRINTS else "KARAOKE_PRINTS=0")
    print("\n" + (f"{BAD[0]} needed part{'s' if BAD[0] != 1 else ''} to fix." if BAD[0] else "Everything a song needs is there."))
    sys.exit(1 if BAD[0] else 0)


def _count(path, sql):
    import sqlite3
    if not os.path.exists(path):
        return 0
    try:
        d = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            return d.execute(sql).fetchone()[0]
        finally:
            d.close()
    except sqlite3.Error:
        return 0


if __name__ == "__main__":
    main()
