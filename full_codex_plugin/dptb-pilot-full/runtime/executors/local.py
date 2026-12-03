from __future__ import annotations

import asyncio
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Awaitable, Callable

from ..config import load_config, python_executable, workspace_root
from ..registry import ToolRegistry
from ..processes import background_process_options


class LocalExecutor:
    mode = "Local"

    def __init__(self, registry: ToolRegistry | None = None) -> None:
        self.registry = registry or ToolRegistry()

    @staticmethod
    def terminate_pid(pid: int) -> None:
        if pid <= 0:
            raise ValueError("Invalid local task process ID")
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, check=False, timeout=15, **background_process_options())
        else:
            os.killpg(pid, signal.SIGTERM)

    async def invoke(self, tool: str, args: dict[str, Any], *, task_dir: Path, timeout: float | None = None) -> dict[str, Any]:
        task_dir.mkdir(parents=True, exist_ok=True)
        started = time.time()
        config = load_config()
        runtime_dir = Path(__file__).resolve().parents[1]
        worker = runtime_dir / "worker.py"
        python_path = python_executable()
        if os.path.dirname(str(python_path)) and not Path(str(python_path)).expanduser().is_file():
            return {
                "status": "failed", "result": None, "stdout": "", "stderr": "",
                "error": f"Configured Python interpreter does not exist: {python_path}",
                "duration_seconds": round(time.time() - started, 3), "task_dir": str(task_dir),
                "execution_mode": self.mode,
            }
        python_path = str(Path(str(python_path)).expanduser()) if os.path.dirname(str(python_path)) else str(python_path)
        env = os.environ.copy()
        env["DPTB_PILOT_LOCAL_MODE"] = "1"
        env["DP_AGENT_RUNNING_MODE"] = "1"
        env["DPTB_PILOT_WORKSPACE"] = str(workspace_root())
        repo_root = os.getenv("DPTB_PILOT_REPO_ROOT")
        if repo_root:
            env["PYTHONPATH"] = os.pathsep.join([repo_root, str(runtime_dir.parent), env.get("PYTHONPATH", "")])
        process = None
        try:
            process = await asyncio.create_subprocess_exec(
                python_path,
                "-m",
                "runtime.worker",
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=task_dir,
                env=env,
                **background_process_options(new_group=True),
                start_new_session=(os.name != "nt"),
            )
            pid_file = task_dir / "worker.pid"
            pid_file.write_text(str(process.pid), encoding="utf-8")
            payload = json.dumps({"tool": tool, "args": args}, ensure_ascii=False, default=str).encode("utf-8")
            try:
                configured_timeout = timeout if timeout is not None else config.get("local_task_timeout_seconds")
                stdout, stderr = await asyncio.wait_for(process.communicate(payload), timeout=float(configured_timeout)) if configured_timeout else await process.communicate(payload)
            except asyncio.TimeoutError:
                try:
                    self.terminate_pid(process.pid)
                except OSError:
                    pass
                await process.wait()
                raise
            decoded = json.loads(stdout.decode("utf-8", errors="replace")) if stdout else {}
            if process.returncode != 0 or not decoded.get("ok"):
                raise RuntimeError(decoded.get("error") or stderr.decode("utf-8", errors="replace") or f"Tool process exited {process.returncode}")
            result = decoded.get("data")
            captured_stdout = str(decoded.get("stdout") or "")
            captured_stderr = str(decoded.get("stderr") or "")
            status = "succeeded"
            exception = None
        except asyncio.TimeoutError:
            result, status, exception = None, "failed", "Local tool timed out"
            captured_stdout, captured_stderr = "", ""
        except asyncio.CancelledError:
            if process is not None and process.returncode is None:
                try:
                    self.terminate_pid(process.pid)
                    await process.wait()
                except OSError:
                    pass
            raise
        except Exception as exc:
            result, status, exception = None, "failed", f"{type(exc).__name__}: {exc}"
            captured_stdout, captured_stderr = "", ""
        finally:
            (task_dir / "worker.pid").unlink(missing_ok=True)
        return {
            "status": status,
            "result": result,
            "stdout": captured_stdout,
            "stderr": captured_stderr,
            "error": exception,
            "duration_seconds": round(time.time() - started, 3),
            "task_dir": str(task_dir),
            "execution_mode": self.mode,
        }

