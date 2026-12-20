"""Codex Stop hook. Only completed, single-prompt turns are exported."""
import hashlib
import json
import os
import re
import sys
import tempfile
import time
from collections import deque
from contextlib import contextmanager
from pathlib import Path


class Conflict(Exception):
    """An existing file cannot be updated safely."""


def digest(data):
    return hashlib.sha256(data).hexdigest()


def reverse_lines(f):
    end = f.seek(0, os.SEEK_END)
    partial = b""
    while end:
        start = max(0, end - 8192)
        f.seek(start)
        lines = (f.read(end - start) + partial).split(b"\n")
        partial = lines[0]
        yield from reversed(lines[1:])
        end = start
    yield partial


def title_for(index, sid):
    if not index.is_file():
        return None
    with index.open("rb") as f:
        # The index is append-only. Ignore a partial final record.
        for line in reverse_lines(f):
            try:
                row = json.loads(line)
            except (ValueError, UnicodeError):
                continue
            if row.get("id") == sid:
                return (row.get("thread_name") or "").strip() or None
    return None


def safe_name(title):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", title).strip().rstrip(". ")
    name = name.encode("utf-8")[:210].decode("utf-8", "ignore").rstrip(". ") or "会话"
    if re.match(r"^(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]) *(?:\.|$)", name, re.I):
        name = "_" + name
    return name


def prompt(item):
    text = "".join(c["text"] for c in item["content"] if c["type"] == "text")
    if text.lstrip().startswith("# Files mentioned by the user:"):
        _, sep, body = text.partition("\n## My request:\n")
        if sep:
            return body
    return text


def scan(stream, offset, target, recent):
    """Read through complete lines only. Checkpoint only at terminal events."""
    stream.seek(offset)
    seen = set(recent)
    found = target in seen
    users, answers, pairs, finished = {}, {}, [], []
    for line in iter(stream.readline, b""):
        if not line.endswith(b"\n"):
            break
        row = json.loads(line)
        if row.get("type") != "event_msg":
            continue
        p = row["payload"]
        tid, kind = p.get("turn_id"), p.get("type")
        if not tid or tid in seen:
            continue
        if kind == "item_completed":
            item = p["item"]
            if item["type"] == "UserMessage":
                users.setdefault(tid, {})[item.get("id") or stream.tell()] = prompt(item)
            elif item["type"] == "AgentMessage" and item.get("phase") == "final_answer":
                answers[tid] = "".join(c.get("text", "") for c in item["content"])
        elif kind in ("task_complete", "turn_complete", "turn_aborted"):
            messages = list(users.pop(tid, {}).values())
            answer = p.get("last_agent_message") or answers.get(tid)
            answers.pop(tid, None)
            if kind != "turn_aborted" and not p.get("error"):
                if len(messages) == 1 and messages[0].strip() and answer and answer.strip():
                    pairs.append((messages[0], answer))
                elif tid == target and len(messages) <= 1:
                    raise Conflict("当前轮缺少可识别的用户原文或最终回复，未推进进度")
            seen.add(tid)
            found |= tid == target
            finished.append(tid)
            offset = stream.tell()
    return pairs, offset, finished, found


def render(number, user, answer):
    return f"\n## 第 {number} 轮\n\n**用户：**\n\n{user}\n\n**AI：**\n\n{answer}\n".encode()


def tail_hash(f, size):
    f.seek(max(0, size - 4096))
    return digest(f.read(min(size, 4096)))


