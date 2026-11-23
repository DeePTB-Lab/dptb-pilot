from __future__ import annotations

import asyncio
import contextlib
import io
import json
import os
import sys

from .registry import ToolRegistry, resolve_paths, resolve_workspace_strings
from .config import workspace_root


async def main() -> int:
    payload = json.loads(sys.stdin.read() or "{}")
    tool = str(payload.get("tool") or "")
    args = payload.get("args") or {}
    registry = ToolRegistry()
    spec = registry.get(tool)
    args = resolve_workspace_strings(resolve_paths(spec.function, args, workspace_root()), workspace_root())
    captured_out, captured_err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(captured_out), contextlib.redirect_stderr(captured_err):
        result = await registry.invoke(tool, args)
    print(json.dumps({"ok": True, "data": result, "stdout": captured_out.getvalue(), "stderr": captured_err.getvalue()}, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(asyncio.run(main()))
    except Exception as exc:
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False))
        raise SystemExit(1)

