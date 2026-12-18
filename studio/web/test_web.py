"""Web screen self test (roadmap W0). Uses a temp data folder only. python studio/web/test_web.py"""
import asyncio
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from aiohttp import ClientSession, web  # noqa: E402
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
    img = Path(tmp) / "src.png"
    img.write_bytes(b"\x89PNG test bytes")
    data = Path(tmp) / "data"
    reg = Registry(data)
    reg.create("@char:minho", [("face", str(img))], "test canon", tags=["t1"])
    reg.create("@place:lab", [("full", str(img))])
    reg.add_version("@place:lab")
    reg.close()
    it = Items(data)
    c1 = {"prompt": "hello", "quality": "draft", "refs": [
        {"slot": 1, "asset_id": "@char:minho@v1"},
        {"slot": 2, "sheet": [{"asset_id": "@outfit:a@v1"}, {"asset_id": "@place:b@v1"}]}]}
    i1 = it.add("P", "S01", "keyframe", "r1", c1, 5)
    f1 = data / "items" / "P" / "S01" / ("%d.png" % i1)
    f1.parent.mkdir(parents=True)
    f1.write_bytes(b"\x89PNG item bytes")
    it.update(i1, status="done", file="items/P/S01/%d.png" % i1, seconds=1.5)
    i2 = it.add("P", "S02", "keyframe", "r1", {"prompt": "x", "refs": []}, 6)
    it.update(i2, status="failed", error="boom")
    i3 = it.add("Q", "S01", "keyframe", "r1", {"prompt": "y", "refs": []}, 7)
    it.close()
    runner = web.AppRunner(make_app(data))
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    base = "http://127.0.0.1:%d" % site._server.sockets[0].getsockname()[1]
    try:
        async with ClientSession() as s:
            async with s.get(base + "/") as q:
                t = await q.text()
                check(q.status == 200 and "StrataStudio" in t, "index page")
                check('data-t="items"' in t, "index has items tab")
            async with s.get(base + "/api/assets") as q:
                a = await q.json()
                check(q.status == 200 and [x["id"] for x in a] == ["@char:minho@v1", "@place:lab@v2"],
                      "asset list latest versions")
            check(all("path" not in v for x in a for v in x["views"]), "no local path in api")
            check(a[0]["canon"] == "test canon" and a[0]["tags"] == ["t1"], "canon and tags")
            async with s.get(base + "/api/assets?all=1") as q:
                check(len(await q.json()) == 3, "all versions")
            async with s.get(base + "/api/assets?kind=place") as q:
                check([x["id"] for x in await q.json()] == ["@place:lab@v2"], "kind filter")
            async with s.get(base + "/api/assets?kind=bad") as q:
                check(q.status == 400 and "errors" in await q.json(), "bad kind 400")
            async with s.get(base + "/files/" + a[0]["views"][0]["file"]) as q:
                check(q.status == 200 and await q.read() == img.read_bytes(), "view image served")
            async with s.get(base + "/files/studio.db") as q:
                check(q.status == 404, "db file not served")
            async with s.get(base + "/files/assets/char/none.png") as q:
                check(q.status == 404, "missing file 404")
            async with s.get(base + "/api/items") as q:
                b = await q.json()
                check(q.status == 200 and [x["id"] for x in b] == [i1, i2, i3], "item list")
            check("compiled" not in b[0] and b[0]["prompt"] == "hello" and b[0]["quality"] == "draft",
                  "item view: prompt and quality, no compiled")
            check(b[0]["refs"] == ["@char:minho@v1", ["@outfit:a@v1", "@place:b@v1"]], "item refs with sheet")
            check(b[1]["status"] == "failed" and b[1]["error"] == "boom", "failed item keeps error")
            async with s.get(base + "/api/items?project=P") as q:
                check([x["id"] for x in await q.json()] == [i1, i2], "item project filter")
            async with s.get(base + "/api/items?project=P&shot=S02") as q:
                check([x["id"] for x in await q.json()] == [i2], "item project and shot filter")
            async with s.get(base + "/files/" + b[0]["file"]) as q:
                check(q.status == 200 and await q.read() == f1.read_bytes(), "item image served")
            u = base + "/api/items/%d" % i1
            async with s.patch(u, json={"note": "얼굴 좋음"}) as q:
                check(q.status == 200 and (await q.json())["note"] == "얼굴 좋음", "patch note")
            async with s.patch(u, json={"selected": True}) as q:
                r = await q.json()
                check(q.status == 200 and r["selected"] is True and r["note"] == "얼굴 좋음", "patch selected")
            async with s.get(base + "/api/items?project=P&shot=S01") as q:
                r = (await q.json())[0]
                check(r["selected"] is True and r["note"] == "얼굴 좋음", "patch saved")
            async with s.patch(u, json={}) as q:
                check(q.status == 400, "empty patch 400")
            async with s.patch(u, json={"selected": 2}) as q:
                check(q.status == 400, "bad selected 400")
            async with s.patch(u, json={"note": 5}) as q:
                check(q.status == 400, "bad note 400")
            async with s.patch(u, data="{bad", headers={"Content-Type": "application/json"}) as q:
                check(q.status == 400, "bad json 400")
            async with s.patch(base + "/api/items/99999", json={"note": "a"}) as q:
                check(q.status == 404, "missing item 404")
    finally:
        await runner.cleanup()


def main():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        asyncio.run(run(tmp))
    print("WEB SELFTEST OK (%d checks)" % N)


if __name__ == "__main__":
    main()