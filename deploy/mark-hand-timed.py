#!/usr/bin/env python3
"""Once, with the update that lets words follow their line (2026-12): mark the lines whose words somebody timed one by one
before it, so they stay as they are when the line moves. Such a line has the words it had when the song was made
(words.orig.json), but no longer in their old proportions. Run it while the Studio is stopped:

    python deploy/mark-hand-timed.py JOBS_FOLDER          shows how many
    python deploy/mark-hand-timed.py JOBS_FOLDER --go     marks them (the old file is kept as words.before-marks.json)
"""
import os, shutil, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import wordfit  # noqa: E402
from assgen import load_lines, save_lines  # noqa: E402


def hand_timed(first, now):
    """The lines of now (indexes) with the same words as when the song was made, but placed one by one since."""
    out = []
    for i, j in wordfit.pairs(first, now):
        w = now[j].get("words") or []
        if i is None or len(w) < 2 or now[j].get("timed") or now[j].get("backing"):
            continue
        if not wordfit.same_proportions(first[i]["words"], w) and not wordfit.laid_out(w) \
                and not any(wordfit.text_of(l) == wordfit.text_of(now[j]) and wordfit.same_proportions(l["words"], w) for l in first if l.get("words")):
            out.append(j)
    return out


def main():
    root, go, songs, n = sys.argv[1], "--go" in sys.argv, 0, 0
    for s in sorted(os.listdir(root)):
        p, o = os.path.join(root, s, "words.json"), os.path.join(root, s, "words.orig.json")
        if not (os.path.isfile(p) and os.path.isfile(o)):
            continue   # (never edited)
        now = load_lines(p)
        got = hand_timed(load_lines(o), now)
        if not got:
            continue
        songs, n = songs + 1, n + len(got)
        if go:
            for j in got:
                now[j]["timed"] = True
            if not os.path.exists(p.replace("words.json", "words.before-marks.json")):
                shutil.copy2(p, p.replace("words.json", "words.before-marks.json"))
            save_lines(p, now)
    print(f"{n} lines in {songs} songs {'marked' if go else 'would be marked (--go does it)'}")


if __name__ == "__main__":
    main()
