from datetime import datetime, timedelta
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from gachaops import maaend
from gachaops.assistants import run_assistants


def frame(message, pid=123):
    stamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]
    return f'[{stamp}][INF][Px{pid}][Tx1]{message}'


def event(kind, identity, pid=123):
    return frame('[Utils/EventDispatcher.hpp][L65][notify] !!!OnEventNotify!!! [handle=true] '
                 f'[msg=Tasker.Task.{kind}] [details=' + json.dumps({'task_id': identity, 'entry': f'task-{identity}'}) + ']', pid)


def gui(message):
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S') + ' INFO  [App] ' + message


def gui_tagged(tag, message):
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S') + f' INFO  [{tag}] ' + message


def sink_event(status, task_id, entry=None, pid=123, extra=None, raw_details=None):
    # The agent client's TRC row for the same tasker event. The trailing
    # decorations real rows carry (for example [trans_arg=true]) are not
    # part of the contract and are deliberately absent here.
    stamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]
    if raw_details is None:
        details = json.dumps({'entry': f'task-{task_id}' if entry is None else entry,
                              'task_id': task_id, **(extra or {})})
    else:
        details = raw_details
    return (f'[{stamp}][TRC][Px{pid}][Tx1][AgentClient.cpp][L2893]'
            f'[MaaNS::AgentNS::ClientNS::AgentClient::tasker_event_sink] '
            f'[handle=true] [message=Tasker.Task.{status}] '
            f'[details_json={details}] ')


def cycle(failed=False):
    return [frame('[Logger] MAA Process Start'), event('Starting', 1), event('Succeeded', 1),
            event('Starting', 2), event('Failed' if failed else 'Succeeded', 2)], [
                gui_tagged('Task', '实例 全套日常: 任务已提交, task_ids: [1,2]'),
                gui('自动执行任务完成，关闭自身')]


