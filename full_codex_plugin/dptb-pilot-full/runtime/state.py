from __future__ import annotations

import json
import os
import re
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from .config import state_root

_thread_lock = threading.RLock()


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def file_lock(path: Path) -> Iterator[None]:
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = path.with_suffix(path.suffix + ".lock")
    with _thread_lock, lock_path.open("a+b") as handle:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            if handle.read(1) == b"":
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def atomic_write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2, default=str)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


def read_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        damaged = path.with_name(path.name + f".corrupt-{int(datetime.now().timestamp())}")
        try:
            os.replace(path, damaged)
        except OSError:
            pass
        return default
    return value


class StateStore:
    def __init__(self, root: Path | None = None, session_id: str = "default") -> None:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", str(session_id)):
            raise ValueError("Session ID may contain only letters, digits, '_' and '-'")
        self.root = (root or state_root()).resolve()
        self.session_id = session_id
        self.session = self.root / "sessions" / session_id
        self.tasks = self.session / "tasks"
        self.workflows = self.session / "workflows"
        self.runs = self.session / "runs"
        self.continuations = self.session / "continuations"
        self.wakeups = self.session / "wakeups"
        self.files = self.session / "files"
        self.artifacts = self.session / "artifacts.json"
        for directory in (self.tasks, self.workflows, self.runs, self.files, self.continuations, self.wakeups):
            directory.mkdir(parents=True, exist_ok=True)

    def path(self, kind: str, identifier: str) -> Path:
        if kind not in {"tasks", "workflows", "runs", "continuations", "wakeups"}:
            raise ValueError(f"Invalid state collection: {kind}")
        if not identifier or not re.fullmatch(r"[A-Za-z0-9_.-]{1,256}", identifier) or identifier in {".", ".."}:
            raise ValueError("Invalid state identifier")
        return getattr(self, kind) / f"{identifier}.json"

    def save(self, kind: str, identifier: str, value: dict[str, Any]) -> None:
        path = self.path(kind, identifier)
        with file_lock(path):
            atomic_write_json(path, value)

    def load(self, kind: str, identifier: str) -> dict[str, Any] | None:
        path = self.path(kind, identifier)
        with file_lock(path):
            value = read_json(path)
        return value if isinstance(value, dict) else None

    def list(self, kind: str) -> list[dict[str, Any]]:
        if kind not in {"tasks", "workflows", "runs", "continuations", "wakeups"}:
            raise ValueError(f"Invalid state collection: {kind}")
        directory: Path = getattr(self, kind)
        values = []
        for path in sorted(directory.glob("*.json"), key=lambda item: item.stat().st_mtime, reverse=True):
            value = read_json(path)
            if isinstance(value, dict):
                values.append(value)
        return values

    def append_event(self, event: dict[str, Any]) -> None:
        path = self.session / "events.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        record = {"timestamp": utc_now(), **event}
        with file_lock(path), path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")

