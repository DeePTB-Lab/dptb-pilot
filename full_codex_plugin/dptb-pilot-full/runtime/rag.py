from __future__ import annotations

import json
import os
import subprocess
import sys
import uuid
import tempfile
from pathlib import Path
from typing import Any

from .config import workspace_root, load_config, python_executable, config_path
from .bootstrap import initialize, repository_root
from .rag_assets import configure_local_model, download_model, model_complete, settings
from .state import atomic_write_json, file_lock, utc_now
from .processes import background_process_options


def api_impl(config: dict[str, Any] | None = None) -> str:
    rag = (config or load_config()).get("rag") or {}
    return str(rag.get("chroma_api_impl") or (
        "chromadb.api.segment.SegmentAPI" if os.name == "nt" else "chromadb.api.rust.RustBindingsAPI"
    ))


def index_path(config: dict[str, Any] | None = None) -> Path:
    rag = (config or load_config()).get("rag") or {}
    value = rag.get("index_path")
    if value:
        path = Path(value).expanduser()
        return (path if path.is_absolute() else workspace_root() / path).resolve()
    # Never open/migrate the legacy index during setup or a failed rebuild.
    return workspace_root() / ".dptb-pilot" / "knowledge" / "not-initialized"


def _worker(payload: dict[str, Any], timeout: float = 180) -> dict[str, Any]:
    root = repository_root()
    plugin = Path(__file__).resolve().parents[1]
    log_dir = workspace_root() / ".dptb-pilot" / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log = log_dir / f"rag-{payload['operation']}-{uuid.uuid4().hex}.log"
    env = {**os.environ, "DPTB_PILOT_REPO_ROOT": str(root),
           "DPTB_PILOT_WORKSPACE": str(workspace_root()), "DPTB_PILOT_CONFIG": str(config_path()),
           "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8",
           "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
           "PYTHONUNBUFFERED": "1",
           "PYTHONPATH": os.pathsep.join([str(plugin), str(root), os.environ.get("PYTHONPATH", "")])}
    with log.open("w", encoding="utf-8") as diagnostics:
        try:
            process = subprocess.run(
                [python_executable(), "-X", "faulthandler", "-m", "runtime.rag_worker"],
                input=json.dumps(payload, ensure_ascii=False), encoding="utf-8", errors="replace",
                cwd=root, env=env, stdout=subprocess.PIPE, stderr=diagnostics, timeout=timeout,
                **background_process_options(),
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"RAG {payload['operation']} timed out; diagnostic log: {log}") from exc
    if process.returncode:
        code = process.returncode & 0xFFFFFFFF
        kind = "Windows access violation" if code == 0xC0000005 else "worker failed"
        try:
            detail = json.loads(process.stdout).get('error', '')
        except (json.JSONDecodeError, AttributeError):
            detail = ''
        raise RuntimeError(f"RAG {payload['operation']} {kind} (exit={process.returncode}, 0x{code:08X}) {detail}; diagnostic log: {log}")
    try:
        result = json.loads(process.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"RAG worker returned invalid JSON; diagnostic log: {log}") from exc
    if not result.get("ok"):
        raise RuntimeError(f"{result.get('error')}; diagnostic log: {log}")
    return result["data"]


def doctor() -> dict[str, Any]:
    try:
        with tempfile.TemporaryDirectory(prefix='dptb-chroma-probe-') as path:
            payload = {"api_impl": api_impl(), "index_path": path}
            _worker({**payload, "operation": "probe_create"}, timeout=90)
            result = _worker({**payload, "operation": "probe_reopen"}, timeout=90)
            return {**result, 'checks': ['add_150x384', 'query', 'separate_process_reopen_query']}
    except Exception as exc:
        return {"ready": False, "api_impl": api_impl(), "error": str(exc)}


def search(query: str, n_results: int = 5) -> dict[str, Any]:
    config = load_config()
    model = configure_local_model(workspace_root(), config)
    path = index_path(config)
    if not model_complete(model):
        return {"query": query, "results": [], "error": "Local embedding model is missing; run setup.bat"}
    if not (path / "chroma.sqlite3").is_file():
        return {"query": query, "results": [], "error": "No validated workspace index. Run dptb rag rebuild; the legacy index will be preserved."}
    try:
        result = _worker({"operation": "search", "api_impl": api_impl(config), "index_path": str(path),
                          "query": query, "n_results": n_results})
        manifest_path = path / "index-manifest.json"
        if manifest_path.exists():
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            if not manifest.get("complete") or result["chunk_count"] != manifest.get("chunk_count"):
                raise RuntimeError("Index completion/count validation failed; rebuild into a new index")
        result["index_path"] = str(path)
        return result
    except Exception as exc:
        return {"query": query, "results": [], "error": f"{type(exc).__name__}: {exc}"}


def sources() -> dict[str, Any]:
    root = repository_root() / "dptb_pilot" / "tools" / "data" / "deeptb_knowledge"
    files = [str(path.relative_to(root)) for path in root.rglob("*") if path.is_file()] if root.exists() else []
    return {"root": str(root), "sources": files}


def rebuild() -> dict[str, Any]:
    initialize()
    config = load_config()
    probe = doctor()
    if not probe["ready"]:
        raise RuntimeError(f"Chroma environment probe failed before indexing: {probe.get('error')}")
    asset_config = settings(workspace_root(), config)
    model_path = configure_local_model(workspace_root(), config)
    if not model_complete(model_path):
        download_model(model_path, asset_config["model_endpoint"])
    target = workspace_root() / ".dptb-pilot" / "knowledge" / ("index-" + uuid.uuid4().hex)
    target.mkdir(parents=True)
    payload = {"api_impl": api_impl(config), "index_path": str(target)}
    # Each generation gets a new directory. A failed native process cannot corrupt
    # the active collection; the unselected generation is retained for diagnostics.
    built = _worker({**payload, "operation": "build"}, timeout=float(config.get("rag", {}).get("build_timeout_seconds", 7200)))
    if not built.get("chunk_count") or built["chunk_count"] != built.get("expected_count"):
        raise RuntimeError(f"Incomplete index build; original index retained. New directory: {target}")
    verified = _worker({**payload, "operation": "search", "query": "DeePTB band structure inputs", "n_results": 3})
    if not verified.get("results") or verified.get("chunk_count") != built["chunk_count"]:
        raise RuntimeError(f"New index failed query validation; original index retained: {target}")
    manifest = {**built, "complete": True, "api_impl": payload["api_impl"], "model_path": str(model_path), "created_at": utc_now()}
    atomic_write_json(target / "index-manifest.json", manifest)
    with file_lock(config_path()):
        latest = json.loads(config_path().read_text(encoding="utf-8-sig")) if config_path().exists() else {}
        rag = latest.setdefault("rag", {})
        previous = rag.get("index_path")
        if previous:
            rag["previous_index_path"] = previous
        rag.update({"index_path": str(target), "chroma_api_impl": payload["api_impl"]})
        atomic_write_json(config_path(), latest)
    return {"rebuilt": True, "index_path": str(target), "previous_index_path": previous,
            "chunk_count": built["chunk_count"], "query_verified": True}