def save(path, state):
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent,
                                     delete=False) as f:
        tmp = Path(f.name)
        json.dump(state, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


@contextmanager
def project_lock(path):
    # Serialize name allocation and writes across simultaneous Stop processes.
    with path.open("a+b") as lock:
        lock.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        yield  # Closing the handle releases the OS lock, including on process exit.


def linked(path):
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


def owns(path, header):
    if linked(path) or not path.is_file() or path.stat().st_nlink > 1:
        return False
    with path.open("rb") as f:
        return f.readline(len(header) + 1) == header


def locate(folder, state, header):
    if state:
        name = state["filename"]
        path = folder / name
        if path.parent != folder or path.name != name or not name.endswith(".md"):
            raise Conflict("同步状态中的文件名无效")
        if owns(path, header):
            return path
        if not state.get("renaming"):
            raise Conflict("原日志已移动、被删除或标识不符，已暂停写入")
        # A crash can occur between the filesystem rename and the JSON commit.
        new = folder / state["renaming"]
        if new.parent == folder and new.name == state["renaming"] and owns(new, header):
            return new
        raise Conflict("改名未完成，请检查文件归属")
    hits = [p for p in folder.glob("*.md") if owns(p, header)]
    if len(hits) > 1:
        raise Conflict("存在多份相同会话 ID 的日志，已暂停写入")
    return hits[0] if hits else None


def allocate(folder, title):
    stem = safe_name(title)
    path = folder / (stem + ".md")
    n = 2
    while os.path.lexists(path):
        path = folder / f"{stem} ({n}).md"
        n += 1
    return path


def rename(old, new):
    if os.name == "nt":
        old.rename(new)  # Windows fails if the destination already exists.
    else:
        os.link(old, new)
        old.unlink()


def load_state(path):
    if not path.exists():
        return {}
    try:
        state = json.loads(path.read_bytes())
    except ValueError:
        return {}
    if state.get("version") != 1:
        raise Conflict("无法识别同步状态版本")
    return state


def sync_once(source, folder, state_path, sid, tid, title):
    header = f"<!-- codex-session-id: {sid} -->\n".encode()
    state = load_state(state_path)
    title = title or state.get("title")
    if not title or not source.is_file():
        return False
    if linked(folder):
        raise Conflict("会话日志目录不能是链接")
    old = locate(folder, state, header)
    size = old.stat().st_size if old else 0
    with source.open("rb") as f:
        meta = json.loads(f.readline())
        info = meta["payload"]
        if meta["type"] != "session_meta" or (info.get("id") or info.get("session_id")) != sid:
            raise Conflict("会话 ID 与源文件不符")
        offset = state.get("offset", 0)
        if offset and (os.fstat(f.fileno()).st_size < offset or
                       tail_hash(f, offset) != state["source_tail"]):
            raise Conflict("源日志发生截断或替换，暂停同步")
        pairs, end, finished, found = scan(f, offset, tid, state.get("recent", []))
        if not found and not finished:
            return False
        source_tail = tail_hash(f, end)

    count = state.get("count", 0)
    blocks = deque(render(i, *pair) for i, pair in enumerate(pairs, count + 1))
    if not old and not blocks:
        return found
    expected = state.get("size", 0)
    # Replay only on first import or after interrupted appends. Never truncate.
    if not state:
        blocks.appendleft(header)
    if old:
        with old.open("rb") as f:
            if size < expected or (state and tail_hash(f, expected) != state["output_tail"]):
                raise Conflict("日志末尾已被修改，保留原文件")
            f.seek(expected)
            while size > expected and blocks:
                block = blocks.popleft()
                if f.read(len(block)) != block:
                    raise Conflict("日志内容与历史不一致，保留原文件")
                expected += len(block)
            if size != expected:
                raise Conflict("日志包含未识别内容，保留原文件")
    if state and not finished and state["title"] == title and not state.get("renaming"):
        return found

    folder.mkdir(exist_ok=True)
    path = old or allocate(folder, title)
    if old and title != state.get("title") and old.stem != safe_name(title):
        # Preserve a recovered collision suffix when the title hasn't changed.
        suffix = re.escape(safe_name(title)) + r" \(\d+\)"
        if state or not re.fullmatch(suffix, old.stem):
            path = allocate(folder, title)
            if state:
                save(state_path, dict(state, filename=old.name, renaming=path.name))
            rename(old, path)
    with path.open("r+b" if old else "x+b") as out:
        out.seek(0, os.SEEK_END)
        if os.fstat(out.fileno()).st_size != size:
            raise Conflict("日志写入期间发生变化")
        for block in blocks:
            out.write(block)
        out.flush()
        os.fsync(out.fileno())
        new_size = out.tell()
        output_tail = tail_hash(out, new_size)
    save(state_path, dict(version=1, filename=path.name, title=title,
                          count=count + len(pairs), offset=end, source_tail=source_tail,
                          size=new_size, output_tail=output_tail,
                          recent=(state.get("recent", []) + finished)[-64:]))
    return found


def sync(event, data, home, wait=15):
    if event.get("hook_event_name") != "Stop" or event.get("agent_id"):
        return
    sid, tid = event["session_id"], event["turn_id"]
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", sid) or not tid:
        raise Conflict("无效会话或轮次 ID")
    if not event.get("transcript_path") or not event.get("cwd"):
        raise Conflict("缺少会话路径或工作目录")
    source, cwd = Path(event["transcript_path"]), Path(event["cwd"])
    if not cwd.is_absolute() or not cwd.is_dir() or not source.is_absolute():
        raise Conflict("无法定位本地会话或工作目录")
    cwd = cwd.resolve()
    store = data / "sync" / digest(os.path.normcase(str(cwd)).encode())
    store.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + wait
    delay = 0.1
    while True:
        with project_lock(store / "sync.lock"):
            title = title_for(home / "session_index.jsonl", sid)
            if sync_once(source, cwd / "会话日志", store / (sid + ".json"), sid, tid, title):
                return
        if time.monotonic() >= deadline:
            raise Conflict("未等到会话标题或完成事件，将在下次触发时重试")
        time.sleep(delay)
        delay = min(1, delay * 2)


if __name__ == "__main__":
    result = {}
    try:
        data = os.environ.get("PLUGIN_DATA")
        if not data or not Path(data).is_absolute():
            raise Conflict("未提供插件数据目录")
        sync(json.load(sys.stdin.buffer), Path(data),
             Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex"))
    except Conflict as error:
        result["systemMessage"] = f"会话日志：{error}"
    except Exception as error:
        result["systemMessage"] = f"会话日志同步失败（{type(error).__name__}），请检查文件和权限"
    print(json.dumps(result))
