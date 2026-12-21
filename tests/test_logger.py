import base64
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1] / "plugins/chat-logger"
sys.path.insert(0, str(ROOT / "scripts"))
import logger

PNG = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
GIF = "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw=="


def line(**fields):
    return json.dumps(fields, ensure_ascii=False).encode() + b"\n"


class SyncTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.data = self.home / "data"
        self.project = self.home / "中文 Project"
        self.project.mkdir()
        self.logs = self.project / "会话日志"
        self.index = self.home / "session_index.jsonl"
        self.select("s1")

    def select(self, sid):
        self.sid = sid
        self.source = self.home / (sid + ".jsonl")
        self.source.write_bytes(line(type="session_meta", payload={"id": sid}))
        self.event = dict(session_id=sid, cwd=str(self.project), hook_event_name="Stop",
                          transcript_path=str(self.source))
        self.title("日志")

    def title(self, name):
        with self.index.open("ab") as f:
            f.write(line(id=self.sid, thread_name=name))

    def append(self, *rows):
        with self.source.open("ab") as f:
            for row in rows:
                f.write(line(type="event_msg", payload=row))

    def turn(self, n, text="你好", answer="OK", finish=True):
        tid = f"turn-{n}"
        self.event["turn_id"] = tid
        def item(role, body, phase=None):
            return dict(type="item_completed", turn_id=tid,
                        item=dict(type=role, phase=phase, content=[dict(type="text", text=body)]))
        self.append(dict(type="task_started", turn_id=tid),
                    item("UserMessage", text),
                    item("AgentMessage", "处理中", "commentary"),
                    item("AgentMessage", answer, "final_answer"))
        done = dict(type="task_complete", turn_id=tid, last_agent_message=answer)
        if finish:
            self.append(done)
        return done

    def run_hook(self, wait=0):
        logger.sync(self.event, self.data, self.home, wait)

    def state(self):
        return next(self.data.rglob(self.sid + ".json"))

    def output(self):
        return self.logs / "日志.md"

    def set_pref(self, key, value):
        self.data.mkdir(exist_ok=True)
        store = logger.project_store(self.data, self.project)
        rev = logger.recording_settings(self.data, store)["revision"]
        return logger.recording_settings(self.data, store, dict(key=key, value=value, revision=rev))

    def test_pause_both_hooks_and_override(self):
        self.turn(1)
        self.set_pref("defaultOn", False)
        for event in ("Stop", "Interrupt"):
            self.event["hook_event_name"] = event
            self.run_hook()
        self.assertFalse(self.logs.exists())
        self.assertFalse((self.data / "sync").exists())
        self.set_pref("mode", "on")
        self.run_hook()
        self.assertTrue(self.output().exists())
        other = logger.project_store(self.data, self.home)
        self.assertFalse(logger.recording_settings(self.data, other)["enabled"])
        self.set_pref("mode", "off")
        self.set_pref("defaultOn", True)
        before = self.state().read_bytes(), self.output().read_bytes()
        self.turn(2)
        self.run_hook()
        self.assertEqual(before, (self.state().read_bytes(), self.output().read_bytes()))
        self.set_pref("mode", "inherit")
        self.turn(3)
        self.run_hook()
        self.run_hook()
        self.assertEqual(json.loads(self.state().read_bytes())["count"], 3)
        self.assertEqual(self.output().read_text(encoding="utf8").count("## 第 2 轮"), 1)

    def test_auto_rebuild_preference(self):
        self.turn(1)
        self.run_hook()
        self.state().with_name(".dev.json").write_bytes(line(DEV_AUTO_REBUILD=True))
        self.assertTrue(self.set_pref("mode", "off")["autoRebuild"])
        self.output().unlink()
        self.turn(2)
        self.run_hook()
        self.assertFalse(self.output().exists())
        self.set_pref("autoRebuild", False)
        self.set_pref("mode", "on")
        with self.assertRaises(logger.Conflict):
            self.run_hook()
        self.assertFalse(self.output().exists())
        self.set_pref("autoRebuild", True)
        self.run_hook()
        self.assertEqual(json.loads(self.state().read_bytes())["count"], 2)

    def test_invalid_recording_file_stops_writes(self):
        self.turn(1)
        self.data.mkdir()
        for raw in (b"{", b'{"defaultOn":"false","projects":{}}'):
            (self.data / "recording.json").write_bytes(raw)
            with self.assertRaises(logger.Conflict):
                self.run_hook()
            self.assertFalse(self.logs.exists())

    def photo(self, key, urls, text="", tid="photo", source_tid=None, count=None):
        self.event["turn_id"] = tid
        response = dict(type="message", role="user",
                        internal_chat_message_metadata_passthrough={"turn_id": source_tid or tid},
                        content=[dict(type="input_image", image_url=u) for u in urls])
        with self.source.open("ab") as stream:
            stream.write(line(type="response_item", payload=response))
        content = [dict(type="text", text=text)] if text else []
        for _ in range(len(urls) if count is None else count):
            content.append(dict(type="local_image", path="missing.png"))
        self.append(dict(type="item_completed", turn_id=tid,
                         item=dict(type="UserMessage", id=key, content=content)))

    def finish_photo(self):
        self.append(dict(type="task_complete", turn_id=self.event["turn_id"],
                         last_agent_message="完成"))
        self.run_hook()

    def test_order_multi_photo_followup_and_dedup(self):
        self.photo("a", [PNG, GIF], "看看")
        self.photo("a", [PNG, GIF], "看看")
        self.photo("b", [PNG], "补充")
        self.finish_photo()
        body = self.output().read_text(encoding="utf8")
        self.assertEqual(body.count("![截图"), 3)
        self.assertEqual(body.count("**用户（补充）：**"), 1)
        self.assertLess(body.index(".png)"), body.index(".gif)"))
        self.assertLess(body.index(".gif)"), body.index("补充"))
        self.assertLess(body.index("补充"), body.rindex(".png)"))
        for url, ext in [(PNG, "png"), (GIF, "gif")]:
            data = base64.b64decode(url.split(",")[1])
            path = f"images/s1/{logger.digest(data)}.{ext}"
            self.assertIn(f"](./{path})", body)
            self.assertEqual((self.logs / path).read_bytes(), data)
        self.assertEqual(len(list((self.logs / "images/s1").iterdir())), 2)

    def test_image_only_incremental_rename_and_rebuild(self):
        self.turn(1)
        self.run_hook()
        self.assertFalse((self.logs / "images").exists())
        self.photo("a", [PNG])
        self.finish_photo()
        original = self.output().read_bytes()
        self.assertIn(b"![", original)
        image = next(self.logs.rglob("*.png"))
        stamp = image.stat().st_mtime_ns
        self.title("新名称")
        self.turn(3)
        with patch.object(logger, "store_image", side_effect=AssertionError):
            self.run_hook()
        renamed = self.logs / "新名称.md"
        result = renamed.read_bytes()
        self.assertTrue(result.startswith(original))
        self.state().with_name(".dev.json").write_bytes(line(DEV_AUTO_REBUILD=True))
        renamed.unlink()
        self.run_hook()
        self.assertEqual(image.stat().st_mtime_ns, stamp)
        self.assertEqual(renamed.read_bytes(), result)
        renamed.unlink()
        image.unlink()
        self.run_hook()
        self.assertTrue(image.exists())
        self.assertEqual(renamed.read_bytes(), result)

    def test_bad_image_and_ambiguous_association(self):
        self.photo("a", [PNG], "保留文字", source_tid="other")
        self.photo("b", [PNG, GIF], count=1)
        self.photo("c", ["data:image/png;base64,??", "https://example.org/a.png",
                         "data:image/png;base64,YWJj"])
        self.finish_photo()
        body = self.output().read_text(encoding="utf8")
        self.assertEqual(body.count("未能保存"), 5)
        self.assertIn("保留文字", body)
        self.assertIn("**AI：** 完成", body)
        self.assertFalse((self.logs / "images").exists())

    def test_photo_interrupted_then_resumed(self):
        self.photo("a", [PNG])
        self.append(dict(type="turn_aborted", turn_id="photo", reason="interrupted"))
        self.event["hook_event_name"] = "Interrupt"
        self.run_hook()
        self.execution("b", resume=True, answer="看到了")
        self.run_hook()
        body = self.output().read_text(encoding="utf8")
        self.assertEqual(body.count("![截图"), 1)
        self.assertLess(body.index("![截图"), body.index("用户主动中止"))
        self.assertEqual(body.count("## 第"), 1)
        self.assertIn("看到了", body)

    def test_legacy_text_only_photo_recovery(self):
        self.photo("a", [PNG], "第一张")
        self.logs.mkdir()
        legacy = b"<!-- codex-session-id: s1 -->\n" + logger.render(1, ["第一张"], "完成")
        self.output().write_bytes(legacy)
        self.finish_photo()
        self.assertEqual(self.output().read_bytes(), legacy)

    def test_image_directory_conflict_preserves_text(self):
        self.logs.mkdir()
        (self.logs / "images").write_bytes(b"personal")
        self.photo("a", [PNG], "问题")
        self.finish_photo()
        self.assertEqual((self.logs / "images").read_bytes(), b"personal")
        body = self.output().read_text(encoding="utf8")
        self.assertIn("未能保存", body)
        self.assertIn("问题", body)

    def execution(self, tid, messages=(), resume=False, answer=None, reason="interrupted"):
        trigger = "resume_interrupted_task" if resume else "composer"
        self.event.update(turn_id=tid, hook_event_name="Stop" if answer else "Interrupt")
        self.append(dict(type="task_started", turn_id=tid,
                         turn_attribution=dict(turn_trigger=trigger, parent_turn_id=None)))
        for i, text in enumerate(messages):
            self.append(dict(type="item_completed", turn_id=tid, item=dict(
                type="UserMessage", id=str(i), content=[dict(type="text", text=text)])))
        self.append(dict(type="item_completed", turn_id=tid, item=dict(
            type="AgentMessage", phase="commentary", content=[dict(text="执行中")])))
        if answer:
            self.append(dict(type="task_complete", turn_id=tid, last_agent_message=answer))
        else:
            self.append(dict(type="turn_aborted", turn_id=tid, reason=reason))

    def test_interrupt_resume_chain_and_rebuild(self):
        self.execution("a", ["问题", "补充"])
        self.run_hook()
        first = self.output().read_bytes()
        self.assertNotIn(b"**AI", first)
        self.assertEqual(json.loads(self.state().read_bytes())["pending_interrupted_turn"], "a")
        self.execution("b", resume=True)
        self.run_hook()
        self.run_hook()
        self.assertTrue(self.output().read_bytes().startswith(first))
        self.execution("c", ["改用中文"], resume=True, answer="完成")
        self.run_hook()
        self.run_hook()
        expected = ("<!-- codex-session-id: s1 -->\n\n## 第 1 轮\n\n**用户：** 问题"
                    "\n\n**用户（补充）：** 补充\n\n**状态：** ⏹️ 用户主动中止"
                    "\n\n**状态：** ▶️ 用户恢复任务\n\n**状态：** ⏹️ 用户主动中止"
                    "\n\n**状态：** ▶️ 用户恢复任务\n\n**用户（补充）：** 改用中文"
                    "\n\n**AI：** 完成\n").encode()
        self.assertEqual(self.output().read_bytes(), expected)
        state = json.loads(self.state().read_bytes())
        self.assertEqual(state["count"], 1)
        self.assertIsNone(state["pending_interrupted_turn"])
        self.state().unlink()
        self.run_hook()
        self.assertEqual(self.output().read_bytes(), expected)
        self.state().with_name(".dev.json").write_bytes(line(DEV_AUTO_REBUILD=True))
        self.output().unlink()
        self.run_hook()
        self.assertEqual(self.output().read_bytes(), expected)

    def test_new_question_after_interrupt_and_late_hook(self):
        self.execution("a", ["旧问题"])
        late = self.event.copy()
        self.execution("b", ["新问题"], answer="新答案")
        self.run_hook()
        before = self.output().read_bytes()
        logger.sync(late, self.data, self.home, 0)
        self.assertEqual(before, self.output().read_bytes())
        self.assertTrue(before.endswith(logger.render(2, ["新问题"], "新答案")))
        self.assertEqual(before.count(b"**AI"), 1)
        self.assertIsNone(json.loads(self.state().read_bytes())["pending_interrupted_turn"])

    def test_unrelated_abort_and_unmatched_resume(self):
        self.execution("a", ["旧问题"], reason="replaced")
        self.execution("b", resume=True, answer="无法关联")
        self.execution("c", ["新问题"], answer="正确")
        self.run_hook()
        self.assertEqual(self.output().read_bytes(), b"<!-- codex-session-id: s1 -->\n"
                         + logger.render(1, ["新问题"], "正确"))

    def test_resume_commit_recovery(self):
        self.execution("a", ["问题"])
        self.run_hook()
        self.execution("b", resume=True, answer="回答")
        with patch.object(logger, "save", side_effect=OSError):
            with self.assertRaises(OSError):
                self.run_hook()
        before = self.output().read_bytes()
        self.run_hook()
        self.assertEqual(before, self.output().read_bytes())
        self.assertEqual(before.count(b"**AI"), 1)

    def test_orphan_resume_cannot_append_to_previous_answer(self):
        self.execution("a", ["原问题"], answer="原回答")
        self.run_hook()
        original = self.output().read_bytes()
        self.execution("b", ["追加"], resume=True, answer="无法关联")
        with self.assertRaises(logger.Conflict):
            self.run_hook()
        self.assertEqual(self.output().read_bytes(), original)
        self.execution("c", ["新问题"], answer="新回答")
        self.run_hook()
        self.assertEqual(self.output().read_bytes(), original + logger.render(2, ["新问题"], "新回答"))

    def test_interrupt_defers_slow_import(self):
        self.execution("a", ["问题"])
        with patch.object(logger.time, "monotonic", side_effect=[0, 2, 2]):
            self.run_hook(wait=15)
        self.assertFalse(self.logs.exists())
        self.execution("b", resume=True, answer="完成")
        self.run_hook()
        self.assertEqual(self.output().read_bytes().count(b"## "), 1)
        self.assertIn("用户主动中止".encode(), self.output().read_bytes())

    def test_interrupt_before_event_and_partial_resume(self):
        self.event.update(turn_id="a", hook_event_name="Interrupt")
        self.run_hook()
        self.assertFalse(self.logs.exists())
        self.execution("a", ["问题"])
        self.append(dict(type="task_started", turn_id="b",
                         turn_attribution=dict(turn_trigger="resume_interrupted_task")))
        self.run_hook()
        self.append(dict(type="task_complete", turn_id="b", last_agent_message="回答"))
        self.event.update(turn_id="b", hook_event_name="Stop")
        self.run_hook()
        self.assertEqual(self.output().read_bytes().count(b"## "), 1)
        self.assertIn("用户恢复任务".encode(), self.output().read_bytes())

    def test_interrupt_command(self):
        self.execution("a", ["问题"])
        hook = json.loads((ROOT / "hooks/hooks.json").read_bytes())["hooks"]["Interrupt"][0]["hooks"][0]
        self.assertTrue(hook["async"])
        self.assertLessEqual(hook["timeout"], 3)
        env = dict(os.environ, PLUGIN_ROOT=str(ROOT), PLUGIN_DATA=str(self.data),
                   CODEX_HOME=str(self.home))
        out = subprocess.check_output(hook["command"], shell=True, env=env, cwd=self.project,
                                      input=json.dumps(self.event).encode(), timeout=hook["timeout"])
        self.assertEqual(json.loads(out), {})
        self.assertIn("用户主动中止".encode(), self.output().read_bytes())

    def test_lazy_incremental_and_idempotent(self):
        for n in range(120):
            self.title("日志")
        for n in range(101):
            self.turn(n)
        self.assertFalse(self.logs.exists())
        self.run_hook()
        initial = self.output().read_bytes()
        self.assertEqual(initial.count(b"**AI"), 101)
        self.assertNotIn("处理中".encode(), initial)
        self.run_hook()
        self.assertEqual(self.output().read_bytes(), initial)
        previous = self.source.stat().st_size
        self.turn(101, answer="第一行\n\n~~~py\nprint(1)\n~~~")
        with patch.object(logger, "scan", wraps=logger.scan) as scanner:
            self.run_hook()
            self.assertEqual(scanner.call_args.args[1], previous)
        self.assertEqual(list(self.logs.iterdir()), [self.output()])
        self.assertEqual(self.output().read_bytes(), initial + logger.render(
            102, ["你好"], "第一行\n\n~~~py\nprint(1)\n~~~"))

    def test_current_turn_arrives_after_stop(self):
        done = self.turn(1, finish=False)
        timer = threading.Timer(.15, self.append, args=(done,))
        timer.start()
        self.addCleanup(timer.join)
        self.run_hook(3)
        self.assertIn(b"OK", self.output().read_bytes())

    def test_partial_line_and_missing_title(self):
        done = self.turn(1, finish=False)
        raw = line(type="event_msg", payload=done)
        with self.source.open("ab") as f:
            f.write(raw[:-3])
        with self.assertRaises(logger.Conflict):
            self.run_hook()
        self.assertFalse(self.logs.exists())
        with self.source.open("ab") as f:
            f.write(raw[-3:])
        self.index.write_bytes(b"")
        with self.assertRaises(logger.Conflict):
            self.run_hook()
        self.title("日志")
        self.run_hook()
        self.assertTrue(self.output().exists())

    def test_rename_and_collision(self):
        self.turn(1)
        self.run_hook()
        original = self.output().read_bytes()
        self.select("s2")
        self.turn(1)
        self.run_hook()
        self.turn(2)
        self.run_hook()
        other = self.logs / "日志 (2).md"
        self.assertEqual(other.read_bytes().count(b"**AI"), 2)
        self.title("改名/测试")
        self.turn(3)
        self.run_hook()
        self.assertFalse(other.exists())
        self.assertEqual(self.output().read_bytes(), original)
        self.assertEqual((self.logs / "改名_测试.md").read_bytes().count(b"**AI"), 3)

    def test_recover_state_and_interrupted_commit(self):
        self.turn(1)
        self.run_hook()
        self.turn(2)
        with patch.object(logger, "save", side_effect=OSError):
            with self.assertRaises(OSError):
                self.run_hook()
        self.run_hook()
        self.state().unlink()
        self.output().rename(self.logs / "手动改名.md")
        self.turn(3)
        self.run_hook()
        self.assertEqual(self.output().read_bytes().count(b"**AI"), 3)
        self.assertEqual(json.loads(self.state().read_bytes())["count"], 3)

    def test_conflict(self):
        self.turn(1)
        self.run_hook()
        self.turn(2)
        self.output().write_bytes(self.output().read_bytes() + b"USER EDIT")
        with self.assertRaises(logger.Conflict):
            self.run_hook()
        self.assertTrue(self.output().read_bytes().endswith(b"USER EDIT"))

    def test_crash_after_rename(self):
        self.turn(1)
        self.run_hook()
        self.title("新名字")
        self.turn(2)
        save = logger.save
        def fail_commit(path, state):
            if "renaming" not in state:
                raise OSError("interrupted")
            save(path, state)
        with patch.object(logger, "save", side_effect=fail_commit):
            with self.assertRaises(OSError):
                self.run_hook()
        self.run_hook()
        self.assertEqual((self.logs / "新名字.md").read_bytes().count(b"**AI"), 2)
        self.assertFalse(self.output().exists())

    def test_repeated_records_and_followup_without_item_id(self):
        done = self.turn(1)
        self.append(done)
        done = self.turn(2, finish=False)
        self.append(dict(type="item_completed", turn_id="turn-2",
                         item=dict(type="UserMessage", content=[dict(type="text", text="追加")])), done)
        self.turn(3)
        self.run_hook()
        body = self.output().read_text(encoding="utf-8")
        self.assertEqual(body.count("**AI：** OK"), 3)
        self.assertEqual(body.count("**用户（补充）：** 追加"), 1)
        self.assertNotIn("补充", body.split("## 第 3 轮")[1])

    def test_three_followups_replay_and_incremental(self):
        self.turn(1)
        self.run_hook()
        prefix = self.output().read_bytes()
        self.event["turn_id"] = "turn-2"

        def user(key, text):
            return dict(type="item_completed", turn_id="turn-2",
                        item=dict(type="UserMessage", id=key,
                                  content=[dict(type="text", text=text)]))

        self.append(user("a", "最初的任务"), user("b", "继续"),
                    dict(type="item_completed", turn_id="turn-2",
                         item=dict(type="AgentMessage", phase="commentary",
                                   content=[dict(text="进度说明")])),
                    user("b", "继续"), user("c", "继续"), user("d", "可以停止了"))
        with self.assertRaises(logger.Conflict):
            self.run_hook()
        self.assertEqual(self.output().read_bytes(), prefix)
        self.append(dict(type="item_completed", turn_id="turn-2",
                         item=dict(type="AgentMessage", phase="final_answer",
                                   content=[dict(text="完成")])),
                    dict(type="task_complete", turn_id="turn-2"))
        expected = prefix + (
            "\n## 第 2 轮\n\n**用户：** 最初的任务\n\n**用户（补充）：** 继续"
            "\n\n**用户（补充）：** 继续\n\n**用户（补充）：** 可以停止了\n\n**AI：** 完成\n"
        ).encode()
        self.run_hook()
        self.run_hook()
        self.assertEqual(self.output().read_bytes(), expected)
        other = self.home / "fresh"
        other.mkdir()
        logger.sync(dict(self.event, cwd=str(other)), self.data, self.home, 0)
        self.assertEqual((other / "会话日志/日志.md").read_bytes(), expected)

    def test_mixed_layout_state_recovery(self):
        self.turn(1)
        self.logs.mkdir()
        legacy = "<!-- codex-session-id: s1 -->\n\n## 第 1 轮\n\n**用户：**\n\n你好\n\n**AI：**\n\nOK\n"
        self.output().write_bytes(legacy.encode())
        self.turn(2)
        self.run_hook()
        self.state().unlink()
        self.turn(3)
        self.run_hook()
        body = self.output().read_text(encoding="utf-8")
        self.assertTrue(body.startswith(legacy))
        self.assertEqual(body.count("**AI：** OK"), 2)

    def test_block_markdown_starts_on_own_line(self):
        self.turn(1, text="## 标题", answer="~~~python\nprint(1)\n~~~")
        self.run_hook()
        body = self.output().read_text(encoding="utf-8")
        self.assertIn("**用户：**\n\n## 标题", body)
        self.assertIn("**AI：**\n\n~~~python\nprint(1)\n~~~", body)

    def test_multiple_headers_after_losing_state(self):
        self.turn(1)
        self.run_hook()
        self.state().unlink()
        (self.logs / "副本.md").write_bytes(self.output().read_bytes())
        self.turn(2)
        with self.assertRaises(logger.Conflict):
            self.run_hook()
        self.assertEqual(self.output().read_bytes().count(b"**AI"), 1)

    def test_replaced_source(self):
        self.turn(1)
        self.run_hook()
        self.source.write_bytes(line(type="session_meta", payload={"id": self.sid}))
        with self.assertRaises(logger.Conflict):
            self.run_hook()

    def test_deleted_log_requires_explicit_local_boolean(self):
        self.turn(1)
        self.run_hook()
        state = self.state()
        before = state.read_bytes()
        settings = state.with_name(".dev.json")
        self.output().unlink()
        self.turn(2)
        for value in (None, '{}', '{', '{"DEV_AUTO_REBUILD":false}',
                      '{"DEV_AUTO_REBUILD":"true"}', '{"DEV_AUTO_REBUILD":1}'):
            with self.subTest(value=value):
                if value is not None:
                    settings.write_text(value, encoding="utf-8")
                with self.assertRaises(logger.Conflict):
                    self.run_hook()
                self.assertFalse(self.output().exists())
                self.assertEqual(state.read_bytes(), before)

    def test_dev_rebuild_waits_then_resumes_incremental(self):
        self.turn(1)
        self.run_hook()
        state = self.state()
        state.with_name(".dev.json").write_bytes(line(DEV_AUTO_REBUILD=True))
        before = state.read_bytes()
        first = self.output().read_bytes()
        self.output().unlink()
        done = self.turn(2, finish=False)
        with self.assertRaises(logger.Conflict):
            self.run_hook()
        self.assertFalse(self.output().exists())
        self.assertEqual(state.read_bytes(), before)
        self.append(done)
        with patch.object(logger, "scan", wraps=logger.scan) as scanner:
            self.run_hook()
            self.assertEqual(scanner.call_args.args[1], 0)
        self.run_hook()
        self.assertEqual(self.output().read_bytes(), first + logger.render(2, ["你好"], "OK"))
        offset = self.source.stat().st_size
        self.turn(3)
        with patch.object(logger, "scan", wraps=logger.scan) as scanner:
            self.run_hook()
            self.assertEqual(scanner.call_args.args[1], offset)
        self.assertEqual(json.loads(state.read_bytes())["count"], 3)

    def test_dev_rebuild_protects_renamed_or_replaced_file(self):
        self.turn(1)
        self.run_hook()
        self.state().with_name(".dev.json").write_bytes(line(DEV_AUTO_REBUILD=True))
        other = self.logs / "手动改名.md"
        self.output().rename(other)
        self.turn(2)
        with self.assertRaises(logger.Conflict):
            self.run_hook()
        self.assertFalse(self.output().exists())
        other.rename(self.output())
        self.output().write_bytes(b"personal notes")
        with self.assertRaises(logger.Conflict):
            self.run_hook()
        self.assertEqual(self.output().read_bytes(), b"personal notes")

    def test_dev_rebuild_rejects_truncated_source(self):
        self.turn(1)
        self.run_hook()
        state = self.state()
        before = state.read_bytes()
        state.with_name(".dev.json").write_bytes(line(DEV_AUTO_REBUILD=True))
        self.output().unlink()
        self.source.write_bytes(line(type="session_meta", payload={"id": self.sid}))
        self.turn(2)
        with self.assertRaises(logger.Conflict):
            self.run_hook()
        self.assertFalse(self.output().exists())
        self.assertEqual(state.read_bytes(), before)

    def test_launch_two_processes(self):
        self.turn(1)
        hook = json.loads((ROOT / "hooks/hooks.json").read_bytes())["hooks"]["Stop"][0]["hooks"][0]
        self.assertTrue(hook["async"])
        env = dict(os.environ, PLUGIN_ROOT=str(ROOT), PLUGIN_DATA=str(self.data),
                   CODEX_HOME=str(self.home))
        workers = [subprocess.Popen(hook["command"], shell=True, env=env, cwd=self.project,
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE) for _ in range(2)]
        for worker in workers:
            worker.stdin.write(json.dumps(self.event).encode())
            worker.stdin.close()
        for worker in workers:
            self.assertEqual(worker.wait(timeout=10), 0)
            with worker.stdout as output:
                self.assertEqual(json.load(output), {})
        self.assertEqual(self.output().read_bytes().count(b"**AI"), 1)

    def test_protect_unrelated_file(self):
        self.logs.mkdir()
        self.output().write_text("existing", encoding="utf-8")
        self.turn(1)
        self.run_hook()
        self.assertEqual(self.output().read_bytes(), b"existing")
        self.assertTrue((self.logs / "日志 (2).md").exists())
        self.assertEqual(logger.safe_name("CON.txt"), "_CON.txt")


if __name__ == "__main__":
    unittest.main()
