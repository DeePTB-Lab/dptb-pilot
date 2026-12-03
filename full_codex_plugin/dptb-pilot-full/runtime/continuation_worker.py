"""One completion event, one resumed Codex turn. No inference while jobs run."""
from __future__ import annotations

import os
import queue
import sys
import time

from .codex_bridge import InteractionRequired, RpcError, connect
from .continuation import change, prompt
from .state import StateStore, file_lock, utc_now


def deliver(store: StateStore, event_id: str) -> None:
    event = store.load("wakeups", event_id)
    if not event:
        raise KeyError(event_id)
    connection = None
    with file_lock(store.root / "runner" / f"codex-{event['thread_id']}.delivery"):
        event = store.load("wakeups", event_id)
        if event.get("acknowledged_at") or event["status"] in {"finished", "delivery_unknown", "needs_attention"}:
            return
        event = change(store, "wakeups", event_id, status="delivering", worker_pid=os.getpid(), attempts=event.get("attempts", 0) + 1)
        try:
            connection = connect()
            goal = store.load("continuations", event["goal_id"]) or {}
            if goal.get("status") != "waiting" or not goal.get("idle_since"):
                change(store, "wakeups", event_id, status="pending", retry_at=time.time() + 30)
                return
            queued = connection.queued(event["thread_id"])
            own = next((item for item in queued if item.get("clientUserMessageId") == event["client_message_id"]), None)
            if any(item != own for item in queued):
                change(store, "wakeups", event_id, status="queued" if own else "pending", retry_at=time.time() + 30,
                       error="Other messages are queued for this thread; user messages take priority")
                return
            if not own and event.get("enqueue_attempted"):
                # Missing queue item can mean it was already consumed before a crash.
                # Never create a replacement message on ambiguous delivery.
                change(store, "wakeups", event_id, status="delivery_unknown", error="Queued event is absent; acknowledge it from the originating chat, do not resend")
                return
            resumed = connection.call("thread/resume", {"threadId": event["thread_id"], "excludeTurns": True})
            live_status = resumed.get("thread", {}).get("status", {})
            live_status = live_status.get("type") if isinstance(live_status, dict) else live_status
            if live_status == "active" and not own:
                change(store, "wakeups", event_id, status="queued" if own else "pending", retry_at=time.time() + 30)
                return
            if not own:
                event = change(store, "wakeups", event_id, enqueue_attempted=True)
                response = connection.call("thread/queue/add", {"threadId": event["thread_id"], "clientUserMessageId": event["client_message_id"],
                                                                "input": [{"type": "text", "text": prompt(event)}]})
                own = response["queuedSubmission"]
            event = change(store, "wakeups", event_id, status="queued", queued_submission_id=own["id"],
                           transport="native_stdio" if connection.native else "daemon_proxy", error=None)
            # The returned turn ID is evidence of an actual start; exit code 0 isn't.
            turn_id = connection.start_queued(event["thread_id"], own["id"])
            change(store, "wakeups", event_id, status="started", turn_id=turn_id, started_at=utc_now())
            store.append_event({"type": "codex_continuation_started", "goal_id": event["goal_id"], "event_id": event_id, "turn_id": turn_id})
            while True:
                if connection.notifications:
                    notification = connection.notifications.pop(0)
                else:
                    # Blocking native event stream. No polling tools, prompts or model calls.
                    try:
                        notification = connection.receive(timeout=30)
                    except queue.Empty:
                        continue
                params = notification.get("params", {})
                if notification.get("method") == "turn/completed" and params.get("turn", {}).get("id") == turn_id:
                    status = params["turn"].get("status")
                    change(store, "wakeups", event_id, status="finished" if status == "completed" else "needs_attention",
                           finished_at=utc_now(), turn_status=status)
                    goal = store.load("continuations", event["goal_id"]) or {}
                    # No automatic loop if Codex failed to handle the goal or its protocol.
                    acknowledged = (store.load("wakeups", event_id) or {}).get("acknowledged_at")
                    if (not acknowledged and goal.get("status") not in {"paused", "cancelled"}) or goal.get("status") not in {"waiting", "completed", "paused", "cancelled"}:
                        change(store, "continuations", event["goal_id"], status="needs_attention",
                               error="Codex turn ended without completing the goal or handing off further work")
                    return
        except Exception as exc:
            latest = store.load("wakeups", event_id) or event
            if latest.get("turn_id") or isinstance(exc, InteractionRequired):
                status = "needs_attention"
            elif latest.get("enqueue_attempted"):
                status = "queued" if latest.get("queued_submission_id") else "delivery_unknown"
            else:
                status = "pending"
            # Retry only connections / a known queue item, never ambiguous messages.
            delay = min(900, 30 * 2 ** min(int(latest.get("attempts", 1)), 5))
            change(store, "wakeups", event_id, status=status, retry_at=time.time() + delay,
                   error=str(exc) if isinstance(exc, RpcError) else f"Continuation requires recovery: {type(exc).__name__}")
            if status == "needs_attention":
                change(store, "continuations", event["goal_id"], status="needs_attention", error="Resumed turn needs attention in Codex")
        finally:
            if connection:
                connection.close()


def main() -> int:
    from .bootstrap import initialize

    initialize()
    deliver(StateStore(session_id=sys.argv[1]), sys.argv[2])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
