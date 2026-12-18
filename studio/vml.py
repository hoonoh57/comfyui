"""VML (JSON form): inheritance (VML_SPEC.md 4) and compiler (VML_SPEC.md 5). No generation.
M3: a recipe with "prompt_style": "roles_v1" gets role sentences (studio/roles.py, APP_PLAN 8-5).
M3 experiment mode (APP_PLAN 8-6): take.refs (manual images, up to recipe max_refs_limit),
take.prompt / prompt_file / prompt_append. The auto prompt is always kept as auto_prompt."""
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
TAKE_NOT_PARAMS = ("recipe", "refs", "prompt", "prompt_file", "prompt_append", "quality")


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


def _take_refs(nodes, take):
    """take.refs is replaced, not merged: the lowest level that sets it wins (null cuts)."""
    val = None
    for node in nodes:
        tk = _props(node).get("take")
        if isinstance(tk, dict) and "refs" in tk:
            val = tk["refs"]
    if take and "refs" in take:
        val = take["refs"]
    if isinstance(val, dict) and set(val) == {"="}:
        val = val["="]
    return val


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


def _sheet_slot(ents):
    return {"asset_id": None, "view": "sheet", "file": None, "canon": None, "kind": "sheet",
            "sheet_entries": ents,
            "sheet": [{k: e[k] for k in ("asset_id", "view", "file", "pos")} for e in ents],
            "label": "a reference sheet of: " + "; ".join(e["label"] for e in ents)}


