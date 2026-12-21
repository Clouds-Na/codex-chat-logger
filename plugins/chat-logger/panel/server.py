"""Shiye panel scoped to the host thread."""
import base64
import hashlib
import json
import os
import re
import sys
from datetime import datetime
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "scripts"))
import rebuild
import export_log

VERSION = json.loads((ROOT.parent / "plugin.json").read_bytes())["version"]
HOME = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
URI = f"ui://shiye-logs/reader-{VERSION}.html"
RESOURCE = dict(uri=URI, name="拾页 · 会话日志", mimeType="text/html;profile=mcp-app")
THREAD = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
PAGE_SIZES = (5, 10, 20)


@lru_cache(maxsize=1)
def html():
    def read(name):
        return (ROOT / name).read_text(encoding="utf8")
    styles = "\n".join(map(read, ["style.css", "markdown/markdown.css", "images.css", "search.css", "rebuild.css", "export.css", "settings.css"]))
    scripts = ["vendor/markdown-it.min.js", "vendor/purify.min.js",
               "vendor/highlight.min.js", "vendor/katex.min.js",
               "markdown/renderer.js", "images.js", "panel.js", "rebuild.js", "export.js", "settings.js", "search.js"]
    # Each UMD bundle gets its own script scope in the offline MCP resource.
    code = "</script>\n<script>".join(
        re.sub(r"</script", lambda _: r"<\/script", read(name), flags=re.I)
        for name in scripts)
    return (read("index.html").replace("/*style*/", styles)
            .replace("/*script*/", code).replace("__VERSION__", VERSION))


def tool(name, title, properties, opens=False):
    meta = {"ui": {"visibility": ["app"]}}
    if opens:
        meta["ui"]["resourceUri"] = URI
        meta["openai/ui"] = {"entrypoints": [{"type": "thread"}]}
    return dict(name=name, title=title, description="只读浏览当前会话的本地 Markdown 日志。",
                inputSchema=dict(type="object", properties=properties, additionalProperties=False),
                annotations=dict(readOnlyHint=True, destructiveHint=False, openWorldHint=False),
                _meta=meta)


TOOLS = [
    tool("open_shiye", RESOURCE["name"], {}, True),
    dict(name="read_shiye_settings", title="读取拾页设置", description="查看全局和当前项目的记录与阅读偏好。",
         inputSchema=dict(type="object", properties={}, additionalProperties=False),
         annotations=dict(readOnlyHint=True, destructiveHint=False, openWorldHint=False),
         _meta=dict(ui=dict(visibility=["app"]))),
    dict(name="update_shiye_settings", title="保存拾页设置", description="保存记录或阅读偏好，或在确认后恢复全局与当前项目默认值。",
         inputSchema=dict(type="object", required=["key", "value", "revision"], additionalProperties=False,
                          properties=dict(key=dict(type="string", enum=["defaultOn", "mode", "autoRebuild",
                                                                        "pageSize", "startPage", "order", "reset"]),
                                          value=dict(anyOf=[dict(type="boolean"),dict(type="integer", enum=list(PAGE_SIZES)),
                                                            dict(type="string", enum=["inherit","on","off","first","last","asc","desc"])]),
                                          revision=dict(type="string", pattern="^[a-f0-9]{64}$"))),
         annotations=dict(readOnlyHint=False, destructiveHint=False, openWorldHint=False),
         _meta=dict(ui=dict(visibility=["app"]))),
    dict(name="export_shiye_log", title="导出当前会话日志",
         description="从当前会话的本机历史生成 ZIP、Markdown 或图文副本，不修改项目日志。",
         inputSchema=dict(type="object", required=["kind", "action"], additionalProperties=False,
                          properties={"token": dict(type="string", pattern="^[a-f0-9]{32}$"),
                                      "kind": dict(type="string", enum=["zip", "md", "copy"]),
                                      "action": dict(type="string", enum=["check", "continue", "cancel"])}),
         annotations=dict(readOnlyHint=False, destructiveHint=True, openWorldHint=False),
         _meta=dict(ui=dict(visibility=["app"]))),
    dict(name="rebuild_shiye_log", title="生成或重建当前会话日志",
         description="仅在用户确认后写入当前会话的 Markdown、截图与同步状态，替换前备份原日志。",
         inputSchema=dict(type="object", required=["revision"], additionalProperties=False,
                          properties={"revision": dict(type="string", pattern="^[0-9a-f]{64}$")}),
         annotations=dict(readOnlyHint=False, destructiveHint=True, openWorldHint=False),
         _meta={"ui": {"visibility": ["app"]}}),
    tool("read_shiye_image", "读取当前轮截图", {
        "number": {"type": "integer", "minimum": 1},
        "index": {"type": "integer", "minimum": 1},
        "part": {"type": "integer", "minimum": 0},
    }),
    tool("read_shiye", "读取当前会话", {
        "page": {"type": "integer", "minimum": 0},
        "query": {"type": "string", "maxLength": 120},
        "role": {"type": "string", "enum": ["all", "user", "ai"]},
        "imagesOnly": {"type": "boolean"},
        "pageSize": {"type": "integer", "enum": list(PAGE_SIZES)},
        "order": {"type": "string", "enum": ["asc", "desc"]},
        "lastPage": {"type": "boolean"},
        "targetTurn": {"type": "integer", "minimum": 1},
        "number": {"type": "integer", "minimum": 1},
    }),
]


