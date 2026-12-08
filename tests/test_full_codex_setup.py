from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest

REPO = Path(__file__).parents[1]
PLUGIN = REPO / 'full_codex_plugin' / 'dptb-pilot-full'
sys.path.insert(0, str(PLUGIN))
from runtime import rag_assets

spec = importlib.util.spec_from_file_location('full_setup', PLUGIN / 'scripts' / 'setup.py')
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)


@pytest.mark.skipif(os.name != 'nt', reason='Windows setup UI')
@pytest.mark.parametrize('answer', ['\ny\n', 'new workspace 中文\ny\n', 'first\nn\nsecond\ny\n'])
def test_workspace_default_edit_and_confirmation(tmp_path, answer):
    shell = shutil.which('powershell.exe')
    if not shell:
        pytest.skip('Windows PowerShell not available')
    command = """
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
[Console]::InputEncoding = New-Object System.Text.UTF8Encoding($false)
. $env:DPTB_TEST_SCRIPT
$result = Select-DptbWorkspace -CurrentDirectory $env:DPTB_TEST_CWD
Write-Output ('RESULT:' + $result)
"""
    result = subprocess.run([shell, '-NoProfile', '-Command', command], input=answer,
                            env={**os.environ, 'DPTB_TEST_SCRIPT': str(PLUGIN / 'scripts' / 'environment.ps1'), 'DPTB_TEST_CWD': str(tmp_path)},
                            text=True, encoding='utf-8', capture_output=True, timeout=20)
    assert result.returncode == 0, result.stderr
    expected = tmp_path if answer.startswith('\n') else tmp_path / ('second' if 'first' in answer else 'new workspace 中文')
    assert f'RESULT:{expected}' in result.stdout
    if expected != tmp_path:
        assert not expected.exists()  # Selection alone does not create anything.


def fake_model_server(monkeypatch, *, corrupt=False):
    content = {name: (b'weights' if name.endswith('safetensors') else b'{}') for name in rag_assets.REQUIRED_FILES}
    records = [{'Path': name, 'Type': 'blob', 'Size': len(data), 'Sha256': hashlib.sha256(data).hexdigest()} for name, data in content.items()]
    urls = []

    def open_url(url):
        urls.append(url)
        assert urlparse(url).hostname == 'modelscope.cn'
        assert parse_qs(urlparse(url).query)['Revision'] == [rag_assets.MODEL_REVISION]
        if '/repo/files?' in url:
            return io.BytesIO(json.dumps({'Code': 200, 'Data': {'Files': records}}).encode())
        name = parse_qs(urlparse(url).query)['FilePath'][0]
        return io.BytesIO(b'incomplete' if corrupt else content[name])

    monkeypatch.setattr(rag_assets, 'open_mirror', open_url)
    return urls


def test_model_download_is_pinned_verified_and_reuses_completed_files(tmp_path, monkeypatch):
    urls = fake_model_server(monkeypatch)
    rag_assets.download_model(tmp_path)
    assert rag_assets.model_complete(tmp_path)
    assert len(urls) == 1 + len(rag_assets.REQUIRED_FILES)
    manifest = json.loads((tmp_path / 'download-source.json').read_text())
    assert manifest['source'] == 'https://modelscope.cn'
    urls.clear()
    rag_assets.download_model(tmp_path)
    assert len(urls) == 1  # Verify cache against metadata, no repeated weight download.
    (tmp_path / 'config.json').write_bytes(b'xx')
    urls.clear()
    rag_assets.download_model(tmp_path)
    assert len(urls) == 2
    assert (tmp_path / 'config.json').read_bytes() == b'{}'


def test_incomplete_model_never_published(tmp_path, monkeypatch):
    fake_model_server(monkeypatch, corrupt=True)
    with pytest.raises(RuntimeError, match='校验失败'):
        rag_assets.download_model(tmp_path)
    assert not rag_assets.model_complete(tmp_path)
    assert not list(tmp_path.rglob('*.part'))
    assert not (tmp_path / 'config.json').exists()
    assert not (tmp_path / 'download-source.json').exists()


