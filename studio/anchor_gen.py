"""E1a Anchor Auto-Generation Engine (staged_qwen21 T2I + I2I)."""
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW_TEMPLATE = ROOT / "studio" / "recipes" / "keyframe" / "keyframe_qwen21" / "workflow_api.json"
STAGED_SCRIPT = ROOT / "studio" / "engine" / "staged_qwen21.py"
DEFAULT_COMFY = Path(r"E:\video\comfyui\ComfyUI")

KIND_SIZES = {
    "char": (768, 1024),
    "outfit": (768, 1024),
    "place": (1024, 768),
    "prop": (896, 896),
}

GENRE_STYLE_PROMPTS = {
    "webtoon": (
        "Transform <image1> into a high-end Korean Naver webtoon / manhwa illustration: "
        "clean crisp ink linework, refined cel-shaded coloring, cinematic webtoon lighting, "
        "preserving the exact facial identity, hairstyle, age, outfit, and composition of <image1>. "
        "Plain light neutral background, no text, no speech bubbles, single frame."
    ),
    "anime": (
        "Transform <image1> into a theatrical Japanese anime key visual: "
        "clean anime line art, luminous cel shading, expressive anime eyes while strictly preserving "
        "the exact facial identity, hairstyle, age, and outfit of <image1>. "
        "Plain light neutral background, no text, single frame."
    ),
    "drama": (
        "Enhance <image1> into a cinematic Korean prestige live-action drama still: "
        "natural 35mm film grain, subtle anamorphic lens character, realistic skin texture, "
        "preserving the exact facial identity, hairstyle, age, and outfit of <image1>. Single frame."
    ),
    "wuxia": (
        "Transform <image1> into a cinematic Korean historical wuxia drama portrait: "
        "rich filmic texture, atmospheric natural lighting, preserving the exact facial identity "
        "of <image1>. Single frame."
    ),
    "novel": (
        "Transform <image1> into a detailed painterly Korean web-novel cover illustration: "
        "rich digital brushwork, refined semi-realistic shading, preserving the exact facial identity, "
        "hairstyle, and outfit of <image1>. Plain neutral background, no text."
    ),
}


def _load_template():
    return json.loads(WORKFLOW_TEMPLATE.read_text(encoding="utf-8-sig"))


def default_size(kind):
    return KIND_SIZES.get(kind, (896, 896))


def build_t2i_workflow(prompt, seed=None, width=768, height=1024, steps=18, cfg=1.0):
    wf = _load_template()
    if seed is None:
        seed = random.randint(100000, 999999999)
    wf["459:484"]["inputs"]["switch"] = False
    wf["459:484"]["inputs"]["on_false"] = str(prompt).strip()
    enc_in = wf["459:474"]["inputs"]
    for k in list(enc_in.keys()):
        if k.startswith("images."):
            del enc_in[k]
    enc_in["resolution"] = max(width, height)
    wf["459:456"]["inputs"]["width"] = int(width)
    wf["459:456"]["inputs"]["height"] = int(height)
    wf["459:456"]["inputs"]["batch_size"] = 1
    wf["459:468"]["inputs"]["switch"] = True
    ks = wf["459:458"]["inputs"]
    ks["seed"] = int(seed)
    ks["steps"] = int(steps)
    ks["cfg"] = float(cfg)
    return wf, int(seed)


def build_i2i_workflow(prompt, ref_image_path, seed=None, width=768, height=1024, steps=20, cfg=1.0):
    wf = _load_template()
    if seed is None:
        seed = random.randint(100000, 999999999)
    wf["459:484"]["inputs"]["switch"] = False
    wf["459:484"]["inputs"]["on_false"] = str(prompt).strip()
    wf["470"]["inputs"]["image"] = os.path.basename(str(ref_image_path))
    enc_in = wf["459:474"]["inputs"]
    for k in list(enc_in.keys()):
        if k.startswith("images.") and k != "images.image_1":
            del enc_in[k]
    enc_in["images.image_1"] = ["470", 0]
    enc_in["resolution"] = max(width, height)
    wf["459:468"]["inputs"]["switch"] = False
    ks = wf["459:458"]["inputs"]
    ks["seed"] = int(seed)
    ks["steps"] = int(steps)
    ks["cfg"] = float(cfg)
    return wf, int(seed)


