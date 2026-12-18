r"""E1-2 staged engine for recipe keyframe_qwen21 (ARCHITECTURE 7 staged_qwen21; method of
E:/gemini/projects/freeram/test_wuxia_steps.py). No ComfyUI server, no PromptExecutor.
Reads workflow_api.json files compiled by the app and runs them in 3 stages:
  stage1: text encoder + VAE once, encode every distinct prompt/refs, unload the text encoder
  stage2: diffusion model once, sample every job, unload
  stage3: VAE, decode and save every job
usage: python staged_qwen21.py OUT_DIR WORKFLOW_JSON [...] [--count N] [--comfy DIR]
--count N: N images per workflow, seeds = workflow seed, +1, +2, ..."""
import argparse, asyncio, gc, hashlib, inspect, json, os, sys, threading, time, traceback
ap = argparse.ArgumentParser()
ap.add_argument("out"); ap.add_argument("workflows", nargs="+")
ap.add_argument("--count", type=int, default=1)
ap.add_argument("--comfy", default=r"E:\video\comfyui\ComfyUI")
a = ap.parse_args()
out = os.path.abspath(a.out); os.makedirs(out, exist_ok=True)
wfs = [os.path.abspath(p) for p in a.workflows]
import psutil
proc = psutil.Process(); mem = {"rss": 0, "min": None, "smin": None}; stop = [False]
def watch():
    while not stop[0]:
        r = proc.memory_info().rss; av = psutil.virtual_memory().available
        mem["rss"] = max(mem["rss"], r)
        mem["min"] = av if mem["min"] is None else min(mem["min"], av)
        mem["smin"] = av if mem["smin"] is None else min(mem["smin"], av)
        time.sleep(0.2)
threading.Thread(target=watch, daemon=True).start()
rep = {"ok": False, "stages": {}}
def gb(x):
    return round((x or 0) / 2**30, 2)