class MaaEndTests(unittest.TestCase):
    def test_complete_batch_and_partial_failure(self):
        for failed in (False, True):
            frames, logs = cycle(failed)
            result = maaend.evaluate(frames, logs, 0, 123, '全套日常')
            self.assertEqual(result['status'], 'partial_failure' if failed else 'success')
            self.assertEqual(result['failed_applications'], ['task-2'] if failed else [])

    def test_missing_terminal_wrong_instance_and_interruption_never_succeed(self):
        frames, logs = cycle()
        for f, g, code in [(frames[:-1], logs, 0), (frames, logs[:-1], 0),
                           (frames, [], 0), (frames, logs + logs[:1], 0),
                           (frames, logs, None), (frames, [l.replace('全套日常', '其他实例') for l in logs], 0)]:
            self.assertEqual(maaend.evaluate(f, g, code, 123, '全套日常')['status'], 'completion_unconfirmed')
        self.assertEqual(maaend.evaluate(frames, logs, 1, 123, '全套日常')['status'], 'failed')
        with self.assertRaisesRegex(ValueError, 'not owned'):
            maaend.evaluate(frames, logs, 0, 456, '全套日常')
        # An exact repeat of a terminal row is the framework's own
        # multi-site logging (the real round writes the sink form twice):
        # same event, one event. A contradictory repeat is what raises.
        self.assertEqual(maaend.evaluate(frames + frames[-1:], logs, 0, 123, '全套日常')['status'],
                         'success')

    def test_snapshot_clear_rotation_and_old_log_isolation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            debug = root / 'debug';debug.mkdir()
            original = debug / 'maafw.log'
            original.write_text('old session\n', encoding='utf-8')
            output = root / 'run';output.mkdir()
            current = {'cwd': str(root), 'instance_name': '全套日常'}
            _, cursor = maaend.bind_execution(current, output)
            original.rename(debug / 'maafw.bak.fixture.log')
            frames, logs = cycle(True)
            original.write_text('\n'.join(frames) + '\n', encoding='utf-8')
            (debug / '2026-10-01-1.log').write_text('\n'.join(logs) + '\n', encoding='utf-8')
            owned = [{'pid': 123, 'in_owned_job': True}]
            self.assertEqual(maaend.observe(cursor, 0, 123, owned)['status'], 'partial_failure')
            self.assertEqual(maaend.observe(cursor, 0, 123, [])['status'], 'completion_unconfirmed')
            original.write_text('\n'.join(l.replace(l[1:24], '2000-01-01 00:00:00.000') for l in frames) + '\n', encoding='utf-8')
            self.assertEqual(maaend.observe(cursor, 0, 123, owned)['status'], 'completion_unconfirmed')

    def test_selected_gui_tasks_stay_opaque_and_mxu_dispatch(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'config').mkdir();(root / 'maafw').mkdir()
            (root / 'maafw/MaaFramework.dll').write_bytes(b'fixture')
            (root / 'MaaEnd.exe').write_bytes(b'--autostart --instance --quit-after-run')
            (root / 'interface.json').write_text(json.dumps({'version': 'fixture'}))
            game = root / 'Endfield.exe';game.write_bytes(b'fixture')
            config = {'lastActiveInstanceId': 'daily', 'instances': [
                {'id': 'daily', 'name': '全套日常', 'controllerName': 'Win32-Front',
                 'tasks': 'opaque data belonging to native GUI',
                 'preActions': [{'enabled': True, 'program': str(game), 'useCmd': False}]}]}
            path = root / 'config/mxu-MaaEnd.json'
            path.write_text(json.dumps(config), encoding='utf-8')
            original = path.read_bytes()
            row = {'id': 'endfield', 'adapter': 'maa-end', 'installation_root': str(root), 'enabled': True}
            with patch('gachaops.maaend.elevation_report', return_value={'elevated': True}), \
                 patch('gachaops.maaend.desktop_report', return_value={'status': 'observed_available'}), \
                 patch('gachaops.maaend.find_matching_processes', return_value={'status': 'observed', 'matches': []}):
                current = maaend.prepare(row)
                self.assertEqual(current['argv_candidate'][-4:], ['--autostart', '--instance', '全套日常', '--quit-after-run'])
                self.assertEqual(current['blockers'], [])
                self.assertEqual(path.read_bytes(), original)
                with patch('gachaops.assistants.windows_available', return_value=True), \
                     patch('gachaops.assistants.run_prepared', return_value=({'status': 'success', 'cleanup_verified': True}, root)) as launch:
                    run_assistants({'assistants': [row]}, root / 'runs', root / 'state', progress=lambda _: None)
                    self.assertIs(launch.call_args.kwargs['completion_observer'], maaend.observe)
                config['instances'].append(dict(config['instances'][0], id='other'))
                path.write_text(json.dumps(config), encoding='utf-8')
                with self.assertRaisesRegex(ValueError, 'duplicate'):
                    maaend.prepare(row)

    def test_shared_log_accepts_only_owned_installation_agents(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'debug').mkdir()
            output = root / 'run'; output.mkdir()
            _, cursor = maaend.bind_execution({'cwd': str(root), 'instance_name': '全套日常'}, output)
            frames, logs = cycle(True)
            native = root / 'debug/maafw.log'
            shared = [frame('[Logger] MAA Process Start', 456), event('Succeeded', 99, 456)]
            native.write_text('\n'.join(frames + shared) + '\n', encoding='utf-8')
            (root / 'debug/2026-10-01-1.log').write_text('\n'.join(logs) + '\n', encoding='utf-8')
            owner = {'pid': 123, 'in_owned_job': True}
            agent = {'pid': 456, 'in_owned_job': True,
                     'image': str(root / 'agent/go-service.exe'),
                     'creation_ticks': int((datetime.now().timestamp() - 10 + 11_644_473_600) * 10_000_000)}
            result = maaend.observe(cursor, 0, 123, [owner, agent])
            self.assertEqual(result['status'], 'partial_failure')
            self.assertEqual(result['task_statuses'], {'1': 'Succeeded', '2': 'Failed'})
            self.assertEqual(result['auxiliary_log_writers'], [agent])
            for changes in ({'in_owned_job': False}, {'pid': 789},
                            {'image': str(root / 'elsewhere/go-service.exe')},
                            {'creation_ticks': None},
                            {'creation_ticks': agent['creation_ticks'] + 300_000_000}):
                self.assertEqual(maaend.observe(cursor, 0, 123, [owner, dict(agent, **changes)])['status'],
                                 'completion_unconfirmed')
            # An agent terminal callback cannot substitute for the root's one.
            native.write_text('\n'.join(frames[:-1] + [event('Failed', 2, 456)]) + '\n', encoding='utf-8')
            self.assertEqual(maaend.observe(cursor, 0, 123, [owner, agent])['status'], 'completion_unconfirmed')
            # An agent initialization cannot establish root initialization.
            native.write_text('\n'.join(frames[1:] + shared) + '\n', encoding='utf-8')
            self.assertEqual(maaend.observe(cursor, 0, 123, [owner, agent])['status'], 'completion_unconfirmed')


