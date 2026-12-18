"""Recipe executor (APP_PLAN 3, 4; M3): compiled shot -> ComfyUI API workflow -> run -> item.
Node ids, model names and the workflow live only in the recipe folder (APP_PLAN 2).
HTTP uses urllib (stdlib). Images use Pillow (ComfyUI python, APP_PLAN 2 rev 5)."""
import copy
import datetime
import hashlib
import io
import json
import random
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from PIL import Image

from .recipes import NAME_RE, RECIPE_ROOT
from .vml import compile_shot

ITEM_SCHEMA = """
CREATE TABLE IF NOT EXISTS item(
  id INTEGER PRIMARY KEY AUTOINCREMENT, project TEXT NOT NULL, shot TEXT NOT NULL,
  kind TEXT NOT NULL, recipe TEXT, compiled TEXT NOT NULL, seed INTEGER,
  file TEXT, status TEXT NOT NULL, error TEXT, selected INTEGER NOT NULL DEFAULT 0,
  note TEXT NOT NULL DEFAULT '', created TEXT NOT NULL, seconds REAL, prompt_id TEXT);
"""
RESAMPLE = {"lanczos": Image.LANCZOS, "bicubic": Image.BICUBIC, "bilinear": Image.BILINEAR}


class ExecError(Exception):
    pass


def _now():
    return datetime.datetime.now().isoformat(timespec="seconds")


# ---------- recipe ----------
def recipe_dir(name, root=None):
    if not isinstance(name, str) or not NAME_RE.match(name):
        raise ExecError("bad recipe name %r" % (name,))
    for p in sorted(Path(root or RECIPE_ROOT).glob("*/%s/recipe.json" % name)):
        return p.parent
    raise ExecError("recipe not registered: %s" % name)


def load(name, root=None):
    d = recipe_dir(name, root)
    rec = json.loads((d / "recipe.json").read_text(encoding="utf-8-sig"))
    wf = json.loads((d / "workflow_api.json").read_text(encoding="utf-8-sig"))
    return rec, wf


# ---------- images ----------
def to_rgb(path):
    with Image.open(path) as im:
        return im.convert("RGB")


def compose_sheet(files, rule):
    """Side by side, each scaled to rule height (keep aspect), gap of gap_color, no outer margin."""
    for k in ("height", "gap", "gap_color", "resample"):
        if k not in rule:
            raise ExecError("recipe sheet rule needs '%s'" % k)
    h, gap = int(rule["height"]), int(rule["gap"])
    rs = RESAMPLE.get(str(rule["resample"]).lower())
    if rs is None:
        raise ExecError("unknown sheet resample %r" % rule["resample"])
    parts = []
    for f in files:
        im = to_rgb(f)
        parts.append(im.resize((max(1, round(im.width * h / im.height)), h), rs))
    total = sum(p.width for p in parts) + gap * (len(parts) - 1)
    canvas = Image.new("RGB", (total, h), tuple(rule["gap_color"]))
    x = 0
    for p in parts:
        canvas.paste(p, (x, 0))
        x += p.width + gap
    return canvas


def shrink(im, max_side):
    """Scale down so the long side is at most max_side (draft refs, APP_PLAN 8-7). Smaller images are kept."""
    if not max_side:
        return im
    try:
        m = int(max_side)
    except (TypeError, ValueError):
        raise ExecError("ref_max_side must be a number: %r" % (max_side,))
    if m < 64:
        raise ExecError("ref_max_side too small: %d (min 64)" % m)
    w, h = im.size
    if max(w, h) <= m:
        return im
    k = m / max(w, h)
    return im.resize((max(1, round(w * k)), max(1, round(h * k))), Image.LANCZOS)


def png_bytes(im):
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


def prepare_images(compiled, rec, uploader):
    """One image per slot (sheets composited). uploader(name, data) -> name for the loader input."""
    names = []
    for r in compiled["refs"]:
        if r.get("sheet"):
            missing = [s["asset_id"] for s in r["sheet"] if not s.get("file")]
            if missing:
                raise ExecError("slot %d sheet part has no file (generated frame not filled yet): %s"
                                % (r["slot"], missing))
            if not rec.get("sheet"):
                raise ExecError("recipe '%s' has no sheet rule" % rec.get("name"))
            im = compose_sheet([s["file"] for s in r["sheet"]], rec["sheet"])
        else:
            if not r.get("file"):
                raise ExecError("slot %d (%s) has no file (generated frame not filled yet)"
                                % (r["slot"], r["asset_id"]))
            im = to_rgb(r["file"])
        im = shrink(im, (compiled.get("params") or {}).get("ref_max_side"))
        data = png_bytes(im)
        names.append(uploader("%s.png" % hashlib.sha256(data).hexdigest()[:16], data))
    return names


