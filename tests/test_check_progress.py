"""Check progress, segment timing and report de-duplication (issue #28).

The startup check can take a minute with a large MXU installation hashed
twice. These tests pin the no-guarantee-change additions: a live progress
event stream, per-assistant timing with UTC stamps in the report, and a
report that carries the verified launch metadata only once — hashing,
comparisons and blocking rules untouched. No execution lock is taken and
no real assistant is started; the MXU fixture is synthetic.
"""
import importlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from gachaops.assistants import check_assistants


class CheckTimingTests(unittest.TestCase):
    def setUp(self):
        self.data = {'schema_version': 1, 'assistants': [
            {'id': 'wuthering-waves', 'adapter': 'ok-ww', 'enabled': True},
            {'id': 'zenless-zone-zero', 'adapter': 'zzz', 'enabled': True},
            {'id': 'bettergi', 'adapter': 'bettergi', 'enabled': False}]}

    def test_check_report_records_segment_timing(self):
        with patch('gachaops.assistants.prepare_assistant',
                   side_effect=lambda row: {'id': row['id'], 'blockers': []}):
            report = check_assistants(self.data)
        timing = report['timing']
        started = datetime.fromisoformat(timing['started_utc'])
        finished = datetime.fromisoformat(timing['finished_utc'])
        self.assertIsNotNone(started.tzinfo, 'timestamps must carry their UTC offset')
        self.assertIsNotNone(finished.tzinfo)
        self.assertGreaterEqual(finished, started)
        self.assertGreaterEqual(timing['total_seconds'], 0.0)
        by_id = {row['id']: row for row in timing['assistants']}
        self.assertEqual(set(by_id), {'wuthering-waves', 'zenless-zone-zero', 'bettergi'})
        for row in by_id.values():
            self.assertGreaterEqual(row['seconds'], 0.0)
        self.assertGreaterEqual(timing['total_seconds'],
                                sum(row['seconds'] for row in timing['assistants']) - 0.001)
        # The checked rows themselves stay exactly what they were.
        self.assertEqual([r['id'] for r in report['assistants']],
                         ['wuthering-waves', 'zenless-zone-zero', 'bettergi'])

    def test_check_progress_emits_start_and_done_events(self):
        events = []
        with patch('gachaops.assistants.prepare_assistant',
                   side_effect=lambda row: {'id': row['id'], 'blockers': []}):
            check_assistants(self.data, progress=events.append)
        self.assertEqual([e['event'] for e in events],
                         ['start', 'done', 'start', 'done'])
        self.assertEqual([e['id'] for e in events],
                         ['wuthering-waves', 'wuthering-waves',
                          'zenless-zone-zero', 'zenless-zone-zero'])
        # The disabled row is never prepared and never produces events.
        self.assertNotIn('bettergi', {e['id'] for e in events})
        for event in events:
            datetime.fromisoformat(event['utc'])
        done = events[1]
        self.assertGreaterEqual(done['seconds'], 0.0)

    def test_check_progress_events_are_optional_and_skipped_rows_are_silent(self):
        events = []
        with patch('gachaops.assistants.prepare_assistant',
                   side_effect=lambda row: {'id': row['id'], 'blockers': []}):
            check_assistants(self.data, progress=events.append)
        self.assertEqual({e['id'] for e in events},
                         {'wuthering-waves', 'zenless-zone-zero'})
        self.assertEqual(len([e for e in events if e['id'] == 'bettergi']), 0)

    def test_check_progress_writer_appends_jsonl_to_the_session(self):
        from gachaops.assistants import CheckProgressWriter
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'session' / 'check-progress.jsonl'
            writer = CheckProgressWriter(path)
            writer({'event': 'start', 'id': 'girls-frontline-2',
                    'utc': '2026-11-28T12:00:00+00:00'})
            writer({'event': 'done', 'id': 'girls-frontline-2', 'seconds': 41.2,
                    'utc': '2026-11-28T12:00:41+00:00'})
            lines = [json.loads(line) for line in
                     path.read_text(encoding='utf-8').splitlines()]
            self.assertEqual(lines[0]['event'], 'start')
            self.assertEqual(lines[1]['event'], 'done')
            self.assertEqual(lines[1]['seconds'], 41.2)


