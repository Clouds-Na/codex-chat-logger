"""Build one export from host-selected history, independently of project logs."""
from pathlib import Path
import secrets
import tempfile
import threading
from urllib.parse import quote

import export_files
import logger as log
import rebuild


class Snapshot:
    def __init__(self, sid, kind):
        self.sid, self.kind = sid, kind
        self.tmp = tempfile.TemporaryDirectory(prefix="shiye-export-")
        self.stage = Path(self.tmp.name)
        self.photos = {}
        self.count = self.images = self.missing = 0

    def prompt(self, message, stream):
        if isinstance(message, str):
            return message
        self.images += message.count
        parts = [message.text] if message.text.strip() else []
        if self.kind == "md":
            parts.extend(["〔截图〕"] * message.count)
        else:
            for number, url in enumerate(log.image_urls(message, stream), 1):
                try:
                    name = Path(log.store_image(self.stage, self.sid, url)).name
                except ValueError:
                    self.missing += 1
                    parts.append("〔截图缺失〕")
                    continue
                self.photos[name] = self.stage / "images" / self.sid / name
                parts.append(f"![截图 {number}](./{quote(self.assets)}/{name})")
        return ("" if message.text.strip() else "\n\n") + "\n\n".join(parts)

    def prepare(self, home):
        source, cwd = rebuild.session_source(home, self.sid)
        self.protected = cwd / "会话日志"
        title = log.title_for(home / "session_index.jsonl", self.sid)
        stem = log.safe_name(title or "会话-" + self.sid[-8:])
        self.markdown, self.assets = stem + ".md", stem + ".assets"
        self.document = self.stage / "export.md"
        with source.open("rb") as stream, self.document.open("xb") as out:
            segments, *_ = log.scan(stream, 0, None, [])
            for segment in segments:
                if not segment.resumed:
                    self.count += 1
                messages = [self.prompt(m, stream) for m in segment.messages]
                out.write(log.render(self.count, messages, segment.answer,
                                     segment.resumed, segment.interrupted))
        if not self.count:
            raise log.Conflict("当前会话还没有可导出的已结束对话。")

    def stats(self):
        return dict(count=self.count, images=self.images, missing=self.missing, files=len(self.photos))

    def deliver(self, data):
        if self.kind == "copy":
            export_files.copy_files(data, self.markdown, self.document.read_bytes(), self.photos, self.assets)
            return dict(self.stats(), status="copied", filename=self.markdown)
        dest = export_files.choose(Path(self.markdown).with_suffix("." + self.kind).name)
        if dest is None:
            return dict(status="cancelled")
        export_files.save(dest, self.protected, self.markdown, self.document.read_bytes(),
                          self.photos, self.assets, self.kind == "zip")
        return dict(self.stats(), status="saved", filename=dest.name)


# Only an incomplete snapshot needs to survive a second MCP request.
_pending = {}
_lock = threading.Lock()


def _expire(key):
    with _lock:
        entry = _pending.pop(key, None)
    if entry:
        entry[0].tmp.cleanup()


def export(home, data, sid, kind, action, token=None):
    if action != "check":
        with _lock:
            entry = _pending.pop((sid, kind, token), None)
        if not entry:
            raise log.Conflict("导出预览已失效，请重新导出。")
        snap, timer = entry
        timer.cancel()
    else:
        snap = Snapshot(sid, kind)
    retained = False
    try:
        if action == "cancel":
            return dict(status="cancelled")
        if action == "check":
            try:
                snap.prepare(home)
            except (ValueError, KeyError, TypeError, AttributeError, IndexError) as exc:
                raise log.Conflict("无法解析当前会话的本地源记录，未导出。") from exc
            if snap.missing:
                token = secrets.token_hex(16)
                key = sid, kind, token
                timer = threading.Timer(300, _expire, (key,))
                timer.daemon = True
                with _lock:
                    timer.start()
                    _pending[key] = snap, timer
                retained = True
                return dict(snap.stats(), status="missing", token=token)
        return snap.deliver(data)
    finally:
        if not retained:
            snap.tmp.cleanup()
