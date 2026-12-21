"""Export Codex Stop and Interrupt events as append-only conversation logs."""
import base64
import hashlib
import json
import os
import re
import sys
import tempfile
import time
from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass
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


@dataclass
class ImagePrompt:
    text: str
    count: int
    # Keep a byte position, not the whole session's Base64 payloads, in memory.
    position: int | None


def image_extension(data):
    if data.startswith(b"\x89PNG\r\n\x1a\n") and data.endswith(b"IEND\xaeB\x60\x82"):
        return "png"
    if data.startswith(b"\xff\xd8\xff") and data.endswith(b"\xff\xd9"):
        return "jpg"
    if data.startswith((b"GIF87a", b"GIF89a")) and data.endswith(b";"):
        return "gif"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP" and len(data) > 12:
        return "webp"
    raise ValueError("unsupported image")


def decode_image(url):
    # Never follow a path from the prompt or fetch a remote image.
    if not isinstance(url, str):
        raise ValueError("missing image")
    prefix, _, encoded = url.partition(",")
    if not re.fullmatch(r"data:image/(?:png|jpeg|jpg|webp|gif);base64", prefix, re.I):
        raise ValueError("unsupported data URI")
    return base64.b64decode(encoded, validate=True)


def store_image(folder, sid, url):
    return store_image_bytes(folder, sid, decode_image(url))


def store_image_bytes(folder, sid, data):
    name = digest(data) + "." + image_extension(data)
    directory = folder / "images" / sid
    for parent in (folder, directory.parent, directory):
        if linked(parent):
            raise ValueError("unsafe image directory")
        parent.mkdir(exist_ok=True)
    path = directory / name
    if linked(path):
        raise ValueError("unsafe image path")
    if path.exists():
        if (not path.is_file() or path.stat().st_nlink != 1 or
                path.stat().st_size != len(data) or path.read_bytes() != data):
            raise ValueError("image conflict")
    else:
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(dir=directory, delete=False) as out:
                tmp = Path(out.name)
                out.write(data)
                out.flush()
                os.fsync(out.fileno())
            rename(tmp, path)
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)
    return "./" + path.relative_to(folder).as_posix()


def image_urls(message, source):
    urls = []
    if message.position is not None:
        source.seek(message.position)
        content = json.loads(source.readline())["payload"]["content"]
        urls = [part.get("image_url") for part in content if part["type"] == "input_image"]
    if len(urls) != message.count:
        urls = [None] * message.count
    return urls


def with_images(message, source, folder, sid):
    if isinstance(message, str):
        return message
    parts = [message.text] if message.text.strip() else []
    for number, url in enumerate(image_urls(message, source), 1):
        try:
            link = store_image(folder, sid, url)
            parts.append(f"![截图 {number}]({link})")
        except (OSError, ValueError):
            parts.append(f"⚠️ 图片 {number} 未能保存")
    return ("" if message.text.strip() else "\n\n") + "\n\n".join(parts)


@dataclass
class Segment:
    messages: list
    answer: str
    resumed: bool = False
    interrupted: bool = False


