"""Read-only Shiye panel scoped to the host thread."""
import json
import os
import re
import sys
from datetime import datetime
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VERSION = json.loads((ROOT.parent / "plugin.json").read_bytes())["version"]
HOME = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
URI = f"ui://shiye-logs/reader-{VERSION}.html"
RESOURCE = dict(uri=URI, name="拾页 · 会话日志", mimeType="text/html;profile=mcp-app")
THREAD = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
HEADING = re.compile(r"^## 第 (\d+) 轮\n\n(?=\*\*用户：\*\*)", re.M)
PAGE_SIZES = (5, 10, 20)


def html():
    def read(name):
        return (ROOT / name).read_text(encoding="utf8")
    return (read("index.html").replace("/*style*/", read("style.css"))
            .replace("/*script*/", read("panel.js")).replace("__VERSION__", VERSION))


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
    tool("read_shiye", "读取当前会话", {
        "page": {"type": "integer", "minimum": 0},
        "pageSize": {"type": "integer", "enum": list(PAGE_SIZES)},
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
    # Quoted examples in replies often contain earlier round headings.
    starts = []
    for match in HEADING.finditer(text):
        if int(match[1]) == len(starts) + 1:
            starts.append(match)
    image = re.compile(r"!\[截图 \d+\]\(\./images/" + re.escape(sid) + r"/[0-9a-f]{64}\.\w+\)")
    turns = []
    for n, match in enumerate(starts, 1):
        raw = text[match.end():starts[n].start() if n < len(starts) else None]
        question, _, answer = raw.partition("\n**AI：**")
        flags = []
        image_count = len(image.findall(question))
        if image_count:
            flags.append("image")
        if "\n**用户（补充）：**" in question:
            flags.append("extra")
        if "\n**状态：**" in question:
            flags.append("stop")
        question = image.sub("〔截图〕", question.removeprefix("**用户：**")).strip()
        for label in ("用户（补充）", "状态"):
            question = question.replace(f"**{label}：**", label + "：")
        turns.append(dict(n=n, question=question, answer=answer.strip(), flags=flags, images=image_count))
    return turns


@lru_cache(maxsize=3)
def load(path, sid, mtime, size):
    return parse(path.read_text(encoding="utf8"), sid)


def browse(meta, args, home=HOME):
    sid = meta.get("threadId") or meta.get("thread_id")
    if not isinstance(sid, str) or not THREAD.fullmatch(sid) or meta.get("thread_id", sid) != sid:
        return {"error": "thread"}
    try:
        cwd = project(home, sid)
        path = find_log(cwd, sid)
        if not path:
            return {"error": "empty"}
        stat = path.stat()
        turns = load(path, sid, stat.st_mtime_ns, stat.st_size)
    except (OSError, ValueError):
        return {"error": "unavailable"}
    if "number" in args:
        n = args["number"]
        if type(n) is not int or not 1 <= n <= len(turns):
            return {"error": "missing"}
        return {"turn": turns[n-1]}
    query = args.get("query", "").strip().lower()
    kind = args.get("kind", "all")
    page = args.get("page", 0)
    if type(page) is not int or page < 0 or len(query) > 120:
        raise ValueError()
    size = args.get("pageSize", 10)
    if type(size) is not int or size not in PAGE_SIZES:
        raise ValueError()
    matches = []
    for item in turns if args.get("oldest") else reversed(turns):
        if kind != "all" and kind not in item["flags"]:
            continue
        q, a = item["question"], item["answer"]
        qi, ai = q.lower().find(query), a.lower().find(query)
        if qi < 0 and ai < 0:
            continue
        def excerpt(body, index):
            start = max(0, index - 24)
            return ("…" if start else "") + body[start:start+200].strip() + ("…" if len(body) > start+200 else "")
        matches.append(dict(n=item["n"], flags=item["flags"], question=excerpt(q, qi),
                            answer=excerpt(a, ai) if not query or qi < 0 else ""))
    page = min(page, max(0, (len(matches)-1)//size))
    return dict(title=path.stem, total=len(turns), hits=len(matches), page=page,
                images=sum(t["images"] for t in turns),
                updated=datetime.fromtimestamp(stat.st_mtime).strftime("%m/%d %H:%M"),
                rows=matches[page*size:(page+1)*size], pageSize=size)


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
    if method == "tools/call" and params.get("name") in ("open_shiye", "read_shiye"):
        args = params.get("arguments") or {}
        data = browse(params.get("_meta") or {}, {**args, "oldest": True})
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
