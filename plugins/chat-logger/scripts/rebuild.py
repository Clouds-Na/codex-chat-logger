"""Explicit single-session rebuild. Paths come from the host and local session metadata."""
import json
import os
import re
import tempfile
import time
from datetime import datetime
from pathlib import Path

import logger as log


HEADING = re.compile(r"^## 第 (\d+) 轮\n\n(?=\*\*用户：\*\*)", re.M)


def headings(text):
    # Replies can quote earlier round headings. Use the same boundaries as the panel.
    starts = []
    for match in HEADING.finditer(text):
        if int(match[1]) == len(starts) + 1:
            starts.append(match)
    return starts


def revision(sid, path):
    # Bind confirmation to the particular file shown, including the missing-file case.
    if path is None:
        return log.digest(f"{sid}:new".encode())
    st = path.stat()
    return log.digest(f"{sid}:{path.name}:{st.st_ino}:{st.st_size}:{st.st_mtime_ns}".encode())


def prepare_images(staging, folder, sid, original, body):
    pattern = re.compile(rb'!\[' + '截图'.encode() + rb' \d+\]\(\./images/' +
                         sid.encode() + rb'/([a-f0-9]{64}\.(?:png|jpg|webp|gif))\)')
    refs = pattern.findall(body)
    if not set(pattern.findall(original)).issubset(refs):
        raise log.Conflict("源记录缺少原有截图，已保留原日志")
    # Only publish content-addressed files. Never remove or overwrite existing images.
    for file in (staging / "images" / sid).glob("*"):
        data = file.read_bytes()
        try:
            log.store_image_bytes(folder, sid, data)
        except (OSError, ValueError) as exc:
            raise log.Conflict("无法安全保存截图，请检查图片目录和文件权限") from exc
    for name in set(refs):
        photo = folder / "images" / sid / name.decode("ascii")
        if (log.linked(photo.parent.parent) or log.linked(photo.parent) or log.linked(photo)
                or not photo.is_file() or photo.stat().st_nlink != 1
                or log.digest(photo.read_bytes()) != photo.stem):
            raise log.Conflict("截图不完整，暂不写入日志")
    return len(refs)


def publish(folder, target, staged, state_path, state, sid, original, body):
    backup = None
    if original is not None:
        directory = folder / ".backups"
        if log.linked(directory):
            raise log.Conflict("备份目录不能是链接")
        directory.mkdir(exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        backup = directory / f"{stamp}-{sid[-8:]}.md.bak"
        with backup.open("xb") as out:
            out.write(original)
            out.flush()
            os.fsync(out.fileno())

    journal = state_path.with_suffix(".txn")
    log.save(journal, dict(state=state, before=log.digest(original) if original is not None else None,
                           after=log.digest(body)))
    try:
        if original is None:
            log.rename(staged, target)  # Exclusive creation, even if another file appeared.
        else:
            if not log.owns(target, f"<!-- codex-session-id: {sid} -->\n".encode()) or target.read_bytes() != original:
                raise log.Conflict("日志在重建期间发生变化，请刷新后重试")
            os.replace(staged, target)
    except Exception:
        journal.unlink(missing_ok=True)
        raise
    # If the process exits after replacement, the next Hook/rebuild recovers from the journal.
    try:
        log.save(state_path, state)
        journal.unlink()
    except OSError as exc:
        raise log.Conflict("日志已写入，同步状态待恢复。请检查磁盘和权限后刷新重试。") from exc
    return backup.relative_to(folder).as_posix() if backup else None


def session_source(home, sid):
    sessions = home / "sessions"
    sources = list(sessions.glob(f"*/*/*/*-{sid}.jsonl"))
    if len(sources) != 1 or sources[0].resolve() != sessions.resolve() / sources[0].relative_to(sessions):
        raise log.Conflict("无法唯一定位当前会话的本地源记录")
    source = sources[0]
    if log.linked(source) or not source.is_file():
        raise log.Conflict("本地源记录路径无效")
    with source.open("rb") as stream:
        row = json.loads(stream.readline())
    meta = row.get("payload", {})
    cwd = Path(meta.get("cwd") or "")
    if (row.get("type") != "session_meta" or meta.get("id") != sid
            or not cwd.is_absolute() or not cwd.is_dir()):
        raise log.Conflict("当前会话与项目目录不匹配")
    cwd = cwd.resolve()
    return source, cwd


def rebuild(home, data, sid, expected):
    start = time.monotonic()
    if not data.is_absolute() or not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", sid):
        raise log.Conflict("无法定位插件状态目录或会话")
    source, cwd = session_source(home, sid)
    folder = cwd / "会话日志"
    store = data / "sync" / log.digest(os.path.normcase(str(cwd)).encode())
    store.mkdir(parents=True, exist_ok=True)
    checkpoint = store / (sid + ".json")
    header = f"<!-- codex-session-id: {sid} -->\n".encode()
    with log.project_lock(store / "sync.lock"):
        if log.linked(folder):
            raise log.Conflict("会话日志目录不能是链接")
        log.recover_rebuild(folder, checkpoint, sid)
        prior = log.load_state(checkpoint)
        old = log.locate(folder, {}, header, store)
        if revision(sid, old) != expected:
            raise log.Conflict("当前会话日志已变化，请刷新后重新确认")
        title = log.title_for(home / "session_index.jsonl", sid) or prior.get("title")
        if not title:
            title = old.stem if old else "会话-" + sid[-8:]
        original = old.read_bytes() if old else None
        offset = prior.get("offset", 0)
        with source.open("rb") as stream:
            if offset and (os.fstat(stream.fileno()).st_size < offset or
                           log.tail_hash(stream, offset) != prior["source_tail"]):
                raise log.Conflict("源记录已截断或替换，未修改现有日志")
        folder.mkdir(exist_ok=True)
        target = old or log.allocate(folder, title)
        with tempfile.TemporaryDirectory(dir=folder, prefix=".tmp-") as name:
            stage = Path(name)
            temp_state = stage / "snapshot.json"
            # Use a short temporary title; the final name is decided under the lock.
            if not log.sync_once(source, stage, temp_state, sid, None, "snapshot"):
                raise log.Conflict("没有可生成的已结束对话，未修改现有日志")
            state = log.load_state(temp_state)
            staged = stage / state["filename"]
            body = staged.read_bytes()
            previous = len(headings(original.decode("utf8"))) if original else 0
            if (not body.startswith(header) or state["offset"] < offset
                    or state["count"] < max(previous, prior.get("count", 0))):
                raise log.Conflict("重建后的历史不完整，未替换原日志")
            with source.open("rb") as stream:
                if log.tail_hash(stream, state["offset"]) != state["source_tail"]:
                    raise log.Conflict("源记录在重建期间发生变化，请稍后重试")
            photos = prepare_images(stage, folder, sid, original or b"", body)
            state.update(filename=target.name, title=prior.get("title", title) if old else title)
            backup = publish(folder, target, staged, checkpoint, state, sid, original, body)
            missing = len(re.findall(r"^⚠️ 图片 \d+ 未能保存$", body.decode("utf8"), re.M))
            return dict(filename=target.name, count=state["count"], images=photos, missing=missing,
                        backup=backup, elapsed=round((time.monotonic()-start)*1000))
