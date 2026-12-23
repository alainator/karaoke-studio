/* Draws one picture after another for prints.py (class Pen), over stdin and stdout: a line of JSON {w, h, k, turn, look} and w*h*4 bytes RGBA in,
   as many bytes out. k: how many pixels a line or a dot of the lab's has (1.5: as on a 1920x1080 TV). The drawing itself is the comics lab's,
   comic-cpu.js: the same picture as its shader draws. */
"use strict";
const Comic = require("./comic-cpu.js");
let job = null, got = [], have = 0;

process.stdin.on("data", function (d) {
  got.push(d); have += d.length;
  for (;;) {
    if (!job) {
      const all = Buffer.concat(got, have), n = all.indexOf(10);
      got = [all]; if (n < 0) return;
      job = JSON.parse(all.toString("utf8", 0, n)); got = [all.subarray(n + 1)]; have -= n + 1;
    }
    const need = job.w * job.h * 4; if (have < need) return;
    const all = Buffer.concat(got, have), px = new Uint8ClampedArray(all.buffer.slice(all.byteOffset, all.byteOffset + need));
    got = [all.subarray(need)]; have -= need;
    const p = Comic.draw(job.look, { data: px, width: job.w, height: job.h }, job.w, job.h, { turn: job.turn || 0, units: job.w / (job.k || 1) });
    job = null; process.stdout.write(Buffer.from(p.data.buffer, p.data.byteOffset, need));
  }
});
process.stdin.on("end", function () { process.exit(0); });