class CheckReportDedupTests(unittest.TestCase):
    """The ready MXU row used to carry the whole hashed file list twice:
    once at the top level from prepare() and once inside
    installation_stamp, whose copy capture verified byte-identical. The
    report keeps the stamped copy only; the run path keeps its own
    descriptor exactly as before."""

    def setUp(self):
        self.assertIsNotNone(importlib.util.find_spec('gachaops.maagf2_mxu'))
        self.mxu = importlib.import_module('gachaops.maagf2_mxu')
        import hashlib
        from gachaops import maagf2
        temporary = tempfile.TemporaryDirectory(); self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.components = {
            'MaaGF2Exilium.exe': b'--autostart --instance --quit-after-run',
            'maafw/MaaFramework.dll': b'fixture-framework',
            'python/python.exe': b'fixture-python',
            'agent/main.py': b'fixture-agent',
        }
        for name, content in self.components.items():
            path = self.root / name; path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        for directory in ('resource/base', 'resource/resource_pc', 'tasks', 'config'):
            (self.root / directory).mkdir(parents=True, exist_ok=True)
        self.write(self.root / 'tasks/daily.json',
                   {'task': [{'name': 'fixture-daily', 'entry': 'Start'}]})
        self.write(self.root / 'resource/base/pipeline.json', {'Start': {}})
        self.game = self.root / 'GF2_Exilium.exe'; self.game.write_bytes(b'fixture-game')
        controller = '桌面端-前台'
        self.interface = {
            'interface_version': 2, 'name': 'FixtureGF2', 'version': 'v2.8.3',
            'controller': [{'name': controller, 'type': 'Win32', 'win32': {
                'class_regex': '.*', 'window_regex': '^fixture-game$',
                'screencap': 'Foreground', 'mouse': 'Seize', 'keyboard': 'Seize'}}],
            'resource': [{'name': '中文资源(PC端)', 'path': ['resource/base', 'resource/resource_pc']}],
            'agent': {'child_exec': 'python/python.exe', 'child_args': ['-u', './agent/main.py']},
            'import': ['tasks/daily.json'],
        }
        instance = {
            'id': 'fixture-id', 'name': 'fixture-default', 'controllerName': controller,
            'resourceName': '中文资源(PC端)',
            'savedDevice': {'windowName': 'fixture-game', 'connectedProgramPath': str(self.game)},
            'preActions': [{'id': 'launch', 'enabled': True, 'program': str(self.game),
                'args': '', 'useCmd': False, 'waitForExit': False, 'skipIfRunning': True}],
            'tasks': [{'id': 'task1', 'taskName': 'fixture-daily', 'enabled': True,
                'enabledByController': {controller: True},
                'optionValues': {'opaque': {'type': 'input', 'values': {'fixture': 'preserve'}}}}],
            'schedulePolicies': [],
        }
        self.config = {'version': '1.0', 'lastActiveInstanceId': 'fixture-id',
                       'instances': [instance],
                       'settings': {'webServerEnabled': False, 'hotkeys': {'globalEnabled': False},
                                    'autoRunOnLaunch': False}}
        self.config_path = self.root / 'config/mxu-FixtureGF2.json'
        self.write(self.root / 'interface.json', self.interface)
        self.write(self.config_path, self.config)
        self.row = {'id': 'girls-frontline-2', 'adapter': 'maa-gf2',
                    'installation_root': str(self.root), 'enabled': True}
        expected = {name: hashlib.sha256(content).hexdigest()
                    for name, content in self.components.items()}
        builds = {'v2.8.3': {'framework_version': '2.8.1', 'components': expected}}
        for context in (
            patch.object(self.mxu, 'SUPPORTED_BUILDS', builds),
            patch.object(maagf2, 'executable_product_name', return_value='mxu'),
            patch.object(self.mxu, 'elevation_report', return_value={'elevated': True}),
            patch.object(self.mxu, 'desktop_report', return_value={'status': 'observed_available'}),
            patch.object(self.mxu, 'find_matching_processes',
                         return_value={'status': 'observed', 'matches': []}),
            patch('subprocess.Popen', side_effect=AssertionError('inspection cannot launch anything')),
        ):
            context.start(); self.addCleanup(context.stop)

    @staticmethod
    def write(path, data):
        path.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')

    def test_check_report_keeps_launch_metadata_only_inside_the_stamp(self):
        report = check_assistants({'schema_version': 1, 'assistants': [self.row]})
        row = report['assistants'][0]
        self.assertEqual(row['status'], 'ready')
        self.assertIn('installation_stamp', row)
        stamped = row['installation_stamp']['native_launch_metadata']
        self.assertTrue(stamped['files'], 'the verified file list stays in the stamp')
        self.assertNotIn('native_launch_metadata', row)
        # The run path still gets the full descriptor, untouched.
        from gachaops.assistants import prepare_assistant
        prepared = prepare_assistant(self.row)
        self.assertIn('native_launch_metadata', prepared)
        self.assertIn('installation_stamp', prepared)
        # Hashed evidence is unchanged: the stamp file list equals what
        # prepare recorded, so no verification semantics moved.
        self.assertEqual(stamped, prepared['native_launch_metadata'])


if __name__ == '__main__':
    unittest.main()
