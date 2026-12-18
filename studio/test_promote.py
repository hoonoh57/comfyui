"""Promote self test: item -> asset. Temp data dir only, no ComfyUI. Run: python studio\test_promote.py"""
import contextlib
import io
import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from PIL import Image, ImageChops  # noqa: E402
from studio import cli  # noqa: E402
from studio.executor import ExecError, Items  # noqa: E402
from studio.promote import promote  # noqa: E402
from studio.registry import AssetError, Registry  # noqa: E402

N = 0


def ok(cond, msg):
    global N
    if not cond:
        print("FAIL", msg)
        sys.exit(1)
    N += 1
    print("PASS %d %s" % (N, msg))


def raises(fn, exc, text, msg):
    try:
        fn()
    except exc as e:
        ok(text in str(e), "%s -> %s" % (msg, e))
        return
    ok(False, msg + " (no error)")


def run_cli(args):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = cli.main(args)
    return code, json.loads(buf.getvalue())


tmp = Path(tempfile.mkdtemp(prefix="studio_promote_"))
reg = None
try:
    reg = Registry(tmp)
    items = Items(tmp)
    folder = tmp / "items" / "P" / "S"
    folder.mkdir(parents=True)
    Image.new("RGB", (64, 48), (200, 120, 30)).save(folder / "1.png")
    Image.new("RGB", (32, 32), (10, 20, 30)).save(folder / "4.png")
    compiled = {"refs_source": "manual", "prompt_source": "manual",
                "refs": [{"slot": 1, "asset_id": "@char:a@v1"},
                         {"slot": 2, "sheet": [{"asset_id": "@outfit:b@v1"}, {"asset_id": "@place:c@v1"}]}]}
    i1 = items.add("P", "S", "keyframe", "r", compiled, 7)
    items.update(i1, status="done", file="items/P/S/1.png", selected=1, prompt_id="pid1")
    i2 = items.add("P", "S", "keyframe", "r", compiled, 8)
    items.update(i2, status="failed", error="x")
    i3 = items.add("P", "S", "keyframe", "r", compiled, 9)
    items.update(i3, status="done", file="items/P/S/3.png")
    i4 = items.add("P", "S", "keyframe", "r", compiled, 10)
    items.update(i4, status="done", file="items/P/S/4.png")
    before = items.get(i1)
    items.close()

    res = promote(reg, i1, "@place:lab_key", role="full", canon="lab from item 1", tags=["m3"])
    a = res["asset"]
    ok(a["id"] == "@place:lab_key@v1", "new asset v1: %s" % a["id"])
    ok([v["role"] for v in a["views"]] == ["full"], "one view, role full")
    p = Path(a["views"][0]["path"])
    ok(p.parent == tmp / "assets" / "place" / "lab_key" / "v1", "file in assets/place/lab_key/v1")
    with Image.open(p) as x, Image.open(folder / "1.png") as y:
        same = x.size == y.size and ImageChops.difference(x.convert("RGB"), y.convert("RGB")).getbbox() is None
    ok(same, "asset image equals item image")
    s = a["source"]
    ok(s["item"] == i1 and s["project"] == "P" and s["shot"] == "S" and s["seed"] == 7
       and s["prompt_id"] == "pid1" and s["recipe"] == "r", "source keeps item, project, shot, recipe, seed, prompt_id")
    ok(s["refs"] == ["@char:a@v1", ["@outfit:b@v1", "@place:c@v1"]], "source keeps refs (sheet as list)")
    ok(s["refs_source"] == "manual" and s["prompt_source"] == "manual", "source keeps refs_source and prompt_source")
    ok(a["tags"] == ["m3", "promoted"], "tags m3 + promoted")
    ok(a["canon"] == "lab from item 1", "canon kept")
    ok(res["warnings"] == [], "no warnings (selected, canon given)")
    ok(reg.get("@place:lab_key")["id"] == "@place:lab_key@v1", "registry finds the new asset")
    items = Items(tmp)
    after = items.get(i1)
    items.close()
    ok(after == before, "item unchanged by promote")

    raises(lambda: promote(reg, i1, "@place:lab_key"), AssetError, "already exists", "same name refused")
    raises(lambda: promote(reg, i1, "@place:lab_x@v2"), AssetError, "without version", "versioned id refused")
    raises(lambda: promote(reg, i1, "@place:lab_y", role="poster"), AssetError, "bad view role", "bad role refused")
    raises(lambda: promote(reg, i2, "@place:lab_z"), ExecError, "only done", "failed item refused")
    raises(lambda: promote(reg, i3, "@place:lab_w"), ExecError, "file not found", "missing file refused")
    raises(lambda: promote(reg, 999, "@place:lab_v"), ExecError, "item not found", "unknown item refused")
    ok([r["id"] for r in reg.list_assets(all_versions=True)] == ["@place:lab_key@v1"], "refused promotions add no asset")
    ok(sorted(q.name for q in (tmp / "assets" / "place").iterdir()) == ["lab_key"], "refused promotions leave no folder")

    res = promote(reg, i4, "@char:minho_key", role="face")
    ok(len(res["warnings"]) == 2 and "not selected" in res["warnings"][0] and "no canon" in res["warnings"][1],
       "warnings: not selected, no canon")
    ok(res["asset"]["views"][0]["role"] == "face", "role face accepted")
    reg.close()
    reg = None

    code, out = run_cli(["--data", str(tmp), "item-promote", str(i1), "@prop:cli_key", "--canon", "kit", "--tag", "m3"])
    ok(code == 0 and out["asset"]["id"] == "@prop:cli_key@v1", "CLI item-promote: exit 0, @prop:cli_key@v1")
    ok(out["asset"]["source"]["item"] == i1, "CLI source item %d" % i1)
    code, out = run_cli(["--data", str(tmp), "item-promote", str(i2), "@prop:cli_bad"])
    ok(code == 1 and "only done" in out["errors"][0], "CLI failed item: exit 1 with error")
    code, out = run_cli(["--data", str(tmp), "item-promote", str(i1), "@prop:cli_key"])
    ok(code == 1 and "already exists" in out["errors"][0], "CLI same name: exit 1 with error")
    print("PROMOTE SELFTEST OK (%d checks)" % N)
finally:
    if reg is not None:
        reg.close()
    shutil.rmtree(tmp, ignore_errors=True)