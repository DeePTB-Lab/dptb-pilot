from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

PLUGIN = Path(__file__).parents[1] / "full_codex_plugin" / "dptb-pilot-full"
sys.path.insert(0, str(PLUGIN))

from runtime import continuation as c
from runtime import continuation_worker as worker
from runtime.config import save_config
from runtime.state import StateStore
from runtime.workflow import WorkflowEngine

THREAD = "00000000-0000-4000-8000-000000000001"


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("DPTB_PILOT_WORKSPACE", str(tmp_path))
    monkeypatch.setenv("CODEX_THREAD_ID", THREAD)
    monkeypatch.delenv("DPTB_PILOT_CONFIG", raising=False)
    monkeypatch.setenv("DPTB_PILOT_REPO_ROOT", str(PLUGIN.parents[1]))
    return StateStore()


def add_task(store, identifier, status="submitted"):
    store.save("tasks", identifier, {"state_id": identifier, "task_id": identifier, "status": status, "tool": "band_predict"})
    return c.attach(store, "tasks", identifier, "Calculate and explain a band structure")


def release(store, goal):
    c.wait(store, goal["id"])
    c.hook_turn(store, THREAD, stopped=True)
    c.change(store, "continuations", goal["id"], idle_since=time.time() - 5)


@pytest.fixture
def launched(monkeypatch):
    launched = []

    def launch(store, event):
        launched.append(event)
        c.change(store, "wakeups", event["id"], status="launching", worker_pid=os.getpid(), launched_at=time.time())

    monkeypatch.setattr(c, "launch", launch)
    return launched


def test_wait_is_token_free_and_coalesces_parallel_tasks(store, launched):
    goal = add_task(store, "a")
    add_task(store, "b")
    release(store, goal)
    for _ in range(20):
        assert c.tick(store) == []
    c.change(store, "tasks", "a", status="succeeded")
    assert c.tick(store) == []
    c.change(store, "tasks", "b", status="failed")
    assert len(c.tick(store)) == 1
    assert c.tick(store) == []
    assert len(launched) == 1
    summary = json.loads(Path(launched[0]["summary_path"]).read_text())
    assert {item["id"] for item in summary["targets"]} == {"a", "b"}
    assert summary["goal_complete"] is False


def test_no_resume_until_stop_and_user_turn_revokes_idle(store, launched):
    goal = add_task(store, "a", "succeeded")
    c.wait(store)
    assert c.tick(store) == []
    release(store, goal)
    c.hook_turn(store, THREAD, stopped=False)
    assert c.tick(store) == []
    release(store, goal)
    assert len(c.tick(store)) == 1


def test_pause_prevents_wakeup_and_pending_work_cannot_finish(store, launched):
    goal = add_task(store, "a")
    with pytest.raises(ValueError, match="Pending"):
        c.finish(store, goal["id"], "not done")
    release(store, goal)
    c.change(store, "continuations", goal["id"], status="paused")
    c.change(store, "tasks", "a", status="succeeded")
    assert c.tick(store) == []


def test_acknowledgement_is_idempotent_and_retains_next_batch(store, launched, monkeypatch):
    goal = add_task(store, "a", "succeeded")
    release(store, goal)
    event_id = c.tick(store)[0]
    c.acknowledge(store, goal["id"], event_id)
    add_task(store, "b")
    c.acknowledge(store, goal["id"], event_id)
    assert c.current(store)["targets"] == [{"kind": "tasks", "id": "b"}]
    monkeypatch.setenv("CODEX_THREAD_ID", "00000000-0000-4000-8000-000000000002")
    with pytest.raises(ValueError):
        c.acknowledge(store, goal["id"], event_id)


def test_restart_never_blindly_resends_ambiguous_event(store, launched, monkeypatch):
    goal = add_task(store, "a", "succeeded")
    release(store, goal)
    event_id = c.tick(store)[0]
    c.change(store, "wakeups", event_id, launched_at=time.time() - 90, worker_pid=999999, enqueue_attempted=True)
    monkeypatch.setattr("runtime.processes.process_alive", lambda _: False)
    assert c.tick(StateStore()) == []
    assert store.load("wakeups", event_id)["status"] == "delivery_unknown"
    assert len(launched) == 1


