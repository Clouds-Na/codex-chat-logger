"""Read-only sidebar cache. The MCP server dispatches requests serially."""
from collections import OrderedDict
from dataclasses import dataclass
import os
import re
import sys

import logger as log

MAX_SESSIONS = 3
MAX_BYTES = 16 * 1024 * 1024
CHUNK = 64 * 1024
# Only skip known envelopes. Other layouts go through the normal JSON decoder.
COMPACTED = re.compile(rb'^\{"timestamp":"[0-9TZ:.\-]+",(?:"ordinal":[0-9]+,)?"type":"compacted","payload":')
_cache = OrderedDict()


class SnapshotStream:
    """Limit scanning to the initial file length, preserving real byte offsets."""

    def __init__(self, file, end):
        self.file, self.end = file, end
        self.tell, self.seek = file.tell, file.seek

    def readline(self):
        head = self.file.readline(min(CHUNK, max(0, self.end - self.tell())))
        if len(head) < CHUNK or head.endswith(b"\n"):
            return head
        if COMPACTED.match(head):
            while head and not head.endswith(b"\n"):
                head = self.file.readline(min(CHUNK, max(0, self.end - self.tell())))
            # Keep an event boundary; never join an image to an unrelated prompt.
            return b"{}\n" if head else b""
        return head + self.file.readline(max(0, self.end - self.tell()))


def append(turns, segments):
    for segment in segments:
        if not segment.resumed:
            turns.append(dict(n=len(turns)+1, flags=[], refs=[], sections=[], question="", answer=""))
        turn = turns[-1]
        parts = turn["sections"] or [turn["question"]]
        flags = turn["flags"]
        if segment.resumed:
            parts[-1] += "\n\n状态： ▶️ 用户恢复任务"
        for i, message in enumerate(segment.messages):
            if i or segment.resumed:
                parts[-1] += "\n\n用户（补充）： "
                if "extra" not in flags:
                    flags.append("extra")
            if isinstance(message, str):
                parts[-1] += message
                continue
            parts[-1] += message.text
            if "image" not in flags:
                flags.append("image")
            for index in range(message.count):
                turn["refs"].append((message.position, index, message.count))
                parts[-1] += "\n\n"
                parts.append("")
        if segment.interrupted:
            parts[-1] += "\n\n状态： ⏹️ 用户主动中止"
            if "stop" not in flags:
                flags.append("stop")
        parts[0] = parts[0].lstrip()
        parts[-1] = parts[-1].rstrip()
        turn.update(question="〔截图〕".join(parts), answer=segment.answer.strip(),
                    sections=parts if turn["refs"] else [], images=len(turn["refs"]))


def weight(value):
    """Conservative payload estimate, charging repeated strings separately."""
    if isinstance(value, dict):
        return sys.getsizeof(value) + sum(map(weight, value.values()))
    if isinstance(value, (list, tuple)):
        return sys.getsizeof(value) + sum(map(weight, value))
    return sys.getsizeof(value)


@dataclass
class Entry:
    identity: tuple
    length: int
    modified: int
    turns: list
    offset: int = 0
    tail: str = ""
    recent: tuple = ()
    pending: str | None = None
    cost: int = 0


def read(source, sid, allowed):
    key = (source, sid)
    entry = _cache.pop(key, None)
    if entry is None and not allowed:
        return None
    with source.open("rb") as f:
        st = os.fstat(f.fileno())
        identity = st.st_dev, st.st_ino
        if (not entry or entry.identity != identity or st.st_size < entry.length
                or (st.st_size == entry.length and st.st_mtime_ns != entry.modified)
                or log.tail_hash(f, entry.offset) != entry.tail):
            entry = Entry(identity, -1, 0, [])
        if st.st_size != entry.length:
            stream = SnapshotStream(f, st.st_size)
            segments, offset, finished, _, pending = log.scan(
                stream, entry.offset, None, entry.recent, entry.pending)
            if segments:
                append(entry.turns, segments)
            entry.offset, entry.pending = offset, pending
            entry.recent = (entry.recent + tuple(finished))[-64:]
            entry.tail = log.tail_hash(f, offset)
            entry.length, entry.modified = st.st_size, st.st_mtime_ns
            if segments or finished or not entry.cost:
                entry.cost = weight(entry.turns) + weight(entry.recent)
    # A session larger than the budget can still be read without retaining its text.
    _cache[key] = entry if entry.cost <= MAX_BYTES else Entry(identity, -1, 0, [])
    while len(_cache) > MAX_SESSIONS or sum(x.cost for x in _cache.values()) > MAX_BYTES:
        _cache.popitem(last=False)
    return entry