@lru_cache(maxsize=16)
def project(home, sid):
    for source in (home / "sessions").glob(f"*/*/*/*-{sid}.jsonl"):
        with source.open("rb") as f:
            row = json.loads(f.readline())
        info = row.get("payload", {})
        if row.get("type") == "session_meta" and info.get("id") == sid:
            path = Path(info.get("cwd") or "")
            if path.is_absolute():
                return path
    raise FileNotFoundError()


def find_log(cwd, sid):
    folder = cwd / "会话日志"
    if folder.is_symlink() or folder.resolve() != cwd.resolve() / "会话日志":
        return None
    header = f"<!-- codex-session-id: {sid} -->".encode()
    for path in folder.glob("*.md"):
        if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
            continue
        with path.open("rb") as f:
            if f.readline(128).rstrip() == header:
                return path
    return None


def parse(text, sid):
    starts = rebuild.headings(text)
    image = re.compile(r"!\[截图 \d+\]\(\./images/" + re.escape(sid) + r"/([0-9a-f]{64}\.(?:png|jpg|gif|webp))\)")
    turns = []
    for n, match in enumerate(starts, 1):
        raw = text[match.end():starts[n].start() if n < len(starts) else None]
        question, _, answer = raw.partition("\n**AI：**")
        flags = []
        refs = image.findall(question)
        image_count = len(refs)
        if image_count:
            flags.append("image")
        if "\n**用户（补充）：**" in question:
            flags.append("extra")
        if "\n**状态：**" in question:
            flags.append("stop")
        question = question.removeprefix("**用户：**").strip()
        for label in ("用户（补充）", "状态"):
            question = question.replace(f"**{label}：**", label + "：")
        # Keep boundaries separate from literal placeholder text in user messages.
        sections = image.split(question)[::2] if refs else []
        turns.append(dict(n=n, question=image.sub("〔截图〕", question), answer=answer.strip(),
                          flags=flags, images=image_count, sections=sections, refs=refs))
    return turns


@lru_cache(maxsize=3)
def load(path, sid, mtime, size):
    return parse(path.read_text(encoding="utf8"), sid)


# Multiple of three so Base64 parts concatenate without internal padding.
IMAGE_PART = 768 * 1024
IMAGE_LIMIT = 16 * 1024 * 1024


def image_part(folder, sid, turn, index, part):
    if (type(index) is not int or not 1 <= index <= turn["images"]
            or type(part) is not int or part < 0):
        return {"error": "missing"}
    # Only filenames captured by the session-specific regex can reach the filesystem.
    name = turn["refs"][index - 1]
    path = folder / "images" / sid / name
    try:
        if (path.resolve() != folder.resolve() / "images" / sid / name
                or any(node.is_symlink() or getattr(node, "is_junction", lambda: False)()
                       for node in (path, path.parent, path.parent.parent))
                or not path.is_file()):
            return {"error": "missing"}
        with path.open("rb") as stream:
            info = os.fstat(stream.fileno())
            if info.st_nlink != 1:
                return {"error": "invalid"}
            if info.st_size > IMAGE_LIMIT:
                return {"error": "large"}
            if part * IMAGE_PART >= info.st_size:
                return {"error": "invalid"}
            data = stream.read(IMAGE_LIMIT + 1)
    except (OSError, RuntimeError):
        return {"error": "missing"}
    if len(data) != info.st_size or hashlib.sha256(data).hexdigest() != path.stem:
        return {"error": "invalid"}
    magics = {
        ".png": data.startswith(b"\x89PNG\r\n\x1a\n") and data.endswith(b"IEND\xaeB\x60\x82"),
        ".jpg": data.startswith(b"\xff\xd8\xff") and data.endswith(b"\xff\xd9"),
        ".gif": data.startswith((b"GIF87a", b"GIF89a")) and data.endswith(b";"),
        ".webp": data.startswith(b"RIFF") and data[8:12] == b"WEBP",
    }
    if not magics.get(path.suffix):
        return {"error": "invalid"}
    start = part * IMAGE_PART
    return dict(mime="image/" + ("jpeg" if path.suffix == ".jpg" else path.suffix[1:]),
                digest=path.stem, parts=(len(data)+IMAGE_PART-1)//IMAGE_PART,
                chunk=base64.b64encode(data[start:start+IMAGE_PART]).decode("ascii"))


