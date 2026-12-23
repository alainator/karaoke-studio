/* Comic looks for a playing video and for stills, on the graphics chip: one WebGL 1 fragment shader pass, driven by the data of
   styles.json (params.look of any style, a variation merged with its parent first: ComicGL.full).

     const g = ComicGL.create(canvas, {quality: "high" | "low"});        null: no WebGL, or a chip without highp: use comic-css.js
                                       steady: false                      without the memory of the frame before (faster; noise shows)
                                       every: 4                           frames between two looks at the light (each waits for the chip)
     g.look(look, turn, {units: 853, crop: {x, y, w, h}});                units: the panel's width in px of a 1280 px page
     g.draw(video)                                                        a frame
     g.still(picture)                                                     one picture for itself: an image, a canvas, an ImageBitmap; then
                                                                          copy the canvas (drawImage) before the next one
     g.levels                                                             the light it measured and `pen`, how much the line's
                                                                          threshold was raised (comic-css.js wants the same)
     const stop = ComicGL.onFrame(video, dt => g.draw(video, null, dt))   for every new picture of the video
   The canvas may be smaller than its place on the page. A lost context (webglcontextlost): create again. look() makes its
   tables in about 15 ms on a PC (the first one 25 to 60), some 0.1 to 0.3 s on a small TV: call it before the page shows. The same
   look object with the same turn again, for the page's next panel, takes a millisecond (so don't change a look in place).

   How a pixel is made. First the panel's part of the video is copied into a 1024x512 texture with its mipmaps: the chip's own
   averaging, so every tap below stands for the area round it (without it the whole costs a quarter more and looks frayed). Then
   the one pass: 4 taps close by against 8 on a ring give the line (darker than its surroundings: one line a contour); those 8 and
   8 farther out give the area (eight wedges, the calm ones count most: a Kuwahara filter without its jumps); a colour table made
   once a look turns that into the print's inks and how much of the paper they cover; a tile with the dots or the hatching decides
   whether this pixel is inked; then the line and the paper's flaws. low: 2 taps, 6 and none. (comic-cpu.js does the same sums
   without a graphics chip, for printing pictures in node.)

   One look isn't drawn at all: the original American page of Encore's screensaver (tone.mode "film"). That is the film's own
   picture, a little darker and stronger, under small black dots: three colour steps and a screen, copied from its CSS number by
   number (film()). It needs no light measured, no tables and no picture before. A playing film gets it by plain CSS on every TV,
   sharper and cheaper (comic-css.js; ComicGL.plain(look) says so); here it is drawn for stills.

   Two things look at the picture first. Its light (32x18 points): the levels. And the line itself (64x36 points): how much of the
   picture it would cover. A soft face needs a low threshold, a crowd or leaves turn into zebra stripes with it, so the threshold
   rises shot by shot until the line keeps to its share (outline.budget).

   Skin keeps the light it has in the video: the levels make a dark room bright, and with it every face white. So skin's colours go
   round the levels, and its inks (tone.skin) are chosen by the video's own light. The looks that have only ink and paper can't mix
   a brown: there skin that is dark in the video never becomes bare paper, it gets the look's dots or hatching, two steps of them
   (shades(), TUNE.brown). In a black-and-white film nobody can tell skin from anything else, so there all of it keeps its tone.

   Why it stands still although a video never does: dots, hatching, paper and grain are fixed to the screen, never random per
   frame; every step (line, inks, dot sizes) is a slope, not a switch; the levels are measured on every frame but follow slowly and
   jump only at a cut; and where the video stands still three quarters of the picture before stay (the steady step).

   Old Android TV WebViews: WebGL 1, no extensions, no loops or arrays in the shader, power-of-two textures but for the video;
   plain ES2015. Pure parts (no WebGL; test.js runs them in node): full, plan, fragment, lut1, lut3, tile, paperNoise, measure,
   skins, Levels, pen, bars, crop, film, plain. */
