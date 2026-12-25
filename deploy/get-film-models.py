#!/usr/bin/env python3
"""The models for a song's own comic video (README: "A video of its own"), fetched into ComfyUI's models folder: about 63 GB.

    python3 deploy/get-film-models.py /path/to/ComfyUI/models [--dry] [--only draw,edit,animate]

Standard library only; no login needed. What's there already in full is skipped, a cut-off download goes on where it stopped.
draw is Z-Image Turbo, edit FLUX.2 klein 4B, animate Wan 2.2 14B (all three: Apache 2.0 on their makers' model cards)."""
import argparse, os, shutil, sys, urllib.error, urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
HF = "https://huggingface.co/"
Z, WAN = HF + "Comfy-Org/z_image_turbo/resolve/main/split_files/", HF + "Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/"
WHERE = {   # file: (address, bytes)
    "z_image_turbo_bf16.safetensors": (Z, 12309866400), "qwen_3_4b.safetensors": (Z, 8044982048), "ae.safetensors": (Z, 335304388),
    "flux-2-klein-4b-fp8.safetensors": (HF + "black-forest-labs/FLUX.2-klein-4b-fp8/resolve/main/", 4070624520),
    "flux2-vae.safetensors": (HF + "Comfy-Org/flux2-dev/resolve/main/split_files/", 336213556),
    "wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors": (WAN, 14294742832), "wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors": (WAN, 14294742832),
    "wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors": (WAN, 1226977424), "wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors": (WAN, 1226977424),
    "umt5_xxl_fp8_e4m3fn_scaled.safetensors": (WAN, 6735906897), "wan_2.1_vae.safetensors": (WAN, 253815318)}


def address(kind, name):
    base = WHERE[name][0]
    return base + (f"{kind}/" if base.endswith("split_files/") else "") + name


def fetch(url, path, size):
    part = path + ".part"
    have = os.path.getsize(part) if os.path.exists(part) else 0
    if have < size:
        req = urllib.request.Request(url, headers={"User-Agent": "karapow-studio", **({"Range": f"bytes={have}-"} if have else {})})
        with urllib.request.urlopen(req, timeout=60) as r:
            if have and r.status != 206:
                have = 0
            with open(part, "ab" if have else "wb") as f:
                while chunk := r.read(8 << 20):
                    f.write(chunk)
                    have += len(chunk)
                    print(f"\r  {have / 1e9:.1f} of {size / 1e9:.1f} GB", end="", flush=True)
        print()
    if os.path.getsize(part) != size:
        raise OSError(f"{os.path.getsize(part)} bytes instead of {size}: start again to go on (or remove {part})")
    os.replace(part, path)


def main():
    import comfy
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("models", help="ComfyUI's models folder")
    p.add_argument("--dry", action="store_true", help="only say what's missing")
    p.add_argument("--only", default="draw,edit,animate")
    a = p.parse_args()
    if not os.path.isdir(a.models):
        sys.exit(f"{a.models} isn't a folder")
    want = list(dict.fromkeys(f for fn in a.only.split(",") for f in comfy.MODELS[fn.strip()]))
    todo = [(k, n) for k, n in want if not (os.path.exists(q := os.path.join(a.models, k, n)) and os.path.getsize(q) == WHERE[n][1])]
    need = sum(WHERE[n][1] for _, n in todo)
    print(f"{len(want) - len(todo)} of {len(want)} files are there; to fetch: {need / 1e9:.0f} GB")
    for k, n in todo:
        print(f"{k}/{n}  {WHERE[n][1] / 1e9:.1f} GB")
        if a.dry:
            continue
        if shutil.disk_usage(a.models).free < WHERE[n][1] + (2 << 30):
            sys.exit("not enough room on that disk")
        os.makedirs(os.path.join(a.models, k), exist_ok=True)
        try:
            fetch(address(k, n), os.path.join(a.models, k, n), WHERE[n][1])
        except (OSError, urllib.error.URLError) as e:
            sys.exit(f"  failed: {e}")


if __name__ == "__main__":
    main()
