"""Shared Chroma client configuration for indexing and retrieval."""
from __future__ import annotations

import os


def persistent_client(path: str, api_impl: str | None = None):
    import chromadb
    from chromadb.config import Settings

    implementation = api_impl or os.getenv('DPTB_PILOT_CHROMA_API_IMPL')
    options = {'anonymized_telemetry': False}
    if implementation:
        options['chroma_api_impl'] = implementation
    return chromadb.PersistentClient(path=path, settings=Settings(**options))
