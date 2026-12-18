"""StrataStudio CLI: asset registry + VML compile (no generation). python studio/cli.py -h
compile options for experiment mode (APP_PLAN 8-6): --take-file (JSON object with refs, prompt, ...),
--prompt-file, --prompt-append, --out (write the compiled JSON to a file)."""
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
    c.add_argument("project"); c.add_argument("shot"); c.add_argument("--recipe")
    c.add_argument("--model"); c.add_argument("--seed", type=int)
    c.add_argument("--max-refs", type=int)
    c.add_argument("--take-file", help="JSON object merged into take (refs, prompt, seed, ...)")
    c.add_argument("--prompt-file", help="manual prompt file (replaces the auto prompt)")
    c.add_argument("--prompt-append", help="text added after the prompt")
    c.add_argument("--out", help="also write the compiled JSON to this file (UTF-8)")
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
        else:
            take = {}
            if args.take_file:
                take = json.loads(Path(args.take_file).read_text(encoding="utf-8-sig"))
                if not isinstance(take, dict):
                    raise ValueError("--take-file must hold a JSON object")
            take.update({k: v for k, v in (("recipe", args.recipe), ("model", args.model),
                                           ("seed", args.seed), ("prompt_file", args.prompt_file),
                                           ("prompt_append", args.prompt_append)) if v is not None})
            res = compile_shot(reg.load_project(args.project), args.shot, reg,
                               take or None, args.max_refs)
            if args.out:
                Path(args.out).write_text(json.dumps(res, ensure_ascii=False, indent=2),
                                          encoding="utf-8")
    except VmlError as e:
        print(json.dumps({"errors": e.errors, "warnings": e.warnings}, ensure_ascii=False, indent=2))
        return 1
    except (AssetError, ValueError, OSError) as e:
        print(json.dumps({"errors": [str(e)]}, ensure_ascii=False, indent=2))
        return 1
    finally:
        reg.close()
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())