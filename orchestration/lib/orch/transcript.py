"""Read the last context size from a session transcript (JSONL), tail only."""
import json
import os
from typing import Optional

TAIL_BYTES = 2 * 1024 * 1024
_KEYS = ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")


def last_context_tokens(path: str) -> Optional[int]:
    """Sum of the input token counts on the last assistant usage, or None."""
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            start = max(0, size - TAIL_BYTES)
            f.seek(start)
            data = f.read()
    except OSError:
        return None
    lines = data.split(b"\n")
    if start > 0:
        lines = lines[1:]  # the first line may be cut in half
    for raw in reversed(lines):
        raw = raw.strip()
        if not raw or b"usage" not in raw:
            continue
        try:
            obj = json.loads(raw.decode("utf-8", "replace"))
        except ValueError:
            continue
        if not isinstance(obj, dict):
            continue
        msg = obj.get("message")
        usage = msg.get("usage") if isinstance(msg, dict) else None
        if obj.get("type") != "assistant" or not isinstance(usage, dict):
            continue
        return sum(int(usage.get(k) or 0) for k in _KEYS)
    return None
