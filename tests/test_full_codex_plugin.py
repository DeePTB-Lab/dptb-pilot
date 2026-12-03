from __future__ import annotations

import asyncio
import ast
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest


PLUGIN = Path(__file__).parents[1] / "full_codex_plugin" / "dptb-pilot-full"
sys.path.insert(0, str(PLUGIN))

from runtime.config import redacted_config, save_config
from runtime.artifacts import is_artifact_producer, list_artifacts, record_task
from runtime.executors.remote import RemoteExecutor
from runtime.registry import ToolRegistry
from runtime.state import StateStore
from runtime.workflow import WorkflowEngine, validate_plan


def test_manifest_has_no_mcp_server_and_installer_exists():
    manifest = json.loads((PLUGIN / ".codex-plugin" / "plugin.json").read_text())
    assert "mcpServers" not in manifest
    assert (PLUGIN / "scripts" / "install.ps1").is_file()


def test_registry_covers_existing_mcp_decorated_tools():
    repo = Path(__file__).parents[1]
    decorated = set()
    for module in (repo / "dptb_pilot" / "tools" / "modules").rglob("*.py"):
        try:
            tree = ast.parse(module.read_text(encoding="utf-8"))
        except (OSError, SyntaxError):
            continue
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if any(
                isinstance(decorator, ast.Call)
                and isinstance(decorator.func, ast.Attribute)
                and isinstance(decorator.func.value, ast.Name)
                and decorator.func.value.id == "mcp"
                and decorator.func.attr == "tool"
                for decorator in node.decorator_list
            ):
                decorated.add(node.name)
    assert decorated <= set(ToolRegistry().names())


def test_state_rejects_path_traversal_and_redacts_profile_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("DPTB_PILOT_WORKSPACE", str(tmp_path))
    store = StateStore(root=tmp_path / ".state", session_id="test_session")
    with pytest.raises(ValueError):
        store.path("tasks", "../escape")
    save_config({"profiles": {"remote": {"type": "bohrium", "password": "do-not-store"}}})
    assert "password" not in json.dumps(redacted_config())


def test_local_tool_schema_and_workspace_call(tmp_path, monkeypatch):
    monkeypatch.setenv("DPTB_PILOT_WORKSPACE", str(tmp_path))
    registry = ToolRegistry()
    schema = registry.get("list_workspace_files").schema()
    assert schema["properties"]["work_path"]["type"] == "string"
    result = asyncio.run(registry.invoke("list_workspace_files", {"work_path": str(tmp_path)}))
    assert "Workspace is empty" in result


def test_artifact_manifest_tracks_workspace_file_and_excludes_retrieval(tmp_path, monkeypatch):
    monkeypatch.setenv("DPTB_PILOT_WORKSPACE", str(tmp_path))
    store = StateStore(root=tmp_path / ".dptb-pilot", session_id="artifact_test")
    result_file = tmp_path / "band.dat"
    result_file.write_text("band output")
    artifacts = record_task(store, "task1", "wf1", "band_predict", {"output_file": str(result_file)})
    assert artifacts[0]["mime_type"] == "application/octet-stream"
    listed = list_artifacts(store)
    assert listed[0]["absolute_path"] == str(result_file)
    assert is_artifact_producer("band_predict", "deeptb")
    assert not is_artifact_producer("search_knowledge_base", "knowledge")


def test_hook_blocks_shell_computation_and_allows_dptb_cli(tmp_path):
    hook = PLUGIN / "hooks" / "strict_science_policy.py"
    env = {**os.environ, "PLUGIN_DATA": str(tmp_path)}

    def run(mode, payload):
        result = subprocess.run([sys.executable, str(hook), mode], input=json.dumps(payload), text=True, capture_output=True, env=env, check=True)
        return json.loads(result.stdout or "{}")

    run("user-prompt", {"session_id": "hook-test", "prompt": "calculate a DFT band structure"})
    blocked = run("pre-tool", {"session_id": "hook-test", "tool_name": "shell", "tool_input": {"command": "python -c 'import numpy'"}})
    assert blocked["hookSpecificOutput"]["permissionDecision"] == "deny"
    allowed = run("pre-tool", {"session_id": "hook-test", "tool_name": "shell", "tool_input": {"command": "& C:\\plugin\\scripts\\dptb.ps1 tool call band_gap"}})
    assert allowed == {}


