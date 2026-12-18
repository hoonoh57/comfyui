"""VML (JSON form): inheritance (VML_SPEC.md 4) and compiler (VML_SPEC.md 5). No generation.
M3: a recipe with "prompt_style": "roles_v1" gets role sentences (studio/roles.py, APP_PLAN 8-5)."""
import copy
import json
import re
from pathlib import Path

from . import roles
from .recipes import load_recipe
from .registry import ANY_ID_RE, AssetError, parse_id

STRUCT = ("id", "use", "scenes", "shots")
KNOWN = {"cast", "chars", "outfit", "place", "props", "style", "start", "action", "camera",
         "seconds", "aspect", "fps", "negative", "motion", "voice", "take", "note"}
SHOT_REF = re.compile(r"^@shot:([A-Za-z0-9_\-]+)\.(first|last)$")
VIEW_PREF = {"start": ("full", "front"), "char": ("face", "front", "full"),
             "outfit": ("full", "front", "detail"), "place": ("full", "front"),
             "prop": ("detail", "front", "full"), "style": ("full", "front", "detail")}
PROMPT_STYLES = ("tags", "roles_v1")


class VmlError(Exception):
    def __init__(self, errors, warnings=()):
        self.errors, self.warnings = list(errors), list(warnings)
        super().__init__("; ".join(self.errors))


