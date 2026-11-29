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


def cancelled_event(identity, entry=None, pid=123):
    # Real force-stop rows (issue #30) arrive as a Succeeded event whose
    # details carry extra hash/uuid fields plus reason=cancelled.
    details = {'hash': '0123456789abcdef0123456789abcdef', 'uuid': 'fixture-uuid',
               'reason': 'cancelled', 'task_id': identity,
               'entry': f'task-{identity}' if entry is None else entry}
    return frame('[Utils/EventDispatcher.hpp][L65][notify] !!!OnEventNotify!!! [handle=true] '
                 f'[msg=Tasker.Task.Succeeded] [details=' + json.dumps(details) + ']', pid)


class MaaEndTests(unittest.TestCase):
    def test_complete_batch_and_partial_failure(self):
        for failed in (False, True):
            frames, logs = cycle(failed)
            result = maaend.evaluate(frames, logs, 0, 123, '全套日常')
            self.assertEqual(result['status'], 'partial_failure' if failed else 'success')
            self.assertEqual(result['failed_applications'], ['task-2'] if failed else [])

    def test_force_stopped_first_task_reports_abort_and_unstarted_tasks(self):
        frames = [frame('[Logger] MAA Process Start'), event('Starting', 1),
                  cancelled_event(1, entry='CombatSimulations')]
        logs = [gui_tagged('Task', '实例 全套日常: 任务已提交, task_ids: [%s]' % ','.join(map(str, range(1, 18)))),
                gui('自动执行任务完成，关闭自身')]
        result = maaend.evaluate(frames, logs, 0, 123, '全套日常')
        self.assertEqual(result['status'], 'completion_unconfirmed')
        self.assertEqual(result['task_statuses'], {'1': 'Cancelled'})
        self.assertEqual(result['aborted_applications'], ['CombatSimulations'])
        self.assertEqual(result['failed_applications'], [])
        self.assertTrue(result['cause_observed'])
        self.assertIn('CombatSimulations', result['reason'])
        self.assertIn('被助手中止', result['reason'])
        self.assertIn('16 个任务没有观察到开始回调', result['reason'])

    def test_cancelled_task_in_finished_batch_is_partial_failure(self):
        frames = [frame('[Logger] MAA Process Start'), event('Starting', 1),
                  cancelled_event(1), event('Starting', 2), event('Succeeded', 2)]
        logs = [gui_tagged('Task', '实例 全套日常: 任务已提交, task_ids: [1,2]'),
                gui('自动执行任务完成，关闭自身')]
        result = maaend.evaluate(frames, logs, 0, 123, '全套日常')
        self.assertEqual(result['status'], 'partial_failure')
        self.assertEqual(result['aborted_applications'], ['task-1'])
        self.assertEqual(result['failed_applications'], [])
        self.assertEqual(result['task_statuses'], {'1': 'Cancelled', '2': 'Succeeded'})

    def test_extra_callback_fields_do_not_break_the_judgment(self):
        details = {'hash': '0123456789abcdef0123456789abcdef', 'uuid': 'fixture-uuid',
                   'task_id': 1, 'entry': 'task-1'}
        frames = [frame('[Logger] MAA Process Start'), event('Starting', 1),
                  frame('[Utils/EventDispatcher.hpp][L65][notify] !!!OnEventNotify!!! [handle=true] '
                        '[msg=Tasker.Task.Succeeded] [details=' + json.dumps(details) + ']')]
        logs = [gui_tagged('Task', '实例 全套日常: 任务已提交, task_ids: [1]'),
                gui('自动执行任务完成，关闭自身')]
        result = maaend.evaluate(frames, logs, 0, 123, '全套日常')
        self.assertEqual(result['status'], 'success')
        self.assertEqual(result['aborted_applications'], [])

    def test_unconfirmed_reason_names_started_tasks_without_terminal_callbacks(self):
        frames = [frame('[Logger] MAA Process Start'), event('Starting', 1), event('Starting', 2)]
        logs = [gui_tagged('Task', '实例 全套日常: 任务已提交, task_ids: [1,2]'),
                gui('自动执行任务完成，关闭自身')]
        result = maaend.evaluate(frames, logs, 0, 123, '全套日常')
        self.assertEqual(result['status'], 'completion_unconfirmed')
        self.assertIn('2 个任务已开始但未收到结束回调', result['reason'])

    def test_unconfirmed_reason_notes_a_missing_quit_marker(self):
        frames, logs = cycle()
        result = maaend.evaluate(frames, logs[:-1], 0, 123, '全套日常')
        self.assertEqual(result['status'], 'completion_unconfirmed')
        self.assertIn('未观察到助手退出标记', result['reason'])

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
        # A row that carries the event marker but no readable details
        # envelope is a callback row gone bad, never "not a callback": an
        # empty list, an explicit null, missing braces or no details at
        # all each raise.
        for row in ('[2026-11-28 12:00:00.000][INF][Px123][Tx1][msg=Tasker.Task.Succeeded] [details=[]]',
                    '[2026-11-28 12:00:00.000][TRC][Px123][Tx1][sink] [message=Tasker.Task.Succeeded] [details_json=null]',
                    '[2026-11-28 12:00:00.000][INF][Px123][Tx1][msg=Tasker.Task.Succeeded] [details=task one]',
                    '[2026-11-28 12:00:00.000][INF][Px123][Tx1][msg=Tasker.Task.Succeeded]'):
            with self.subTest(marker_broken=row[59:]):
                with self.assertRaisesRegex(ValueError, 'unreadable'):
                    maaend.task_event(row)
        # Without the event marker a row is simply not a callback.
        self.assertIsNone(maaend.task_event('[2026-11-28 12:00:00.000][INF][Px123][Tx1] unrelated row'))

    def test_details_payload_is_located_by_decoding_not_by_brackets(self):
        # The payload runs to its true JSON end: strings containing ']',
        # arrays, nested objects and escaped characters are all legal in
        # both row forms; only a broken envelope after the payload raises.
        legal = [
            {'task_id': 1, 'entry': 'task[1]'},
            {'task_id': 1, 'extra': []},
            {'task_id': 1, 'nested': {'key': ['v]', '{']}},
            {'task_id': 1, 'escaped': 'quote\" brace} bracket]'},
        ]
        for payload in legal:
            for row in (
                frame('[Utils/EventDispatcher.hpp][L65][notify] !!!OnEventNotify!!! [handle=true] '
                      '[msg=Tasker.Task.Succeeded] [details=' + json.dumps(payload) + ']'),
                sink_event('Succeeded', 1, raw_details=json.dumps(payload)),
            ):
                with self.subTest(payload=payload, form='sink' if 'details_json' in row else 'dispatcher'):
                    name, details, form = maaend.task_event(row)
                    self.assertEqual(details, payload)
                    self.assertEqual(name, 'Succeeded')
        for row in ('[t][INF][Px1][msg=Tasker.Task.Succeeded] [details={"task_id": 1} garbage]',
                    '[t][TRC][Px1][message=Tasker.Task.Succeeded] [details_json={"task_id": 1} garbage] [x]',
                    '[t][INF][Px1][msg=Tasker.Task.Succeeded] [details={"task_id": 1}{"b": 2}]'):
            with self.subTest(broken_envelope=row[25:60]):
                with self.assertRaisesRegex(ValueError, 'unreadable'):
                    maaend.task_event(row)

    def test_null_hash_carries_no_identity_and_other_types_raise(self):
        # Convention: a missing OR null hash means the copy carries no
        # hash and does not participate in comparison, wherever it sits;
        # a string participates; any other type cannot be read as an
        # identity and blocks the round as an unreadable callback.
        base = [frame('[Logger] MAA Process Start'), event('Starting', 1)]
        logs = [gui_tagged('Task', '实例 全套日常: 任务已提交, task_ids: [1]'),
                gui('自动执行任务完成，关闭自身')]

        def dispatcher_terminal(extra):
            payload = dict({'task_id': 1, 'entry': 'task-1'}, **extra)
            return frame('[Utils/EventDispatcher.hpp][L65][notify] !!!OnEventNotify!!! [handle=true] '
                         f'[msg=Tasker.Task.Succeeded] [details=' + json.dumps(payload) + ']')

        null_dispatch = dispatcher_terminal({'hash': None})
        hash_a_sink = sink_event('Succeeded', 1, extra={'hash': 'a' * 16})
        hash_a_dispatch = dispatcher_terminal({'hash': 'a' * 16})
        for name, terminals in {
            'null first': [null_dispatch, hash_a_sink, hash_a_dispatch],
            'null middle': [hash_a_dispatch, null_dispatch, hash_a_sink],
            'null last': [hash_a_dispatch, hash_a_sink, null_dispatch],
        }.items():
            with self.subTest(position=name):
                result = maaend.evaluate(base + terminals, logs, 0, 123, '全套日常')
                self.assertEqual(result['status'], 'success')
        for bad in (5, [], {}, True):
            with self.subTest(hash_type=type(bad).__name__):
                with self.assertRaisesRegex(ValueError, 'unreadable'):
                    maaend.evaluate(base + [dispatcher_terminal({'hash': bad})], logs, 0, 123, '全套日常')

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

    def test_hash_reference_accumulates_and_compares_every_copy(self):
        # The first copy that carries a hash becomes the reference, and
        # every later copy of the same event compares against it — even
        # when hash-less copies sit between them, first, middle or last.
        base = [frame('[Logger] MAA Process Start'), event('Starting', 1)]
        logs = [gui_tagged('Task', '实例 全套日常: 任务已提交, task_ids: [1]'),
                gui('自动执行任务完成，关闭自身')]

        def dispatcher_terminal(extra):
            payload = dict({'task_id': 1, 'entry': 'task-1'}, **extra)
            return frame('[Utils/EventDispatcher.hpp][L65][notify] !!!OnEventNotify!!! [handle=true] '
                         f'[msg=Tasker.Task.Succeeded] [details=' + json.dumps(payload) + ']')

        without_hash = event('Succeeded', 1)
        hash_a_sink = sink_event('Succeeded', 1, extra={'hash': 'a' * 16})
        hash_a_dispatcher = dispatcher_terminal({'hash': 'a' * 16})
        hash_b_sink = sink_event('Succeeded', 1, extra={'hash': 'b' * 16})
        for name, terminals in {
            'missing first': [without_hash, hash_a_sink, hash_a_dispatcher],
            'missing middle': [hash_a_dispatcher, without_hash, hash_a_sink],
            'missing last': [hash_a_dispatcher, hash_a_sink, without_hash],
        }.items():
            with self.subTest(position=name):
                result = maaend.evaluate(base + terminals, logs, 0, 123, '全套日常')
                self.assertEqual(result['status'], 'success')
        for name, terminals in {
            'missing first': [without_hash, hash_a_sink, hash_b_sink],
            'missing middle': [hash_a_dispatcher, without_hash, hash_b_sink],
        }.items():
            with self.subTest(contradiction=name):
                with self.assertRaisesRegex(ValueError, 'disagree'):
                    maaend.evaluate(base + terminals, logs, 0, 123, '全套日常')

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
        # The judgment deliberately keys identity on the hash alone: all
        # root-writer copies of one event were field-equal in the observed
        # round, but entry and uuid are not compared (and reason is left
        # for the merged #30 cancellation logic to judge). Fields present
        # on only one side are not a disagreement either.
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


