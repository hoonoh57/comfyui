"""Batch list files, skip of done entries, boards (APP_PLAN 8-7). Temp folder only. python studio/test_batch.py"""
import contextlib
import io
import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from PIL import Image  # noqa: E402
from studio import batch, cli, executor  # noqa: E402
from studio.recipes import load_recipe  # noqa: E402
from studio.registry import Registry  # noqa: E402

n_ok = n_bad = 0


def check(name, cond, info=""):
    global n_ok, n_bad
    if cond:
        n_ok += 1
        print("PASS %d %s" % (n_ok + n_bad, name))
    else:
        n_bad += 1
        print("FAIL %d %s %s" % (n_ok + n_bad, name, info))


def raises(fn):
    try:
        fn()
    except batch.BatchError:
        return True
    return False


class Fake:
    def __init__(self, node, ram=8.0):
        self.node, self.ram, self.queued = node, ram, 0

    def _req(self, path, data=None, headers=None):
        if path == "/system_stats":
            return json.dumps({"system": {"ram_free": int(self.ram * 2 ** 30)}}).encode()
        raise OSError("no " + path)

    def upload(self, name, data, subfolder="studio"):
        return "studio/" + name

    def queue(self, wf, client_id):
        self.queued += 1
        return "p%d" % self.queued

    def wait(self, prompt_id, timeout=1800):
        return {"outputs": {self.node: {"images": [{"filename": "o.png", "subfolder": "", "type": "output"}]}}}

    def view(self, info):
        buf = io.BytesIO()
        Image.new("RGB", (64, 80), (10, 200, 30)).save(buf, format="PNG")
        return buf.getvalue()


class Down(Fake):
    def _req(self, path, data=None, headers=None):
        raise OSError("down")


