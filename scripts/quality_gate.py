#!/usr/bin/env python3
"""Run the offline source checks in an isolated data directory. Never releases."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]


def _npm_command() -> str:
    """Resolve the executable name that subprocess can launch on this platform."""
    name = 'npm.cmd' if os.name == 'nt' else 'npm'
    return shutil.which(name) or name


_HEAVY_TEST_WEIGHTS: dict[str, int] = {
    'test_frontend_real_backend': 240_000,
    'test_automotion_composer_stage': 180_000,
    'test_automotion_upstream_art': 160_000,
    'test_automotion_gate_evolution': 140_000,
    'test_portrait_speaker_crop': 140_000,
    'test_template_preview_look': 140_000,
    'test_studio_import_queue': 120_000,
    'test_backend_concurrency_and_queue_v171': 120_000,
    'test_ai_model_settings': 120_000,
    'test_failure_attribution': 120_000,
    'test_provider_validation': 100_000,
    'test_smart_import': 100_000,
    'test_studio_attempts': 90_000,
    'test_studio_read_failure': 90_000,
    'test_studio': 90_000,
}


def parse_shard(raw: str | None) -> tuple[int, int] | None:
    if not raw:
        return None
    parts = raw.strip().split('/')
    if len(parts) != 2 or not all(p.isdigit() for p in parts):
        raise ValueError(f'Invalid --shard value {raw!r}; expected K/N (e.g. 1/4)')
    index, total = int(parts[0]), int(parts[1])
    if total < 1 or index < 1 or index > total:
        raise ValueError(f'Invalid --shard bounds {raw!r}; require 1 <= K <= N')
    return index, total


def backend_test_shards(
    total: int,
    *,
    exclude_redline: bool = False,
    root: Path = ROOT,
) -> list[list[Path]]:
    """Deterministically partition backend/tests/test_*.py into `total` load-balanced shards."""
    if total < 1:
        raise ValueError('total shards must be >= 1')
    tests_root = root / 'backend' / 'tests'
    files = sorted(
        p for p in tests_root.rglob('test_*.py')
        if not (exclude_redline and 'redline' in p.relative_to(tests_root).parts)
    )
    weighted = sorted(
        files,
        key=lambda p: (-(_HEAVY_TEST_WEIGHTS.get(p.stem, 0) + p.stat().st_size), p.relative_to(root).as_posix()),
    )
    buckets: list[list[Path]] = [[] for _ in range(total)]
    loads = [0] * total
    for path in weighted:
        target = min(range(total), key=lambda i: (loads[i], i))
        buckets[target].append(path)
        loads[target] += _HEAVY_TEST_WEIGHTS.get(path.stem, 0) + path.stat().st_size
    return [sorted(bucket, key=lambda p: p.relative_to(root).as_posix()) for bucket in buckets]


def checks(
    group: str,
    python: str,
    *,
    shard: tuple[int, int] | None = None,
    exclude_redline: bool = False,
):
    npm = _npm_command()
    if shard is not None:
        shard_idx, shard_total = shard
        shard_files = backend_test_shards(shard_total, exclude_redline=exclude_redline)[shard_idx - 1]
        shard_args = [p.relative_to(ROOT).as_posix() for p in shard_files]
        backend_checks = [
            ('media_test_dependencies', [python, '-c', "import cv2, numpy, shutil; assert shutil.which('ffmpeg') and shutil.which('ffprobe'), 'ffmpeg/ffprobe required'"], ROOT),
        ]
        if shard_idx == 1:
            backend_checks.extend([
                ('python_correctness', [python, '-m', 'ruff', 'check', '--no-cache', '--select', 'E9,F63,F7,F82', 'backend', 'scripts/quality_gate.py', 'scripts/ci_guards.py', 'scripts/release_acceptance.py', 'scripts/internal_acceptance.py', 'scripts/provider_e2e', 'scripts/tests'], ROOT),
                ('llm_hot_reload_tests', [python, '-m', 'pytest', '-c', 'backend/pytest.ini', '-o', 'addopts=', 'backend/tests/test_llm_hot_reload.py', '-q', '-r', 's'], ROOT),
            ])
        backend_checks.append(
            ('backend_tests', [python, '-m', 'pytest', '-c', 'backend/pytest.ini', '-o', 'addopts=', *shard_args, '-q', '-r', 's'], ROOT)
        )
        if shard_idx == 1:
            backend_checks.append(('editorial_fixtures', [python, '-m', 'backend.eval'], ROOT))
    else:
        backend_checks = [
            ('media_test_dependencies', [python, '-c', "import cv2, numpy, shutil; assert shutil.which('ffmpeg') and shutil.which('ffprobe'), 'ffmpeg/ffprobe required'"], ROOT),
            # Correctness rules are blocking; existing style debt is reported separately in CI.
            ('python_correctness', [python, '-m', 'ruff', 'check', '--no-cache', '--select', 'E9,F63,F7,F82', 'backend', 'scripts/quality_gate.py', 'scripts/ci_guards.py', 'scripts/release_acceptance.py', 'scripts/internal_acceptance.py', 'scripts/provider_e2e', 'scripts/tests'], ROOT),
            # Run the order-sensitive regression in a fresh process as well as the full suite.
            ('llm_hot_reload_tests', [python, '-m', 'pytest', '-c', 'backend/pytest.ini', '-o', 'addopts=', 'backend/tests/test_llm_hot_reload.py', '-q', '-r', 's'], ROOT),
            ('backend_tests', [python, '-m', 'pytest', '-c', 'backend/pytest.ini', '-o', 'addopts=', 'backend/tests', '-q', '-r', 's'], ROOT),
            ('editorial_fixtures', [python, '-m', 'backend.eval'], ROOT),
        ]
    groups = {
        'contracts': [
            ('versions', [python, 'scripts/bump_version.py', '--check'], ROOT),
            ('readmes', [python, 'scripts/check_readmes.py'], ROOT),
            ('tracking_inventory', [python, 'scripts/check_tracking_inventory.py'], ROOT),
            ('ci_guards', [python, 'scripts/ci_guards.py'], ROOT),
            ('release_gate_tests', [python, '-m', 'unittest', 'discover', '-s', 'scripts/tests', '-p', 'test_*.py'], ROOT),
        ],
        'redline': [
            ('redline_backend', [python, '-m', 'pytest', '-c', 'backend/pytest.ini', '-o', 'addopts=', 'backend/tests/redline', '-q', '-r', 's'], ROOT),
            # Same strict setup as `npm test` (#273): swallowed errors fail the redline tests too.
            ('redline_frontend', ['node', '--require', './frontend/tests/setup.cjs', '--test', *[str(path.relative_to(ROOT)) for path in sorted((ROOT / 'frontend/tests').glob('redline-*.test.cjs'))]], ROOT),
        ],
        'backend': backend_checks,
        'diagnostics': [
            ('diagnostics_types', [npm, 'run', 'typecheck'], ROOT / 'packaging/services/diagnostics-api'),
            ('diagnostics_tests', [npm, 'test'], ROOT / 'packaging/services/diagnostics-api'),
        ],
        'frontend': [
            (f'frontend_{name}', [npm, 'run', name], ROOT / 'frontend')
            for name in ('lint', 'typecheck', 'test', 'build')
        ],
    }
    return [check for name, items in groups.items() if group in ('all', name) for check in items]


_MACOS_HARD_KILL_CLEANUP = frozenset({
    'test_pip_dies_when_backend_gets_sigterm',
    'test_shutdown_kills_every_live_pip',
    'test_cancel_kills_pip_and_reports_cancel',
})


def macos_cleanup_passed(path: Path) -> list[str]:
    """Return sorted names of macOS pip-child cleanup tests that passed in ``path``."""
    cases = list(ET.parse(path).iter('testcase'))
    return sorted({
        case.get('name')
        for case in cases
        if case.get('classname', '').split('.')[-1] == 'test_pip_child_guard'
        and case.get('name') in _MACOS_HARD_KILL_CLEANUP
        and not any(case.find(tag) is not None for tag in ('skipped', 'failure', 'error'))
    })


def pytest_skips(path: Path, *, sharded: bool = False):
    """Only an external opt-in probe, a foreign-platform test, and the optional hub comparison may skip."""
    rows = []
    cases = list(ET.parse(path).iter('testcase'))
    # The hard-kill guarantee is provided by Windows Job Objects / Linux
    # PDEATHSIG. macOS must still execute all supported cleanup paths in this run
    # (or across the merged shard set when running sharded backend checks).
    cleanup = _MACOS_HARD_KILL_CLEANUP
    modules_in_xml = {case.get('classname', '').split('.')[-1] for case in cases}
    covered = {case.get('name') for case in cases
               if case.get('classname', '').split('.')[-1] == 'test_pip_child_guard'
               and not any(case.find(tag) is not None for tag in ('skipped', 'failure', 'error'))}
    for case in cases:
        if case.find('skipped') is None:
            continue
        name = case.get('name', '').split('[', 1)[0]
        module = case.get('classname', '')
        is_macos_hard_kill = (
            sys.platform == 'darwin'
            and module.split('.')[-1] in {'test_pip_child_guard', 'test_framing_concurrency'}
            and name == 'test_pip_dies_when_backend_is_killed_hard'
            and case.find('skipped').get('message') == 'macOS has no Job Object / PDEATHSIG for kill -9'
        )
        deferred = bool(
            is_macos_hard_kill
            and sharded
            and 'test_pip_child_guard' not in modules_in_xml
        )
        allowed = (module.endswith('test_upload_post_publisher') and name == 'test_live_upload_post_rejects_unknown_key') or (
            module.endswith('test_windows_asyncio') and name == 'test_windows_real_reset_and_subprocess' and os.name != 'nt') or (
            module.endswith('test_whisper_snapshot_repair') and name == 'test_real_hub_copy_layout_does_not_replace_an_existing_file') or (
            module.split('.')[-1] == 'test_pip_child_guard'
            and name == 'test_parent_guard_checks_identity_instead_of_pid_one'
            and not sys.platform.startswith('linux')
            and case.find('skipped').get('message') == 'Linux parent-death protection') or (
            is_macos_hard_kill and (cleanup <= covered or deferred))
        row: dict = {'test': name, 'allowed': allowed}
        if deferred:
            row['deferred_cleanup_check'] = True
        rows.append(row)
    return rows


def pytest_coverage(path: Path, expected_modules: set[str]):
    """Require execution evidence for every backend test module and both reload cases."""
    cases = list(ET.parse(path).iter('testcase'))
    modules = {part for case in cases for part in case.get('classname', '').split('.')}
    reload_names = {case.get('name') for case in cases
                    if 'test_llm_hot_reload' in case.get('classname', '').split('.')}
    required = (
        {
            'test_reload_pins_connection_model_and_candidates[False]',
            'test_reload_pins_connection_model_and_candidates[True]',
            'test_reload_false_then_true_with_coarse_write_times',
        }
        if 'test_llm_hot_reload' in expected_modules
        else set()
    )
    executed = sorted(expected_modules & modules)
    return {'test_count': len(cases), 'module_count': len(executed),
            'executed_modules': executed,
            'missing_modules': sorted(expected_modules - modules),
            'missing_reload_cases': sorted(required - reload_names)}


def run(
    group: str,
    report_path: Path,
    python: str,
    *,
    shard: tuple[int, int] | None = None,
    exclude_redline: bool = False,
) -> int:
    report_path = report_path.resolve()
    report_path.parent.mkdir(parents=True, exist_ok=True)
    commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    dirty = bool(subprocess.check_output(['git', 'status', '--porcelain', '--untracked-files=no'], cwd=ROOT, text=True).strip())
    report: dict = {'schema_version': 1, 'commit': commit, 'tracked_changes': dirty,
                    'group': group, 'status': 'running', 'checks': []}
    if shard is not None:
        report['shard'] = {'index': shard[0], 'total': shard[1], 'exclude_redline': exclude_redline}
    with tempfile.TemporaryDirectory(prefix='autoclip-quality-') as temp:
        data = Path(temp) / 'data'
        data.mkdir()
        (data / 'privacy.json').write_text('{"analytics":false,"crash_reports":false}', encoding='utf-8')
        env = os.environ.copy()
        # Developer selectors/plugins must not silently narrow the blocking suite.
        env.pop('PYTEST_ADDOPTS', None)
        env.pop('PYTEST_PLUGINS', None)
        # Empty inherited credentials and known dotenv keys before application imports.
        # Fixtures may set their own fake credentials inside individual tests.
        for key in tuple(env):
            if key.endswith(('_API_KEY', '_TOKEN')):
                env[key] = ''
        for provider in ('DASHSCOPE', 'OPENAI', 'GEMINI', 'DEEPSEEK', 'SEED', 'ARK',
                         'KIMI', 'GLM', 'GROK', 'INFISTAR', 'API88', 'SILICONFLOW', 'IMAGE', 'UPLOAD_POST'):
            env[provider + '_API_KEY'] = ''
            env['API_' + provider + '_API_KEY'] = ''
        # Never reset or write a developer's real database/settings, or report synthetic failures.
        env.update(AUTOCLIP_DATA_DIR=str(data), AUTOCLIP_APP_DIR=str(data),
                   DATABASE_URL='sqlite:///' + str(Path(temp) / 'test.sqlite').replace('\\', '/'),
                   SENTRY_DSN='', VITE_PUBLIC_SENTRY_DSN='', VITE_PUBLIC_POSTHOG_KEY='',
                   SENTRY_UPLOAD_SOURCEMAPS='false', PYTHONDONTWRITEBYTECODE='1',
                   AUTOCLIP_LIVE_NETWORK_TESTS='0',
                   REDIS_URL='redis://127.0.0.1:1/0', LOG_FILE=str(Path(temp) / 'tests.log'),
                   DASHSCOPE_API_KEY='test_api_key')
        failed = False
        for name, command, cwd in checks(group, python, shard=shard, exclude_redline=exclude_redline):
            print(f'Running {name}', flush=True)
            started = time.monotonic()
            skipped = []
            passed_cleanup: list[str] = []
            coverage = None
            is_pytest = name in ('backend_tests', 'llm_hot_reload_tests', 'redline_backend')
            if is_pytest:
                junit_path = Path(temp) / (name + '.xml')
                command = [*command, '--junitxml=' + str(junit_path)]
            try:
                result = subprocess.run(command, cwd=cwd, env=env, timeout=1800, check=False)
                code = result.returncode
            except (OSError, subprocess.TimeoutExpired) as error:
                print(f'{name}: {type(error).__name__}', file=sys.stderr)
                code = 1
            if is_pytest:
                try:
                    is_sharded_backend = name == 'backend_tests' and shard is not None
                    skipped = pytest_skips(junit_path, sharded=is_sharded_backend)
                    passed_cleanup = macos_cleanup_passed(junit_path) if name == 'backend_tests' else []
                    if name == 'redline_backend':
                        expected = {p.stem for p in (ROOT / 'backend/tests/redline').glob('test_*.py')}
                        cases = list(ET.parse(junit_path).iter('testcase'))
                        executed = {part for case in cases for part in case.get('classname', '').split('.')}
                        coverage = {'test_count': len(cases), 'module_count': len(expected & executed),
                                    'executed_modules': sorted(expected & executed),
                                    'missing_modules': sorted(expected - executed), 'missing_reload_cases': []}
                    elif name == 'backend_tests' and shard is not None:
                        shard_files = backend_test_shards(shard[1], exclude_redline=exclude_redline)[shard[0] - 1]
                        expected = {p.stem for p in shard_files}
                        coverage = pytest_coverage(junit_path, expected)
                    else:
                        expected = ({p.stem for p in (ROOT / 'backend/tests').rglob('test_*.py')}
                                    if name == 'backend_tests' else {'test_llm_hot_reload'})
                        coverage = pytest_coverage(junit_path, expected)
                    if coverage['missing_modules'] or coverage['missing_reload_cases']:
                        print('BLOCKED: backend test execution evidence incomplete', file=sys.stderr)
                        code = 1
                    if any(not row['allowed'] for row in skipped):
                        print('BLOCKED: unexpected skipped regression; inspect local pytest output', file=sys.stderr)
                        code = 1
                except (OSError, ET.ParseError):
                    print('BLOCKED: pytest result evidence missing or invalid', file=sys.stderr)
                    code = 1
            entry = {'name': name, 'status': 'passed' if code == 0 else 'failed',
                     'exit_code': code, 'duration_sec': round(time.monotonic() - started, 2)}
            if is_pytest:
                entry['skipped_tests'] = skipped
                entry['coverage'] = coverage
                if name == 'backend_tests' and passed_cleanup:
                    entry['macos_cleanup_passed'] = passed_cleanup
            report['checks'].append(entry)
            failed = failed or code != 0
            report['status'] = 'failed' if failed else 'running'
            report_path.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        report['status'] = 'failed' if failed else 'passed'
        report_path.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    return int(failed)


def merge_backend_reports(
    shard_paths: list[Path],
    report_path: Path,
    *,
    redline_report: Path | None = None,
    root: Path = ROOT,
) -> int:
    """Merge sharded backend quality_gate reports and assert 100% module coverage."""
    report_path = report_path.resolve()
    report_path.parent.mkdir(parents=True, exist_ok=True)
    commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=root, text=True).strip()
    dirty = bool(subprocess.check_output(['git', 'status', '--porcelain', '--untracked-files=no'], cwd=root, text=True).strip())

    shards = [json.loads(Path(p).read_text(encoding='utf-8')) for p in shard_paths]
    if not shards:
        print('BLOCKED: no shard reports provided', file=sys.stderr)
        return 1

    failed = False
    seen_indices: set[int] = set()
    expected_total: int | None = None
    executed_modules: set[str] = set()
    total_tests = 0
    all_skipped: list[dict] = []
    merged_cleanup_passed: set[str] = set()
    merged_checks: list[dict] = []
    reload_seen = False

    for item in shards:
        meta = item.get('shard') or {}
        idx, total = meta.get('index'), meta.get('total')
        if not isinstance(idx, int) or not isinstance(total, int) or total < 1:
            print('BLOCKED: shard report missing shard metadata', file=sys.stderr)
            failed = True
        else:
            if expected_total is None:
                expected_total = total
            elif expected_total != total:
                print('BLOCKED: inconsistent shard totals across reports', file=sys.stderr)
                failed = True
            seen_indices.add(idx)
        if item.get('commit') != commit or item.get('status') != 'passed':
            failed = True
        for chk in item.get('checks', []):
            name = chk.get('name')
            if chk.get('status') != 'passed':
                failed = True
            if name == 'backend_tests':
                cov = chk.get('coverage') or {}
                executed_modules.update(cov.get('executed_modules') or [])
                total_tests += int(cov.get('test_count') or 0)
                merged_cleanup_passed.update(chk.get('macos_cleanup_passed') or [])
                if cov.get('missing_modules') or cov.get('missing_reload_cases'):
                    failed = True
                for srow in chk.get('skipped_tests') or []:
                    all_skipped.append(dict(srow))
                    if not srow.get('allowed'):
                        failed = True
            else:
                if name == 'llm_hot_reload_tests':
                    reload_seen = True
                    cov = chk.get('coverage') or {}
                    if cov.get('missing_modules') or cov.get('missing_reload_cases'):
                        failed = True
                if not any(existing.get('name') == name for existing in merged_checks):
                    merged_checks.append(chk)

    if redline_report is not None:
        rl = json.loads(Path(redline_report).read_text(encoding='utf-8'))
        if rl.get('commit') != commit or rl.get('status') != 'passed':
            failed = True
        for chk in rl.get('checks', []):
            if chk.get('name') == 'redline_backend':
                cov = chk.get('coverage') or {}
                executed_modules.update(cov.get('executed_modules') or [])
                total_tests += int(cov.get('test_count') or 0)
                if cov.get('missing_modules'):
                    failed = True
                for srow in chk.get('skipped_tests') or []:
                    all_skipped.append(srow)
                    if not srow.get('allowed'):
                        failed = True

    for srow in all_skipped:
        if srow.get('deferred_cleanup_check'):
            if _MACOS_HARD_KILL_CLEANUP <= merged_cleanup_passed:
                srow['allowed'] = True
            else:
                srow['allowed'] = False
                print('BLOCKED: deferred macOS hard-kill skip missing cleanup coverage across shards', file=sys.stderr)
                failed = True

    if expected_total is None or seen_indices != set(range(1, expected_total + 1)):
        print(f'BLOCKED: incomplete shard set {sorted(seen_indices)} / {expected_total}', file=sys.stderr)
        failed = True
    if not reload_seen:
        print('BLOCKED: llm_hot_reload_tests evidence missing from shard reports', file=sys.stderr)
        failed = True

    expected_all = {p.stem for p in (root / 'backend/tests').rglob('test_*.py')}
    missing_all = sorted(expected_all - executed_modules)
    if missing_all:
        print(f'BLOCKED: merged backend shards missing modules: {missing_all[:10]}', file=sys.stderr)
        failed = True

    merged_checks.append({
        'name': 'backend_tests',
        'status': 'failed' if failed else 'passed',
        'exit_code': int(failed),
        'duration_sec': round(max((float(c.get('duration_sec') or 0.0) for s in shards for c in s.get('checks', []) if c.get('name') == 'backend_tests'), default=0.0), 2),
        'skipped_tests': all_skipped,
        'coverage': {
            'test_count': total_tests,
            'module_count': len(expected_all & executed_modules),
            'missing_modules': missing_all,
            'missing_reload_cases': [] if reload_seen else ['test_llm_hot_reload'],
        },
    })
    merged = {
        'schema_version': 1,
        'commit': commit,
        'tracked_changes': dirty,
        'group': 'backend',
        'status': 'failed' if failed else 'passed',
        'shards': expected_total or len(shards),
        'checks': merged_checks,
    }
    report_path.write_text(json.dumps(merged, indent=2) + '\n', encoding='utf-8')
    return int(failed)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--group', choices=('all', 'contracts', 'redline', 'backend', 'frontend', 'diagnostics'), default='all')
    parser.add_argument('--python', default=sys.executable)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--shard', default=None, help='Optional backend shard selector K/N (e.g. 1/4)')
    parser.add_argument('--exclude-redline', action='store_true', help='Exclude backend/tests/redline when redline runs in a parallel job')
    parser.add_argument('--merge-reports', nargs='+', type=Path, default=None, help='Merge sharded backend reports into --report')
    parser.add_argument('--redline-report', type=Path, default=None, help='Optional redline quality report to include when merging shards')
    args = parser.parse_args()
    if args.merge_reports:
        return merge_backend_reports(args.merge_reports, args.report, redline_report=args.redline_report)
    shard = parse_shard(args.shard)
    return run(args.group, args.report, args.python, shard=shard, exclude_redline=args.exclude_redline)


if __name__ == '__main__':
    raise SystemExit(main())