class MaaEndPhysicalRotationTests(unittest.TestCase):
    """Rotation boundaries are physical file heads, not append positions:
    only a file that did not exist (or was empty) when the cursor was
    bound opens a rotation boundary at its head. A grown tail of an
    existing file is ordinary continuation, and a marker there stays an
    ambiguous re-initialization."""

    def test_grown_tail_of_an_existing_file_is_not_a_rotation_boundary(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            debug = root / 'debug'; debug.mkdir()
            native = debug / 'maafw.log'
            # The file already exists with content at bind time, so the
            # run's rows land in a grown tail — not a fresh file.
            native.write_text('old session\n', encoding='utf-8')
            (root / 'run').mkdir()
            _, cursor = maaend.bind_execution({'cwd': str(root), 'instance_name': '全套日常'},
                                              root / 'run')
            frames, logs = cycle()
            (debug / '2026-10-01-1.log').write_text('\n'.join(logs) + '\n', encoding='utf-8')
            with native.open('a', encoding='utf-8') as stream:
                stream.write('\n'.join(frames) + '\n')
                later = (datetime.now() + timedelta(seconds=1)).strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]
                stream.write(f'[{later}][DBG][Px123][Tx1][Logger] MAA Process Start\n')
            result = maaend.observe(cursor, 0, 123, [{'pid': 123, 'in_owned_job': True}])
            self.assertEqual(result['status'], 'completion_unconfirmed')
            self.assertIn('ambiguous', result.get('reason', ''))

    def test_marker_at_the_head_of_a_grown_tail_is_not_rotation_either(self):
        # The tail's first line being a marker must not read as a file
        # head: an existing file that grows is continuation. The second
        # marker sits exactly at the head of the appended segment.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            debug = root / 'debug'; debug.mkdir()
            existing = debug / 'maafw.log'
            existing.write_text('old session\n', encoding='utf-8')
            (root / 'run').mkdir()
            _, cursor = maaend.bind_execution({'cwd': str(root), 'instance_name': '全套日常'},
                                              root / 'run')
            frames, logs = cycle()
            # A fresh rotated file first (legitimate marker at its head)…
            (debug / 'maafw.bak.fixture.log').write_text('\n'.join(frames[:3]) + '\n', encoding='utf-8')
            # …and the existing file's tail begins with another marker.
            with existing.open('a', encoding='utf-8') as stream:
                later = (datetime.now() + timedelta(seconds=1)).strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]
                stream.write(f'[{later}][DBG][Px123][Tx1][Logger] MAA Process Start\n')
                stream.write('\n'.join(frames[3:]) + '\n')
            (debug / '2026-10-01-1.log').write_text('\n'.join(logs) + '\n', encoding='utf-8')
            result = maaend.observe(cursor, 0, 123, [{'pid': 123, 'in_owned_job': True}])
            self.assertEqual(result['status'], 'completion_unconfirmed')
            self.assertIn('ambiguous', result.get('reason', ''))

    def test_observe_hands_the_rotation_boundaries_to_evaluate(self):
        # The observer must forward the physical boundaries; deleting the
        # pass-through once survived the whole suite.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            debug = root / 'debug'; debug.mkdir()
            (root / 'run').mkdir()
            _, cursor = maaend.bind_execution({'cwd': str(root), 'instance_name': '全套日常'},
                                              root / 'run')
            # Both native files are new since the bind: each opens a
            # physical boundary at its head, and the fresh marker in the
            # second file is a rotation.
            frames, logs = cycle()
            (debug / 'maafw.bak.fixture.log').write_text('\n'.join(frames) + '\n', encoding='utf-8')
            later = (datetime.now() + timedelta(seconds=1)).strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]
            fresh = [f'[{later}][DBG][Px123][Tx1][Logger] MAA Process Start',
                     event('Starting', 3), event('Succeeded', 3)]
            (debug / 'maafw.log').write_text('\n'.join(fresh) + '\n', encoding='utf-8')
            (debug / '2026-10-01-1.log').write_text(
                '\n'.join(l.replace('task_ids: [1,2]', 'task_ids: [1,2,3]') for l in logs) + '\n',
                encoding='utf-8')
            captured = {}
            real_evaluate = maaend.evaluate

            def spy(frame_lines, gui_lines, exit_code, root_pid, instance, file_starts=()):
                captured['file_starts'] = set(file_starts)
                return real_evaluate(frame_lines, gui_lines, exit_code, root_pid, instance,
                                     file_starts)

            with patch.object(maaend, 'evaluate', spy):
                result = maaend.observe(cursor, 0, 123, [{'pid': 123, 'in_owned_job': True}])
            self.assertEqual(result['status'], 'success')
            self.assertEqual(captured['file_starts'], {0, len(frames)})

    def test_observed_flag_never_attaches_to_decided_outcomes(self):
        # The flag marks a task-level cause for an UNCONFIRMED round only;
        # decided outcomes (success, partial_failure, failed) never carry
        # it, whatever their reasons.
        for failed in (False, True):
            frames, logs = cycle(failed)
            result = maaend.evaluate(frames, logs, 0, 123, '全套日常')
            self.assertEqual(result['status'], 'partial_failure' if failed else 'success')
            self.assertNotIn('cause_observed', result)
        frames, logs = cycle()
        result = maaend.evaluate(frames, logs, 1, 123, '全套日常')
        self.assertEqual(result['status'], 'failed')
        self.assertNotIn('cause_observed', result)

    def test_unconfirmed_reason_covers_every_evidence_gap(self):
        # Whatever makes the round unconfirmed must appear in the reason:
        # the review round showed the flag set while the reason named only
        # the successes, hiding the canned guidance without explaining
        # anything.
        frames, logs = cycle()
        # A terminal without its Starting callback: the reviewer's case.
        gap = [f for f in frames if not (f'[details=' in f and 'Task.Starting' in f
                                         and '"task_id": 1' in f)]
        result = maaend.evaluate(gap, logs, 0, 123, '全套日常')
        self.assertEqual(result['status'], 'completion_unconfirmed')
        self.assertIn('1 个任务已结束但没有观察到开始回调（编号 1）', result['reason'])
        self.assertTrue(result['cause_observed'])
        # No framework initialization marker at all.
        result = maaend.evaluate(frames[1:], logs, 0, 123, '全套日常')
        self.assertEqual(result['status'], 'completion_unconfirmed')
        self.assertIn('未观察到框架初始化标记', result['reason'])
        self.assertTrue(result['cause_observed'])
        # Callbacks outside the submitted batch are part of the cause.
        result = maaend.evaluate(frames + [event('Starting', 3)], logs, 0, 123, '全套日常')
        self.assertEqual(result['status'], 'completion_unconfirmed')
        self.assertIn('名单之外观察到开始回调（编号 3）', result['reason'])
        result = maaend.evaluate(frames + [event('Succeeded', 99)], logs, 0, 123, '全套日常')
        self.assertEqual(result['status'], 'completion_unconfirmed')
        self.assertIn('名单之外观察到结束回调（编号 99）', result['reason'])
        # A missing exit code is named too.
        result = maaend.evaluate(frames, logs, None, 123, '全套日常')
        self.assertEqual(result['status'], 'completion_unconfirmed')
        self.assertIn('未观察到进程退出码', result['reason'])


