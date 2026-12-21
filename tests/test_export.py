import base64
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins/chat-logger/panel"))
import server as panel
import export_files
import logger as log


class ExportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / "codex"
        self.data = self.root / "data"
        self.sid = "11111111-1111-1111-1111-111111111111"
        self.folder = self.root / "会话日志"
        self.folder.mkdir()
        self.photo = b"GIF89a" + b"test;"
        self.name = log.digest(self.photo) + ".gif"
        self.image = self.folder / "images" / self.sid / self.name
        self.md = self.folder / "笔记 1.md"
        self.link = f"![截图 1](./images/{self.sid}/{self.name})"
        self.md.write_text(f"<!-- codex-session-id: {self.sid} -->\n\n## 第 1 轮\n\n**用户：** {self.link}\n\n"
                           f"{self.link}\n\n**AI：** 手写笔记\n", encoding="utf8")
        self.source = self.home / "sessions/2026/12/21" / f"rollout-{self.sid}.jsonl"
        self.source.parent.mkdir(parents=True)
        meta = dict(type="session_meta", payload=dict(id=self.sid, cwd=str(self.root)))
        url = "data:image/gif;base64," + base64.b64encode(self.photo).decode()
        self.url = url
        self.source.write_text(json.dumps(meta) + "\n", encoding="utf8")
        self.turn(1, [url, url])
        self.turn(2, [])
        (self.home / "session_index.jsonl").write_text(
            json.dumps(dict(id=self.sid, thread_name=self.md.stem)) + "\n", encoding="utf8")
        self.args = dict(kind="zip", action="check")
        self.dest = self.root / "archive.zip"
        panel.project.cache_clear()
        self.addCleanup(panel.project.cache_clear)
        for mock in (patch.object(panel, "HOME", self.home), patch.dict(os.environ, PLUGIN_DATA=str(self.data)),
                     patch.object(export_files, "choose", return_value=self.dest)):
            mock.start()
            self.addCleanup(mock.stop)

    def call(self, **changes):
        return panel.route("tools/call", {"name": "export_shiye_log", "_meta": {"threadId": self.sid},
                           "arguments": {**self.args, **changes}})["structuredContent"]

    def turn(self, number, urls, complete=True):
        tid = str(number)
        rows = [dict(type="response_item", payload=dict(type="message", role="user",
                    internal_chat_message_metadata_passthrough=dict(turn_id=tid),
                    content=[dict(type="input_image", image_url=url) for url in urls])),
                dict(type="event_msg", payload=dict(type="item_completed", turn_id=tid,
                    item=dict(type="UserMessage", content=[dict(type="text", text="问题"+tid)] +
                              [dict(type="image") for _ in urls])))]
        if complete:
            rows.append(dict(type="event_msg", payload=dict(type="task_complete", turn_id=tid,
                                                            last_agent_message="回答"+tid)))
        with self.source.open("a", encoding="utf8") as out:
            for row in rows:
                out.write(json.dumps(row)+"\n")

    def test_latest_history_only(self):
        self.turn(3, [], complete=False)
        self.data.mkdir()
        (self.data / "recording.json").write_text('{"defaultOn":false}')
        before = self.md.read_bytes()
        with patch.object(panel, "find_log", side_effect=AssertionError), \
                patch.object(log, "recording_settings", side_effect=AssertionError):
            result = self.call()
        self.assertEqual((result["count"], result["images"], result["files"]), (2, 2, 1))
        self.assertEqual(self.md.read_bytes(), before)
        self.assertFalse(self.image.exists())
        self.assertFalse((self.data / "sync").exists())
        with zipfile.ZipFile(self.dest) as z:
            self.assertEqual(len(z.namelist()), 2)
            self.assertEqual(z.read("笔记 1.assets/" + self.name), self.photo)
            doc = z.read(self.md.name).decode()
            self.assertIn("回答2", doc)
            self.assertNotIn("问题3", doc)
            self.assertNotIn("手写笔记", doc)
            self.assertEqual(doc.count("%E7%AC%94%E8%AE%B0%201.assets/"), 2)
            self.assertNotIn(self.sid, doc)

    def test_no_project_log(self):
        self.md.unlink()
        self.folder.rmdir()
        self.assertEqual(self.call()["status"], "saved")
        self.assertFalse(self.folder.exists())
        self.assertFalse(self.data.exists())

    def test_failed_photo_confirmation_uses_same_snapshot(self):
        self.turn(3, ["invalid", self.url])
        result = self.call()
        self.assertEqual((result["status"], result["missing"], result["images"]), ("missing", 1, 4))
        self.assertFalse(self.dest.exists())
        args = dict(action="continue", token=result["token"])
        self.assertIn("error", self.call(kind="copy", **args))
        self.source.unlink()
        self.assertEqual(self.call(**args)["status"], "saved")
        self.assertIn("error", self.call(**args))
        with zipfile.ZipFile(self.dest) as z:
            self.assertEqual(z.read(self.md.name).decode().count("〔截图缺失〕"), 1)
        self.assertFalse(self.image.exists())

    def test_cleanup(self):
        with patch.object(tempfile, "tempdir", str(self.root)):
            self.turn(3, [None])
            for action in ("cancel", "expire"):
                token = self.call()["token"]
                self.assertTrue(list(self.root.glob("shiye-export-*")))
                if action == "expire":
                    panel.export_log._expire((self.sid, "zip", token))
                else:
                    self.assertEqual(self.call(action=action, token=token)["status"], "cancelled")
                self.assertFalse(list(self.root.glob("shiye-export-*")))
                self.assertIn("error", self.call(action="continue", token=token))
            self.assertFalse(self.dest.exists())

    def test_unavailable_source_no_fallback(self):
        self.source.write_bytes(b"{")
        self.assertIn("error", self.call())
        self.source.unlink()
        self.assertIn("error", self.call())
        self.assertFalse(self.dest.exists())

    def test_conflicting_image_not_replaced(self):
        self.image.parent.mkdir(parents=True)
        self.image.write_bytes(b"keep")
        self.assertEqual(self.call()["missing"], 0)
        self.assertEqual(self.image.read_bytes(), b"keep")

    def test_cancel_and_error_clean_stage(self):
        with patch.object(tempfile, "tempdir", str(self.root)):
            with patch.object(export_files, "choose", return_value=None):
                self.assertEqual(self.call()["status"], "cancelled")
            with patch.object(export_files, "save", side_effect=OSError):
                self.assertIn("error", self.call())
            self.assertFalse(list(self.root.glob("shiye-export-*")))
        self.assertFalse(self.image.exists())

    @unittest.skipUnless(os.name == "nt", "Windows clipboard")
    def test_copy(self):
        with patch.object(export_files, "clipboard") as clip:
            self.assertEqual(self.call(kind="copy")["status"], "copied")
            md, assets = clip.call_args.args[0]
            self.assertEqual((assets / self.name).read_bytes(), self.photo)
            self.assertNotIn(self.sid, md.read_text(encoding="utf8"))
            os.utime(md.parent, (time.time()-90000,)*2)
            clip.return_value = [md, assets]
            export_files.cleanup(md.parent.parent)
            self.assertTrue(md.is_file())
            clip.return_value = []
            export_files.cleanup(md.parent.parent)
            self.assertFalse(md.parent.exists())

    def test_plain_and_cancel(self):
        self.turn(3, [None])
        dest = self.root / "plain.md"
        with patch.object(export_files, "choose", return_value=dest), patch.object(log, "store_image", side_effect=AssertionError):
            self.assertEqual(self.call(kind="md")["status"], "saved")
            self.assertEqual(dest.read_text(encoding="utf8").count("〔截图〕"), 3)
        with patch.object(export_files, "choose", return_value=None):
            self.assertEqual(self.call(kind="md")["status"], "cancelled")

    def test_revision_scope_and_dest(self):
        original = self.md.read_bytes()
        with self.assertRaises(ValueError):
            self.call(path="other.md")
        with self.assertRaises(ValueError):
            panel.route("tools/call", {"name": "export_shiye_log", "arguments": self.args})
        with patch.object(export_files, "choose", return_value=self.md):
            self.assertIn("error", self.call(kind="md"))
        self.assertEqual(self.md.read_bytes(), original)
        for changes in ({"action":"repair"}, {"action":"continue"}, {"kind":"unknown"}, {"token":"bad"}):
            with self.assertRaises(ValueError):
                self.call(**changes)