def scan(stream, offset, target, recent, pending=None):
    """Read through complete lines only. Checkpoint only at terminal events."""
    stream.seek(offset)
    seen = set(recent)
    found = target in seen
    users, answers, segments, finished = {}, {}, [], []
    resume_id = None
    candidate = None
    for line in iter(stream.readline, b""):
        if not line.endswith(b"\n"):
            break
        row = json.loads(line)
        previous, candidate = candidate, None
        if row.get("type") == "response_item":
            response = row["payload"]
            if response.get("type") == "message" and response.get("role") == "user":
                meta = response.get("internal_chat_message_metadata_passthrough") or {}
                if isinstance(meta, dict):
                    candidate = (meta.get("turn_id"), stream.tell() - len(line))
            continue
        if row.get("type") != "event_msg":
            continue
        p = row["payload"]
        tid, kind = p.get("turn_id"), p.get("type")
        if not tid or tid in seen:
            continue
        if kind == "task_started":
            # Resume uses a fresh ID with no parent. Only link adjacent executions.
            trigger = (p.get("turn_attribution") or {}).get("turn_trigger")
            resume_id = tid if trigger == "resume_interrupted_task" else None
        elif kind == "item_completed":
            item = p["item"]
            if item["type"] == "UserMessage":
                # Dict order preserves submission order. Equal text can be sent twice.
                key = item.get("id") or stream.tell()
                inputs = users.setdefault(tid, {})
                text = prompt(item)
                count = sum(c["type"] in ("local_image", "image") for c in item["content"])
                if count:
                    pos = previous[1] if previous and previous[0] == tid else None
                    inputs.setdefault(key, ImagePrompt(text, count, pos))
                elif text.strip():
                    inputs.setdefault(key, text)
            elif item["type"] == "AgentMessage" and item.get("phase") == "final_answer":
                answers[tid] = "".join(c.get("text", "") for c in item["content"])
        elif kind in ("task_complete", "turn_complete", "turn_aborted"):
            messages = list(users.pop(tid, {}).values())
            answer = p.get("last_agent_message") or answers.get(tid)
            answers.pop(tid, None)
            resumed = tid == resume_id
            orphan = resumed and not pending
            pending = resume_id = None
            if orphan:
                # An older plugin may have skipped the original question.
                # Never attach a recovery to an unrelated Markdown heading.
                if tid == target:
                    raise Conflict("找不到恢复任务对应的中断记录，未关联到其他问题")
            elif kind == "turn_aborted":
                if p.get("reason") == "interrupted" and (messages or resumed):
                    segments.append(Segment(messages, "", resumed, interrupted=True))
                    pending = tid
            elif not p.get("error"):
                if (messages or resumed) and answer and answer.strip():
                    segments.append(Segment(messages, answer, resumed))
                elif tid == target:
                    raise Conflict("当前轮缺少可识别的用户原文或最终回复，未推进进度")
            seen.add(tid)
            found |= tid == target
            finished.append(tid)
            offset = stream.tell()
    return segments, offset, finished, found, pending


def labeled(role, text):
    # Markdown blocks must start on their own line to keep their formatting.
    block = re.match(r"^(?: {4}|\t| {0,3}(?:#{1,6}\s|[>|]|~{3}|\x60{3}|[-+*]\s|\d+[.)]\s))", text)
    separator = "\n\n" if block else " "
    return f"**{role}：**{separator}{text}"


def render(number, messages, answer, resumed=False, interrupted=False):
    parts = [labeled("状态", "▶️ 用户恢复任务") if resumed else f"## 第 {number} 轮"]
    for i, text in enumerate(messages):
        parts.append(labeled("用户（补充）" if resumed or i else "用户", text))
    if interrupted:
        parts.append(labeled("状态", "⏹️ 用户主动中止"))
    else:
        parts.append(labeled("AI", answer))
    return ("\n" + "\n\n".join(parts) + "\n").encode()


def matches_legacy(f, start, number, segment):
    """Recognize pre-upgrade formatting on recovery without rewriting old logs."""
    messages = [m.text if isinstance(m, ImagePrompt) else m for m in segment.messages]
    answer = segment.answer
    if messages != segment.messages:
        plain = render(number, messages, answer, segment.resumed, segment.interrupted)
        f.seek(start)
        if f.read(len(plain)) == plain:
            return True
    if segment.resumed or segment.interrupted or len(messages) != 1:
        return False
    old = f"\n## 第 {number} 轮\n\n**用户：**\n\n{messages[0]}\n\n**AI：**\n\n{answer}\n".encode()
    f.seek(start)
    return f.read(len(old)) == old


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
    # Stop and Interrupt may run concurrently.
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


