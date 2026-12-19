"""Tests for roadmap W1: project > scenario > episode > genre + project-scoped assets."""
import asyncio
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import tempfile
import unittest
from pathlib import Path

from aiohttp.test_utils import TestClient, TestServer

from studio.registry import Registry
from studio.web.server import make_app
from studio.workspace import Workspace, WorkspaceError


class TestWorkspaceUnit(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_project_scenario_episode_versioning_and_isolation(self):
        ws = Workspace(self.data)
        try:
            p1 = ws.create_project("yield_04", "수율 0.4%의 유령", genres=["drama", "webtoon"])
            p2 = ws.create_project("other_proj", "다른 프로젝트", genres=["anime"])
            self.assertEqual(p1["genres"], ["drama", "webtoon"])

            s1 = ws.create_scenario("yield_04", "season1", "본편 시즌1", logline="회귀 반도체 스릴러")
            self.assertEqual(s1["id"], "season1")

            ep = ws.create_episode(
                "yield_04", "season1", "ep01", "제1화. 수율 0.4%의 유령",
                body="초고 본문 v1", source_filename="01화.txt", selected_genre="webtoon"
            )
            self.assertEqual(ep["active_version"], 1)
            self.assertEqual(ep["selected_genre"], "webtoon")
            self.assertTrue((self.data / "projects" / "yield_04" / "scenarios" / "season1" / "episodes" / "ep01" / "v1.txt").is_file())

            # Updating body creates v2 while preserving v1
            ep2 = ws.update_episode("yield_04", "season1", "ep01", body="수정 본문 v2", selected_genre="drama")
            self.assertEqual(ep2["active_version"], 2)
            self.assertEqual(ep2["selected_genre"], "drama")
            self.assertEqual(len(ep2["versions"]), 2)
            ep_v1 = ws.get_episode("yield_04", "season1", "ep01", version=1)
            self.assertEqual(ep_v1["body"], "초고 본문 v1")

            # Selecting genre not enabled in project must fail
            with self.assertRaises(WorkspaceError):
                ws.update_episode("yield_04", "season1", "ep01", selected_genre="anime")

            # Strict project-scoped asset isolation: same asset name 'taeho' in two projects never collides
            a1 = ws.upsert_asset("yield_04", "char", "taeho", display_name="이태호 상무", canon="52세 반도체 임원")
            a2 = ws.upsert_asset("other_proj", "char", "taeho", display_name="테스트 태호", canon="샘플 인물")
            self.assertEqual(a1["scoped_id"], "yield_04/@char:taeho")
            self.assertEqual(a2["scoped_id"], "other_proj/@char:taeho")
            self.assertEqual(len(ws.list_assets("yield_04")), 1)
            self.assertEqual(ws.list_assets("yield_04")[0]["display_name"], "이태호 상무")
            self.assertEqual(ws.list_assets("other_proj")[0]["display_name"], "테스트 태호")
        finally:
            ws.close()

    def test_sample_migration_non_destructive(self):
        img = self.data / "dummy.png"
        img.write_bytes(b"\x89PNG\r\n\x1a\n")
        reg = Registry(self.data)
        try:
            reg.create("@char:taeho", [("front", img)], canon="legacy test taeho")
            reg.save_project("M2_lab", {"vml": 1, "project": {"id": "M2_lab"}, "scenes": []})
        finally:
            reg.close()

        ws = Workspace(self.data)
        try:
            migrated = ws.ensure_sample_project()
            self.assertTrue(migrated)
            projs = ws.list_projects()
            self.assertEqual([p["id"] for p in projs], ["sample_lab"])
            sample_assets = ws.list_assets("sample_lab")
            self.assertEqual(len(sample_assets), 1)
            self.assertEqual(sample_assets[0]["linked_global_id"], "@char:taeho")
            # Sample project cannot be deleted
            with self.assertRaises(WorkspaceError):
                ws.delete_project("sample_lab")
        finally:
            ws.close()

        # Legacy registry untouched
        reg2 = Registry(self.data)
        try:
            self.assertEqual(reg2.get("@char:taeho")["canon"], "legacy test taeho")
        finally:
            reg2.close()


class TestWorkspaceWebAPI(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_ws_api_crud_flow(self):
        async def run():
            app = make_app(self.data)
            async with TestClient(TestServer(app)) as cli:
                r = await cli.get("/api/ws/genres")
                self.assertEqual(r.status, 200)
                genres = await r.json()
                self.assertTrue(any(g["id"] == "webtoon" for g in genres))

                r = await cli.post("/api/ws/projects", json={
                    "id": "yield_04_ghost",
                    "title": "수율 0.4%의 유령",
                    "genres": ["drama", "webtoon", "anime"],
                })
                self.assertEqual(r.status, 201)

                r = await cli.post("/api/ws/projects/yield_04_ghost/scenarios", json={
                    "id": "season1",
                    "title": "본편 시즌1",
                    "logline": "반도체 회귀 기술 스릴러",
                })
                self.assertEqual(r.status, 201)

                r = await cli.post("/api/ws/projects/yield_04_ghost/scenarios/season1/episodes", json={
                    "id": "ep01",
                    "title": "제1화. 수율 0.4%의 유령",
                    "body": "헬리오스 캐피털 14층 보안 브리핑룸",
                    "selected_genre": "webtoon",
                })
                self.assertEqual(r.status, 201)
                ep = await r.json()
                self.assertEqual(ep["active_version"], 1)

                r = await cli.patch("/api/ws/projects/yield_04_ghost/scenarios/season1/episodes/ep01", json={
                    "body": "수정된 1화 본문",
                    "selected_genre": "drama",
                })
                self.assertEqual(r.status, 200)
                ep2 = await r.json()
                self.assertEqual(ep2["active_version"], 2)
                self.assertEqual(ep2["selected_genre"], "drama")

                r = await cli.post("/api/ws/projects/yield_04_ghost/assets", json={
                    "kind": "char",
                    "name": "dohyun",
                    "display_name": "강도현",
                    "canon": "34세 한성반도체 선임연구원, 회귀자",
                })
                self.assertEqual(r.status, 201)

                r = await cli.get("/api/ws/projects/yield_04_ghost/assets")
                self.assertEqual(r.status, 200)
                alist = await r.json()
                self.assertEqual(len(alist), 1)
                self.assertEqual(alist[0]["scoped_id"], "yield_04_ghost/@char:dohyun")

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
