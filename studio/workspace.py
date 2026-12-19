r"""Project-scoped workspace store (roadmap W1).
Manages Project > Scenario > Episode (versioned) > Genre and project-scoped assets
in studio.db + E:\video\studio_data\projects\<project_id>\ without touching legacy data.
"""
import datetime
import json
import re
import sqlite3
from pathlib import Path

from studio.registry import KINDS, NAME, Registry, default_data_dir

ID_PART_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")

GENRE_PROFILES = [
    {
        "id": "drama",
        "label": "실사 드라마",
        "en": "Live-Action Drama",
        "style_prompt": "cinematic live-action Korean drama film still, natural film grain, realistic lighting, 35mm lens",
        "editor_mode": "timeline",
    },
    {
        "id": "wuxia",
        "label": "실사 무협",
        "en": "Live-Action Wuxia",
        "style_prompt": "cinematic live-action wuxia film still, atmospheric mist, dramatic lighting, period costume detail",
        "editor_mode": "timeline",
    },
    {
        "id": "anime",
        "label": "애니",
        "en": "Anime",
        "style_prompt": "high-end Japanese anime cel-shaded key visual, crisp lineart, dramatic anime lighting",
        "editor_mode": "timeline",
    },
    {
        "id": "webtoon",
        "label": "웹툰",
        "en": "Webtoon",
        "style_prompt": "modern Korean webtoon illustration, clean black ink lineart, vivid flat cel coloring",
        "editor_mode": "webtoon",
    },
    {
        "id": "novel",
        "label": "웹소설",
        "en": "Web Novel",
        "style_prompt": "atmospheric Korean web novel cover illustration, painterly detail, dramatic composition",
        "editor_mode": "novel",
    },
]
GENRE_IDS = tuple(g["id"] for g in GENRE_PROFILES)

WS_SCHEMA = """
CREATE TABLE IF NOT EXISTS ws_project(
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    memo TEXT NOT NULL DEFAULT '',
    genres TEXT NOT NULL DEFAULT '[]',
    default_quality TEXT NOT NULL DEFAULT 'draft',
    is_sample INTEGER NOT NULL DEFAULT 0,
    created TEXT NOT NULL,
    updated TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ws_scenario(
    project_id TEXT NOT NULL,
    id TEXT NOT NULL,
    title TEXT NOT NULL,
    logline TEXT NOT NULL DEFAULT '',
    world_memo TEXT NOT NULL DEFAULT '',
    created TEXT NOT NULL,
    updated TEXT NOT NULL,
    PRIMARY KEY(project_id, id)
);
CREATE TABLE IF NOT EXISTS ws_episode(
    project_id TEXT NOT NULL,
    scenario_id TEXT NOT NULL,
    id TEXT NOT NULL,
    title TEXT NOT NULL,
    active_version INTEGER NOT NULL DEFAULT 1,
    selected_genre TEXT NOT NULL DEFAULT '',
    created TEXT NOT NULL,
    updated TEXT NOT NULL,
    PRIMARY KEY(project_id, scenario_id, id)
);
CREATE TABLE IF NOT EXISTS ws_episode_version(
    project_id TEXT NOT NULL,
    scenario_id TEXT NOT NULL,
    episode_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    body TEXT NOT NULL,
    source_filename TEXT NOT NULL DEFAULT '',
    created TEXT NOT NULL,
    PRIMARY KEY(project_id, scenario_id, episode_id, version)
);
CREATE TABLE IF NOT EXISTS ws_asset(
    project_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    display_name TEXT NOT NULL DEFAULT '',
    canon TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'draft',
    source_episode TEXT NOT NULL DEFAULT '',
    linked_global_id TEXT NOT NULL DEFAULT '',
    meta TEXT NOT NULL DEFAULT '{}',
    created TEXT NOT NULL,
    updated TEXT NOT NULL,
    PRIMARY KEY(project_id, kind, name)
);
"""


class WorkspaceError(Exception):
    pass