class MaaEndCancelledMergeTests(unittest.TestCase):
    """The #30 cancellation outcome on the #31 multi-copy reality: every
    copy of one event must agree about the outcome — plain success and
    force-stop never merge — and consistent cancellations dedup like any
    other event, in any form and multiplicity."""

    @staticmethod
    def logs_for(ids):
        return [gui_tagged('Task', f'实例 全套日常: 任务已提交, task_ids: {json.dumps(ids)}'),
                gui('自动执行任务完成，关闭自身')]

    def test_consistent_cancellation_across_forms_is_one_aborted_event(self):
        frames = [frame('[Logger] MAA Process Start'), event('Starting', 1),
                  cancelled_event(1),
                  sink_event('Succeeded', 1, extra={'reason': 'cancelled'}),
                  sink_event('Succeeded', 1, extra={'reason': 'cancelled'}),
                  event('Starting', 2), event('Succeeded', 2)]
        result = maaend.evaluate(frames, self.logs_for([1, 2]), 0, 123, '全套日常')
        self.assertEqual(result['status'], 'partial_failure')
        self.assertEqual(result['aborted_applications'], ['task-1'])
        self.assertEqual(result['failed_applications'], [])
        self.assertEqual(result['task_statuses'], {'1': 'Cancelled', '2': 'Succeeded'})

    def test_plain_success_and_cancelled_copies_of_one_event_conflict(self):
        for second in (cancelled_event(1), sink_event('Succeeded', 1, extra={'reason': 'cancelled'})):
            with self.subTest(copy='sink' if 'details_json' in second else 'dispatcher'):
                for order in ((event('Succeeded', 1), second), (second, event('Succeeded', 1))):
                    with self.subTest(cancelled_first=order[0] is second):
                        frames = [frame('[Logger] MAA Process Start'), event('Starting', 1), *order]
                        with self.assertRaisesRegex(ValueError, 'duplicate'):
                            maaend.evaluate(frames, self.logs_for([1]), 0, 123, '全套日常')

    def test_same_form_repeated_cancellation_counts_once(self):
        frames = [frame('[Logger] MAA Process Start'), event('Starting', 1),
                  cancelled_event(1), cancelled_event(1), cancelled_event(1)]
        result = maaend.evaluate(frames, self.logs_for([1]), 0, 123, '全套日常')
        self.assertEqual(result['status'], 'partial_failure')
        self.assertEqual(result['aborted_applications'], ['task-1'])
        self.assertEqual(result['task_statuses'], {'1': 'Cancelled'})

    def test_failed_with_cancelled_reason_stays_a_failure(self):
        failed_cancelled = frame('[Utils/EventDispatcher.hpp][L65][notify] !!!OnEventNotify!!! '
                                 '[handle=true] [msg=Tasker.Task.Failed] [details='
                                 + json.dumps({'task_id': 1, 'entry': 'task-1',
                                               'reason': 'cancelled'}) + ']')
        frames = [frame('[Logger] MAA Process Start'), event('Starting', 1), failed_cancelled,
                  event('Starting', 2), event('Succeeded', 2)]
        result = maaend.evaluate(frames, self.logs_for([1, 2]), 0, 123, '全套日常')
        self.assertEqual(result['status'], 'partial_failure')
        self.assertEqual(result['failed_applications'], ['task-1'])
        self.assertEqual(result['aborted_applications'], [])
        self.assertEqual(result['task_statuses'], {'1': 'Failed', '2': 'Succeeded'})