def _tags_prompt(slots, flat, m):
    lines = ["Image %d is %s." % (i, e["label"]) for i, e in enumerate(slots, 1)]
    lines += [e["canon"].rstrip(".") + "." for e in flat if e.get("canon")]
    if m.get("action"):
        lines.append(str(m["action"]).strip().rstrip(".") + ".")
    if m.get("camera"):
        lines.append("Camera: %s." % str(m["camera"]).strip().rstrip("."))
    return " ".join(lines)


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

    def make_entry(rec, kind, view=None, owner=None):
        if view:
            v = next((x for x in rec["views"] if x["role"] == view), None)
            if v is None:
                return None
        else:
            v = next((x for r in VIEW_PREF.get(kind, ()) for x in rec["views"] if x["role"] == r),
                     rec["views"][0])
        name = rec["name"]
        if kind == "char":
            label, prefix = "%s (%s)" % (name, v["role"]), name
        elif kind == "outfit":
            label = "%s's outfit" % (owner or name)
            prefix = label
        elif kind == "place":
            label, prefix = "the location", "Location"
        elif kind == "prop":
            label, prefix = "the %s (prop)" % name, name
        elif kind == "style":
            label, prefix = "the visual style reference", "Style"
        else:
            label, prefix = "the starting frame", None
        canon = "%s: %s" % (prefix, rec["canon"]) if rec["canon"] and prefix else None
        return {"asset_id": rec["id"], "view": v["role"], "file": v["path"], "label": label,
                "canon": canon, "kind": kind, "name": name, "owner": owner, "raw": rec["canon"]}

    def add(rec, kind, owner=None):
        entries.append(make_entry(rec, kind, owner=owner))

    def shot_entry(sm, where):
        if sm.group(1) == shot_id:
            errors.append("%s: a shot cannot start from itself" % where)
            return None
        if sm.group(1) not in {sh.get("id") for _, sh in _shots(doc)}:
            errors.append("%s: shot %s not found in document" % (where, sm.group(1)))
            return None
        warn("%s is a generated frame; file is filled at run time (M3/M4)" % sm.group(0))
        return {"asset_id": sm.group(0), "view": sm.group(2), "file": None,
                "label": "the starting frame (%s frame of shot %s)" % (sm.group(2), sm.group(1)),
                "canon": None, "kind": "start", "name": None, "owner": None, "raw": ""}

    # 1. start (previous shot frame or any asset)
    start = m.get("start")
    if start:
        sm = SHOT_REF.match(start) if isinstance(start, str) else None
        if sm:
            e = shot_entry(sm, "start")
            if e:
                entries.append(e)
        else:
            rec = res(start, "start")
            if rec:
                add(rec, "start")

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
        add(r, "char")
    for r in char_recs:
        if r["name"] in outfit:
            rec = res(outfit[r["name"]], "outfit.%s" % r["name"], "outfit")
            if rec:
                add(rec, "outfit", owner=r["name"])

    # 4. place, 5. props, 6. style
    if m.get("place"):
        rec = res(m["place"], "place", "place")
        if rec:
            add(rec, "place")
    for aid in as_list("props"):
        rec = res(aid, "props", "prop")
        if rec:
            add(rec, "prop")
    if m.get("style"):
        rec = res(m["style"], "style", "style")
        if rec:
            add(rec, "style")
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

    # experiment mode: manual refs (APP_PLAN 8-6)
    def manual_one(spec, where):
        view = None
        if isinstance(spec, dict) and "asset" in spec:
            aid, view = spec.get("asset"), spec.get("view")
        elif isinstance(spec, str):
            aid = spec
        else:
            errors.append("%s: expected an asset id, {\"asset\": id, \"view\": role} or "
                          "{\"sheet\": [...]}, got %r" % (where, spec))
            return None
        sm = SHOT_REF.match(aid) if isinstance(aid, str) else None
        if sm:
            return shot_entry(sm, where)
        rec = res(aid, where)
        if not rec:
            return None
        if rec["kind"] in ("motion", "voice"):
            errors.append("%s: %s is not an image reference (use the %s key)"
                          % (where, rec["id"], rec["kind"]))
            return None
        owner = None
        if rec["kind"] == "outfit":
            for n, oid in outfit.items():
                try:
                    if parse_id(oid)[:2] == ("outfit", rec["name"]):
                        owner = n
                        break
                except AssetError:
                    pass
        e = make_entry(rec, rec["kind"], view, owner)
        if e is None:
            errors.append("%s: %s has no view '%s' (has: %s)" % (
                where, rec["id"], view, ", ".join(v["role"] for v in rec["views"])))
        return e

    refs_raw = _take_refs((proj, scene, shot), take)
    manual = None
    if refs_raw is not None:
        if not isinstance(refs_raw, list) or not refs_raw:
            errors.append("take.refs must be a non-empty list")
        else:
            manual = []
            for i, spec in enumerate(refs_raw, 1):
                where = "take.refs[%d]" % i
                if isinstance(spec, dict) and "sheet" in spec:
                    parts = spec["sheet"]
                    if not isinstance(parts, list) or not parts:
                        errors.append("%s: sheet must be a non-empty list" % where)
                        continue
                    ents = []
                    for j, p in enumerate(parts, 1):
                        if isinstance(p, dict) and "sheet" in p:
                            errors.append("%s.sheet[%d]: a sheet cannot contain a sheet" % (where, j))
                            continue
                        e = manual_one(p, "%s.sheet[%d]" % (where, j))
                        if e:
                            ents.append(e)
                    if len(ents) == len(parts):
                        for e, pos in zip(ents, roles.positions(len(ents))):
                            e["pos"] = pos
                        manual.append(_sheet_slot(ents))
                else:
                    e = manual_one(spec, where)
                    if e:
                        manual.append(e)
            limit = (info or {}).get("max_refs_limit") or (info or {}).get("max_refs")
            if limit is None:
                warn("no max_refs_limit (recipe not registered); manual refs are not limited")
            elif len(refs_raw) > limit:
                errors.append("take.refs has %d images, over max_refs_limit %d of recipe '%s'"
                              % (len(refs_raw), limit, recipe))

    # experiment mode: manual prompt
    manual_text, prompt_file = None, t.get("prompt_file")
    if t.get("prompt") is not None and prompt_file:
        errors.append("take: use only one of prompt and prompt_file")
    elif t.get("prompt") is not None:
        if isinstance(t["prompt"], str) and t["prompt"].strip():
            manual_text = t["prompt"].strip()
        else:
            errors.append("take.prompt must be a non-empty string")
    elif prompt_file:
        try:
            manual_text = Path(str(prompt_file)).read_text(encoding="utf-8-sig").strip()
        except OSError as e:
            errors.append("take.prompt_file: %s" % e)
        else:
            if not manual_text:
                errors.append("take.prompt_file is empty: %s" % prompt_file)
    append = t.get("prompt_append")
    if append is not None and not (isinstance(append, str) and append.strip()):
        errors.append("take.prompt_append must be a non-empty string")
    # quality presets (APP_PLAN 4 rev 7): recipe presets give the base, take values win
    quality, preset = t.get("quality"), {}
    if quality is not None:
        presets = (info or {}).get("presets")
        if not isinstance(presets, dict) or not presets:
            errors.append("take.quality %r: recipe '%s' has no presets" % (quality, recipe))
        elif not isinstance(quality, str) or quality not in presets:
            errors.append("take.quality must be one of %s, got %r" % (sorted(presets), quality))
        else:
            preset = dict(presets[quality])
    if errors:
        raise VmlError(errors, warnings)

    if manual is not None:
        slots, refs_source = manual, "manual"
    else:
        refs_source = "auto"
        slots = entries
        if max_refs and len(entries) > max_refs:
            keep, rest = entries[:max_refs - 1], roles.sheet_order(entries[max_refs - 1:])
            for e, pos in zip(rest, roles.positions(len(rest))):
                e["pos"] = pos
            slots = keep + [_sheet_slot(rest)]
            warn("%d refs exceed max_refs %d; refs %d-%d go into one sheet image in slot %d "
                 "(composited at run time)" % (len(entries), max_refs, max_refs, len(entries), max_refs))
    flat = [x for s in slots for x in (s.get("sheet_entries") or [s])]
    refs = []
    for i, e in enumerate(slots, 1):
        r = {"slot": i, "asset_id": e["asset_id"], "view": e["view"], "file": e["file"]}
        if "sheet" in e:
            r["sheet"] = e["sheet"]
        refs.append(r)

    auto_prompt = roles.build(slots, m) if style == "roles_v1" else _tags_prompt(slots, flat, m)
    if manual_text is not None:
        prompt, prompt_source = manual_text, "manual"
    else:
        prompt, prompt_source = auto_prompt, "auto"
    if append:
        prompt = prompt.rstrip() + " " + append.strip()
        prompt_source = "manual+append" if manual_text is not None else "append"
    params = dict(preset)
    params.update({k: v for k, v in t.items() if k not in TAKE_NOT_PARAMS})
    for k in ("aspect", "fps", "seconds", "negative"):
        if k in m:
            params[k] = m[k]
    if max_refs:
        params["max_refs"] = max_refs
    out = {"project": project_id, "shot": shot_id, "recipe": recipe, "refs": refs,
           "refs_source": refs_source, "prompt": prompt, "prompt_source": prompt_source,
           "prompt_style": style, "auto_prompt": auto_prompt, "params": params,
           "warnings": warnings}
    if quality is not None:
        out["quality"] = quality
        out["preset"] = preset
    if prompt_file and manual_text is not None:
        out["prompt_file"] = str(prompt_file)
    if aux:
        out["aux"] = aux
    return out