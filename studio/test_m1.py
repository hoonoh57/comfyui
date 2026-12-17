"""M1 self test: asset registry + VML compiler. No ComfyUI, uses a temp data dir.
Run: python studio\test_m1.py"""
import copy
import json
import shutil
import struct
import sys
import tempfile
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from studio.registry import AssetError, Registry  # noqa: E402
from studio.vml import VmlError, compile_shot, load_document, lock_document, merge  # noqa: E402

EXAMPLE = Path(__file__).resolve().parent / "examples" / "P01_lab.vml.json"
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


def run(tmp):
    src = tmp / "src"
    src.mkdir()
    b = {"a": 1, "d": {"x": 1, "y": 2}, "l": ["p"], "gone": 5}
    r = merge(b, {"a": 2, "d": {"y": 3}, "l": ["q"], "gone": None})
    ok(r == {"a": 2, "d": {"x": 1, "y": 3}, "l": ["p", "q"]},
       "merge: scalar override, dict by key, list union, null cut")
    ok(merge(b, {"l": {"=": ["z"]}})["l"] == ["z"], "merge: {'=': [...]} replaces a list")
    ok(b["l"] == ["p"], "merge: base not mutated")

    reg = Registry(tmp / "data")
    try:
        f = lambda n, c: png(src / n, c)  # noqa: E731
        reg.create("@char:minho", [("face", f("m_face.png", (200, 150, 120))),
                                   ("full", f("m_full.png", (90, 90, 90)))],
                   "Korean man, 30s, short black hair, thin glasses")
        reg.create("@char:jiwoo", [("face", f("j_face.png", (220, 180, 160)))], "Korean woman, 20s")
        reg.create("@outfit:grey_work", [("full", f("grey.png", (128, 128, 128)))],
                   "grey work jacket over white t-shirt")
        reg.create("@place:lab_night", [("full", f("lab.png", (20, 30, 60)))],
                   "small research lab at night, blue monitor light")
        reg.create("@prop:capsule", [("detail", f("cap.png", (250, 250, 250)))],
                   "transparent glass capsule")
        reg.create("@style:cine_v1", [("full", f("style.png", (40, 40, 40)))],
                   "cinematic, 35mm, soft contrast")
        ok(len(reg.list_assets()) == 6, "registry: 6 assets created (v1)")
        ok(Path(reg.get("@char:minho")["views"][0]["path"]).is_file(),
           "registry: view file copied into assets folder")
        expect_error(lambda: reg.create("@char:minho", [("face", src / "m_face.png")]),
                     "already exists", "registry: duplicate create refused")
        expect_error(lambda: reg.create("@char:Minho", [("face", src / "m_face.png")]),
                     "bad asset id", "registry: bad id refused")

        doc = load_document(EXAMPLE)
        reg.save_project("P01_lab", doc)
        locked = lock_document(reg.load_project("P01_lab"), reg)
        ok("@char:minho@v1" in locked and len(locked) == 6, "lock: 6 referenced assets locked at v1")
        v2 = reg.add_version("@char:minho", [("face", f("m_face2.png", (10, 10, 10)))])
        ok(v2["id"] == "@char:minho@v2" and v2["canon"] == reg.get("@char:minho@v1")["canon"],
           "registry: new version v2, canon inherited")
        ok(len(reg.get("@char:minho@v1")["views"]) == 2, "registry: v1 unchanged (immutable)")
        lock_document(doc, reg)
        ok(reg.locks("P01_lab")["@char:minho"] == 1, "lock: re-lock keeps v1 (no silent upgrade)")

        res = compile_shot(doc, "S01-02", reg)
        print(json.dumps(res, indent=2))
        ok([x["asset_id"] for x in res["refs"]] ==
           ["@shot:S01-01.last", "@char:minho@v1", "@outfit:grey_work@v1",
            "@place:lab_night@v1", "@prop:capsule@v1", "@style:cine_v1@v1"],
           "compile: order start > char > outfit > place > prop > style, locked versions")
        ok(res["refs"][1]["view"] == "face", "compile: char uses face view")
        ok(res["prompt"].startswith(
            "Image 1 is the starting frame (last frame of shot S01-01). Image 2 is minho (face). "
            "Image 3 is minho's outfit. Image 4 is the location."), "compile: name-tag prompt")
        ok("minho holds his head at the desk." in res["prompt"]
           and res["prompt"].endswith("Camera: slow push-in."), "compile: action and camera appended")
        ok("jiwoo" not in res["prompt"], "compile: chars limits cast (no jiwoo in S01-02)")
        ok(res["params"] == {"model": "auto", "seed": 1234, "aspect": "9:16", "fps": 24, "seconds": 5},
           "compile: params inherited project > scene > shot")
        ok(res["recipe"] == "keyframe_flux3klein"
           and any("not registered" in w for w in res["warnings"]),
           "compile: unregistered recipe is a warning, not a stop")
        r2 = compile_shot(doc, "S01-02", reg, take={"seed": 99, "recipe": "keyframe_qwen21"})
        ok(r2["params"]["seed"] == 99 and r2["recipe"] == "keyframe_qwen21",
           "compile: take override (recipe, seed)")
        r3 = compile_shot(doc, "S01-02", reg, max_refs=3)
        ok(len(r3["refs"]) == 3 and len(r3["refs"][2]["sheet"]) == 4
           and any("sheet" in w for w in r3["warnings"]),
           "compile: over max_refs -> slot 3 is a sheet of 4, with warning")

        bad = copy.deepcopy(doc)
        bad["scenes"][0]["shots"][1]["props"] = ["@prop:nothing"]
        expect_error(lambda: compile_shot(bad, "S01-02", reg), "@prop:nothing",
                     "compile: missing id stops with error")
        bad = copy.deepcopy(doc)
        bad["scenes"][0]["place"] = "@char:minho"
        expect_error(lambda: compile_shot(bad, "S01-02", reg), "expected a place asset",
                     "compile: wrong kind is an error")
        bad = copy.deepcopy(doc)
        bad["scenes"][0]["shots"][1]["chars"] = ["minh0"]
        expect_error(lambda: compile_shot(bad, "S01-02", reg), "not in cast",
                     "compile: unknown char name is an error")
        bad = copy.deepcopy(doc)
        bad["scenes"][0]["shots"][1]["start"] = "@shot:S09-01.last"
        expect_error(lambda: compile_shot(bad, "S01-02", reg), "not found in document",
                     "compile: start shot must exist")
        bad = copy.deepcopy(doc)
        bad["scenes"][0]["shots"][1]["place"] = None
        ok("@place" not in json.dumps(compile_shot(bad, "S01-02", reg)["refs"]),
           "compile: null cuts inherited place")
        expect_error(lambda: compile_shot(doc, "S09-09", reg), "shot not found",
                     "compile: unknown shot")

        expect_error(lambda: reg.delete("@char:minho@v1"), "in use",
                     "registry: delete of locked version refused")
        ok(reg.delete("@char:minho@v2") == ["@char:minho@v2"], "registry: unlocked version deleted")
        ok(reg.add_version("@char:minho")["version"] == 3, "registry: version numbers not reused")
    finally:
        reg.close()


def main():
    tmp = Path(tempfile.mkdtemp(prefix="studio_m1_"))
    try:
        run(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("M1 SELFTEST OK (%d checks)" % N[0])


if __name__ == "__main__":
    main()