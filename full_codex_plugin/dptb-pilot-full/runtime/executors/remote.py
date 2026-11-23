from __future__ import annotations

import asyncio
import json
import os
import subprocess
from ..processes import background_process_options
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from ..config import get_secret, python_executable
from ..registry import ToolRegistry, _convert_inputs


class RemoteSubmissionUncertain(RuntimeError):
    """The remote service may have accepted the request; automatic resubmission is unsafe."""


class RemoteOperationError(RuntimeError):
    def __init__(self, message: str, *, uncertain: bool = False) -> None:
        super().__init__(message)
        self.uncertain = uncertain


def _execution_config(profile_id: str, profile: dict[str, Any]) -> dict[str, Any]:
    kind = str(profile.get("type") or "").lower()
    if kind == "bohrium":
        username = str(profile.get("username") or profile.get("email") or "")
        password = get_secret(profile_id, "password", required=True)
        project_id = str(profile.get("project_id") or "")
        if not username or not project_id:
            raise RuntimeError("Bohrium profile requires username/email and project_id")
        resources = dict(profile.get("resources") or {})
        resources.setdefault("envs", {})
        return {
            "type": "dispatcher",
            "machine": {
                "batch_type": "Bohrium",
                "context_type": "Bohrium",
                "remote_profile": {
                    "email": username,
                    "password": password,
                    "program_id": int(project_id),
                    "input_data": {
                        "image_name": profile.get("image_name") or "registry.dp.tech/dptech/dp/native/prod-35271/dptb-pilot-test:0.2",
                        "job_type": "container",
                        "platform": profile.get("platform") or "ali",
                        "scass_type": profile.get("scass_type") or "c2_m4_cpu",
                    },
                },
            },
            "resources": resources,
            "python_executable": str(profile.get("python_path") or os.getenv("DPTB_PILOT_PYTHON") or "python3"),
        }
    if kind == "slurm":
        required = ["remote_root", "hostname", "username", "key_filename"]
        missing = [key for key in required if not profile.get(key)]
        if missing:
            raise RuntimeError(f"Slurm profile is missing: {', '.join(missing)}")
        resources = dict(profile.get("resources") or {})
        resources.setdefault("envs", {})
        return {
            "type": "dispatcher",
            "machine": {
                "batch_type": "Slurm",
                "context_type": "SSHContext",
                "remote_root": profile["remote_root"],
                "remote_profile": {
                    "hostname": profile["hostname"],
                    "username": profile["username"],
                    "port": int(profile.get("port", 22)),
                    "key_filename": profile["key_filename"],
                },
            },
            "resources": resources,
            "python_executable": str(profile.get("python_path") or os.getenv("DPTB_PILOT_PYTHON") or "python3"),
        }
    raise RuntimeError(f"Unsupported remote profile type: {kind}")


