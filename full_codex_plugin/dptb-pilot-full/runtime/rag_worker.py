"""Crash-isolated Chroma operations; the parent publishes only validated builds."""
from __future__ import annotations

import contextlib
import json
import os
import sys

from .bootstrap import initialize


def execute(payload: dict) -> dict:
    initialize()
    from dptb_pilot.tools.modules.knowledge.storage import persistent_client

    impl = payload['api_impl']
    os.environ['DPTB_PILOT_CHROMA_API_IMPL'] = impl
    operation = payload['operation']
    if operation in ('probe_create', 'probe_reopen'):
        client = persistent_client(payload['index_path'], impl)
        try:
            col = client.get_or_create_collection('dptb_probe', embedding_function=None,
                metadata={'hnsw:batch_size': 151, 'hnsw:sync_threshold': 151, 'hnsw:num_threads': 1}
                if impl == 'chromadb.api.segment.SegmentAPI' else None)
            vectors = [[1.0 if j == i else 0.0 for j in range(384)] for i in range(150)]
            if operation == 'probe_create':
                col.add(ids=[str(i) for i in range(150)], embeddings=vectors)
            data = col.query(query_embeddings=[vectors[0]], n_results=1)
            if data['ids'] != [['0']] or col.count() != 150:
                raise RuntimeError(f'Chroma {operation} verification failed')
        finally:
            client._system.stop()
        return {'ready': True, 'api_impl': impl, 'dimension': 384, 'chunk_count': 150}
    from .rag_assets import configure_local_model
    from .config import workspace_root, load_config

    model_path = configure_local_model(workspace_root(), load_config())
    os.environ['DPTB_PILOT_CHROMA_DB_PATH'] = payload['index_path']
    if operation == 'build':
        from scripts.build_kb import build_knowledge_base
        return build_knowledge_base(model_path=str(model_path), index_path=payload['index_path'], api_impl=impl)
    if operation != 'search':
        raise ValueError(f'Unknown RAG operation: {operation}')
    from dptb_pilot.tools.modules.knowledge import rag_tool

    client, col, model = rag_tool.get_resources()
    if col is None or model is None:
        raise RuntimeError('Knowledge base or embedding model failed to load; see diagnostic log')
    try:
        count = col.count()
        if not count:
            raise RuntimeError('Knowledge base contains no chunks')
        if impl == 'chromadb.api.segment.SegmentAPI' and int((col.metadata or {}).get('hnsw:batch_size', 100)) <= count:
            raise RuntimeError('Collection is not a validated buffered index; rebuild into a new directory before querying')
        embedding = model.encode([payload['query']]).tolist()
        data = col.query(query_embeddings=embedding, n_results=min(count, max(1, min(50, int(payload.get('n_results', 5))))))
        results = []
        for i, document in enumerate(data['documents'][0]):
            results.append({'text': document, 'metadata': data['metadatas'][0][i] or {}, 'distance': data['distances'][0][i]})
        return {'query': payload['query'], 'results': results, 'chunk_count': count, 'api_impl': impl,
                'retrieval_mode': 'chroma_buffered_exact' if impl == 'chromadb.api.segment.SegmentAPI' else 'hnsw'}
    finally:
        client._system.stop()


if __name__ == '__main__':
    try:
        payload = json.load(sys.stdin)
        with contextlib.redirect_stdout(sys.stderr):
            data = execute(payload)
        print(json.dumps({'ok': True, 'data': data}, ensure_ascii=False))
    except Exception as exc:
        import traceback
        traceback.print_exc(file=sys.stderr)
        print(json.dumps({'ok': False, 'error': f'{type(exc).__name__}: {exc}'}, ensure_ascii=False))
        raise SystemExit(1)
