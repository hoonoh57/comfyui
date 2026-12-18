"""Web screen self test (roadmap W0). Uses a temp data folder only. python studio/web/test_web.py"""
import asyncio
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from aiohttp import ClientSession, web  # noqa: E402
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
    runner = web.AppRunner(make_app(data))
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    base = "http://127.0.0.1:%d" % site._server.sockets[0].getsockname()[1]
    try:
        async with ClientSession() as s:
            async with s.get(base + "/") as q:
                check(q.status == 200 and "StrataStudio" in await q.text(), "index page")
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
    finally:
        await runner.cleanup()


def main():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        asyncio.run(run(tmp))
    print("WEB SELFTEST OK (%d checks)" % N)


if __name__ == "__main__":
    main()