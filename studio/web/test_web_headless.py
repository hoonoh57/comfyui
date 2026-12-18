"""Headless generation self test (roadmap E1). Temp data, fake engine runner, fake ComfyUI status.
python studio/web/test_web_headless.py"""
import asyncio, io, json, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from aiohttp import ClientSession, web  # noqa: E402
from PIL import Image  # noqa: E402
from studio.registry import Registry  # noqa: E402
from studio.web.server import ENGINES, make_app  # noqa: E402
N = 0
def check(cond, msg):
    global N
    if not cond:
        print("FAIL", msg); sys.exit(1)
    N += 1; print("PASS %d %s" % (N, msg))
def png(color):
    b = io.BytesIO(); Image.new("RGB", (64, 48), color).save(b, format="PNG"); return b.getvalue()
class Comfy:
    alive = False
    def _req(self, path, data=None, headers=None):
        if not self.alive:
            raise OSError("connection refused")
        return b"{}"
class Engine:
    def __init__(self):
        self.calls, self.fail = [], False
    def __call__(self, script, out, wfs, on_line, timeout):
        wfs = [Path(w) for w in wfs]; self.calls.append((Path(script), wfs)); Path(out).mkdir(parents=True, exist_ok=True)
        for line in ("[stage1_encode] start", "[stage2_sample] start", "  sampled 1/%d seed 1 (1.0s)" % len(wfs), "[stage3_decode] start"):
            on_line(line)
        if self.fail:
            return {"ok": False, "error": "RuntimeError: boom"}
        files = []
        for i, w in enumerate(wfs):
            f = Path(out) / ("%02d.png" % (i + 1)); f.write_bytes(png((40 * i, 10, 10))); files.append(str(f))
        return {"ok": True, "files": files}
def seeds_of(p):
    wf = json.loads(p.read_text(encoding="utf-8"))
    return [n["inputs"]["seed"] for n in wf.values() if n.get("class_type") == "KSampler"]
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
    t = Path(tmp); a, b = t / "a.png", t / "b.png"
    a.write_bytes(png((10, 200, 10))); b.write_bytes(png((10, 10, 200)))
    data = t / "data"; reg = Registry(data)
    reg.create("@char:minho", [("face", str(a))], "a man"); reg.create("@place:lab", [("full", str(b))], "a lab")
    reg.save_project("P", {"project": {"id": "P", "cast": ["@char:minho"], "place": "@place:lab",
                                       "take": {"recipe": "keyframe_qwen21", "seed": 1234}},
                           "scenes": [{"id": "SC1", "shots": [{"id": "S01", "chars": ["minho"], "action": "he stands"}]}]})
    reg.close()
    comfy, eng = Comfy(), Engine()
    app = make_app(data, client_factory=lambda url: comfy, engine="headless", engine_runner=eng)
    runner = web.AppRunner(app); await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0); await site.start()
    base = "http://127.0.0.1:%d" % site._server.sockets[0].getsockname()[1]
    try:
        async with ClientSession() as s:
            check(ENGINES["keyframe_qwen21"].is_file(), "staged_qwen21.py present")
            async with s.get(base + "/api/comfy") as q:
                r = await q.json(); check(r["engine"] == "headless" and r["alive"] is False, "status shows headless")
            body = {"project": "P", "shot": "S01", "take": {"seed": 100, "prompt": "p1"}, "count": 2}
            async with s.post(base + "/api/run", json=body) as q:
                check(q.status == 200, "headless run started")
            j = await wait_job(s, base)
            check(not j["running"] and j["error"] is None and len(j["done"]) == 2, "job done 2")
            check(len(eng.calls) == 1 and len(eng.calls[0][1]) == 2, "one engine process for 2 images")
            check(eng.calls[0][0] == ENGINES["keyframe_qwen21"], "engine script for keyframe_qwen21")
            check(sorted(seeds_of(w)[0] for w in eng.calls[0][1]) == [100, 101], "workflow seeds 100 and 101")
            async with s.get(base + "/api/items?project=P&shot=S01") as q:
                its = await q.json()
            check(sorted(x["seed"] for x in its) == [100, 101] and all(x["status"] == "done" for x in its), "items done")
            check(all((data / x["file"]).is_file() for x in its) and all(x["prompt"] == "p1" for x in its), "files and prompt kept")
            async with s.post(base + "/api/run", json={"project": "P", "shot": "S01", "take": {"prompt": "p2"}, "count": 3}) as q:
                check(q.status == 200, "run without seed started")
            j = await wait_job(s, base)
            check(not j["error"] and len(j["done"]) == 3 and len(eng.calls) == 2, "job done 3")
            async with s.get(base + "/api/items?project=P&shot=S01") as q:
                sd = {x["seed"] for x in await q.json() if x["id"] in j["done"]}
            check(len(sd) == 3 and 1234 not in sd, "empty seed: random seed per image")
            comfy.alive = True
            async with s.post(base + "/api/run", json=body) as q:
                check(q.status == 409 and len(eng.calls) == 2, "ComfyUI running: 409, engine not started")
            comfy.alive = False
            vb = {"project": "P", "shot": "S01", "take": {"seed": 5, "prompt": "base"}, "count": 2, "variants": ["V1", "V2"]}
            async with s.post(base + "/api/run", json=vb) as q:
                check(q.status == 200, "run with variants started")
            j = await wait_job(s, base)
            async with s.get(base + "/api/items?project=P&shot=S01") as q:
                ps = sorted(x["prompt"] for x in await q.json() if x["id"] in j["done"])
            check(ps == ["base V1", "base V2"], "variants appended per image")
            async with s.post(base + "/api/run", json=dict(body, variants="x")) as q:
                check(q.status == 400, "bad variants 400")
            comfy.alive = False; eng.fail = True
            async with s.post(base + "/api/run", json=body) as q:
                check(q.status == 200, "failing engine run started")
            j = await wait_job(s, base)
            check(bool(j["error"]) and "engine failed" in j["error"] and not j["done"], "engine failure reported")
            async with s.get(base + "/api/items?project=P&shot=S01") as q:
                check(sum(1 for x in await q.json() if x["status"] == "failed") == 2, "failed items marked failed")
            app["engines"].pop("keyframe_qwen21")
            async with s.post(base + "/api/run", json=body) as q:
                check(q.status == 400 and "no headless engine" in (await q.json())["errors"][0], "recipe without engine: 400")
    finally:
        await runner.cleanup()
def main():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        asyncio.run(run(tmp))
    print("WEB HEADLESS SELFTEST OK (%d checks)" % N)
if __name__ == "__main__":
    main()