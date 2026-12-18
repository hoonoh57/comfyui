"""Reference downscale self test (ref_max_side, APP_PLAN 8-7 draft). Temp dir only, no ComfyUI.
Run: python studio\test_refsize.py"""
import io
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from PIL import Image  # noqa: E402
from studio.executor import ExecError, prepare_images, shrink  # noqa: E402

N = 0


def ok(cond, msg):
    global N
    if not cond:
        print("FAIL", msg)
        sys.exit(1)
    N += 1
    print("PASS %d %s" % (N, msg))


def sizes(compiled, rec):
    got = []

    def up(name, data):
        with Image.open(io.BytesIO(data)) as im:
            got.append(im.size)
        return "studio/" + name
    prepare_images(compiled, rec, up)
    return got


tmp = Path(tempfile.mkdtemp(prefix="studio_refsize_"))
try:
    big = tmp / "big.png"
    Image.new("RGB", (2400, 1200), (200, 10, 10)).save(big)
    tall = tmp / "tall.png"
    Image.new("RGB", (1752, 2336), (10, 200, 10)).save(tall)
    small = tmp / "small.png"
    Image.new("RGB", (600, 400), (10, 10, 200)).save(small)
    rec = {"name": "t", "sheet": {"height": 1024, "gap": 16, "gap_color": [255, 255, 255], "resample": "lanczos"}}

    def comp(params, refs=None):
        return {"params": params, "refs": refs or [
            {"slot": 1, "asset_id": "@char:a@v1", "file": str(tall)},
            {"slot": 2, "asset_id": "@place:b@v1", "file": str(big)},
            {"slot": 3, "asset_id": "@prop:c@v1", "file": str(small)}]}

    ok(sizes(comp({}), rec) == [(1752, 2336), (2400, 1200), (600, 400)], "no ref_max_side: sizes kept")
    ok(sizes(comp({"ref_max_side": 800}), rec) == [(600, 800), (800, 400), (600, 400)],
       "ref_max_side 800: long side 800, small image kept")
    ok(sizes(comp({"ref_max_side": 600}), rec)[2] == (600, 400), "image equal to the cap kept")
    sheet = [{"slot": 1, "asset_id": "@char:a@v1", "file": str(tall)},
             {"slot": 2, "sheet": [{"asset_id": "@outfit:o@v1", "file": str(small)},
                                   {"asset_id": "@place:b@v1", "file": str(big)}]}]
    s0 = sizes(comp({}, sheet), rec)
    ok(s0[1] == (3600, 1024), "sheet without cap: %s" % (s0[1],))
    s1 = sizes(comp({"ref_max_side": 800}, sheet), rec)
    ok(s1 == [(600, 800), (800, 228)], "sheet shrunk after compositing: %s" % (s1,))
    for bad in (10, "x", True):
        try:
            sizes(comp({"ref_max_side": bad}), rec)
            ok(False, "bad ref_max_side %r accepted" % (bad,))
        except ExecError as e:
            ok("ref_max_side" in str(e), "bad ref_max_side %r refused -> %s" % (bad, e))
    im = Image.new("RGB", (900, 300))
    ok(shrink(im, None) is im and shrink(im, 0) is im, "shrink None or 0 returns the same image")
    print("REFSIZE SELFTEST OK (%d checks)" % N)
finally:
    shutil.rmtree(tmp, ignore_errors=True)