@pytest.mark.parametrize('url', ['https://huggingface.co/model', 'https://cdn-lfs.huggingface.co/file', 'https://hf.co/file', 'https://cas-bridge.xethub.hf.co/file', 'http://modelscope.cn', 'https://user:pass@modelscope.cn'])
def test_official_hf_and_unsafe_sources_are_rejected(url):
    with pytest.raises(ValueError):
        rag_assets.allowed_url(url)
    with pytest.raises(ValueError):
        rag_assets.MirrorRedirectHandler().redirect_request(None, None, 302, None, {}, url)


def test_config_preserves_profiles_and_saves_workspace_model_path(tmp_path, monkeypatch):
    monkeypatch.delenv('DPTB_PILOT_EMBEDDING_MODEL_PATH', raising=False)
    path = tmp_path / '.dptb-pilot' / 'config.local.json'
    path.parent.mkdir()
    original = {'profiles': {'remote': {'type': 'bohrium', 'project_id': '123'}}, 'active_profile': 'remote', 'rag': {'knowledge_repo_url': 'https://example.org/mirror/DeePTB.git'}}
    path.write_text(json.dumps(original), encoding='utf-8')
    setup.save_workspace(REPO, tmp_path)
    value = json.loads(path.read_text(encoding='utf-8'))
    assert value['active_profile'] == 'remote'
    assert value['profiles']['remote'] == original['profiles']['remote']
    assert value['rag']['knowledge_repo_url'] == original['rag']['knowledge_repo_url']
    assert value['rag']['model_endpoint'] == 'https://modelscope.cn'
    assert Path(value['rag']['embedding_model_path']).is_relative_to(tmp_path)
    assert list(path.parent.glob('config.local.json.bak-*'))


def test_prepare_rag_uses_configured_document_mirror(tmp_path, monkeypatch):
    workspace = tmp_path / 'workspace'
    workspace.mkdir()
    config = workspace / '.dptb-pilot' / 'config.local.json'
    config.parent.mkdir()
    config.write_text(json.dumps({'rag': {'knowledge_repo_url': 'https://example.org/DeePTB.git'}}))
    commands = []
    monkeypatch.setattr(setup.shutil, 'which', lambda name: 'git')
    monkeypatch.setattr(setup.subprocess, 'run', lambda command, **kwargs: commands.append(command) or SimpleNamespace(returncode=0))
    setup.prepare_rag(tmp_path / 'repo', {'DPTB_PILOT_WORKSPACE': str(workspace)})
    assert commands[0][1:4] == ['clone', '--', 'https://example.org/DeePTB.git']
    assert commands[-1][-2:] == ['rag', 'rebuild']


def test_rebuild_passes_only_local_model_to_builder(tmp_path, monkeypatch):
    from runtime import rag

    model = tmp_path / '.dptb-pilot' / 'models' / 'all-MiniLM-L6-v2'
    for name in rag_assets.REQUIRED_FILES:
        path = model / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'{}')
    monkeypatch.setenv('DPTB_PILOT_WORKSPACE', str(tmp_path))
    monkeypatch.delenv('DPTB_PILOT_EMBEDDING_MODEL_PATH', raising=False)
    monkeypatch.setattr(rag, 'initialize', lambda: REPO)
    monkeypatch.setattr(rag, 'load_config', lambda: {})
    monkeypatch.setenv('HF_HUB_OFFLINE', '0')
    monkeypatch.setenv('TRANSFORMERS_OFFLINE', '0')
    monkeypatch.setenv('DPTB_PILOT_EMBEDDING_MODEL_PATH', str(model))
    monkeypatch.setenv('DPTB_PILOT_CONFIG', str(tmp_path / '.dptb-pilot' / 'config.local.json'))
    calls = []
    def worker(payload, **kwargs):
        calls.append(payload)
        if payload['operation'].startswith('probe'):
            return {'ready': True}
        if payload['operation'] == 'build':
            return {'chunk_count': 2, 'expected_count': 2}
        return {'chunk_count': 2, 'results': [{'text': 'source evidence'}]}
    monkeypatch.setattr(rag, '_worker', worker)
    monkeypatch.setattr(rag, 'download_model', lambda *args: pytest.fail('Existing local model should not download'))
    result = rag.rebuild()
    assert result['query_verified']
    assert [call['operation'] for call in calls] == ['probe_create', 'probe_reopen', 'build', 'search']
    manifest = json.loads((Path(result['index_path']) / 'index-manifest.json').read_text())
    assert manifest['model_path'] == str(model)
    assert os.environ['HF_HUB_OFFLINE'] == '1'