def dev_auto_rebuild(store):
    """Local opt-in per project. Never read this switch from the checkout."""
    try:
        settings = json.loads((store / ".dev.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return False
    return isinstance(settings, dict) and settings.get("DEV_AUTO_REBUILD") is True


def project_store(data, cwd):
    return data / "sync" / digest(os.path.normcase(str(cwd.resolve())).encode())


READING_OPTIONS = {"pageSize": (10, 5, 20), "startPage": ("first", "last"), "order": ("asc", "desc")}


def recording_settings(data, store, change=None):
    """Both the isolated hook and the panel use this per-installation configuration."""
    if not data.is_absolute():
        raise Conflict("找不到插件数据目录")
    path = data / "recording.json"
    if linked(path):
        raise Conflict("自动记录设置不能使用链接文件")
    try:
        config = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        config = {"defaultOn": True, "projects": {}}
    except (OSError, ValueError) as exc:
        raise Conflict("无法读取 recording.json，已暂停自动记录，请检查插件设置文件") from exc
    invalid = "recording.json 格式有误，已暂停自动记录，请检查插件设置文件"
    if (not isinstance(config, dict) or type(config.get("defaultOn")) is not bool
            or not isinstance(config.get("projects"), dict)):
        raise Conflict(invalid)
    local = config["projects"].get(store.name, {})
    if not isinstance(local, dict):
        raise Conflict(invalid)

    def resolved():
        mode = local.get("mode", "inherit")
        rebuild = local["autoRebuild"] if "autoRebuild" in local else dev_auto_rebuild(store)
        if mode not in ("inherit", "on", "off") or type(rebuild) is not bool:
            raise Conflict(invalid)
        default = config["defaultOn"]
        # Invalid display preferences must not interrupt the automatic logger.
        reading = {}
        for key, choices in READING_OPTIONS.items():
            raw = config.get(key)
            reading[key] = raw if type(raw) is type(choices[0]) and raw in choices else choices[0]
        token = digest(json.dumps([store.name, default, mode, rebuild, reading]).encode())
        return dict(**reading, defaultOn=default, mode=mode, autoRebuild=rebuild, revision=token,
                    enabled=default if mode == "inherit" else mode == "on")

    current = resolved()
    if change is None:
        return current
    if change.get("revision") != current["revision"]:
        raise Conflict("设置已在其他窗口更改，请重新读取后再试。")
    key, value = change["key"], change["value"]
    if key == "reset" and value is True:
        config["defaultOn"] = True
        for field in READING_OPTIONS:
            config.pop(field, None)
        # Explicit false overrides an old DEV_AUTO_REBUILD opt-in.
        local.update(mode="inherit", autoRebuild=False)
        config["projects"][store.name] = local
    elif (key in READING_OPTIONS and type(value) is type(READING_OPTIONS[key][0])
          and value in READING_OPTIONS[key]):
        config[key] = value
    elif key == "defaultOn" and type(value) is bool:
        config[key] = value
    elif ((key == "mode" and value in ("inherit", "on", "off"))
          or (key == "autoRebuild" and type(value) is bool)):
        local[key] = value
        config["projects"][store.name] = local
    else:
        raise ValueError("invalid setting")
    result = resolved()
    save(path, config)
    return result


def locate(folder, state, header, store, auto_rebuild=None):
    if state:
        name = state["filename"]
        path = folder / name
        if path.parent != folder or path.name != name or not name.endswith(".md"):
            raise Conflict("同步状态中的文件名无效")
        if owns(path, header):
            return path
        if not state.get("renaming"):
            try:
                path.lstat()
            except FileNotFoundError:
                if auto_rebuild is None:
                    auto_rebuild = dev_auto_rebuild(store)
                if auto_rebuild:
                    if folder.exists() and any(
                        owns(p, header) for p in folder.iterdir() if p.suffix.lower() == ".md"
                    ):
                        raise Conflict("找到同一会话的其他日志，可能已改名，已暂停重建")
                    return None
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


def recover_rebuild(folder, state_path, sid):
    """Finish an interrupted two-file commit under the same lock as the hooks."""
    journal = state_path.with_suffix(".txn")
    if not journal.exists():
        return
    tx = json.loads(journal.read_bytes())
    state = tx["state"]
    name = state["filename"]
    path = folder / name
    if linked(folder) or path.name != name or path.parent != folder or not name.endswith(".md"):
        raise Conflict("待恢复的日志路径无效")
    current = None
    if os.path.lexists(path):
        if not owns(path, f"<!-- codex-session-id: {sid} -->\n".encode()):
            raise Conflict("重建后日志归属发生变化，请检查备份")
        current = digest(path.read_bytes())
    if current == tx["after"]:
        save(state_path, state)
    elif current != tx["before"]:
        raise Conflict("重建过程中日志发生变化，已暂停同步，请检查备份")
    journal.unlink()


def sync_once(source, folder, state_path, sid, tid, title, write_deadline=None, *, auto_rebuild=None):
    header = f"<!-- codex-session-id: {sid} -->\n".encode()
    recover_rebuild(folder, state_path, sid)
    state = load_state(state_path)
    title = title or state.get("title")
    if not title or not source.is_file():
        return False
    if linked(folder):
        raise Conflict("会话日志目录不能是链接")
    old = locate(folder, state, header, state_path.parent, auto_rebuild)
    rebuilding = bool(state) and old is None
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
        if rebuilding:
            # Keep the on-disk checkpoint intact until the new file is durable.
            state = {}
            offset = 0
        segments, end, finished, found, pending = scan(
            f, offset, tid, state.get("recent", []), state.get("pending_interrupted_turn"))
        if not found and (rebuilding or not finished):
            return False
        source_tail = tail_hash(f, end)

        count = state.get("count", 0)
        blocks = deque()
        for segment in segments:
            if write_deadline is not None and time.monotonic() >= write_deadline:
                return False
            if not segment.resumed:
                count += 1
            inputs = [with_images(m, f, folder, sid) for m in segment.messages]
            block = render(count, inputs, segment.answer, segment.resumed, segment.interrupted)
            blocks.append((count, segment, block))
    if not old and not blocks:
        return found
    expected = state.get("size", 0)
    # Replay only on first import or after interrupted appends. Never truncate.
    if not state:
        blocks.appendleft((0, None, header))
    if old:
        with old.open("rb") as f:
            if size < expected or (state and tail_hash(f, expected) != state["output_tail"]):
                raise Conflict("日志末尾已被修改，保留原文件")
            f.seek(expected)
            while size > expected and blocks:
                number, segment, block = blocks.popleft()
                if f.read(len(block)) != block:
                    if not segment or not matches_legacy(f, expected, number, segment):
                        raise Conflict("日志内容与历史不一致，保留原文件")
                expected = f.tell()
            if size != expected:
                raise Conflict("日志包含未识别内容，保留原文件")
    if state and not finished and state["title"] == title and not state.get("renaming"):
        return found

    # Leave time for durable writes. A later Stop can replay a slow first import.
    if write_deadline is not None and time.monotonic() >= write_deadline:
        return False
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
        for _, _, block in blocks:
            out.write(block)
        out.flush()
        os.fsync(out.fileno())
        new_size = out.tell()
        output_tail = tail_hash(out, new_size)
    save(state_path, dict(version=1, filename=path.name, title=title,
                          count=count, offset=end, source_tail=source_tail,
                          pending_interrupted_turn=pending,
                          size=new_size, output_tail=output_tail,
                          recent=(state.get("recent", []) + finished)[-64:]))
    # A manual snapshot has no target turn. A durable checkpoint means success.
    return tid is None or found


def sync(event, data, home, wait=15):
    hook = event.get("hook_event_name")
    if hook not in ("Stop", "Interrupt") or event.get("agent_id"):
        return
    if hook == "Interrupt":
        # The host allows at most three seconds, including interpreter startup.
        wait = min(wait, 1.5)
    sid, tid = event["session_id"], event["turn_id"]
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", sid) or not tid:
        raise Conflict("无效会话或轮次 ID")
    if not event.get("transcript_path") or not event.get("cwd"):
        raise Conflict("缺少会话路径或工作目录")
    source, cwd = Path(event["transcript_path"]), Path(event["cwd"])
    if not cwd.is_absolute() or not cwd.is_dir() or not source.is_absolute():
        raise Conflict("无法定位本地会话或工作目录")
    cwd = cwd.resolve()
    store = project_store(data, cwd)
    if not recording_settings(data, store)["enabled"]:
        return
    store.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + wait
    delay = 0.1
    while True:
        with project_lock(store / "sync.lock"):
            settings = recording_settings(data, store)
            if not settings["enabled"]:
                return
            title = title_for(home / "session_index.jsonl", sid)
            if sync_once(source, cwd / "会话日志", store / (sid + ".json"), sid, tid, title,
                         deadline if hook == "Interrupt" and wait else None,
                         auto_rebuild=settings["autoRebuild"]):
                return
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            if hook == "Interrupt":
                return  # Next sync replays anything still missing from the transcript.
            raise Conflict("未等到会话标题或完成事件，将在下次触发时重试")
        time.sleep(min(delay, remaining))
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