# ---------- workflow ----------
def build_workflow(compiled, rec, wf, image_names, seed, prefix):
    wf = copy.deepcopy(wf)
    fields = rec.get("fields") or []

    def node(nid, inp, what):
        n = wf.get(str(nid))
        if n is None or inp not in n.get("inputs", {}):
            raise ExecError("recipe %s: node %s input %s not in workflow_api.json" % (what, nid, inp))
        return n

    ref_fields = sorted((f for f in fields if f["type"] == "image_ref"), key=lambda f: f.get("slot", 0))
    rs = rec.get("ref_slots")
    n = len(image_names)
    limit = rec.get("max_refs_limit") or rec.get("max_refs") or len(ref_fields)
    if n < 1:
        raise ExecError("no reference images")
    if n > limit:
        raise ExecError("%d images, over max_refs_limit %d" % (n, limit))
    if n != len(ref_fields) and not rs:
        raise ExecError("%d images but recipe has %d image_ref fields and no ref_slots" % (n, len(ref_fields)))
    for i, name in enumerate(image_names, 1):
        if i <= len(ref_fields):
            f = ref_fields[i - 1]
            node(f["node_id"], f["input"], "field " + f["key"])["inputs"][f["input"]] = name
        else:
            for k in ("node_id", "input", "loader", "loader_input"):
                if k not in rs:
                    raise ExecError("recipe ref_slots needs '%s'" % k)
            tgt = wf.get(str(rs["node_id"]))
            if tgt is None:
                raise ExecError("recipe ref_slots: node %s not in workflow_api.json" % rs["node_id"])
            nid = "studio_ref%d" % i
            wf[nid] = {"class_type": rs["loader"], "inputs": {rs["loader_input"]: name}}
            tgt["inputs"][rs["input"].format(n=i)] = [nid, 0]
    if rs and n < len(ref_fields):
        tgt = wf.get(str(rs["node_id"]))
        for i in range(n + 1, len(ref_fields) + 1):
            tgt["inputs"].pop(rs["input"].format(n=i), None)
    params = compiled.get("params") or {}
    for f in fields:
        t, k = f["type"], f["key"]
        if t == "image_ref":
            continue
        if t == "prompt":
            v = compiled["prompt"]
        elif t == "seed":
            v = seed
        elif k == "filename_prefix":
            v = prefix
        elif k in params:
            v = params[k]
        else:
            continue
        if v is None or (t == "model" and v == "auto"):
            continue
        node(f["node_id"], f["input"], "field " + k)["inputs"][f["input"]] = v
    return wf


def applied_fields(built, rec):
    """Field values actually written into the workflow (APP_PLAN 8-7: item keeps quality and real values)."""
    out = {}
    for f in rec.get("fields") or []:
        if f["type"] in ("image_ref", "prompt"):
            continue
        n = built.get(str(f["node_id"]))
        if n is not None and f["input"] in n.get("inputs", {}):
            out[f["key"]] = n["inputs"][f["input"]]
    return out


# ---------- ComfyUI client ----------
class ComfyClient:
    def __init__(self, base="http://127.0.0.1:8188", timeout=60):
        self.base, self.timeout = base.rstrip("/"), timeout

    def _req(self, path, data=None, headers=None):
        r = urllib.request.Request(self.base + path, data=data, headers=headers or {})
        with urllib.request.urlopen(r, timeout=self.timeout) as f:
            return f.read()

    def upload(self, name, data, subfolder="studio"):
        b = uuid.uuid4().hex
        body = b""
        for k, v in (("subfolder", subfolder), ("overwrite", "true"), ("type", "input")):
            body += ('--%s\r\nContent-Disposition: form-data; name="%s"\r\n\r\n%s\r\n' % (b, k, v)).encode()
        body += ('--%s\r\nContent-Disposition: form-data; name="image"; filename="%s"\r\n'
                 'Content-Type: image/png\r\n\r\n' % (b, name)).encode() + data + b"\r\n"
        body += ("--%s--\r\n" % b).encode()
        res = json.loads(self._req("/upload/image", body,
                                   {"Content-Type": "multipart/form-data; boundary=%s" % b}))
        return (res["subfolder"] + "/" if res.get("subfolder") else "") + res["name"]

    def queue(self, wf, client_id):
        body = json.dumps({"prompt": wf, "client_id": client_id}).encode("utf-8")
        try:
            res = json.loads(self._req("/prompt", body, {"Content-Type": "application/json"}))
        except urllib.error.HTTPError as e:
            raise ExecError("ComfyUI rejected the workflow: %s" % e.read().decode("utf-8", "replace")[:3000])
        return res["prompt_id"]

    def wait(self, prompt_id, timeout=1800, poll=2.0):
        t0 = time.time()
        while True:
            h = json.loads(self._req("/history/%s" % prompt_id))
            if prompt_id in h:
                ent = h[prompt_id]
                st = ent.get("status") or {}
                if st.get("status_str") == "error":
                    raise ExecError("ComfyUI execution error: %s" % json.dumps(st.get("messages"))[:3000])
                if st.get("completed", True):
                    return ent
            if time.time() - t0 > timeout:
                raise ExecError("timeout after %d s (prompt %s)" % (timeout, prompt_id))
            time.sleep(poll)

    def view(self, info):
        q = urllib.parse.urlencode({"filename": info["filename"], "subfolder": info.get("subfolder", ""),
                                    "type": info.get("type", "output")})
        return self._req("/view?" + q)


