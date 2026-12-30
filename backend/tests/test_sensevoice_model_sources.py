"""Exercise the standalone worker without installing its optional ML stack."""
import json
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from requests.exceptions import ConnectionError, HTTPError, ProxyError, SSLError, Timeout

from backend.services import sensevoice_worker as worker


@pytest.fixture
def prepare(tmp_path, monkeypatch):
    result = tmp_path / 'prepared.json'
    monkeypatch.setattr(sys, 'argv', ['worker', 'prepare', '--root', str(tmp_path), '--result', str(result)])
    monkeypatch.setattr(sys, 'path', sys.path.copy())
    monkeypatch.setattr(worker.os, 'environ', {})
    for name in ('torch', 'funasr'):
        module = SimpleNamespace(__file__=str(tmp_path / 'runtime' / name), set_num_threads=Mock(), AutoModel=Mock())
        monkeypatch.setitem(sys.modules, name, module)
    hf, ms = Mock(side_effect=['hf-asr', 'hf-vad']), Mock(return_value='ms-model')
    monkeypatch.setitem(sys.modules, 'huggingface_hub', SimpleNamespace(snapshot_download=hf))
    monkeypatch.setitem(sys.modules, 'modelscope.hub.snapshot_download', SimpleNamespace(snapshot_download=ms))
    return result, hf, ms


def test_primary_snapshots_never_need_modelscope(prepare):
    result, hf, ms = prepare
    worker.main()
    assert json.loads(result.read_text())['paths'] == {'model': 'hf-asr', 'vad_model': 'hf-vad'}
    assert [c.kwargs['repo_id'] for c in hf.call_args_list] == ['FunAudioLLM/SenseVoiceSmall', 'funasr/fsmn-vad']
    ms.assert_not_called()


@pytest.mark.parametrize('failed, repo', [
    (0, 'iic/SenseVoiceSmall'),
    (1, 'iic/speech_fsmn_vad_zh-cn-16k-common-pytorch'),
])
def test_retry_only_the_unreachable_snapshot(prepare, failed, repo):
    result, hf, ms = prepare
    # Hub wraps connection failures as LocalEntryNotFoundError (an HTTPError) on a cache miss.
    miss = HTTPError('no cached snapshot')
    miss.__cause__ = ConnectionError('unreachable')
    hf.side_effect = [miss, 'hf-vad'] if failed == 0 else ['hf-asr', Timeout()]
    worker.main()
    assert ms.call_count == 1
    assert ms.call_args.kwargs['model_id'] == repo
    assert ms.call_args.kwargs['cache_dir'] == str(result.parent / 'models' / 'modelscope')
    assert ms.call_args.kwargs['allow_patterns'] == hf.call_args_list[failed].kwargs['allow_patterns']
    paths = json.loads(result.read_text())['paths']
    assert paths['model'] == ('ms-model' if failed == 0 else 'hf-asr')
    assert paths['vad_model'] == ('ms-model' if failed == 1 else 'hf-vad')


@pytest.mark.parametrize('error, env', [
    (PermissionError('disk'), {}),
    (HTTPError('denied'), {}),
    (SSLError('TLS'), {}),
    (ProxyError('proxy'), {}),
    (ConnectionError(), {'HF_ENDPOINT': 'https://internal.example'}),
    (Timeout(), {'HF_HUB_OFFLINE': '1'}),
    (Timeout(), {'TRANSFORMERS_OFFLINE': 'on'}),
    (Timeout(), {'MODELSCOPE_OFFLINE': 'true'}),
])
def test_do_not_switch_sources(prepare, error, env):
    result, hf, ms = prepare
    worker.os.environ.update(env)
    hf.side_effect = error
    with pytest.raises(type(error)):
        worker.main()
    ms.assert_not_called()
    assert not result.exists()


def test_no_ready_result_when_both_sources_fail(prepare):
    result, hf, ms = prepare
    hf.side_effect = ConnectionError()
    ms.side_effect = Timeout('unreachable too')
    with pytest.raises(Timeout, match='unreachable too'):
        worker.main()
    assert hf.call_count == ms.call_count == 1
    assert not result.exists()
