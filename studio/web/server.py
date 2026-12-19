"""StrataStudio web screen (roadmap W0 + W1). The screen calls only this app API; engines stay behind it.
Run: python studio/web/server.py [--data DIR] [--port 8199] [--comfy URL], then open http://127.0.0.1:8199
Generation: --engine headless (default, E1: a studio/engine staged engine runs only while generating; close ComfyUI)
or --engine comfy (W0 part 3: ComfyUI server via executor)."""
import argparse
import asyncio
import json
import os
import random
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from aiohttp import web

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from studio import executor  # noqa: E402
from studio import batch as batchmod  # noqa: E402
from studio.executor import ComfyClient, ExecError, Items  # noqa: E402
from studio.promote import promote_ex  # noqa: E402
from studio.recipes import RECIPE_ROOT  # noqa: E402
from studio.registry import AssetError, Registry, default_data_dir  # noqa: E402
from studio.vml import VmlError, compile_shot  # noqa: E402
from studio.workspace import GENRE_PROFILES, Workspace, WorkspaceError  # noqa: E402

STATIC = Path(__file__).resolve().parent / "static"
FILE_ROOTS = ("assets", "items", "projects")  # only these data folders are served to the browser
ITEM_KEYS = ("id", "project", "shot", "kind", "recipe", "seed", "status", "file", "seconds",
             "selected", "note", "error", "created")
TAKE_KEYS = ("recipe", "refs", "prompt", "prompt_append", "seed", "quality")
MAX_COUNT = 8
REPO_LISTS = Path(__file__).resolve().parents[1] / "tests"
ENGINE_DIR = Path(__file__).resolve().parents[1] / "engine"
ENGINES = {"keyframe_qwen21": ENGINE_DIR / "staged_qwen21.py"}  # recipe -> headless staged engine (E1)


def run_engine_proc(script, out, wfs, on_line, timeout):
    """Run a staged engine as a child process (all memory is freed when it exits). Returns its report.json."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
    cmd = [sys.executable, str(script), str(out)] + [str(w) for w in wfs]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                         errors="replace", env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    timer = threading.Timer(timeout, p.kill)
    timer.start()
    try:
        with open(out / "engine.log", "w", encoding="utf-8") as log:
            for line in p.stdout:
                log.write(line)
                log.flush()
                on_line(line.rstrip("\n"))
        p.wait()
    finally:
        timer.cancel()
    rp = out / "report.json"
    if rp.is_file():
        return json.loads(rp.read_text(encoding="utf-8"))
    return {"ok": False, "error": "engine exit %s without report (log %s)" % (p.returncode, out / "engine.log")}


def find_lists(data):
    """Batch list files the board can show: data dir *.json, */*.json and repo studio/tests/*.json."""
    cands = [("data", p, p.relative_to(data).as_posix()) for p in sorted(data.glob("*.json"))]
    cands += [("data", p, p.relative_to(data).as_posix()) for p in sorted(data.glob("*/*.json"))]
    cands += [("repo", p, "tests/" + p.name) for p in sorted(REPO_LISTS.glob("*.json"))]
    out = {}
    for where, p, rel in cands:
        try:
            doc = batchmod.load_list(p)
        except Exception:
            continue
        out["%s:%s" % (where, rel)] = (p, doc)
    return out


def ref_ids(refs):
    return [r.get("asset_id") or [s.get("asset_id") for s in r.get("sheet") or []] for r in refs or []]


def item_view(x):
    d = {k: x.get(k) for k in ITEM_KEYS}
    c = x.get("compiled") or {}
    d["prompt"] = c.get("prompt") or ""
    d["refs"] = ref_ids(c.get("refs"))
    d["quality"] = c.get("quality")
    return d


def bad(msg, status=400):
    return web.json_response({"errors": [msg]}, status=status)


def vml_bad(e):
    return web.json_response({"errors": e.errors, "warnings": e.warnings}, status=400)


async def read_json(request):
    try:
        body = await request.json()
    except ValueError:
        return None, bad("body must be JSON")
    if not isinstance(body, dict):
        return None, bad("body must be a JSON object")
    return body, None


def take_of(body):
    t = body.get("take")
    if t is None:
        t = {}
    if not isinstance(t, dict):
        raise ValueError("take must be a JSON object")
    t = {k: v for k, v in t.items() if k in TAKE_KEYS}
    s = t.get("seed")
    if "seed" in t and (isinstance(s, bool) or not isinstance(s, int) or s < 0):
        raise ValueError("seed must be a non-negative integer")
    return t


