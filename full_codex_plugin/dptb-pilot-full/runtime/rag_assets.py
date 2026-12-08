"""Fetch the RAG embedding model from ModelScope; inference is always local."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlparse
from urllib.request import HTTPRedirectHandler, build_opener

MODEL_ID = "AI-ModelScope/all-MiniLM-L6-v2"
MODEL_REVISION = "ec79a486dac00511c26bf3a04531c2c5147e723a"
MODEL_ENDPOINT = "https://modelscope.cn"
REQUIRED_FILES = (
    "config.json", "config_sentence_transformers.json", "modules.json",
    "sentence_bert_config.json", "special_tokens_map.json", "tokenizer.json",
    "tokenizer_config.json", "vocab.txt", "1_Pooling/config.json", "model.safetensors",
)


def allowed_url(url: str) -> str:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not host or parsed.username or parsed.password:
        raise ValueError("下载源必须是无内嵌凭据的 HTTPS 地址。")
    if any(host == domain or host.endswith('.' + domain) for domain in ("huggingface.co", "hf.co", "hf.space", "xethub.hf.co")):
        raise ValueError("此安装流程不使用 Hugging Face 官方下载源，请改用 ModelScope 或其他镜像。")
    return url


class MirrorRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        allowed_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def open_mirror(url: str):
    return build_opener(MirrorRedirectHandler()).open(allowed_url(url), timeout=60)


def settings(workspace: Path, config: dict[str, Any]) -> dict[str, str]:
    rag = config.get("rag") or {}
    model_path = Path(os.getenv("DPTB_PILOT_EMBEDDING_MODEL_PATH") or rag.get("embedding_model_path") or workspace / ".dptb-pilot" / "models" / "all-MiniLM-L6-v2").expanduser()
    if not model_path.is_absolute():
        model_path = workspace / model_path
    return {
        "embedding_model_path": str(model_path.resolve()),
        "model_endpoint": str(rag.get("model_endpoint") or MODEL_ENDPOINT).rstrip('/'),
        "model_id": MODEL_ID,
        "model_revision": MODEL_REVISION,
        "knowledge_repo_url": str(os.getenv("DPTB_PILOT_KNOWLEDGE_REPO_URL") or rag.get("knowledge_repo_url") or "https://github.com/deepmodeling/DeePTB.git"),
    }


def model_complete(path: Path) -> bool:
    return all((path / name).is_file() and (path / name).stat().st_size > 0 for name in REQUIRED_FILES)


def download_model(destination: Path, endpoint: str = MODEL_ENDPOINT) -> Path:
    """Download a pinned file set, verifying ModelScope SHA256 and sizes.

    Completed files survive a failed attempt; partial files never become models.
    No transformer or Hub API is used for downloading, so there is no HF fallback.
    """
    endpoint = allowed_url(endpoint.rstrip('/'))
    listing = f"{endpoint}/api/v1/models/{MODEL_ID}/repo/files?" + urlencode({"Revision": MODEL_REVISION, "Recursive": "true"})
    with open_mirror(listing) as response:
        result = json.load(response)
    if result.get("Code") != 200:
        raise RuntimeError("ModelScope 文件列表不可用，请重试或配置可用的 ModelScope 镜像。")
    records = {item["Path"]: item for item in result.get("Data", {}).get("Files", []) if item.get("Type") == "blob"}
    for name in REQUIRED_FILES:
        item = records.get(name)
        if not item or len(str(item.get("Sha256", ""))) != 64 or int(item.get("Size", 0)) <= 0:
            raise RuntimeError(f"模型源缺少文件或校验信息：{name}")
    destination.mkdir(parents=True, exist_ok=True)
    from .state import atomic_write_json, file_lock

    with file_lock(destination / "download"):
        for name in REQUIRED_FILES:
            item = records[name]
            path = destination / name
            path.parent.mkdir(parents=True, exist_ok=True)
            digest = str(item["Sha256"]).lower()
            size = int(item["Size"])
            if path.is_file() and path.stat().st_size == size:
                with path.open('rb') as handle:
                    if hashlib.file_digest(handle, 'sha256').hexdigest() == digest:
                        continue
            url = f"{endpoint}/api/v1/models/{MODEL_ID}/repo?" + urlencode({"Revision": MODEL_REVISION, "FilePath": name})
            print(f"ModelScope: {name} ({size / 1024 / 1024:.1f} MiB)", flush=True)
            temporary: Path | None = None
            try:
                with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.' + path.name, suffix='.part', delete=False) as handle:
                    temporary = Path(handle.name)
                    hashed = hashlib.sha256()
                    count = 0
                    with open_mirror(url) as response:
                        while chunk := response.read(1024 * 1024):
                            handle.write(chunk)
                            hashed.update(chunk)
                            count += len(chunk)
                    if count != size or hashed.hexdigest() != digest:
                        raise RuntimeError(f"模型文件校验失败：{name}。可重跑向导重新下载。")
                os.replace(temporary, path)
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
        atomic_write_json(destination / 'download-source.json', {
            'source': endpoint, 'model_id': MODEL_ID, 'revision': MODEL_REVISION,
            'files': {name: records[name]['Sha256'] for name in REQUIRED_FILES},
        })
    return destination


def configure_local_model(workspace: Path, config: dict[str, Any]) -> Path:
    path = Path(settings(workspace, config)["embedding_model_path"])
    os.environ["DPTB_PILOT_EMBEDDING_MODEL_PATH"] = str(path)
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    return path