class MaaEndCallbackFormTests(unittest.TestCase):
    """The live-log row shapes (issue #31) and their review round: TRC sink
    rows are callbacks, both forms count once, disagreements between the
    forms block, and unreadable details never read as "not a callback"."""

    def test_task_event_raises_on_a_row_it_cannot_read(self):
        # A row that matches a callback form but whose braced details do
        # not parse is corruption of critical evidence: raise, so the round
        # reads as unconfirmed instead of silently skipping the row. A row
        # that does not even match a callback form stays "not a callback".
        for raw in ('{"task_id": 1,}', '{,}'):
            for row in (
                frame('[Utils/EventDispatcher.hpp][L65][notify] !!!OnEventNotify!!! [handle=true] '
                      f'[msg=Tasker.Task.Succeeded] [details={raw}]'),
                sink_event('Succeeded', 1, raw_details=raw),
            ):
                with self.subTest(raw=raw, form='sink' if 'details_json' in row else 'dispatcher'):
                    with self.assertRaisesRegex(ValueError, 'unreadable'):
                        maaend.task_event(row)
        for row in ('[2026-11-28 12:00:00.000][INF][Px123][Tx1][msg=Tasker.Task.Succeeded] [details=[]]',
                    '[2026-11-28 12:00:00.000][INF][Px123][Tx1] unrelated row'):
            with self.subTest(not_a_callback=row[-30:]):
                self.assertIsNone(maaend.task_event(row))

    def test_unreadable_details_block_the_round(self):
        frames = [frame('[Logger] MAA Process Start'), event('Starting', 1),
                  sink_event('Succeeded', 1, raw_details='{"task_id": 1,}')]
        logs = [gui_tagged('Task', '实例 全套日常: 任务已提交, task_ids: [1]'),
                gui('自动执行任务完成，关闭自身')]
        with self.assertRaisesRegex(ValueError, 'unreadable'):
            maaend.evaluate(frames, logs, 0, 123, '全套日常')

    def test_trc_sink_rows_alone_drive_the_judgment(self):
        frames = [frame('[Logger] MAA Process Start'),
                  sink_event('Starting', 1), sink_event('Succeeded', 1),
                  sink_event('Starting', 2), sink_event('Succeeded', 2)]
        logs = [gui_tagged('Task', '实例 全套日常: 任务已提交, task_ids: [1,2]'),
                gui('自动执行任务完成，关闭自身')]
        result = maaend.evaluate(frames, logs, 0, 123, '全套日常')
        self.assertEqual(result['status'], 'success')
        self.assertEqual(result['task_statuses'], {'1': 'Succeeded', '2': 'Succeeded'})

    def test_both_forms_of_one_terminal_count_once(self):
        # Each task's terminal arrives once per form (dispatcher + sink).
        frames = [frame('[Logger] MAA Process Start'), event('Starting', 1),
                  event('Succeeded', 1), sink_event('Succeeded', 1),
                  sink_event('Starting', 2), sink_event('Succeeded', 2),
                  event('Succeeded', 2)]
        logs = [gui_tagged('Task', '实例 全套日常: 任务已提交, task_ids: [1,2]'),
                gui('自动执行任务完成，关闭自身')]
        result = maaend.evaluate(frames, logs, 0, 123, '全套日常')
        self.assertEqual(result['status'], 'success')

    def test_same_form_repeats_are_the_real_shape_and_stay_one_event(self):
        # The real machine logs each terminal once by the dispatcher and
        # once per in-process agent client — the sink form legitimately
        # appears twice (observed on the real round). Copies of the same
        # event, in any form and any multiplicity, are one event; a
        # different event name for the same task is the duplicate that
        # blocks, in any form order.
        logs = [gui_tagged('Task', '实例 全套日常: 任务已提交, task_ids: [1]'),
                gui('自动执行任务完成，关闭自身')]
        healthy = [frame('[Logger] MAA Process Start'), event('Starting', 1),
                   event('Succeeded', 1), sink_event('Succeeded', 1),
                   sink_event('Succeeded', 1)]
        result = maaend.evaluate(healthy, logs, 0, 123, '全套日常')
        self.assertEqual(result['status'], 'success')
        self.assertEqual(result['task_statuses'], {'1': 'Succeeded'})
        for contradicting in (event('Failed', 1), sink_event('Failed', 1)):
            with self.subTest(contradiction='sink' if 'details_json' in contradicting else 'dispatcher'):
                frames = [frame('[Logger] MAA Process Start'), event('Starting', 1),
                          event('Succeeded', 1), sink_event('Succeeded', 1), contradicting]
                with self.assertRaisesRegex(ValueError, 'duplicate'):
                    maaend.evaluate(frames, logs, 0, 123, '全套日常')

    def test_cross_form_disagreement_about_the_task_blocks(self):
        base = [frame('[Logger] MAA Process Start'), event('Starting', 1)]
        logs = [gui_tagged('Task', '实例 全套日常: 任务已提交, task_ids: [1]'),
                gui('自动执行任务完成，关闭自身')]

        def dispatcher_terminal(extra):
            payload = dict({'task_id': 1, 'entry': 'task-1'}, **extra)
            return frame('[Utils/EventDispatcher.hpp][L65][notify] !!!OnEventNotify!!! [handle=true] '
                         f'[msg=Tasker.Task.Succeeded] [details=' + json.dumps(payload) + ']')

        # The hash is the task identity the two log forms share: a
        # contradiction there means the rows describe different tasks.
        with self.assertRaisesRegex(ValueError, 'disagree'):
            maaend.evaluate(base + [dispatcher_terminal({'hash': 'b' * 16}),
                                    sink_event('Succeeded', 1, extra={'hash': 'a' * 16})],
                            logs, 0, 123, '全套日常')
        # The entry spelling and the per-callback uuid legitimately differ
        # between the two logging sites on a real machine (observed on the
        # real force-stop round, where every other field matched): they are
        # not a disagreement. Identity fields present on only one side are
        # not a disagreement either.
        result = maaend.evaluate(base + [event('Succeeded', 1),
                                         sink_event('Succeeded', 1, entry='other-entry',
                                                    extra={'uuid': 'different'})],
                                 logs, 0, 123, '全套日常')
        self.assertEqual(result['status'], 'success')
        result = maaend.evaluate(base + [dispatcher_terminal({'hash': 'a' * 16}),
                                         sink_event('Succeeded', 1, extra={'hash': 'a' * 16})],
                                 logs, 0, 123, '全套日常')
        self.assertEqual(result['status'], 'success')

    def test_sink_row_with_invalid_task_identity_blocks(self):
        frames = [frame('[Logger] MAA Process Start'), event('Starting', 1),
                  sink_event('Succeeded', 1, raw_details='{"task_id": "one", "entry": "task-1"}')]
        logs = [gui_tagged('Task', '实例 全套日常: 任务已提交, task_ids: [1]'),
                gui('自动执行任务完成，关闭自身')]
        with self.assertRaisesRegex(ValueError, 'identity'):
            maaend.evaluate(frames, logs, 0, 123, '全套日常')

    def test_submission_payload_is_read_only_from_task_rows(self):
        # The submitted batch comes from the [Task] row. A row tagged
        # [MAA] or [App] that carries the very same submission payload is
        # not a second batch.
        logs = [gui_tagged('Task', '实例 全套日常: 任务已提交, task_ids: [1,2]'),
                gui_tagged('MAA', '实例 全套日常: 任务已提交, task_ids: [1,2]'),
                gui_tagged('App', '实例 全套日常: 任务已提交, task_ids: [1,2]'),
                gui('自动执行任务完成，关闭自身')]
        frames, _ = cycle()
        result = maaend.evaluate(frames, logs, 0, 123, '全套日常')
        self.assertEqual(result['status'], 'success')
        self.assertEqual(result['submitted_batches'], [[1, 2]])