def _extract_pngs_from_out(out_dir, expected_count):
    out_p = Path(out_dir)
    rep_p = out_p / "report.json"
    found = []
    if rep_p.is_file():
        try:
            rep = json.loads(rep_p.read_text(encoding="utf-8"))
            for key in ("files", "outputs", "images", "results"):
                val = rep.get(key)
                if isinstance(val, list):
                    for item in val:
                        if isinstance(item, str) and Path(item).is_file():
                            found.append(Path(item))
                        elif isinstance(item, dict):
                            fp = item.get("file") or item.get("path") or item.get("out")
                            if fp and Path(fp).is_file():
                                found.append(Path(fp))
        except Exception:
            pass
    if len(found) < expected_count:
        found = sorted(out_p.glob("*.png"), key=lambda p: (p.name, p.stat().st_mtime))
    return found


def run_staged_batch(data_dir, jobs, comfy_dir=None, timeout=1800, on_log=None):
    if not jobs:
        return []
    data_root = Path(data_dir).resolve()
    comfy = str(comfy_dir or DEFAULT_COMFY)
    tmp_dir = Path(tempfile.mkdtemp(prefix="strata_anchor_"))
    wf_dir = tmp_dir / "wfs"
    out_dir = tmp_dir / "out"
    wf_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    expanded = []
    wf_paths = []
    try:
        idx = 0
        for job in jobs:
            count = max(1, int(job.get("count") or 1))
            base_seed = job.get("seed")
            if base_seed is None:
                base_seed = random.randint(100000, 999999999)
            w, h = default_size(job.get("kind", "char"))
            w = int(job.get("width") or w)
            h = int(job.get("height") or h)
            mode = job.get("mode") or "t2i"
            steps = int(job.get("steps") or (20 if mode == "i2i" else 18))
            ref_abs = job.get("ref_file")
            if mode == "i2i":
                if not ref_abs or not Path(ref_abs).is_file():
                    raise ValueError(f"i2i ref_file missing: {ref_abs}")
                shutil.copy2(ref_abs, wf_dir / Path(ref_abs).name)
            for c in range(count):
                seed = int(base_seed) + c
                if mode == "i2i":
                    wf, seed = build_i2i_workflow(job["prompt"], ref_abs, seed=seed, width=w, height=h, steps=steps)
                else:
                    wf, seed = build_t2i_workflow(job["prompt"], seed=seed, width=w, height=h, steps=steps)
                wf_path = wf_dir / f"{idx:03d}_{job['kind']}_{job['name']}.json"
                wf_path.write_text(json.dumps(wf, ensure_ascii=False, indent=2), encoding="utf-8")
                wf_paths.append(str(wf_path))
                expanded.append({"job": job, "seed": seed, "wf_path": str(wf_path)})
                idx += 1

        cmd = [sys.executable, str(STAGED_SCRIPT), str(out_dir)] + wf_paths + ["--count", "1", "--comfy", comfy]
        if on_log:
            on_log(f"staged_qwen21 실행 시작 ({len(wf_paths)}건)")
        t0 = time.time()
        proc = subprocess.run(
            cmd,
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        elapsed = round(time.time() - t0, 1)
        if on_log:
            on_log(f"staged_qwen21 완료 (rc={proc.returncode}, {elapsed}s)")
        if proc.returncode != 0:
            tail = (proc.stdout + "\n" + proc.stderr)[-1200:]
            raise RuntimeError(f"staged_qwen21 failed (rc={proc.returncode}): {tail}")

        pngs = _extract_pngs_from_out(out_dir, len(expanded))
        if len(pngs) < len(expanded):
            raise RuntimeError(f"expected {len(expanded)} pngs, found {len(pngs)} in {out_dir}")

        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        results = []
        for i, item in enumerate(expanded):
            job = item["job"]
            pid = job["project_id"]
            kind = job["kind"]
            name = job["name"]
            target = job.get("target") or "real"
            dest_dir = data_root / "projects" / pid / "anchors" / f"{kind}_{name}"
            dest_dir.mkdir(parents=True, exist_ok=True)
            fname = f"{target}_{ts}_{item['seed']}.png"
            dest_path = dest_dir / fname
            shutil.copy2(pngs[i], dest_path)
            rel = dest_path.relative_to(data_root).as_posix()
            results.append({
                "job": job,
                "file_rel": rel,
                "seed": item["seed"],
                "elapsed_s": elapsed,
            })
        return results
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
