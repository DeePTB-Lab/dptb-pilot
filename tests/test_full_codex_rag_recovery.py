from __future__ import annotations

import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

PLUGIN = Path(__file__).parents[1] / 'full_codex_plugin' / 'dptb-pilot-full'
sys.path.insert(0, str(PLUGIN))
from runtime import rag


@pytest.fixture
def configured(tmp_path, monkeypatch):
    monkeypatch.setenv('DPTB_PILOT_WORKSPACE', str(tmp_path))
    monkeypatch.setenv('DPTB_PILOT_CONFIG', str(tmp_path / '.dptb-pilot' / 'config.local.json'))
    monkeypatch.setattr(rag, 'initialize', lambda: None)
    monkeypatch.setattr(rag, 'configure_local_model', lambda *args: tmp_path / 'model')
    monkeypatch.setattr(rag, 'model_complete', lambda path: True)
    old = tmp_path / 'old-index'
    old.mkdir()
    (old / 'chroma.sqlite3').write_bytes(b'preserve this database')
    config = {'profiles': {'bohrium': {'project_id': '123'}}, 'rag': {'index_path': str(old)}}
    config_path = tmp_path / '.dptb-pilot' / 'config.local.json'
    config_path.parent.mkdir()
    config_path.write_text(json.dumps(config), encoding='utf-8')
    return tmp_path, old, config_path


@pytest.mark.parametrize('failure', ['probe', 'build', 'incomplete', 'query'])
def test_failed_rebuild_keeps_active_index_and_configuration(configured, monkeypatch, failure):
    workspace, old, config_path = configured
    before = config_path.read_bytes()
    def worker(payload, **kwargs):
        operation = payload['operation']
        if failure == 'probe' and operation.startswith('probe') or operation == failure:
            raise RuntimeError('native worker failed')
        if operation.startswith('probe'):
            return {'ready': True}
        if operation == 'build':
            assert Path(payload['index_path']) != old
            return {'chunk_count': 1 if failure == 'incomplete' else 200, 'expected_count': 200}
        return {'results': [] if failure == 'query' else [{'text': 'evidence'}], 'chunk_count': 200}
    monkeypatch.setattr(rag, '_worker', worker)
    with pytest.raises(RuntimeError):
        rag.rebuild()
    assert config_path.read_bytes() == before
    assert (old / 'chroma.sqlite3').read_bytes() == b'preserve this database'


def test_successful_rebuild_publishes_only_after_cross_process_query(configured, monkeypatch):
    workspace, old, config_path = configured
    def worker(payload, **kwargs):
        assert json.loads(config_path.read_text())['rag']['index_path'] == str(old)
        if payload['operation'].startswith('probe'):
            return {'ready': True}
        if payload['operation'] == 'build':
            return {'chunk_count': 200, 'expected_count': 200}
        return {'results': [{'text': 'real evidence', 'metadata': {'source': 'docs.md'}}], 'chunk_count': 200}
    monkeypatch.setattr(rag, '_worker', worker)
    value = rag.rebuild()
    stored = json.loads(config_path.read_text())
    assert stored['rag']['index_path'] == value['index_path']
    assert stored['rag']['previous_index_path'] == str(old)
    assert stored['profiles']['bohrium']['project_id'] == '123'
    assert json.loads((Path(value['index_path']) / 'index-manifest.json').read_text())['complete']


@pytest.mark.parametrize('exit_code', [-1073741819, 3221225477])
def test_native_access_violation_is_a_structured_search_error(configured, monkeypatch, exit_code):
    monkeypatch.setattr(rag.subprocess, 'run', lambda *args, **kwargs: SimpleNamespace(returncode=exit_code, stdout=''))
    value = rag.search('band inputs')
    assert value['results'] == []
    assert 'Windows access violation' in value['error']
    assert '0xC0000005' in value['error']
    assert 'diagnostic log' in value['error']


def test_partial_collection_not_reported_as_ready(configured, monkeypatch):
    _, old, _ = configured
    (old / 'index-manifest.json').write_text(json.dumps({'complete': True, 'chunk_count': 200}))
    monkeypatch.setattr(rag, '_worker', lambda *args, **kwargs: {'chunk_count': 100, 'results': [{'text': 'partial'}]})
    value = rag.search('query')
    assert value['results'] == []
    assert 'validation failed' in value['error']
