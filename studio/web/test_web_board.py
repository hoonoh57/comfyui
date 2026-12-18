"""Web promote and storyboard self test (roadmap W0 part 4). Temp data folder only.
python studio/web/test_web_board.py"""
import asyncio
import json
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

    def mk(tag, done, seed):
        iid = it.add("P", "S01", "keyframe", "r", {"prompt": "p", "params": {"batch": tag},
                                                   "refs": [{"slot": 1, "asset_id": "@char:minho@v1"}]}, seed)
        if done:
            f = data / "items" / "P" / "S01" / ("%d.png" % iid)
            f.parent.mkdir(parents=True, exist_ok=True)
            Image.new("RGB", (32, 32), (9, 9, 9)).save(f)
            it.update(iid, status="done", file="items/P/S01/%d.png" % iid, seconds=2.0)
        else:
            it.update(iid, status="failed", error="boom")
        return iid
    i1 = mk("L1:E1", True, 11)
    i2 = mk("L1:E2", False, 12)
    it.close()
    (data / "s1").mkdir()
    story = {"id": "L1", "title": "시험 이야기", "project": "P", "shot": "S01",
             "entries": [{"id": "E1", "group": "g1", "desc": "첫 장면", "script": "대사", "seed": 11},
                         {"id": "E2", "group": "g2", "seed": 12}]}
    (data / "s1" / "story.json").write_text(json.dumps(story, ensure_ascii=False), encoding="utf-8")
    (data / "s1" / "not_list.json").write_text('{"a": 1}', encoding="utf-8")
    runner = web.AppRunner(make_app(data))
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    base = "http://127.0.0.1:%d" % site._server.sockets[0].getsockname()[1]
    key = "data:s1/story.json"
    try:
        async with ClientSession() as s:
            async with s.get(base + "/") as q:
                check('data-t="board"' in await q.text(), "index has board tab")
            async with s.get(base + "/api/boards") as q:
                bl = {b["key"]: b for b in await q.json()}
            check(key in bl and bl[key]["title"] == "시험 이야기" and bl[key]["count"] == 2
                  and bl[key]["groups"] == ["g1", "g2"], "board list has story")
            check("data:s1/not_list.json" not in bl, "non list json skipped")
            async with s.get(base + "/api/board", params={"key": key}) as q:
                b = await q.json()
            check(q.status == 200 and b["count"] == 2 and b["done"] == 1, "board done 1/2")
            check(b["cells"][0]["item"]["id"] == i1 and b["cells"][0]["desc"] == "첫 장면"
                  and b["cells"][0]["script"] == "대사", "board cell with item and text")
            check(b["cells"][1]["item"] is None, "failed entry shows as not generated")
            async with s.get(base + "/api/board", params={"key": key, "group": "g2"}) as q:
                b = await q.json()
            check(b["count"] == 1 and b["cells"][0]["name"] == "E2", "board group filter")
            async with s.get(base + "/api/board", params={"key": "data:none.json"}) as q:
                check(q.status == 404, "unknown board 404")
            u = base + "/api/items/%d/promote" % i1
            async with s.post(u, json={"asset_id": "@char:hero", "role": "full", "canon": "a hero"}) as q:
                r = await q.json()
            check(q.status == 200 and r["asset"]["id"] == "@char:hero@v1" and "promoted" in r["asset"]["tags"],
                  "promote ok")
            check(all("path" not in v for v in r["asset"]["views"]) and any("not selected" in w for w in r["warnings"]),
                  "promote: no local path, not-selected warning")
            async with s.get(base + "/api/assets") as q:
                check("@char:hero@v1" in [x["id"] for x in await q.json()], "promoted asset in list")
            async with s.post(u, json={"asset_id": "@char:hero"}) as q:
                check(q.status == 400, "promote same name 400")
            async with s.post(base + "/api/items/%d/promote" % i2, json={"asset_id": "@char:x2"}) as q:
                check(q.status == 400, "promote failed item 400")
            async with s.post(base + "/api/items/99999/promote", json={"asset_id": "@char:x3"}) as q:
                check(q.status == 404, "promote missing item 404")
            async with s.post(u, json={"asset_id": "hero"}) as q:
                check(q.status == 400, "promote bad id 400")
            async with s.post(u, json={"asset_id": "@char:x4", "role": "xx"}) as q:
                check(q.status == 400, "promote bad role 400")
            async with s.post(u, json={}) as q:
                check(q.status == 400, "promote no asset_id 400")
    finally:
        await runner.cleanup()


def main():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        asyncio.run(run(tmp))
    print("WEB BOARD SELFTEST OK (%d checks)" % N)


if __name__ == "__main__":
    main()