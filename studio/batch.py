"""Batch list files (APP_PLAN 8-7, M3.5): status, dry run, run with skip of done entries, board images.
List file (JSON, UTF-8):
  {"id", "title"?, "project", "shot", "recipe"?, "common"?: take values (e.g. "quality": "draft"),
   "vars"? (or "chars"): {"NAME": text} replaces {NAME} in prompt and prompt_append,
   "entries" | "tests" | "shots": [{"id", "group"?, "title"?, "refs"?, "seed"? | "seeds"?: [..],
      "prompt"? | "prompt_file"? (relative to the list file, no {NAME}), "prompt_append"?, "take"?: {...},
      "project"?, "shot"?, "heading"?, "desc"?, "goal"?, "script"?}]}
Take = recipe + common + entry take + refs, seed, prompt. Take values win over recipe presets.
Items keep params.batch = "<list id>:<entry id>". A done item with the same tag, project, shot, seed and
quality is skipped (old story_run.py items have params.story). No model, node or workflow here (APP_PLAN 2)."""
import json
import math
import re
import shutil
import time
from pathlib import Path

from . import executor

VAR_RE = re.compile(r"\{([A-Z][A-Z0-9_]*)\}")
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_\-]*$")
ENTRY_KEYS = ("entries", "tests", "shots")
TEXT_KEYS = ("desc", "goal", "script")
SHOWN = ("custom_size", "width", "height", "resolution", "steps", "seed")
DEFAULT_FONTS = (r"C:\Windows\Fonts\malgun.ttf", r"C:\Windows\Fonts\malgunbd.ttf")


class BatchError(ValueError):
    pass


def _seeds(e):
    if "seeds" in e:
        return e["seeds"]
    return [e["seed"]] if "seed" in e else [None]


