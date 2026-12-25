"""A small client for ComfyUI (its HTTP API; standard library only): draw a picture, change one by instruction, move one.
film.py uses it for a song's own comic video. Nothing here knows about songs.

Models (ComfyUI's own file names; MODELS says which folder each belongs in):
  draw     Z-Image Turbo, 8 steps: the best hands of the local models
  edit     FLUX.2 klein 4B, 4 steps, with up to three pictures: keeps a person or a thing the same from one shot to the next
  animate  Wan 2.2 image-to-video 14B with the 4-step loras: 81 drawings of 1280x720 (about 24 GB of memory with offloading)
"""
import json, random, time, urllib.error, urllib.parse, urllib.request, uuid

import config as C

Z_UNET, QWEN, Z_VAE = "z_image_turbo_bf16.safetensors", "qwen_3_4b.safetensors", "ae.safetensors"
K_UNET, K_VAE = "flux-2-klein-4b-fp8.safetensors", "flux2-vae.safetensors"
WAN = {k: f"wan2.2_i2v_{k}_noise_14B_fp8_scaled.safetensors" for k in ("high", "low")}
LORA = {k: f"wan2.2_i2v_lightx2v_4steps_lora_v1_{k}_noise.safetensors" for k in ("high", "low")}
UMT5, WAN_VAE = "umt5_xxl_fp8_e4m3fn_scaled.safetensors", "wan_2.1_vae.safetensors"
MODELS = {"draw": [("diffusion_models", Z_UNET), ("text_encoders", QWEN), ("vae", Z_VAE)],
          "edit": [("diffusion_models", K_UNET), ("text_encoders", QWEN), ("vae", K_VAE)],
          "animate": [("diffusion_models", WAN["high"]), ("diffusion_models", WAN["low"]), ("loras", LORA["high"]), ("loras", LORA["low"]),
                      ("text_encoders", UMT5), ("vae", WAN_VAE)]}
SIZE, MOVE_SIZE, DRAWINGS = (1360, 768), (1280, 720), 81
MOVE_STYLE = "Animated comic book illustration, hand-drawn ink lines and flat colors stay the same, smooth subtle motion. "
MOVE_NOT = "photorealistic, 3d render, text, letters, subtitles, extra fingers, deformed hands, extra limbs, morphing face, flicker, blurry, static image"


class ComfyError(RuntimeError):
    pass


class Stopped(ComfyError):
    """The caller's stop() said so while ComfyUI was working."""


def servers(spec=None):
    """[{"name", "url", "shared"}] from COMFYUI_URL; shared: on the card the Studio makes songs on (the first one)."""
    out = []
    for i, part in enumerate(x.strip() for x in (C.COMFYUI_URL if spec is None else spec).split(",") if x.strip()):
        name, eq, url = part.partition("=")
        if not eq or "://" in name:
            name, url = f"ComfyUI {i + 1}" if i else "ComfyUI", part
        out.append({"name": name.strip(), "url": url.strip().rstrip("/"), "shared": i == 0 and C.COMFYUI_SHARED})
    return out


