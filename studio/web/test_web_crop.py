"""Crop promote and new version self test (W0 extra). Temp data folder only. python studio/web/test_web_crop.py"""
import asyncio
import io
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from aiohttp import ClientSession, web  # noqa: E402
from PIL import Image  # noqa: E402
from studio.executor import Items  # noqa: E402
from studio.registry import Registry  # noqa: E402
from studio.web.server import make_app  # noqa: E402

N = 0


def check(cond, msg):
    global N
    if not cond:
        print("FAIL", msg)
        sys.exit(1)
    N += 1
    print("PASS %d %s" % (N, msg))


async def run(tmp):
    t = Path(tmp)
    a = t / "a.png"
    Image.new("RGB", (32, 32), (1, 2, 3)).save(a)
    data = t / "data"
    reg = Registry(data)
    reg.create("@char:minho", [("face", str(a))], "a man")
    reg.close()
    it = Items(data)
    iid = it.add("P", "S01", "keyframe", "r", {"prompt": "p", "refs": [{"slot": 1, "asset_id": "@char:minho@v1"}]}, 5)
    f = data / "items" / "P" / "S01" / ("%d.png" % iid)
    f.parent.mkdir(parents=True)
    im = Image.new("RGB", (200, 100), (255, 0, 0))
    im.paste((0, 0, 255), (100, 0, 200, 100))
    im.save(f)
    it.update(iid, status="done", file="items/P/S01/%d.png" % iid, seconds=1.0)
    it.close()
    runner = web.AppRunner(make_app(data))
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    base = "http://127.0.0.1:%d" % site._server.sockets[0].getsockname()[1]
    u = base + "/api/items/%d/promote" % iid

    async def img(s, rel):
        async with s.get(base + "/files/" + rel) as q:
            return Image.open(io.BytesIO(await q.read())).convert("RGB")
    try:
        async with ClientSession() as s:
            async with s.get(base + "/") as q:
                tx = await q.text()
            check("cropDialog" in tx and "toSolo" in tx and "대체할까요" in tx and "pmode" not in tx, "index has crop, solo, replace UI")
            async with s.post(u, json={"asset_id": "@char:taeho", "canon": "old man"}) as q:
                r = await q.json()
            check(q.status == 200 and r["asset"]["id"] == "@char:taeho@v1", "plain promote v1 (unchanged path)")
            async with s.post(u, json={"asset_id": "@char:taeho", "canon": "x"}) as q:
                check(q.status == 400 and "already exists" in (await q.json())["errors"][0], "duplicate without new_version 400")
            async with s.post(u, json={"asset_id": "@char:taeho", "crop": [0.5, 0, 1, 1], "new_version": True, "role": "face"}) as q:
                r = await q.json()
            check(q.status == 200 and r["asset"]["id"] == "@char:taeho@v2", "crop as new version v2")
            check(r["asset"]["canon"] == "old man", "empty canon keeps previous canon")
            check(r["asset"]["source"]["crop"] == [0.5, 0.0, 1.0, 1.0] and r["asset"]["source"]["crop_px"] == [100, 0, 200, 100],
                  "source keeps crop and crop_px")
            v2 = await img(s, r["asset"]["views"][0]["file"])
            check(v2.size == (100, 100) and v2.getpixel((50, 50)) == (0, 0, 255), "cropped image is the right half")
            async with s.post(u, json={"asset_id": "@char:taeho", "new_version": True, "canon": "new canon"}) as q:
                r = await q.json()
            check(q.status == 200 and r["asset"]["id"] == "@char:taeho@v3" and r["asset"]["canon"] == "new canon", "whole image new version v3 with canon")
            async with s.post(u, json={"asset_id": "@char:solo", "crop": [0, 0, 0.5, 1], "canon": "c"}) as q:
                r = await q.json()
            check(q.status == 200 and r["asset"]["id"] == "@char:solo@v1" and "promoted" in r["asset"]["tags"], "crop as new asset")
            v = await img(s, r["asset"]["views"][0]["file"])
            check(v.size == (100, 100) and v.getpixel((50, 50)) == (255, 0, 0), "new asset crop is the left half")
            async with s.post(u, json={"asset_id": "@char:new2", "new_version": True, "canon": "c"}) as q:
                check(q.status == 200 and (await q.json())["asset"]["id"] == "@char:new2@v1", "new_version on missing name creates v1")
            for bad, why in (([0.5, 0, 0.5, 1], "empty crop"), ([0, 0, 1.2, 1], "out of range"), ([0, 0, 0.1, 1], "under 32 px"),
                             ("x", "not a list"), ([0, 0, 1], "3 numbers"), ([0, 0, True, 1], "bool")):
                async with s.post(u, json={"asset_id": "@char:bad", "crop": bad}) as q:
                    check(q.status == 400, "bad crop 400: " + why)
            async with s.get(base + "/api/assets?all=1") as q:
                ids = [x["id"] for x in await q.json()]
            check("@char:bad@v1" not in ids and ids.count("@char:taeho@v1") == 1 and "@char:taeho@v3" in ids, "asset list after all")
    finally:
        await runner.cleanup()


def main():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        asyncio.run(run(tmp))
    print("WEB CROP SELFTEST OK (%d checks)" % N)


if __name__ == "__main__":
    main()