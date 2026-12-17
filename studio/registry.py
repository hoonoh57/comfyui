"""Asset registry (VML_SPEC.md 2). sqlite3 + file store. Versions are immutable."""
import datetime
import json
import os
import re
import shutil
import sqlite3
from pathlib import Path

KINDS = ("char", "outfit", "place", "prop", "style", "motion", "voice")
ROLES = ("front", "side", "back", "face", "full", "detail")
NAME = r"[a-z0-9][a-z0-9_\-]*"
ID_RE = re.compile(r"^@(%s):(%s)(?:@v([1-9]\d*))?$" % ("|".join(KINDS), NAME))
ANY_ID_RE = re.compile(r"^@(%s):" % "|".join(KINDS))

SCHEMA = """
CREATE TABLE IF NOT EXISTS asset(
  kind TEXT NOT NULL, name TEXT NOT NULL, version INTEGER NOT NULL,
  canon TEXT NOT NULL, views TEXT NOT NULL, source TEXT NOT NULL,
  tags TEXT NOT NULL, created TEXT NOT NULL,
  PRIMARY KEY(kind, name, version));
CREATE TABLE IF NOT EXISTS asset_seq(
  kind TEXT NOT NULL, name TEXT NOT NULL, last INTEGER NOT NULL,
  PRIMARY KEY(kind, name));
CREATE TABLE IF NOT EXISTS project(
  id TEXT PRIMARY KEY, vml TEXT NOT NULL, updated TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS project_lock(
  project TEXT NOT NULL, kind TEXT NOT NULL, name TEXT NOT NULL,
  version INTEGER NOT NULL, PRIMARY KEY(project, kind, name));
"""


class AssetError(Exception):
    pass


def default_data_dir():
    return Path(os.environ.get("STUDIO_DATA", r"E:\video\studio_data"))


def parse_id(asset_id):
    m = ID_RE.match(asset_id) if isinstance(asset_id, str) else None
    if not m:
        raise AssetError("bad asset id %r (expected @<kind>:<name>[@v<n>], kind in %s)"
                         % (asset_id, "|".join(KINDS)))
    return m.group(1), m.group(2), (int(m.group(3)) if m.group(3) else None)


def make_id(kind, name, version=None):
    return "@%s:%s%s" % (kind, name, "@v%d" % version if version else "")


def _now():
    return datetime.datetime.now().isoformat(timespec="seconds")