def load_document(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def merge(base, over):
    """Scalars: lower wins. Dicts: by key. Lists: union. {"=": [...]}: replace. null: cut."""
    out = copy.deepcopy(base)
    for k, v in over.items():
        if v is None:
            out.pop(k, None)
        elif isinstance(v, dict) and set(v) == {"="}:
            if not isinstance(v["="], list):
                raise VmlError(["'%s': {\"=\": ...} must wrap a list" % k])
            out[k] = copy.deepcopy(v["="])
        elif isinstance(v, dict):
            out[k] = merge(out[k] if isinstance(out.get(k), dict) else {}, v)
        elif isinstance(v, list) and isinstance(out.get(k), list):
            out[k] = out[k] + [copy.deepcopy(x) for x in v if x not in out[k]]
        else:
            out[k] = copy.deepcopy(v)
    return out


def check_document(doc):
    if not isinstance(doc, dict) or not isinstance(doc.get("project"), dict):
        return ["document needs a 'project' object"]
    errs = [] if doc["project"].get("id") else ["project.id is missing"]
    scenes = doc.get("scenes", [])
    if not isinstance(scenes, list):
        return errs + ["'scenes' must be a list"]
    seen = set()
    for i, sc in enumerate(scenes):
        if not isinstance(sc, dict) or not sc.get("id"):
            errs.append("scene #%d needs an id" % (i + 1))
            continue
        for j, sh in enumerate(sc.get("shots") or []):
            if not isinstance(sh, dict) or not sh.get("id"):
                errs.append("scene %s shot #%d needs an id" % (sc["id"], j + 1))
            elif sh["id"] in seen:
                errs.append("duplicate shot id: %s" % sh["id"])
            else:
                seen.add(sh["id"])
    return errs


def _shots(doc):
    for sc in doc.get("scenes") or []:
        for sh in sc.get("shots") or []:
            yield sc, sh


def find_shot(doc, shot_id):
    for sc, sh in _shots(doc):
        if sh.get("id") == shot_id:
            return doc["project"], sc, sh
    raise VmlError(["shot not found: %s" % shot_id])


def _props(node):
    use = node.get("use") or {}
    if not isinstance(use, dict):
        raise VmlError(["'use' must be an object"])
    p = dict(use)
    p.update({k: v for k, v in node.items() if k not in STRUCT})
    return p


def referenced_ids(doc):
    found = []

    def walk(x):
        if isinstance(x, dict):
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
        elif isinstance(x, str) and ANY_ID_RE.match(x) and x not in found:
            found.append(x)
    walk(doc)
    return found


def lock_document(doc, registry):
    errs = check_document(doc)
    if errs:
        raise VmlError(errs)
    ids = referenced_ids(doc)
    for aid in ids:
        try:
            registry.get(aid)
        except AssetError as e:
            errs.append(str(e))
    if errs:
        raise VmlError(errs)
    return [registry.lock(doc["project"]["id"], aid) for aid in ids]


def compile_shot(doc, shot_id, registry, take=None, max_refs=None, recipe_lookup=load_recipe):
    errs = check_document(doc)
    if errs:
        raise VmlError(errs)
    proj, scene, shot = find_shot(doc, shot_id)
    project_id = proj["id"]
    errors, warnings, entries = [], [], []

    def warn(msg):
        if msg not in warnings:
            warnings.append(msg)

    m = {}
    for node in (proj, scene, shot):
        m = merge(m, _props(node))
    if take:
        m = merge(m, {"take": take})
    for k in sorted(set(m) - KNOWN):
        warn("unknown key '%s' ignored" % k)
    t = m.get("take") or {}

    def res(aid, where, kind=None):
        try:
            k = parse_id(aid)[0]
            if kind and k != kind:
                raise AssetError("expected a %s asset, got %s" % (kind, aid))
            rec, note = registry.resolve(aid, project_id)
        except AssetError as e:
            errors.append("%s: %s" % (where, e))
            return None
        if note:
            warn(note)
        return rec

    def as_list(key):
        v = m.get(key)
        if v is None:
            return []
        if isinstance(v, str):
            return [v]
        if isinstance(v, list):
            return v
        errors.append("%s: must be a list" % key)
        return []

    def add(rec, kind, label, canon_prefix, owner=None):
        view = next((v for r in VIEW_PREF.get(kind, ()) for v in rec["views"] if v["role"] == r),
                    rec["views"][0])
        canon = "%s: %s" % (canon_prefix, rec["canon"]) if rec["canon"] and canon_prefix else None
        entries.append({"asset_id": rec["id"], "view": view["role"], "file": view["path"],
                        "label": label.format(role=view["role"]), "canon": canon,
                        "kind": kind, "name": rec["name"], "owner": owner, "raw": rec["canon"]})

    # 1. start (previous shot frame or any asset)
    start = m.get("start")
    if start:
        sm = SHOT_REF.match(start) if isinstance(start, str) else None
        if sm:
            if sm.group(1) == shot_id:
                errors.append("start: a shot cannot start from itself")
            elif sm.group(1) not in {sh.get("id") for _, sh in _shots(doc)}:
                errors.append("start: shot %s not found in document" % sm.group(1))
            else:
                entries.append({"asset_id": start, "view": sm.group(2), "file": None,
                                "label": "the starting frame (%s frame of shot %s)"
                                % (sm.group(2), sm.group(1)), "canon": None,
                                "kind": "start", "name": None, "owner": None, "raw": ""})
                warn("start %s is a generated frame; file is filled at run time (M3/M4)" % start)
        else:
            rec = res(start, "start")
            if rec:
                add(rec, "start", "the starting frame", None)

    # 2. char faces, 3. outfits
    cast = {}
    for aid in as_list("cast"):
        try:
            k, n, _ = parse_id(aid)
            if k != "char":
                raise AssetError("expected a char asset, got %s" % aid)
            cast[n] = aid
        except AssetError as e:
            errors.append("cast: %s" % e)
    chars = m.get("chars")
    if chars is None:
        chars = list(cast)
        if chars:
            warn("chars not set; using the whole cast %s" % chars)
    elif isinstance(chars, str):
        chars = [chars]
    elif not isinstance(chars, list):
        errors.append("chars: must be a list")
        chars = []
    char_recs = []
    for c in chars:
        aid = c if isinstance(c, str) and c.startswith("@") else cast.get(c)
        if aid is None:
            errors.append("chars: '%s' is not in cast %s" % (c, sorted(cast)))
            continue
        rec = res(aid, "chars", "char")
        if rec:
            char_recs.append(rec)
    outfit = m.get("outfit") or {}
    if not isinstance(outfit, dict):
        errors.append("outfit: must be an object")
        outfit = {}
    names = set(cast) | {r["name"] for r in char_recs}
    for key in outfit:
        if key not in names:
            errors.append("outfit: '%s' is not in cast" % key)
    for r in char_recs:
        add(r, "char", r["name"] + " ({role})", r["name"])
    for r in char_recs:
        if r["name"] in outfit:
            rec = res(outfit[r["name"]], "outfit.%s" % r["name"], "outfit")
            if rec:
                add(rec, "outfit", r["name"] + "'s outfit", r["name"] + "'s outfit", owner=r["name"])

    # 4. place, 5. props, 6. style
    if m.get("place"):
        rec = res(m["place"], "place", "place")
        if rec:
            add(rec, "place", "the location", "Location")
    for aid in as_list("props"):
        rec = res(aid, "props", "prop")
        if rec:
            add(rec, "prop", "the %s (prop)" % rec["name"], rec["name"])
    if m.get("style"):
        rec = res(m["style"], "style", "style")
        if rec:
            add(rec, "style", "the visual style reference", "Style")
    aux = []
    for key in ("motion", "voice"):
        for aid in as_list(key):
            rec = res(aid, key, key)
            if rec:
                aux.append({"key": key, "asset_id": rec["id"],
                            "files": [v["path"] for v in rec["views"]]})

    # recipe / max_refs / prompt_style
    recipe = t.get("recipe")
    info = None
    if not recipe:
        warn("take has no recipe")
    else:
        try:
            info = recipe_lookup(recipe)
        except ValueError as e:
            errors.append("take.recipe: %s" % e)
        else:
            if info is None:
                warn("recipe '%s' is not registered yet; max_refs unknown, no limit applied" % recipe
                     if max_refs is None else "recipe '%s' is not registered yet" % recipe)
            elif max_refs is None:
                max_refs = info.get("max_refs")
    style = (info or {}).get("prompt_style") or "tags"
    if style not in PROMPT_STYLES:
        warn("unknown prompt_style '%s'; using tags" % style)
        style = "tags"
    if max_refs is not None and (not isinstance(max_refs, int) or max_refs < 1):
        errors.append("max_refs must be a positive integer, got %r" % (max_refs,))
    if errors:
        raise VmlError(errors, warnings)

    slots = entries
    if max_refs and len(entries) > max_refs:
        keep, rest = entries[:max_refs - 1], roles.sheet_order(entries[max_refs - 1:])
        for e, pos in zip(rest, roles.positions(len(rest))):
            e["pos"] = pos
        slots = keep + [{"asset_id": None, "view": "sheet", "file": None, "canon": None,
                         "kind": "sheet", "sheet_entries": rest,
                         "sheet": [{k: e[k] for k in ("asset_id", "view", "file", "pos")} for e in rest],
                         "label": "a reference sheet of: " + "; ".join(e["label"] for e in rest)}]
        warn("%d refs exceed max_refs %d; refs %d-%d go into one sheet image in slot %d "
             "(composited at run time)" % (len(entries), max_refs, max_refs, len(entries), max_refs))
    refs = []
    for i, e in enumerate(slots, 1):
        r = {"slot": i, "asset_id": e["asset_id"], "view": e["view"], "file": e["file"]}
        if "sheet" in e:
            r["sheet"] = e["sheet"]
        refs.append(r)

    if style == "roles_v1":
        prompt = roles.build(slots, m)
    else:
        lines = ["Image %d is %s." % (i, e["label"]) for i, e in enumerate(slots, 1)]
        lines += [e["canon"].rstrip(".") + "." for e in entries if e["canon"]]
        if m.get("action"):
            lines.append(str(m["action"]).strip().rstrip(".") + ".")
        if m.get("camera"):
            lines.append("Camera: %s." % str(m["camera"]).strip().rstrip("."))
        prompt = " ".join(lines)
    params = {k: v for k, v in t.items() if k != "recipe"}
    for k in ("aspect", "fps", "seconds", "negative"):
        if k in m:
            params[k] = m[k]
    if max_refs:
        params["max_refs"] = max_refs
    out = {"project": project_id, "shot": shot_id, "recipe": recipe, "refs": refs,
           "prompt": prompt, "prompt_style": style, "params": params, "warnings": warnings}
    if aux:
        out["aux"] = aux
    return out