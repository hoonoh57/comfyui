"""Detached background batch auto-generator for project real-photo anchors."""
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(r"E:\video\projects\strataStudio")
DATA = Path(r"E:\video\studio_data")
sys.path.insert(0, str(ROOT))

from studio.anchor_gen import run_staged_batch
from studio.workspace import Workspace

LOCK_PATH = DATA / "autogen.lock"
STATUS_PATH = DATA / "autogen_status.json"


def _write_status(state):
    state["updated"] = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    STATUS_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def main():
    pid = sys.argv[1] if len(sys.argv) > 1 else "yield_04_ghost"
    if LOCK_PATH.exists():
        # Check if stale (> 45 min)
        age = time.time() - LOCK_PATH.stat().st_mtime
        if age < 2700:
            print(f"[SKIP] autogen.lock active (age={age:.0f}s)")
            return
        LOCK_PATH.unlink(missing_ok=True)

    LOCK_PATH.write_text(str(os.getpid()), encoding="utf-8")
    state = {"project_id": pid, "pid": os.getpid(), "status": "running", "completed": [], "errors": [], "started": datetime.now().strftime("%Y-%m-%dT%H:%M:%S")}
    _write_status(state)

    try:
        for kind in ("char", "place", "prop"):
            ws = Workspace(DATA)
            try:
                items = ws.list_assets(pid, kind=kind)
            finally:
                ws.close()

            jobs = []
            for a in items:
                if (a.get("anchors") or {}).get("real", {}).get("file"):
                    continue
                prompt = (a.get("meta") or {}).get("anchor_prompt") or a.get("canon") or a.get("display_name")
                jobs.append({
                    "project_id": pid,
                    "kind": kind,
                    "name": a["name"],
                    "target": "real",
                    "mode": "t2i",
                    "prompt": prompt,
                    "count": 1,
                    "steps": 16,
                })

            if not jobs:
                print(f"[BATCH:{kind}] already complete")
                continue

            print(f"[BATCH:{kind}] generating {len(jobs)} real-photo anchors...", flush=True)
            state["current_kind"] = kind
            state["current_count"] = len(jobs)
            _write_status(state)

            try:
                results = run_staged_batch(DATA, jobs, timeout=1800, on_log=lambda m: print(f"  [LOG:{kind}] {m}", flush=True))
                ws = Workspace(DATA)
                try:
                    for r in results:
                        j = r["job"]
                        ws.record_anchor(pid, j["kind"], j["name"], r["file_rel"], target="real", prompt=j["prompt"], seed=r["seed"], mode="t2i", lock=False)
                        rec_str = f"{j['kind']}:{j['name']} -> {r['file_rel']}"
                        state["completed"].append(rec_str)
                        print(f"  [SAVED] {rec_str} (seed={r['seed']})", flush=True)
                finally:
                    ws.close()
                _write_status(state)
            except Exception as ex:
                err = f"{kind}: {ex}"
                state["errors"].append(err)
                print(f"[ERROR:{kind}] {ex}", flush=True)
                _write_status(state)

        state["status"] = "done" if not state["errors"] else "partial_error"
        _write_status(state)
        print(f"[ALL_DONE] status={state['status']} completed={len(state['completed'])} errors={len(state['errors'])}", flush=True)
    finally:
        LOCK_PATH.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