class Registry:
    def __init__(self, data_dir=None):
        self.data_dir = Path(data_dir or default_data_dir()).resolve()
        self.asset_root = self.data_dir / "assets"
        self.asset_root.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(self.data_dir / "studio.db"))
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def close(self):
        self.db.close()

    # ---------- assets ----------
    def _versions(self, kind, name):
        rows = self.db.execute("SELECT version FROM asset WHERE kind=? AND name=? ORDER BY version",
                               (kind, name))
        return [r[0] for r in rows]

    def create(self, asset_id, views, canon="", source=None, tags=None):
        kind, name, ver = parse_id(asset_id)
        if ver:
            raise AssetError("create takes an id without version: %s" % asset_id)
        if self._versions(kind, name):
            raise AssetError("already exists: %s (add a new version instead)" % asset_id)
        return self._write(kind, name, views, canon, source, tags)

    def add_version(self, asset_id, views=None, canon=None, source=None, tags=None):
        kind, name, _ = parse_id(asset_id)
        vers = self._versions(kind, name)
        if not vers:
            raise AssetError("asset not found: %s" % asset_id)
        prev = self.get(make_id(kind, name, vers[-1]))
        if views is None:
            views = [(v["role"], v["path"]) for v in prev["views"]]
        return self._write(kind, name, views, prev["canon"] if canon is None else canon,
                           source, prev["tags"] if tags is None else tags)

    def _write(self, kind, name, views, canon, source, tags):
        if not views:
            raise AssetError("at least one view image is required")
        row = self.db.execute("SELECT last FROM asset_seq WHERE kind=? AND name=?",
                              (kind, name)).fetchone()
        version = (row[0] if row else 0) + 1
        folder = self.asset_root / kind / name / ("v%d" % version)
        if folder.exists():
            raise AssetError("version folder already exists: %s" % folder)
        out, count = [], {}
        try:
            folder.mkdir(parents=True)
            for role, src in views:
                if role not in ROLES:
                    raise AssetError("bad view role %r (allowed: %s)" % (role, ", ".join(ROLES)))
                src = Path(src)
                if not src.is_file():
                    raise AssetError("view file not found: %s" % src)
                count[role] = count.get(role, 0) + 1
                stem = role if count[role] == 1 else "%s_%d" % (role, count[role])
                dst = folder / (stem + src.suffix.lower())
                shutil.copyfile(src, dst)
                out.append({"role": role, "file": dst.relative_to(self.data_dir).as_posix()})
            rec = {"id": make_id(kind, name, version), "kind": kind, "name": name,
                   "version": version, "views": out, "canon": canon or "",
                   "source": source or {}, "tags": list(tags or []), "created": _now()}
            (folder / "asset.json").write_text(json.dumps(rec, ensure_ascii=False, indent=2),
                                               encoding="utf-8")
            with self.db:
                self.db.execute("INSERT INTO asset VALUES(?,?,?,?,?,?,?,?)",
                                (kind, name, version, rec["canon"], json.dumps(out),
                                 json.dumps(rec["source"], ensure_ascii=False),
                                 json.dumps(rec["tags"], ensure_ascii=False), rec["created"]))
                self.db.execute("INSERT OR REPLACE INTO asset_seq VALUES(?,?,?)",
                                (kind, name, version))
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        return self.get(rec["id"])

    def _rec(self, row):
        views = json.loads(row["views"])
        for v in views:
            v["path"] = str(self.data_dir / v["file"])
        return {"id": make_id(row["kind"], row["name"], row["version"]), "kind": row["kind"],
                "name": row["name"], "version": row["version"], "views": views,
                "canon": row["canon"], "source": json.loads(row["source"]),
                "tags": json.loads(row["tags"]), "created": row["created"]}

    def get(self, asset_id):
        kind, name, ver = parse_id(asset_id)
        vers = self._versions(kind, name)
        ver = ver or (vers[-1] if vers else None)
        row = self.db.execute("SELECT * FROM asset WHERE kind=? AND name=? AND version=?",
                              (kind, name, ver)).fetchone() if ver else None
        if not row:
            raise AssetError("asset not found: %s" % asset_id)
        return self._rec(row)

    def list_assets(self, kind=None, all_versions=False):
        if kind and kind not in KINDS:
            raise AssetError("bad kind %r" % kind)
        q = "SELECT * FROM asset" + (" WHERE kind=?" if kind else "") + " ORDER BY kind, name, version"
        recs = [self._rec(r) for r in self.db.execute(q, (kind,) if kind else ())]
        if all_versions:
            return recs
        latest = {}
        for r in recs:
            latest[(r["kind"], r["name"])] = r
        return list(latest.values())

    def delete(self, asset_id):
        kind, name, ver = parse_id(asset_id)
        live = self._versions(kind, name)
        vers = [ver] if ver else live
        if not vers or any(v not in live for v in vers):
            raise AssetError("asset not found: %s" % asset_id)
        users = sorted({r[0] for r in self.db.execute(
            "SELECT project, version FROM project_lock WHERE kind=? AND name=?", (kind, name))
            if r[1] in vers})
        if users:
            raise AssetError("in use, locked by project %s: %s" % (", ".join(users), asset_id))
        with self.db:
            for v in vers:
                self.db.execute("DELETE FROM asset WHERE kind=? AND name=? AND version=?",
                                (kind, name, v))
        for v in vers:
            shutil.rmtree(self.asset_root / kind / name / ("v%d" % v), ignore_errors=True)
        return [make_id(kind, name, v) for v in vers]

    # ---------- project locks ----------
    def locks(self, project):
        rows = self.db.execute("SELECT kind, name, version FROM project_lock WHERE project=?",
                               (project,))
        return {make_id(r[0], r[1]): r[2] for r in rows}

    def lock(self, project, asset_id):
        """No version: keep an existing lock, else lock latest. Explicit version: lock it."""
        kind, name, ver = parse_id(asset_id)
        cur = self.locks(project).get(make_id(kind, name))
        if cur and not ver:
            return make_id(kind, name, cur)
        rec = self.get(asset_id)
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO project_lock VALUES(?,?,?,?)",
                            (project, kind, name, rec["version"]))
        return rec["id"]

    def resolve(self, asset_id, project=None):
        """Explicit version > project lock > latest (with note). Returns (record, note)."""
        kind, name, ver = parse_id(asset_id)
        locked = self.locks(project).get(make_id(kind, name)) if project else None
        if ver:
            note = None
            if locked and locked != ver:
                note = "%s differs from project lock v%d" % (asset_id, locked)
            return self.get(asset_id), note
        if locked:
            return self.get(make_id(kind, name, locked)), None
        rec = self.get(asset_id)
        return rec, "%s is not locked; using latest v%d (run project-lock to pin)" % (
            asset_id, rec["version"])

    # ---------- projects (VML documents) ----------
    def save_project(self, project_id, doc):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO project VALUES(?,?,?)",
                            (project_id, json.dumps(doc, ensure_ascii=False), _now()))

    def load_project(self, project_id):
        r = self.db.execute("SELECT vml FROM project WHERE id=?", (project_id,)).fetchone()
        if not r:
            raise AssetError("project not found: %s" % project_id)
        return json.loads(r[0])