class MaaEndInitMarkerTests(unittest.TestCase):
    """Rotation is a file-boundary fact, not a timestamp order: the root
    rewrites its init marker at the head of every rotated native log, so a
    second marker is a rotation only there. Any other second marker —
    whatever its timestamp says — stays an ambiguous re-initialization."""

    @staticmethod
    def split_cycle():
        frames, logs = cycle()
        return frames[:3], frames[3:], logs  # marker + task 1 | task 2

    def test_marker_at_the_head_of_a_rotated_file_is_rotation(self):
        first, second, logs = self.split_cycle()
        rotated = [frame('[Logger] MAA Process Start')] + second
        result = maaend.evaluate(first + rotated, logs, 0, 123, '全套日常',
                                 file_starts={0, len(first)})
        self.assertEqual(result['status'], 'success')

    def test_backwards_marker_mid_file_is_ambiguous_with_no_other_contradiction(self):
        # Only the backwards marker: no conflicting callback of any kind.
        frames, logs = cycle()
        backwards = (datetime.now() - timedelta(seconds=5)).strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]
        frames = frames + [f'[{backwards}][DBG][Px123][Tx1][Logger] MAA Process Start']
        with self.assertRaisesRegex(ValueError, 'ambiguous'):
            maaend.evaluate(frames, logs, 0, 123, '全套日常')

    def test_later_marker_mid_file_stays_ambiguous(self):
        # Clock rollback can make stale rows carry later timestamps; the
        # timestamp order alone must never admit a second marker.
        frames, logs = cycle()
        later = (datetime.now() + timedelta(seconds=5)).strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]
        frames = frames + [f'[{later}][DBG][Px123][Tx1][Logger] MAA Process Start']
        with self.assertRaisesRegex(ValueError, 'ambiguous'):
            maaend.evaluate(frames, logs, 0, 123, '全套日常')

    def test_foreign_pid_marker_is_refused(self):
        frames, logs = cycle()
        frames = frames + [frame('[Logger] MAA Process Start', 456)]
        with self.assertRaisesRegex(ValueError, 'not owned'):
            maaend.evaluate(frames, logs, 0, 123, '全套日常')
