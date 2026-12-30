"""Standalone worker: launched with -S, importing only the optional runtime.

Do not import backend here. PyTorch/NumPy must never enter the API process.
"""
import argparse
from contextlib import contextmanager, ExitStack
import json
import os
from pathlib import Path
import sys


@contextmanager
def native_library_context(runtime):
    """Make wheel-bundled OpenMP available to audio until this worker exits.

    TorchAudio needs vcomp140 on clean Windows; the installed sklearn wheel
    already supplies it. Never change PATH or depend on a system VC install.
    """
    with ExitStack() as libraries:
        if sys.platform == 'win32':
            base = runtime.resolve()
            for relative in ('sklearn/.libs', 'scikit_learn.libs'):
                folder = (base / relative).resolve()
                if folder.is_relative_to(base) and (folder / 'vcomp140.dll').is_file():
                    libraries.enter_context(os.add_dll_directory(str(folder)))
                    break
        yield


def _download_model(args, hf_repo, ms_repo):
    from huggingface_hub import snapshot_download
    from requests.exceptions import ConnectionError, ProxyError, RequestException, SSLError, Timeout

    models = args.root / 'models'
    patterns = ['*.json', '*.yaml', '*.txt', '*.model', '*.mvn', 'model.pt']
    try:
        return snapshot_download(repo_id=hf_repo, cache_dir=str(models / 'hub'), allow_patterns=patterns)
    except RequestException as exc:
        # Hub may wrap a connection error on a cache miss. Never change sources
        # for an explicit endpoint, offline mode, proxy, TLS or permission errors.
        errors = (exc, exc.__cause__)
        offline = any(os.getenv(key, '').lower() in ('1', 'true', 'on', 'yes')
                      for key in ('HF_HUB_OFFLINE', 'TRANSFORMERS_OFFLINE', 'MODELSCOPE_OFFLINE'))
        if (args.deny_network or offline or os.getenv('HF_ENDPOINT')
                or any(isinstance(e, (ProxyError, SSLError)) for e in errors)
                or not any(isinstance(e, (ConnectionError, Timeout)) for e in errors)):
            raise
        from modelscope.hub.snapshot_download import snapshot_download as ms_download
        return ms_download(model_id=ms_repo, cache_dir=str(models / 'modelscope'), allow_patterns=patterns)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['prepare', 'transcribe'])
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--result', type=Path, required=True)
    parser.add_argument('--audio', type=Path)
    parser.add_argument('--language', default='auto')
    parser.add_argument('--deny-network', action='store_true')  # acceptance only
    args = parser.parse_args()
    runtime = args.root / 'runtime'
    sys.path.insert(0, str(runtime))
    os.environ.update(OMP_NUM_THREADS='2', MKL_NUM_THREADS='2', NUMBA_NUM_THREADS='2',
                      HF_HOME=str(args.root / 'models'), HF_HUB_DISABLE_PROGRESS_BARS='1')
    os.environ.setdefault('HF_HUB_DOWNLOAD_TIMEOUT', '120')
    os.environ.setdefault('HF_HUB_ETAG_TIMEOUT', '30')
    if args.action == 'prepare':
        # Hub reads this on import. Use HTTP so connection errors reach the per-model fallback.
        os.environ.setdefault('HF_HUB_DISABLE_XET', '1')
    if args.action == 'transcribe':
        os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', MODELSCOPE_OFFLINE='1')
    if args.deny_network:
        import socket
        def denied(*a, **kw):
            raise RuntimeError('offline acceptance forbids network access')
        socket.socket.connect = denied
        socket.create_connection = denied
    with native_library_context(runtime):
        try:
            import torch
            import funasr
        except Exception as exc:  # noqa: BLE001 - optional native runtime may fail with OSError/RuntimeError
            raise RuntimeError(f'sensevoice runtime unavailable: {type(exc).__name__}') from exc
        assert Path(torch.__file__).resolve().is_relative_to(runtime.resolve())
        assert Path(funasr.__file__).resolve().is_relative_to(runtime.resolve())
        torch.set_num_threads(2)
        from funasr import AutoModel
        if args.action == 'prepare':
            paths = {
                'model': _download_model(args, 'FunAudioLLM/SenseVoiceSmall', 'iic/SenseVoiceSmall'),
                'vad_model': _download_model(args, 'funasr/fsmn-vad',
                                             'iic/speech_fsmn_vad_zh-cn-16k-common-pytorch'),
            }
        else:
            paths = json.loads((args.root / 'ready.json').read_text(encoding='utf-8'))['paths']
            if any(not Path(p).resolve().is_relative_to((args.root / 'models').resolve()) for p in paths.values()):
                raise ValueError('Invalid model cache path')
        model = AutoModel(**paths, hub='hf', device='cpu', ncpu=2, disable_update=True,
                          disable_pbar=True, trust_remote_code=False,
                          vad_kwargs={'max_single_segment_time': 30000})
        if args.action == 'prepare':
            result = {'paths': paths}
        else:
            result = model.generate(input=str(args.audio), cache={}, language=args.language,
                                    use_itn=True, output_timestamp=True, batch_size_s=30,
                                    merge_vad=False, disable_pbar=True)
        args.result.write_text(json.dumps(result, ensure_ascii=False, allow_nan=False), encoding='utf-8')


if __name__ == '__main__':
    main()
