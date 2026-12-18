"""Promote a done item (generated result) to a new asset (APP_PLAN 5, 6: POST /api/items/{id}/promote).
The item image is copied into the registry as v1 of a new asset; the item itself is not changed.
Existing names are refused (adding a version would replace views, decided later). No generation."""
import shutil
import tempfile
from pathlib import Path

from PIL import Image

from .executor import ExecError, Items
from .registry import ROLES, AssetError, parse_id


def _ref_ids(compiled):
    out = []
    for r in (compiled or {}).get("refs") or []:
        if r.get("sheet"):
            out.append([s.get("asset_id") for s in r["sheet"]])
        else:
            out.append(r.get("asset_id"))
    return out


def promote(reg, item_id, asset_id, role="full", canon=None, tags=None):
    kind, name, ver = parse_id(asset_id)
    if ver:
        raise AssetError("promote takes an id without version: %s" % asset_id)
    if role not in ROLES:
        raise AssetError("bad view role %r (allowed: %s)" % (role, ", ".join(ROLES)))
    items = Items(reg.data_dir)
    try:
        it = items.get(item_id)
    finally:
        items.close()
    if it["status"] != "done":
        raise ExecError("item %d is %s, only done items can be promoted" % (item_id, it["status"]))
    if not it.get("file"):
        raise ExecError("item %d has no file" % item_id)
    src = Path(reg.data_dir) / it["file"]
    if not src.is_file():
        raise ExecError("item %d file not found: %s" % (item_id, src))
    warnings = []
    if not it["selected"]:
        warnings.append("item %d is not selected" % item_id)
    if not canon:
        warnings.append("no canon given; prompts will have no text for %s" % asset_id)
    c = it["compiled"] or {}
    source = {"item": it["id"], "project": it["project"], "shot": it["shot"], "kind": it["kind"],
              "recipe": it["recipe"], "seed": it["seed"], "file": it["file"], "prompt_id": it["prompt_id"],
              "refs_source": c.get("refs_source"), "prompt_source": c.get("prompt_source"),
              "refs": _ref_ids(c)}
    tag_list = list(tags or [])
    if "promoted" not in tag_list:
        tag_list.append("promoted")
    rec = reg.create(asset_id, [(role, str(src))], canon or "", source=source, tags=tag_list)
    return {"asset": rec, "warnings": warnings}


def promote_ex(reg, item_id, asset_id, role="full", canon=None, tags=None, crop=None, new_version=False):
    """Promote with options (W0 extra, screen choice A): crop = [x0, y0, x1, y1] fractions of the item image
    (0..1), new_version = add a version to an existing asset (canon None keeps the previous canon).
    Without options this is exactly promote()."""
    if crop is None and not new_version:
        return promote(reg, item_id, asset_id, role, canon, tags)
    kind, name, ver = parse_id(asset_id)
    if ver:
        raise AssetError("promote takes an id without version: %s" % asset_id)
    if role not in ROLES:
        raise AssetError("bad view role %r (allowed: %s)" % (role, ", ".join(ROLES)))
    items = Items(reg.data_dir)
    try:
        it = items.get(item_id)
    finally:
        items.close()
    if it["status"] != "done":
        raise ExecError("item %d is %s, only done items can be promoted" % (item_id, it["status"]))
    if not it.get("file"):
        raise ExecError("item %d has no file" % item_id)
    src = Path(reg.data_dir) / it["file"]
    if not src.is_file():
        raise ExecError("item %d file not found: %s" % (item_id, src))
    exists = bool(reg._versions(kind, name))
    warnings = []
    if not it["selected"]:
        warnings.append("item %d is not selected" % item_id)
    if not canon and not exists:
        warnings.append("no canon given; prompts will have no text for %s" % asset_id)
    c = it["compiled"] or {}
    source = {"item": it["id"], "project": it["project"], "shot": it["shot"], "kind": it["kind"],
              "recipe": it["recipe"], "seed": it["seed"], "file": it["file"], "prompt_id": it["prompt_id"],
              "refs_source": c.get("refs_source"), "prompt_source": c.get("prompt_source"),
              "refs": _ref_ids(c)}
    tmpdir, path = None, src
    if crop is not None:
        if not (isinstance(crop, (list, tuple)) and len(crop) == 4
                and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in crop)):
            raise AssetError("crop must be [x0, y0, x1, y1] fractions of the image")
        x0, y0, x1, y1 = [float(v) for v in crop]
        if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
            raise AssetError("crop out of range or empty: %s" % [x0, y0, x1, y1])
        with Image.open(src) as im:
            w, h = im.size
            box = (round(x0 * w), round(y0 * h), round(x1 * w), round(y1 * h))
            if box[2] - box[0] < 32 or box[3] - box[1] < 32:
                raise AssetError("crop too small (min 32 px): %dx%d" % (box[2] - box[0], box[3] - box[1]))
            part = im.convert("RGB").crop(box)
        source["crop"] = [x0, y0, x1, y1]
        source["crop_px"] = list(box)
        tmpdir = tempfile.mkdtemp(prefix="studio_crop_")
        path = Path(tmpdir) / "crop.png"
        part.save(path)
    try:
        if exists and new_version:
            rec = reg.add_version(asset_id, views=[(role, str(path))], canon=canon or None, source=source,
                                  tags=None if tags is None else list(tags))
        elif exists:
            raise AssetError("already exists: %s (add a new version instead)" % asset_id)
        else:
            tag_list = list(tags or [])
            if "promoted" not in tag_list:
                tag_list.append("promoted")
            rec = reg.create(asset_id, [(role, str(path))], canon or "", source=source, tags=tag_list)
    finally:
        if tmpdir:
            shutil.rmtree(tmpdir, ignore_errors=True)
    return {"asset": rec, "warnings": warnings}
