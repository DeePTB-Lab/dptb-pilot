"""Locate the retained repository when Codex runs a cached plugin copy."""
from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path


def repository_root() -> Path:
    workspace = Path(os.getenv('DPTB_PILOT_WORKSPACE') or os.getenv('CODEX_WORKSPACE_ROOT') or os.getcwd())
    config_path = Path(os.getenv('DPTB_PILOT_CONFIG') or workspace / '.dptb-pilot' / 'config.local.json')
    configured = None
    if config_path.is_file():
        config = json.loads(config_path.read_text(encoding='utf-8-sig'))
        configured = config.get('repository_root')
    candidates = [os.getenv('DPTB_PILOT_REPO_ROOT'), configured, *Path(__file__).resolve().parents]
    for candidate in candidates:
        if candidate:
            path = Path(candidate).expanduser().resolve()
            if (path / 'dptb_pilot' / '__init__.py').is_file():
                return path
    spec = importlib.util.find_spec('dptb_pilot')
    if spec and spec.origin:
        return Path(spec.origin).resolve().parents[1]
    raise RuntimeError('DPTB repository not found. Run setup.bat for this workspace.')


def initialize() -> Path:
    root = repository_root()
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    os.environ['DPTB_PILOT_REPO_ROOT'] = str(root)
    os.environ.setdefault('DPTB_PILOT_LOCAL_MODE', '1')
    from .config import load_config, workspace_root
    from .rag_assets import settings

    os.environ['DPTB_PILOT_EMBEDDING_MODEL_PATH'] = settings(workspace_root(), load_config())['embedding_model_path']
    return root