# ---------- items ----------
class Items:
    COLS = ("status", "error", "file", "seconds", "prompt_id", "selected", "note", "compiled", "seed")

    def __init__(self, data_dir):
        self.data_dir = Path(data_dir)
        self.db = sqlite3.connect(str(self.data_dir / "studio.db"))
        self.db.row_factory = sqlite3.Row
        self.db.executescript(ITEM_SCHEMA)

    def close(self):
        self.db.close()

    def add(self, project, shot, kind, recipe, compiled, seed):
        with self.db:
            cur = self.db.execute(
                "INSERT INTO item(project, shot, kind, recipe, compiled, seed, status, created) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (project, shot, kind, recipe, json.dumps(compiled, ensure_ascii=False), seed, "queued", _now()))
        return cur.lastrowid

    def update(self, item_id, **kw):
        bad = set(kw) - set(self.COLS)
        if bad:
            raise ExecError("unknown item fields: %s" % sorted(bad))
        if "compiled" in kw:
            kw["compiled"] = json.dumps(kw["compiled"], ensure_ascii=False)
        with self.db:
            self.db.execute("UPDATE item SET %s WHERE id=?" % ", ".join("%s=?" % k for k in kw),
                            list(kw.values()) + [item_id])

    def _row(self, r):
        d = dict(r)
        d["compiled"] = json.loads(d["compiled"])
        d["selected"] = bool(d["selected"])
        return d

    def get(self, item_id):
        r = self.db.execute("SELECT * FROM item WHERE id=?", (item_id,)).fetchone()
        if not r:
            raise ExecError("item not found: %s" % item_id)
        return self._row(r)

    def list_items(self, project=None, shot=None):
        q, a = "SELECT * FROM item WHERE 1=1", []
        if project:
            q, a = q + " AND project=?", a + [project]
        if shot:
            q, a = q + " AND shot=?", a + [shot]
        return [self._row(r) for r in self.db.execute(q + " ORDER BY id", a)]


# ---------- run ----------
def run_take(reg, project, shot, take=None, client=None, kind="keyframe", dry_run=False, out_dir=None,
             timeout=1800):
    compiled = compile_shot(reg.load_project(project), shot, reg, take)
    if not compiled.get("recipe"):
        raise ExecError("take has no recipe")
    rec, wf = load(compiled["recipe"])
    seed = compiled["params"].get("seed")
    if seed is None:
        seed = random.randrange(1, 2 ** 48)
        compiled["params"]["seed"] = seed
    prefix = "studio/%s/%s" % (project, shot)
    if dry_run:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)

        def save(name, data):
            (out / name).write_bytes(data)
            return "studio/" + name
        names = prepare_images(compiled, rec, save)
        built = build_workflow(compiled, rec, wf, names, seed, prefix)
        compiled["fields"] = applied_fields(built, rec)
        (out / "workflow_api.json").write_text(json.dumps(built, ensure_ascii=False, indent=2), encoding="utf-8")
        (out / "compiled.json").write_text(json.dumps(compiled, ensure_ascii=False, indent=2), encoding="utf-8")
        return {"dry_run": str(out), "images": names, "seed": seed, "recipe": compiled["recipe"],
                "refs_source": compiled["refs_source"], "prompt_source": compiled["prompt_source"],
                "quality": compiled.get("quality"), "fields": compiled["fields"]}
    if client is None:
        raise ExecError("no ComfyUI client")
    items = Items(reg.data_dir)
    try:
        iid = items.add(project, shot, kind, compiled["recipe"], compiled, seed)
        t0 = time.time()
        try:
            names = prepare_images(compiled, rec, client.upload)
            built = build_workflow(compiled, rec, wf, names, seed, prefix)
            compiled["fields"] = applied_fields(built, rec)
            items.update(iid, status="running", compiled=compiled)
            pid = client.queue(built, uuid.uuid4().hex)
            items.update(iid, prompt_id=pid)
            ent = client.wait(pid, timeout=timeout)
            outs = []
            for o in rec.get("outputs") or []:
                outs += (ent.get("outputs", {}).get(str(o["node_id"]), {}).get("images") or [])
            if not outs:
                raise ExecError("no output image from recipe outputs %s" % [o["node_id"] for o in rec.get("outputs") or []])
            dst = reg.data_dir / "items" / project / shot / ("%d.png" % iid)
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(client.view(outs[0]))
            items.update(iid, status="done", file=dst.relative_to(reg.data_dir).as_posix(),
                         seconds=round(time.time() - t0, 2))
        except Exception as e:
            items.update(iid, status="failed", error=("%s: %s" % (type(e).__name__, e))[:4000],
                         seconds=round(time.time() - t0, 2))
            raise
        return items.get(iid)
    finally:
        items.close()