(function (root) {
  "use strict";
  const hex = function (h) { return [1, 3, 5].map(function (i) { return parseInt(h.slice(i, i + 2), 16); }); };
  const cl = function (v, a, b) { return v < a ? a : v > b ? b : v; };
  const frac = function (v) { return v - Math.floor(v); };
  const toward = function (a, b, t) { return a.map(function (v, i) { return v + (b[i] - v) * t; }); };
  const luma = function (r, g, b) { return 0.299 * r + 0.587 * g + 0.114 * b; };
  /* how light a colour is to the pen: red counts more than for the eye, as through a portrait photographer's orange filter.
     Skin of every shade comes out lighter and smoother, its lines are the eyes and the mouth, not the shadows */
  const ORANGE = [0.46, 0.45, 0.09], RED = [0.78, 0.26, -0.04], light = function (w, r, g, b) { const v = w[0] * r + w[1] * g + w[2] * b; return v < 0 ? 0 : v > 255 ? 255 : v; };
  /* the red filter where a look has heavy blacks or a glow: a face must never drown in either */
  const lightOf = function (look) { const t = look.tone; if (look.light) return look.light === "red" ? RED : ORANGE; return look.black.relief || t.mode === "cut" || t.glow || (look.black.below || 0) >= 74 ? RED : ORANGE; };

  /* how the numbers of styles.json are read; the lab turns these */
  const TUNE = {
    inner: 0.9, simple: 0.2, ring: 0.82, ring0: 1.2, far: 1.65,         // how far the taps lie, in px: close by; the ring = ring * pen + ring0; the outer ring = far * flatten
    from: 0.72, slope: 0.9,                                // the line starts at `from` times the look's threshold and is full `slope` thresholds later
    floor: 0.36, gain: 77,                                 // ... and needs 1.2 levels of the video itself (full at 4.5)
    budget: 0.13, most: 24, tire: 1.4,                     // the line may cover this share of the picture (outline.budget) before its threshold rises, up to `most`; how slowly (seconds)
    calm: 0.014, wedge: 0.0012, soft: 1, solid: 64,        // small differences are noise; how calm a wedge must be; half a band's border in levels; how steep the border of solid black is
    keep: 0.26, still: 0.004, moved: 90, other: 0.25, jump: 0.8, hint: 0.003,   // the steady step: share of the new picture where nothing moves; what counts as moving
    soften: [0.8, 0.62, 0.55],                             // the area a tap stands for (close by, ring, outer ring), as a share of its distance
    burst: 0.56, sat: 1.25,                                // where streaks begin; colours a little stronger (the levels don't do that here)
    brown: [0.33, 0.45, 0.56, 0.66], tan: [0.36, 0.3, 0.07], grey: [7, 13], plate: 0.1,      // skin up to the first light of the video gets a look's darker tone, from the second to the third the lighter one, from the fourth on paper; a strong colour counts as darker (from this saturation on, how much, at most); a film whose colours differ by less is black and white, and there everything counts as darker by `plate`: grey film shows brown skin lighter than an eye sees it
    middle: 2.5, lift: -0.74, sink: 0.35                   // how much the middle of the picture counts for the light; the most it may be lifted and sunk
  };

  // ---------- the data ----------
  const WHOLE = { tone: 1, layout: 1, alt: 1 };     // replaced whole, everything else merges key by key; null takes a key away
  function merge(a, b) {
    if (b === undefined) return a;
    if (b === null || typeof b !== "object" || Array.isArray(b) || typeof a !== "object" || a === null || Array.isArray(a)) return b;
    const o = Object.assign({}, a);
    for (const k in b) { if (b[k] === null) delete o[k]; else o[k] = WHOLE[k] ? b[k] : merge(a[k], b[k]); }
    return o;
  }
  /* a style's whole params (styles: the list in styles.json) */
  function full(styles, id) {
    const s = styles.find(function (x) { return x.id === id; });
    return s ? (s.variation_of ? merge(full(styles, s.variation_of), s.params) : s.params) : null;
  }

  // ---------- light ----------
  /* the light of a small picture (RGBA, some 32x18): its own 2-99 % range and the bend that brings its mean to `mid`.
     bend: t / (bend * (1 - t) + 1), a gamma without a power */
  function measure(px, mid, colour, weights, W, H) {
    const h = new Uint32Array(256), n = px.length / 4, mw = new Float64Array(256); let all = 0, hue = 0; W = W || 32; H = H || 18; weights = weights || ORANGE;
    for (let j = 0, i = 0; j < px.length; j += 4, i++) {
      const v = light(weights, px[j], px[j + 1], px[j + 2]) | 0, x = (i % W + 0.5) / W - 0.5, y = ((i / W | 0) + 0.5) / H - 0.5, w = 1 + TUNE.middle * Math.exp(-(x * x + y * y) / 0.09);   // (the middle of the picture counts more: faces are there)
      h[v]++; mw[v] += w; all += w; hue += Math.max(px[j], px[j + 1], px[j + 2]) - Math.min(px[j], px[j + 1], px[j + 2]);
    }
    let lo = 0, hi = 255, c = 0;
    while (lo < 254 && (c += h[lo]) < n * 0.02) lo++;
    c = 0; while (hi > lo + 1 && (c += h[hi]) < n * 0.01) hi--;
    const span = colour ? 120 : 84;                 // (a flat picture's noise isn't blown up)
    if (hi - lo < span) { const m = (hi + lo) / 2; lo = Math.max(0, Math.min(m - span / 2, 255 - span)); hi = lo + span; }
    let sum = 0; for (let v = 0; v < 256; v++) sum += mw[v] * cl((v - lo) / (hi - lo), 0, 1);
    const mean = cl(sum / all, 0.04, 0.96), b = (mean / mid - 1) / (1 - mean);
    return { lo: lo, hi: hi, bend: cl(b, TUNE.lift, weights === RED ? 0 : TUNE.sink), grey: cl((TUNE.grey[1] - hue / n) / (TUNE.grey[1] - TUNE.grey[0]), 0, 1) };   // (a bright wall behind somebody must not turn the face black: hardly ever darker, in the looks with heavy blacks never, but freely lighter)
  }
  /* the levels of a light (0-1) */
  const curve = function (v, lev) { const t = cl((v * 255 - lev.lo) / (lev.hi - lev.lo), 0, 1); return t / (lev.bend * (1 - t) + 1); };
  /* how many times higher the line's threshold must be for this picture, 1 or more, so that the line keeps to its share of it.
     here: the light close by at some points of the picture (0-1); more: what the ring round them is lighter by; line: plan().line */
  function pen(here, more, lev, line) {
    const n = here.length, H = new Float32Array(97), unit = line.from / 8; let all = 0;      // (a histogram: how much line there would be, by how dark it is, in eighths of the threshold)
    for (let i = 0; i < n; i++) {
      const gate = cl(more[i] * TUNE.gain - TUNE.floor, 0, 1); if (!gate) continue; const v = curve(here[i], lev); if (v < line.below) continue;   // (on solid black nobody sees a line)
      const d = curve(here[i] + more[i], lev) - v; if (d > line.from) { H[Math.min(96, d / unit | 0)] += gate; all += gate; }
    }
    if (all <= line.budget * n) return 1;
    const share = function (f) { let s = 0; for (let k = 8 * f | 0; k < 97; k++) s += H[k] * cl(((k + 0.5) * unit - line.from * f) / (line.width * f), 0, 1); return s / n; };
    let a = 1, b = line.most; if (share(1) <= line.budget) return 1; if (share(b) > line.budget) return b;
    for (let k = 0; k < 7; k++) { const m = (a + b) / 2; if (share(m) > line.budget) a = m; else b = m; }
    return b;
  }
  /* follows the light of a video: slowly within a shot, at once at a cut. feed(px, mid, colour, weights, seconds since the last, a
     function that says for some levels how high the line's threshold must be) */
  function Levels() { this.now = null; this.last = null; this.cut = false; }
  Levels.prototype.feed = function (px, mid, colour, weights, dt, pen) {
    const m = measure(px, mid, colour, weights), n = px.length / 4, last = this.last;
    let diff = 0, hist = 0;
    if (last && last.length === px.length) {
      const a = new Int32Array(16), step = 16;
      for (let j = 0; j < px.length; j += 4) { const y0 = light(ORANGE, last[j], last[j + 1], last[j + 2]), y1 = light(ORANGE, px[j], px[j + 1], px[j + 2]); diff += Math.abs(y1 - y0); a[(y0 / step) | 0]--; a[(y1 / step) | 0]++; }
      diff /= n; for (let k = 0; k < 16; k++) hist += Math.abs(a[k]); hist /= 2 * n;
    }
    this.cut = !last || diff > 26 || (diff > 12 && hist > 0.3);
    this.last = new Uint8ClampedArray(px);
    if (this.cut || !this.now) { m.pen = pen ? pen(m) : 1; this.now = m; return this.now; }
    const t = Math.min(dt || 0.04, 0.5), k = 1 - Math.exp(-t / 0.9), o = this.now;
    this.now = { lo: o.lo + (m.lo - o.lo) * k, hi: o.hi + (m.hi - o.hi) * k, bend: o.bend + (m.bend - o.bend) * k, grey: o.grey + (m.grey - o.grey) * k };
    this.now.pen = pen ? o.pen + (pen(this.now) - o.pen) * (1 - Math.exp(-t / TUNE.tire)) : 1;
    return this.now;
  };
  /* a video's own black bars, in shares of its width and height, on both sides alike. px: RGBA of a still. null: too dark to tell
     (a fade, a black first frame): ask again later. For a playing video take the least of several frames */
  function bars(px, W, H) {
    const lit = function (x, y) { const j = (y * W + x) * 4; return px[j] + px[j + 1] + px[j + 2] >= 72 ? 1 : 0; };
    const row = function (y) { let n = 0; for (let x = 0; x < W; x += 2) n += lit(x, y); return n < W / 2 * 0.012; };
    const col = function (x) { let n = 0; for (let y = 0; y < H; y += 2) n += lit(x, y); return n < H / 2 * 0.012; };
    let t = 0, d = 0, l = 0, r = 0;
    while (t < H * 0.3 && row(t)) t++; while (d < H * 0.3 && row(H - 1 - d)) d++; while (l < W * 0.35 && col(l)) l++; while (r < W * 0.35 && col(W - 1 - r)) r++;
    if (Math.min(t, d) >= H * 0.3 || Math.min(l, r) >= W * 0.35) return null;
    return { x: Math.min(l, r) / W, y: Math.min(t, d) / H };
  }
  /* the part of the video a panel shows: without its bars, cut to the panel's shape (heads stay in), a hair closer so that no
     tap near the edge meets a bar. sw, sh: the video's size; pw, ph: the panel's shape */
  function crop(sw, sh, bar, pw, ph) {
    let x = bar ? bar.x : 0, y = bar ? bar.y : 0, w = 1 - 2 * x, h = 1 - 2 * y;
    const shape = pw / ph, own = (w * sw) / (h * sh);
    if (own > shape) { const n = w * shape / own; x += (w - n) / 2; w = n; } else { const n = h * own / shape; y += (h - n) * 0.38; h = n; }
    const e = 0.006;
    return { x: x + w * e, y: y + h * e, w: w * (1 - 2 * e), h: h * (1 - 2 * e) };
  }

  // ---------- the tables: colour -> ink and how much of the paper it covers ----------
  const hsv = function (r, g, b) { const m = Math.max(r, g, b), d = m - Math.min(r, g, b); let h = 0; if (d) h = m === r ? (g - b) / d : m === g ? 2 + (b - r) / d : 4 + (r - g) / d; return [(h * 60 + 360) % 360, m ? d / m : 0, m, d]; };
  const inHue = function (h, q) { return q[0] <= q[1] ? h >= q[0] && h < q[1] : h >= q[0] || h < q[1]; };
  const inside = function (h, q) { const w = (q[1] - q[0] + 360) % 360 || 360, d = (h - q[0] + 360) % 360; return w === 360 ? 180 : d < w ? Math.min(d, w - d) : -Math.min(d - w, 360 - d); };      // how many degrees inside a stretch of hues (outside: less than 0)
  const DARK = 84;                                  // below this light a hue is mostly noise: it has to be stronger to count
  const near = function (v, l) { return l.reduce(function (a, b) { return Math.abs(b - v) < Math.abs(a - v) ? b : a; }); };
  /* is this skin? Every shade of it lies in one window of hue and saturation, whatever the light: measured on the faces of 95 songs
     (four fifths of their skin is in it, a quarter of what is round them: wood, sand, brown hair). Red cloth and yellow walls aren't */
  const SKIN = { pale: 0.08, grey: 5, red: 0.66, per: 0.7, strong: 0.84, from: -0.33, to: 0.68, least: 30, dim: [84, 132], edge: 6 };
  /* every border between two inks that hangs on a hue or a saturation is a slope of `edge` levels to both sides, measured in the
     colour itself: a wall or a sky that lies right on such a border then gets a calm mixture and no marble */
  const share = function (d) { return cl(0.5 + d / (2 * SKIN.edge), 0, 1); };       // d: how far inside, in levels
  function skinny(r, g, b) { const c = r - Math.min(g, b), h = (g - b) / (Math.max(c, 0) + 1), k = r + 20; return share(Math.min(c - SKIN.pale * r - SKIN.grey, Math.min(SKIN.red + SKIN.per * h, SKIN.strong) * k - c, g - b - SKIN.from * c, SKIN.to * c - g + b, r - SKIN.least)); }
  function rampAt(st, f) { let k = 0; while (k < st.length - 2 && f > st[k + 1][0]) k++; return toward(hex(st[k][1]), hex(st[k + 1][1]), cl((f - st[k][0]) / (st[k + 1][0] - st[k][0]), 0, 1)); }
  /* a look's colour rule as a function (r, g, b 0-255 after the levels) -> [r, g, b, a]. Spot inks: a is the share the
     pattern covers (1: a flat ink). Palettes: a tells solid black (0), an ink (0.5) and bare paper (1) apart. bare: without the
     solid blacks; all: skin like everything else */
  function rule(look, turn, bare, all) {
    const t = look.tone, mode = t.mode, ink = hex(look.black.color), paper = hex(look.paper.colors[turn % look.paper.colors.length]);
    const wt = lightOf(look), swing = t.swings ? t.swings[turn % t.swings.length] : null, sat = (look.saturation == null ? 1 : look.saturation) * (swing ? swing.sat : 1) * TUNE.sat, con = look.contrast || 1, below = look.black.below || 0;
    const name = function (c) { return c === "paper" ? paper : c === "ink" ? ink : hex(c); };
    let f;
    if (mode === "palette") {
      const inks = t.inks.map(function (k) { return { hue: k.hue, c: hex(k.color) }; }), ground = t.grounds[turn % t.grounds.length].map(function (n) { return [n[0], name(n[1]), n[1] === "paper"]; });
      f = function (r, g, b) {
        const l = light(wt, r, g, b), q = hsv(r, g, b), much = share(q[3] - t.min_sat * Math.max(q[2], DARK)); let o = paper.concat(1), n = 0; const c = [0, 0, 0];
        for (let k = 0; k < ground.length; k++) if (l < ground[k][0]) { o = ground[k][1].concat(ground[k][2] ? 1 : 0.5); break; }
        if (much) for (let k = 0; k < inks.length; k++) { const w = share(inside(q[0], inks[k].hue) * q[3] / 60); n += w; for (let i = 0; i < 3; i++) c[i] += inks[k].c[i] * w; }
        if (!n) return o; for (let i = 0; i < 3; i++) c[i] /= n;
        return toward(o, (l > t.steps[1] ? toward(c, paper, t.tint) : l < t.steps[0] ? toward(c, ink, t.shade) : c).concat(0.5), much);
      };
    } else if (mode === "hsv") {
      f = function (r, g, b) {
        const q = hsv(r, g, b), v = near(q[2], t.values), top = Math.max(q[2], DARK * 0.7), x = q[0] * t.hues / 360, x0 = Math.floor(x), h = ((x0 + share((x - x0 - 0.5) * q[3] * 6 / t.hues)) * 6 / t.hues) % 6, k = h | 0;
        let s = t.saturations[0]; for (let i = 1; i < t.saturations.length; i++) s += (t.saturations[i] - t.saturations[i - 1]) * share(q[3] - (t.saturations[i] + t.saturations[i - 1]) / 2 * top);
        const e = h - k, p = v * (1 - s), a = v * (1 - s * e), c = v * (1 - s * (1 - e));
        return [[v, c, p], [a, v, p], [p, v, c], [p, a, v], [c, p, v], [v, p, a]][k].concat(0);
      };
    } else if (mode === "spot") {
      const rules = t.sets[turn % t.sets.length].map(function (k) { return { c: hex(k.color), hue: k.hue, min: k.min_sat || 0, from: k.from, to: k.to, a: k.shape ? k.coverage : 1 }; });
      f = function (r, g, b) {
        const l = light(wt, r, g, b), q = hsv(r, g, b); let first = null;
        for (let k = 0; k < rules.length; k++) { const u = rules[k]; if (l < u.from || l >= u.to) continue; first = first || u; if (u.hue && (q[3] / Math.max(q[2], DARK) < u.min || !inHue(q[0], u.hue))) continue; return u.c.concat(u.a); }
        return (first || rules.reduce(function (a, u) { return Math.min(Math.abs(l - u.from), Math.abs(l - u.to)) < Math.min(Math.abs(l - a.from), Math.abs(l - a.to)) ? u : a; })).c.concat(0);   // (bare paper keeps the nearest ink's colour, so an edge between them is never grey)
      };
    } else {                                        // colour: the picture's own, in steps or smooth
      const lift = t.lift || 0, range = ((t.top || 236) - lift) / 255, cast = (swing && swing.cast) || t.cast || [1, 1, 1], step = t.levels ? 255 / (t.levels - 1) : 0, near1 = function (v) { return step ? Math.round(v / step) * step : v; };
      f = function (r, g, b) {
        r = near1(r); g = near1(g); b = near1(b);
        let o = [cl(lift + r * cast[0] * range, 0, 255), cl(lift + g * cast[1] * range, 0, 255), cl(lift + b * cast[2] * range, 0, 255)];
        if (t.glow) o = toward(o, rampAt(t.glow.stops, light(wt, r, g, b) / 255), t.glow.amount);
        return o.concat(0);
      };
    }
    const dyed = function (r, g, b) {               // contrast, saturation, the solid blacks: all in the table, none in the shader
      r = cl(127.5 + (r - 127.5) * con, 0, 255); g = cl(127.5 + (g - 127.5) * con, 0, 255); b = cl(127.5 + (b - 127.5) * con, 0, 255);
      const y = luma(r, g, b);
      if (!bare && Math.max(light(wt, r, g, b), y) < below) return ink.concat(mode === "spot" ? 1 : 0);
      return f(cl(y + (r - y) * sat, 0, 255), cl(y + (g - y) * sat, 0, 255), cl(y + (b - y) * sat, 0, 255));
    };
    const skin = all ? null : skins(look, turn); if (!skin) return dyed;
    return function (r, g, b) { const q = skin(r, g, b); return !q ? dyed(r, g, b) : q[4] < 1 ? toward(dyed(r, g, b), q, q[4]) : q.slice(0, 4); };
  }
  /* The looks of ink and paper: the light (after the levels, 0-1) of their two tones between solid black and bare paper, the darker one and the
     lighter one; null: a look that keeps skin's colour or its grey by itself. */
  function shades(look) {
    const t = look.tone, con = look.contrast || 1, un = function (v) { return (127.5 + (v - 127.5) / con) / 255; }, below = look.black.below || 0; let at = [];
    if (t.mode === "bands") { let from = 0; t.bands.forEach(function (b) { if (b.fill !== "solid" && b.fill !== "paper" && !(b.coverage < 0.1)) at.push([from, b.to]); from = b.to; }); }
    else if (t.mode === "spot") { t.sets[0].concat(t.sets[t.sets.length - 1]).forEach(function (b) { const q = [Math.max(b.from, below), b.to]; if (q[1] < 256 && !at.some(function (a) { return a[1] === q[1]; })) at.push(q); }); at.sort(function (a, b) { return a[1] - b[1]; }); at.forEach(function (a, i) { if (i) a[0] = Math.max(a[0], at[i - 1][1]); }); }
    else if (t.mode === "cut" && t.cuts) { const d = t.cuts[1] - t.cuts[0]; at = [[t.cuts[0], t.cuts[0] + d * 0.7], [t.cuts[0] + d * 0.4, t.cuts[1]]]; }
    else return null;
    if (!at.length) return null; const mid = function (a) { return un((a[0] + a[1]) / 2); }, n = at.length, one = t.mode === "spot"; return [mid(at[one ? 0 : Math.max(0, n - 2)]), mid(at[one ? 0 : n - 1])];      // (spot inks: the lighter tone is often a blue)
  }
  /* the most light a point of the picture may get from the levels. c: its colour in the video (0-1), raw: its light there, tone: shades(), grey: how
     black and white the film is. 1: whatever the levels say. (skinny() again, in numbers of 0-1) */
  function skinPart(r, g, b) { const S = SKIN, sc = r - Math.min(g, b), gb = g - b, sr = r + 0.0784; return Math.min(sc - S.pale * r - S.grey / 255, Math.min(S.red + S.per * gb / (Math.max(sc, 0) + 0.004), S.strong) * sr - sc, gb - S.from * sc, S.to * sc - gb) * 255 / (2 * S.edge); }
  function most(r, g, b, raw, tone, grey) {
    const B = TUNE.brown, T = TUNE.tan, much = Math.max(cl(1 + skinPart(r, g, b), 0, 1), grey), v = raw - cl(((r - Math.min(g, b)) / (r + 0.0784) - T[0]) * T[1], -T[2], T[2]) - TUNE.plate * grey;
    const a = tone[0] + (tone[1] - tone[0]) * cl((v - B[0]) / (B[1] - B[0]), 0, 1); return 1 + (a + (1 - a) * cl((v - B[2]) / (B[3] - B[2]), 0, 1) - 1) * much;
  }
  /* skin in a palette: one of a few inks by the video's own light (tone.skin: [[up to this light, ink]...]; the shader leaves skin's
     colours as they are), a strong colour counting as a little darker: under the same lamp brown skin has more of it than pink. A
     look that names none gets the ink of skin's hue, and in two darker steps the same ink printed over itself. Gives a function
     (r, g, b of the video) -> [r, g, b, a, share], null where there is no skin; or null: this look has no such rule */
  function skins(look, turn) {
    const t = look.tone; if (t.mode !== "palette") return null;
    const paper = hex(look.paper.colors[turn % look.paper.colors.length]), wt = lightOf(look), base = t.inks.find(function (k) { return inHue(26, k.hue); }), again = function (much, light) { return hex(base.color).map(function (v) { return Math.pow(v / 255, much) * light * 255; }).concat(0.5); };
    const list = t.skin ? t.skin.map(function (k) { return [k[0], k[1] === "paper" ? paper.concat(1) : hex(k[1]).concat(0.5)]; }) : base ? [[SKIN.dim[0], again(2, 0.74)], [SKIN.dim[1], again(1.6, 0.93)], [256, hex(base.color).concat(0.5)]] : null;
    return list && function (r, g, b) {
      const part = skinny(r, g, b); if (!part) return null;
      const l = light(wt, r, g, b) - cl(((r - Math.min(g, b)) / (r + 20) - 0.36) * 90, -22, 22); return (list.find(function (q) { return l < q[0]; }) || list[list.length - 1])[1].concat(part);
    };
  }
  /* 32x32x32 colours in a 1024x32 picture (blue: which of the 32 squares). Each entry is the mean of the 8 corners round it, so a
     border between two inks lies where it should and is a short slope */
  function lut3(look, turn) {
    const N = 32, f = rule(look, turn, true), S = 255 / (N - 1), out = new Uint8Array(N * N * N * 4), at = function (r, g, b) { return (g * N * N + b * N + r) * 4; }, spot = look.tone.mode === "spot";
    if (look.tone.mode === "colour" && !look.tone.levels) {
      for (let g = 0; g < N; g++) for (let b = 0; b < N; b++) for (let r = 0; r < N; r++) { const o = f(r * S, g * S, b * S), j = at(r, g, b); for (let k = 0; k < 3; k++) out[j + k] = o[k] + 0.5; out[j + 3] = o[3] * 255 + 0.5; }
      return out;
    }
    const M = N + 1, C = new Float32Array(M * M * M * 4), edge = []; for (let i = 0; i < M; i++) edge.push(cl((i - 0.5) * S, 0, 255));
    for (let g = 0, j = 0; g < M; g++) for (let b = 0; b < M; b++) for (let r = 0; r < M; r++, j += 4) { const o = f(edge[r], edge[g], edge[b]), w = spot ? o[3] : 1; C[j] = o[0] * w; C[j + 1] = o[1] * w; C[j + 2] = o[2] * w; C[j + 3] = o[3]; }   // (a spot ink counts by its cover: no grey rims)
    const near8 = [0, 4, 4 * M, 4 * M + 4, 4 * M * M, 4 * M * M + 4, 4 * M * M + 4 * M, 4 * M * M + 4 * M + 4];
    for (let g = 0; g < N; g++) for (let b = 0; b < N; b++) for (let r = 0; r < N; r++) {
      const c = ((g * M + b) * M + r) * 4, j = at(r, g, b); let R = 0, G = 0, B = 0, A = 0; for (let k = 0; k < 8; k++) { const q = c + near8[k]; R += C[q]; G += C[q + 1]; B += C[q + 2]; A += C[q + 3]; }
      let n = 8; if (spot) { if (A > 0) n = A; else { const o = f(r * S, g * S, b * S); R = o[0] * 8; G = o[1] * 8; B = o[2] * 8; } }
      out[j] = R / n + 0.5; out[j + 1] = G / n + 0.5; out[j + 2] = B / n + 0.5; out[j + 3] = A / 8 * 255 + 0.5;
    }
    return out;
  }
  /* looks that only see light: 256x2. First row: ink colour and how much it covers (flat, solid, or the look's one pattern);
     second row: up to four patterns' own cover. soft: half the width of the slope between two bands, in levels */
  function lut1(look, turn, pats, soft) {
    const t = look.tone, ink = hex(look.black.color), paper = hex(look.paper.colors[turn % look.paper.colors.length]), con = look.contrast || 1, below = look.black.below || 0;
    const top = [], cov = [];
    for (let v = 0; v < 256; v++) {
      const l = cl(127.5 + (v - 127.5) * con, 0, 255); let c = ink.concat(0); const p = [0, 0, 0, 0];
      if (t.mode === "bands") {
        const q = t.bands.find(function (b) { return l < b.to; }) || t.bands[t.bands.length - 1];
        if (q.fill === "solid") c = ink.concat(1); else if (q.fill === "flat") c = hex(q.color).concat(1);
        else if (q.shape) { if (pats.length > 1) p[pats.indexOf(patKey(q))] = q.coverage; else c = ink.concat(q.coverage); }
      } else if (t.mode === "spot") {
        const rules = t.sets[turn % t.sets.length], q = rules.find(function (b) { return l >= b.from && l < b.to; });
        if (l < below) c = ink.concat(1); else if (q) c = hex(q.color).concat(q.shape ? q.coverage : 1);
        else c = hex(rules.reduce(function (a, u) { return Math.min(Math.abs(l - u.from), Math.abs(l - u.to)) < Math.min(Math.abs(l - a.from), Math.abs(l - a.to)) ? u : a; }).color).concat(0);
      } else if (t.mode === "ramp") c = rampAt(t.sets[turn % t.sets.length], l / 255).concat(1);
      else c = (l < below ? ink : toward(ink, paper, Math.pow(l / 255, t.gamma || 1))).concat(1);   // duotone
      top.push(c); cov.push(p);
    }
    const out = new Uint8Array(256 * 2 * 4), w = t.mode === "ramp" || (t.mode === "duotone" && !below) ? 0 : soft;
    for (let v = 0; v < 256; v++) {
      const s = [0, 0, 0, 0], p = [0, 0, 0, 0]; let n = 0;
      for (let d = -w; d <= w; d++) { const c = top[cl(v + d, 0, 255)], q = cov[cl(v + d, 0, 255)], a = c[3]; s[0] += c[0] * a; s[1] += c[1] * a; s[2] += c[2] * a; s[3] += a; for (let k = 0; k < 4; k++) p[k] += q[k]; n++; }
      const c = s[3] ? [s[0] / s[3], s[1] / s[3], s[2] / s[3]] : top[v];
      for (let k = 0; k < 3; k++) out[v * 4 + k] = c[k] + 0.5;
      out[v * 4 + 3] = s[3] / n * 255 + 0.5;
      for (let k = 0; k < 4; k++) out[(256 + v) * 4 + k] = p[k] / n * 255 + 0.5;
    }
    return out;
  }

  // ---------- the tile: dots and hatching, fixed to the screen ----------
  const patKey = function (q) { return q.shape + "|" + (q.angle == null ? 45 : q.angle) + "|" + (q.period || 5); };
  let CDF = null;
  function cdf() {                                  // evens out a round-dots-then-round-holes screen: x % cover inks x % of it
    if (CDF) return CDF;
    const n = 256, h = new Float64Array(1025); CDF = new Float32Array(1025);
    for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) h[((0.5 - (Math.cos(2 * Math.PI * (x + 0.5) / n) + Math.cos(2 * Math.PI * (y + 0.5) / n)) / 4) * 1024) | 0]++;
    for (let k = 0, s = 0; k < 1025; k++) { s += h[k]; CDF[k] = s / n / n; }
    return CDF;
  }
  /* four patterns in one picture, `size` canvas pixels a side (a power of two), repeating without a seam: the angles and periods
     give way by a hair for that. Each value is the cover from which the pixel is inked. scale: canvas pixels a px */
  function tile(keys, scale, size) {
    const out = new Uint8Array(size * size * 4), T = cdf(), wave = new Float32Array(1024); for (let k = 0; k < 1024; k++) wave[k] = Math.cos(2 * Math.PI * (k + 0.5) / 1024);
    keys.forEach(function (key, ch) {
      const s = key.split("|"), shape = s[0], th = +s[1] * Math.PI / 180, p = +s[2] * scale, a = Math.round(size * Math.cos(th) / p), b = Math.round(size * Math.sin(th) / p);
      for (let y = 0, j = ch; y < size; y++) for (let x = 0; x < size; x++, j += 4) {
        const u = ((x + 0.5) * a + (y + 0.5) * b) / size, v = ((y + 0.5) * a - (x + 0.5) * b) / size, ru = u - Math.floor(u), rv = v - Math.floor(v), fu = Math.abs(ru - 0.5), fv = Math.abs(rv - 0.5); let t;
        if (shape === "dots") t = Math.min(1, Math.PI * (fu * fu + fv * fv));
        else if (shape === "screen") t = T[((0.5 - (wave[(ru * 1024) | 0] + wave[(rv * 1024) | 0]) / 4) * 1024) | 0];
        else if (shape === "linescreen") t = Math.min(1, fv * 1.5 + fu * 0.5);
        else if (shape === "cross") t = Math.min(fv, fu) * 2;
        else { t = fv * 2; if (shape === "strokes") { const o = Math.floor(v) * 12.9898, r = frac(Math.sin(o + Math.floor(u / 5 + frac(Math.sin(o) * 43758.5453)) * 78.233) * 43758.5453); t = r < 0.22 ? 1 : Math.min(1, t * (0.8 + r * 0.4)); } }   // (lines that break off now and then)
        out[j] = t * 255;
      }
    });
    return out;
  }
  /* the paper: 512 px that repeat. r: fine, a value a px; g, b: two slow ones, blobs of 24 px; a: blobs of 9 px */
  function paperNoise() {
    const S = 512, out = new Uint8Array(S * S * 4); let a = 12345;
    const rnd = function () { a = (Math.imul(a, 1103515245) + 12345) & 0x7fffffff; return a / 0x7fffffff; };
    for (let i = 0; i < S * S; i++) { rnd(); out[i * 4] = rnd() * 255; }
    const f = new Float32Array(S * S), g = new Float32Array(S * S);
    [[1, 9], [2, 9], [3, 3]].forEach(function (q) {    // white noise blurred three times over (round blobs, no grid), then stretched
      const R = q[1]; for (let i = 0; i < S * S; i++) { rnd(); f[i] = rnd(); }
      const pass = function (from, to, along, across) { for (let o = 0; o < S; o++) { let sum = 0; for (let k = -R; k <= R; k++) sum += from[o * across + ((k + S) % S) * along]; for (let k = 0; k < S; k++) { to[o * across + k * along] = sum / (2 * R + 1); sum += from[o * across + ((k + R + 1) % S) * along] - from[o * across + ((k - R + S) % S) * along]; } } };
      for (let n = 0; n < 3; n++) { pass(f, g, 1, S); pass(g, f, S, 1); }
      let m = 0, v = 0; for (let i = 0; i < S * S; i++) m += f[i]; m /= S * S; for (let i = 0; i < S * S; i++) v += (f[i] - m) * (f[i] - m); v = Math.sqrt(v / S / S);
      for (let i = 0; i < S * S; i++) out[i * 4 + q[0]] = cl(127.5 + (f[i] - m) / v * 58, 0, 255);
    });
    return out;
  }

  // ---------- the film's own picture under dots ----------
  /* the steps of CSS filters, brightness, saturate and contrast in this order, as one matrix: rows of three for r, g, b, and what
     is added to each. A screen of black dots, `dark` strong, lies on the film before them, as in Encore 0.18.
     scale: canvas pixels a px. step: from dot to dot in canvas pixels. A dot is black up to `from` of the way from its middle to
     the corner of its square and gone at `to`, as a CSS gradient draws it: at 12 pixels a step (our TVs) the same 24 pixels. Where
     the step is no whole number, or small, the edge gets a pixel wide instead, so that no dot is fatter than the next. Under 3
     pixels a step there is no room for dots: their mean grey */
  function film(look, scale) {
    const t = look.tone, b = t.brightness, s = t.saturate, c = t.contrast, d = t.dots, eye = [0.213, 0.715, 0.072], own = d.period * scale, whole = Math.round(own), crisp = whole >= 10 && Math.abs(own - whole) < own * 0.03, step = crisp ? whole : own, r = (d.from + d.to) * Math.SQRT1_2 / 2;
    return { rows: [0, 1, 2].map(function (i) { return eye.map(function (w, k) { return b * c * (w * (1 - s) + (i === k ? s : 0)); }); }), add: 0.5 - 0.5 * c, step: step, dark: own < 3 ? d.dark * Math.PI * r * r : d.dark,
      edge: own < 3 ? [2, 1] : crisp ? [d.to * Math.SQRT1_2, 1 / ((d.to - d.from) * Math.SQRT1_2)] : [r + 0.5 / step, step] };      // (black: (edge[0] - how far from the dot's middle, in steps) * edge[1])
  }
  /* how much of a dot lies on the pixel x, y: 0-1 */
  const dotAt = function (f, x, y) { const u = frac((x + 0.5) / f.step) - 0.5, v = frac((y + 0.5) / f.step) - 0.5; return cl((f.edge[0] - Math.sqrt(u * u + v * v)) * f.edge[1], 0, 1); };
  /* true: a playing film gets this look from comic-css.js on every TV, whatever its chip can do */
  const plain = function (look) { return look.tone.mode === "film"; };

  // ---------- a look -> what the shader needs ----------
  /* defs: the parts of the shader this look uses (looks that use the same parts share a program); uni: its numbers; lut, tile:
     what to draw into the textures. All lengths in px of a 1280 px page */
  function plan(look, turn, low, steady) {
    turn = turn || 0;
    if (plain(look)) return { defs: { FILM: 1 }, uni: {}, keys: [], table: null, line: null, colour: true, mid: 0.5, weights: ORANGE, period: null, film: film(look, 1) };
    const t = look.tone, mode = t.mode, o = look.outline || {}, fx = look.effects || {}, reg = look.register || {}, paper = look.paper, con = look.contrast || 1;
    const defs = {}, uni = {}, keys = [];
    const light = mode === "bands" || mode === "duotone" || mode === "ramp" || (mode === "spot" && !t.sets.some(function (s) { return s.some(function (k) { return k.hue; }); }));
    const own = function (list) { list.forEach(function (q) { if (q.shape && keys.indexOf(patKey(q)) < 0) keys.push(patKey(q)); }); };
    let table, line = null;
    if (mode === "separate") {
      defs.PLATES = 1;
      const by = { r: 0, g: 1, b: 2 }, at = [null, null, null]; t.inks.forEach(function (k) { at[by[k.absorbs]] = k; });
      at.forEach(function (k, i) { keys.push((t.middle === "lines" ? "linescreen" : "screen") + "|" + k.angle + "|" + (t.period || 5)); uni["uInk" + i] = hex(k.color).map(function (v) { return v / 255; }); });
      if (t.flat) defs.TINTS = 1;
      const c = t.coverages || [0.25, 0.5, 1], st = t.steps;
      uni.uSteps = st.map(function (v) { return (127.5 + ((255 - v) - 127.5) / con) / 255; }); uni.uCover = [c[0], c[1] - c[0], c[2] - c[1]];
      uni.uSat = (look.saturation == null ? 1 : look.saturation) * TUNE.sat; uni.uBelow = (127.5 + ((look.black.below || 0) - 127.5) / con) / 255;
      if (at.some(function (k) { return k.dx || k.dy || k.page_x || k.page_y; })) { defs.SLIP = 1; at.forEach(function (k, i) { uni["uSlip" + i] = [k.dx || 0, k.dy || 0, k.page_x || 0, k.page_y || 0]; }); }
    } else if (mode === "cut") {
      defs.CUT = 1; keys.push("lines|0|" + t.period, "lines|45|" + t.period, "lines|90|" + t.period, "lines|135|" + t.period);
      const un = function (v) { return (127.5 + (v - 127.5) / con) / 255; };
      uni.uCut = [un(t.black), t.cuts ? un(t.cuts[0]) : 2, t.cuts ? un(t.cuts[1]) : 3, (t.facet || 0)];
      if (t.middle_ink) { defs.MIDDLE = 1; uni.uMid = hex(t.middle_ink.color).map(function (v) { return v / 255; }); uni.uMidAt = [un(t.middle_ink.from), un(t.middle_ink.to)]; }
      if (t.cuts) defs.STROKES = 1;
    } else if (light) {
      defs.LIGHT = 1;
      if (mode === "bands") own(t.bands); else if (mode === "spot") own(t.sets[turn % t.sets.length]);
      if (keys.length === 1) defs.PATTERN = 1; else if (keys.length > 1) defs.PATTERNS = 1;
      table = { kind: 1 };
    } else {
      if (mode === "spot") { own(t.sets[turn % t.sets.length]); defs.COVER = 1; if (keys.length) defs.PATTERN = 1; }
      if (t.dots) { defs.DOTS = 1; keys.push("dots|" + t.dots.angle + "|" + t.dots.period); uni.uDots = [t.dots.coverage, t.dots.fade]; }
      table = { kind: 3 }; if (look.black.below) { defs.BLACK = 1; uni.uBelow = (127.5 + (look.black.below - 127.5) / con) / 255; }      // (the blacks aren't in the table: there their border would be a smudge)
    }
    // the line
    if (o.strength) {
      const pen = o.pen + 2 * (o.widen || 0), th = o.threshold / 255 / con;
      defs.LINE = 1; uni.uLine = [th * (o.soft ? TUNE.from + 0.08 : TUNE.from), 1 / (th * (o.soft ? 0.5 + o.soft / o.threshold : o.simplify ? TUNE.slope * 0.55 : TUNE.slope)), o.strength, o.local == null ? 0 : o.local];
      line = { from: uni.uLine[0], width: 1 / uni.uLine[1], budget: o.budget || TUNE.budget, most: Math.max(TUNE.most / o.threshold, 1.8), below: (127.5 + ((look.black.below || (mode === "cut" ? t.black : 0)) - 127.5) / con) / 255 };
      if (o.local != null) defs.LOCAL = 1;
      if (o.gaps) { defs.GAPS = 1; uni.uGaps = o.gaps; }
      if (o.wobble) { defs.WOBBLE = 1; uni.uWobble = o.wobble * 2; }
      uni.inner = o.simplify ? TUNE.inner * (0.8 + TUNE.simple * o.simplify) : TUNE.inner; uni.ring = TUNE.ring * pen + TUNE.ring0;
    } else { uni.inner = TUNE.inner; uni.ring = look.flatten ? 0.75 * look.flatten + 1 : 3; }
    if (look.black.relief && (mode === "bands" || mode === "cut" || look.black.below)) { defs.RELIEF = 1; uni.uRelief = [look.black.relief * 0.75 / 255 / con, 255 * con / (look.black.relief * 0.7)]; }
    // the area
    if (look.flatten) { defs.FLAT = low ? 1 : 2; uni.far = Math.max(uni.ring * 1.45, TUNE.far * look.flatten); }
    if (!light && mode !== "cut" && (look.chroma || 0) > 0 && look.flatten) defs.WIDE = 1;
    if ((reg.dx || reg.dy) && !defs.SLIP) { defs.REG = 1; uni.uReg = [reg.dx || 0, reg.dy || 0]; }
    if (!defs.LINE && !defs.RELIEF && !defs.FLAT && !defs.CUT) defs.PLAIN = 1;
    // the print's flaws and the paper
    if (fx.streaks) { defs.BURST = 1; uni.uBurst = fx.streaks; }
    if (fx.starve) { defs.STARVE = 1; uni.uStarve = fx.starve * 2.6; }
    if (fx.pale_edges) { defs.PALE = 1; uni.uPale = fx.pale_edges; }
    if (paper.mottle || paper.grain) { defs.GRAIN = 1; uni.uGrain = [(paper.grain || 0) * 2 / 255, (paper.mottle || 0) * 2 / 255]; }
    if (paper.streaks && keys.length < 4) { defs.BRUSH = 1; while (keys.length < 3) keys.push(keys[0] || "lines|45|6"); keys[3] = "lines|" + paper.streaks.angle + "|" + paper.streaks.period; uni.uBrush = [paper.streaks.amount * 2 / 255, 1 - (paper.glitter || 0)]; }
    if (defs.STARVE || defs.GRAIN || defs.WOBBLE || defs.GAPS || defs.BRUSH || (defs.CUT && t.facet)) defs.NOISE = 1;
    if (keys.length) defs.TILE = 1;
    if (lightOf(look) === RED) defs.RED = 1;
    if (skins(look, turn)) defs.SKIN = 1;
    const tones = shades(look); if (tones) { defs.TONED = 1; uni.uTone = tones; }
    if (low) defs.LOW = 1;
    if (steady) defs.STEADY = 1;
    uni.uPaper = hex(paper.colors[turn % paper.colors.length]).map(function (v) { return v / 255; }); uni.uInk = hex(look.black.color).map(function (v) { return v / 255; });
    return { defs: defs, uni: uni, keys: keys, table: table, line: line, colour: !light && mode !== "cut", mid: look.mid, weights: lightOf(look), period: keys.length ? keys.map(function (k) { return +k.split("|")[2]; }) : null };
  }

  // ---------- the shader ----------
  const VERTEX = [
    "attribute vec2 aAt; uniform vec4 uCrop, uGrid;",
    "varying vec2 vUv, vTile, vPaper, vAt;",
    "void main() {",
    "  vAt = vec2(aAt.x * .5 + .5, .5 - aAt.y * .5);",                       // 0-1 from the top left
    "  vUv = uCrop.xy + vAt * uCrop.zw; vTile = vAt * uGrid.xy; vPaper = vAt * uGrid.zw;",
    "  gl_Position = vec4(aAt, 0., 1.);",
    "}"].join("\n");
  const RING = 8;
  /* the fragment shader for these parts (plan().defs): only what the look uses is in it */
  function fragment(d) {
    const s = [], put = function () { for (let i = 0; i < arguments.length; i++) s.push(arguments[i]); };
    if (d.FILM) {                                    // the film itself, FILM x FILM taps a pixel (more than one where the picture is made much smaller), the dots, three colour steps
      const m = d.FILM, at = function (k) { return ((k + 0.5) / m - 0.5).toFixed(4); }, taps = []; for (let y = 0; y < m; y++) for (let x = 0; x < m; x++) taps.push("texture2D(uSrc, vUv" + (m > 1 ? " + uStep * vec2(" + at(x) + ", " + at(y) + ")" : "") + ").rgb");
      put("#ifdef GL_FRAGMENT_PRECISION_HIGH", "precision highp float;", "#else", "precision mediump float;", "#endif",
        "varying vec2 vUv, vTile, vPaper, vAt;", "uniform sampler2D uSrc;", "uniform vec2 uStep; uniform vec3 uRow0, uRow1, uRow2, uDot; uniform float uAdd;", "void main() {",
        "  vec3 c = (" + taps.join("\n    + ") + ")" + (m > 1 ? " * " + (1 / m / m).toFixed(6) : "") + ";",
        "  c *= 1. - uDot.z * clamp((uDot.x - length(fract(vTile) - .5)) * uDot.y, 0., 1.);",
        "  gl_FragColor = vec4(clamp(vec3(dot(c, uRow0), dot(c, uRow1), dot(c, uRow2)) + uAdd, 0., 1.), 1.);", "}");
      return s.join("\n");
    }
    const n = d.LOW ? 6 : RING, turn = 360 / n;
    const circle = function (name, at, r, from) { for (let k = 0; k < n; k++) { const a = (from + turn * k) * Math.PI / 180; put("  M vec3 " + name + k + " = texture2D(uSrc, " + at + " + " + r + " * vec2(" + Math.cos(a).toFixed(4) + ", " + Math.sin(a).toFixed(4) + "), uSoft." + (r === "uFar" ? "z" : "y") + ").rgb;"); } };
    const each = function (f, sep) { const o = []; for (let k = 0; k < n; k++) o.push(f(k)); return o.join(sep); };
    // the light of a ring's taps, as two vectors (six taps: the last two are zero)
    const lights = function (name, out) { [0, 4].forEach(function (o) { put("  M vec4 " + out + (o / 4) + " = vec4(" + [0, 1, 2, 3].map(function (k) { return o + k < n ? "dot(" + name + (o + k) + ", LUMA)" : "0."; }).join(", ") + ");"); }); };
    put("#ifdef GL_FRAGMENT_PRECISION_HIGH", "precision highp float;", "#else", "precision mediump float;", "#endif", "#define M mediump",
      "varying vec2 vUv, vTile, vPaper, vAt;",
      "uniform M sampler2D uSrc, uLut, uTile, uNoise;",
      "uniform vec2 uInner, uRing, uFar, uPx, uSpan; uniform vec3 uSoft;",                        // the taps' distances, one px, the crop: in shares of the video
      "uniform M vec3 uLev, uPaper, uInk;",                                   // uLev: the light's from, 1 / range, bend
      "uniform M vec4 uLine; uniform M vec4 uSharp;",
      "const M vec3 LUMA = vec3(" + (d.RED ? RED : ORANGE).join(", ") + ");",
      "M float curve(M float v) { M float t = clamp((v - uLev.x) * uLev.y, 0., 1.); return t / (uLev.z * (1. - t) + 1.); }",
      "M vec3 lit(M vec3 v) { M float l = dot(v, LUMA); return clamp(v * (curve(l) / max(l, .02)), 0., 1.); }");      // (the light changes, the hue stays: levels a channel would turn dark skin red)
    if (d.GRAIN) put("uniform M vec2 uGrain;"); if (d.RELIEF) put("uniform M vec2 uRelief;"); if (d.BRUSH) put("uniform M vec2 uBrush;"); if (d.DOTS) put("uniform M vec2 uDots;");
    if (d.REG) put("uniform M vec2 uReg;"); if (d.GAPS) put("uniform M float uGaps;"); if (d.WOBBLE) put("uniform M float uWobble;"); if (d.STARVE) put("uniform M float uStarve;"); if (d.PALE) put("uniform M float uPale;"); if (d.BURST) put("uniform vec4 uBurst;"); if (d.BLACK) put("uniform M float uBelow;");
    if (d.STEADY) put("uniform M sampler2D uBefore, uWas; uniform M float uNew;");
    if (d.CUT) put("uniform M vec4 uCut;"); if (d.MIDDLE) put("uniform M vec3 uMid; uniform M vec2 uMidAt;");
    if (d.PLATES) put("uniform M vec3 uInk0, uInk1, uInk2, uSteps, uCover; uniform M float uSat, uBelow;"); if (d.SLIP) put("uniform M vec4 uSlip0, uSlip1, uSlip2;");
    if (!d.LIGHT && !d.PLATES && !d.CUT && !d.PROBE) put("M vec4 table(vec3 c) {",       // 32 squares of 32x32 side by side: blue says which two
      "  c *= 31.;",
      "  float s = min(floor(c.b), 30.); vec2 p = vec2((c.r + .5) / 1024. + s / 32., (c.g + .5) / 32.);",
      "  return mix(texture2D(uLut, p), texture2D(uLut, p + vec2(1. / 32., 0.)), c.b - s);", "}");
    if (d.TONED) { const f = function (v) { return v.toFixed(4); }, B = TUNE.brown, T = TUNE.tan; put("uniform M vec2 uTone; uniform M float uGrey;",      // most()
      "M float most(M vec3 c, M float raw) {",
      "  M float sc = c.r - min(c.g, c.b), gb = c.g - c.b, sr = c.r + .0784;",
      "  M float skin = clamp(1. + min(min(sc - " + f(SKIN.pale) + " * c.r - " + f(SKIN.grey / 255) + ", min(" + f(SKIN.red) + " + " + f(SKIN.per) + " * gb / (max(sc, 0.) + .004), " + f(SKIN.strong) + ") * sr - sc), min(gb + " + f(-SKIN.from) + " * sc, " + f(SKIN.to) + " * sc - gb)) * " + f(255 / (2 * SKIN.edge)) + ", 0., 1.);",
      "  raw -= clamp((sc / sr - " + f(T[0]) + ") * " + f(T[1]) + ", " + f(-T[2]) + ", " + f(T[2]) + ") + " + f(TUNE.plate) + " * uGrey;",
      "  M float a = mix(uTone.x, uTone.y, clamp((raw - " + f(B[0]) + ") * " + f(1 / (B[1] - B[0])) + ", 0., 1.));",
      "  return mix(1., mix(a, 1., clamp((raw - " + f(B[2]) + ") * " + f(1 / (B[3] - B[2])) + ", 0., 1.)), max(skin, uGrey));", "}"); }
    put("void main() {", "  vec2 uv = vUv;");
    if (d.NOISE) put("  M vec4 noise = texture2D(uNoise, vPaper);");
    if (d.TILE) put("  M vec4 tile = texture2D(uTile, vTile);");
    if (d.WOBBLE) put("  uv += (noise.gb - .5) * uWobble * uPx;");
    if (d.CUT) put("  uv += vec2(noise.a - .5, .5 - noise.b) * uCut.w * uPx;");   // chipped edges
    if (d.BURST) put("  vec2 bc = vAt - vec2(.5, .46); float bd = length(bc * uBurst.xy);",                                              // smeared toward one point, by wedges that stand still
      "  uv -= bc * uSpan * fract(sin(floor((atan(bc.y * uBurst.z, bc.x) + 3.14159) * 26.) * 91.7) * 43758.5) * clamp((bd - " + TUNE.burst.toFixed(2) + ") * 2.4, 0., 1.) * uBurst.w;");

    // 1. close by, and on a ring: what is darker than its surroundings is a line
    if (d.LOW) put("  M vec3 mid = (texture2D(uSrc, uv + uInner * vec2(.7, .5), uSoft.x).rgb + texture2D(uSrc, uv - uInner * vec2(.7, .5), uSoft.x).rgb) * .5;");
    else put("  M vec3 mid = (texture2D(uSrc, uv + uInner * vec2(.45, 1.), uSoft.x).rgb + texture2D(uSrc, uv - uInner * vec2(.45, 1.), uSoft.x).rgb",
      "    + texture2D(uSrc, uv + uInner * vec2(1., -.45), uSoft.x).rgb + texture2D(uSrc, uv - uInner * vec2(1., -.45), uSoft.x).rgb) * .25;");
    put("  M float here = dot(mid, LUMA);");
    if (!d.PLAIN) {
      circle("a", "uv", "uRing", turn / 2); lights("a", "A");
      put("  M float around = dot(A0 + A1, vec4(" + (1 / n).toFixed(5) + "));");
      if (d.PROBE) { put("  gl_FragColor = vec4(here, (around - here) * 4. + .5, 0., 1.);", "}"); return s.join("\n"); }      // (for pen(): the line's two lights, at a few points)
      put("  M float dark = curve(around) - curve(here);");
    }
    // 2. the area: wedges of three taps, the calm ones count most (weights without jumps)
    let area = "mid", light = "here";
    if (d.FLAT) {
      const far = d.FLAT > 1 && !d.LOW, own = !!d.REG;
      if (d.REG) put("  vec2 cv = uv - uReg * uPx;");
      const at = d.REG ? "cv" : "uv";
      if (far) { circle("b", at, "uFar", 0); lights("b", "B"); }
      if (own) { circle("c", at, "uRing", turn / 2); lights("c", "C"); }
      const a = own ? "c" : "a", A = own ? "C" : "A";
      if (far) {
        put("  M vec4 N0 = vec4(B0.yzw, B1.x), N1 = vec4(B1.yzw, B0.x);",
          "  M vec4 v0 = (" + A + "0 - B0) * (" + A + "0 - B0) + (" + A + "0 - N0) * (" + A + "0 - N0) + (B0 - N0) * (B0 - N0);",
          "  M vec4 v1 = (" + A + "1 - B1) * (" + A + "1 - B1) + (" + A + "1 - N1) * (" + A + "1 - N1) + (B1 - N1) * (B1 - N1);",
          "  v0 = E / (v0 + E); v1 = E / (v1 + E); v0 *= v0; v1 *= v1;".replace(/E/g, TUNE.wedge.toFixed(5)),
          "  M vec4 q0 = v0 + vec4(v1.w, v0.xyz), q1 = v1 + vec4(v0.w, v1.xyz); M float sum = 1. / (3. * dot(v0 + v1, vec4(1.)));");
        if (d.LIGHT || d.CUT) { put("  M float flatl = (dot(" + A + "0, v0) + dot(" + A + "1, v1) + dot(B0, q0) + dot(B1, q1)) * sum;"); light = "flatl"; }
        else { const w = function (v, k) { return v + (k >> 2) + "." + "xyzw"[k & 3]; }; put("  M vec3 area = (" + each(function (k) { return a + k + " * " + w("v", k) + " + b" + k + " * " + w("q", k); }, " + ") + ") * sum;"); area = "area"; }
      } else {                                      // few taps: neighbours on the ring in pairs, with the middle
        put("  M vec3 area = vec3(0.); M float sum = 0., w;");
        for (let k = 0; k < n; k++) { const m = (k + 1) % n, x = function (j) { return A + (j >> 2) + "." + "xyzw"[j & 3]; }; put("  w = " + x(k) + " - " + x(m) + "; w = .0012 / (w * w * 2. + (" + x(k) + " - here) * (" + x(k) + " - here) * .5 + .0012); w *= w; area += (" + a + k + " + " + a + m + ") * w; sum += w;"); }
        put("  area = area / (sum * 2.);"); area = "area"; if (d.LIGHT || d.CUT) { put("  M float flatl = dot(area, LUMA);"); light = "flatl"; }
      }
      if (!d.LINE) put(light === "flatl" ? "  flatl = mix(flatl, here, .45);" : "  area = mix(area, mid, .45);");      // (no pen line to keep the eyes: some of the picture itself)
      if (d.WIDE) put("  M vec3 wide = (" + each(function (k) { return (far ? "b" : a) + k; }, " + ") + ") * " + (1 / n).toFixed(5) + "; area = wide + dot(area - wide, LUMA);");   // one coat, one ink: the colour from farther round than the light
    } else if (!d.PLAIN) { put("  M float calm = here + clamp(around - here, -" + TUNE.calm.toFixed(4) + ", " + TUNE.calm.toFixed(4) + ");"); light = "calm"; if (!d.LIGHT && !d.CUT) { put("  mid += calm - here;"); } }   // (small differences are noise: the ring's mean)

    // 3. ink on paper (the ring's mean colour says what is skin)
    if (d.TONED && (d.LIGHT || d.CUT)) put(area === "area" ? "  M vec3 tint = area;" : d.PLAIN ? "  M vec3 tint = mid;" : "  M vec3 tint = (" + each(function (k) { return (d.REG && d.FLAT ? "c" : "a") + k; }, " + ") + ") * " + (1 / n).toFixed(5) + ";");
    if (d.LIGHT) {
      put("  M float l = " + (d.TONED ? "min(curve(" + light + "), most(tint, " + light + "))" : "curve(" + light + ")") + " * .99609 + .00195;", "  M vec4 q = texture2D(uLut, vec2(l, .25));");
      if (d.PATTERN) put("  M float ink = clamp(q.a * uSharp.x - tile.r * (uSharp.x - 1.), 0., 1.);");
      else put(d.PATTERNS ? "  M float ink = clamp(q.a * uSharp.x - tile.r * (uSharp.x - 1.), 0., 1.);" : "  M float ink = q.a;");      // (where black meets hatching the strokes swell into it: no grey smudge)
      if (d.PATTERNS) put("  M vec4 pat = clamp(texture2D(uLut, vec2(l, .75)) * uSharp - tile * (uSharp - 1.), 0., 1.); pat.xy = max(pat.xy, pat.zw); ink = max(ink, max(pat.x, pat.y));");
      if (d.RELIEF) put("  ink *= 1. - clamp((-dark - uRelief.x) * uRelief.y, 0., 1.);");
      put("  M vec3 col = mix(uPaper, q.rgb, ink);");
    } else if (d.CUT) {
      put("  M float l = " + (d.TONED ? "min(curve(" + light + "), most(tint, " + light + "))" : "curve(" + light + ")") + ";", "  M float ink = clamp((uCut.x - l) * " + TUNE.solid.toFixed(1) + " + .5, 0., 1.);");
      if (d.STROKES) put(d.LOW ? "  M vec3 g = vec3(A0.x - A0.w, A0.y - A1.x, A0.z - A1.y); M vec2 gr = vec2((g.x - g.z) * .866, (g.x + g.z) * .5 + g.y) * 1.3;"
        : "  M vec4 g = B0 - B1; M vec2 gr = vec2(g.x + (g.y - g.w) * .7071, g.z + (g.y + g.w) * .7071);",                // chisel strokes along the slope of the light, four ways, blended
        "  gr = vec2(gr.x * gr.x - gr.y * gr.y, 2. * gr.x * gr.y) + vec2(0., .004); M vec4 way = max(vec4(gr.x, gr.y, -gr.x, -gr.y), 0.); way /= max(max(way.x, way.y), max(way.z, way.w)); way *= way; way *= way; way *= way; way *= way;",
        "  M float stroke = dot(tile, way) / (dot(way, vec4(1.)) + 1e-7);",
        "  ink = max(ink, clamp(clamp((uCut.z - l) / (uCut.z - uCut.y), 0., 1.) * uSharp.x - stroke * (uSharp.x - 1.), 0., 1.));");
      if (d.RELIEF) put("  ink *= 1. - clamp((-dark - uRelief.x) * uRelief.y, 0., 1.);");
      put("  M vec3 col = mix(uPaper, uInk, ink);");
      if (d.MIDDLE) put("  col = mix(col, uMid, clamp((l - uMidAt.x) * 26. + .5, 0., 1.) * clamp((uMidAt.y - l) * 26. + .5, 0., 1.)" + (d.RELIEF ? " * (1. - clamp((-dark - uRelief.x) * uRelief.y, 0., 1.))" : "") + ");");
    } else if (d.PLATES) {
      if (d.SLIP) {                                 // every plate where the press let it slip
        put("  M float down = max(0., (vAt.y - .4) / .6); M vec3 v, p; vec2 cv;");
        for (let k = 0; k < 3; k++) put("  cv = uv - (uSlip" + k + ".xy + uSlip" + k + ".zw * down) * uPx;",
          "  p = lit((texture2D(uSrc, cv + uFar * vec2(.3, .4), uSoft.z).rgb + texture2D(uSrc, cv - uFar * vec2(.3, .4), uSoft.z).rgb) * .5);",
          "  v." + "rgb"[k] + " = mix(dot(p, LUMA), p." + "rgb"[k] + ", uSat);");
      } else put("  M vec3 v = lit(" + area + "); v = mix(vec3(dot(v, LUMA)), v, uSat);");
      put("  M vec3 cover = uCover.x * clamp((uSteps.x - v) * 18. + .5, 0., 1.) + uCover.y * clamp((uSteps.y - v) * 18. + .5, 0., 1.) + uCover.z * clamp((uSteps.z - v) * 18. + .5, 0., 1.);");
      if (!d.TINTS) put("  cover = clamp(cover * uSharp.x - tile.rgb * (uSharp.x - 1.), 0., 1.);");
      put("  M vec3 col = uPaper * mix(vec3(1.), uInk0, cover.r) * mix(vec3(1.), uInk1, cover.g) * mix(vec3(1.), uInk2, cover.b);",
        "  M float solid = clamp((uBelow - curve(here)) * " + TUNE.solid.toFixed(1) + " + .5, 0., 1.);");
      if (d.RELIEF) put("  solid *= 1. - clamp((-dark - uRelief.x) * uRelief.y, 0., 1.);");
      put("  col = mix(col, uInk, solid);");
    } else {
      const at = function (t) { return t.replace(/AREA/g, area); }, f = function (v) { return v.toFixed(4); };
      put(at("  M float al = dot(AREA, LUMA), k = " + (d.TONED ? "min(curve(al), most(AREA, al))" : "curve(al)") + " / max(al, .02), own = k;"));
      if (d.SKIN) put(at("  M float sc = AREA.r - min(AREA.g, AREA.b), gb = AREA.g - AREA.b, sr = AREA.r + .0784;"),      // skin goes round the levels: all of it that skinny() gives a share of its inks
        at("  own = mix(k, 1., clamp(1.5 + min(min(sc - " + f(SKIN.pale) + " * AREA.r - " + f(SKIN.grey / 255) + ", min(" + f(SKIN.red) + " + " + f(SKIN.per) + " * gb / (max(sc, 0.) + .004), " + f(SKIN.strong) + ") * sr - sc), min(gb + " + f(-SKIN.from) + " * sc, " + f(SKIN.to) + " * sc - gb)) * " + f(255 / (2 * SKIN.edge)) + ", 0., 1.));"));
      put(at("  M vec4 q = table(clamp(AREA * own, 0., 1.));"));
      if (d.COVER) {
        put(d.PATTERN ? "  M float ink = clamp(q.a * uSharp.x - tile.r * (uSharp.x - 1.), 0., 1.);" : "  M float ink = q.a;", "  M vec3 col = mix(uPaper, q.rgb, ink);");
      } else put("  M vec3 col = q.rgb;");
      if (d.DOTS) put("  col = mix(col, uPaper, (1. - clamp(uDots.x * uSharp.x - tile.r * (uSharp.x - 1.), 0., 1.)) * uDots.y);");
      if (d.BLACK) put(at("  col = mix(col, uInk, clamp((uBelow - max(al, dot(AREA, vec3(.299, .587, .114))) * k) * " + TUNE.solid.toFixed(1) + " + .5, 0., 1.)") + (d.RELIEF ? " * (1. - clamp((-dark - uRelief.x) * uRelief.y, 0., 1.))" : "") + ");");
    }
    // 4. the line (a difference under 1.2 levels in the video itself is noise), then what paper and press did to it
    if (d.LINE) {
      put("  M float line = clamp((dark - uLine.x) * uLine.y, 0., 1.) * clamp((around - here) * " + TUNE.gain.toFixed(1) + " - " + TUNE.floor.toFixed(3) + ", 0., 1.) * uLine.z;");
      if (d.GAPS) put("  line *= clamp((noise.a - uGaps * .5 - .25) * 14., 0., 1.);");
      put(d.LOCAL ? "  col *= 1. - (1. - uLine.w) * line;" : "  col = mix(col, uInk, line);");
    }
    if (d.STARVE) put("  col = mix(col, uPaper, .75 * step(noise.r, uStarve * max(0., noise.g - .27)) * step(dot(col, vec3(1.)), 1.65));");
    if (d.PALE) put("  col = mix(col, uPaper, clamp((length((vAt - .5) * vec2(1.095, 1.)) - .3) * 2.6, 0., 1.) * uPale);");
    if (d.BRUSH) put("  M float bare = clamp(q.a * 2. - 1., 0., 1.) * (1. - clamp(length(col - uPaper) * 12., 0., 1.)); col += bare * (tile.a - .5) * uBrush.x; col = mix(col, vec3(.933), bare * step(uBrush.y, noise.r));");
    if (d.GRAIN) put("  col += (noise.r - .5) * uGrain.x + (noise.g - .5) * uGrain.y * vec3(1., 1., .8);");
    // 5. where the video stands still, three quarters of the picture before stay: what noise is left never blinks
    if (d.STEADY) {
      put("  M float moved = dot(abs(texture2D(uBefore, uv, uSoft.y).rgb - texture2D(uSrc, uv, uSoft.y).rgb), vec3(.4, .4, .2));",
        "  M vec3 past = texture2D(uWas, vec2(vAt.x, 1. - vAt.y)).rgb; M float other = dot(abs(past - col), vec3(.333));",
        "  col = mix(past, col, clamp(uNew + max(moved - " + TUNE.still.toFixed(4) + ", 0.) * " + TUNE.moved.toFixed(1) + " + max(other - " + TUNE.other.toFixed(2) + ", 0.) * " + TUNE.jump.toFixed(2) + " * clamp((moved - " + TUNE.hint.toFixed(4) + ") * 400., 0., 1.), 0., 1.));");
    }
    put("  gl_FragColor = vec4(col, 1.);", "}");
    return s.join("\n");
  }

  // ---------- drawing ----------
  /* null when this browser can't: no WebGL, or no highp in the fragment shader (Mali-400 and 450: the CSS version) */
  function create(canvas, opt) {
    opt = opt || {};
    const attr = { alpha: false, antialias: false, depth: false, stencil: false, preserveDrawingBuffer: !!opt.keep, powerPreference: opt.power || "default" };
    let gl = null; try { gl = canvas.getContext("webgl", attr) || canvas.getContext("experimental-webgl", attr); } catch (e) { gl = null; }
    if (!gl) return null;
    const hp = gl.getShaderPrecisionFormat(gl.FRAGMENT_SHADER, gl.HIGH_FLOAT);
    if (!hp || !hp.precision) return null;
    const low = opt.quality === "low", steady = opt.steady !== false, every = opt.every || (low ? 4 : 1), programs = {}, tiles = {}, own = { on: null }; let wait = 0, since = 0;
    gl.disable(gl.DEPTH_TEST); gl.disable(gl.BLEND); gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
    const quad = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, quad); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);   // (one triangle over all: no seam)
    const texture = function (filter, wrap) { const t = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, t); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, filter); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, filter); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, wrap); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, wrap); return t; };
    const fill = function (t, w, h, data) { gl.bindTexture(gl.TEXTURE_2D, t); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, w, h, 0, gl.RGBA, gl.UNSIGNED_BYTE, data); };
    const video = texture(gl.LINEAR, gl.CLAMP_TO_EDGE), was = steady ? texture(gl.NEAREST, gl.CLAMP_TO_EDGE) : null; let noise = null, turnOf = 0, seen = 0, wasSize = "";
    const shader = function (type, text) { const s = gl.createShader(type); gl.shaderSource(s, text); gl.compileShader(s); return s; };
    function program(defs) {
      const key = Object.keys(defs).sort().map(function (k) { return k + defs[k]; }).join(" "); if (programs[key]) return programs[key];
      const p = gl.createProgram(), v = shader(gl.VERTEX_SHADER, VERTEX), f = shader(gl.FRAGMENT_SHADER, fragment(defs));
      gl.attachShader(p, v); gl.attachShader(p, f); gl.bindAttribLocation(p, 0, "aAt"); gl.linkProgram(p);
      if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error("comic-gl: " + (gl.getShaderInfoLog(f) || gl.getShaderInfoLog(v) || gl.getProgramInfoLog(p)) + "\n" + fragment(defs));
      const at = {}, n = gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS); for (let i = 0; i < n; i++) { const u = gl.getActiveUniform(p, i); at[u.name] = { at: gl.getUniformLocation(p, u.name), type: u.type }; }
      return (programs[key] = { p: p, u: at, key: key });
    }
    const target = function (w, h, mips) {           // a texture to draw into
      const t = texture(gl.LINEAR, gl.CLAMP_TO_EDGE), fb = gl.createFramebuffer(); fill(t, w, h, null); if (mips) gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_NEAREST);
      gl.bindFramebuffer(gl.FRAMEBUFFER, fb); gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, t, 0); gl.bindFramebuffer(gl.FRAMEBUFFER, null); return { t: t, fb: fb, w: w, h: h };
    };
    const simple = function (body) {
      const p = gl.createProgram(); gl.attachShader(p, shader(gl.VERTEX_SHADER, VERTEX)); gl.attachShader(p, shader(gl.FRAGMENT_SHADER, "precision highp float; varying vec2 vUv; uniform vec2 uPx; uniform sampler2D uSrc; void main() { " + body + " }")); gl.bindAttribLocation(p, 0, "aAt"); gl.linkProgram(p);
      return { p: p, crop: gl.getUniformLocation(p, "uCrop"), px: gl.getUniformLocation(p, "uPx"), src: gl.getUniformLocation(p, "uSrc") };
    };
    const into = function (q, to, crop, x, y, w, h) { gl.bindFramebuffer(gl.FRAMEBUFFER, to.fb); gl.viewport(0, 0, w || to.w, h || to.h); gl.useProgram(q.p); gl.uniform4f(q.crop, crop[0], crop[1], crop[2], crop[3]); if (q.px) gl.uniform2f(q.px, x, y); gl.uniform1i(q.src, 0); gl.drawArrays(gl.TRIANGLES, 0, 3); };
    /* the video's panel, small, with its mipmaps (the chip's own averaging): every tap of the shader then stands for the area round
       it. Two by turns: the frame before stays for the steady step */
    const SW = 1024, SH = 512, smalls = [null, null]; let shrink = null, eye = null;
    function prepare() {
      if (!shrink) shrink = simple("gl_FragColor = vec4((texture2D(uSrc, vUv + uPx).rgb + texture2D(uSrc, vUv - uPx).rgb) * .5, 1.);");
      if (!smalls[turnOf]) { gl.activeTexture(gl.TEXTURE4); smalls[turnOf] = target(SW, SH, true); }
      const c = own.crop, to = smalls[turnOf]; gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, video); into(shrink, to, [c.x, c.y, c.w, c.h], c.w / SW * 0.25, c.h / SH * 0.25);
      gl.bindTexture(gl.TEXTURE_2D, to.t); gl.generateMipmap(gl.TEXTURE_2D); gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    }
    // ... and 32x18 of it, to measure its light: one tiny draw more; above it 64x36 points of the line, one more
    const TW = 32, TH = 18, PW = 64, PH = 36, bytes = new Uint8Array(PW * (TH + PH) * 4), light = new Uint8Array(TW * TH * 4), here = new Float32Array(PW * PH), more = new Float32Array(PW * PH);
    function glance(line) {
      if (!eye) { eye = simple("gl_FragColor = vec4(texture2D(uSrc, vUv).rgb, 1.);"); gl.activeTexture(gl.TEXTURE4); eye.to = target(PW, TH + PH, false); }
      gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, smalls[turnOf].t); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_NEAREST); into(eye, eye.to, FLIP, 0, 0, TW, TH);
      if (line) { const q = own.probe; gl.viewport(0, TH, PW, PH); gl.useProgram(q.p); ["uCrop", "uInner", "uRing", "uSrc"].forEach(function (k) { if (q.u[k]) put(q.u[k], own.set[k]); }); put(q.u.uSoft, own.set.uSoft.map(function (v) { return v - Math.log(canvas.width / PW) / Math.LN2; })); gl.drawArrays(gl.TRIANGLES, 0, 3); }
      gl.readPixels(0, 0, PW, line ? TH + PH : TH, gl.RGBA, gl.UNSIGNED_BYTE, bytes); gl.bindFramebuffer(gl.FRAMEBUFFER, null);
      for (let y = 0; y < TH; y++) light.set(bytes.subarray(y * PW * 4, (y * PW + TW) * 4), y * TW * 4);
      if (line) for (let i = 0, j = PW * TH * 4; i < here.length; i++, j += 4) { here[i] = bytes[j] / 255; more[i] = (bytes[j + 1] / 255 - 0.5) / 4; }
      return light;
    }
    const put = function (u, v) { if (typeof v === "number") { if (u.type === gl.SAMPLER_2D) gl.uniform1i(u.at, v); else gl.uniform1f(u.at, v); } else if (v.length === 2) gl.uniform2f(u.at, v[0], v[1]); else if (v.length === 3) gl.uniform3f(u.at, v[0], v[1], v[2]); else gl.uniform4f(u.at, v[0], v[1], v[2], v[3]); };
    const FLIP = [0, 1, 1, -1];                      // (what was drawn into a texture lies upside down in it)
    /* the look "film": the picture itself, at its full size */
    const NONE = { lo: 0, hi: 255, bend: 0, pen: 1 }; let big = [1, 1];
    function bare(source) {
      gl.bindBuffer(gl.ARRAY_BUFFER, quad); gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0); gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, video);
      if (source) { gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, source); big = [source.videoWidth || source.naturalWidth || source.width, source.videoHeight || source.naturalHeight || source.height]; }
      const c = own.crop, less = Math.max(c.w * big[0] / canvas.width, c.h * big[1] / canvas.height), q = program({ FILM: cl(Math.ceil(less / 2 - 0.05), 1, 8) });      // (a tap is the mean of 2x2 pixels)
      gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.viewport(0, 0, canvas.width, canvas.height); gl.useProgram(q.p); if (own.fresh || own.prog !== q) { for (const k in q.u) put(q.u[k], own.set[k]); own.prog = q; own.fresh = false; }
      g.cut = false; g.levels = NONE; gl.drawArrays(gl.TRIANGLES, 0, 3); return NONE;
    }
    const g = {
      gl: gl, levels: null, follow: new Levels(), cut: false,
      /* a look (merged params.look); turn: which of its papers and inks; o: units (the panel's width in px of a 1280 page), crop */
      look: function (look, turn, o) {
        o = o || {}; const p = plan(look, turn, low, steady), units = o.units || 1280, scale = canvas.width / units, high = units * canvas.height / canvas.width, crop0 = o.crop || { x: 0, y: 0, w: 1, h: 1 };
        if (p.film) {
          const f = film(look, scale); own.on = p; own.crop = crop0; own.units = units; own.high = high; own.prog = program(p.defs); own.fresh = true; seen = 0; g.follow = new Levels();
          own.set = { uSrc: 0, uCrop: [crop0.x, crop0.y, crop0.w, crop0.h], uGrid: [canvas.width / f.step, canvas.height / f.step, 1, 1], uStep: [crop0.w / canvas.width, crop0.h / canvas.height], uRow0: f.rows[0], uRow1: f.rows[1], uRow2: f.rows[2], uAdd: f.add, uDot: [f.edge[0], f.edge[1], f.dark] };
          return g;
        }
        const same = own.on && own.on.mid === p.mid && own.on.colour === p.colour;
        own.on = p; own.crop = crop0; own.prog = program(p.defs); if (p.line) { const d = { PROBE: 1 }; if (low) d.LOW = 1; if (p.defs.RED) d.RED = 1; own.probe = program(d); } own.units = units; own.high = high;
        gl.activeTexture(gl.TEXTURE1); if (!own.lut) own.lut = texture(gl.LINEAR, gl.CLAMP_TO_EDGE);
        if (p.table && !(own.of === look && own.turn === (turn || 0))) {              // (another panel of the same page: the table is there already)
          if (p.table.kind === 3) fill(own.lut, 1024, 32, lut3(look, turn || 0)); else fill(own.lut, 256, 2, lut1(look, turn || 0, p.keys, steady ? TUNE.soft : 4));
          own.of = look; own.turn = turn || 0;
        }
        if (p.defs.TILE) {
          const size = /strokes/.test(p.keys.join()) ? 512 : 256, key = p.keys.join() + scale.toFixed(3) + size; gl.activeTexture(gl.TEXTURE2);
          if (!tiles[key]) { Object.keys(tiles).slice(0, -5).forEach(function (k) { gl.deleteTexture(tiles[k].t); delete tiles[k]; }); tiles[key] = { t: texture(gl.NEAREST, gl.REPEAT), size: size }; fill(tiles[key].t, size, size, tile(p.keys, scale, size)); }
          own.tile = tiles[key];
        }
        if (p.defs.NOISE && !noise) { gl.activeTexture(gl.TEXTURE3); noise = texture(gl.LINEAR, gl.REPEAT); fill(noise, 512, 512, paperNoise()); }
        const px = [1 / units, -1 / high], u = p.uni, level = function (r) { return Math.max(0, Math.log(Math.max(1, r * SW / units)) / Math.LN2) - Math.log(SW / canvas.width) / Math.LN2; },   // (level: which mipmap has pixels of this many px)
          D = Math.hypot(units / 2, high * 0.46), set = Object.assign({}, u, {
          uCrop: FLIP, uGrid: [canvas.width / (own.tile ? own.tile.size : 1), canvas.height / (own.tile ? own.tile.size : 1), units / 512, high / 512], uPx: px, uSpan: [1, -1], uSoft: [level(u.inner * TUNE.soften[0]), level(u.ring * TUNE.soften[1]), level((u.far || 4) * TUNE.soften[2])],
          uInner: [px[0] * u.inner, px[1] * u.inner], uRing: [px[0] * u.ring, px[1] * u.ring], uFar: [px[0] * (u.far || 4), px[1] * (u.far || 4)],
          uSharp: [0, 1, 2, 3].map(function (k) { return p.period ? 1 + Math.max(1.1, (p.period[k] || p.period[0]) * scale * 0.5) : 2; }), uSrc: 0, uLut: 1, uTile: 2, uNoise: 3 });
        if (u.uBurst) set.uBurst = [0.8 * units / D, 1.25 * high / D, high / units, u.uBurst];
        set.uBefore = 5; set.uWas = 6; own.set = set; own.fresh = true; seen = 0; if (!same) g.follow = new Levels(); return g;
      },
      /* one picture for itself: nothing of the one before, its own light at once */
      still: function (source) { g.follow = new Levels(); seen = 0; g.draw(source, null, 0); return canvas; },
      /* one frame. source: a <video>, an image, a canvas; lev: its light {lo, hi, bend} when known, else measured here;
         dt: seconds since the last frame (how fast the light may follow) */
      draw: function (source, lev, dt) {
        const p = own.on; if (!p) return null;
        if (p.film) return bare(source);
        if (source && steady) turnOf = 1 - turnOf;                          // (the frame before stays: two textures by turns)
        gl.bindBuffer(gl.ARRAY_BUFFER, quad); gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
        if (source) { gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, video); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, source); prepare(); seen++; } else if (opt.count) prepare();
        g.cut = false; since += dt == null ? 0.04 : dt;
        if (!lev) { if (!g.follow.now || ++wait >= every) { g.follow.feed(glance(p.line), p.mid, p.colour, p.weights, since, p.line && function (l) { return pen(here, more, l, p.line); }); g.cut = g.follow.cut; wait = 0; since = 0; } lev = g.follow.now; }
        g.levels = lev;
        gl.viewport(0, 0, canvas.width, canvas.height); gl.useProgram(own.prog.p);
        const u = own.prog.u, set = own.set;
        gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, smalls[turnOf].t);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, p.defs.BURST ? gl.LINEAR : gl.LINEAR_MIPMAP_NEAREST);   // (streaks: where two wedges meet the chip would pick a far too small mipmap)
        if (own.fresh) {
          for (const k in u) if (set[k] !== undefined) put(u[k], set[k]);
          own.fresh = false;
        }
        gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, own.lut); if (own.tile) { gl.activeTexture(gl.TEXTURE2); gl.bindTexture(gl.TEXTURE_2D, own.tile.t); } if (noise) { gl.activeTexture(gl.TEXTURE3); gl.bindTexture(gl.TEXTURE_2D, noise); }
        if (u.uLev) gl.uniform3f(u.uLev.at, lev.lo / 255, 255 / (lev.hi - lev.lo), lev.bend); if (u.uGrey) gl.uniform1f(u.uGrey.at, lev.grey || 0);
        if (p.line && u.uLine) { const l = set.uLine, f = lev.pen || 1; gl.uniform4f(u.uLine.at, l[0] * f, l[1] / f, l[2], l[3]); }
        if (steady) {
          const size = canvas.width + "x" + canvas.height, first = seen < 2 || wasSize !== size;
          gl.activeTexture(gl.TEXTURE6); gl.bindTexture(gl.TEXTURE_2D, was); if (wasSize !== size) { gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGB, canvas.width, canvas.height, 0, gl.RGB, gl.UNSIGNED_BYTE, null); wasSize = size; }
          gl.activeTexture(gl.TEXTURE5); gl.bindTexture(gl.TEXTURE_2D, smalls[first ? turnOf : 1 - turnOf].t);
          gl.uniform1f(u.uNew.at, first || g.cut ? 1 : TUNE.keep);
          gl.drawArrays(gl.TRIANGLES, 0, 3);
          gl.activeTexture(gl.TEXTURE6); gl.copyTexSubImage2D(gl.TEXTURE_2D, 0, 0, 0, 0, 0, canvas.width, canvas.height);   // (what the canvas shows now, for the next frame)
        } else gl.drawArrays(gl.TRIANGLES, 0, 3);
        return lev;
      },
      parts: function () { return own.on ? { defs: own.on.defs, program: own.prog.key, source: fragment(own.on.defs) } : null; },
      lose: function () { const e = gl.getExtension("WEBGL_lose_context"); if (e) e.loseContext(); }
    };
    return g;
  }

  /* calls f(seconds since the last) for every new picture of a playing video, at most 30 a second (every second one of a 50 or 60 a
     second video; twos: half of that again). Without requestVideoFrameCallback (WebViews before 83) by the video's clock.
     Returns a function that stops it */
  function onFrame(video, f, o) {
    o = o || {}; let on = true, last = -1, n = 0; const rvfc = !!video.requestVideoFrameCallback, least = 0.024;
    const step = function (now, meta) {
      if (!on) return; const t = meta ? meta.mediaTime : video.currentTime, gone = t - last;
      if (last < 0 || gone < 0 || gone >= (meta ? least : 0.0325)) { last = t; if (!(o.twos && o.twos()) || n++ % 2 === 0) f(gone > 0 && gone < 1 ? gone : 0.04); }
      if (rvfc) video.requestVideoFrameCallback(step); else requestAnimationFrame(function (x) { step(x); });
    };
    if (rvfc) video.requestVideoFrameCallback(step); else requestAnimationFrame(function (x) { step(x); });
    return function () { on = false; };
  }

  const api = { TUNE: TUNE, SKIN: SKIN, create: create, onFrame: onFrame, full: full, merge: merge, measure: measure, curve: curve, pen: pen, Levels: Levels, skins: skins, shades: shades, most: most, bars: bars, crop: crop, film: film, dotAt: dotAt, plain: plain, rule: rule, lut3: lut3, lut1: lut1, tile: tile, paperNoise: paperNoise, plan: plan, fragment: fragment, VERTEX: VERTEX };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.ComicGL = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