def _now():
    return datetime.datetime.now().isoformat(timespec="seconds")


def _check_id(val, label):
    if not isinstance(val, str) or not ID_PART_RE.match(val):
        raise WorkspaceError("bad %s %r (use lowercase a-z, 0-9, _, -)" % (label, val))
    return val


def _check_genres(genres):
    if not isinstance(genres, list) or not genres:
        raise WorkspaceError("at least one genre is required")
    out = []
    for g in genres:
        if g not in GENRE_IDS:
            raise WorkspaceError("unknown genre %r (allowed: %s)" % (g, ", ".join(GENRE_IDS)))
        if g not in out:
            out.append(g)
    return out


class Workspace:
    def __init__(self, data_dir=None):
        self.data_dir = Path(data_dir or default_data_dir()).resolve()
        self.projects_root = self.data_dir / "projects"
        self.projects_root.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(self.data_dir / "studio.db"))
        self.db.row_factory = sqlite3.Row
        self.db.executescript(WS_SCHEMA)

    def close(self):
        self.db.close()

    def _project_dir(self, pid):
        p = self.projects_root / pid
        p.mkdir(parents=True, exist_ok=True)
        (p / "assets").mkdir(exist_ok=True)
        return p

    def _write_project_meta(self, proj):
        pdir = self._project_dir(proj["id"])
        (pdir / "project.json").write_text(
            json.dumps(proj, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def _write_episode_file(self, pid, sid, eid, version, body):
        edir = self._project_dir(pid) / "scenarios" / sid / "episodes" / eid
        edir.mkdir(parents=True, exist_ok=True)
        (edir / ("v%d.txt" % version)).write_text(body, encoding="utf-8")

    # ---------- sample migration (non-destructive) ----------
    def ensure_sample_project(self):
        """Link legacy M2_lab/M3_lab/global assets to sample_lab without deleting or modifying them."""
        exists = self.db.execute("SELECT 1 FROM ws_project WHERE id='sample_lab'").fetchone()
        has_legacy_proj = False
        has_legacy_asset = False
        tables = {
            r[0]
            for r in self.db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        if "project" in tables:
            has_legacy_proj = (
                self.db.execute("SELECT COUNT(*) FROM project").fetchone()[0] > 0
            )
        if "asset" in tables:
            has_legacy_asset = (
                self.db.execute("SELECT COUNT(*) FROM asset").fetchone()[0] > 0
            )
        if not (has_legacy_proj or has_legacy_asset):
            return False

        now = _now()
        if not exists:
            self.create_project(
                "sample_lab",
                title="샘플 프로젝트 (기존 M2/M3/story1)",
                memo="기존 전역 에셋(taeho, minho 등)과 M2_lab, M3_lab, story1 시험 데이터를 보존 연결한 샘플 프로젝트입니다.",
                genres=["drama", "webtoon"],
                default_quality="draft",
                is_sample=True,
            )
            self.create_scenario(
                "sample_lab",
                "legacy_lab",
                title="기존 실험 시나리오 (M2_lab / M3_lab / story1)",
                logline="W0/E1 검증용 레거시 샘플 모음",
                world_memo="기존 VML 및 에셋은 삭제하지 않고 이 샘플 프로젝트에서만 참조합니다.",
            )
            self.create_episode(
                "sample_lab",
                "legacy_lab",
                "ep01_sample",
                title="샘플 회차 (레거시 보존)",
                body="기존 M2_lab, M3_lab, story1 테스트용 샘플 회차입니다.\n실제 작품은 별도 프로젝트에서 격리해 관리합니다.",
                selected_genre="drama",
            )

        if has_legacy_asset:
            reg = Registry(self.data_dir)
            try:
                for a in reg.list_assets(all_versions=False):
                    base_id = "@%s:%s" % (a["kind"], a["name"])
                    row = self.db.execute(
                        "SELECT 1 FROM ws_asset WHERE project_id=? AND kind=? AND name=?",
                        ("sample_lab", a["kind"], a["name"]),
                    ).fetchone()
                    if not row:
                        with self.db:
                            self.db.execute(
                                "INSERT INTO ws_asset VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                                (
                                    "sample_lab",
                                    a["kind"],
                                    a["name"],
                                    a["name"],
                                    a["canon"],
                                    "approved",
                                    "ep01_sample",
                                    base_id,
                                    json.dumps({"legacy": True, "version": a["version"]}, ensure_ascii=False),
                                    now,
                                    now,
                                ),
                            )
            finally:
                reg.close()
        return True

    # ---------- projects ----------
    def _proj_rec(self, row):
        return {
            "id": row["id"],
            "title": row["title"],
            "memo": row["memo"],
            "genres": json.loads(row["genres"]),
            "default_quality": row["default_quality"],
            "is_sample": bool(row["is_sample"]),
            "created": row["created"],
            "updated": row["updated"],
        }

    def list_projects(self):
        rows = self.db.execute(
            "SELECT * FROM ws_project ORDER BY is_sample ASC, updated DESC, id ASC"
        ).fetchall()
        return [self._proj_rec(r) for r in rows]

    def get_project(self, pid):
        row = self.db.execute("SELECT * FROM ws_project WHERE id=?", (pid,)).fetchone()
        if not row:
            raise WorkspaceError("project not found: %s" % pid)
        return self._proj_rec(row)

    def create_project(
        self, pid, title, memo="", genres=None, default_quality="draft", is_sample=False
    ):
        _check_id(pid, "project id")
        if not isinstance(title, str) or not title.strip():
            raise WorkspaceError("project title is required")
        glist = _check_genres(genres if genres is not None else ["drama", "webtoon"])
        if self.db.execute("SELECT 1 FROM ws_project WHERE id=?", (pid,)).fetchone():
            raise WorkspaceError("project already exists: %s" % pid)
        now = _now()
        with self.db:
            self.db.execute(
                "INSERT INTO ws_project VALUES(?,?,?,?,?,?,?,?)",
                (
                    pid,
                    title.strip(),
                    (memo or "").strip(),
                    json.dumps(glist, ensure_ascii=False),
                    (default_quality or "draft").strip(),
                    1 if is_sample else 0,
                    now,
                    now,
                ),
            )
        rec = self.get_project(pid)
        self._write_project_meta(rec)
        return rec

    def update_project(self, pid, title=None, memo=None, genres=None, default_quality=None):
        cur = self.get_project(pid)
        new_title = cur["title"] if title is None else title.strip()
        if not new_title:
            raise WorkspaceError("project title cannot be empty")
        new_memo = cur["memo"] if memo is None else (memo or "").strip()
        new_genres = cur["genres"] if genres is None else _check_genres(genres)
        new_q = cur["default_quality"] if default_quality is None else (default_quality or "draft").strip()
        now = _now()
        with self.db:
            self.db.execute(
                "UPDATE ws_project SET title=?, memo=?, genres=?, default_quality=?, updated=? WHERE id=?",
                (new_title, new_memo, json.dumps(new_genres, ensure_ascii=False), new_q, now, pid),
            )
        rec = self.get_project(pid)
        self._write_project_meta(rec)
        return rec

    def delete_project(self, pid):
        cur = self.get_project(pid)
        if cur["is_sample"]:
            raise WorkspaceError("sample project cannot be deleted")
        with self.db:
            self.db.execute("DELETE FROM ws_episode_version WHERE project_id=?", (pid,))
            self.db.execute("DELETE FROM ws_episode WHERE project_id=?", (pid,))
            self.db.execute("DELETE FROM ws_scenario WHERE project_id=?", (pid,))
            self.db.execute("DELETE FROM ws_asset WHERE project_id=?", (pid,))
            self.db.execute("DELETE FROM ws_project WHERE id=?", (pid,))
        return {"deleted": pid}

    # ---------- scenarios ----------
    def _scen_rec(self, row):
        return {
            "project_id": row["project_id"],
            "id": row["id"],
            "title": row["title"],
            "logline": row["logline"],
            "world_memo": row["world_memo"],
            "created": row["created"],
            "updated": row["updated"],
        }

    def list_scenarios(self, pid):
        self.get_project(pid)
        rows = self.db.execute(
            "SELECT * FROM ws_scenario WHERE project_id=? ORDER BY created ASC, id ASC",
            (pid,),
        ).fetchall()
        return [self._scen_rec(r) for r in rows]

    def get_scenario(self, pid, sid):
        row = self.db.execute(
            "SELECT * FROM ws_scenario WHERE project_id=? AND id=?", (pid, sid)
        ).fetchone()
        if not row:
            raise WorkspaceError("scenario not found: %s/%s" % (pid, sid))
        return self._scen_rec(row)

    def create_scenario(self, pid, sid, title, logline="", world_memo=""):
        self.get_project(pid)
        _check_id(sid, "scenario id")
        if not isinstance(title, str) or not title.strip():
            raise WorkspaceError("scenario title is required")
        if self.db.execute(
            "SELECT 1 FROM ws_scenario WHERE project_id=? AND id=?", (pid, sid)
        ).fetchone():
            raise WorkspaceError("scenario already exists: %s/%s" % (pid, sid))
        now = _now()
        with self.db:
            self.db.execute(
                "INSERT INTO ws_scenario VALUES(?,?,?,?,?,?,?)",
                (pid, sid, title.strip(), (logline or "").strip(), (world_memo or "").strip(), now, now),
            )
        return self.get_scenario(pid, sid)

    def update_scenario(self, pid, sid, title=None, logline=None, world_memo=None):
        cur = self.get_scenario(pid, sid)
        new_title = cur["title"] if title is None else title.strip()
        if not new_title:
            raise WorkspaceError("scenario title cannot be empty")
        now = _now()
        with self.db:
            self.db.execute(
                "UPDATE ws_scenario SET title=?, logline=?, world_memo=?, updated=? WHERE project_id=? AND id=?",
                (
                    new_title,
                    cur["logline"] if logline is None else (logline or "").strip(),
                    cur["world_memo"] if world_memo is None else (world_memo or "").strip(),
                    now,
                    pid,
                    sid,
                ),
            )
        return self.get_scenario(pid, sid)

    # ---------- episodes (versioned) ----------
    def _ep_rec(self, row, include_versions=False):
        pid, sid, eid = row["project_id"], row["scenario_id"], row["id"]
        d = {
            "project_id": pid,
            "scenario_id": sid,
            "id": eid,
            "title": row["title"],
            "active_version": row["active_version"],
            "selected_genre": row["selected_genre"],
            "created": row["created"],
            "updated": row["updated"],
        }
        if include_versions:
            vrows = self.db.execute(
                "SELECT version, body, source_filename, created FROM ws_episode_version "
                "WHERE project_id=? AND scenario_id=? AND episode_id=? ORDER BY version ASC",
                (pid, sid, eid),
            ).fetchall()
            versions = [
                {
                    "version": r["version"],
                    "chars": len(r["body"]),
                    "source_filename": r["source_filename"],
                    "created": r["created"],
                }
                for r in vrows
            ]
            active_body = ""
            for r in vrows:
                if r["version"] == row["active_version"]:
                    active_body = r["body"]
                    break
            d["versions"] = versions
            d["body"] = active_body
        return d

    def list_episodes(self, pid, sid):
        self.get_scenario(pid, sid)
        rows = self.db.execute(
            "SELECT * FROM ws_episode WHERE project_id=? AND scenario_id=? ORDER BY created ASC, id ASC",
            (pid, sid),
        ).fetchall()
        return [self._ep_rec(r, include_versions=False) for r in rows]

    def get_episode(self, pid, sid, eid, version=None):
        row = self.db.execute(
            "SELECT * FROM ws_episode WHERE project_id=? AND scenario_id=? AND id=?",
            (pid, sid, eid),
        ).fetchone()
        if not row:
            raise WorkspaceError("episode not found: %s/%s/%s" % (pid, sid, eid))
        rec = self._ep_rec(row, include_versions=True)
        if version is not None:
            vrow = self.db.execute(
                "SELECT body FROM ws_episode_version WHERE project_id=? AND scenario_id=? AND episode_id=? AND version=?",
                (pid, sid, eid, int(version)),
            ).fetchone()
            if not vrow:
                raise WorkspaceError("episode version not found: v%s" % version)
            rec["body"] = vrow["body"]
            rec["viewed_version"] = int(version)
        else:
            rec["viewed_version"] = rec["active_version"]
        return rec

    def create_episode(
        self, pid, sid, eid, title, body="", source_filename="", selected_genre=""
    ):
        proj = self.get_project(pid)
        self.get_scenario(pid, sid)
        _check_id(eid, "episode id")
        if not isinstance(title, str) or not title.strip():
            raise WorkspaceError("episode title is required")
        if selected_genre and selected_genre not in proj["genres"]:
            raise WorkspaceError(
                "genre %r is not enabled in project %s (enabled: %s)"
                % (selected_genre, pid, ", ".join(proj["genres"]))
            )
        if self.db.execute(
            "SELECT 1 FROM ws_episode WHERE project_id=? AND scenario_id=? AND id=?",
            (pid, sid, eid),
        ).fetchone():
            raise WorkspaceError("episode already exists: %s/%s/%s" % (pid, sid, eid))
        now = _now()
        text = body if isinstance(body, str) else ""
        with self.db:
            self.db.execute(
                "INSERT INTO ws_episode VALUES(?,?,?,?,?,?,?,?)",
                (pid, sid, eid, title.strip(), 1, selected_genre or "", now, now),
            )
            self.db.execute(
                "INSERT INTO ws_episode_version VALUES(?,?,?,?,?,?,?)",
                (pid, sid, eid, 1, text, source_filename or "", now),
            )
        self._write_episode_file(pid, sid, eid, 1, text)
        return self.get_episode(pid, sid, eid)

    def update_episode(
        self,
        pid,
        sid,
        eid,
        title=None,
        body=None,
        source_filename="",
        selected_genre=None,
    ):
        proj = self.get_project(pid)
        cur = self.get_episode(pid, sid, eid)
        new_title = cur["title"] if title is None else title.strip()
        if not new_title:
            raise WorkspaceError("episode title cannot be empty")
        new_genre = cur["selected_genre"] if selected_genre is None else selected_genre
        if new_genre and new_genre not in proj["genres"]:
            raise WorkspaceError(
                "genre %r is not enabled in project %s" % (new_genre, pid)
            )
        now = _now()
        new_ver = cur["active_version"]
        if body is not None:
            if not isinstance(body, str):
                raise WorkspaceError("body must be text")
            max_row = self.db.execute(
                "SELECT MAX(version) FROM ws_episode_version WHERE project_id=? AND scenario_id=? AND episode_id=?",
                (pid, sid, eid),
            ).fetchone()
            new_ver = (max_row[0] or 0) + 1
            with self.db:
                self.db.execute(
                    "INSERT INTO ws_episode_version VALUES(?,?,?,?,?,?,?)",
                    (pid, sid, eid, new_ver, body, source_filename or "", now),
                )
            self._write_episode_file(pid, sid, eid, new_ver, body)
        with self.db:
            self.db.execute(
                "UPDATE ws_episode SET title=?, active_version=?, selected_genre=?, updated=? "
                "WHERE project_id=? AND scenario_id=? AND id=?",
                (new_title, new_ver, new_genre, now, pid, sid, eid),
            )
        return self.get_episode(pid, sid, eid)

    # ---------- project-scoped assets ----------
    def _asset_rec(self, row, global_map=None):
        meta = json.loads(row["meta"] or "{}")
        linked = row["linked_global_id"] or ""
        grec = (global_map or {}).get(linked) if linked else None
        views = []
        if grec:
            for v in grec.get("views") or []:
                views.append({"role": v["role"], "file": v["file"]})
        return {
            "project_id": row["project_id"],
            "id": "@%s:%s" % (row["kind"], row["name"]),
            "scoped_id": "%s/@%s:%s" % (row["project_id"], row["kind"], row["name"]),
            "kind": row["kind"],
            "name": row["name"],
            "display_name": row["display_name"] or row["name"],
            "canon": row["canon"],
            "status": row["status"],
            "source_episode": row["source_episode"],
            "linked_global_id": linked,
            "views": views,
            "anchors": meta.get("anchors") or {},
            "meta": meta,
            "created": row["created"],
            "updated": row["updated"],
        }

    def list_assets(self, pid, kind=None):
        self.get_project(pid)
        if kind and kind not in KINDS:
            raise WorkspaceError("bad kind %r" % kind)
        q = "SELECT * FROM ws_asset WHERE project_id=?" + (" AND kind=?" if kind else "")
        q += " ORDER BY kind, name"
        args = (pid, kind) if kind else (pid,)
        rows = self.db.execute(q, args).fetchall()
        global_map = {}
        if any(r["linked_global_id"] for r in rows):
            reg = Registry(self.data_dir)
            try:
                for a in reg.list_assets(all_versions=False):
                    global_map["@%s:%s" % (a["kind"], a["name"])] = a
            finally:
                reg.close()
        return [self._asset_rec(r, global_map) for r in rows]

    def get_asset(self, pid, kind, name):
        self.get_project(pid)
        row = self.db.execute(
            "SELECT * FROM ws_asset WHERE project_id=? AND kind=? AND name=?",
            (pid, kind, name),
        ).fetchone()
        if not row:
            raise WorkspaceError("asset not found: %s/%s:%s" % (pid, kind, name))
        global_map = {}
        if row["linked_global_id"]:
            reg = Registry(self.data_dir)
            try:
                for a in reg.list_assets(all_versions=False):
                    global_map["@%s:%s" % (a["kind"], a["name"])] = a
            finally:
                reg.close()
        return self._asset_rec(row, global_map)

    def update_asset(self, pid, kind, name, display_name=None, canon=None, status=None, anchor_prompt=None):
        rec = self.get_asset(pid, kind, name)
        meta = dict(rec.get("meta") or {})
        if anchor_prompt is not None:
            meta["anchor_prompt"] = str(anchor_prompt).strip()
        new_disp = rec["display_name"] if display_name is None else str(display_name).strip()
        new_canon = rec["canon"] if canon is None else str(canon).strip()
        new_status = rec["status"] if status is None else str(status).strip()
        if new_status not in ("draft", "approved", "locked"):
            raise WorkspaceError("bad status %r" % new_status)
        now = _now()
        with self.db:
            self.db.execute(
                "UPDATE ws_asset SET display_name=?, canon=?, status=?, meta=?, updated=? "
                "WHERE project_id=? AND kind=? AND name=?",
                (new_disp, new_canon, new_status, json.dumps(meta, ensure_ascii=False), now, pid, kind, name),
            )
        return self.get_asset(pid, kind, name)

    def record_anchor(self, pid, kind, name, file_rel, target="real", prompt="", seed=0, mode="t2i", lock=False):
        rec = self.get_asset(pid, kind, name)
        meta = dict(rec.get("meta") or {})
        anchors = dict(meta.get("anchors") or {})
        hist_map = dict(meta.get("anchor_history") or {})
        hist = list(hist_map.get(target) or [])
        now = _now()
        entry = {
            "file": file_rel,
            "status": "locked" if lock else "draft",
            "prompt": prompt,
            "seed": int(seed or 0),
            "mode": mode,
            "created": now,
        }
        anchors[target] = entry
        hist = [h for h in hist if h.get("file") != file_rel]
        hist.insert(0, entry)
        hist_map[target] = hist[:20]
        meta["anchors"] = anchors
        meta["anchor_history"] = hist_map
        if target == "real" and prompt and mode == "t2i":
            meta["anchor_prompt"] = prompt
        new_status = "locked" if (target == "real" and lock) else rec["status"]
        with self.db:
            self.db.execute(
                "UPDATE ws_asset SET status=?, meta=?, updated=? WHERE project_id=? AND kind=? AND name=?",
                (new_status, json.dumps(meta, ensure_ascii=False), now, pid, kind, name),
            )
        return self.get_asset(pid, kind, name)

    def select_anchor(self, pid, kind, name, file_rel=None, target="real", lock=None):
        rec = self.get_asset(pid, kind, name)
        meta = dict(rec.get("meta") or {})
        anchors = dict(meta.get("anchors") or {})
        hist_map = dict(meta.get("anchor_history") or {})
        cur = dict(anchors.get(target) or {})
        if file_rel:
            found = next((h for h in (hist_map.get(target) or []) if h.get("file") == file_rel), None)
            if found:
                cur = dict(found)
            else:
                cur["file"] = file_rel
        if not cur.get("file"):
            raise WorkspaceError("no anchor image to select for %s/%s:%s (%s)" % (pid, kind, name, target))
        if lock is not None:
            cur["status"] = "locked" if bool(lock) else "draft"
        anchors[target] = cur
        meta["anchors"] = anchors
        new_status = rec["status"]
        if target == "real" and lock is not None:
            new_status = "locked" if bool(lock) else "draft"
        now = _now()
        with self.db:
            self.db.execute(
                "UPDATE ws_asset SET status=?, meta=?, updated=? WHERE project_id=? AND kind=? AND name=?",
                (new_status, json.dumps(meta, ensure_ascii=False), now, pid, kind, name),
            )
        return self.get_asset(pid, kind, name)

    def upsert_asset(
        self,
        pid,
        kind,
        name,
        display_name="",
        canon="",
        status="approved",
        source_episode="",
        linked_global_id="",
        meta=None,
    ):
        self.get_project(pid)
        if kind not in KINDS:
            raise WorkspaceError("bad kind %r" % kind)
        if not isinstance(name, str) or not re.match("^" + NAME + "$", name):
            raise WorkspaceError("bad asset name %r (use lowercase a-z, 0-9, _, -)" % name)
        if status not in ("draft", "approved", "locked"):
            raise WorkspaceError("bad status %r" % status)
        now = _now()
        cur = self.db.execute(
            "SELECT created, meta FROM ws_asset WHERE project_id=? AND kind=? AND name=?",
            (pid, kind, name),
        ).fetchone()
        created = cur["created"] if cur else now
        merged_meta = json.loads(cur["meta"]) if cur else {}
        if isinstance(meta, dict):
            merged_meta.update(meta)
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO ws_asset VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (
                    pid,
                    kind,
                    name,
                    (display_name or name).strip(),
                    (canon or "").strip(),
                    status,
                    source_episode or "",
                    linked_global_id or "",
                    json.dumps(merged_meta, ensure_ascii=False),
                    created,
                    now,
                ),
            )
        row = self.db.execute(
            "SELECT * FROM ws_asset WHERE project_id=? AND kind=? AND name=?",
            (pid, kind, name),
        ).fetchone()
        return self._asset_rec(row)

    def delete_asset(self, pid, kind, name):
        self.get_project(pid)
        cur = self.db.execute(
            "SELECT 1 FROM ws_asset WHERE project_id=? AND kind=? AND name=?",
            (pid, kind, name),
        ).fetchone()
        if not cur:
            raise WorkspaceError("asset not found: %s/@%s:%s" % (pid, kind, name))
        with self.db:
            self.db.execute(
                "DELETE FROM ws_asset WHERE project_id=? AND kind=? AND name=?",
                (pid, kind, name),
            )
        return {"deleted": "%s/@%s:%s" % (pid, kind, name)}
