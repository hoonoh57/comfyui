"""Promote a done item (generated result) to a new asset (APP_PLAN 5, 6: POST /api/items/{id}/promote).
The item image is copied into the registry as v1 of a new asset; the item itself is not changed.
Existing names are refused (adding a version would replace views, decided later). No generation."""
from pathlib import Path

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