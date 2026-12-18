"""M3 self test: role sentences (roles_v1), sheet positions, experiment mode (manual refs and prompt).
No ComfyUI, temp data dir. Uses the real recipe studio/recipes/keyframe/keyframe_qwen21/recipe.json.
Run: python studio\test_m3.py"""
import copy
import shutil
import struct
import sys
import tempfile
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from studio.registry import AssetError, Registry  # noqa: E402
from studio.vml import VmlError, compile_shot  # noqa: E402

N = [0]


def ok(cond, msg):
    if not cond:
        raise AssertionError("FAIL: " + msg)
    N[0] += 1
    print("PASS %02d %s" % (N[0], msg))


def expect_error(fn, needle, msg):
    try:
        fn()
    except VmlError as e:
        return ok(any(needle in x for x in e.errors), "%s -> %s" % (msg, e.errors))
    except AssetError as e:
        return ok(needle in str(e), "%s -> %s" % (msg, e))
    raise AssertionError("FAIL (no error): " + msg)


def png(path, rgb):
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    path.write_bytes(b"\x89PNG\r\n\x1a\n"
                     + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(b"\x00" + bytes(rgb))) + chunk(b"IEND", b""))
    return path


DOC = {
    "vml": 1,
    "project": {"id": "T3", "cast": ["@char:minho"], "take": {"recipe": "keyframe_qwen21"}},
    "scenes": [{
        "id": "S01", "place": "@place:lab_night", "outfit": {"minho": "@outfit:grey_work"},
        "shots": [
            {"id": "S01-01", "chars": ["minho"], "props": ["@prop:test_kit"],
             "action": "He sits alone at a metal desk with the test kit in front of him. Bare hands, no gloves",
             "camera": "medium shot, eye level", "take": {"seed": 1}},
            {"id": "S01-02", "chars": ["minho"], "action": "He stands by the window",
             "camera": "wide static"}]}]}