class FakeConnection:
    native = True

    def __init__(self, store, event_id, *, start_failure=False, acknowledge=True):
        self.store = store
        self.event_id = event_id
        self.start_failure = start_failure
        self.acknowledge = acknowledge
        self.queue = []
        self.calls = []
        self.notifications = []
        self.closed = False

    def queued(self, _):
        return self.queue.copy()

    def call(self, method, params):
        self.calls.append(method)
        if method == "thread/resume":
            return {"thread": {"status": {"type": "idle"}}}
        if method == "thread/queue/add":
            item = {"id": "queue-one", "clientUserMessageId": params["clientUserMessageId"]}
            self.queue.append(item)
            return {"queuedSubmission": item}
        if method == "thread/queue/start":
            if self.start_failure:
                raise ConnectionError("test disconnect")
            self.queue.clear()
            event = self.store.load("wakeups", self.event_id)
            if self.acknowledge:
                c.acknowledge(self.store, event["goal_id"], self.event_id)
                c.finish(self.store, event["goal_id"], "Results verified")
            self.notifications.append({"method": "turn/completed", "params": {"turn": {"id": "turn-one", "status": "completed"}}})
            return {"turn": {"id": "turn-one"}}
        raise AssertionError(method)

    def close(self):
        self.closed = True

    def start_queued(self, thread_id, queued_id):
        return self.call("thread/queue/start", {"threadId": thread_id, "queuedSubmissionId": queued_id})["turn"]["id"]


def make_event(store):
    goal = add_task(store, "a", "succeeded")
    release(store, goal)
    return goal, c.tick(store)[0]


def test_single_native_resume_ack_and_goal_completion(store, launched, monkeypatch):
    goal, event_id = make_event(store)
    connection = FakeConnection(store, event_id)
    monkeypatch.setattr(worker, "connect", lambda: connection)
    worker.deliver(store, event_id)
    worker.deliver(store, event_id)
    assert connection.calls.count("thread/queue/add") == 1
    assert connection.calls.count("thread/queue/start") == 1
    assert connection.closed
    assert store.load("wakeups", event_id)["turn_id"] == "turn-one"
    assert store.load("wakeups", event_id)["status"] == "finished"
    assert store.load("continuations", goal["id"])["status"] == "completed"


def test_retry_starts_same_queued_message_without_duplicate(store, launched, monkeypatch):
    _, event_id = make_event(store)
    connection = FakeConnection(store, event_id, start_failure=True)
    monkeypatch.setattr(worker, "connect", lambda: connection)
    worker.deliver(store, event_id)
    assert store.load("wakeups", event_id)["status"] == "queued"
    connection.start_failure = False
    worker.deliver(store, event_id)
    assert connection.calls.count("thread/queue/add") == 1
    assert store.load("wakeups", event_id)["status"] == "finished"


def test_consumed_queue_after_disconnect_is_not_recreated(store, launched, monkeypatch):
    _, event_id = make_event(store)
    connection = FakeConnection(store, event_id, start_failure=True)
    monkeypatch.setattr(worker, "connect", lambda: connection)
    worker.deliver(store, event_id)
    connection.queue.clear()
    worker.deliver(store, event_id)
    assert connection.calls.count("thread/queue/add") == 1
    assert store.load("wakeups", event_id)["status"] == "delivery_unknown"


def test_turn_end_without_ack_is_not_scientific_completion(store, launched, monkeypatch):
    goal, event_id = make_event(store)
    connection = FakeConnection(store, event_id, acknowledge=False)
    monkeypatch.setattr(worker, "connect", lambda: connection)
    worker.deliver(store, event_id)
    assert store.load("continuations", goal["id"])["status"] == "needs_attention"
    assert c.tick(store) == []


def test_connection_failure_backs_off_without_inference(store, launched, monkeypatch):
    _, event_id = make_event(store)
    def unavailable():
        raise ConnectionError("temporary")
    monkeypatch.setattr(worker, "connect", unavailable)
    worker.deliver(store, event_id)
    event = store.load("wakeups", event_id)
    assert event["status"] == "pending"
    assert not event.get("enqueue_attempted")
    assert event["retry_at"] > time.time()
    assert c.tick(store) == []


def test_stop_hook_changes_state_without_blocking_or_model_context(store, monkeypatch):
    goal = add_task(store, "a")
    result = subprocess.run([sys.executable, str(PLUGIN / "hooks/strict_science_policy.py"), "stop"],
                            input=json.dumps({"session_id": THREAD}), text=True, capture_output=True, check=True)
    assert json.loads(result.stdout) == {}
    value = store.load("continuations", goal["id"])
    assert value["status"] == "waiting"
    assert value["idle_since"]


