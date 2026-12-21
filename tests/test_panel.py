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

        self.source = session
        self.header = session.read_bytes()
        self.turn(1, ["提问"], "笔记\n## 第 1 轮\n\n**用户：** 这是引用")
        self.turn(2, ["继续", "新消息"], None)
        self.addCleanup(panel.history._cache.clear)

    def turn(self, n, messages, answer, resume=False):
        import base64
        tid = str(n)
        def event(kind, **fields):
            return dict(type="event_msg", payload=dict(type=kind,turn_id=tid,**fields))
        rows = [event("task_started",turn_attribution=dict(turn_trigger="resume_interrupted_task" if resume else "composer"))]
        for m in messages:
            if isinstance(m, tuple):
                text, data = m
                url = "data:image/png;base64," + base64.b64encode(data).decode()
                rows.append(dict(type="response_item",payload=dict(type="message",role="user",
                    internal_chat_message_metadata_passthrough=dict(turn_id=tid),
                    content=[dict(type="input_image",image_url=url)])))
                content = [dict(type="text",text=text),dict(type="image")]
            else:
                content = [dict(type="text",text=m)]
            rows.append(event("item_completed",item=dict(type="UserMessage",content=content)))
        rows.append(event("turn_aborted",reason="interrupted") if answer is None else
                    event("task_complete",last_agent_message=answer))
        with self.source.open("ab") as out:
            for row in rows:
                out.write(json.dumps(row,ensure_ascii=False).encode()+b"\n")

    def test_manual_only_then_incremental(self):
        from unittest.mock import patch
        self.path.unlink()
        self.folder.rmdir()
        def read(**args):
            return panel.browse(self.meta,args,self.home)
        with patch.object(panel.history.log, "scan", wraps=panel.history.log.scan) as scan:
            self.assertEqual(read()["error"],"empty")
            self.assertEqual(read(query="提问")["error"],"empty")
            scan.assert_not_called()
            self.assertFalse(read(manual=True)["hasLog"])
            self.assertEqual(read()["total"],2)
            self.assertEqual(scan.call_count,1)
            offset=self.source.stat().st_size
            self.turn(3, [], "恢复完成", resume=True)
            self.assertEqual(read(number=2)["turn"]["answer"],"恢复完成")
            self.assertEqual(scan.call_args.args[1],offset)
            self.assertEqual(read()["total"],2)
            self.turn(4, ["新问题"], "完成")
            self.assertEqual(read(query="新问题")["hits"],1)
            self.assertFalse(self.folder.exists())
            self.source.write_bytes(self.header)
            self.turn(5,["覆盖"],"新")
            self.assertEqual(read()["total"],1)
            self.assertEqual(scan.call_args.args[1],0)
            self.source.unlink()
            self.assertEqual(read()["error"],"unavailable")

    def test_partial_and_compacted(self):
        read=lambda: panel.browse(self.meta,{},self.home)
        self.assertEqual(read()["total"],2)
        self.turn(3,["a"],"b")
        raw=self.source.read_bytes()
        self.source.write_bytes(raw[:-4])
        self.assertEqual(read()["total"],2)
        with self.source.open("ab") as out:
            out.write(raw[-4:])
            out.write(b'{"timestamp":"2026-01-02","ordinal":23,"type":"compacted","payload":{"text":"'+b'x'*140000+b'"}}\n')
        self.turn(4,["c"],"d")
        self.assertEqual(read()["total"],4)

    def test_cache_limits(self):
        from unittest.mock import patch
        cache=panel.history._cache
        cache.clear()
        for n in range(4):
            panel.history.read(self.source,str(n),True)
        self.assertEqual(len(cache),3)
        self.assertIsNone(panel.history.read(self.source,'0',False))
        panel.history.read(self.source,'1',False)
        panel.history.read(self.source,'4',True)
        self.assertIsNone(panel.history.read(self.source,'2',False))
        with patch.object(panel.history,'MAX_BYTES',10):
            self.assertEqual(len(panel.history.read(self.source,'4',True).turns),2)
            self.assertLessEqual(sum(c.cost for c in cache.values()),10)

    def test_source_identity_title_and_stale_archive(self):
        def read(**args):
            return panel.browse(self.meta,args,self.home)
        self.path.write_text(f"<!-- codex-session-id: {self.sid} -->\n手写内容",encoding="utf8")
        self.assertEqual(read()["total"],2)
        self.assertEqual(read(query="手写内容")["hits"],0)
        replacement = self.source.with_suffix(".new")
        replacement.write_bytes(self.source.read_bytes().replace("提问".encode(),"替换".encode()))
        replacement.replace(self.source)
        self.assertEqual(read(query="替换")["hits"],1)
        (self.home/"session_index.jsonl").write_text(
            json.dumps(dict(id=self.sid,thread_name="最新标题"))+"\n",encoding="utf8")
        self.path.unlink()
        data=read()
        self.assertEqual(data["title"],"最新标题")
        self.assertFalse(data["hasLog"])
        self.source.write_bytes(self.source.read_bytes().replace(self.sid.encode(),b"other"))
        self.assertEqual(read()["error"],"unavailable")

    def test_unreadable_markdown_allows_manual_read(self):
        from unittest.mock import patch
        with patch.object(panel,"find_log",side_effect=PermissionError):
            data=panel.browse(self.meta,dict(manual=True),self.home)
            self.assertEqual(data["total"],2)
            self.assertIsNone(data["revision"])

    def test_manual_image_without_archive(self):
        import base64
        from unittest.mock import patch
        self.path.unlink()
        self.folder.rmdir()
        gif=b"GIF89a;"
        self.turn(3,[("图",gif)],"ok")
        with patch.object(panel,"HOME",self.home):
            def call(tool,**args):
                return panel.route("tools/call",dict(name=tool,arguments=args,_meta=self.meta))["structuredContent"]
            self.assertEqual(call("open_shiye")["error"],"empty")
            self.assertEqual(call("read_shiye",manual=True,imagesOnly=True)["hits"],1)
            self.assertEqual(base64.b64decode(call("read_shiye_image",number=3,index=1)["chunk"]),gif)
            self.assertFalse(self.folder.exists())

    def test_host_scope(self):
        self.assertEqual(panel.browse({}, {"threadId": self.sid}, self.home)["error"], "thread")
        self.assertEqual(panel.browse({"threadId": "../"}, {}, self.home)["error"], "thread")
        self.path.write_text("<!-- codex-session-id: other -->\n", encoding="utf8")
        self.assertEqual(panel.browse(self.meta, {}, self.home)["error"], "empty")

    def test_settings_without_log(self):
        from unittest.mock import patch
        import os
        self.path.unlink()
        self.folder.rmdir()
        data = self.home / "prefs"
        def call(args=None):
            name = "read_shiye_settings" if args is None else "update_shiye_settings"
            return panel.route("tools/call", dict(name=name, _meta=self.meta,
                               arguments=args or {}))["structuredContent"]
        with patch.object(panel, "HOME", self.home), patch.dict(os.environ, PLUGIN_DATA=str(data)):
            before = call()
            self.assertTrue(before["enabled"])
            self.assertFalse(before["autoRebuild"])
            self.assertEqual(before["mode"], "inherit")
            self.assertFalse(data.exists())
            args = dict(revision=before["revision"], key="mode", value="off")
            self.assertIn("error", call(dict(args, value=True)))
            with self.assertRaises(ValueError):
                call(dict(args, cwd=str(self.home)))
            self.assertFalse(call(args)["enabled"])
            self.assertIn("error", call(dict(args, value="on")))
            self.assertEqual(call()["mode"], "off")
            self.assertFalse(self.folder.exists())

    def test_reading_preferences_reset_scope(self):
        log = panel.rebuild.log
        store = log.project_store(self.home, self.folder)
        other = log.project_store(self.home, self.home)
        def update(key, value, target=store):
            token = log.recording_settings(self.home, target)["revision"]
            return log.recording_settings(self.home, target, dict(revision=token, key=key, value=value))
        update("mode", "off", other)
        update("defaultOn", False)
        update("autoRebuild", True)
        update("pageSize", 5)
        update("order", "desc")
        update("startPage", "last")
        prefs = log.recording_settings(self.home, other)
        self.assertEqual((prefs["order"],prefs["pageSize"],prefs["startPage"]), ("desc",5,"last"))
        for key, value in (("pageSize", 6), ("order", True), ("reset", False)):
            with self.assertRaises(ValueError):
                update(key, value)
        original = self.path.read_bytes()
        prefs = update("reset", True)
        self.assertEqual((prefs["order"],prefs["pageSize"],prefs["startPage"]), ("asc",10,"first"))
        self.assertTrue(prefs["enabled"])
        self.assertFalse(prefs["autoRebuild"])
        self.assertEqual(log.recording_settings(self.home, other)["mode"], "off")
        self.assertEqual(self.path.read_bytes(), original)

    def test_descending_pages_and_context(self):
        from unittest.mock import patch
        for n in range(3,24):
            self.turn(n,["提问"+str(n)],"回复")
        def read(**args):
            with patch.object(panel, "HOME", self.home):
                return panel.route("tools/call", dict(name="read_shiye", _meta=self.meta,
                    arguments=dict(pageSize=5, order="desc", **args)))["structuredContent"]
        self.assertEqual([r["n"] for r in read(lastPage=True)["rows"]], [3,2,1])
        self.assertEqual(read(targetTurn=18)["page"], 1)
        self.assertEqual(read(targetTurn=1)["page"], 4)
        self.assertEqual(read(query="提问")["rows"][0]["n"], 23)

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
        with patch.object(panel, "HOME", self.home):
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
        for n in range(3,24):
            self.turn(n,[(str(n), b"bad")]*2 if n==3 else [str(n)],"答"*500)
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

    def image_fixture(self):
        import hashlib
        data = b"\x89PNG\r\n\x1a\n" + b"x"*panel.IMAGE_PART + b"IEND\xaeB\x60\x82"
        name = hashlib.sha256(data).hexdigest()+".png"
        directory = self.folder / "images" / self.sid
        directory.mkdir(parents=True)
        file = directory / name
        file.write_bytes(data)
        self.source.write_bytes(self.header)
        self.turn(1,[("原文〔截图〕",data),("第二张",data)],"答")
        return file

    def test_image_parts_and_positions(self):
        import base64
        file = self.image_fixture()
        def read(**args):
            return panel.browse(self.meta, dict(number=1, **args), self.home)
        turn = read()["turn"]
        self.assertEqual(turn["images"], 2)
        self.assertEqual(len(turn["sections"]), 3)
        self.assertIn("〔截图〕", turn["sections"][0])
        self.assertIn("第二张", turn["sections"][1])
        self.assertNotIn("refs", turn)
        self.assertEqual(read(index=1)["parts"], 2)
        self.assertEqual(read(index=2)["mime"], "image/png")
        payload = "".join(read(index=2, part=i)["chunk"] for i in range(2))
        self.assertEqual(base64.b64decode(payload, validate=True), file.read_bytes())
        for bad in (-1, 2, True, 0.0):
            self.assertIn("error", read(index=1, part=bad))
        for bad in (0, 3, False, "../"):
            self.assertIn("error", read(index=bad))

    def test_image_boundaries(self):
        from unittest.mock import patch
        file = self.image_fixture()
        args = {"number": 1, "index": 1}
        def read():
            return panel.browse(self.meta, args, self.home)
        self.assertEqual(panel.browse({}, args, self.home)["error"], "thread")
        with self.assertRaises(ValueError):
            panel.route("tools/call", dict(name="read_shiye_image", arguments=dict(args,path="outside")))
        with patch.object(panel, "IMAGE_LIMIT", 10):
            self.assertEqual(read()["error"], "large")
        file.write_bytes(b"changed")
        self.assertEqual(read()["parts"],2)
        file.unlink()
        self.assertEqual(read()["parts"],2)
        self.source.write_bytes(self.header)
        self.turn(1,[("坏图",b"bad")],"答")
        self.assertEqual(read()["error"],"invalid")

    def test_foreign_image_not_admitted(self):
        self.image_fixture()
        self.source.write_bytes(self.header)
        self.turn(1,[f"![截图 1](./images/{self.sid}/{'a'*64}.png)"],"答")
        self.assertEqual(panel.browse(self.meta, {}, self.home)["images"],0)
        self.assertIn("error",panel.browse(self.meta,dict(number=1,index=1),self.home))

    def test_search_roles_counts_and_excerpt(self):
        self.turn(3,["MCP 和 mcp","McP"],"甲"*1000+"MCP [a+b]")
        def read(**kwargs):
            return panel.browse(self.meta, dict(query=" mCp ", **kwargs),self.home)
        r = read()
        self.assertEqual((r['total'],r['hits'],r['occurrences']), (3,1,4))
        self.assertEqual(r['rows'][0]['matches'],4)
        self.assertIn("MCP",r['rows'][0]['answer'])
        self.assertEqual(read(role='user')['occurrences'],3)
        self.assertEqual(read(role='user')['rows'][0]['answer'],'')
        self.assertEqual(read(role='ai')['rows'][0]['question'],'')
        self.assertEqual(read(imagesOnly=True)['hits'],0)
        self.assertEqual(panel.browse(self.meta,dict(query='[a+b]'),self.home)['hits'],1)
        for args in [dict(query='a'*121),dict(query=1),dict(role='other'),dict(imagesOnly=1)]:
            with self.assertRaises(ValueError):
                panel.browse(self.meta,args,self.home)

    def test_search_filtered_pages(self):
        for i in range(3,24):
            self.turn(i,["例子"],"奇数" if i%2 else "偶数")
        r=panel.browse(self.meta,dict(query='奇数',role='ai',pageSize=5,page=1,oldest=True),self.home)
        self.assertEqual(r['hits'],11)
        self.assertEqual([row['n'] for row in r['rows']],[13,15,17,19,21])
        self.image_fixture()
        self.assertEqual(panel.browse(self.meta,dict(query='第二张',imagesOnly=True),self.home)['hits'],1)
        self.assertEqual(panel.browse(self.meta,dict(query='奇数'),self.home)['hits'],0)


