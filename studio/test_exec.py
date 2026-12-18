"""M3 executor self test (no ComfyUI): sheet rule, workflow building, dry run, items with a fake client.
Node ids are read from the real recipe keyframe_qwen21. Temp data dir only (real files are read, not written).
Run: python studio\test_exec.py"""
import json
import shutil
import struct
import sys
import tempfile
import zlib
from pathlib import Path

from PIL import Image, ImageChops, ImageStat

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from studio import executor as ex  # noqa: E402
from studio.registry import Registry  # noqa: E402

N = [0]


def ok(cond, msg):
    if not cond:
        raise AssertionError("FAIL: " + msg)
    N[0] += 1
    print("PASS %02d %s" % (N[0], msg))


def expect_exec_error(fn, needle, msg):
    try:
        fn()
    except ex.ExecError as e:
        return ok(needle in str(e), "%s -> %s" % (msg, e))
    raise AssertionError("FAIL (no error): " + msg)


def png(path, rgb):
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    path.write_bytes(b"\x89PNG\r\n\x1a\n"
                     + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(b"\x00" + bytes(rgb))) + chunk(b"IEND", b""))
    return path


class FakeClient:
    def __init__(self, out_node, fail=False):
        self.out, self.fail, self.uploads, self.queued = out_node, fail, [], None

    def upload(self, name, data):
        self.uploads.append(name)
        return "studio/" + name

    def queue(self, wf, client_id):
        if self.fail:
            raise ex.ExecError("ComfyUI rejected the workflow: fake")
        self.queued = wf
        return "p1"

    def wait(self, pid, timeout=None):
        return {"outputs": {self.out: {"images": [{"filename": "o.png", "subfolder": "studio", "type": "output"}]}}}

    def view(self, info):
        return ex.png_bytes(Image.new("RGB", (4, 4), (1, 2, 3)))


DOC = {"vml": 1,
       "project": {"id": "T4", "cast": ["@char:minho"], "take": {"recipe": "keyframe_qwen21"}},
       "scenes": [{"id": "S01", "place": "@place:lab_night", "outfit": {"minho": "@outfit:grey_work"},
                   "shots": [{"id": "S01-01", "chars": ["minho"], "action": "He sits at a desk",
                              "take": {"seed": 7}}]}]}