def thread_id(meta):
    sid = meta.get("threadId") or meta.get("thread_id")
    if not isinstance(sid, str) or not THREAD.fullmatch(sid) or meta.get("thread_id", sid) != sid:
        return None
    return sid


def browse(meta, args, home=HOME):
    sid = thread_id(meta)
    if not sid:
        return {"error": "thread"}
    try:
        cwd = project(home, sid)
        path = find_log(cwd, sid)
        if not path:
            return {"error": "empty", "revision": rebuild.revision(sid, None)}
        stat = path.stat()
        turns = load(path, sid, stat.st_mtime_ns, stat.st_size)
    except (OSError, ValueError):
        return {"error": "unavailable"}
    if "number" in args:
        n = args["number"]
        if type(n) is not int or not 1 <= n <= len(turns):
            return {"error": "missing"}
        turn = turns[n-1]
        if "index" in args:
            return image_part(path.parent, sid, turn, args["index"], args.get("part", 0))
        return {"turn": {k: v for k, v in turn.items() if k != "refs"}}
    query = args.get("query", "")
    role = args.get("role", "all")
    kind = args.get("kind", "all")
    photos = args.get("imagesOnly", False)
    page = args.get("page", 0)
    size = args.get("pageSize", 10)
    if (type(page) is not int or page < 0 or type(size) is not int or size not in PAGE_SIZES
            or not isinstance(query, str) or len(query) > 120 or type(photos) is not bool
            or role not in ("all", "user", "ai")):
        raise ValueError()
    query = query.strip().lower()
    matches = []
    occurrences = 0
    for item in turns if args.get("oldest") else reversed(turns):
        if photos and not item["images"] or kind != "all" and kind not in item["flags"]:
            continue
        q, a = item["question"], item["answer"]
        if query:
            # Generated screenshot placeholders aren't part of the user's words.
            q = "\n".join(item["sections"]) if item["sections"] else q
            if role == "ai":
                q = ""
            if role == "user":
                a = ""
            q_lower, a_lower = q.lower(), a.lower()
            count = q_lower.count(query) + a_lower.count(query)
            if not count:
                continue
            qi, ai = q_lower.find(query), a_lower.find(query)
        else:
            if role == "ai" and not a:
                continue
            count = qi = ai = 0
        matches.append((item, q, a, qi, ai, count))
        occurrences += count

    def excerpt(body, index):
        if index < 0:
            return ""
        start = max(0, index - 12)
        return ("…" if start else "") + body[start:start+200].strip() + ("…" if len(body) > start+200 else "")

    if "targetTurn" in args:
        target = args["targetTurn"]
        if type(target) is not int or not 1 <= target <= len(turns) or len(matches) != len(turns):
            raise ValueError()
        page = ((target - 1) if args.get("oldest") else (len(turns) - target)) // size
    last = max(0, (len(matches)-1)//size)
    page = last if args.get("lastPage") is True else min(page, last)
    rows = [dict(n=item["n"], flags=item["flags"], images=item["images"], matches=count,
                 question=excerpt(q, qi), answer=excerpt(a, ai))
            for item, q, a, qi, ai, count in matches[page*size:(page+1)*size]]
    return dict(title=path.stem, revision=rebuild.revision(sid, path), total=len(turns), hits=len(matches), page=page,
                occurrences=occurrences, images=sum(t["images"] for t in turns),
                updated=datetime.fromtimestamp(stat.st_mtime).strftime("%m/%d %H:%M"),
                rows=rows, pageSize=size)


def settings_request(params):
    log = rebuild.log
    sid = thread_id(params.get("_meta") or {})
    args = params.get("arguments", {})
    write = params["name"] == "update_shiye_settings"
    if (not sid or not isinstance(args, dict) or set(args) != ({"key", "value", "revision"} if write else set())
            or (write and not isinstance(args["key"], str))):
        raise ValueError()
    try:
        data = Path(os.environ.get("PLUGIN_DATA") or "")
        cwd = project(HOME, sid).resolve()
        if not data.is_absolute() or not cwd.is_dir():
            raise log.Conflict("无法定位当前项目或插件数据目录。")
        store = log.project_store(data, cwd)
        if write:
            data.mkdir(parents=True, exist_ok=True)
            with log.project_lock(data / "recording.lock"):
                prefs = log.recording_settings(data, store, args)
        else:
            prefs = log.recording_settings(data, store)
        result = dict(prefs, project=cwd.name or str(cwd))
    except log.Conflict as exc:
        result = {"error": str(exc)}
    except (OSError, ValueError, RuntimeError):
        result = {"error": "无法读写设置，请检查当前会话、插件数据目录及文件权限。"}
    return dict(structuredContent=result, content=[dict(type="text", text=json.dumps(result, ensure_ascii=False))])


def route(method, params):
    if method == "initialize":
        return dict(protocolVersion=params.get("protocolVersion", "2025-11-25"),
                    capabilities={"resources": {}, "tools": {}},
                    serverInfo=dict(name="shiye-logs", version=VERSION))
    if method == "ping":
        return {}
    if method == "tools/list":
        return dict(tools=TOOLS)
    if method == "resources/list":
        return dict(resources=[RESOURCE])
    if method == "resources/templates/list":
        return dict(resourceTemplates=[])
    if method == "resources/read" and params.get("uri") == URI:
        return dict(contents=[dict(**RESOURCE, text=html())])
    if method == "tools/call" and params.get("name") in ("read_shiye_settings", "update_shiye_settings"):
        return settings_request(params)
    if method == "tools/call" and params.get("name") == "export_shiye_log":
        args = params.get("arguments") or {}
        sid = thread_id(params.get("_meta") or {})
        if (not sid or not isinstance(args, dict) or args.get("kind") not in ("zip", "md", "copy")
                or args.get("action") not in ("check", "continue", "cancel")):
            raise ValueError()
        if args["action"] == "check":
            if set(args) != {"kind", "action"}:
                raise ValueError()
        elif (set(args) != {"kind", "action", "token"} or not isinstance(args["token"], str)
              or not re.fullmatch("[a-f0-9]{32}", args["token"])):
            raise ValueError()
        try:
            data = export_log.export(HOME, Path(os.environ.get("PLUGIN_DATA") or ""), sid, **args)
        except rebuild.log.Conflict as exc:
            data = {"error": str(exc)}
        except Exception:
            data = {"error": "导出未完成，请检查文件权限、保存位置、磁盘空间和系统窗口。"}
        return dict(structuredContent=data, content=[dict(type="text", text=json.dumps(data, ensure_ascii=False))])
    if method == "tools/call" and params.get("name") == "rebuild_shiye_log":
        args = params.get("arguments") or {}
        sid = thread_id(params.get("_meta") or {})
        if not sid or set(args) != {"revision"} or not re.fullmatch("[a-f0-9]{64}", args["revision"]):
            raise ValueError()
        try:
            data = rebuild.rebuild(HOME, Path(os.environ.get("PLUGIN_DATA") or ""), sid, args["revision"])
        except rebuild.log.Conflict as exc:
            data = {"error": str(exc)}
        except (OSError, ValueError, KeyError, TypeError, RuntimeError):
            data = {"error": "无法安全完成写入，请检查源记录、文件占用、路径长度及磁盘权限。"}
        finally:
            load.cache_clear()
            project.cache_clear()
        return dict(structuredContent=data, content=[dict(type="text", text=json.dumps(data, ensure_ascii=False))])
    if method == "tools/call" and params.get("name") == "read_shiye_image":
        args = params.get("arguments") or {}
        if set(args) - {"number", "index", "part"} or not {"number", "index"} <= args.keys():
            raise ValueError()
        data = browse(params.get("_meta") or {}, args)
        return dict(structuredContent=data, content=[dict(type="text", text="拾页 · 截图")])
    if method == "tools/call" and params.get("name") in ("open_shiye", "read_shiye"):
        args = params.get("arguments") or {}
        if "index" in args:
            raise ValueError()
        data = browse(params.get("_meta") or {}, {**args, "oldest": args.get("order", "asc") == "asc"}, HOME)
        return dict(structuredContent=data, content=[dict(type="text", text=json.dumps(data, ensure_ascii=False))])
    raise ValueError()


if __name__ == "__main__":
    for line in sys.stdin.buffer:
        try:
            request = json.loads(line)
        except ValueError:
            continue
        if not isinstance(request, dict) or request.get("id") is None:
            continue
        reply = dict(jsonrpc="2.0", id=request["id"])
        try:
            reply["result"] = route(request["method"], request.get("params") or {})
        except Exception:
            reply["error"] = dict(code=-32603, message="无法处理面板请求")
        print(json.dumps(reply, ensure_ascii=False), flush=True)
