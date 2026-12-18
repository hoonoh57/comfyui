"""StrataStudio web screen (roadmap W0). The screen calls only this app API; engines stay behind it.
Run: python studio/web/server.py [--data DIR] [--port 8199], then open http://127.0.0.1:8199"""
import argparse
import json
import sys
from pathlib import Path

from aiohttp import web

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from studio.executor import ExecError, Items  # noqa: E402
from studio.registry import AssetError, Registry, default_data_dir  # noqa: E402

STATIC = Path(__file__).resolve().parent / "static"
FILE_ROOTS = ("assets", "items")  # only these data folders are served to the browser
ITEM_KEYS = ("id", "project", "shot", "kind", "recipe", "seed", "status", "file", "seconds",
             "selected", "note", "error", "created")


def item_view(x):
    d = {k: x.get(k) for k in ITEM_KEYS}
    c = x.get("compiled") or {}
    d["prompt"] = c.get("prompt") or ""
    d["refs"] = [r.get("asset_id") or [s.get("asset_id") for s in r.get("sheet") or []]
                 for r in c.get("refs") or []]
    d["quality"] = c.get("quality")
    return d


def bad(msg, status=400):
    return web.json_response({"errors": [msg]}, status=status)


def make_app(data_dir=None):
    app = web.Application()
    data = Path(data_dir or default_data_dir()).resolve()
    app["data"] = data

    async def index(request):
        return web.FileResponse(STATIC / "index.html")

    async def assets(request):
        reg = Registry(data)
        try:
            res = reg.list_assets(request.query.get("kind") or None, request.query.get("all") == "1")
        except AssetError as e:
            return bad(str(e))
        finally:
            reg.close()
        for a in res:
            for v in a["views"]:
                v.pop("path", None)  # the browser uses /files/<file>, not local paths
        return web.json_response(res)

    async def items(request):
        it = Items(data)
        try:
            res = it.list_items(request.query.get("project") or None, request.query.get("shot") or None)
        finally:
            it.close()
        return web.json_response([item_view(x) for x in res])

    async def item_patch(request):
        iid = int(request.match_info["id"])
        try:
            body = await request.json()
        except ValueError:
            return bad("body must be JSON")
        if not isinstance(body, dict):
            return bad("body must be a JSON object")
        kw = {}
        if "note" in body:
            if not isinstance(body["note"], str):
                return bad("note must be text")
            kw["note"] = body["note"]
        if "selected" in body:
            if body["selected"] not in (True, False):
                return bad("selected must be true or false")
            kw["selected"] = 1 if body["selected"] else 0
        if not kw:
            return bad("nothing to change (note, selected)")
        it = Items(data)
        try:
            try:
                it.get(iid)
            except ExecError as e:
                return bad(str(e), 404)
            it.update(iid, **kw)
            res = item_view(it.get(iid))
        finally:
            it.close()
        return web.json_response(res)

    async def files(request):
        p = (data / request.match_info["rel"]).resolve()
        if not p.is_file() or not any((data / r) in p.parents for r in FILE_ROOTS):
            raise web.HTTPNotFound()
        return web.FileResponse(p)

    app.router.add_get("/", index)
    app.router.add_get("/api/assets", assets)
    app.router.add_get("/api/items", items)
    app.router.add_patch(r"/api/items/{id:\d+}", item_patch)
    app.router.add_get("/files/{rel:.+}", files)
    return app


def main(argv=None):
    ap = argparse.ArgumentParser(prog="studio-web")
    ap.add_argument("--data", help="data dir (default: STUDIO_DATA or E:\\video\\studio_data)")
    ap.add_argument("--port", type=int, default=8199)
    args = ap.parse_args(argv)
    print("StrataStudio web: http://127.0.0.1:%d (close this window to stop)" % args.port)
    web.run_app(make_app(args.data), host="127.0.0.1", port=args.port, print=None)


if __name__ == "__main__":
    main()