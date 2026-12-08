from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

SCIENCE_RE = re.compile(r"materials?|physics|electronic\s+structure|band\s*(?:structure|gap)|DOS|transport|NEGF|molecular\s+dynamics|DFT|abacus|deeptb|tight[- ]binding|hamiltonian|材料|物理|电子结构|能带|态密度|输运|分子动力学|第一性原理|哈密顿|数值计算", re.I)
COMPUTE_RE = re.compile(r"\b(?:python(?:\.exe)?|numpy|scipy|pymatgen|ase|julia|matlab|torch|jax|lmp(?:_mpi)?|abacus|vasp(?:_std)?|pw\.x|dpdispatcher|calculator|simulation|compute)\b", re.I)


def strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [item for child in value.values() for item in strings(child)]
    if isinstance(value, list):
        return [item for child in value for item in strings(child)]
    return []


def state_path(payload: dict[str, Any]) -> Path:
    identifier = re.sub(r"[^A-Za-z0-9_.-]", "_", str(payload.get("session_id") or payload.get("conversation_id") or "unknown"))[:128]
    root = Path(os.getenv("PLUGIN_DATA") or (Path.home() / ".dptb-pilot-full" / "hook-data"))
    return root / "strict-science" / f"{identifier}.json"


def output(value: dict[str, Any]) -> None:
    print(json.dumps(value, ensure_ascii=True))


def continuation_turn(payload: dict[str, Any], *, stopped: bool) -> None:
    # Pure file updates: do not block Stop or inject another model prompt.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from runtime.config import state_root
    from runtime.continuation import hook_turn
    from runtime.state import StateStore

    owner = os.getenv("CODEX_THREAD_ID") or payload.get("thread_id") or payload.get("session_id")
    if not owner:
        return
    sessions = state_root() / "sessions"
    if not sessions.exists():
        return
    for session in sessions.iterdir():
        if session.is_dir() and (session / "continuations").is_dir():
            hook_turn(StateStore(session_id=session.name), str(owner), stopped=stopped)


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except Exception:
        payload = {}
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode in {"user-prompt", "stop"}:
        try:
            continuation_turn(payload, stopped=mode == "stop")
        except Exception as exc:
            print(f"DPTB continuation hook failed: {type(exc).__name__}", file=sys.stderr)
    if mode == "stop":
        output({})
        return 0
    if mode == "user-prompt":
        prompt = "\n".join(strings(payload))
        path = state_path(payload)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"scientific": bool(SCIENCE_RE.search(prompt)), "timestamp": time.time(), "sha256": hashlib.sha256(prompt.encode()).hexdigest()}), encoding="utf-8")
        output({})
        return 0
    if mode == "pre-tool":
        state = state_path(payload)
        if not state.exists():
            output({})
            return 0
        try:
            current = json.loads(state.read_text(encoding="utf-8"))
        except Exception:
            current = {}
        if not current.get("scientific") or time.time() - float(current.get("timestamp") or 0) > 1800:
            output({})
            return 0
        name = str(payload.get("tool_name") or "").lower()
        text = "\n".join(strings(payload.get("tool_input") or {}))
        command_text = name + " " + text
        unquoted_command = command_text.replace('"', "").replace("'", "")
        allowed = bool(
            re.search(r"(?:^|[\s&|])(?:[^\s&|]*[\\/])?dptb(?:\.ps1|\.cmd|\.exe)(?:$|\s)", unquoted_command, re.I)
            or re.search(r"\bpython(?:\.exe)?\s+-m\s+runtime\.cli\b", unquoted_command, re.I)
        )
        if not allowed and COMPUTE_RE.search(name + " " + text):
            output({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": "Scientific calculations must run through the DPTB Pilot Full local runtime. Use the dptb CLI tools."}})
            return 0
        output({})
        return 0
    output({})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