def project_shot(body):
    p, s = body.get("project"), body.get("shot")
    if not (isinstance(p, str) and p and isinstance(s, str) and s):
        raise ValueError("project and shot are required")
    return p, s


def alive(client):
    try:
        client._req("/system_stats")
        return True
    except Exception:
        return False


def list_projects(data):
    reg = Registry(data)
    try:
        out = []
        for (pid,) in reg.db.execute("SELECT id FROM project ORDER BY id").fetchall():
            doc = reg.load_project(pid)
            shots = [{"id": sh.get("id"), "scene": sc.get("id")}
                     for sc in doc.get("scenes") or [] if isinstance(sc, dict)
                     for sh in sc.get("shots") or [] if isinstance(sh, dict)]
            out.append({"id": pid, "shots": shots})
        return out
    finally:
        reg.close()


def list_recipes():
    out = []
    for p in sorted(Path(RECIPE_ROOT).glob("*/*/recipe.json")):
        r = json.loads(p.read_text(encoding="utf-8-sig"))
        out.append({"name": p.parent.name, "group": p.parent.parent.name, "max_refs": r.get("max_refs"),
                    "max_refs_limit": r.get("max_refs_limit"), "presets": sorted((r.get("presets") or {}).keys())})
    return out


def vary(take, variants, i):
    """Variant line i (repeating) goes after the prompt, so each image gets a different scene to choose from."""
    t = dict(take)
    if variants:
        v = variants[i % len(variants)]
        if t.get("prompt"):
            t["prompt"] = t["prompt"].rstrip() + " " + v
        else:
            t["prompt_append"] = ((t.get("prompt_append") or "") + " " + v).strip()
    return t