def test_windows_process_check_does_not_kill_process():
    from runtime.processes import process_alive
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(10)"])
    try:
        assert process_alive(child.pid)
        assert child.poll() is None
    finally:
        child.terminate()
        child.wait(timeout=5)
    assert not process_alive(child.pid)


class Registry:
    def get(self, _):
        return SimpleNamespace(function=lambda: None, remote_capable=True, parallel_safe=True, category="system")
    def validate_args(self, *_):
        pass


def remote_engine(store, *, failure_policy="continue_independent", resource_conflict=False):
    save_config({"profiles": {"remote": {"type": "bohrium"}}})
    engine = WorkflowEngine(registry=Registry())
    tasks = [{"id": name, "tool": "test_tool", "args": {}, "parallel_safe": True, "submit_policy": "submit_only"} for name in ("a", "b", "c")]
    if resource_conflict:
        for task in tasks:
            task["write_resources"] = ["shared-result"]
    plan = {"tasks": tasks, "execution": {"mode": "Bohrium", "profile_id": "remote", "max_parallelism": 2, "failure_policy": failure_policy}}
    value = engine.commit(plan)
    engine.decide(value["workflow_id"], "approved")
    submitted = []
    async def submit(_profile_id, _profile, _tool, _args, task_dir):
        submitted.append(task_dir.name)
        return {"remote_task_id": task_dir.name}
    engine.remote.submit = submit
    return engine, value["workflow_id"], submitted


def test_background_workflow_honors_inflight_parallelism_and_restart(store):
    engine, workflow_id, submitted = remote_engine(store)
    result = asyncio.run(engine.run(workflow_id, background=True))
    assert result["status"] == "running"
    assert len(submitted) == 2
    asyncio.run(engine.run(workflow_id, background=True))
    assert len(submitted) == 2
    c.change(store, "tasks", f"{workflow_id}-a", status="succeeded")
    asyncio.run(engine.run(workflow_id, background=True))
    assert submitted == ["a", "b", "c"]


def test_background_workflow_honors_inflight_resources(store):
    engine, workflow_id, submitted = remote_engine(store, resource_conflict=True)
    asyncio.run(engine.run(workflow_id, background=True))
    assert submitted == ["a"]
    asyncio.run(engine.run(workflow_id, background=True))
    assert submitted == ["a"]


def test_fail_fast_survives_runner_resume(store):
    engine, workflow_id, submitted = remote_engine(store, failure_policy="fail_fast")
    asyncio.run(engine.run(workflow_id, background=True))
    c.change(store, "tasks", f"{workflow_id}-a", status="failed")
    asyncio.run(engine.run(workflow_id, background=True))
    assert submitted == ["a", "b"]
    assert store.load("tasks", f"{workflow_id}-c")["status"] == "cancelled"


def test_legacy_lost_dag_is_never_resubmitted(store):
    engine, workflow_id, submitted = remote_engine(store)
    asyncio.run(engine.run(workflow_id, background=True))
    workflow = store.load("workflows", workflow_id)
    for task in workflow["tasks"]:
        task.pop("id")
        task.pop("depends_on")
    store.save("workflows", workflow_id, workflow)
    result = asyncio.run(engine.run(workflow_id, background=True))
    assert result["status"] == "needs_reconciliation"
    assert submitted == ["a", "b"]


def test_queue_auto_consumption_uses_started_notification_not_another_message():
    from runtime.codex_bridge import CodexConnection, RpcError
    connection = object.__new__(CodexConnection)
    connection.notifications = [{"method": "turn/started", "params": {"threadId": THREAD, "turn": {"id": "started-automatically"}}}]
    def already_consumed(method, params):
        assert method == "thread/queue/start"
        raise RpcError("queue item was already consumed")
    connection.call = already_consumed
    assert connection.start_queued(THREAD, "queue-one") == "started-automatically"


def test_queue_start_does_not_ignore_permission_requests():
    from runtime.codex_bridge import CodexConnection, InteractionRequired
    connection = object.__new__(CodexConnection)
    def approval(method, params):
        raise InteractionRequired("approval needed")
    connection.call = approval
    with pytest.raises(InteractionRequired):
        connection.start_queued(THREAD, "queue-one")
