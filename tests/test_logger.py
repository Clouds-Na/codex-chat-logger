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
            102, "你好", "第一行\n\n~~~py\nprint(1)\n~~~"))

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

    def test_repeated_records_and_unsupported_turn(self):
        done = self.turn(1)
        self.append(done)
        done = self.turn(2, finish=False)
        self.append(dict(type="item_completed", turn_id="turn-2",
                         item=dict(type="UserMessage", content=[dict(type="text", text="追加")])), done)
        self.turn(3)
        self.run_hook()
        self.assertEqual(self.output().read_bytes().count(b"**AI"), 2)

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
