"""StrataStudio CLI: asset registry, VML compile, run (ComfyUI), items, promote. python studio/cli.py -h
compile/run take options (APP_PLAN 8-6): --take-file (JSON object: refs, prompt, seed, ...),
--prompt-file, --prompt-append. run --dry-run DIR writes images and workflow without ComfyUI.
item-promote ID @kind:name copies a done item image into a new asset (APP_PLAN 6 promote).
batch FILE: --status, --dry-run DIR, or generate with done entries skipped; board FILE: storyboard or
contact sheet PNG (APP_PLAN 8-7, studio/batch.py)."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from studio.registry import AssetError, Registry  # noqa: E402
from studio.vml import VmlError, check_document, compile_shot, load_document, lock_document  # noqa: E402


def views_arg(items):
    out = []
    for it in items or []:
        role, sep, path = it.partition("=")
        if not sep:
            raise AssetError("--view needs role=path: %s" % it)
        out.append((role, path))
    return out


def add_take_args(p):
    p.add_argument("project"); p.add_argument("shot"); p.add_argument("--recipe")
    p.add_argument("--model"); p.add_argument("--seed", type=int)
    p.add_argument("--take-file", help="JSON object merged into take (refs, prompt, seed, ...)")
    p.add_argument("--prompt-file", help="manual prompt file (replaces the auto prompt)")
    p.add_argument("--prompt-append", help="text added after the prompt")


def take_from(args):
    take = {}
    if args.take_file:
        take = json.loads(Path(args.take_file).read_text(encoding="utf-8-sig"))
        if not isinstance(take, dict):
            raise ValueError("--take-file must hold a JSON object")
    take.update({k: v for k, v in (("recipe", args.recipe), ("model", args.model), ("seed", args.seed),
                                   ("prompt_file", args.prompt_file),
                                   ("prompt_append", args.prompt_append)) if v is not None})
    return take or None


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(prog="studio")
    ap.add_argument("--data", help="data dir (default: STUDIO_DATA or E:\\video\\studio_data)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("asset-add")
    a.add_argument("id"); a.add_argument("--view", action="append", required=True)
    a.add_argument("--canon", default=""); a.add_argument("--tag", action="append")
    v = sub.add_parser("asset-version")
    v.add_argument("id"); v.add_argument("--view", action="append"); v.add_argument("--canon")
    ls = sub.add_parser("asset-list")
    ls.add_argument("--kind"); ls.add_argument("--all", action="store_true")
    sub.add_parser("asset-get").add_argument("id")
    sub.add_parser("asset-delete").add_argument("id")
    sub.add_parser("project-put").add_argument("file")
    sub.add_parser("project-lock").add_argument("project")
    c = sub.add_parser("compile")
    add_take_args(c)
    c.add_argument("--max-refs", type=int)
    c.add_argument("--out", help="also write the compiled JSON to this file (UTF-8)")
    r = sub.add_parser("run", help="compile + run on ComfyUI, store an item")
    add_take_args(r)
    r.add_argument("--dry-run", metavar="DIR", help="write images and workflow to DIR, no ComfyUI")
    r.add_argument("--comfy", default="http://127.0.0.1:8188")
    r.add_argument("--timeout", type=int, default=1800)
    it = sub.add_parser("items")
    it.add_argument("--project"); it.add_argument("--shot"); it.add_argument("--full", action="store_true")
    n = sub.add_parser("item-note")
    n.add_argument("id", type=int); n.add_argument("--note"); n.add_argument("--selected", type=int, choices=[0, 1])
    pr = sub.add_parser("item-promote", help="copy a done item image into a new asset v1")
    pr.add_argument("id", type=int); pr.add_argument("asset_id", help="@kind:name (new asset, no version)")
    pr.add_argument("--role", default="full", help="view role (default full)")
    pr.add_argument("--canon"); pr.add_argument("--tag", action="append")
    b = sub.add_parser("batch", help="list file: --status, --dry-run DIR, or generate (done entries skipped)")
    b.add_argument("file"); b.add_argument("--status", action="store_true")
    b.add_argument("--dry-run", metavar="DIR"); b.add_argument("--only", help="entry ids, comma separated")
    b.add_argument("--group"); b.add_argument("--comfy", default="http://127.0.0.1:8188")
    b.add_argument("--timeout", type=int, default=1800)
    b.add_argument("--min-ram", type=float, default=1.0, help="stop when ComfyUI ram_free GB is below")
    bd = sub.add_parser("board", help="storyboard / contact sheet PNG of the done items of a list file")
    bd.add_argument("file"); bd.add_argument("--out"); bd.add_argument("--cols", type=int, default=3)
    bd.add_argument("--cell", help="WxH of one picture cell"); bd.add_argument("--by-group", action="store_true")
    bd.add_argument("--only"); bd.add_argument("--group"); bd.add_argument("--font"); bd.add_argument("--title")
    args = ap.parse_args(argv)

    reg = Registry(args.data)
    try:
        if args.cmd == "asset-add":
            res = reg.create(args.id, views_arg(args.view), args.canon, tags=args.tag)
        elif args.cmd == "asset-version":
            res = reg.add_version(args.id, views_arg(args.view) if args.view else None, args.canon)
        elif args.cmd == "asset-list":
            res = reg.list_assets(args.kind, args.all)
        elif args.cmd == "asset-get":
            res = reg.get(args.id)
        elif args.cmd == "asset-delete":
            res = {"deleted": reg.delete(args.id)}
        elif args.cmd == "project-put":
            doc = load_document(args.file)
            errs = check_document(doc)
            if errs:
                raise VmlError(errs)
            reg.save_project(doc["project"]["id"], doc)
            res = {"saved": doc["project"]["id"]}
        elif args.cmd == "project-lock":
            res = {"locked": lock_document(reg.load_project(args.project), reg)}
        elif args.cmd == "compile":
            res = compile_shot(reg.load_project(args.project), args.shot, reg, take_from(args), args.max_refs)
            if args.out:
                Path(args.out).write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
        else:
            from studio import executor
            try:
                if args.cmd == "run":
                    if args.dry_run:
                        res = executor.run_take(reg, args.project, args.shot, take_from(args),
                                                dry_run=True, out_dir=args.dry_run)
                    else:
                        res = executor.run_take(reg, args.project, args.shot, take_from(args),
                                                client=executor.ComfyClient(args.comfy), timeout=args.timeout)
                elif args.cmd in ("batch", "board"):
                    from studio import batch
                    res = batch.cli_main(reg, args)
                elif args.cmd == "items":
                    items = executor.Items(reg.data_dir)
                    try:
                        res = items.list_items(args.project, args.shot)
                    finally:
                        items.close()
                    if not args.full:
                        res = [{k: x[k] for k in ("id", "project", "shot", "recipe", "seed", "status", "file",
                                                  "seconds", "selected", "note", "error")}
                               for x in res]
                elif args.cmd == "item-promote":
                    from studio.promote import promote
                    res = promote(reg, args.id, args.asset_id, args.role, args.canon, args.tag)
                else:
                    items = executor.Items(reg.data_dir)
                    try:
                        kw = {}
                        if args.note is not None:
                            kw["note"] = args.note
                        if args.selected is not None:
                            kw["selected"] = args.selected
                        if kw:
                            items.get(args.id)
                            items.update(args.id, **kw)
                        res = items.get(args.id)
                    finally:
                        items.close()
            except (VmlError, AssetError, ValueError):
                raise
            except Exception as e:
                print(json.dumps({"errors": ["%s: %s" % (type(e).__name__, e)]}, ensure_ascii=False, indent=2))
                return 1
    except VmlError as e:
        print(json.dumps({"errors": e.errors, "warnings": e.warnings}, ensure_ascii=False, indent=2))
        return 1
    except (AssetError, ValueError, OSError) as e:
        print(json.dumps({"errors": [str(e)]}, ensure_ascii=False, indent=2))
        return 1
    finally:
        reg.close()
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 1 if isinstance(res, dict) and res.get("ok") is False else 0


if __name__ == "__main__":
    sys.exit(main())