def finish(code):
    stop[0] = True
    rep["peak_rss_gb"] = gb(mem["rss"]); rep["min_free_ram_gb"] = gb(mem["min"])
    with open(os.path.join(out, "report.json"), "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=1)
    print("REPORT " + json.dumps(rep, ensure_ascii=False), flush=True)
    sys.stdout.flush(); sys.stderr.flush(); os._exit(code)
class Stage:
    def __init__(self, name):
        self.name = name
    def __enter__(self):
        self.t = time.time(); mem["smin"] = None
        print("[%s] start" % self.name, flush=True)
        return self
    def __exit__(self, *e):
        rep["stages"][self.name] = {"s": round(time.time() - self.t, 1), "min_free_ram_gb": gb(mem["smin"])}
        print("[%s] %s" % (self.name, rep["stages"][self.name]), flush=True)
        return False
T0 = time.time()
sys.argv = [sys.argv[0]]; sys.path.insert(0, a.comfy); os.chdir(a.comfy)
import folder_paths
try:
    from utils.extra_config import load_extra_path_config
    y = os.path.join(a.comfy, "extra_model_paths.yaml")
    if os.path.isfile(y):
        load_extra_path_config(y)
except Exception as e:
    print("extra_model_paths skipped:", e)
import nodes, torch, numpy as np
from PIL import Image, ImageOps
import comfy.model_management as mm

def is_link(x):
    return isinstance(x, list) and len(x) == 2 and isinstance(x[0], str) and isinstance(x[1], int)

def parse(path):
    with open(path, encoding="utf-8") as f:
        wf = json.load(f)
    def val(x):
        while is_link(x):
            n = wf[x[0]]; ct = n["class_type"]; i = n["inputs"]
            if ct == "ComfySwitchNode":
                x = i["on_true"] if val(i["switch"]) else i["on_false"]
            elif ct == "PreviewAny":
                x = i["source"]
            elif ct.startswith("Primitive"):
                x = i.get("value")
            else:
                return ("NODE", x[0], x[1], ct)
        return x
    def node(x, want):
        v = val(x)
        if not (isinstance(v, tuple) and v[3] in want):
            raise ValueError("unsupported link %s -> %s (want %s)" % (x, v, want))
        return v[1], wf[v[1]]["inputs"]
    def lits(inp):
        return {k: v for k, v in inp.items() if not is_link(v)}
    ks = [k for k, n in wf.items() if n["class_type"] == "KSampler"]
    if len(ks) != 1:
        raise ValueError("need exactly one KSampler, found %d" % len(ks))
    ki = wf[ks[0]]["inputs"]
    mid, mi = node(ki["model"], ("QwenImage21Cache", "UNETLoader"))
    cache = None
    if wf[mid]["class_type"] == "QwenImage21Cache":
        cache = lits(mi); mid, mi = node(mi["model"], ("UNETLoader",))
    eid, ei = node(ki["positive"], ("TextEncodeQwenImage21",))
    _, ci = node(ei["clip"], ("CLIPLoader",))
    _, vi = node(ei["vae"], ("VAELoader",))
    images = {}
    for k, v in ei.items():
        if k.startswith("images."):
            _, li = node(v, ("LoadImage",))
            name = li["image"]
            cand = [os.path.join(os.path.dirname(path), os.path.basename(name)), os.path.join(folder_paths.get_input_directory(), name)]
            p = next((c for c in cand if os.path.isfile(c)), None)
            if p is None:
                raise ValueError("reference image not found: %s" % name)
            images[k.split(".", 1)[1]] = p
    lv = val(ki["latent_image"])
    if isinstance(lv, tuple) and lv[3] == "TextEncodeQwenImage21":
        latent = "enc"
    elif isinstance(lv, tuple) and lv[3] == "EmptyLatentImage":
        latent = lits(wf[lv[1]]["inputs"])
    else:
        raise ValueError("unsupported latent %s" % (lv,))
    sp = {k: val(ki[k]) for k in ("seed", "steps", "cfg", "sampler_name", "scheduler", "denoise")}
    prompt = val(ei["prompt"]); neg = val(ei.get("negative_prompt", "")); res = val(ei.get("resolution", 1024))
    for nm, v in (("prompt", prompt), ("negative_prompt", neg), ("resolution", res)) + tuple(sp.items()):
        if isinstance(v, tuple):
            raise ValueError("%s is not a plain value: %s" % (nm, v))
    return {"unet": lits(mi), "cache": cache, "clip": lits(ci), "vae": lits(vi), "prompt": prompt,
            "negative": neg, "resolution": res, "images": images, "latent": latent, "ks": sp, "wf": path}

def call(ct, **kw):
    cls = nodes.NODE_CLASS_MAPPINGS[ct]
    if hasattr(cls, "define_schema"):
        o = cls.execute(**kw)
        r = getattr(o, "result", None)
        return tuple(r) if r is not None else tuple(o)
    return getattr(cls(), cls.FUNCTION)(**kw)

def load_img(p):
    im = ImageOps.exif_transpose(Image.open(p)).convert("RGB")
    return torch.from_numpy(np.array(im).astype(np.float32) / 255.0)[None,]

def file_sha(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()

def release():
    mm.unload_all_models(); mm.soft_empty_cache(); gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()

def main():
    sig = inspect.signature(nodes.init_extra_nodes).parameters
    r = nodes.init_extra_nodes(**{k: False for k in ("init_custom_nodes", "init_api_nodes") if k in sig})
    if inspect.iscoroutine(r):
        asyncio.run(r)
    rep["init_s"] = round(time.time() - T0, 1)
    jobs = []
    for p in wfs:
        j = parse(p)
        for k in range(max(1, a.count)):
            jj = dict(j); jj["ks"] = dict(j["ks"], seed=int(j["ks"]["seed"]) + k); jobs.append(jj)
    J0 = jobs[0]
    for j in jobs:
        for key in ("unet", "cache", "clip", "vae"):
            if j[key] != J0[key]:
                raise ValueError("workflows use different %s (one model set per run for now)" % key)
    rep["jobs"] = len(jobs)
    with torch.inference_mode():
        with Stage("stage1_encode"):
            clip = call("CLIPLoader", **J0["clip"])[0]
            vae = call("VAELoader", **J0["vae"])[0]
            enc = {}
            for j in jobs:
                key = json.dumps([j["prompt"], j["negative"], j["resolution"], {n: file_sha(p) for n, p in j["images"].items()}], sort_keys=True)
                if key not in enc:
                    ims = {n: load_img(p) for n, p in sorted(j["images"].items())}
                    enc[key] = call("TextEncodeQwenImage21", clip=clip, prompt=j["prompt"], negative_prompt=j["negative"],
                                    vae=vae, resolution=j["resolution"], images=ims)[:3]
                j["enc"] = enc[key]
            rep["encodes"] = len(enc)
            del clip; release()
        with Stage("stage2_sample"):
            model = call("UNETLoader", **J0["unet"])[0]
            if J0["cache"]:
                model = call("QwenImage21Cache", model=model, **J0["cache"])[0]
            for n, j in enumerate(jobs):
                t = time.time()
                pos, neg, lat = j["enc"]
                latent = lat if j["latent"] == "enc" else call("EmptyLatentImage", **j["latent"])[0]
                j["samples"] = call("KSampler", model=model, positive=pos, negative=neg, latent_image=latent, **j["ks"])[0]
                print("  sampled %d/%d seed %s (%.1fs)" % (n + 1, len(jobs), j["ks"]["seed"], time.time() - t), flush=True)
            del model; release()
        with Stage("stage3_decode"):
            files = []
            for n, j in enumerate(jobs):
                img = call("VAEDecode", samples=j["samples"], vae=vae)[0]
                arr = np.clip(255.0 * img[0].float().cpu().numpy(), 0, 255).astype(np.uint8)
                fp = os.path.join(out, "%02d_seed%s.png" % (n + 1, j["ks"]["seed"]))
                Image.fromarray(arr).save(fp); files.append(fp)
            del vae; release()
    rep["files"] = files; rep["ok"] = True
    rep["total_s"] = round(time.time() - T0, 1); rep["per_image_s"] = round(rep["total_s"] / len(jobs), 1)

try:
    main(); finish(0)
except Exception as e:
    rep["error"] = "%s: %s" % (type(e).__name__, e); traceback.print_exc(); finish(1)