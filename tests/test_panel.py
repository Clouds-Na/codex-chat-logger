import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "shiye", Path(__file__).resolve().parents[1] / "plugins/chat-logger/panel/server.py")
panel = importlib.util.module_from_spec(spec)
spec.loader.exec_module(panel)


class PanelTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.sid = "11111111-1111-1111-1111-111111111111"
        self.meta = {"threadId": self.sid}
        session = self.home / "sessions/2026/01/02" / f"rollout-test-{self.sid}.jsonl"
        session.parent.mkdir(parents=True)
        session.write_text(json.dumps(dict(type="session_meta", payload=dict(
            id=self.sid, cwd=str(self.home)))) + "\n", encoding="utf8")
        self.folder = self.home / "会话日志"
        self.folder.mkdir()
        self.path = self.folder / "测试.md"
        self.path.write_text(f"<!-- codex-session-id: {self.sid} -->\n"
                             "\n## 第 1 轮\n\n**用户：** 提问\n\n**AI：** 笔记\n"
                             "## 第 1 轮\n\n**用户：** 这是引用\n"
                             "\n## 第 2 轮\n\n**用户：** 继续\n\n**用户（补充）：** 新消息\n"
                             "\n**状态：** ⏹️ 用户主动中止\n", encoding="utf8")

    def test_host_scope(self):
        self.assertEqual(panel.browse({}, {"threadId": self.sid}, self.home)["error"], "thread")
        self.assertEqual(panel.browse({"threadId": "../"}, {}, self.home)["error"], "thread")
        self.path.write_text("<!-- codex-session-id: other -->\n", encoding="utf8")
        self.assertEqual(panel.browse(self.meta, {}, self.home)["error"], "empty")

    def test_search_sort_filter_and_detail(self):
        def read(**args):
            return panel.browse(self.meta, args, self.home)
        self.assertEqual(read()["total"], 2)
        self.assertEqual(read()["rows"][0]["n"], 2)
        self.assertEqual(read(oldest=True)["rows"][0]["n"], 1)
        self.assertEqual(read(query="笔记")["hits"], 1)
        self.assertEqual(read(kind="extra")["hits"], 1)
        self.assertEqual(read(kind="stop")["hits"], 1)
        self.assertIn("新消息", read(number=2)["turn"]["question"])
        self.assertEqual(read(number=3)["error"], "missing")
        self.path.rename(self.folder / "新名称.md")
        self.assertEqual(read()["title"], "新名称")

    def test_thread_resource(self):
        tool = panel.route("tools/list", {})["tools"][0]
        self.assertEqual(tool["_meta"]["openai/ui"]["entrypoints"], [{"type": "thread"}])
        uri = tool["_meta"]["ui"]["resourceUri"]
        html = panel.route("resources/read", {"uri": uri})["contents"][0]["text"]
        self.assertIn("ui/initialize", html)
        self.assertNotIn("__VERSION__", html)
        self.assertNotIn(self.sid, html)

    def test_reader(self):
        from unittest.mock import patch
        with patch.object(panel, "project", return_value=self.home):
            def call(name, **args):
                return panel.route("tools/call", {"name": name, "_meta": self.meta,
                                   "arguments": args})["structuredContent"]
            self.assertEqual(call("open_shiye")["rows"][0]["answer"][:2], "笔记")
            self.assertIn("新消息", call("read_shiye", number=2)["turn"]["question"])
        html = panel.html()
        self.assertNotIn("示例数据", html)
        self.assertNotIn("月球观测手册设计", html)
        self.assertIn("startViewTransition", html)
        self.assertIn("read_shiye", html)

    def test_paging_and_image_count(self):
        link = f"./images/{self.sid}/{'a'*64}.png"
        with self.path.open("a", encoding="utf8") as f:
            for n in range(3, 24):
                f.write(f"\n## 第 {n} 轮\n\n**用户：** {n}\n\n")
                if n == 3:
                    f.write(f"![截图 1]({link})\n\n![截图 2]({link})\n\n")
                f.write("**AI：** " + "答"*500 + "\n")
        def read(**args):
            return panel.browse(self.meta, dict(oldest=True, **args), self.home)
        self.assertEqual(read()["images"], 2)
        self.assertEqual(len(read()["rows"]), 10)
        for size in (5, 10, 20):
            self.assertEqual(len(read(pageSize=size)["rows"]), size)
            self.assertEqual(read(pageSize=size, page=1)["rows"][0]["n"], size+1)
            self.assertEqual(read(pageSize=size, page=100)["rows"][-1]["n"], 23)
        for invalid in (0, 6, 10.0, "10"):
            with self.assertRaises(ValueError):
                read(pageSize=invalid)
        self.assertEqual(len(read(number=3)["turn"]["answer"]), 500)
