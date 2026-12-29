import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import quality_gate


class QualityGateTests(unittest.TestCase):
    def test_npm_uses_the_launchable_windows_cmd_shim(self):
        npm = r'C:\Program Files\nodejs\npm.cmd'
        for group in ('frontend', 'diagnostics'):
            with self.subTest(group=group), \
                 patch('quality_gate.os.name', 'nt'), \
                 patch('quality_gate.shutil.which', return_value=npm) as which:
                commands = [command for _, command, _ in quality_gate.checks(group, sys.executable)]
            which.assert_called_once_with('npm.cmd')
            self.assertTrue(commands)
            self.assertTrue(all(command[0] == npm for command in commands))

    def test_macos_hard_kill_skip_requires_executed_cleanup_cases(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'tests.xml'
            skip = '<testcase classname="backend.tests.test_pip_child_guard" name="test_pip_dies_when_backend_is_killed_hard"><skipped message="macOS has no Job Object / PDEATHSIG for kill -9"/></testcase>'
            names = ('test_pip_dies_when_backend_gets_sigterm', 'test_shutdown_kills_every_live_pip',
                     'test_cancel_kills_pip_and_reports_cancel')
            passed = ''.join(f'<testcase classname="backend.tests.test_pip_child_guard" name="{name}"/>' for name in names)
            with patch('quality_gate.sys.platform', 'darwin'):
                path.write_text('<testsuite>' + skip + '</testsuite>')
                self.assertFalse(quality_gate.pytest_skips(path)[0]['allowed'])
                path.write_text('<testsuite>' + skip + passed + '</testsuite>')
                self.assertTrue(quality_gate.pytest_skips(path)[0]['allowed'])
                path.write_text('<testsuite>' + skip.replace('test_pip_child_guard', 'test_other') + passed + '</testsuite>')
                self.assertFalse(quality_gate.pytest_skips(path)[0]['allowed'])
                path.write_text('<testsuite>' + skip.replace('macOS has no Job Object / PDEATHSIG for kill -9', 'missing dependency') + passed + '</testsuite>')
                self.assertFalse(quality_gate.pytest_skips(path)[0]['allowed'])
                path.write_text('<testsuite>' + skip + passed.replace('name="test_pip_dies_when_backend_gets_sigterm"/>', 'name="test_pip_dies_when_backend_gets_sigterm"><failure/></testcase>') + '</testsuite>')
                self.assertFalse(quality_gate.pytest_skips(path)[0]['allowed'])
            path.write_text('<testsuite>' + skip + passed + '</testsuite>')
            with patch('quality_gate.sys.platform', 'linux'):
                self.assertFalse(quality_gate.pytest_skips(path)[0]['allowed'])

    def test_linux_parent_guard_skip_only_allowed_off_linux_with_exact_reason(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'tests.xml'
            skip = '<testcase classname="backend.tests.test_pip_child_guard" name="test_parent_guard_checks_identity_instead_of_pid_one[42-1-True]"><skipped message="Linux parent-death protection"/></testcase>'
            path.write_text('<testsuite>' + skip + '</testsuite>')
            with patch('quality_gate.sys.platform', 'darwin'):
                self.assertTrue(quality_gate.pytest_skips(path)[0]['allowed'])
            with patch('quality_gate.sys.platform', 'linux'):
                self.assertFalse(quality_gate.pytest_skips(path)[0]['allowed'])
            path.write_text('<testsuite>' + skip.replace('Linux parent-death protection', 'unexpected') + '</testsuite>')
            with patch('quality_gate.sys.platform', 'darwin'):
                self.assertFalse(quality_gate.pytest_skips(path)[0]['allowed'])

    def test_backend_checks_run_reload_in_order_and_the_unfiltered_directory(self):
        commands = {name: command for name, command, _ in quality_gate.checks('backend', sys.executable)}
        self.assertIn('backend/tests/test_llm_hot_reload.py', commands['llm_hot_reload_tests'])
        self.assertIn('backend/tests', commands['backend_tests'])
        for name in ('llm_hot_reload_tests', 'backend_tests'):
            self.assertIn('backend/pytest.ini', commands[name])
            self.assertIn('addopts=', commands[name])
            self.assertFalse(set(commands[name][3:]) & {'-k', '-m', '--ignore', '--deselect', '-n'})

    def test_redline_frontend_loads_the_same_strict_setup_as_npm_test(self):
        commands = {name: command for name, command, _ in quality_gate.checks('redline', sys.executable)}
        command = commands['redline_frontend']
        self.assertEqual(command[:4], ['node', '--require', './frontend/tests/setup.cjs', '--test'])
        self.assertTrue((quality_gate.ROOT / command[2]).is_file())
        self.assertTrue(any(arg.endswith('.test.cjs') for arg in command[4:]))
        package = json.loads((quality_gate.ROOT / 'frontend/package.json').read_text())
        self.assertIn('--require ./tests/setup.cjs', package['scripts']['test'])

    def test_backend_evidence_rejects_missing_modules_and_filtered_reload_cases(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'tests.xml'
            cases = ''.join(f'<testcase classname="tests.test_llm_hot_reload" name="{name}"/>' for name in (
                'test_reload_pins_connection_model_and_candidates[False]',
                'test_reload_pins_connection_model_and_candidates[True]',
                'test_reload_false_then_true_with_coarse_write_times',
            ))
            path.write_text('<testsuite>' + cases + '</testsuite>')
            coverage = quality_gate.pytest_coverage(path, {'test_llm_hot_reload', 'test_other'})
            self.assertEqual(coverage['missing_modules'], ['test_other'])
            self.assertEqual(coverage['missing_reload_cases'], [])
            path.write_text('<testsuite>' + cases.replace('[True]', '[filtered]') + '</testsuite>')
            self.assertEqual(quality_gate.pytest_coverage(path, {'test_llm_hot_reload'})['missing_reload_cases'],
                             ['test_reload_pins_connection_model_and_candidates[True]'])

    def test_failure_survives_later_success_and_data_is_isolated(self):
        with tempfile.TemporaryDirectory() as temp:
            original = Path(temp) / 'user-data'
            original.mkdir()
            marker = original / 'privacy.json'
            marker.write_text('preserve-user-data')
            report = Path(temp) / 'report.json'
            environments = []

            def execute(command, **kwargs):
                environments.append(kwargs['env'].copy())
                self.assertNotEqual(kwargs['env']['AUTOCLIP_DATA_DIR'], str(original))
                self.assertTrue(Path(kwargs['env']['AUTOCLIP_DATA_DIR']).is_dir())
                return subprocess.CompletedProcess(command, 1 if command[-1] == 'lint' else 0)

            with patch.dict(os.environ, {'PYTEST_ADDOPTS': '-k nothing', 'PYTEST_PLUGINS': 'fixture', 'AUTOCLIP_DATA_DIR': str(original), 'SENTRY_DSN': 'fixture', 'OPENAI_API_KEY': 'fixture-key', 'API_DASHSCOPE_API_KEY': 'fixture-key'}), \
                 patch('quality_gate.subprocess.check_output', side_effect=['a' * 40, '']), \
                 patch('quality_gate.subprocess.run', side_effect=execute):
                self.assertEqual(quality_gate.run('frontend', report, sys.executable), 1)
            value = json.loads(report.read_text())
            self.assertEqual(value['status'], 'failed')
            self.assertEqual([row['status'] for row in value['checks']], ['failed', 'passed', 'passed', 'passed'])
            self.assertEqual(marker.read_text(), 'preserve-user-data')
            self.assertEqual(len(environments), 4)
            self.assertTrue(all(row['SENTRY_DSN'] == '' and row['SENTRY_UPLOAD_SOURCEMAPS'] == 'false' for row in environments))
            self.assertTrue(all(row['OPENAI_API_KEY'] == '' and row['API_DASHSCOPE_API_KEY'] == '' for row in environments))
            self.assertTrue(all(row['REDIS_URL'] == 'redis://127.0.0.1:1/0' for row in environments))
            self.assertTrue(all('PYTEST_ADDOPTS' not in row and 'PYTEST_PLUGINS' not in row for row in environments))

    def test_missing_tool_is_a_failed_check(self):
        with tempfile.TemporaryDirectory() as temp, \
             patch('quality_gate.subprocess.check_output', side_effect=['a' * 40, '']), \
             patch('quality_gate.subprocess.run', side_effect=FileNotFoundError):
            report = Path(temp) / 'report.json'
            self.assertEqual(quality_gate.run('contracts', report, sys.executable), 1)
            self.assertEqual(json.loads(report.read_text())['status'], 'failed')

    def test_missing_runtime_regression_is_not_an_allowed_skip(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'tests.xml'
            path.write_text('<testsuite><testcase classname="backend.tests.test_whisper_local_subtitle" name="test_empty_audio"><skipped message="numpy missing"/></testcase></testsuite>')
            self.assertEqual(quality_gate.pytest_skips(path), [{'test': 'test_empty_audio', 'allowed': False}])
            path.write_text('<testsuite><testcase classname="backend.tests.test_upload_post_publisher" name="test_live_upload_post_rejects_unknown_key"><skipped/></testcase></testsuite>')
            self.assertEqual(quality_gate.pytest_skips(path), [{'test': 'test_live_upload_post_rejects_unknown_key', 'allowed': True}])
            path.write_text('<testsuite><testcase classname="backend.tests.test_windows_asyncio" name="test_windows_real_reset_and_subprocess"><skipped/></testcase></testsuite>')
            with patch('quality_gate.os.name', 'nt'):
                self.assertFalse(quality_gate.pytest_skips(path)[0]['allowed'])
            path.write_text('<testsuite><testcase classname="backend.tests.test_whisper_snapshot_repair" name="test_real_hub_copy_layout_does_not_replace_an_existing_file"><skipped message="could not import huggingface_hub"/></testcase></testsuite>')
            self.assertEqual(quality_gate.pytest_skips(path), [{'test': 'test_real_hub_copy_layout_does_not_replace_an_existing_file', 'allowed': True}])
            path.write_text('<testsuite><testcase classname="backend.tests.test_whisper_snapshot_repair" name="test_corrupt_file_is_deleted_and_redownloaded_without_force"><skipped/></testcase></testsuite>')
            self.assertFalse(quality_gate.pytest_skips(path)[0]['allowed'])

    def test_backend_shards_partition_every_test_file_disjointly(self):
        all_files = sorted((quality_gate.ROOT / 'backend/tests').rglob('test_*.py'))
        redline_files = sorted((quality_gate.ROOT / 'backend/tests/redline').glob('test_*.py'))
        shards_all = quality_gate.backend_test_shards(4, exclude_redline=False)
        self.assertEqual(len(shards_all), 4)
        flat_all = [p for s in shards_all for p in s]
        self.assertEqual(len(flat_all), len(set(flat_all)))
        self.assertEqual(sorted(flat_all), all_files)

        shards_no_rl = quality_gate.backend_test_shards(4, exclude_redline=True)
        flat_no_rl = [p for s in shards_no_rl for p in s]
        self.assertEqual(len(flat_no_rl), len(set(flat_no_rl)))
        self.assertEqual(sorted(flat_no_rl + redline_files), all_files)
        self.assertTrue(all(len(s) > 0 for s in shards_no_rl))

    def test_parse_shard_validates_bounds(self):
        self.assertEqual(quality_gate.parse_shard('1/4'), (1, 4))
        self.assertEqual(quality_gate.parse_shard('4/4'), (4, 4))
        self.assertIsNone(quality_gate.parse_shard(None))
        for bad in ('0/4', '5/4', '1/0', 'abc', '1/2/3'):
            with self.assertRaises(ValueError):
                quality_gate.parse_shard(bad)

    def test_merge_backend_reports_requires_complete_shards_and_modules(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'backend/tests/redline').mkdir(parents=True)
            (root / 'backend/tests/test_a.py').write_text('def test_a(): pass\n')
            (root / 'backend/tests/test_b.py').write_text('def test_b(): pass\n')
            (root / 'backend/tests/redline/test_rl.py').write_text('def test_rl(): pass\n')
            sha = 'a' * 40
            s1 = root / 's1.json'
            s2 = root / 's2.json'
            rl = root / 'rl.json'
            out = root / 'merged.json'
            s1.write_text(json.dumps({
                'commit': sha, 'status': 'passed', 'shard': {'index': 1, 'total': 2, 'exclude_redline': True},
                'checks': [
                    {'name': 'llm_hot_reload_tests', 'status': 'passed', 'coverage': {'missing_modules': [], 'missing_reload_cases': []}},
                    {'name': 'backend_tests', 'status': 'passed', 'duration_sec': 12.5, 'skipped_tests': [],
                     'coverage': {'test_count': 1, 'executed_modules': ['test_a'], 'missing_modules': [], 'missing_reload_cases': []}},
                ],
            }))
            s2.write_text(json.dumps({
                'commit': sha, 'status': 'passed', 'shard': {'index': 2, 'total': 2, 'exclude_redline': True},
                'checks': [
                    {'name': 'backend_tests', 'status': 'passed', 'duration_sec': 10.0, 'skipped_tests': [],
                     'coverage': {'test_count': 1, 'executed_modules': ['test_b'], 'missing_modules': [], 'missing_reload_cases': []}},
                ],
            }))
            rl.write_text(json.dumps({
                'commit': sha, 'status': 'passed',
                'checks': [
                    {'name': 'redline_backend', 'status': 'passed', 'skipped_tests': [],
                     'coverage': {'test_count': 1, 'executed_modules': ['test_rl'], 'missing_modules': []}},
                ],
            }))
            with patch('quality_gate.subprocess.check_output', side_effect=[sha, '', sha, '']):
                self.assertEqual(quality_gate.merge_backend_reports([s1, s2], out, redline_report=rl, root=root), 0)
                data = json.loads(out.read_text())
                self.assertEqual(data['status'], 'passed')
                bt = next(c for c in data['checks'] if c['name'] == 'backend_tests')
                self.assertEqual(bt['coverage']['missing_modules'], [])
                self.assertEqual(bt['coverage']['module_count'], 3)
                # Missing redline_report must fail completeness check
                self.assertEqual(quality_gate.merge_backend_reports([s1, s2], out, root=root), 1)

    def test_sharded_macos_hard_kill_skip_deferred_and_verified_on_merge(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'backend/tests').mkdir(parents=True)
            (root / 'backend/tests/test_framing_concurrency.py').write_text('def test_x(): pass\n')
            (root / 'backend/tests/test_pip_child_guard.py').write_text('def test_y(): pass\n')

            skip_xml = root / 'shard1.xml'
            skip_case = (
                '<testcase classname="backend.tests.test_framing_concurrency" '
                'name="test_pip_dies_when_backend_is_killed_hard">'
                '<skipped message="macOS has no Job Object / PDEATHSIG for kill -9"/></testcase>'
            )
            skip_xml.write_text('<testsuite>' + skip_case + '</testsuite>')

            with patch('quality_gate.sys.platform', 'darwin'):
                # Unsharded still rejects when cleanup cases are absent
                self.assertFalse(quality_gate.pytest_skips(skip_xml, sharded=False)[0]['allowed'])
                # Sharded defers when test_pip_child_guard is in another shard
                sharded_rows = quality_gate.pytest_skips(skip_xml, sharded=True)
                self.assertTrue(sharded_rows[0]['allowed'])
                self.assertTrue(sharded_rows[0].get('deferred_cleanup_check'))

                # If test_pip_child_guard IS in the same shard and missing cleanup, sharded still fails immediately
                same_shard_xml = root / 'same.xml'
                same_shard_xml.write_text(
                    '<testsuite>' + skip_case
                    + '<testcase classname="backend.tests.test_pip_child_guard" name="test_pip_dies_when_backend_gets_sigterm"/>'
                    + '</testsuite>'
                )
                self.assertFalse(quality_gate.pytest_skips(same_shard_xml, sharded=True)[0]['allowed'])

            sha = 'b' * 40
            s1 = root / 's1.json'
            s2 = root / 's2.json'
            out = root / 'merged.json'
            cleanup_names = sorted(quality_gate._MACOS_HARD_KILL_CLEANUP)
            s1.write_text(json.dumps({
                'commit': sha, 'status': 'passed', 'shard': {'index': 1, 'total': 2, 'exclude_redline': False},
                'checks': [
                    {'name': 'llm_hot_reload_tests', 'status': 'passed', 'coverage': {'missing_modules': [], 'missing_reload_cases': []}},
                    {'name': 'backend_tests', 'status': 'passed', 'duration_sec': 5.0,
                     'skipped_tests': [{'test': 'test_pip_dies_when_backend_is_killed_hard', 'allowed': True, 'deferred_cleanup_check': True}],
                     'coverage': {'test_count': 1, 'executed_modules': ['test_framing_concurrency'], 'missing_modules': [], 'missing_reload_cases': []}},
                ],
            }))
            s2.write_text(json.dumps({
                'commit': sha, 'status': 'passed', 'shard': {'index': 2, 'total': 2, 'exclude_redline': False},
                'checks': [
                    {'name': 'backend_tests', 'status': 'passed', 'duration_sec': 5.0,
                     'skipped_tests': [],
                     'macos_cleanup_passed': cleanup_names,
                     'coverage': {'test_count': 3, 'executed_modules': ['test_pip_child_guard'], 'missing_modules': [], 'missing_reload_cases': []}},
                ],
            }))
            with patch('quality_gate.subprocess.check_output', side_effect=[sha, '', sha, '']):
                # Passes when shard 2 provides all 3 cleanup tests
                self.assertEqual(quality_gate.merge_backend_reports([s1, s2], out, root=root), 0)
                self.assertEqual(json.loads(out.read_text())['status'], 'passed')

                # Fails when shard 2 is missing one of the cleanup tests
                s2_bad = json.loads(s2.read_text())
                s2_bad['checks'][0]['macos_cleanup_passed'] = cleanup_names[:-1]
                s2.write_text(json.dumps(s2_bad))
                self.assertEqual(quality_gate.merge_backend_reports([s1, s2], out, root=root), 1)
                self.assertEqual(json.loads(out.read_text())['status'], 'failed')


if __name__ == '__main__':
    unittest.main()
