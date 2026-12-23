/* Comic looks drawn by the processor, for a still picture where there is no browser (printing pictures in node) or no WebGL. The
   same data and, step for step, the same picture as comic-gl.js: the plan, the tables, the dots, the paper and the measuring are
   that file's own, the sums are its fragment shader's, written in JavaScript. A still needs no steady step, so there is none.

     const p = ComicCPU.draw(look, img, W, H, {turn, units: 853, crop: {x, y, w, h}, lev});      -> {data: RGBA, width, height, levels}
   img: {data: RGBA, width, height}, any size; units: the panel's width in px of a 1280 px page; crop: ComicGL.crop; lev: its light
   when known. One picture of 640x360 takes about a quarter of a second on a fast processor, 1280x720 one second (the original
   American look some 30 ms): for printing once, not for a video and not for a TV (there: comic-gl.js, which draws a still
   too). */
(function (root) {
  "use strict";
  const G = root.ComicGL || require("./comic-gl.js"), T = G.TUNE;
  const cl = function (v, a, b) { return v < a ? a : v > b ? b : v; }, frac = function (v) { return v - Math.floor(v); };
  const SW = 1024, SH = 512;
  let paper = null;

  /* bilinear, edges repeated: for n points (U, V 0-1 from the top left, moved by ox, oy) the colours of a picture {w, h, d: RGB 0-1} */
  function tap(m, U, V, n, ox, oy, out) {
    const w = m.w, h = m.h, d = m.d;
    for (let i = 0, o = 0; i < n; i++, o += 3) {
      const x = (U[i] + ox) * w - 0.5, y = (V[i] + oy) * h - 0.5, xf = Math.floor(x), yf = Math.floor(y), fx = x - xf, fy = y - yf;
      const x0 = cl(xf, 0, w - 1), x1 = cl(xf + 1, 0, w - 1), y0 = cl(yf, 0, h - 1) * w, y1 = cl(yf + 1, 0, h - 1) * w, a = (y0 + x0) * 3, b = (y0 + x1) * 3, c = (y1 + x0) * 3, e = (y1 + x1) * 3, p = (1 - fx) * (1 - fy), q = fx * (1 - fy), r = (1 - fx) * fy, s = fx * fy;
      out[o] = d[a] * p + d[b] * q + d[c] * r + d[e] * s; out[o + 1] = d[a + 1] * p + d[b + 1] * q + d[c + 1] * r + d[e + 1] * s; out[o + 2] = d[a + 2] * p + d[b + 2] * q + d[c + 2] * r + d[e + 2] * s;
    }
  }
  /* the panel's part of the picture, small, and its halves of halves: comic-gl.js's prepare() */
  function small(img, c) {
    const N = img.width * img.height, src = new Float32Array(N * 3), p = img.data; for (let i = 0, j = 0, k = 0; i < N; i++, j += 4, k += 3) { src[k] = p[j] / 255; src[k + 1] = p[j + 1] / 255; src[k + 2] = p[j + 2] / 255; }
    const from = { w: img.width, h: img.height, d: src }, d = new Float32Array(SW * SH * 3), U = new Float32Array(SW), V = new Float32Array(SW), a = new Float32Array(SW * 3), b = new Float32Array(SW * 3), ex = c.w / SW * 0.25, ey = c.h / SH * 0.25;
    for (let x = 0; x < SW; x++) U[x] = c.x + (x + 0.5) / SW * c.w;
    for (let y = 0; y < SH; y++) { V.fill(c.y + (y + 0.5) / SH * c.h); tap(from, U, V, SW, ex, ey, a); tap(from, U, V, SW, -ex, -ey, b); for (let i = 0, o = y * SW * 3; i < SW * 3; i++, o++) d[o] = (a[i] + b[i]) / 2; }
    const M = [{ w: SW, h: SH, d: d }];
    while (M[M.length - 1].w > 1) { const q = M[M.length - 1], w = q.w >> 1, h = Math.max(1, q.h >> 1), e = new Float32Array(w * h * 3), sy = q.h > 1 ? q.w : 0; for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) for (let k = 0; k < 3; k++) { const o = (y * 2 * q.w + x * 2) * 3 + k; e[(y * w + x) * 3 + k] = (q.d[o] + q.d[o + 3] + q.d[o + sy * 3] + q.d[o + sy * 3 + 3]) / 4; } M.push({ w: w, h: h, d: e }); }
    return M;
  }

  /* the look "film": the picture itself at its full size, dots over it, three colour steps (comic-gl.js: film(), bare()) */
  function film(f, img, W, H, c) {
    const w = img.width, h = img.height, d = img.data, out = new Uint8ClampedArray(W * H * 4), m = cl(Math.ceil(Math.max(c.w * w / W, c.h * h / H) / 2 - 0.05), 1, 8), R = f.rows, add = f.add * 255, sum = new Float32Array(W * 3);
    const X0 = new Int32Array(W * m), X1 = new Int32Array(W * m), FX = new Float32Array(W * m); for (let x = 0, i = 0; x < W; x++) for (let k = 0; k < m; k++, i++) { const u = (c.x + (x + (k + 0.5) / m) / W * c.w) * w - 0.5, a = Math.floor(u); FX[i] = u - a; X0[i] = cl(a, 0, w - 1) * 4; X1[i] = cl(a + 1, 0, w - 1) * 4; }
    for (let y = 0, j = 0; y < H; y++) {
      sum.fill(0);
      for (let q = 0; q < m; q++) {
        const v = (c.y + (y + (q + 0.5) / m) / H * c.h) * h - 0.5, b = Math.floor(v), fy = v - b, r0 = cl(b, 0, h - 1) * w * 4, r1 = cl(b + 1, 0, h - 1) * w * 4;
        for (let x = 0, i = 0, o = 0; x < W; x++, o += 3) for (let k = 0; k < m; k++, i++) { const fx = FX[i], p = X0[i], t = X1[i], A = (1 - fx) * (1 - fy), B = fx * (1 - fy), C = (1 - fx) * fy, D = fx * fy; for (let e = 0; e < 3; e++) sum[o + e] += d[r0 + p + e] * A + d[r0 + t + e] * B + d[r1 + p + e] * C + d[r1 + t + e] * D; }
      }
      for (let x = 0, o = 0; x < W; x++, o += 3, j += 4) {
        const k = (1 - f.dark * G.dotAt(f, x, y)) / (m * m), r = sum[o] * k, g = sum[o + 1] * k, b = sum[o + 2] * k;
        for (let e = 0; e < 3; e++) out[j + e] = r * R[e][0] + g * R[e][1] + b * R[e][2] + add; out[j + 3] = 255;
      }
    }
    return { data: out, width: W, height: H, levels: { lo: 0, hi: 255, bend: 0, pen: 1 } };
  }

  function draw(look, img, W, H, o) {
    if (G.plain(look)) return film(G.film(look, W / (o && o.units || 1280)), img, W, H, o && o.crop || { x: 0, y: 0, w: 1, h: 1 });
    o = o || {}; const turn = o.turn || 0, units = o.units || 1280, high = units * H / W, scale = W / units, p = G.plan(look, turn, false, false), D = p.defs, u = p.uni, L = p.weights;
    const M = small(img, o.crop || { x: 0, y: 0, w: 1, h: 1 }), more = Math.log(Math.max(SW / W, SH / H)) / Math.LN2 - Math.log(SW / W) / Math.LN2;
    const mip = function (r) { return M[D.BURST ? 0 : cl(Math.ceil(Math.max(0, Math.log(Math.max(1, r * SW / units)) / Math.LN2) + more + 0.5) - 1, 0, M.length - 1)]; };      // (a tap this far out stands for the area round it)
    const mi = mip(u.inner * T.soften[0]), mr = mip(u.ring * T.soften[1]), mf = mip((u.far || 4) * T.soften[2]);
    const points = function (n, f) { const s = []; for (let k = 0; k < n; k++) s.push(f(k)); return s; }, ring = function (r, from) { return points(8, function (k) { const a = (from + 45 * k) * Math.PI / 180; return [Math.cos(a) * r / units, Math.sin(a) * r / high]; }); };
    const near = [[0.45, 1], [-0.45, -1], [1, -0.45], [-1, 0.45]].map(function (q) { return [q[0] * u.inner / units, q[1] * u.inner / high]; }), ra = ring(u.ring, 22.5), rb = ring(u.far || 4, 0);

    // the light, and how much line this picture can take
    let lev = o.lev;
    if (!lev) {
      const px = new Uint8ClampedArray(32 * 18 * 4), U = new Float32Array(64), V = new Float32Array(64), t = new Float32Array(64 * 3); for (let x = 0; x < 32; x++) U[x] = (x + 0.5) / 32;
      for (let y = 0; y < 18; y++) { V.fill((y + 0.5) / 18); tap(M[5], U, V, 32, 0, 0, t); for (let x = 0; x < 32; x++) for (let k = 0; k < 3; k++) px[(y * 32 + x) * 4 + k] = t[x * 3 + k] * 255; }
      lev = G.measure(px, p.mid, p.colour, L); lev.pen = 1;
      if (p.line) {
        const here = new Float32Array(64 * 36), diff = new Float32Array(64 * 36); for (let x = 0; x < 64; x++) U[x] = (x + 0.5) / 64;
        const sum = function (list, m, y, out) { out.fill(0); list.forEach(function (q) { tap(m, U, V, 64, q[0], q[1], t); for (let x = 0; x < 64; x++) out[x] += (t[x * 3] * L[0] + t[x * 3 + 1] * L[1] + t[x * 3 + 2] * L[2]) / list.length; }); }, a = new Float32Array(64), b = new Float32Array(64);
        for (let y = 0; y < 36; y++) { V.fill((y + 0.5) / 36); sum(near, mi, y, a); sum(ra, mr, y, b); for (let x = 0; x < 64; x++) { here[y * 64 + x] = a[x]; diff[y * 64 + x] = b[x] - a[x]; } }
        lev.pen = G.pen(here, diff, lev, p.line);
      }
    }
    const curve = function (v) { const t = cl((v * 255 - lev.lo) / (lev.hi - lev.lo), 0, 1); return t / (lev.bend * (1 - t) + 1); };

    const grey = lev.grey || 0, lifted = function (l, a) { const v = curve(l); return D.TONED ? Math.min(v, G.most(a[0], a[1], a[2], l, u.uTone, grey)) : v; };

    // tables, dots, paper
    const kind = p.table ? p.table.kind : 0, lut = kind === 3 ? G.lut3(look, turn) : kind ? G.lut1(look, turn, p.keys, T.soft) : null, size = /strokes/.test(p.keys.join()) ? 512 : 256, tile = D.TILE ? G.tile(p.keys, scale, size) : null, sharp = [0, 1, 2, 3].map(function (k) { return p.period ? 1 + Math.max(1.1, (p.period[k] || p.period[0]) * scale * 0.5) : 2; });
    if (D.NOISE && !paper) paper = G.paperNoise();
    const no = [0, 0, 0, 0], noise = function (x, y) { const X = (x + 0.5) / scale - 0.5, Y = (y + 0.5) / scale - 0.5, xf = Math.floor(X), yf = Math.floor(Y), fx = X - xf, fy = Y - yf, a = ((yf & 511) * 512 + (xf & 511)) * 4, b = ((yf & 511) * 512 + (xf + 1 & 511)) * 4, c = ((yf + 1 & 511) * 512 + (xf & 511)) * 4, e = ((yf + 1 & 511) * 512 + (xf + 1 & 511)) * 4; for (let k = 0; k < 4; k++) no[k] = ((paper[a + k] * (1 - fx) + paper[b + k] * fx) * (1 - fy) + (paper[c + k] * (1 - fx) + paper[e + k] * fx) * fy) / 255; };
    const Q = [0, 0, 0, 0], table = function (r, g, b) {      // 32x32x32 colours, between their neighbours
      r = cl(r, 0, 1) * 31; g = cl(g, 0, 1) * 31; b = cl(b, 0, 1) * 31; const r0 = Math.min(r | 0, 30), g0 = Math.min(g | 0, 30), b0 = Math.min(b | 0, 30), x = r - r0, y = g - g0, z = b - b0, at = (g0 * 1024 + b0 * 32 + r0) * 4;
      for (let k = 0; k < 4; k++) { const i = at + k, a = (lut[i] * (1 - x) + lut[i + 4] * x) * (1 - y) + (lut[i + 4096] * (1 - x) + lut[i + 4100] * x) * y, c = (lut[i + 128] * (1 - x) + lut[i + 132] * x) * (1 - y) + (lut[i + 4224] * (1 - x) + lut[i + 4228] * x) * y; Q[k] = (a * (1 - z) + c * z) / 255; }
    };
    const P = [0, 0, 0, 0], light1 = function (l, row, out) { const x = cl(l, 0, 1) * 255, x0 = Math.min(x | 0, 254), f = x - x0, i = (row * 256 + x0) * 4; for (let k = 0; k < 4; k++) out[k] = (lut[i + k] * (1 - f) + lut[i + 4 + k] * f) / 255; };
    const S = G.SKIN, bare = function (r, g, b) {      // how much of the levels skin leaves out: comic-gl.js, "skin goes round the levels"
      const sc = r - Math.min(g, b), gb = g - b, sr = r + 0.0784, d = Math.min(sc - S.pale * r - S.grey / 255, Math.min(S.red + S.per * gb / (Math.max(sc, 0) + 0.004), S.strong) * sr - sc, gb - S.from * sc, S.to * sc - gb); return cl(1.5 + d * 255 / (2 * S.edge), 0, 1);
    };

    const out = new Uint8ClampedArray(W * H * 4), row = function () { return new Float32Array(W * 3); }, one = function () { return new Float32Array(W); };
    const U = one(), V = one(), U1 = one(), V1 = one(), t = row(), mid = row(), here = one(), around = one(), a = points(8, row), b = points(8, row), c = D.REG ? points(8, row) : a, A = points(8, one), B = points(8, one), C = D.REG ? points(8, one) : A, nz = new Float32Array(W * 4);
    const lights = function (from, to) { for (let k = 0; k < 8; k++) for (let x = 0, i = 0; x < W; x++, i += 3) to[k][x] = from[k][i] * L[0] + from[k][i + 1] * L[1] + from[k][i + 2] * L[2]; }, d1 = u.uLine ? [u.uLine[0] * lev.pen, u.uLine[1] / lev.pen, u.uLine[2], u.uLine[3]] : null, wv = new Float32Array(8), wq = new Float32Array(8), way = [0, 0, 0, 0], v3 = [0, 0, 0], col = [0, 0, 0], area = [0, 0, 0], big = Math.hypot(units / 2, high * 0.46);
    const mix = function (to, f) { for (let k = 0; k < 3; k++) col[k] += (to[k] - col[k]) * f; }, inked = function (cover, dot, s) { return cl(cover * s - dot * (s - 1), 0, 1); };

    for (let y = 0; y < H; y++) {
      const ay = (y + 0.5) / H;
      for (let x = 0; x < W; x++) {
        const ax = (x + 0.5) / W; let X = ax, Y = ay;
        if (D.NOISE) { noise(x, y); for (let k = 0; k < 4; k++) nz[x * 4 + k] = no[k]; }
        if (D.WOBBLE) { X += (no[1] - 0.5) * u.uWobble / units; Y += (no[2] - 0.5) * u.uWobble / high; }
        if (D.CUT) { X += (no[3] - 0.5) * u.uCut[3] / units; Y += (0.5 - no[2]) * u.uCut[3] / high; }
        if (D.BURST) { const bx = ax - 0.5, by = ay - 0.46, bd = Math.hypot(bx * 0.8 * units / big, by * 1.25 * high / big), s = frac(Math.sin(Math.floor((Math.atan2(by * high / units, bx) + 3.14159) * 26) * 91.7) * 43758.5) * cl((bd - T.burst) * 2.4, 0, 1) * u.uBurst; X -= bx * s; Y -= by * s; }
        U[x] = X; V[x] = Y; if (D.REG) { U1[x] = X - u.uReg[0] / units; V1[x] = Y - u.uReg[1] / high; }
      }
      mid.fill(0); near.forEach(function (q) { tap(mi, U, V, W, q[0], q[1], t); for (let i = 0; i < W * 3; i++) mid[i] += t[i] / 4; });
      for (let x = 0, i = 0; x < W; x++, i += 3) here[x] = mid[i] * L[0] + mid[i + 1] * L[1] + mid[i + 2] * L[2];
      if (!D.PLAIN) { ra.forEach(function (q, k) { tap(mr, U, V, W, q[0], q[1], a[k]); }); lights(a, A); for (let x = 0; x < W; x++) { let s = 0; for (let k = 0; k < 8; k++) s += A[k][x]; around[x] = s / 8; } }
      if (D.FLAT) { const u1 = D.REG ? U1 : U, v1 = D.REG ? V1 : V; rb.forEach(function (q, k) { tap(mf, u1, v1, W, q[0], q[1], b[k]); }); lights(b, B); if (D.REG) { ra.forEach(function (q, k) { tap(mr, u1, v1, W, q[0], q[1], c[k]); }); lights(c, C); } }
      for (let x = 0, i = 0, j = y * W * 4; x < W; x++, i += 3, j += 4) {
        const h = here[x], ar = around[x], ch = curve(h), dark = D.PLAIN ? 0 : curve(ar) - ch, ax = (x + 0.5) / W, n = x * 4, ti = D.TILE ? ((y % size) * size + x % size) * 4 : 0;
        // the area: eight wedges of three taps, the calm ones count most
        area[0] = mid[i]; area[1] = mid[i + 1]; area[2] = mid[i + 2]; let l0 = h;
        if (D.FLAT) {
          let all = 0; for (let k = 0; k < 8; k++) { const p0 = C[k][x], p1 = B[k][x], p2 = B[(k + 1) & 7][x], s = (p0 - p1) * (p0 - p1) + (p0 - p2) * (p0 - p2) + (p1 - p2) * (p1 - p2), v = T.wedge / (s + T.wedge); wv[k] = v * v; all += wv[k]; }
          for (let k = 0; k < 8; k++) wq[k] = wv[k] + wv[(k + 7) & 7];
          let r = 0, g = 0, e = 0; for (let k = 0; k < 8; k++) { const p0 = c[k], p1 = b[k], f = wv[k], q = wq[k]; r += p0[i] * f + p1[i] * q; g += p0[i + 1] * f + p1[i + 1] * q; e += p0[i + 2] * f + p1[i + 2] * q; }
          const s = 1 / (3 * all), keep = D.LINE ? 0 : 0.45; area[0] = r * s + (mid[i] - r * s) * keep; area[1] = g * s + (mid[i + 1] - g * s) * keep; area[2] = e * s + (mid[i + 2] - e * s) * keep; l0 = area[0] * L[0] + area[1] * L[1] + area[2] * L[2];
          if (D.WIDE) { let R = 0, Gr = 0, E = 0; for (let k = 0; k < 8; k++) { R += b[k][i] / 8; Gr += b[k][i + 1] / 8; E += b[k][i + 2] / 8; } const f = l0 - (R * L[0] + Gr * L[1] + E * L[2]); area[0] = R + f; area[1] = Gr + f; area[2] = E + f; }
        } else if (!D.PLAIN) { l0 = h + cl(ar - h, -T.calm, T.calm); for (let k = 0; k < 3; k++) area[k] += l0 - h; }
        const relief = D.RELIEF ? 1 - cl((-dark - u.uRelief[0]) * u.uRelief[1], 0, 1) : 1; let bareInk = 0;

        // ink on paper
        if (D.LIGHT) {
          const l = lifted(l0, area); light1(l, 0, Q); let ink = D.PATTERN || D.PATTERNS ? inked(Q[3], tile[ti] / 255, sharp[0]) : Q[3];
          if (D.PATTERNS) { light1(l, 1, P); for (let k = 0; k < 4; k++) ink = Math.max(ink, inked(P[k], tile[ti + k] / 255, sharp[k])); }
          ink *= relief; for (let k = 0; k < 3; k++) col[k] = u.uPaper[k] + (Q[k] - u.uPaper[k]) * ink;
        } else if (D.CUT) {
          const l = lifted(l0, area); let ink = cl((u.uCut[0] - l) * T.solid + 0.5, 0, 1);
          if (D.STROKES) {
            const g0 = B[0][x] - B[4][x], g1 = B[1][x] - B[5][x], g2 = B[2][x] - B[6][x], g3 = B[3][x] - B[7][x], gx = g0 + (g1 - g3) * 0.7071, gy = g2 + (g1 + g3) * 0.7071, X = gx * gx - gy * gy, Y = 2 * gx * gy + 0.004;
            way[0] = Math.max(X, 0); way[1] = Math.max(Y, 0); way[2] = Math.max(-X, 0); way[3] = Math.max(-Y, 0); const top = Math.max(way[0], way[1], way[2], way[3]); let s = 0, w = 0; for (let k = 0; k < 4; k++) { const f = Math.pow(way[k] / top, 16); s += f * tile[ti + k] / 255; w += f; }
            ink = Math.max(ink, inked(cl((u.uCut[2] - l) / (u.uCut[2] - u.uCut[1]), 0, 1), s / (w + 1e-7), sharp[0]));
          }
          ink *= relief; for (let k = 0; k < 3; k++) col[k] = u.uPaper[k] + (u.uInk[k] - u.uPaper[k]) * ink;
          if (D.MIDDLE) mix(u.uMid, cl((l - u.uMidAt[0]) * 26 + 0.5, 0, 1) * cl((u.uMidAt[1] - l) * 26 + 0.5, 0, 1) * relief);
        } else if (D.PLATES) {
          if (D.SLIP) {
            const down = Math.max(0, (ay - 0.4) / 0.6), q = [0, 0, 0, 0, 0, 0]; for (let k = 0; k < 3; k++) { const s = u["uSlip" + k], X = U[x] - (s[0] + s[2] * down) / units, Y = V[x] - (s[1] + s[3] * down) / high, far = u.far || 4, r = [0, 0, 0]; [1, -1].forEach(function (f) { tap(mf, [X], [Y], 1, f * 0.3 * far / units, f * 0.4 * far / high, q); for (let e = 0; e < 3; e++) r[e] += q[e] / 2; }); const l = r[0] * L[0] + r[1] * L[1] + r[2] * L[2], f = curve(l) / Math.max(l, 0.02), y0 = cl(r[0] * f, 0, 1) * L[0] + cl(r[1] * f, 0, 1) * L[1] + cl(r[2] * f, 0, 1) * L[2]; v3[k] = y0 + (cl(r[k] * f, 0, 1) - y0) * u.uSat; }
          } else { const f = curve(l0) / Math.max(l0, 0.02); for (let k = 0; k < 3; k++) v3[k] = cl(area[k] * f, 0, 1); const l = v3[0] * L[0] + v3[1] * L[1] + v3[2] * L[2]; for (let k = 0; k < 3; k++) v3[k] = l + (v3[k] - l) * u.uSat; }
          for (let k = 0; k < 3; k++) col[k] = u.uPaper[k];
          for (let k = 0; k < 3; k++) { let q = 0; for (let e = 0; e < 3; e++) q += u.uCover[e] * cl((u.uSteps[e] - v3[k]) * 18 + 0.5, 0, 1); if (!D.TINTS) q = inked(q, tile[ti + k] / 255, sharp[0]); const m = u["uInk" + k]; for (let e = 0; e < 3; e++) col[e] *= 1 + (m[e] - 1) * q; }
          mix(u.uInk, cl((u.uBelow - ch) * T.solid + 0.5, 0, 1) * relief);
        } else {
          const al = area[0] * L[0] + area[1] * L[1] + area[2] * L[2], k0 = lifted(al, area) / Math.max(al, 0.02), own = D.SKIN ? k0 + (1 - k0) * bare(area[0], area[1], area[2]) : k0; table(area[0] * own, area[1] * own, area[2] * own); bareInk = Q[3];
          if (D.COVER) { const ink = D.PATTERN ? inked(Q[3], tile[ti] / 255, sharp[0]) : Q[3]; for (let k = 0; k < 3; k++) col[k] = u.uPaper[k] + (Q[k] - u.uPaper[k]) * ink; } else for (let k = 0; k < 3; k++) col[k] = Q[k];
          if (D.DOTS) mix(u.uPaper, (1 - inked(u.uDots[0], tile[ti] / 255, sharp[0])) * u.uDots[1]);
          if (D.BLACK) mix(u.uInk, cl((u.uBelow - Math.max(al, area[0] * 0.299 + area[1] * 0.587 + area[2] * 0.114) * k0) * T.solid + 0.5, 0, 1) * relief);
        }
        // the line, then what paper and press did to it
        if (D.LINE) { let line = cl((dark - d1[0]) * d1[1], 0, 1) * cl((ar - h) * T.gain - T.floor, 0, 1) * d1[2]; if (D.GAPS) line *= cl((nz[n + 3] - u.uGaps * 0.5 - 0.25) * 14, 0, 1); if (D.LOCAL) for (let k = 0; k < 3; k++) col[k] *= 1 - (1 - d1[3]) * line; else mix(u.uInk, line); }
        if (D.STARVE && nz[n] <= u.uStarve * Math.max(0, nz[n + 1] - 0.27) && col[0] + col[1] + col[2] <= 1.65) mix(u.uPaper, 0.75);
        if (D.PALE) mix(u.uPaper, cl((Math.hypot((ax - 0.5) * 1.095, ay - 0.5) - 0.3) * 2.6, 0, 1) * u.uPale);
        if (D.BRUSH) { const f = cl(bareInk * 2 - 1, 0, 1) * (1 - cl(Math.hypot(col[0] - u.uPaper[0], col[1] - u.uPaper[1], col[2] - u.uPaper[2]) * 12, 0, 1)), s = f * (tile[ti + 3] / 255 - 0.5) * u.uBrush[0]; for (let k = 0; k < 3; k++) col[k] += s; if (nz[n] >= u.uBrush[1]) for (let k = 0; k < 3; k++) col[k] += (0.933 - col[k]) * f; }
        if (D.GRAIN) { const f = (nz[n] - 0.5) * u.uGrain[0], g = (nz[n + 1] - 0.5) * u.uGrain[1]; col[0] += f + g; col[1] += f + g; col[2] += f + g * 0.8; }
        out[j] = col[0] * 255; out[j + 1] = col[1] * 255; out[j + 2] = col[2] * 255; out[j + 3] = 255;
      }
    }
    return { data: out, width: W, height: H, levels: lev };
  }
  const api = { draw: draw };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.ComicCPU = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
