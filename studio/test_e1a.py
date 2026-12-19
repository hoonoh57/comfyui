import base64
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from aiohttp.test_utils import AioHTTPTestCase
from studio.anchor_gen import build_i2i_workflow, build_t2i_workflow, default_size
from studio.web.server import make_app
from studio.workspace import Workspace


class TestE1aAnchor(AioHTTPTestCase):
    async def get_application(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name)
        ws = Workspace(self.data)
        try:
            ws.create_project("p1", "테스트 프로젝트", genres=["drama", "webtoon"])
            ws.upsert_asset(
                "p1", "char", "hero",
                display_name="주인공",
                canon="30대 한국인 남성",
                status="draft",
                meta={"anchor_prompt": "Photorealistic neutral portrait of a 30-year-old Korean man"},
            )
        finally:
            ws.close()
        return make_app(str(self.data), comfy=None, timeout=60, engine="headless")

    async def tearDownAsync(self):
        await super().tearDownAsync()
        self.tmp.cleanup()

    async def test_workflow_builders(self):
        wf_t2i, s1 = build_t2i_workflow("neutral portrait", seed=12345, width=768, height=1024, steps=16)
        self.assertEqual(s1, 12345)
        self.assertTrue(wf_t2i["459:468"]["inputs"]["switch"])
        self.assertNotIn("images.image_1", wf_t2i["459:474"]["inputs"])
        self.assertEqual(wf_t2i["459:484"]["inputs"]["on_false"], "neutral portrait")

        wf_i2i, s2 = build_i2i_workflow("edit glasses", "C:/tmp/ref.png", seed=999, steps=18)
        self.assertEqual(s2, 999)
        self.assertFalse(wf_i2i["459:468"]["inputs"]["switch"])
        self.assertEqual(wf_i2i["470"]["inputs"]["image"], "ref.png")
        self.assertIn("images.image_1", wf_i2i["459:474"]["inputs"])
        self.assertEqual(default_size("char"), (768, 1024))

    async def test_patch_upload_select_lock_api(self):
        r = await self.client.patch(
            "/api/ws/projects/p1/assets/char/hero",
            json={"canon": "34세 한국인 남성", "anchor_prompt": "Updated neutral portrait prompt"},
        )
        self.assertEqual(r.status, 200)
        d = await r.json()
        self.assertEqual(d["canon"], "34세 한국인 남성")
        self.assertEqual(d["meta"]["anchor_prompt"], "Updated neutral portrait prompt")

        png_1x1 = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        )
        b64 = "data:image/png;base64," + base64.b64encode(png_1x1).decode("ascii")
        r2 = await self.client.post(
            "/api/ws/projects/p1/assets/char/hero/anchor/upload",
            json={"target": "real", "data_url": b64},
        )
        self.assertEqual(r2.status, 200)
        d2 = await r2.json()
        real_info = d2["anchors"]["real"]
        self.assertTrue(real_info["file"].startswith("projects/p1/anchors/char_hero/"))
        self.assertEqual(real_info["status"], "draft")

        rf = await self.client.get('/files/' + real_info["file"])
        self.assertEqual(rf.status, 200)

        r3 = await self.client.post(
            "/api/ws/projects/p1/assets/char/hero/anchor/select",
            json={"target": "real", "file": real_info["file"], "lock": True},
        )
        self.assertEqual(r3.status, 200)
        d3 = await r3.json()
        self.assertEqual(d3["anchors"]["real"]["status"], "locked")
        self.assertEqual(d3["status"], "locked")


if __name__ == "__main__":
    unittest.main()