tmp = Path(tempfile.mkdtemp(prefix="studio_tb_"))
reg = None
try:
    img = tmp / "face.png"
    Image.new("RGB", (64, 80), (200, 120, 90)).save(img)
    reg = Registry(str(tmp))
    reg.create("@char:tb", [("face", str(img))], "test face")
    reg.save_project("QB", {"project": {"id": "QB"}, "scenes": [{"id": "SC", "shots": [{"id": "S1"}]}]})
    node = str(load_recipe("keyframe_qwen21")["outputs"][0]["node_id"])

    def write(obj, name="list.json"):
        p = tmp / name
        p.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
        return p

    lst = {"id": "tb", "title": "시험", "project": "QB", "shot": "S1", "recipe": "keyframe_qwen21",
           "common": {"quality": "draft"}, "vars": {"WHO": "the man from image 1"},
           "tests": [
               {"id": "A1", "group": "A", "title": "two seeds", "refs": ["@char:tb"], "seeds": [11, 12],
                "prompt": "{WHO} sits.", "goal": "앉기"},
               {"id": "B1", "group": "B", "refs": ["@char:tb"], "seed": 21, "prompt": "{WHO} stands.",
                "take": {"quality": "final"}},
               {"id": "B2", "group": "B", "refs": ["@char:tb"], "seed": 22, "prompt_file": "b2.txt",
                "take": {"steps": 16}}]}
    (tmp / "b2.txt").write_text("He walks.", encoding="utf-8")
    lf = write(lst)
    d = batch.load_list(lf)
    js = batch.jobs(d)
    check("4 jobs, A1 two seeds", [j["name"] for j in js] == ["A1_s11", "A1_s12", "B1", "B2"],
          [j["name"] for j in js])
    check("placeholder filled", js[0]["take"]["prompt"] == "the man from image 1 sits.")
    check("prompt_file relative to list file", js[3]["take"]["prompt_file"] == str(tmp / "b2.txt"))
    check("entry take wins over common", js[2]["quality"] == "final" and js[3]["take"]["steps"] == 16
          and js[3]["quality"] == "draft")
    check("tag and recipe", js[0]["tag"] == "tb:A1" and js[0]["take"]["recipe"] == "keyframe_qwen21")
    check("group filter", [j["name"] for j in batch.jobs(d, group="B")] == ["B1", "B2"])
    check("duplicate id rejected", raises(lambda: batch.load_list(write(
        dict(lst, tests=lst["tests"] + [dict(lst["tests"][1])]), "bad1.json"))))
    check("seed and seeds rejected", raises(lambda: batch.load_list(write(
        dict(lst, tests=[{"id": "X", "seed": 1, "seeds": [2]}]), "bad2.json"))))
    d3 = batch.load_list(write(dict(lst, tests=[{"id": "X", "seed": 1, "prompt": "{NOPE} x"}]), "bad3.json"))
    check("unknown placeholder rejected", raises(lambda: batch.jobs(d3)))
    check("unknown --only rejected", raises(lambda: batch.jobs(d, only={"Z9"})))

    r = batch.dry_run(reg, d, js, tmp / "dry")
    check("dry run all OK", r["ok"] and r["count"] == 4 and not r["bad"], r)
    cj = json.loads((tmp / "dry" / "B2" / "compiled.json").read_text(encoding="utf-8"))
    check("B2 draft with steps 16", cj["quality"] == "draft" and cj["fields"]["steps"] == 16
          and cj["fields"]["resolution"] == 512 and cj["params"]["batch"] == "tb:B2", cj.get("fields"))
    cj = json.loads((tmp / "dry" / "B1" / "compiled.json").read_text(encoding="utf-8"))
    check("B1 final values", cj["quality"] == "final" and cj["fields"]["resolution"] == 1024)
    check("A1_s12 seed 12", json.loads((tmp / "dry" / "A1_s12" / "compiled.json").read_text(
        encoding="utf-8"))["fields"]["seed"] == 12)

    s = batch.status(reg, d, js)
    check("status all todo", s["done"] == 0 and len(s["todo"]) == 4, s)
    f = Fake(node)
    r = batch.run(reg, d, js, f)
    check("run made 4", r["ok"] and len(r["made"]) == 4 and f.queued == 4, r)
    it = executor.Items(reg.data_dir)
    rows = it.list_items("QB", "S1")
    it.close()
    check("items keep batch tag and quality", rows[0]["compiled"]["params"]["batch"] == "tb:A1"
          and rows[0]["compiled"]["quality"] == "draft" and rows[0]["status"] == "done")
    r = batch.run(reg, d, js, f)
    check("rerun skips all", r["ok"] and r["skipped"] == 4 and not r["made"] and f.queued == 4, r)
    lst["tests"][1]["seed"] = 23
    d = batch.load_list(write(lst))
    js = batch.jobs(d)
    r = batch.run(reg, d, js, f)
    check("changed seed runs only that entry", len(r["made"]) == 1 and r["made"][0]["id"] == "B1"
          and r["skipped"] == 3 and f.queued == 5, r)
    lst["tests"][2]["seed"] = 24
    d = batch.load_list(write(lst))
    js = batch.jobs(d)
    f2 = Fake(node, ram=0.5)
    r = batch.run(reg, d, js, f2)
    check("low ram stops", r["ok"] is False and "ram_free" in r["stop"] and f2.queued == 0, r)
    r = batch.run(reg, d, js, Down(node))
    check("ComfyUI down stops", r["ok"] is False and "not reachable" in r["stop"], r)

    it = executor.Items(reg.data_dir)
    iid = it.add("QB", "S1", "keyframe", "keyframe_qwen21", {"params": {"story": "old:S1", "seed": 7}, "refs": []}, 7)
    it.update(iid, status="done", file="face_old.png")
    it.close()
    old = batch.load_list(write({"id": "old", "project": "QB", "shot": "S1", "chars": {}, "shots": [
        {"id": "S1", "refs": ["@char:tb"], "seed": 7, "prompt": "x"},
        {"id": "S2", "refs": ["@char:tb"], "seed": 8, "prompt": "y"}]}, "old.json"))
    s = batch.status(reg, old, batch.jobs(old))
    check("old story_run tag recognized", s["items"] == {"S1": iid, "S2": None}, s)

    b = batch.board(reg, d, js, tmp / "board.png", cols=3, cell=(64, 80))
    with Image.open(tmp / "board.png") as im:
        size = list(im.size)
    check("board size", b["size"] == [284, 824] and size == [284, 824], b)
    check("board done and missing", b["done"] == 3 and b["missing"] == ["B2"] and b["warning"] is None, b)

    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = cli.main(["--data", str(tmp), "batch", str(lf), "--status"])
    check("cli batch --status", code == 0 and json.loads(out.getvalue())["done"] == 3, out.getvalue()[-300:])
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = cli.main(["--data", str(tmp), "board", str(lf), "--by-group", "--out", str(tmp / "b.png"),
                         "--cell", "64x80"])
    check("cli board --by-group", code == 0 and (tmp / "b_A.png").exists() and (tmp / "b_B.png").exists(),
          out.getvalue()[-300:])
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = cli.main(["--data", str(tmp), "batch", str(lf), "--only", "B2", "--comfy", "http://127.0.0.1:9"])
    check("cli run stop gives exit 1", code == 1 and '"ok": false' in out.getvalue(), out.getvalue()[-300:])
finally:
    if reg:
        reg.close()
    shutil.rmtree(tmp, ignore_errors=True)
print("BATCH SELFTEST %s (%d checks)" % ("OK" if not n_bad else "FAILED", n_ok + n_bad))
sys.exit(1 if n_bad else 0)
