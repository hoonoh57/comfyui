"""Recipe presets + take.quality (APP_PLAN 4 rev 7, 8-7). Temp folder only. python studio/test_quality.py"""
import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from PIL import Image  # noqa: E402
from studio import executor  # noqa: E402
from studio.recipes import load_recipe  # noqa: E402
from studio.registry import Registry  # noqa: E402
from studio.vml import VmlError, compile_shot  # noqa: E402

ok = bad = 0


def check(name, cond, info=""):
    global ok, bad
    if cond:
        ok += 1
        print("ok  ", name)
    else:
        bad += 1
        print("FAIL", name, info)


tmp = Path(tempfile.mkdtemp(prefix="studio_tq_"))
reg = None
try:
    img = tmp / "face.png"
    Image.new("RGB", (64, 80), (200, 120, 90)).save(img)
    reg = Registry(str(tmp))
    reg.create("@char:tq", [("face", str(img))], "test face")
    doc = {"project": {"id": "QP"}, "scenes": [{"id": "SC", "shots": [{"id": "S1", "take": {
        "recipe": "keyframe_qwen21", "refs": ["@char:tq"], "prompt": "test prompt"}}]}]}
    reg.save_project("QP", doc)
    rec = load_recipe("keyframe_qwen21")
    pre = rec.get("presets") or {}
    check("recipe has draft and final", set(pre) >= {"draft", "final"}, sorted(pre))

    def comp(take):
        return compile_shot(doc, "S1", reg, take)

    c = comp({"quality": "draft"})
    p = c["params"]
    check("draft values from recipe", all(p.get(k) == v for k, v in pre["draft"].items()), p)
    check("draft quality recorded", c.get("quality") == "draft" and c.get("preset") == pre["draft"])
    check("quality not in params", "quality" not in p, p)
    p = comp({"quality": "draft", "steps": 16, "width": 768, "height": 448})["params"]
    check("take value wins", p["steps"] == 16 and p["width"] == 768 and p["height"] == 448
          and p["resolution"] == pre["draft"]["resolution"], p)
    p = comp({"quality": "final"})["params"]
    check("final values", all(p.get(k) == v for k, v in pre["final"].items()) and "ref_max_side" not in p, p)
    c = comp(None)
    check("no quality: no preset", "quality" not in c and "resolution" not in c["params"], c["params"])
    try:
        comp({"quality": "fast"})
        check("bad quality rejected", False)
    except VmlError as e:
        check("bad quality rejected", any("quality" in x for x in e.errors), e.errors)

    d = tmp / "dry"
    r = executor.run_take(reg, "QP", "S1", {"quality": "draft", "seed": 5}, dry_run=True, out_dir=str(d))
    wf = json.loads((d / "workflow_api.json").read_text(encoding="utf-8"))
    f = {x["key"]: x for x in rec["fields"]}
    got = {k: wf[str(f[k]["node_id"])]["inputs"][f[k]["input"]]
           for k in ("custom_size", "width", "height", "resolution", "steps")}
    want = {k: pre["draft"][k] for k in got}
    check("draft values in workflow", got == want, got)
    cj = json.loads((d / "compiled.json").read_text(encoding="utf-8"))
    check("compiled.json keeps quality and fields", cj.get("quality") == "draft"
          and all(cj["fields"].get(k) == v for k, v in want.items()) and cj["fields"].get("seed") == 5,
          cj.get("fields"))
    check("dry result has quality", r.get("quality") == "draft", r)
    check("ref_max_side not in workflow", "ref_max_side" not in json.dumps(wf))
    r = executor.run_take(reg, "QP", "S1", {"quality": "final", "seed": 5}, dry_run=True,
                          out_dir=str(tmp / "dry_final"))
    check("final fields", r["fields"].get("custom_size") is False and r["fields"].get("resolution") == 1024
          and r["fields"].get("steps") == 25, r["fields"])
finally:
    if reg:
        reg.close()
    shutil.rmtree(tmp, ignore_errors=True)
print("%d passed, %d failed" % (ok, bad))
sys.exit(1 if bad else 0)