class RebuildTests(unittest.TestCase):
    def setUp(self):
        from unittest.mock import patch
        self.home = Path(self.enter_temp())
        self.project = self.home / "work"
        self.project.mkdir()
        self.folder = self.project / "会话日志"
        self.md = self.folder / "演示.md"
        self.sid = "11111111-1111-1111-1111-111111111111"
        self.data = self.home / "plugin"
        self.src = self.home / "sessions/2026/01/01" / f"rollout-{self.sid}.jsonl"
        self.src.parent.mkdir(parents=True)
        self.src.write_text(json.dumps(dict(type="session_meta",payload=dict(
            id=self.sid,cwd=str(self.project))))+"\n",encoding="utf8")
        (self.home / "session_index.jsonl").write_text(json.dumps(dict(
            id=self.sid, thread_name="演示"))+"\n",encoding="utf8")
        for patcher in (patch.object(panel, "HOME", self.home),
                        patch.dict(panel.os.environ, PLUGIN_DATA=str(self.data))):
            patcher.start()
            self.addCleanup(patcher.stop)

    def enter_temp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return tmp.name

    def append(self, *events):
        with self.src.open("ab") as f:
            for event in events:
                f.write(json.dumps(dict(type="event_msg", payload=event)).encode()+b"\n")

    def turn(self, tid, finish=True):
        self.append(dict(type="task_started",turn_id=tid),dict(type="item_completed",turn_id=tid,
                    item=dict(type="UserMessage",content=[dict(type="text",text="Q"+tid)])))
        if finish:
            self.finish(tid)

    def finish(self, tid):
        self.append(dict(type="task_complete", turn_id=tid, last_agent_message="A"+tid))

    def build(self, **args):
        if not args:
            args["revision"]=panel.browse({"threadId":self.sid},{},self.home)["revision"]
        return panel.route("tools/call",dict(name="rebuild_shiye_log",arguments=args,
                           _meta={"threadId":self.sid}))["structuredContent"]

    def hook(self, tid):
        panel.rebuild.log.sync(dict(hook_event_name="Stop",session_id=self.sid,turn_id=tid,
                              transcript_path=str(self.src),cwd=str(self.project)),self.data,self.home,0)

    def test_create_backup_and_increment(self):
        self.turn("1")
        self.turn("2",False)
        first=self.build()
        self.assertEqual(first["count"],1)
        self.assertIsNone(first["backup"])
        original=self.md.read_bytes()
        self.md.write_bytes(original+b"annotation")
        second=self.build()
        self.assertEqual((self.folder/second["backup"]).read_bytes(),original+b"annotation")
        self.assertEqual(self.md.read_bytes(),original)
        self.finish("2")
        self.hook("2")
        self.hook("2")
        self.assertEqual(self.md.read_bytes(),original+panel.rebuild.log.render(2,["Q2"],"A2"))
        self.md.unlink()
        self.assertEqual(self.build()["count"],2)
        self.assertEqual(len(list(self.folder.glob("*.md"))),1)

    def test_reject_stale_or_unscoped(self):
        self.turn("1")
        token=panel.rebuild.revision(self.sid,None)
        self.assertEqual(self.build()["count"],1)
        self.assertIn("error",self.build(revision=token))
        with self.assertRaises(ValueError):
            self.build(revision=token,path="arbitrary")
        with self.assertRaises(ValueError):
            panel.route("tools/call",dict(name="rebuild_shiye_log",arguments=dict(revision=token)))
        self.assertFalse((self.folder/".backups").exists())

    def test_recover_state_write(self):
        from unittest.mock import patch
        self.turn("1")
        self.build()
        self.turn("2")
        log=panel.rebuild.log
        save=log.save
        def fail_checkpoint(path, state):
            if path.name==self.sid+".json":
                raise OSError()
            save(path,state)
        with patch.object(log,"save",side_effect=fail_checkpoint):
            self.assertIn("待恢复", self.build()["error"])
        self.assertTrue(list(self.data.rglob("*.txn")))
        self.turn("3")
        self.hook("3")
        self.assertFalse(list(self.data.rglob("*.txn")))
        self.assertEqual(self.md.read_bytes().count(b"## "),3)
        self.assertEqual(json.loads(next(self.data.rglob(self.sid+".json")).read_bytes())["count"],3)

    def test_empty_truncated_and_duplicate(self):
        self.assertIn("error",self.build())
        self.assertFalse(self.md.exists())
        self.turn("1")
        self.build()
        old=self.md.read_bytes()
        copy=self.folder/"copy.md"
        copy.write_bytes(old)
        self.assertIn("error",self.build())
        copy.unlink()
        self.src.write_bytes(self.src.read_bytes().splitlines(keepends=True)[0])
        self.assertIn("error",self.build())
        self.assertEqual(self.md.read_bytes(),old)

    def test_same_title_other_session(self):
        self.folder.mkdir()
        self.md.write_bytes(b"private notes")
        self.turn("1")
        self.assertEqual(self.build()["filename"],"演示 (2).md")
        self.assertEqual(self.md.read_bytes(),b"private notes")
        self.assertEqual(self.build()["filename"],"演示 (2).md")

    def test_quoted_round_heading(self):
        self.turn("1",False)
        self.append(dict(type="task_complete",turn_id="1",last_agent_message="引用\n## 第 1 轮\n\n**用户：** 示例"))
        self.assertEqual(self.build()["count"],1)
        self.assertEqual(self.build()["count"],1)