def load_list(path):
    p = Path(path)
    try:
        doc = json.loads(p.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as ex:
        raise BatchError("list file %s: %s" % (p, ex))
    if not isinstance(doc, dict) or not isinstance(doc.get("id"), str) or not ID_RE.match(doc["id"]):
        raise BatchError("list file needs an 'id' ([A-Za-z0-9_-])")
    keys = [k for k in ENTRY_KEYS if k in doc]
    if len(keys) != 1 or not isinstance(doc[keys[0]], list) or not doc[keys[0]]:
        raise BatchError("list file needs exactly one non-empty list: %s" % " | ".join(ENTRY_KEYS))
    vars_ = doc.get("vars", doc.get("chars", {}))
    errs, seen = [], set()
    if not isinstance(vars_, dict):
        errs.append("vars must be an object")
    if "common" in doc and not isinstance(doc["common"], dict):
        errs.append("common must be an object")
    for i, e in enumerate(doc[keys[0]], 1):
        if not isinstance(e, dict) or not isinstance(e.get("id"), str) or not ID_RE.match(e["id"]):
            errs.append("entry #%d needs an id ([A-Za-z0-9_-])" % i)
            continue
        eid = e["id"]
        if eid in seen:
            errs.append("duplicate entry id: %s" % eid)
        seen.add(eid)
        if not (e.get("project") or doc.get("project")) or not (e.get("shot") or doc.get("shot")):
            errs.append("%s: no project or shot (entry or list)" % eid)
        if "seed" in e and "seeds" in e:
            errs.append("%s: use only one of seed and seeds" % eid)
        elif "seed" in e or "seeds" in e:
            s = _seeds(e)
            if (not isinstance(s, list) or not s or len(set(map(str, s))) != len(s)
                    or any(isinstance(x, bool) or not isinstance(x, int) for x in s)):
                errs.append("%s: seeds must be a non-empty list of different integers" % eid)
        if "prompt" in e and "prompt_file" in e:
            errs.append("%s: use only one of prompt and prompt_file" % eid)
        if "take" in e and not isinstance(e["take"], dict):
            errs.append("%s: take must be an object" % eid)
        if "group" in e and not (isinstance(e["group"], str) and ID_RE.match(e["group"])):
            errs.append("%s: group must match [A-Za-z0-9_-]" % eid)
    if errs:
        raise BatchError("; ".join(errs))
    doc["_entries"], doc["_dir"], doc["_vars"] = doc[keys[0]], p.parent, vars_
    return doc


def fill(text, vars_, where):
    if not isinstance(text, str) or not text.strip():
        raise BatchError("%s: prompt must be a non-empty string" % where)
    missing = sorted({k for k in VAR_RE.findall(text) if k not in vars_})
    if missing:
        raise BatchError("%s: unknown placeholder %s" % (where, ", ".join("{%s}" % k for k in missing)))
    return VAR_RE.sub(lambda m: str(vars_[m.group(1)]), text)


def jobs(doc, only=None, group=None):
    if only:
        bad = sorted(set(only) - {e["id"] for e in doc["_entries"]})
        if bad:
            raise BatchError("--only: unknown entry id %s" % ", ".join(bad))
    out = []
    for e in doc["_entries"]:
        if (only and e["id"] not in only) or (group and e.get("group") != group):
            continue
        seeds = _seeds(e)
        for s in seeds:
            take = {"recipe": doc["recipe"]} if doc.get("recipe") else {}
            take.update(doc.get("common") or {})
            take.update(e.get("take") or {})
            if "refs" in e:
                take["refs"] = e["refs"]
            if s is not None:
                take["seed"] = s
            if "prompt" in e:
                take["prompt"] = fill(e["prompt"], doc["_vars"], e["id"])
            elif "prompt_file" in e:
                pf = Path(e["prompt_file"])
                take["prompt_file"] = str(pf if pf.is_absolute() else doc["_dir"] / pf)
            if "prompt_append" in e:
                take["prompt_append"] = fill(e["prompt_append"], doc["_vars"], e["id"])
            tag = "%s:%s" % (doc["id"], e["id"])
            take["batch"] = tag
            out.append({"name": e["id"] if len(seeds) == 1 else "%s_s%d" % (e["id"], s), "entry": e,
                        "tag": tag, "seed": take.get("seed"), "quality": take.get("quality"),
                        "project": e.get("project") or doc["project"], "shot": e.get("shot") or doc["shot"],
                        "take": take})
    return out


def done_index(reg):
    items = executor.Items(reg.data_dir)
    try:
        rows = items.list_items()
    finally:
        items.close()
    idx = {}
    for x in rows:
        p = x["compiled"].get("params") or {}
        tag = p.get("batch") or p.get("story")
        if tag and x["status"] == "done":
            idx.setdefault(tag, []).append(x)
    return idx


def find_done(idx, job):
    best = None
    for x in idx.get(job["tag"], []):
        if x["project"] != job["project"] or x["shot"] != job["shot"]:
            continue
        if job["seed"] is not None and x["seed"] != job["seed"]:
            continue
        if x["compiled"].get("quality") != job["quality"]:
            continue
        best = x
    return best


def status(reg, doc, js):
    idx = done_index(reg)
    items = {j["name"]: (find_done(idx, j) or {}).get("id") for j in js}
    return {"mode": "status", "ok": True, "list": doc["id"], "count": len(js),
            "done": sum(1 for v in items.values() if v), "todo": [k for k, v in items.items() if not v],
            "items": items}


def _err(ex):
    return getattr(ex, "errors", None) or ("%s: %s" % (type(ex).__name__, ex))[:1500]


def dry_run(reg, doc, js, out_dir):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    bad, warned = [], []
    for j in js:
        d = out / j["name"]
        if d.exists():
            shutil.rmtree(d)
        try:
            r = executor.run_take(reg, j["project"], j["shot"], j["take"], dry_run=True, out_dir=str(d))
        except Exception as ex:
            bad.append(j["name"])
            print("%-8s BAD %s" % (j["name"], _err(ex)), flush=True)
            continue
        c = json.loads((d / "compiled.json").read_text(encoding="utf-8"))
        wt = (d / "workflow_api.json").read_text(encoding="utf-8")
        fields = c.get("fields") or {}
        problems = []
        if len(r["images"]) != len(c["refs"]):
            problems.append("images %d != refs %d" % (len(r["images"]), len(c["refs"])))
        left = VAR_RE.findall(c["prompt"])
        if left:
            problems.append("placeholder left %s" % left)
        if "ref_max_side" in wt:
            problems.append("ref_max_side in workflow")
        want = dict(c.get("preset") or {})
        want.update(j["take"])
        for k, v in want.items():
            if k in fields and v != "auto" and fields[k] != v:
                problems.append("field %s=%r want %r" % (k, fields[k], v))
        if problems:
            bad.append(j["name"])
        if c["warnings"]:
            warned.append(j["name"])
        print("%-8s %s q=%s refs %s png %d prompt %d chars %s%s%s" % (
            j["name"], "BAD" if problems else "OK ", c.get("quality") or "-",
            [x["asset_id"] or "sheet" for x in c["refs"]], len(r["images"]), len(c["prompt"]),
            {k: fields.get(k) for k in SHOWN},
            (" PROBLEMS %s" % problems) if problems else "", (" WARN %s" % c["warnings"]) if c["warnings"] else ""),
            flush=True)
    return {"mode": "dry", "ok": not bad, "list": doc["id"], "dir": str(out), "count": len(js),
            "bad": bad, "warned": warned}


def ram_free_gb(client):
    try:
        st = json.loads(client._req("/system_stats"))
        return round(st["system"]["ram_free"] / 2 ** 30, 1)
    except Exception:
        return None


def run(reg, doc, js, client, min_ram=1.0, timeout=1800):
    idx = done_index(reg)
    t0, made, skipped, stop = time.time(), [], 0, None
    for j in js:
        x = find_done(idx, j)
        if x:
            skipped += 1
            print("%-8s skip (item %d)" % (j["name"], x["id"]), flush=True)
            continue
        fr = ram_free_gb(client)
        if fr is None or fr < min_ram:
            stop = "before %s: ComfyUI not reachable or ram_free %s GB < %.1f" % (j["name"], fr, min_ram)
            print("STOP " + stop, flush=True)
            break
        try:
            it = executor.run_take(reg, j["project"], j["shot"], j["take"], client=client, timeout=timeout)
        except Exception as ex:
            stop = "%s failed: %s" % (j["name"], _err(ex))
            print("FAILED " + stop, flush=True)
            break
        idx.setdefault(j["tag"], []).append(it)
        made.append({"id": j["name"], "item": it["id"], "status": it["status"], "seconds": it["seconds"]})
        print("%-8s item %d %s %.1f s (ram_free before %.1f GB)" % (
            j["name"], it["id"], it["status"], it["seconds"] or 0, fr), flush=True)
    return {"mode": "run", "ok": stop is None, "list": doc["id"], "count": len(js), "made": made,
            "skipped": skipped, "stop": stop, "seconds": round(time.time() - t0, 1)}


def _font(paths, size):
    from PIL import ImageFont
    for p in paths:
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            pass
    return None


def _subtitle(doc, cells, have):
    s = "StrataStudio %s · done %d/%d" % (doc["id"], len(have), len(cells))
    if have:
        c = have[0]["compiled"]
        v = dict(c.get("params") or {})
        v.update(c.get("fields") or {})
        size = "image 1 size" if v.get("custom_size") is False else "%sx%s" % (v.get("width"), v.get("height"))
        s += " · quality %s · %s, resolution %s, steps %s, ref_max_side %s" % (
            c.get("quality") or "-", size, v.get("resolution", "-"), v.get("steps", "-"),
            v.get("ref_max_side") or "-")
    return s


def board(reg, doc, js, out, cols=3, cell=None, font=None, title=None):
    """Storyboard (entries with desc/goal/script) or contact sheet: one cell per job, done item picture."""
    from PIL import Image, ImageDraw, ImageFont
    if not js:
        raise BatchError("board: no entries")
    idx = done_index(reg)
    cells = [(j, find_done(idx, j)) for j in js]
    have = [x for _, x in cells if x]
    common = doc.get("common") or {}
    if cell:
        cw, ch = cell
    elif common.get("width") and common.get("height"):
        cw, ch = int(common["width"]), int(common["height"])
    elif have:
        with Image.open(Path(reg.data_dir) / have[0]["file"]) as im:
            w, h = im.size
        k = min(1.0, 640.0 / w)
        cw, ch = max(1, round(w * k)), max(1, round(h * k))
    else:
        cw, ch = 512, 672
    regular = [font] if font else [DEFAULT_FONTS[0]]
    bold = [font] if font else [DEFAULT_FONTS[1], DEFAULT_FONTS[0]]
    f_txt, warning = _font(regular, 20), None
    if f_txt is None:
        warning = "font not found (%s); Korean text will not render" % (font or DEFAULT_FONTS[0])
        f_txt = f_b = f_t = f_s = ImageFont.load_default()
    else:
        f_b, f_t, f_s = _font(bold, 22) or f_txt, _font(bold, 34) or f_txt, _font(regular, 15) or f_txt
    th = 250 if any(j["entry"].get(k) for j in js for k in TEXT_KEYS) else 84
    gap, m, top = 18, 28, 100
    cols = max(1, min(int(cols), len(cells)))
    rows = math.ceil(len(cells) / cols)
    W = m * 2 + cols * cw + (cols - 1) * gap
    H = top + rows * (ch + th + gap) + m
    img = Image.new("RGB", (W, H), (18, 18, 20))
    d = ImageDraw.Draw(img)
    d.text((m, 22), title or doc.get("title") or doc["id"], fill=(255, 255, 255), font=f_t)
    d.text((m, 66), _subtitle(doc, cells, have), fill=(170, 170, 170), font=f_s)

    def wrap(text, fnt, width):
        lines = []
        for para in str(text).split("\n"):
            cur = ""
            for chx in para:
                if cur and d.textlength(cur + chx, font=fnt) > width:
                    lines.append(cur)
                    cur = "" if chx == " " else chx
                else:
                    cur += chx
            lines.append(cur)
        return lines

    for n, (j, x) in enumerate(cells):
        x0 = m + (n % cols) * (cw + gap)
        y0 = top + (n // cols) * (ch + th + gap)
        d.rectangle([x0, y0, x0 + cw - 1, y0 + ch - 1], fill=(40, 40, 44))
        if x:
            with Image.open(Path(reg.data_dir) / x["file"]) as im:
                im = im.convert("RGB")
                k = min(cw / im.width, ch / im.height)
                sz = (max(1, round(im.width * k)), max(1, round(im.height * k)))
                if sz != im.size:
                    im = im.resize(sz, Image.LANCZOS)
                img.paste(im, (x0 + (cw - sz[0]) // 2, y0 + (ch - sz[1]) // 2))
            refs = ", ".join((r.get("asset_id") or "sheet").split(":", 1)[-1]
                             for r in x["compiled"].get("refs") or [])
            foot = "#%d  %.1f s  seed %s  refs %s" % (x["id"], x["seconds"] or 0, x["seed"], refs)
        else:
            d.text((x0 + 20, y0 + 20), "미생성", fill=(220, 220, 220), font=f_b)
            foot = "not generated"
        e = j["entry"]
        label = e.get("heading") or " · ".join(str(e[k]) for k in ("group", "title") if e.get(k))
        y, limit = y0 + ch + 10, y0 + ch + th - 24
        for line in wrap(("%s  %s" % (j["name"], label)) if label else j["name"], f_b, cw):
            if y < limit:
                d.text((x0, y), line, fill=(255, 255, 255), font=f_b)
            y += 30
        for key, color in (("desc", (215, 215, 215)), ("goal", (150, 200, 255)), ("script", (255, 210, 100))):
            if not e.get(key):
                continue
            if key != "desc":
                y += 4
            for line in wrap(e[key], f_txt, cw):
                if y < limit:
                    d.text((x0, y), line, fill=color, font=f_txt)
                    y += 27
        d.text((x0, y0 + ch + th - 22), foot, fill=(130, 130, 130), font=f_s)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    return {"file": str(out), "size": [W, H], "cells": len(cells), "done": len(have),
            "missing": [j["name"] for j, x in cells if not x], "warning": warning}


def cli_main(reg, args):
    doc = load_list(args.file)
    only = {s.strip() for s in args.only.split(",") if s.strip()} if args.only else None
    js = jobs(doc, only, args.group)
    if not js:
        raise BatchError("no entries selected")
    if args.cmd == "board":
        cell = None
        if args.cell:
            mm = re.match(r"^(\d+)x(\d+)$", args.cell)
            if not mm:
                raise BatchError("--cell must be WxH, e.g. 512x672")
            cell = (int(mm.group(1)), int(mm.group(2)))
        out = Path(args.out) if args.out else doc["_dir"] / ("%s_board.png" % doc["id"])
        title = args.title or doc.get("title") or doc["id"]
        if not args.by_group:
            return dict(board(reg, doc, js, out, args.cols, cell, args.font, title), ok=True)
        groups = []
        for j in js:
            g = j["entry"].get("group") or "nogroup"
            if g not in groups:
                groups.append(g)
        boards = []
        for g in groups:
            gj = [j for j in js if (j["entry"].get("group") or "nogroup") == g]
            boards.append(board(reg, doc, gj, out.with_name("%s_%s%s" % (out.stem, g, out.suffix or ".png")),
                                args.cols, cell, args.font, "%s · %s" % (title, g)))
        return {"ok": True, "boards": boards}
    if args.status:
        return status(reg, doc, js)
    if args.dry_run:
        return dry_run(reg, doc, js, args.dry_run)
    return run(reg, doc, js, executor.ComfyClient(args.comfy), args.min_ram, args.timeout)
