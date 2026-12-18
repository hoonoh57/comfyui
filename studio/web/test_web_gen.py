"""Web generation self test (roadmap W0 part 3). Temp data folder and a fake ComfyUI only.
python studio/web/test_web_gen.py"""
import asyncio
import io
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from aiohttp import ClientSession, web  # noqa: E402
from PIL import Image  # noqa: E402
from studio import executor  # noqa: E402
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


def png(color):
    b = io.BytesIO()
    Image.new("RGB", (64, 48), color).save(b, format="PNG")
    return b.getvalue()


class FakeComfy:
    def __init__(self, outs):
        self.outs, self.alive, self.queued = outs, True, []

    def _req(self, path, data=None, headers=None):
        if not self.alive:
            raise OSError("connection refused")
        return b"{}"

    def upload(self, name, data, subfolder="studio"):
        return "studio/" + name

    def queue(self, wf, client_id):
        self.queued.append(wf)
        return "p%d" % len(self.queued)

    def wait(self, prompt_id, timeout=1800, poll=2.0):
        return {"outputs": {str(n): {"images": [{"filename": "o.png"}]} for n in self.outs}}

    def view(self, info):
        return png((200, 10, 10))


async def wait_job(s, base):
    j = {}
    for _ in range(150):
        async with s.get(base + "/api/job") as q:
            j = await q.json()
        if not j.get("running"):
            return j
        await asyncio.sleep(0.2)
    return j


async def run(tmp):
    t = Path(tmp)
    a, b = t / "a.png", t / "b.png"
    a.write_bytes(png((10, 200, 10)))
    b.write_bytes(png((10, 10, 200)))
    data = t / "data"
    reg = Registry(data)
    reg.create("@char:minho", [("face", str(a))], "a man")
    reg.create("@place:lab", [("full", str(b))], "a lab")
    doc = {"project": {"id": "P", "cast": ["@char:minho"], "place": "@place:lab",
                       "take": {"recipe": "keyframe_qwen21", "seed": 1234}},
           "scenes": [{"id": "SC1", "shots": [{"id": "S01", "chars": ["minho"], "action": "he stands"}]}]}
    reg.save_project("P", doc)
    reg.close()
    rec, _ = executor.load("keyframe_qwen21")
    fake = FakeComfy([o["node_id"] for o in rec.get("outputs") or []])
    runner = web.AppRunner(make_app(data, client_factory=lambda url: fake))
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    base = "http://127.0.0.1:%d" % site._server.sockets[0].getsockname()[1]
    try:
        async with ClientSession() as s:
            async with s.get(base + "/") as q:
                check('data-t="gen"' in await q.text(), "index has gen tab")
            async with s.get(base + "/api/projects") as q:
                check(await q.json() == [{"id": "P", "shots": [{"id": "S01", "scene": "SC1"}]}], "project list")
            async with s.get(base + "/api/recipes") as q:
                check(any(r["name"] == "keyframe_qwen21" for r in await q.json()), "recipe list")
            async with s.post(base + "/api/compile", json={"project": "P", "shot": "S01", "take": {}}) as q:
                r = await q.json()
                check(q.status == 200 and r["refs_source"] == "auto" and r["refs"] and r["auto_prompt"],
                      "compile auto")
            manual = {"prompt": "my prompt", "refs": ["@char:minho", {"sheet": ["@char:minho", "@place:lab"]}]}
            async with s.post(base + "/api/compile", json={"project": "P", "shot": "S01", "take": manual}) as q:
                r = await q.json()
                check(q.status == 200 and r["prompt"] == "my prompt" and r["prompt_source"] == "manual",
                      "compile manual prompt")
                check(r["refs"] == ["@char:minho@v1", ["@char:minho@v1", "@place:lab@v1"]], "compile manual refs")
            async with s.post(base + "/api/compile", json={"project": "P", "shot": "NOPE"}) as q:
                check(q.status == 400 and (await q.json())["errors"], "compile bad shot 400")
            async with s.post(base + "/api/compile", json={"project": "P", "shot": "S01", "take": "x"}) as q:
                check(q.status == 400, "compile bad take 400")
            async with s.get(base + "/api/comfy") as q:
                check((await q.json())["alive"] is True, "comfy alive")
            body = {"project": "P", "shot": "S01", "take": {"seed": 100, "prompt": "p1"}, "count": 2}
            async with s.post(base + "/api/run", json=body) as q:
                check(q.status == 200 and (await q.json())["started"] is True, "run started")
            j = await wait_job(s, base)
            check(not j["running"] and j["error"] is None and len(j["done"]) == 2, "job done 2")
            async with s.get(base + "/api/items?project=P&shot=S01") as q:
                its = await q.json()
            check(sorted(x["seed"] for x in its) == [100, 101] and all(x["status"] == "done" for x in its),
                  "items done, seeds 100 and 101")
            check(all((data / x["file"]).is_file() for x in its) and len(fake.queued) == 2, "item files saved")
            check(all(x["prompt"] == "p1" for x in its), "manual prompt kept in item")
            async with s.post(base + "/api/run", json=dict(body, count=9)) as q:
                check(q.status == 400, "count over 8 400")
            async with s.post(base + "/api/run", json=dict(body, shot="NOPE")) as q:
                check(q.status == 400, "run bad shot 400")
            async with s.post(base + "/api/run", json=dict(body, take={"seed": -1})) as q:
                check(q.status == 400, "run bad seed 400")
            async with s.post(base + "/api/run", json={"project": "P", "shot": "S01", "take": {"prompt": "p2"},
                                                      "count": 3}) as q:
                check(q.status == 200, "run without seed started")
            j = await wait_job(s, base)
            check(not j["error"] and len(j["done"]) == 3, "job done 3")
            async with s.get(base + "/api/items?project=P&shot=S01") as q:
                sd = {x["seed"] for x in await q.json() if x["id"] in j["done"]}
            check(len(sd) == 3 and 1234 not in sd, "empty seed: a different random seed per image, not the project seed")
            reg2 = Registry(data)
            reg2.save_project("P2", {"project": {"id": "P2", "cast": ["@char:minho"], "place": "@place:lab"},
                                     "scenes": [{"id": "SC1", "shots": [{"id": "S01", "chars": ["minho"], "action": "x"}]}]})
            reg2.close()
            nq = len(fake.queued)
            async with s.post(base + "/api/run", json={"project": "P2", "shot": "S01", "take": {"prompt": "p"}}) as q:
                check(q.status == 400 and len(fake.queued) == nq, "run without recipe: 400 before start")
            fake.alive = False
            async with s.post(base + "/api/run", json=body) as q:
                check(q.status == 503, "comfy down 503")
            async with s.get(base + "/api/comfy") as q:
                check((await q.json())["alive"] is False, "comfy down status")
    finally:
        await runner.cleanup()


def main():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        asyncio.run(run(tmp))
    print("WEB GEN SELFTEST OK (%d checks)" % N)


if __name__ == "__main__":
    main()