class RemoteExecutor:
    """Direct DPDispatcher adapter; no MCP or HTTP server is involved."""

    def __init__(self, registry: ToolRegistry | None = None, *, isolated: bool = True) -> None:
        self.registry = registry or ToolRegistry()
        self.isolated = isolated

    def _executor(self, profile_id: str, profile: dict[str, Any]):
        os.environ.setdefault("DP_AGENT_RUNNING_MODE", "1")
        from dptb_pilot.tools.executor import register_nested_path_dispatcher
        from dp.agent.server.executor import executor_dict

        register_nested_path_dispatcher()
        config = _execution_config(profile_id, profile)
        executor_type = config.pop("type")
        return executor_dict[executor_type](**config)

    def _stage_args(self, profile_id: str, profile: dict[str, Any], tool: str, args: dict[str, Any], task_dir: Path) -> dict[str, Any]:
        spec = self.registry.get(tool)
        converted = _convert_inputs(spec.function, args)
        from dp.agent.server.storage import storage_dict

        def stage(value: Any, field: str) -> Any:
            raw_value = os.fspath(value) if isinstance(value, (str, Path)) else None
            if raw_value and "://" in raw_value:
                uri = raw_value
                parsed = urlparse(uri)
                scheme = parsed.scheme.lower()
                key = uri[len(parsed.scheme) + 3:]
                config: dict[str, Any] = {}
                if scheme == "bohrium":
                    config = {
                        "username": profile.get("username") or profile.get("email"),
                        "password": get_secret(profile_id, "password", required=True),
                        "project_id": str(profile.get("project_id") or ""),
                    }
                storage = storage_dict[scheme](**config)
                destination = task_dir / "inputs" / field
                destination.parent.mkdir(parents=True, exist_ok=True)
                return Path(storage.download(key, str(destination)))
            if isinstance(value, Path):
                return value
            if isinstance(value, str) and (os.path.isabs(value) or value.startswith(".")):
                return Path(value)
            if isinstance(value, list):
                return [stage(item, f"{field}-{index}") for index, item in enumerate(value)]
            if isinstance(value, tuple):
                return tuple(stage(item, f"{field}-{index}") for index, item in enumerate(value))
            if isinstance(value, dict):
                return {key: stage(item, f"{field}-{key}") for key, item in value.items()}
            return value

        return {key: stage(value, key) for key, value in converted.items()}

    def _submit_sync(self, profile_id: str, profile: dict[str, Any], tool: str, args: dict[str, Any], task_dir: Path) -> dict[str, Any]:
        spec = self.registry.get(tool)
        if not spec.remote_capable:
            raise RuntimeError(f"Tool {tool} is local-only")
        task_dir.mkdir(parents=True, exist_ok=True)
        cwd = Path.cwd()
        os.chdir(task_dir)
        try:
            executor = self._executor(profile_id, profile)
            prepared = self._stage_args(profile_id, profile, tool, args, task_dir)
            try:
                return executor.submit(spec.function, prepared)
            except Exception as exc:
                raise RemoteSubmissionUncertain(f"{type(exc).__name__}: {exc}") from exc
        finally:
            os.chdir(cwd)

    def _invoke_sync(self, operation: str, profile_id: str, profile: dict[str, Any], remote_job_id: str, task_dir: Path) -> Any:
        cwd = Path.cwd()
        os.chdir(task_dir)
        try:
            executor = self._executor(profile_id, profile)
            if operation == "status":
                return str(executor.query_status(remote_job_id))
            if operation == "result":
                return executor.get_results(remote_job_id)
            if operation == "cancel":
                executor.terminate(remote_job_id)
                return None
            raise ValueError(f"Unsupported remote operation: {operation}")
        finally:
            os.chdir(cwd)

    async def _isolated_call(self, payload: dict[str, Any], task_dir: Path) -> Any:
        """Run DPDispatcher in a child process so independent submissions never share cwd."""
        runtime_dir = Path(__file__).resolve().parents[1]
        env = os.environ.copy()
        repo_root = os.getenv("DPTB_PILOT_REPO_ROOT")
        env["DPTB_PILOT_LOCAL_MODE"] = "1"
        if repo_root:
            env["PYTHONPATH"] = os.pathsep.join([str(runtime_dir.parent), repo_root, env.get("PYTHONPATH", "")])
        python_path = python_executable()
        process = await asyncio.create_subprocess_exec(
            str(python_path), "-m", "runtime.remote_worker",
            cwd=str(task_dir), env=env,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            **background_process_options(),
        )
        stdout, stderr = await process.communicate(json.dumps(payload, default=str).encode("utf-8"))
        try:
            response = json.loads(stdout.decode("utf-8")) if stdout else {}
        except json.JSONDecodeError:
            message = stderr.decode("utf-8", errors="replace").strip() or stdout.decode("utf-8", errors="replace")
            raise RemoteOperationError(message or f"remote worker exited {process.returncode}", uncertain=payload.get("operation") == "submit")
        if not response.get("ok"):
            raise RemoteOperationError(response.get("error") or "remote worker failed", uncertain=bool(response.get("uncertain")))
        if process.returncode != 0:
            message = stderr.decode("utf-8", errors="replace").strip() or f"remote worker exited {process.returncode}"
            raise RemoteOperationError(message, uncertain=payload.get("operation") == "submit")
        return response.get("data")

    async def submit(self, profile_id: str, profile: dict[str, Any], tool: str, args: dict[str, Any], task_dir: Path) -> dict[str, Any]:
        task_dir.mkdir(parents=True, exist_ok=True)
        payload = {"operation": "submit", "profile_id": profile_id, "profile": profile, "tool": tool, "args": args}
        try:
            if self.isolated:
                response = await self._isolated_call(payload, task_dir)
            else:
                response = await asyncio.to_thread(self._submit_sync, profile_id, profile, tool, args, task_dir)
        except RemoteOperationError as exc:
            if exc.uncertain:
                raise RemoteSubmissionUncertain(str(exc)) from exc
            raise
        except Exception as exc:
            raise RemoteSubmissionUncertain(f"Submission outcome unknown: {type(exc).__name__}: {exc}") from exc
        response = response if isinstance(response, dict) else {"result": response}
        return {
            "status": "submitted",
            "execution_mode": str(profile.get("type") or "remote").title(),
            "profile_id": profile_id,
            "task_dir": str(task_dir),
            "remote": response,
            "remote_task_id": response.get("job_id"),
            "submission_hash": response.get("job_id"),
            "bohrium_job_id": (response.get("extra_info") or {}).get("bohr_job_id"),
            "submitted_at": time.time(),
        }

    async def status(self, profile_id: str, profile: dict[str, Any], remote_job_id: str, task_dir: Path) -> str:
        payload = {"operation": "status", "profile_id": profile_id, "profile": profile, "remote_job_id": remote_job_id}
        value = await self._isolated_call(payload, task_dir) if self.isolated else await asyncio.to_thread(self._invoke_sync, "status", profile_id, profile, remote_job_id, task_dir)
        return str(value)

    async def result(self, profile_id: str, profile: dict[str, Any], remote_job_id: str, task_dir: Path) -> Any:
        payload = {"operation": "result", "profile_id": profile_id, "profile": profile, "remote_job_id": remote_job_id}
        return await self._isolated_call(payload, task_dir) if self.isolated else await asyncio.to_thread(self._invoke_sync, "result", profile_id, profile, remote_job_id, task_dir)

    async def cancel(self, profile_id: str, profile: dict[str, Any], remote_job_id: str, task_dir: Path) -> None:
        payload = {"operation": "cancel", "profile_id": profile_id, "profile": profile, "remote_job_id": remote_job_id}
        if self.isolated:
            await self._isolated_call(payload, task_dir)
        else:
            await asyncio.to_thread(self._invoke_sync, "cancel", profile_id, profile, remote_job_id, task_dir)

