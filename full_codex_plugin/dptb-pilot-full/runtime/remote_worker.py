from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from .executors.remote import RemoteExecutor


def main() -> int:
    payload = json.loads(sys.stdin.read() or "{}")
    operation = str(payload.get("operation") or "")
    profile_id = str(payload.get("profile_id") or "")
    profile = payload.get("profile") or {}
    if not isinstance(profile, dict):
        raise ValueError("Remote profile must be an object")
    task_dir = Path.cwd()
    executor = RemoteExecutor(isolated=False)
    if operation == "submit":
        data: Any = executor._submit_sync(profile_id, profile, str(payload.get("tool") or ""), payload.get("args") or {}, task_dir)
    elif operation in {"status", "result", "cancel"}:
        data = executor._invoke_sync(operation, profile_id, profile, str(payload.get("remote_job_id") or ""), task_dir)
    else:
        raise ValueError(f"Unsupported remote operation: {operation}")
    print(json.dumps({"ok": True, "data": data}, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(json.dumps({"ok": False, "uncertain": operation == "submit", "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False))
        raise SystemExit(1)
