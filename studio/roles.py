"""Role sentences for multi-reference image models (APP_PLAN 8-5, M2 results).
Built only from compiled refs, sheet positions and asset canon. No model names here."""

_POS = {1: ["WHOLE"], 2: ["LEFT", "RIGHT"], 3: ["LEFT", "MIDDLE", "RIGHT"]}


def positions(n):
    return list(_POS.get(n) or ["PANEL %d FROM THE LEFT" % (i + 1) for i in range(n)])


def sheet_order(rest):
    """Inside a sheet the place goes last (rightmost); the M2 success prompt took the room from RIGHT."""
    return ([e for e in rest if e.get("kind") != "place"]
            + [e for e in rest if e.get("kind") == "place"])


def _s(text):
    text = " ".join(str(text).split())
    return text if text.endswith((".", "!", "?")) else text + "."


def _join(items, word="and"):
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " %s " % word + items[-1]


def build(slots, m):
    """slots: compiled slot entries; a sheet slot carries 'sheet_entries' with 'pos'. m: merged shot values."""
    located, sheets = [], []
    for i, s in enumerate(slots, 1):
        if s.get("sheet_entries"):
            sheets.append((i, s["sheet_entries"]))
            for e in s["sheet_entries"]:
                located.append((e, "the %s part of image %d" % (e["pos"], i)))
        else:
            located.append((s, "image %d" % i))
    chars = [(e, w) for e, w in located if e.get("kind") == "char"]
    out = []
    # rule 1: one photograph, who is in it, no collage
    if len(chars) == 1:
        out.append("A single photograph showing exactly one person: %s from %s."
                   % (chars[0][0]["name"], chars[0][1]))
    elif chars:
        out.append("A single photograph showing exactly %d people: %s." % (
            len(chars), _join(["%s from %s" % (e["name"], w) for e, w in chars])))
    else:
        out.append("A single photograph with no people.")
    out.append("Not a collage, no split panels, no borders.")
    for e, w in chars:
        if e.get("raw"):
            out.append("Keep the exact facial identity of %s from %s: %s" % (e["name"], w, _s(e["raw"])))
        else:
            out.append("Keep the exact facial identity of %s from %s." % (e["name"], w))
    for e, w in located:
        if e.get("kind") == "start":
            out.append("Continue from %s, %s; keep its framing, lighting and the positions of "
                       "people and objects." % (w, e["label"]))
    # rule 2: the sheet is only a reference
    for i, ents in sheets:
        who = "any other person" if any(e.get("kind") == "char" for e in ents) else "any person"
        out.append("Image %d is a reference sheet with %d parts; do not reproduce its layout and "
                   "do not draw %s from image %d." % (i, len(ents), who, i))
    # rule 3: name what to take from each part
    for e, w in located:
        k, raw = e.get("kind"), e.get("raw")
        desc = ": " + _s(raw) if raw else "."
        loose = w.startswith("image ")
        if k == "outfit":
            out.append("From %s take only the outfit for %s%s" % (w, e.get("owner") or "the person", desc))
        elif k == "prop":
            out.append("From %s take only the %s%s" % (w, e["name"].replace("_", " "), desc))
        elif k == "style":
            out.append("Match the visual style of %s%s Do not copy its content." % (w, desc))
        else:
            continue
        if loose:
            out.append("Do not draw any person from %s." % w)
    # rule 4: background from one place only
    places = [(e, w) for e, w in located if e.get("kind") == "place"]
    if places:
        pe, pw = places[0]
        desc = ": " + _s(pe["raw"]) if pe.get("raw") else "."
        out.append("The background must be copied from %s%s Keep the same room layout, depth, "
                   "lighting, equipment and colors." % (pw, desc))
        out.append("Take only the room from %s, not any person in it." % pw)
        others = [w for e, w in located if e is not pe and e.get("kind") != "start"]
        if others:
            out.append("Do not use the background of %s." % _join(others, "or"))
    if m.get("action"):
        out.append(_s(m["action"]))
    if m.get("camera"):
        out.append("Camera: %s" % _s(m["camera"]))
    # rule 5: repeat the head count at the end
    if len(chars) == 1:
        out.append("Only one person in the entire image.")
    elif chars:
        out.append("Only these %d people in the entire image." % len(chars))
    return " ".join(out)