"""StrataStudio web screen (roadmap W0). The screen calls only this app API; engines stay behind it.
Run: python studio/web/server.py [--data DIR] [--port 8199], then open http://127.0.0.1:8199"""
import argparse
import sys
from pathlib import Path

from aiohttp import web

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from studio.registry import AssetError, Registry, default_data_dir  # noqa: E402

STATIC = Path(__file__).resolve().parent / "static"
FILE_ROOTS = ("assets", "items")  # only these data folders are served to the browser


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
            return web.json_response({"errors": [str(e)]}, status=400)
        finally:
            reg.close()
        for a in res:
            for v in a["views"]:
                v.pop("path", None)  # the browser uses /files/<file>, not local paths
        return web.json_response(res)

    async def files(request):
        p = (data / request.match_info["rel"]).resolve()
        if not p.is_file() or not any((data / r) in p.parents for r in FILE_ROOTS):
            raise web.HTTPNotFound()
        return web.FileResponse(p)

    app.router.add_get("/", index)
    app.router.add_get("/api/assets", assets)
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