def make_app(data_dir=None, client_factory=None, comfy="http://127.0.0.1:8188", timeout=1800, engine="comfy",
             engine_runner=None, engines=None):
    app = web.Application()
    data = Path(data_dir or default_data_dir()).resolve()
    app["data"] = data
    app["comfy"] = comfy
    app["timeout"] = timeout
    app["client_factory"] = client_factory or (lambda url: ComfyClient(url))
    app["engine"] = engine
    app["engine_runner"] = engine_runner or run_engine_proc
    app["engines"] = dict(ENGINES) if engines is None else engines
    job = {"running": False, "project": None, "shot": None, "count": 0, "index": 0, "done": [], "error": None,
           "phase": "", "engine": engine}
    app["job"] = job

    def do_compile(project, shot, take):
        reg = Registry(data)
        try:
            return compile_shot(reg.load_project(project), shot, reg, take or None)
        finally:
            reg.close()

    def work(project, shot, take, count, client, variants=None):
        reg = None
        try:
            reg = Registry(data)
            for i in range(count):
                t = vary(take, variants, i)
                if "seed" in take:
                    t["seed"] = take["seed"] + i
                else:
                    t["seed"] = random.randrange(1, 2 ** 48)
                job["index"] = i
                try:
                    r = executor.run_take(reg, project, shot, t or None, client=client, timeout=app["timeout"])
                except Exception as e:
                    job["error"] = ("%s: %s" % (type(e).__name__, e))[:2000]
                    break
                job["done"].append(r["id"])
        except Exception as e:
            job["error"] = ("%s: %s" % (type(e).__name__, e))[:2000]
        finally:
            if reg:
                reg.close()
            job["running"] = False

    def work_headless(project, shot, take, count, recipe, script, variants=None):
        """E1: dry-run workflow_api.json per image, then one staged engine process makes all images."""
        reg = it = None
        iids = []
        try:
            reg = Registry(data)
            it = Items(data)
            jobdir = data / "engine_jobs" / ("%s_%04d" % (time.strftime("%Y%m%d_%H%M%S"), random.randrange(10000)))
            wfs = []
            job["phase"] = "준비"
            for i in range(count):
                t = vary(take, variants, i)
                if "seed" in take:
                    t["seed"] = take["seed"] + i
                else:
                    t["seed"] = random.randrange(1, 2 ** 48)
                d = jobdir / ("%02d" % (i + 1))
                r = executor.run_take(reg, project, shot, t, dry_run=True, out_dir=d)
                comp = json.loads((d / "compiled.json").read_text(encoding="utf-8"))
                iid = it.add(project, shot, "keyframe", r["recipe"], comp, r["seed"])
                it.update(iid, status="running")
                iids.append(iid)
                wfs.append(d / "workflow_api.json")

            def on_line(line):
                s = line.strip()
                if s.startswith("[stage1_encode] start"):
                    job["phase"] = "글 변환(모델 올리는 중)"
                elif s.startswith("[stage2_sample] start"):
                    job["phase"] = "그리는 중"
                elif s.startswith("[stage3_decode] start"):
                    job["phase"] = "저장 중"
                elif s.startswith("sampled "):
                    try:
                        job["index"] = min(int(s.split()[1].split("/")[0]), count - 1)
                    except ValueError:
                        pass
            job["phase"] = "엔진 시작"
            t0 = time.time()
            rep = app["engine_runner"](script, jobdir / "out", wfs, on_line, app["timeout"])
            files = rep.get("files") or []
            if not rep.get("ok") or len(files) != len(iids):
                raise ExecError("engine failed: %s (log %s)" % (rep.get("error") or rep.get("stop") or "no images",
                                                                jobdir / "out" / "engine.log"))
            per = round((time.time() - t0) / len(iids), 2)
            for iid, f in zip(iids, files):
                dst = data / "items" / project / shot / ("%d.png" % iid)
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(f, dst)
                it.update(iid, status="done", file=dst.relative_to(data).as_posix(), seconds=per)
                job["done"].append(iid)
        except Exception as e:
            msg = ("%s: %s" % (type(e).__name__, e))[:2000]
            job["error"] = msg
            if it:
                for iid in iids:
                    if iid not in job["done"]:
                        try:
                            it.update(iid, status="failed", error=msg)
                        except Exception:
                            pass
        finally:
            for x in (it, reg):
                if x:
                    x.close()
            job["phase"] = ""
            job["running"] = False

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
                v.pop("path", None)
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
        body, err = await read_json(request)
        if err:
            return err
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

    async def projects(request):
        return web.json_response(list_projects(data))

    async def recipes(request):
        return web.json_response(list_recipes())

    async def compile_(request):
        body, err = await read_json(request)
        if err:
            return err
        try:
            project, shot = project_shot(body)
            res = do_compile(project, shot, take_of(body))
        except VmlError as e:
            return vml_bad(e)
        except (AssetError, ValueError) as e:
            return bad(str(e))
        return web.json_response({"recipe": res.get("recipe"), "refs": ref_ids(res["refs"]),
                                  "refs_source": res["refs_source"], "prompt": res["prompt"],
                                  "prompt_source": res["prompt_source"], "auto_prompt": res["auto_prompt"],
                                  "params": res["params"], "quality": res.get("quality"),
                                  "warnings": res["warnings"]})

    async def run(request):
        body, err = await read_json(request)
        if err:
            return err
        if job["running"]:
            return bad("already generating (%s / %s)" % (job["project"], job["shot"]), 409)
        count = body.get("count", 1)
        if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= MAX_COUNT:
            return bad("count must be 1..%d" % MAX_COUNT)
        variants = body.get("variants") or []
        if not isinstance(variants, list) or len(variants) > 20 or not all(
                isinstance(v, str) and 0 < len(v.strip()) <= 1000 for v in variants):
            return bad("variants must be a list of up to 20 non-empty texts")
        variants = [v.strip() for v in variants]
        try:
            project, shot = project_shot(body)
            take = take_of(body)
            comp = do_compile(project, shot, take)
        except VmlError as e:
            return vml_bad(e)
        except (AssetError, ValueError) as e:
            return bad(str(e))
        if not comp.get("recipe"):
            return bad("recipe not set: 레시피를 고르세요 (이 프로젝트에는 레시피 설정이 없습니다)")
        client = app["client_factory"](app["comfy"])
        up = await asyncio.get_running_loop().run_in_executor(None, alive, client)
        if app["engine"] == "headless":
            script = app["engines"].get(comp["recipe"])
            if not script:
                return bad("recipe %s has no headless engine yet (엔진이 있는 레시피: %s)"
                           % (comp["recipe"], ", ".join(sorted(app["engines"])) or "-"))
            if up:
                return bad("ComfyUI가 켜져 있습니다. 메모리가 부족해질 수 있으니 ComfyUI를 끄고 생성하세요 (%s)"
                           % app["comfy"], 409)
            fn, args = work_headless, (project, shot, take, count, comp["recipe"], script, variants)
        else:
            if not up:
                return bad("ComfyUI is not running at %s (start ComfyUI first)" % app["comfy"], 503)
            fn, args = work, (project, shot, take, count, client, variants)
        if job["running"]:
            return bad("already generating (%s / %s)" % (job["project"], job["shot"]), 409)
        job.update(running=True, project=project, shot=shot, count=count, index=0, done=[], error=None, phase="")
        threading.Thread(target=fn, args=args, daemon=True).start()
        return web.json_response({"started": True, "count": count})

    async def job_get(request):
        d = dict(job)
        d["done"] = list(job["done"])
        return web.json_response(d)

    async def comfy_get(request):
        client = app["client_factory"](app["comfy"])
        ok = await asyncio.get_running_loop().run_in_executor(None, alive, client)
        return web.json_response({"alive": ok, "url": app["comfy"], "engine": app["engine"]})

    async def item_promote(request):
        iid = int(request.match_info["id"])
        body, err = await read_json(request)
        if err:
            return err
        aid = body.get("asset_id")
        if not isinstance(aid, str) or not aid:
            return bad("asset_id is required (@kind:name)")
        role = body.get("role") or "full"
        canon = body.get("canon")
        if canon is not None and not isinstance(canon, str):
            return bad("canon must be text")
        it = Items(data)
        try:
            try:
                it.get(iid)
            except ExecError as e:
                return bad(str(e), 404)
        finally:
            it.close()
        reg = Registry(data)
        try:
            res = promote_ex(reg, iid, aid, role, canon or None, None, crop=body.get("crop"),
                             new_version=body.get("new_version") is True)
        except (AssetError, ExecError, OSError) as e:
            return bad(str(e))
        finally:
            reg.close()
        for v in res["asset"]["views"]:
            v.pop("path", None)
        return web.json_response(res)

    async def boards(request):
        out = []
        for key, (p, doc) in find_lists(data).items():
            out.append({"key": key, "id": doc["id"], "title": doc.get("title") or doc["id"],
                        "count": len(doc["_entries"]),
                        "groups": sorted({e.get("group") for e in doc["_entries"] if e.get("group")})})
        return web.json_response(out)

    async def board_get(request):
        key = request.query.get("key") or ""
        found = find_lists(data).get(key)
        if not found:
            return bad("list not found: %s" % key, 404)
        p, doc = found
        try:
            js = batchmod.jobs(doc, None, request.query.get("group") or None)
        except ValueError as e:
            return bad(str(e))
        reg = Registry(data)
        try:
            idx = batchmod.done_index(reg)
        finally:
            reg.close()
        cells = []
        for j in js:
            e = j["entry"]
            x = batchmod.find_done(idx, j)
            cells.append({"name": j["name"], "group": e.get("group"), "title": e.get("title"),
                          "heading": e.get("heading"), "desc": e.get("desc"), "goal": e.get("goal"),
                          "script": e.get("script"), "seed": j["seed"], "item": item_view(x) if x else None})
        return web.json_response({"key": key, "id": doc["id"], "title": doc.get("title") or doc["id"],
                                  "count": len(cells), "done": sum(1 for c in cells if c["item"]),
                                  "cells": cells})

    # ---------- W1: Project-scoped workspace API ----------
    async def ws_genres(request):
        return web.json_response(GENRE_PROFILES)

    async def ws_projects_get(request):
        ws = Workspace(data)
        try:
            ws.ensure_sample_project()
            return web.json_response(ws.list_projects())
        finally:
            ws.close()

    async def ws_projects_post(request):
        body, err = await read_json(request)
        if err:
            return err
        ws = Workspace(data)
        try:
            rec = ws.create_project(
                body.get("id"),
                body.get("title"),
                memo=body.get("memo") or "",
                genres=body.get("genres"),
                default_quality=body.get("default_quality") or "draft",
            )
            return web.json_response(rec, status=201)
        except WorkspaceError as e:
            return bad(str(e))
        finally:
            ws.close()

    async def ws_project_patch(request):
        pid = request.match_info["pid"]
        body, err = await read_json(request)
        if err:
            return err
        ws = Workspace(data)
        try:
            rec = ws.update_project(
                pid,
                title=body.get("title"),
                memo=body.get("memo"),
                genres=body.get("genres"),
                default_quality=body.get("default_quality"),
            )
            return web.json_response(rec)
        except WorkspaceError as e:
            return bad(str(e), 404 if "not found" in str(e) else 400)
        finally:
            ws.close()

    async def ws_project_delete(request):
        pid = request.match_info["pid"]
        ws = Workspace(data)
        try:
            return web.json_response(ws.delete_project(pid))
        except WorkspaceError as e:
            return bad(str(e), 404 if "not found" in str(e) else 400)
        finally:
            ws.close()

    async def ws_scenarios_get(request):
        pid = request.match_info["pid"]
        ws = Workspace(data)
        try:
            return web.json_response(ws.list_scenarios(pid))
        except WorkspaceError as e:
            return bad(str(e), 404)
        finally:
            ws.close()

    async def ws_scenarios_post(request):
        pid = request.match_info["pid"]
        body, err = await read_json(request)
        if err:
            return err
        ws = Workspace(data)
        try:
            rec = ws.create_scenario(
                pid,
                body.get("id"),
                body.get("title"),
                logline=body.get("logline") or "",
                world_memo=body.get("world_memo") or "",
            )
            return web.json_response(rec, status=201)
        except WorkspaceError as e:
            return bad(str(e), 404 if "project not found" in str(e) else 400)
        finally:
            ws.close()

    async def ws_scenario_patch(request):
        pid, sid = request.match_info["pid"], request.match_info["sid"]
        body, err = await read_json(request)
        if err:
            return err
        ws = Workspace(data)
        try:
            rec = ws.update_scenario(
                pid, sid,
                title=body.get("title"),
                logline=body.get("logline"),
                world_memo=body.get("world_memo"),
            )
            return web.json_response(rec)
        except WorkspaceError as e:
            return bad(str(e), 404 if "not found" in str(e) else 400)
        finally:
            ws.close()

    async def ws_episodes_get(request):
        pid, sid = request.match_info["pid"], request.match_info["sid"]
        ws = Workspace(data)
        try:
            return web.json_response(ws.list_episodes(pid, sid))
        except WorkspaceError as e:
            return bad(str(e), 404)
        finally:
            ws.close()

    async def ws_episodes_post(request):
        pid, sid = request.match_info["pid"], request.match_info["sid"]
        body, err = await read_json(request)
        if err:
            return err
        ws = Workspace(data)
        try:
            rec = ws.create_episode(
                pid, sid,
                body.get("id"),
                body.get("title"),
                body=body.get("body") or "",
                source_filename=body.get("source_filename") or "",
                selected_genre=body.get("selected_genre") or "",
            )
            return web.json_response(rec, status=201)
        except WorkspaceError as e:
            return bad(str(e), 404 if "not found" in str(e) else 400)
        finally:
            ws.close()

    async def ws_episode_get(request):
        pid, sid, eid = request.match_info["pid"], request.match_info["sid"], request.match_info["eid"]
        ver = request.query.get("version")
        ws = Workspace(data)
        try:
            return web.json_response(ws.get_episode(pid, sid, eid, version=int(ver) if ver else None))
        except (WorkspaceError, ValueError) as e:
            return bad(str(e), 404 if "not found" in str(e) else 400)
        finally:
            ws.close()

    async def ws_episode_patch(request):
        pid, sid, eid = request.match_info["pid"], request.match_info["sid"], request.match_info["eid"]
        body, err = await read_json(request)
        if err:
            return err
        ws = Workspace(data)
        try:
            rec = ws.update_episode(
                pid, sid, eid,
                title=body.get("title"),
                body=body.get("body") if "body" in body else None,
                source_filename=body.get("source_filename") or "",
                selected_genre=body.get("selected_genre") if "selected_genre" in body else None,
            )
            return web.json_response(rec)
        except WorkspaceError as e:
            return bad(str(e), 404 if "not found" in str(e) else 400)
        finally:
            ws.close()

    async def ws_assets_get(request):
        pid = request.match_info["pid"]
        kind = request.query.get("kind") or None
        ws = Workspace(data)
        try:
            return web.json_response(ws.list_assets(pid, kind=kind))
        except WorkspaceError as e:
            return bad(str(e), 404 if "not found" in str(e) else 400)
        finally:
            ws.close()

    async def ws_assets_post(request):
        pid = request.match_info["pid"]
        body, err = await read_json(request)
        if err:
            return err
        ws = Workspace(data)
        try:
            rec = ws.upsert_asset(
                pid,
                body.get("kind"),
                body.get("name"),
                display_name=body.get("display_name") or "",
                canon=body.get("canon") or "",
                status=body.get("status") or "approved",
                source_episode=body.get("source_episode") or "",
                linked_global_id=body.get("linked_global_id") or "",
                meta=body.get("meta"),
            )
            return web.json_response(rec, status=201)
        except WorkspaceError as e:
            return bad(str(e), 404 if "project not found" in str(e) else 400)
        finally:
            ws.close()

    async def ws_asset_delete(request):
        pid, kind, name = request.match_info["pid"], request.match_info["kind"], request.match_info["name"]
        ws = Workspace(data)
        try:
            return web.json_response(ws.delete_asset(pid, kind, name))
        except WorkspaceError as e:
            return bad(str(e), 404)
        finally:
            ws.close()

    async def files(request):
        p = (data / request.match_info["rel"]).resolve()
        if not p.is_file() or not any((data / r) in p.parents for r in FILE_ROOTS):
            raise web.HTTPNotFound()
        return web.FileResponse(p)

    app.router.add_get("/", index)
    app.router.add_get("/api/assets", assets)
    app.router.add_get("/api/items", items)
    app.router.add_patch(r"/api/items/{id:\d+}", item_patch)
    app.router.add_get("/api/projects", projects)
    app.router.add_get("/api/recipes", recipes)
    app.router.add_post("/api/compile", compile_)
    app.router.add_post("/api/run", run)
    app.router.add_get("/api/job", job_get)
    app.router.add_get("/api/comfy", comfy_get)
    app.router.add_post(r"/api/items/{id:\d+}/promote", item_promote)
    app.router.add_get("/api/boards", boards)
    app.router.add_get("/api/board", board_get)
    # W1 routes
    app.router.add_get("/api/ws/genres", ws_genres)
    app.router.add_get("/api/ws/projects", ws_projects_get)
    app.router.add_post("/api/ws/projects", ws_projects_post)
    app.router.add_patch("/api/ws/projects/{pid}", ws_project_patch)
    app.router.add_delete("/api/ws/projects/{pid}", ws_project_delete)
    app.router.add_get("/api/ws/projects/{pid}/scenarios", ws_scenarios_get)
    app.router.add_post("/api/ws/projects/{pid}/scenarios", ws_scenarios_post)
    app.router.add_patch("/api/ws/projects/{pid}/scenarios/{sid}", ws_scenario_patch)
    app.router.add_get("/api/ws/projects/{pid}/scenarios/{sid}/episodes", ws_episodes_get)
    app.router.add_post("/api/ws/projects/{pid}/scenarios/{sid}/episodes", ws_episodes_post)
    app.router.add_get("/api/ws/projects/{pid}/scenarios/{sid}/episodes/{eid}", ws_episode_get)
    app.router.add_patch("/api/ws/projects/{pid}/scenarios/{sid}/episodes/{eid}", ws_episode_patch)
    app.router.add_get("/api/ws/projects/{pid}/assets", ws_assets_get)
    app.router.add_post("/api/ws/projects/{pid}/assets", ws_assets_post)
    app.router.add_delete("/api/ws/projects/{pid}/assets/{kind}/{name}", ws_asset_delete)
    app.router.add_get("/files/{rel:.+}", files)
    return app


def main(argv=None):
    ap = argparse.ArgumentParser(prog="studio-web")
    ap.add_argument("--data", help="data dir (default: STUDIO_DATA or E:\\video\\studio_data)")
    ap.add_argument("--port", type=int, default=8199)
    ap.add_argument("--comfy", default="http://127.0.0.1:8188")
    ap.add_argument("--engine", choices=["headless", "comfy"], default="headless")
    ap.add_argument("--timeout", type=int, default=1800)
    args = ap.parse_args(argv)
    print("StrataStudio web: http://127.0.0.1:%d (close this window to stop)" % args.port)
    print("engine: %s" % args.engine)
    web.run_app(make_app(args.data, comfy=args.comfy, timeout=args.timeout, engine=args.engine), host="127.0.0.1",
                port=args.port, print=None)


if __name__ == "__main__":
    main()