def run(tmp):
    src = tmp / "src"
    src.mkdir()
    reg = Registry(tmp / "data")
    try:
        reg.create("@char:minho", [("face", png(src / "f.png", (200, 150, 120)))],
                   "an East Asian man in his 30s, warm light skin, short neat black hair")
        reg.create("@outfit:grey_work", [("full", png(src / "o.png", (128, 128, 128)))],
                   "grey work jacket with structured seams, dark zipper trim, white inner collar")
        reg.create("@place:lab_night", [("full", png(src / "p.png", (20, 30, 60)))],
                   "a laboratory room at night with ceiling lights and test benches")
        reg.create("@prop:test_kit", [("detail", png(src / "k.png", (250, 250, 250)))],
                   "a cracked iridescent silicon wafer, a device with a red digital clock")
        r = compile_shot(DOC, "S01-01", reg)
        print(r["prompt"])
        ok(r["prompt_style"] == "roles_v1" and r["params"]["max_refs"] == 2,
           "recipe keyframe_qwen21: prompt_style roles_v1, max_refs 2")
        ok(len(r["refs"]) == 2 and r["refs"][0]["asset_id"] == "@char:minho@v1"
           and r["refs"][0]["view"] == "face", "slot 1 is the face")
        ok([(x["asset_id"], x["pos"]) for x in r["refs"][1]["sheet"]] ==
           [("@outfit:grey_work@v1", "LEFT"), ("@prop:test_kit@v1", "MIDDLE"),
            ("@place:lab_night@v1", "RIGHT")], "slot 2 sheet: outfit LEFT, prop MIDDLE, place RIGHT")
        p = r["prompt"]
        ok(p.startswith("A single photograph showing exactly one person: minho from image 1. "
                        "Not a collage, no split panels, no borders."), "rule 1: one photo, one person")
        ok("Keep the exact facial identity of minho from image 1: an East Asian man" in p,
           "rule 1: face canon")
        ok("Image 2 is a reference sheet with 3 parts; do not reproduce its layout and do not draw "
           "any person from image 2." in p, "rule 2: sheet is reference only")
        ok("From the LEFT part of image 2 take only the outfit for minho: grey work jacket" in p
           and "From the MIDDLE part of image 2 take only the test kit: a cracked" in p,
           "rule 3: named items per part")
        ok("The background must be copied from the RIGHT part of image 2: a laboratory room" in p
           and "Do not use the background of image 1, the LEFT part of image 2 or the MIDDLE part "
           "of image 2." in p, "rule 4: background from one part only")
        ok("Bare hands, no gloves. Camera: medium shot, eye level." in p, "action and camera kept")
        ok(p.endswith("Only one person in the entire image."), "rule 5: head count repeated at end")
        r2 = compile_shot(DOC, "S01-02", reg)
        ok([(x["asset_id"], x["pos"]) for x in r2["refs"][1]["sheet"]] ==
           [("@outfit:grey_work@v1", "LEFT"), ("@place:lab_night@v1", "RIGHT")],
           "2-part sheet: outfit LEFT, place RIGHT (M2 layout)")
        ok("reference sheet with 2 parts" in r2["prompt"], "2-part sheet sentence")
        r3 = compile_shot(DOC, "S01-01", reg, take={"recipe": "keyframe_flux3klein"})
        ok(r3["prompt_style"] == "tags" and r3["prompt"].startswith("Image 1 is minho (face).")
           and len(r3["refs"]) == 4, "unregistered recipe keeps M1 name-tag prompt, no sheet")

        # ---- experiment mode (APP_PLAN 8-6) ----
        ok(r["refs_source"] == "auto" and r["prompt_source"] == "auto" and r["auto_prompt"] == r["prompt"],
           "auto: sources auto, auto_prompt equals prompt")
        man = ["@char:minho", {"asset": "@place:lab_night", "view": "full"},
               {"sheet": ["@outfit:grey_work", "@prop:test_kit"]}]
        m1 = compile_shot(DOC, "S01-01", reg, take={"refs": man})
        print(m1["prompt"])
        ok(m1["refs_source"] == "manual" and [(x["slot"], x["asset_id"], x["view"]) for x in m1["refs"]]
           == [(1, "@char:minho@v1", "face"), (2, "@place:lab_night@v1", "full"), (3, None, "sheet")],
           "manual refs: order kept as image 1-3")
        ok([(x["asset_id"], x["pos"]) for x in m1["refs"][2]["sheet"]] ==
           [("@outfit:grey_work@v1", "LEFT"), ("@prop:test_kit@v1", "RIGHT")]
           and not any("exceed" in w for w in m1["warnings"]),
           "manual sheet: user order LEFT/RIGHT, no automatic sheet over max_refs 2")
        ok("From the LEFT part of image 3 take only the outfit for minho: grey work jacket" in m1["prompt"]
           and "From the RIGHT part of image 3 take only the test kit: a cracked" in m1["prompt"],
           "manual: draft role sentences follow the chosen layout (outfit owner from VML)")
        ok("The background must be copied from image 2: a laboratory room" in m1["prompt"]
           and "Do not use the background of image 1, the LEFT part of image 3 or the RIGHT part "
           "of image 3." in m1["prompt"], "manual: background from the chosen place image")
        ten = ["@char:minho"] + ["@prop:test_kit"] * 9
        ok(len(compile_shot(DOC, "S01-01", reg, take={"refs": ten})["refs"]) == 10,
           "manual: 10 refs accepted (max_refs_limit 10)")
        expect_error(lambda: compile_shot(DOC, "S01-01", reg, take={"refs": ten + ["@place:lab_night"]}),
                     "max_refs_limit 10", "manual: 11 refs refused")
        expect_error(lambda: compile_shot(DOC, "S01-01", reg,
                                          take={"refs": [{"asset": "@place:lab_night", "view": "face"}]}),
                     "no view 'face'", "manual: missing view is an error")
        expect_error(lambda: compile_shot(DOC, "S01-01", reg, take={"refs": ["@char:minho", "@prop:nothing"]}),
                     "@prop:nothing", "manual: unknown asset is an error")
        p1 = compile_shot(DOC, "S01-01", reg, take={"prompt": "My own prompt."})
        ok(p1["prompt"] == "My own prompt." and p1["prompt_source"] == "manual"
           and p1["auto_prompt"].startswith("A single photograph"),
           "prompt: manual replaces, auto_prompt kept for comparison")
        pf = tmp / "p.txt"
        pf.write_text("\ufeffFile prompt.\n", encoding="utf-8")
        p2 = compile_shot(DOC, "S01-01", reg, take={"prompt_file": str(pf)})
        ok(p2["prompt"] == "File prompt." and p2["prompt_source"] == "manual"
           and p2["prompt_file"] == str(pf), "prompt_file: read (BOM ok), path recorded")
        p3 = compile_shot(DOC, "S01-01", reg, take={"prompt_append": "Rain on the window."})
        ok(p3["prompt"] == p3["auto_prompt"] + " Rain on the window." and p3["prompt_source"] == "append",
           "prompt_append: added after the auto prompt")
        expect_error(lambda: compile_shot(DOC, "S01-01", reg, take={"prompt": "a", "prompt_file": str(pf)}),
                     "only one of", "prompt and prompt_file together refused")
        p4 = compile_shot(DOC, "S01-01", reg, take={"refs": ["@char:minho"], "prompt": "x", "seed": 5})
        ok(p4["params"] == {"seed": 5, "max_refs": 2}, "params exclude refs and prompt keys")
        doc2 = copy.deepcopy(DOC)
        doc2["project"]["take"]["refs"] = ["@char:minho", "@place:lab_night"]
        doc2["scenes"][0]["shots"][0]["take"]["refs"] = ["@char:minho"]
        r5 = compile_shot(doc2, "S01-01", reg)
        ok([x["asset_id"] for x in r5["refs"]] == ["@char:minho@v1"],
           "take.refs: lowest level replaces (no list union)")
        r6 = compile_shot(doc2, "S01-02", reg)
        ok(len(r6["refs"]) == 2 and r6["refs_source"] == "manual",
           "take.refs inherited from project when the shot has none")
    finally:
        reg.close()


def main():
    tmp = Path(tempfile.mkdtemp(prefix="studio_m3_"))
    try:
        run(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("M3 SELFTEST OK (%d checks)" % N[0])


if __name__ == "__main__":
    main()