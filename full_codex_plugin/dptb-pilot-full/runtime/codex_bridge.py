"""Event-driven access to Codex's own runtime; no DPTB server or LLM client."""
from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from .config import load_config, workspace_root
from .processes import background_process_options


def executable() -> str:
    configured = load_config().get("continuation", {}).get("codex_path")
    candidates = [configured, os.getenv("CODEX_APP_RUNTIME_CLI_PATH"), shutil.which("codex.exe"), shutil.which("codex")]
    app_root = Path(os.getenv("LOCALAPPDATA", "")) / "OpenAI" / "Codex" / "bin"
    if app_root.is_dir():
        candidates.extend(sorted(app_root.glob("*/codex.exe"), key=lambda path: path.stat().st_mtime, reverse=True))
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return str(Path(candidate).resolve())
    raise RuntimeError("Codex CLI not found; configure continuation.codex_path")


class RpcError(RuntimeError):
    pass


class InteractionRequired(RpcError):
    pass


class CodexConnection:
    def __init__(self, *, native: bool = False, timeout: float = 20) -> None:
        self.native = native
        self.timeout = timeout
        self.messages: queue.Queue = queue.Queue()
        self.notifications: list[dict[str, Any]] = []
        self.sequence = 0
        self.process = subprocess.Popen(
            [executable(), "app-server", "--stdio" if native else "proxy"],
            cwd=workspace_root(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
            **background_process_options(),
        )
        threading.Thread(target=self._read, daemon=True).start()
        try:
            self.call("initialize", {"clientInfo": {"name": "dptb_pilot_full", "version": "0.1.0"}, "capabilities": {"experimentalApi": True}})
            self.send({"method": "initialized"})
        except Exception:
            self.close()
            raise

    def _read(self) -> None:
        try:
            for line in self.process.stdout:
                try:
                    self.messages.put(json.loads(line))
                except ValueError:
                    continue
        finally:
            self.messages.put(None)
            self.process.stdout.close()

    def send(self, value: dict[str, Any]) -> None:
        self.process.stdin.write(json.dumps(value, ensure_ascii=True) + "\n")
        self.process.stdin.flush()

    def receive(self, timeout: float | None = None) -> dict[str, Any]:
        value = self.messages.get(timeout=timeout)
        if value is None:
            raise ConnectionError("Codex connection closed")
        if "method" in value and "id" in value:
            # Never auto-approve a permission or user-input request from a headless turn.
            self.send({"id": value["id"], "error": {"code": -32603, "message": "DPTB continuation requires user attention; resume in Codex."}})
            raise InteractionRequired(f"Resumed Codex turn requires user input or approval ({value['method']})")
        return value

    def call(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        self.sequence += 1
        identifier = self.sequence
        self.send({"id": identifier, "method": method, "params": params})
        deadline = time.monotonic() + self.timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"Codex {method} timed out")
            value = self.receive(remaining)
            if value.get("id") == identifier:
                if "error" in value:
                    # Do not copy server messages (which can contain user data) to logs.
                    raise RpcError(f"Codex {method} failed (code {value['error'].get('code')})")
                return value.get("result", {})
            if "method" in value:
                self.notifications.append(value)

    def queued(self, thread_id: str) -> list[dict[str, Any]]:
        items = []
        cursor = None
        while True:
            result = self.call("thread/queue/list", {"threadId": thread_id, "limit": 100, "cursor": cursor})
            items.extend(result.get("data", []))
            cursor = result.get("nextCursor")
            if not cursor:
                return items

    def start_queued(self, thread_id: str, queued_id: str) -> str:
        # Recent runtimes auto-consume queue/add on an idle loaded thread.
        # In that case queue/start reports "not found", but turn/started is
        # the positive evidence of consumption. Never enqueue a second message.
        try:
            return self.call("thread/queue/start", {"threadId": thread_id, "queuedSubmissionId": queued_id})["turn"]["id"]
        except InteractionRequired:
            raise
        except RpcError:
            deadline = time.monotonic() + 5
            while True:
                for notice in self.notifications:
                    params = notice.get("params", {})
                    if notice.get("method") == "turn/started" and params.get("threadId") == thread_id:
                        return params["turn"]["id"]
                if time.monotonic() >= deadline:
                    raise
                try:
                    self.notifications.append(self.receive(deadline - time.monotonic()))
                except queue.Empty:
                    raise RpcError("Codex queued start could not be confirmed") from None

    def close(self) -> None:
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)
        # The reader owns stdout. Closing it from here can deadlock on Windows
        # when a descendant still holds the pipe open after Codex exits.
        if self.process.stdin:
            self.process.stdin.close()


def connect() -> CodexConnection:
    """Prefer the desktop daemon; packaged desktop Windows builds may lack it."""
    try:
        return CodexConnection()
    except (OSError, ConnectionError, queue.Empty, RpcError):
        if not load_config().get("continuation", {}).get("native_fallback", True):
            raise RuntimeError("Codex daemon unavailable and native_fallback is disabled") from None
        return CodexConnection(native=True)


def doctor(thread_id: str | None) -> dict[str, Any]:
    connection = None
    try:
        connection = connect()
        if thread_id:
            connection.call("thread/read", {"threadId": thread_id, "includeTurns": False})
            connection.queued(thread_id)
        return {"ready": bool(thread_id), "transport": "native_stdio" if connection.native else "daemon_proxy", "thread_id": thread_id,
                "model_called": False, "error": None if thread_id else "No Codex thread ID; run from a Codex conversation"}
    except Exception as exc:
        return {"ready": False, "model_called": False, "error": f"Codex connection check failed: {type(exc).__name__}"}
    finally:
        if connection:
            connection.close()
