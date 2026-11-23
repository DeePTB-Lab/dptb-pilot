"""Regression coverage for polling children launched by a consoleless runner."""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

PLUGIN = Path(__file__).parents[1] / "full_codex_plugin" / "dptb-pilot-full"
sys.path.insert(0, str(PLUGIN))

from runtime.processes import background_process_options


@pytest.mark.skipif(os.name != "nt", reason="Windows console allocation")
@pytest.mark.parametrize("new_group", [False, True])
def test_consoleless_parent_and_async_child_keep_pipes_without_a_console(new_group):
    # The runner has no console; piping stdout alone used to create a new one
    # for each worker. Check the actual OS console handle in both processes.
    script = r'''
import asyncio, ctypes, json, sys
from runtime.processes import background_process_options
async def main():
    child_code = "import ctypes,json,sys; print(json.dumps({'console':bool(ctypes.windll.kernel32.GetConsoleWindow()),'input':sys.stdin.read()})); print('diagnostic',file=sys.stderr)"
    child = await asyncio.create_subprocess_exec(sys.executable, '-c', child_code,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        **background_process_options())
    out, err = await child.communicate(b'payload')
    print(json.dumps({'parent_console':bool(ctypes.windll.kernel32.GetConsoleWindow()),
        'child':json.loads(out), 'stderr':err.decode().strip(), 'exit':child.returncode}))
asyncio.run(main())
'''
    result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True,
                            env={**os.environ, "PYTHONPATH": str(PLUGIN)}, timeout=20,
                            **background_process_options(new_group=new_group))
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload == {"parent_console": False, "child": {"console": False, "input": "payload"}, "stderr": "diagnostic", "exit": 0}


def test_remote_poll_worker_uses_hidden_launch_and_keeps_protocol(tmp_path, monkeypatch):
    from runtime.executors.remote import RemoteExecutor

    seen = {}
    class Child:
        returncode = 0
        async def communicate(self, payload):
            assert json.loads(payload)["operation"] == "status"
            return b'{"ok":true,"data":"running"}', b''

    async def spawn(*command, **kwargs):
        seen.update(kwargs)
        assert command[-1] == "runtime.remote_worker"
        return Child()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    monkeypatch.setenv("DPTB_PILOT_WORKSPACE", str(tmp_path))
    result = asyncio.run(RemoteExecutor()._isolated_call({"operation": "status"}, tmp_path))
    assert result == "running"
    if os.name == "nt":
        assert seen["creationflags"] & subprocess.CREATE_NO_WINDOW
        assert not seen["creationflags"] & subprocess.DETACHED_PROCESS
        assert seen["startupinfo"].wShowWindow == subprocess.SW_HIDE


@pytest.mark.skipif(os.name != "nt", reason="Windows cancellation")
def test_hidden_process_tree_can_still_be_cancelled():
    from runtime.executors.local import LocalExecutor

    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"],
                             **background_process_options(new_group=True))
    try:
        LocalExecutor.terminate_pid(child.pid)
        assert child.wait(timeout=10) != 0
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=5)