class Comfy:
    def __init__(self, url, sleep=time.sleep):
        self.url, self.sleep, self.freed = url.rstrip("/"), sleep, 0.0

    def http(self, path, data=None, headers=None, timeout=60):
        try:
            with urllib.request.urlopen(urllib.request.Request(self.url + "/api" + path, data=data, headers=headers or {}), timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            raise ComfyError(f"ComfyUI refused it ({e.code}): " + e.read().decode("utf-8", "replace")[:600]) from None
        except (urllib.error.URLError, OSError) as e:
            raise ComfyError(f"ComfyUI doesn't answer ({getattr(e, 'reason', e)})") from None

    def json(self, path, body=None, timeout=60):
        raw = self.http(path, None if body is None else json.dumps(body).encode(), {"Content-Type": "application/json"}, timeout)
        return json.loads(raw) if raw.strip() else None

    def missing(self):
        """What's not installed, per function: {"draw": ["vae/ae.safetensors"], ...}; an empty dict: everything is there."""
        have, out = {}, {}
        for fn, files in MODELS.items():
            for kind, name in files:
                if kind not in have:
                    have[kind] = {n.replace("\\", "/").split("/")[-1] for n in self.json("/models/" + kind, timeout=10) or []}
                if name not in have[kind]:
                    out.setdefault(fn, []).append(f"{kind}/{name}")
        return out

    def free(self):
        """Give the card back: a song or another program may want it."""
        self.freed = time.time()
        self.json("/free", {"unload_models": True, "free_memory": True}, timeout=30)

    def idle(self):
        q = self.json("/queue", timeout=10) or {}
        return not q.get("queue_running") and not q.get("queue_pending")

    def others(self):
        """MiB other programs hold on this card (a game, a language model), as far as ComfyUI can tell; 0 when it can't."""
        try:
            d = (self.json("/system_stats", timeout=10).get("devices") or [{}])[0]
            return max(0, (d["vram_total"] - d["vram_free"] - d.get("torch_vram_total", 0)) >> 20)
        except (KeyError, TypeError, IndexError):
            return 0

    def upload(self, path):
        name, b = f"studio_{uuid.uuid4().hex[:12]}.png", "----studio" + uuid.uuid4().hex
        with open(path, "rb") as f:
            blob = f.read()
        body = (f'--{b}\r\nContent-Disposition: form-data; name="image"; filename="{name}"\r\nContent-Type: application/octet-stream\r\n\r\n').encode() \
            + blob + f'\r\n--{b}\r\nContent-Disposition: form-data; name="overwrite"\r\n\r\ntrue\r\n--{b}--\r\n'.encode()
        d = json.loads(self.http("/upload/image", body, {"Content-Type": f"multipart/form-data; boundary={b}"}))
        return d["name"]

    def run(self, graph, out_path, stop=None, timeout=1800):
        """Run a workflow and keep its one result as out_path. stop() -> True takes it back."""
        pid = self.json("/prompt", {"prompt": graph, "client_id": "karapow-studio"})["prompt_id"]
        end, quiet = time.time() + timeout, 0
        while True:
            if stop and stop():
                self.cancel(pid)
                raise Stopped("stopped")
            if time.time() > end:
                self.cancel(pid)
                raise ComfyError(f"no result after {timeout // 60} minutes")
            try:
                h = (self.json("/history/" + pid) or {}).get(pid)
                quiet = 0
            except ComfyError:       # (busy loading a model, or restarting: a few missed answers are nothing)
                quiet += 1
                if quiet > 20:
                    raise
                h = None
            if h:
                st = h.get("status") or {}
                if st.get("status_str") == "error":
                    why = [m[1].get("exception_message") for m in st.get("messages") or [] if m[0] == "execution_error"]
                    raise ComfyError("ComfyUI failed: " + (" ".join(str(w) for w in why if w) or "no reason given").strip()[:400])
                if st.get("completed"):
                    break
            self.sleep(1)
        for out in h.get("outputs", {}).values():
            for files in out.values():
                for f in files if isinstance(files, list) else []:
                    if isinstance(f, dict) and f.get("filename"):
                        q = urllib.parse.urlencode({"filename": f["filename"], "subfolder": f.get("subfolder", ""), "type": f.get("type", "output")})
                        data = self.http("/view?" + q, timeout=180)
                        with open(out_path, "wb") as w:
                            w.write(data)
                        return out_path
        raise ComfyError("ComfyUI said it's done but there's no picture")

    def cancel(self, pid):
        """Take only this job back, waiting or running: others may be using the same ComfyUI."""
        try:
            self.json("/queue", {"delete": [pid]}, timeout=10)
            running = (self.json("/queue", timeout=10) or {}).get("queue_running") or []
            if any(pid in q[:3] for q in running):
                self.json("/interrupt", {"prompt_id": pid}, timeout=10)
        except ComfyError:
            pass

    # ---------- the three things it does ----------
    def draw(self, prompt, out, seed=None, size=SIZE, stop=None):
        return self.run(draw_graph(prompt, seed_of(seed), size), out, stop)

    def edit(self, prompt, pictures, out, seed=None, stop=None):
        return self.run(edit_graph(prompt, seed_of(seed), [self.upload(p) for p in pictures]), out, stop)

    def animate(self, picture, motion, out, seed=None, drawings=DRAWINGS, stop=None):
        return self.run(move_graph(motion, seed_of(seed), self.upload(picture), drawings), out, stop, timeout=3600)


def seed_of(seed):
    return random.randrange(2 ** 31) if seed is None else int(seed)


def _n(kind, **inputs):
    return {"class_type": kind, "inputs": inputs}


def draw_graph(prompt, seed, size):
    return {"unet": _n("UNETLoader", unet_name=Z_UNET, weight_dtype="default"), "clip": _n("CLIPLoader", clip_name=QWEN, type="lumina2", device="default"),
            "vae": _n("VAELoader", vae_name=Z_VAE), "pos": _n("CLIPTextEncode", clip=["clip", 0], text=prompt),
            "neg": _n("ConditioningZeroOut", conditioning=["pos", 0]), "shift": _n("ModelSamplingAuraFlow", model=["unet", 0], shift=3.0),
            "latent": _n("EmptySD3LatentImage", width=size[0], height=size[1], batch_size=1),
            "sample": _n("KSampler", model=["shift", 0], positive=["pos", 0], negative=["neg", 0], latent_image=["latent", 0], seed=seed, steps=8, cfg=1.0,
                         sampler_name="res_multistep", scheduler="simple", denoise=1.0),
            "decode": _n("VAEDecode", samples=["sample", 0], vae=["vae", 0]), "save": _n("SaveImage", images=["decode", 0], filename_prefix="studio/draw")}


def edit_graph(prompt, seed, names):
    g = {"unet": _n("UNETLoader", unet_name=K_UNET, weight_dtype="default"), "clip": _n("CLIPLoader", clip_name=QWEN, type="flux2", device="default"),
         "vae": _n("VAELoader", vae_name=K_VAE), "pos": _n("CLIPTextEncode", clip=["clip", 0], text=prompt), "neg": _n("ConditioningZeroOut", conditioning=["pos", 0])}
    pos, neg = ["pos", 0], ["neg", 0]
    for i, name in enumerate(names):
        g[f"load{i}"] = _n("LoadImage", image=name)
        g[f"fit{i}"] = _n("ImageScaleToTotalPixels", image=[f"load{i}", 0], upscale_method="lanczos", megapixels=1.0, resolution_steps=1)
        g[f"enc{i}"] = _n("VAEEncode", pixels=[f"fit{i}", 0], vae=["vae", 0])
        g[f"rp{i}"] = _n("ReferenceLatent", conditioning=pos, latent=[f"enc{i}", 0])
        g[f"rn{i}"] = _n("ReferenceLatent", conditioning=neg, latent=[f"enc{i}", 0])
        pos, neg = [f"rp{i}", 0], [f"rn{i}", 0]
    w, h = SIZE       # (always the film's shape, whatever shape the first picture has)
    g.update(latent=_n("EmptyFlux2LatentImage", width=w, height=h, batch_size=1), sigmas=_n("Flux2Scheduler", steps=4, width=w, height=h),
             guider=_n("CFGGuider", model=["unet", 0], positive=pos, negative=neg, cfg=1.0), noise=_n("RandomNoise", noise_seed=seed),
             sampler=_n("KSamplerSelect", sampler_name="euler"),
             sample=_n("SamplerCustomAdvanced", noise=["noise", 0], guider=["guider", 0], sampler=["sampler", 0], sigmas=["sigmas", 0], latent_image=["latent", 0]),
             decode=_n("VAEDecode", samples=["sample", 0], vae=["vae", 0]), save=_n("SaveImage", images=["decode", 0], filename_prefix="studio/edit"))
    return g


def move_graph(motion, seed, name, drawings):
    w, h = MOVE_SIZE
    g = {"clip": _n("CLIPLoader", clip_name=UMT5, type="wan", device="default"), "vae": _n("VAELoader", vae_name=WAN_VAE),
         "pos": _n("CLIPTextEncode", clip=["clip", 0], text=MOVE_STYLE + motion), "neg": _n("CLIPTextEncode", clip=["clip", 0], text=MOVE_NOT),
         "load": _n("LoadImage", image=name),
         "start": _n("WanImageToVideo", positive=["pos", 0], negative=["neg", 0], vae=["vae", 0], width=w, height=h, length=drawings, batch_size=1, start_image=["load", 0])}
    for k in ("high", "low"):
        g["u" + k] = _n("UNETLoader", unet_name=WAN[k], weight_dtype="default")
        g["l" + k] = _n("LoraLoaderModelOnly", model=["u" + k, 0], lora_name=LORA[k], strength_model=1.0)
        g["s" + k] = _n("ModelSamplingSD3", model=["l" + k, 0], shift=5.0)
    same = dict(noise_seed=seed, steps=4, cfg=1.0, sampler_name="euler", scheduler="simple", positive=["start", 0], negative=["start", 1])
    g["k1"] = _n("KSamplerAdvanced", model=["shigh", 0], latent_image=["start", 2], add_noise="enable", start_at_step=0, end_at_step=2, return_with_leftover_noise="enable", **same)
    g["k2"] = _n("KSamplerAdvanced", model=["slow", 0], latent_image=["k1", 0], add_noise="disable", start_at_step=2, end_at_step=4, return_with_leftover_noise="disable", **same)
    g.update(decode=_n("VAEDecode", samples=["k2", 0], vae=["vae", 0]), video=_n("CreateVideo", images=["decode", 0], fps=16.0),
             save=_n("SaveVideo", video=["video", 0], filename_prefix="studio/move", format="mp4", codec="h264"))
    return g
