#!/usr/bin/env python3
"""A stand-in for the words aligner (wordscore.py serve DEVICE KEEP_ALIVE), speaking the same protocol over its pipes:
a word is "sung" (confidence 0.9) where the recording is loud in the middle 0.3 s of its window, else 0.05. Asked where
words are ("hear"), the k-th word is the k-th loud stretch of 0.05 s or more. No model, no GPU. FAKE_WORDS_FAIL=1: every request fails; FAKE_WORDS_SLOW=<seconds>: each answer waits that long."""
import json, os, select, sys, time

import numpy as np

SR = 16000
device, keep = sys.argv[1], float(sys.argv[2]) if len(sys.argv) > 2 else 30.0
out, inp = sys.stdout, sys.stdin.buffer
out.write(json.dumps({"ready": True, "load": 0.0, "device": device}) + "\n")
out.flush()
while True:
    r, _, _ = select.select([inp], [], [], keep)
    if not r:
        break
    line = inp.readline()
    if not line:
        break
    req = json.loads(line)
    a = np.frombuffer(inp.read(int(req["n"])), dtype=np.float32)
    if os.environ.get("FAKE_WORDS_SLOW"):
        time.sleep(float(os.environ["FAKE_WORDS_SLOW"]))
    if os.environ.get("FAKE_WORDS_FAIL"):
        ans = {"error": "RuntimeError: made to fail"}
    elif "hear" in req:
        spots = []
        for t0, t1, keys in req["hear"]:
            seg = np.abs(a[int(max(0, t0) * SR):int(t1 * SR)])
            on = np.array([seg[i:i + SR // 50].max(initial=0) > 0.05 for i in range(0, len(seg), SR // 50)])
            edge = np.flatnonzero(np.diff(np.r_[0, on.astype(int), 0])).reshape(-1, 2)
            runs = [(x * 0.02 + max(0, t0), y * 0.02 + max(0, t0)) for x, y in edge if y - x >= 3]
            spots.append([[runs[k][0], runs[k][1], 0.5] if k < len(runs) and key else None for k, key in enumerate(keys)])
        ans = {"spots": spots, "secs": 0.0}
    else:
        conf = []
        for key, r0, r1, _ in req["words"]:
            mid = (r0 + r1) / 2
            seg = a[max(0, int((mid - 0.15) * SR)):int((mid + 0.15) * SR)]
            conf.append(0.9 if len(seg) and float(np.sqrt(np.mean(seg.astype(np.float64) ** 2))) > 0.05 else 0.05)
        ans = {"conf": conf, "secs": 0.0}
    out.write(json.dumps(ans) + "\n")
    out.flush()