def run(tmp):
    rec, wf = ex.load("keyframe_qwen21")
    ok(rec["sheet"] == {"height": 1024, "gap": 16, "gap_color": [255, 255, 255], "resample": "lanczos"}
       and rec["outputs"] and rec["ref_slots"], "recipe has sheet rule, outputs, ref_slots")
    a = Path(r"E:\video\studio_data\assets")
    o, p = a / "outfit/grey_work/v1/full.png", a / "place/lab_night/v1/full.png"
    ref = Path(r"E:\video\comfyui\ComfyUI\input\m2\qwen_ref2.png")
    if all(x.is_file() for x in (o, p, ref)):
        im = ex.compose_sheet([o, p], rec["sheet"])
        R = ex.to_rgb(ref)
        d = ImageChops.difference(im, R) if im.size == R.size else None
        mean = sum(ImageStat.Stat(d).mean) / 3 if d else 999
        ok(im.size == R.size and mean < 0.5, "sheet rule reproduces M2 qwen_ref2.png: size %s, mean diff %.3f, exact %s"
           % (im.size, mean, d is not None and d.getbbox() is None))
    else:
        print("SKIP real sheet check (files missing)")
    refs = sorted([f for f in rec["fields"] if f["type"] == "image_ref"], key=lambda f: f["slot"])
    rs = rec["ref_slots"]
    pf = [f for f in rec["fields"] if f["type"] == "prompt"][0]
    sf = [f for f in rec["fields"] if f["type"] == "seed"][0]
    st = [f for f in rec["fields"] if f["key"] == "steps"][0]
    mf = [f for f in rec["fields"] if f["type"] == "model"][0]
    comp = {"prompt": "P", "params": {"model": "auto", "steps": 20}}
    b2 = ex.build_workflow(comp, rec, wf, ["studio/a.png", "studio/b.png"], 5, "studio/T/S")
    ok(b2[refs[0]["node_id"]]["inputs"][refs[0]["input"]] == "studio/a.png"
       and b2[refs[1]["node_id"]]["inputs"][refs[1]["input"]] == "studio/b.png", "2 images into the image_ref fields")
    ok(b2[pf["node_id"]]["inputs"][pf["input"]] == "P" and b2[sf["node_id"]]["inputs"][sf["input"]] == 5
       and b2[st["node_id"]]["inputs"][st["input"]] == 20, "prompt, seed, steps set from compiled")
    ok(b2[mf["node_id"]]["inputs"][mf["input"]] == wf[mf["node_id"]]["inputs"][mf["input"]]
       and wf[refs[0]["node_id"]]["inputs"][refs[0]["input"]] != "studio/a.png",
       "model 'auto' keeps workflow value; original workflow not changed")
    b3 = ex.build_workflow(comp, rec, wf, ["studio/a.png", "studio/b.png", "studio/c.png"], 5, "x")
    ok(b3.get("studio_ref3", {}).get("inputs") == {rs["loader_input"]: "studio/c.png"}
       and b3[rs["node_id"]]["inputs"][rs["input"].format(n=3)] == ["studio_ref3", 0],
       "image 3 gets an extra loader wired by ref_slots")
    b1 = ex.build_workflow(comp, rec, wf, ["studio/a.png"], 5, "x")
    ok(rs["input"].format(n=2) not in b1[rs["node_id"]]["inputs"], "1 image: slot 2 link removed")
    expect_exec_error(lambda: ex.build_workflow(comp, rec, wf, ["i%d" % i for i in range(11)], 5, "x"),
                      "max_refs_limit", "11 images refused")

    src = tmp / "src"
    src.mkdir()
    reg = Registry(tmp / "data")
    try:
        reg.create("@char:minho", [("face", png(src / "f.png", (200, 150, 120)))], "a man")
        reg.create("@outfit:grey_work", [("full", png(src / "o.png", (128, 128, 128)))], "grey jacket")
        reg.create("@place:lab_night", [("full", png(src / "p.png", (20, 30, 60)))], "a lab")
        reg.save_project("T4", DOC)
        dr = ex.run_take(reg, "T4", "S01-01", dry_run=True, out_dir=tmp / "dry")
        wfj = json.loads((tmp / "dry" / "workflow_api.json").read_text(encoding="utf-8"))
        ok(len(dr["images"]) == 2 and all((tmp / "dry" / n.split("/")[-1]).is_file() for n in dr["images"])
           and wfj[pf["node_id"]]["inputs"][pf["input"]].startswith("A single photograph"),
           "dry run: 2 images (face + sheet) and workflow with the auto prompt")
        ok(Image.open(tmp / "dry" / dr["images"][1].split("/")[-1]).size == (1024 + 16 + 1024, 1024),
           "dry run: sheet 1024 high with 16 px gap")
        c = FakeClient(str(rec["outputs"][0]["node_id"]))
        it = ex.run_take(reg, "T4", "S01-01", client=c,
                         take={"refs": ["@char:minho", {"sheet": ["@outfit:grey_work", "@place:lab_night"]}],
                               "prompt": "Manual."})
        ok(it["status"] == "done" and (reg.data_dir / it["file"]).is_file() and it["seed"] == 7,
           "fake run: item done, file saved, seed 7")
        ok(it["compiled"]["refs_source"] == "manual" and it["compiled"]["prompt_source"] == "manual"
           and it["compiled"]["auto_prompt"].startswith("A single photograph"),
           "item keeps compiled with sources and auto_prompt")
        ok(c.queued[pf["node_id"]]["inputs"][pf["input"]] == "Manual." and len(c.uploads) == 2,
           "fake run: manual prompt sent, 2 uploads")
        bad = FakeClient("x", fail=True)
        expect_exec_error(lambda: ex.run_take(reg, "T4", "S01-01", client=bad), "rejected",
                          "fake run: rejected workflow raises")
        items = ex.Items(reg.data_dir)
        try:
            lst = items.list_items(shot="S01-01")
            ok([x["status"] for x in lst] == ["done", "failed"] and "rejected" in lst[1]["error"],
               "items: done then failed with error kept")
            items.update(lst[0]["id"], note="good", selected=1)
            ok(items.get(lst[0]["id"])["selected"] is True and items.get(lst[0]["id"])["note"] == "good",
               "items: note and selected saved")
        finally:
            items.close()
    finally:
        reg.close()


def main():
    tmp = Path(tempfile.mkdtemp(prefix="studio_exec_"))
    try:
        run(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("EXEC SELFTEST OK (%d checks)" % N[0])


if __name__ == "__main__":
    main()