def test_workflow_requires_approval_and_then_runs(tmp_path, monkeypatch):
    monkeypatch.setenv("DPTB_PILOT_WORKSPACE", str(tmp_path))
    monkeypatch.setenv("DPTB_PILOT_REPO_ROOT", str(Path(__file__).parents[1]))
    registry = ToolRegistry()
    engine = WorkflowEngine(root=tmp_path / ".state", registry=registry)
    plan = {"tasks": [{"id": "T1", "tool": "list_workspace_files", "args": {"work_path": str(tmp_path)}}], "execution": {"mode": "Local"}}
    workflow = engine.commit(plan)
    with pytest.raises(RuntimeError, match="approved"):
        asyncio.run(engine.run(workflow["workflow_id"]))
    engine.decide(workflow["workflow_id"], "approved")
    result = asyncio.run(engine.run(workflow["workflow_id"]))
    assert result["status"] == "succeeded"


def test_remote_executor_preserves_submission_handle(tmp_path):
    class FakeRegistry:
        def get(self, _name):
            class Spec:
                function = lambda **_kwargs: None
                remote_capable = True
            return Spec()

    class FakeExecutor:
        def submit(self, _fn, _kwargs):
            return {"job_id": "submission-hash", "extra_info": {"bohr_job_id": "bohr-job"}}

    async def scenario():
        executor = RemoteExecutor(FakeRegistry(), isolated=False)
        executor._executor = lambda _profile_id, _profile: FakeExecutor()
        result = await executor.submit("remote", {"type": "slurm"}, "tool", {}, tmp_path)
        assert result["remote_task_id"] == "submission-hash"
        assert result["submission_hash"] == "submission-hash"
        assert result["bohrium_job_id"] == "bohr-job"

    asyncio.run(scenario())


def test_remote_submissions_can_overlap_and_uncertain_submit_is_not_retried(tmp_path):
    class FakeRegistry:
        def get(self, _name):
            class Spec:
                function = lambda **_kwargs: None
                remote_capable = True
            return Spec()

    async def scenario():
        executor = RemoteExecutor(FakeRegistry())
        active = 0
        peak = 0

        async def mock_operation(payload, _task_dir):
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0.03)
            active -= 1
            return {"job_id": payload["args"]["id"]}

        executor._isolated_call = mock_operation
        profile = {"type": "bohrium"}
        results = await asyncio.gather(
            executor.submit("remote", profile, "tool", {"id": "a"}, tmp_path / "a"),
            executor.submit("remote", profile, "tool", {"id": "b"}, tmp_path / "b"),
        )
        assert peak == 2
        assert {item["submission_hash"] for item in results} == {"a", "b"}

        from runtime.executors.remote import RemoteOperationError, RemoteSubmissionUncertain

        async def uncertain(_payload, _task_dir):
            raise RemoteOperationError("connection dropped", uncertain=True)

        executor._isolated_call = uncertain
        with pytest.raises(RemoteSubmissionUncertain):
            await executor.submit("remote", profile, "tool", {"id": "c"}, tmp_path / "c")

    asyncio.run(scenario())


def test_runner_marks_interrupted_remote_submission_unknown_without_resubmitting(tmp_path, monkeypatch):
    monkeypatch.setenv("DPTB_PILOT_WORKSPACE", str(tmp_path))
    store = StateStore(session_id="default")
    started = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat()
    store.save("tasks", "uncertain", {
        "state_id": "uncertain", "task_id": "uncertain", "tool": "run_abacus",
        "status": "submitting", "submission_started_at": started,
        "profile_id": "bohrium-main", "task_dir": str(tmp_path / "task"),
    })

    from runtime.runner import run_once

    result = asyncio.run(run_once())
    state = store.load("tasks", "uncertain")
    assert state["status"] == "submission_unknown"
    assert state.get("remote_task_id") is None
    assert result["updated"] == []
