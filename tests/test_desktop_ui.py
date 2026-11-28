"""Optional Qt regression checks; only temporary configuration and reports are used."""
import importlib.util
import json
import math
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch


def write_registry(root, adapters, revision=1):
    """Pre-seed a valid global registration library under a test data root."""
    from gachaops.registry import empty_registry
    document = empty_registry()
    document['revision'] = revision
    document['assistants'].update(adapters)
    path = root / 'config' / 'assistant-registry.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding='utf-8')
    return document


@unittest.skipUnless(importlib.util.find_spec('PySide6'), 'optional desktop dependencies unavailable')
class DesktopUiTests(unittest.TestCase):
    def _registration_case(self, exercise):
        from PySide6.QtWidgets import QApplication
        from gachaops import desktop
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            def invoke(window):
                window.timer.stop(); window.recheck_timer.stop()
                exercise(window, root)
                self.assertIsNone(window.process)
                window.close()
            with patch.object(desktop, 'workspace_root', return_value=root), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': True}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', invoke, create=True), \
                 patch.object(QApplication, 'exec', return_value=0), patch('sys.argv', ['desktop-test']):
                self.assertEqual(desktop.main(), 0)
        self._release_qt()

    def test_registration_save_cancel_buttons_are_chinese_and_keep_standard_roles(self):
        from PySide6.QtWidgets import QDialog, QDialogButtonBox
        def exercise(window, root):
            before = Path(window.profiles.currentData()).read_bytes()
            def cancel(dialog):
                buttons = dialog.findChild(QDialogButtonBox)
                save = buttons.button(QDialogButtonBox.StandardButton.Save)
                cancel = buttons.button(QDialogButtonBox.StandardButton.Cancel)
                self.assertEqual(save.text(), '保存')
                self.assertEqual(cancel.text(), '取消')
                self.assertEqual(buttons.buttonRole(save), QDialogButtonBox.ButtonRole.AcceptRole)
                self.assertEqual(buttons.buttonRole(cancel), QDialogButtonBox.ButtonRole.RejectRole)
                return QDialog.DialogCode.Rejected
            with patch.object(QDialog, 'exec', cancel):
                window.register_assistant(window.data['assistants'][0]['id'])
            self.assertEqual(Path(window.profiles.currentData()).read_bytes(), before)
        self._registration_case(exercise)

    def test_profile_rename_preserves_unsaved_order_selection_and_timeouts(self):
        from copy import deepcopy
        from PySide6.QtWidgets import QApplication
        from gachaops import desktop
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            def exercise(window):
                window.timer.stop(); window.recheck_timer.stop()
                before_disk = Path(window.profiles.currentData()).read_bytes()
                window.data['assistants'].reverse()
                window.data['assistants'][0]['timeout_seconds'] = 2400
                window.selected_ids = [window.data['assistants'][0]['id']]
                window.render()
                window.selection()
                expected_data = deepcopy(window.data)
                expected_selection = window.selected_ids[:]
                window.rename_profile_named('只改名称')
                self.assertEqual(window.data, expected_data)
                self.assertEqual(window.selected_ids, expected_selection)
                self.assertEqual(Path(window.profiles.currentData()).read_bytes(), before_disk)
                self.assertEqual(window.profile_names[window.profiles.currentData()], '只改名称')
                self.assertIn('自定义', window.profiles.currentText())
                window.close()
            with patch.object(desktop, 'workspace_root', return_value=root), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': True}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', exercise, create=True), \
                 patch.object(QApplication, 'exec', return_value=0), patch('sys.argv', ['desktop-test']):
                self.assertEqual(desktop.main(), 0)
        self._release_qt()

    def test_rename_prompt_prefills_stored_name_not_transient_combo_label(self):
        from PySide6.QtWidgets import QApplication, QInputDialog
        from gachaops import desktop
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            def exercise(window):
                window.timer.stop(); window.recheck_timer.stop()
                window.create_profile_named('存储名称')
                selected = window.profiles.currentData()
                window.profiles.setItemText(window.profiles.currentIndex(), '自定义 · 已选 2 项')
                with patch.object(QInputDialog, 'getText', return_value=('存储名称', True)) as ask:
                    window.prompt_rename_profile()
                self.assertEqual(ask.call_args.kwargs['text'], '存储名称')
                self.assertEqual(window.profile_names[selected], '存储名称')
                window.close()
            with patch.object(desktop, 'workspace_root', return_value=root), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': True}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', exercise, create=True), \
                 patch.object(QApplication, 'exec', return_value=0), patch('sys.argv', ['desktop-test']):
                self.assertEqual(desktop.main(), 0)
        self._release_qt()

    def test_profile_deletion_requires_named_permanent_confirmation_and_cancel_is_noop(self):
        from PySide6.QtWidgets import QApplication, QMessageBox
        from gachaops import desktop
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            def exercise(window):
                window.timer.stop(); window.recheck_timer.stop()
                window.create_profile_named('待删除组合')
                selected = window.profiles.currentData()
                before = Path(selected).read_bytes()
                window.profiles.setItemText(window.profiles.currentIndex(), '自定义 · 已选 0 项')
                with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.No) as ask:
                    window.prompt_delete_profile()
                    message = ask.call_args.args[2]
                    self.assertIn('待删除组合', message)
                    self.assertIn('不可恢复', message)
                    self.assertNotIn('移入备份', message)
                self.assertEqual(Path(selected).read_bytes(), before)
                with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes):
                    window.prompt_delete_profile()
                self.assertFalse(Path(selected).parent.exists())
                self.assertEqual(window.profiles.count(), 1)
                self.assertIsNone(window.process)
                window.close()
            with patch.object(desktop, 'workspace_root', return_value=root), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': True}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', exercise, create=True), \
                 patch.object(QApplication, 'exec', return_value=0), patch('sys.argv', ['desktop-test']):
                self.assertEqual(desktop.main(), 0)
        self._release_qt()

    def test_partial_profile_deletion_refreshes_list_and_warns_about_residue(self):
        from PySide6.QtWidgets import QMessageBox
        def exercise(window, root):
            window.create_profile_named('待删除')
            real_delete = window.profile_store.delete_profile
            def incomplete(identity):
                real_delete(identity)
                return {'cleanup_complete': False, 'residual_path': str(root / 'config/profiles/.deleting-fixture')}
            with patch.object(window.profile_store, 'delete_profile', side_effect=incomplete), \
                 patch.object(QMessageBox, 'warning') as warning:
                window.delete_current_profile()
                self.assertEqual(window.profiles.count(), 1)
                warning.assert_called_once()
                self.assertIn('未完全删除', warning.call_args.args[1])
                self.assertIn('.deleting-fixture', warning.call_args.args[2])
        self._registration_case(exercise)

    def setUp(self):
        # Public tests use generated pixels, never redistribution-unknown game art.
        from PySide6.QtGui import QImage, QColor
        from gachaops import desktop
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        for identity in desktop.NAMES:
            image = QImage(64, 64, QImage.Format.Format_ARGB32)
            image.fill(QColor('#2478bb'))
            self.assertTrue(image.save(str(root / (identity + '.png'))))
        icon_patch = patch.object(desktop, 'ICON_DIR', root)
        icon_patch.start(); self.addCleanup(icon_patch.stop)
        self.addCleanup(self._release_qt)

    def test_quarantine_locks_edits_and_routes_primary_to_recovery(self):
        from PySide6.QtWidgets import QApplication
        from gachaops import desktop
        with tempfile.TemporaryDirectory() as temp:
            def exercise(window):
                window.timer.stop(); window.recheck_timer.stop()
                with patch.object(window, 'needs_recovery', return_value=True):
                    window.set_view('all'); window.refresh_controls()
                    for control in (window.choose, window.save_button, window.new_profile,
                                    window.rename_profile, window.delete_profile,
                                    window.repeat_input, window.recheck):
                        self.assertFalse(control.isEnabled())
                    self.assertTrue(window.table.isEnabled())
                    self.assertTrue(window.start.isEnabled())
                    self.assertEqual(window.start.text(), '以管理员身份重开并恢复')
                    self.assertTrue(window.recovery_button.isHidden())
                    for index in range(window.table.rowCount()):
                        for column in (0, 2, 3, 5):
                            self.assertFalse(window.table.cellWidget(index, column).isEnabled())
                    with patch.object(window, 'elevate') as elevate:
                        window.start.click()
                        elevate.assert_called_once_with()
                    if os.name == 'nt':
                        # Recovery elevation must also work with an unreadable preset.
                        with patch.object(window, 'selection', side_effect=ValueError('bad preset')), \
                             patch.object(desktop.ctypes.windll.shell32, 'ShellExecuteW', return_value=5) as shell:
                            window.elevate()
                            self.assertIn('--recover', shell.call_args.args[3])
                            self.assertIn('--data-root', shell.call_args.args[3])
                            self.assertNotIn('--config', shell.call_args.args[3])
                            self.assertIsNone(window.process)
                            self.assertFalse(window.choose.isEnabled())
                        with patch.object(desktop.ctypes.windll.shell32, 'ShellExecuteW', return_value=42) as shell:
                            window.elevate()
                            self.assertIn('--recover', shell.call_args.args[3])
                            self.assertIsNone(window.process)
                    count = window.profiles.count()
                    window.create_profile_named('禁止创建')
                    self.assertEqual(window.profiles.count(), count)
                window.refresh_controls()
                self.assertTrue(window.new_profile.isEnabled())
                self.assertNotEqual(window.start.text(), '以管理员身份重开并恢复')
                window.close()
            with patch.object(desktop, 'workspace_root', return_value=Path(temp)), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': False}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', exercise, create=True), \
                 patch.object(QApplication, 'exec', return_value=0), patch('sys.argv', ['desktop-test']):
                self.assertEqual(desktop.main(), 0)
        self._release_qt()

    def test_elevated_recover_flag_starts_recovery_without_running_assistants(self):
        from PySide6.QtCore import QProcess
        from PySide6.QtWidgets import QApplication
        from gachaops import desktop
        with tempfile.TemporaryDirectory() as temp:
            windows = []
            def exercise(window):
                window.timer.stop(); window.recheck_timer.stop()
                window.data = None
                windows.append(window)
            def event_loop(app):
                app.processEvents()
                window = windows[0]
                self.assertEqual(window.action, 'recover-assistants')
                self.assertIn('recover-assistants', window.process.arguments())
                self.assertNotIn('run-assistants', window.process.arguments())
                window.close()
                return 0
            with patch.object(desktop, 'workspace_root', return_value=Path(temp)), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': True}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', exercise, create=True), \
                 patch.object(QProcess, 'start', return_value=None), \
                 patch.object(QApplication, 'exec', event_loop), \
                 patch('sys.argv', ['desktop-test', '--recover']):
                self.assertEqual(desktop.main(), 0)
        self._release_qt()

    def test_clean_first_start_profiles_are_editable_without_starting_worker(self):
        from PySide6.QtWidgets import QApplication
        from gachaops import desktop
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            def exercise(window):
                window.timer.stop(); window.recheck_timer.stop()
                self.assertEqual(len(window.data['assistants']), 7)
                self.assertFalse(window.selected_ids)
                self.assertIsNone(window.process)
                self.assertFalse(window.start.isEnabled())
                window.create_profile_named('新组合')
                self.assertEqual(window.profiles.count(), 2)
                window.rename_profile_named('已改名')
                self.assertIn('已改名', window.profiles.currentText())
                window.delete_current_profile()
                self.assertEqual(window.profiles.count(), 1)
                self.assertIsNone(window.process)
                window.close()
            with patch.object(desktop, 'workspace_root', return_value=root), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': True}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', exercise, create=True), \
                 patch.object(QApplication, 'exec', return_value=0), patch('sys.argv', ['desktop-test']):
                self.assertEqual(desktop.main(), 0)
        self._release_qt()

    def test_each_catalog_adapter_has_registration_and_blocked_registration_never_disables(self):
        from PySide6.QtWidgets import QApplication, QPushButton, QDialog, QLineEdit
        from gachaops import desktop
        from gachaops.registration import RegistrationInspection
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            def exercise(window):
                window.timer.stop(); window.recheck_timer.stop(); window.set_view('all')
                for index, row in enumerate(window.data['assistants']):
                    button = window.table.cellWidget(index, 2).findChild(QPushButton)
                    self.assertIsNotNone(button, row['adapter'])
                    self.assertTrue(button.isEnabled())
                    def cancel(dialog):
                        from gachaops.adapter_catalog import get_adapter
                        for field in get_adapter(row['adapter']).registration_fields:
                            self.assertIsNotNone(dialog.findChild(QLineEdit, field))
                        return QDialog.DialogCode.Rejected
                    with patch.object(QDialog, 'exec', cancel): window.register_assistant(row['id'])
                self.assertEqual(window.registry['assistants'], {})  # every dialog was cancelled
                row = window.data['assistants'][0]
                window.set_selected(row['id'], True)
                inspection = RegistrationInspection(dict(row, installation_root=str(root)),
                    ('version_unsupported',), (), {})
                profile_path = Path(window.profiles.currentData())
                before = profile_path.read_bytes()
                window.commit_registration_inspection(inspection, window.registry['revision'])
                self.assertEqual(window.registry['revision'], 2)
                self.assertEqual(window.registry['assistants']['ok-ww'], {'installation_root': str(root)})
                on_disk = json.loads((root / 'config' / 'assistant-registry.json').read_text(encoding='utf-8-sig'))
                self.assertEqual(on_disk['assistants']['ok-ww'], {'installation_root': str(root)})
                # A blocked inspection still registers; it never disables the row
                # and never writes any profile.
                self.assertTrue(window.data['assistants'][0]['enabled'])
                self.assertEqual(profile_path.read_bytes(), before)
                self.assertIsNone(window.process)
                window.recheck_timer.stop()
                window.close()
            with patch.object(desktop, 'workspace_root', return_value=root), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': True}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', exercise, create=True), \
                 patch.object(QApplication, 'exec', return_value=0), patch('sys.argv', ['desktop-test']):
                self.assertEqual(desktop.main(), 0)
        self._release_qt()

    def test_manual_mode_only_for_supported_adapters_and_ww_persists(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtCore import QProcess
        from PySide6.QtWidgets import QApplication, QComboBox
        from gachaops import desktop
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve(); path = root / 'fixture.json'
            adapters = [('wuthering-waves', 'ok-ww'), ('endfield', 'maa-end'),
                        ('zzz', 'zzz-onedragon'), ('nte', 'ok-nte'), ('rail', 'march7'),
                        ('gf2', 'maa-gf2'), ('genshin', 'bettergi')]
            rows = [dict(id=identity, adapter=adapter, installation_root=str(root), enabled=True)
                    for identity, adapter in adapters]
            rows[2]['game_path'] = str(root / 'game.exe')
            path.write_text(json.dumps(dict(schema_version=1, assistants=rows)), encoding='utf-8')
            # The manual-start combo belongs to registered manual-capable adapters.
            write_registry(root, {'ok-ww': {'installation_root': str(root)},
                                  'maa-end': {'installation_root': str(root)}})
            def exercise(window):
                window.timer.stop(); window.recheck_timer.stop()
                controls = {}
                for row in window.data['assistants']:
                    cell = window.game_start_cell(row, False, '')
                    combo = cell.findChild(QComboBox, 'gameStartInput')
                    if row['id'] in {'wuthering-waves', 'endfield'}:
                        self.assertIsNotNone(combo, row['id'])
                        controls[row['id']] = (cell, combo)
                    else:
                        self.assertIsNone(combo, row['id'])
                        cell.deleteLater()
                combo = controls['wuthering-waves'][1]
                self.assertIn('自动启动', combo.toolTip())
                self.assertNotIn('MaaEnd', combo.toolTip())
                combo.setCurrentIndex(combo.findData('manual'))
                self.assertEqual(window.selection()['assistants'][0]['game_start'], 'manual')
                window.save_selection()
                saved = json.loads(Path(window.profiles.currentData()).read_text(encoding='utf-8-sig'))
                self.assertEqual(saved['schema_version'], 2)
                self.assertEqual(saved['assistants'][0]['game_start'], 'manual')
                # Unsupported adapters cannot be changed through the handler either.
                window.commit_game_start('nte', combo)
                self.assertNotEqual(window.data['assistants'][3].get('game_start'), 'manual')
                with patch.object(window, 'running', return_value=True):
                    locked = window.game_start_cell(window.data['assistants'][0], False, '')
                    self.assertIsNone(locked.findChild(QComboBox))
                    locked.deleteLater()
                with patch.object(window, 'busy', return_value=True):
                    combo.setCurrentIndex(combo.findData('assistant'))
                    self.assertEqual(window.data['assistants'][0]['game_start'], 'manual')
                for cell, _ in controls.values(): cell.deleteLater()
                window.recheck_timer.stop()
                window.close()
            with patch.object(desktop, 'workspace_root', return_value=root), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': True}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', exercise, create=True), \
                 patch.object(QProcess, 'start', return_value=None), \
                 patch.object(QApplication, 'exec', return_value=0), \
                 patch('sys.argv', ['desktop-test', '--config', str(path)]):
                self.assertEqual(desktop.main(), 0)
        self._release_qt()

    def test_endfield_start_mode_is_saved_and_locked_while_running(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtCore import QProcess
        from PySide6.QtWidgets import QApplication, QComboBox
        from gachaops import desktop
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve(); path = root / 'fixture.json'
            path.write_text(json.dumps(dict(schema_version=1, assistants=[dict(
                id='endfield', adapter='maa-end', installation_root=str(root), enabled=True)])))
            write_registry(root, {'maa-end': {'installation_root': str(root)}})
            def exercise(window):
                window.timer.stop(); window.recheck_timer.stop()
                combo = window.findChild(QComboBox, 'gameStartInput')
                self.assertIsNotNone(combo)
                combo.setCurrentIndex(combo.findData('manual'))
                self.assertEqual(window.selection()['assistants'][0]['game_start'], 'manual')
                window.save_selection()
                saved = json.loads((Path(window.profiles.currentData())).read_text(encoding='utf-8-sig'))
                self.assertEqual(saved['schema_version'], 2)
                self.assertEqual(saved['assistants'][0]['game_start'], 'manual')
                with patch.object(window, 'running', return_value=True):
                    cell = window.game_start_cell(window.data['assistants'][0], False, '')
                    self.assertIsNone(cell.findChild(QComboBox))
                    cell.deleteLater()
                window.recheck_timer.stop(); window.close()
            with patch.object(desktop, 'workspace_root', return_value=root), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': True}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', exercise, create=True), \
                 patch.object(QProcess, 'start', return_value=None), \
                 patch.object(QApplication, 'exec', return_value=0), \
                 patch('sys.argv', ['desktop-test', '--config', str(path)]):
                self.assertEqual(desktop.main(), 0)
        self._release_qt()

    def test_unknown_protocol_has_actionable_chinese_preflight_message(self):
        from gachaops.desktop import BLOCKER_TEXT
        message = BLOCKER_TEXT['native_command_protocol_unverified']
        self.assertIn('助手版本', message)
        self.assertIn('GachaOps', message)
    def test_recovery_entry_uses_worker_without_running_games_or_losing_report(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtCore import QProcess
        from PySide6.QtWidgets import QApplication, QMessageBox, QDialog, QPushButton
        from gachaops import desktop
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve(); path = root / 'fixture.json'
            path.write_text(json.dumps(dict(schema_version=1, assistants=[dict(
                id='one', adapter='ok-ww', installation_root=str(root), enabled=False)])), encoding='utf-8')
            (root / 'state').mkdir()
            (root / 'state/execution.json').write_text(json.dumps(dict(schema_version=1, run_id='run',
                phase='quarantined', cleanup_verified=False)))
            def exercise(window):
                window.timer.stop(); window.recheck_timer.stop()
                self.assertTrue(window.recovery_button.isHidden())
                self.assertEqual(window.start.text(), '检查并恢复运行资格')
                self.assertTrue(window.start.isEnabled())
                window.results={'one': dict(id='one', status='ownership_or_cleanup_unconfirmed')}
                buttons=[]
                with patch.object(QDialog, 'exec', lambda dialog: buttons.extend(
                    b.text() for b in dialog.findChildren(QPushButton))):
                    window.open_result_reason('one')
                self.assertNotIn('检查并恢复运行资格', buttons)
                old=root/'old-session'; old.mkdir(); window.session=old
                old_summary=old/'summary.json'; window.summary_path=old_summary
                window.start.click()
                self.assertEqual(window.action, 'recover-assistants')
                self.assertIn('recover-assistants', window.process.arguments())
                (window.session/'recovery.json').write_text(json.dumps(dict(status='recovered', message='核对通过')))
                with patch.object(QMessageBox, 'information') as info:
                    window.finished(0, QProcess.ExitStatus.NormalExit)
                    self.assertIn('核对通过', info.call_args.args[2])
                self.assertEqual(window.session, old); self.assertEqual(window.summary_path, old_summary)
                window.data = None  # Recovery must not depend on a loadable current preset.
                window.begin_recovery()
                self.assertEqual(window.action, 'recover-assistants')
                self.assertNotEqual(window.session, old)
                self.assertIn('recover-assistants', window.process.arguments())
                with patch.object(window, 'busy', return_value=True):
                    window.refresh_controls(); self.assertFalse(window.recovery_button.isEnabled())
                window.close()
            with patch.object(desktop, 'workspace_root', return_value=root), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': True}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', exercise, create=True), \
                 patch.object(QProcess, 'start', return_value=None), \
                 patch.object(QApplication, 'exec', return_value=0), \
                 patch('sys.argv', ['desktop-test', '--config', str(path)]):
                self.assertEqual(desktop.main(), 0)
        self._release_qt()

    @unittest.skipUnless(os.name == 'nt', 'Windows ShellExecute relaunch fixture')
    def test_elevation_relaunch_replaces_old_window_and_recovery_reuses_it(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        import ctypes
        from PySide6.QtCore import QProcess
        from PySide6.QtWidgets import QApplication
        from gachaops import desktop
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve(); path = root / 'fixture.json'
            path.write_text(json.dumps(dict(schema_version=1, assistants=[dict(
                id='one', adapter='ok-ww', installation_root=str(root), enabled=True)])), encoding='utf-8')
            launches = []
            def approve(hwnd, verb, executable, params, directory, show):
                launches.append((verb, params)); return 42
            class Running:
                def state(self): return QProcess.ProcessState.Running
            def exercise(window):
                window.timer.stop(); window.recheck_timer.stop(); window.show()
                # A cancelled UAC keeps this window and starts nothing.
                with patch.object(ctypes.windll.shell32, 'ShellExecuteW',
                                  lambda *arguments: 0):
                    window.begin_run()
                self.assertTrue(window.isVisible())
                self.assertIn('未打开', window.hint.text())
                self.assertEqual(launches, [])
                # While a run or check is active the relaunch is refused.
                window.process = Running()
                with patch.object(ctypes.windll.shell32, 'ShellExecuteW', approve):
                    window.begin_recovery()
                self.assertEqual(launches, [])
                window.process = None
                # An approved UAC hands over to the elevated replacement and
                # retires this window instead of leaving two instances behind.
                with patch.object(ctypes.windll.shell32, 'ShellExecuteW', approve):
                    window.begin_run()
                self.assertEqual([verb for verb, _ in launches], ['runas'])
                self.assertIn('--handoff', launches[0][1])
                self.assertIn('--data-root', launches[0][1])
                handoffs = list((root / 'runs').glob('gui-setup-*/handoff.json'))
                self.assertEqual(len(handoffs), 2)  # cancelled attempt + approved relaunch
                for handoff in handoffs:
                    document = json.loads(handoff.read_text(encoding='utf-8-sig'))
                    self.assertEqual(document['kind'], 'desktop_handoff')
                    self.assertEqual(document['draft']['assistants'][0]['adapter'], 'ok-ww')
                    self.assertNotIn('installation_root', document['draft']['assistants'][0])
                self.assertFalse(window.isVisible())
                # Recovery without elevation reuses the same one-key relaunch;
                # the recovering branch passes --recover and needs no handoff
                # snapshot (also with an unreadable preset, as on main).
                with patch.object(window, 'needs_recovery', return_value=True), \
                     patch.object(ctypes.windll.shell32, 'ShellExecuteW', approve):
                    window.begin_recovery()
                self.assertEqual([verb for verb, _ in launches], ['runas', 'runas'])
                self.assertIn('--recover', launches[1][1])
                self.assertNotIn('--config', launches[1][1])
                self.assertNotIn('--handoff', launches[1][1])
                self.assertIn('--data-root', launches[1][1])
                self.assertEqual(list((root / 'runs').glob('gui-setup-*/handoff.json')), handoffs)
                self.assertFalse(window.isVisible())
            with patch.object(desktop, 'workspace_root', return_value=root), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': False}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', exercise, create=True), \
                 patch.object(QApplication, 'exec', return_value=0), \
                 patch('sys.argv', ['desktop-test', '--config', str(path)]):
                self.assertEqual(desktop.main(), 0)
        self._release_qt()

    def test_repeat_control_snapshot_lock_and_active_retry(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtCore import QProcess
        from PySide6.QtWidgets import QApplication, QLabel
        from gachaops import desktop
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve(); path = root / 'fixture.json'
            path.write_text(json.dumps(dict(schema_version=1, assistants=[dict(
                id='one', adapter='ok-ww', installation_root=str(root), enabled=True)])), encoding='utf-8')
            write_registry(root, {'ok-ww': {'installation_root': str(root)}})
            def exercise(window):
                window.timer.stop(); window.recheck_timer.stop()
                self.assertEqual(window.repeat_input.value(), 0)
                window.repeat_input.setValue(2)
                window.save_selection()
                saved = json.loads((Path(window.profiles.currentData())).read_text(encoding='utf-8-sig'))
                self.assertEqual(saved['repeat_limit'], 2)
                window.begin('run-assistants')
                self.assertEqual(window.data['repeat_limit'], 2)
                snapshot = json.loads((window.session / 'assistants.json').read_text(encoding='utf-8'))
                self.assertEqual(snapshot['repeat_limit'], 2)
                chain = window.session / 'assistants-fixture'; chain.mkdir()
                node = chain / 'node-02'; node.mkdir()
                summary = dict(status='running', current_round=2, repeat_limit=2,
                    assistants=[dict(id='one', status='partial_failure', attempts=[dict(id='one',
                        status='partial_failure', round=1, completion={'errors': ['第一次失败']})])],
                    active_node_summary=str(node / 'summary.json'))
                (chain / 'summary.json').write_text(json.dumps(summary))
                (node / 'summary.json').write_text(json.dumps(dict(id='one', status='running')))
                with patch.object(window, 'running', return_value=True), patch.object(window, 'busy', return_value=True):
                    window.refresh_controls(); window.poll()
                    self.assertFalse(window.repeat_input.isEnabled())
                    self.assertEqual(window.results['one']['status'], 'running')
                    self.assertEqual(window.results['one']['attempts'][0]['round'], 1)
                    self.assertTrue(any(label.text() == '运行详情'
                        for label in window.table.cellWidget(0, 4).findChildren(QLabel)))
                    self.assertIn('第 2 / 3 轮', window.running_title.text())
                    window.request_stop()
                    self.assertTrue((window.session / 'stop.request').exists())
                summary.update(status='completed_with_failures', repeat_limit_reached=True)
                (chain / 'summary.json').write_text(json.dumps(summary))
                window.poll()
                self.assertIn('达到重复上限', window.running_title.text())
                self.assertFalse(window.repeat_summary.isHidden())
                self.assertIn('达到重复上限', window.repeat_summary.text())
                window.close()
            with patch.object(desktop, 'workspace_root', return_value=root), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': True}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', exercise, create=True), \
                 patch.object(QProcess, 'start', return_value=None), \
                 patch.object(QApplication, 'exec', return_value=0), \
                 patch('sys.argv', ['desktop-test', '--config', str(path)]):
                self.assertEqual(desktop.main(), 0)
        self._release_qt()

    def test_startup_failure_dialog_contains_worker_error(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtCore import QProcess
        from PySide6.QtWidgets import QApplication, QDialog, QPlainTextEdit
        from gachaops import desktop
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve(); path = root / 'fixture.json'
            path.write_text(json.dumps(dict(schema_version=1, assistants=[dict(
                id='fixture', adapter='ok-ww', installation_root=str(root), enabled=True)])), encoding='utf-8')
            session = root / 'session'; session.mkdir()
            raw = 'gachaops: previous execution has unverified cleanup; manual inspection required'
            (session / 'worker.log').write_text(raw + '\n', encoding='utf-8')
            from gachaops.recovery import save
            chain_path = root / 'runs/gui-old/assistants-old/summary.json'
            chain_path.parent.mkdir(parents=True)
            save(chain_path, dict(run_id='old-run', status='stopped_cleanup_unconfirmed', assistants=[
                dict(id='genshin', status='ownership_or_cleanup_unconfirmed', cleanup_verified=False)]))
            (root / 'state').mkdir()
            save(root / 'state/execution.json', dict(schema_version=1, run_id='old-run', phase='quarantined',
                cleanup_verified=False, chain_summary=str(chain_path)))
            def exercise(window):
                window.timer.stop(); window.recheck_timer.stop()
                window.session = session; window.action = 'run-assistants'; window.summary_path = None
                with patch.object(window, 'set_problems') as problems:
                    window.finished(2, QProcess.ExitStatus.NormalExit)
                    problem = problems.call_args.args[0][0]
                texts = []
                with patch.object(QDialog, 'exec', lambda dialog: texts.append(
                        dialog.findChild(QPlainTextEdit).toPlainText())):
                    window.open_result_reason(None, problem)
                self.assertIn('上一轮清理未确认', texts[0])
                self.assertIn('当前轮未启动', texts[0])
                self.assertIn(raw, texts[0])
                for instruction in ('原神', 'old-run', '管理员', '退出', '运行情况', '检查并恢复运行资格', '导出诊断包'):
                    self.assertIn(instruction, texts[0])
                self.assertNotIn('可能原因，并非已确认的诊断', texts[0])
                self.assertNotIn('请查看下方错误', texts[0])
                window.close()
            with patch.object(desktop, 'workspace_root', return_value=root), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': True}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', exercise, create=True), \
                 patch.object(QProcess, 'start', side_effect=AssertionError('no process launch')), \
                 patch.object(QApplication, 'exec', return_value=0), \
                 patch('sys.argv', ['desktop-test', '--config', str(path)]):
                self.assertEqual(desktop.main(), 0)
        self._release_qt()

    def test_execution_lock_occupation_shows_chinese_reason_and_keeps_raw_error(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtCore import QProcess
        from PySide6.QtWidgets import QApplication
        from gachaops import desktop
        from gachaops.execution_lock import BUSY_MESSAGE
        from test_m1 import contend_for_default_lock
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve(); path = root / 'fixture.json'
            path.write_text(json.dumps(dict(schema_version=1, assistants=[dict(
                id='fixture', adapter='ok-ww', installation_root=str(root), enabled=True)])), encoding='utf-8')
            session = root / 'session'; session.mkdir()
            # The line a user's second window actually produces, captured
            # from a real cross-process contention.
            raw = contend_for_default_lock().stderr.strip()
            (session / 'worker.log').write_text(raw + '\n', encoding='utf-8')

            def exercise(window):
                window.timer.stop(); window.recheck_timer.stop()
                window.session = session; window.action = 'run-assistants'; window.summary_path = None
                with patch.object(window, 'set_problems') as problems:
                    window.finished(2, QProcess.ExitStatus.NormalExit)
                    problem = problems.call_args.args[0][0]
                self.assertIn('另一个 GachaOps 正在运行', problem['detail'])
                self.assertNotIn(BUSY_MESSAGE, problem['detail'])
                self.assertIn(raw, problem.get('error', ''))
                # An unrelated failure keeps its reason untouched.
                (session / 'worker.log').write_text('gachaops: config file rejected\n', encoding='utf-8')
                with patch.object(window, 'set_problems') as problems:
                    window.finished(2, QProcess.ExitStatus.NormalExit)
                    unrelated = problems.call_args.args[0][0]
                self.assertNotIn('另一个 GachaOps 正在运行', unrelated['detail'])
                self.assertIn('当前轮未启动', unrelated['detail'])
                window.close()

            with patch.object(desktop, 'workspace_root', return_value=root), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': True}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', exercise, create=True), \
                 patch.object(QProcess, 'start', side_effect=AssertionError('no process launch')), \
                 patch.object(QApplication, 'exec', return_value=0), \
                 patch('sys.argv', ['desktop-test', '--config', str(path)]):
                self.assertEqual(desktop.main(), 0)
        self._release_qt()

    def test_run_confirm_timer_is_created_once_and_reused(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtCore import QProcess, QTimer
        from PySide6.QtWidgets import QApplication, QMessageBox
        from gachaops import desktop
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve(); path = root / 'fixture.json'
            path.write_text(json.dumps(dict(schema_version=1, assistants=[dict(
                id='fixture', adapter='ok-ww', installation_root=str(root), enabled=True,
                game_start='assistant')])), encoding='utf-8')
            write_registry(root, {'ok-ww': {'installation_root': str(root)}})

            def exercise(window, root):
                window.timer.stop(); window.recheck_timer.stop()
                # The window opens recovery-locked; release that so begin()
                # reaches the worker start and the deferred run-confirm
                # handoff. The enabled fixture row is selected on load.
                counts = []
                warnings = []
                with patch.object(QMessageBox, 'warning', side_effect=lambda *a: warnings.append(a)), \
                     patch.object(window, 'needs_recovery', return_value=False), \
                     patch.object(QProcess, 'start', lambda process: process.started.emit()), \
                     patch('gachaops.foreground.allow_foreground'):
                    for _ in range(3):
                        window.begin('run-assistants')
                        counts.append(len(window.findChildren(QTimer)))
                self.assertEqual(warnings, [])
                # The deferred "start not confirmed" timer is created once at
                # initialization; repeated begins must not accumulate copies.
                self.assertEqual(counts[0], counts[1])
                self.assertEqual(counts[1], counts[2])
                window.process = None
                window.close()

            with patch.object(desktop, 'workspace_root', return_value=root), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': True}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', lambda window: exercise(window, root), create=True), \
                 patch.object(QApplication, 'exec', return_value=0), \
                 patch('sys.argv', ['desktop-test', '--config', str(path)]):
                self.assertEqual(desktop.main(), 0)
        self._release_qt()

    def test_timeout_input_clamps_saves_and_enters_worker_snapshot(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtCore import QProcess
        from PySide6.QtWidgets import QApplication, QLineEdit
        from gachaops import desktop
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve(); path = root / 'fixture.json'
            rows = [dict(id=f'fixture-{i}', adapter='ok-ww', installation_root=str(root),
                         enabled=True, timeout_seconds=1800) for i in range(7)]
            path.write_text(json.dumps(dict(schema_version=1, assistants=rows)), encoding='utf-8')
            write_registry(root, {'ok-ww': {'installation_root': str(root)}})
            def exercise(window):
                window.timer.stop(); window.recheck_timer.stop()
                for i in range(7):
                    value = window.table.cellWidget(i, 3).findChild(QLineEdit)
                    self.assertIsNotNone(value)
                    value.setText('180' if i == 6 else '5')
                    value.editingFinished.emit()
                    self.assertEqual(value.text(), '180' if i == 6 else '10')
                expected = [600] * 6 + [10800]
                self.assertEqual([r['timeout_seconds'] for r in window.selection()['assistants']], expected)
                window.render()  # Old cell widgets awaiting deletion cannot overwrite edits.
                value = window.table.cellWidget(0, 3).findChild(QLineEdit)
                value.setText('45')  # Save commits a still-active editor too.
                window.save_selection()
                saved = json.loads((Path(window.profiles.currentData())).read_text(encoding='utf-8-sig'))
                self.assertEqual(saved['assistants'][0]['timeout_seconds'], 2700)
                window.load_profile()
                # Reload the saved combination rather than the original fixture.
                window.profiles.setCurrentIndex(window.profiles.findData(str(Path(window.profiles.currentData()))))
                window.recheck_timer.stop()
                self.assertEqual(window.table.cellWidget(0, 3).findChild(QLineEdit).text(), '45')
                window.set_view('all')
                value = window.table.cellWidget(1, 3).findChild(QLineEdit)
                value.setText('-1'); value.editingFinished.emit()
                self.assertEqual(value.text(), '10')
                value.setText(''); value.editingFinished.emit()
                self.assertEqual(value.text(), '10')
                window.show(); value.setFocus(); QApplication.processEvents()
                with patch.object(window, 'begin') as launch:
                    window.auto_recheck(); launch.assert_not_called()
                window.recheck_timer.stop()
                with patch.object(QProcess, 'start') as start:
                    window.begin('run-assistants')
                    start.assert_called_once()
                    snapshot = json.loads((window.session / 'assistants.json').read_text(encoding='utf-8'))
                    self.assertEqual(snapshot['assistants'][6]['timeout_seconds'], 10800)
                    self.assertEqual(snapshot['assistants'][0]['timeout_seconds'], 2700)
                class Running:
                    def state(self): return QProcess.Running
                window.process = Running()
                cell = window.timeout_cell(window.data['assistants'][0], None)
                self.assertIsNone(cell.findChild(QLineEdit))
                window.process = None; window.session = None; window.close()
            with patch.object(desktop, 'workspace_root', return_value=root), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': True}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', exercise, create=True), \
                 patch.object(QProcess, 'start', side_effect=AssertionError('no process launch')), \
                 patch.object(QApplication, 'exec', return_value=0), \
                 patch('sys.argv', ['desktop-test', '--config', str(path)]):
                self.assertEqual(desktop.main(), 0)
        self._release_qt()

    def test_finished_poll_keeps_bottom_assistant_accessible(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtCore import QProcess
        from PySide6.QtWidgets import QApplication, QPushButton
        from gachaops import desktop
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve(); path = root / 'fixture.json'
            rows = [dict(id=f'fixture-{i}', adapter='ok-ww', installation_root=str(root),
                         enabled=True, game_start='assistant') for i in range(7)]
            path.write_text(json.dumps(dict(schema_version=1, assistants=rows)), encoding='utf-8')
            session = root / 'session'; summary = session / 'assistants-fixture' / 'summary.json'
            summary.parent.mkdir(parents=True)
            report = dict(status='completed_with_failures', assistants=[
                dict(id=row['id'], status='partial_failure', error='fixture failure') for row in rows])
            summary.write_text(json.dumps(report), encoding='utf-8')
            def exercise(window):
                window.timer.stop(); window.recheck_timer.stop()
                window.session = session; window.action = 'run-assistants'
                window.table.setFixedHeight(160); window.show(); window.poll()
                QApplication.processEvents()
                bar = window.table.verticalScrollBar()
                self.assertGreater(bar.maximum(), 0)
                bar.setValue(bar.maximum()); bottom = bar.value()
                button = window.table.cellWidget(6, 5).findChild(QPushButton)
                for _ in range(3):
                    window.poll(); QApplication.processEvents()
                    self.assertEqual(bar.value(), bottom)
                    self.assertIs(window.table.cellWidget(6, 5).findChild(QPushButton), button)
                button.click(); QApplication.processEvents()
                self.assertNotIn(rows[-1]['id'], window.selected_ids)
                self.assertGreater(bar.value(), 0)
                window.poll(); QApplication.processEvents()
                self.assertNotIn(rows[-1]['id'], window.selected_ids)
                window.undo_remove(); QApplication.processEvents()
                self.assertIn(rows[-1]['id'], window.selected_ids)
                self.assertGreater(bar.value(), 0)
                report['assistants'][0]['error'] = 'late final detail'
                summary.write_text(json.dumps(report), encoding='utf-8')
                window.poll(); QApplication.processEvents()
                self.assertEqual(window.results[rows[0]['id']]['error'], 'late final detail')
                self.assertGreater(bar.value(), 0)
                window.recheck_timer.stop(); window.close()
            with patch.object(desktop, 'workspace_root', return_value=root), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': True}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', exercise, create=True), \
                 patch.object(QProcess, 'start', side_effect=AssertionError('no process launch')), \
                 patch.object(QApplication, 'exec', return_value=0), \
                 patch('sys.argv', ['desktop-test', '--config', str(path)]):
                self.assertEqual(desktop.main(), 0)
        self._release_qt()

    def test_bettergi_registration_link_saves_registry_without_launch_or_selection_changes(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtCore import QProcess
        from PySide6.QtWidgets import QApplication, QCheckBox, QFileDialog, QMessageBox, QPushButton
        from gachaops import desktop
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve(); path = root / 'fixture.json'
            rows = [dict(id='wuthering-waves', adapter='ok-ww', installation_root=str(root), enabled=True),
                    dict(id='genshin', adapter='bettergi', installation_root=None, enabled=False)]
            path.write_text(json.dumps(dict(schema_version=1, assistants=rows)), encoding='utf-8')
            write_registry(root, {'ok-ww': {'installation_root': str(root)}})
            executable = root / 'BetterGI.exe'; executable.touch()
            def exercise(window):
                window.timer.stop(); window.recheck_timer.stop(); window.set_view('all')
                registry_path = root / 'config' / 'assistant-registry.json'
                default_profile = window.profiles.itemData(0)
                profile_before = Path(default_profile).read_bytes()
                # An unregistered row stays selectable; nothing disables it.
                self.assertTrue(window.table.cellWidget(1, 0).findChild(QCheckBox).isEnabled())
                link = window.table.cellWidget(1, 2).findChild(QPushButton)
                self.assertEqual(link.text(), '去接入 →')
                with patch.object(QFileDialog, 'getOpenFileName', return_value=(str(executable), '')), \
                     patch('gachaops.registration.prepare_assistant', return_value={'blockers': []}), \
                     patch.object(QMessageBox, 'information') as info:
                    link.click()
                    self.assertTrue(info.called)
                    self.assertIn('全局登记', info.call_args.args[2])
                on_disk = json.loads(registry_path.read_text(encoding='utf-8-sig'))
                self.assertEqual(on_disk['revision'], 2)
                self.assertEqual(on_disk['assistants']['bettergi'],
                                 {'installation_root': str(root), 'entry_executable': str(executable.resolve())})
                self.assertEqual(on_disk['assistants']['ok-ww'], {'installation_root': str(root)})
                # Registration touches neither the profile nor the selection.
                self.assertEqual(Path(default_profile).read_bytes(), profile_before)
                self.assertEqual(window.selected_ids, ['wuthering-waves'])
                self.assertIsNone(window.process)
                window.set_view('all')
                self.assertTrue(window.table.cellWidget(1, 0).findChild(QCheckBox).isEnabled())
                self.assertEqual(window.table.cellWidget(1, 2).findChild(QPushButton).text(), '设置接入')
                with patch.object(QFileDialog, 'getOpenFileName', return_value=('', '')):
                    window.register_local_bettergi('genshin')
                self.assertEqual(json.loads(registry_path.read_text(encoding='utf-8-sig')), on_disk)
                window.recheck_timer.stop(); window.close()
            with patch.object(desktop, 'workspace_root', return_value=root), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': True}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', exercise, create=True), \
                 patch.object(QProcess, 'start', side_effect=AssertionError('no process launch')), \
                 patch.object(QApplication, 'exec', return_value=0), \
                 patch('sys.argv', ['desktop-test', '--config', str(path)]):
                self.assertEqual(desktop.main(), 0)
        self._release_qt()

    def test_reason_links_are_scoped_and_dialog_contains_tasks(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtCore import QProcess
        from PySide6.QtWidgets import QApplication, QDialog, QLabel, QPlainTextEdit
        from gachaops import desktop
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve(); path = root / 'fixture.json'
            rows = [dict(id='wuthering-waves', adapter='ok-ww', installation_root=str(root), enabled=True,
                         game_start='assistant'),
                    dict(id='zenless-zone-zero', adapter='zzz-onedragon', installation_root=str(root),
                         game_path=str(root / 'fixture-game.exe'), enabled=True, game_start='assistant')]
            path.write_text(json.dumps(dict(schema_version=1, assistants=rows)), encoding='utf-8')
            def exercise(window):
                window.timer.stop(); window.recheck_timer.stop()
                window.results = {row['id']: {'id': row['id'], 'status': 'partial_failure',
                    'completion': {'failed_applications': ['task-' + row['id']]}} for row in rows}
                with patch.object(window, 'open_result_reason') as open_reason:
                    boxes = [window.status_cell_running(row, 'partial_failure', window.results[row['id']], False, None)
                             for row in rows]
                    for box in boxes:
                        next(label for label in box.findChildren(QLabel) if label.text() == '查看原因').mousePressEvent(None)
                    self.assertEqual([call.args[0] for call in open_reason.call_args_list], [r['id'] for r in rows])
                    window.set_problems(window.problem_entries(list(window.results.values())))
                    for label in window.problems_box.findChildren(QLabel):
                        if label.text() == '查看原因': label.mousePressEvent(None)
                    self.assertEqual([call.args[0] for call in open_reason.call_args_list][-2:], [r['id'] for r in rows])
                texts = []
                def inspect_dialog(dialog):
                    texts.append(dialog.findChild(QPlainTextEdit).toPlainText())
                    return 0
                with patch.object(QDialog, 'exec', inspect_dialog):
                    window.open_result_reason(rows[1]['id'])
                self.assertIn('task-zenless-zone-zero', texts[0])
                self.assertNotIn('task-wuthering-waves', texts[0])
                window.close()
            with patch.object(desktop, 'workspace_root', return_value=root), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': True}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', exercise, create=True), \
                 patch.object(QProcess, 'start', side_effect=AssertionError('no process launch')), \
                 patch.object(QApplication, 'exec', return_value=0), \
                 patch('sys.argv', ['desktop-test', '--config', str(path)]):
                self.assertEqual(desktop.main(), 0)
        self._release_qt()

    def _release_qt(self):
        # PySide6 pins the QApplication singleton (builtins.qApp); drop it so the
        # next Qt test in this file can create another instance.
        import builtins
        import gc
        import shiboken6
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance()
        if app is not None:
            shiboken6.delete(app)
        if getattr(builtins, 'qApp', None) is not None:
            del builtins.qApp
        gc.collect()

    def test_selection_order_progress_stop_and_return_to_idle(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtCore import QProcess
        from PySide6.QtWidgets import QApplication, QCheckBox, QLabel, QPushButton
        from gachaops import desktop

        class Process:
            active = True
            def state(self):
                return QProcess.ProcessState.Running if self.active else QProcess.ProcessState.NotRunning

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            path = root / 'fixture.json'
            rows = [dict(id='wuthering-waves', adapter='ok-ww', installation_root=str(root), enabled=True,
                         game_start='assistant'),
                    dict(id='zenless-zone-zero', adapter='zzz-onedragon', installation_root=str(root),
                         game_path=str(root / 'fixture-game.exe'), enabled=False, game_start='assistant')]
            path.write_text(json.dumps(dict(schema_version=1, assistants=rows)), encoding='utf-8')
            write_registry(root, {'ok-ww': {'installation_root': str(root)},
                                  'zzz-onedragon': {'installation_root': str(root),
                                                    'game_path': str(root / 'fixture-game.exe')}})

            def exercise(window):
                window.timer.stop(); window.recheck_timer.stop()
                # Idle opens in the selected view mirroring the loaded profile.
                self.assertEqual(window.view, 'selected')
                self.assertEqual(window.table.rowCount(), 1)
                self.assertFalse(window.table.cellWidget(0, 0).findChildren(QCheckBox))

                # All view: checkbox-only first column, aligned for every row.
                window.set_view('all')
                self.assertEqual(window.table.rowCount(), 2)
                window.table.cellWidget(0, 0).findChild(QCheckBox).setChecked(False)
                window.table.cellWidget(1, 0).findChild(QCheckBox).setChecked(True)
                self.assertEqual(window.selected_ids, ['zenless-zone-zero'])
                self.assertEqual([r['enabled'] for r in window.selection()['assistants']], [False, True])

                # Selected view: drag order via visible positions.
                window.table.cellWidget(0, 0).findChild(QCheckBox).setChecked(True)
                window.set_view('selected')
                self.assertEqual(window.table.rowCount(), 2)
                window.move_row(1, 0)
                self.assertEqual(window.selection()['assistants'][0]['id'], 'zenless-zone-zero')
                self.assertEqual(window.selected_rows()[0]['id'], 'zenless-zone-zero')
                window.move_row(0, 1)
                self.assertEqual(window.selection()['assistants'][1]['id'], 'zenless-zone-zero')

                # Removal with undo; removing everything returns to the all view.
                window.table.cellWidget(1, 5).findChild(QPushButton).click()
                self.assertEqual(window.selected_ids, ['wuthering-waves'])
                self.assertTrue(window.undo_label.isVisibleTo(window.table_card) or window.undo_info is not None)
                window.undo_remove()
                self.assertEqual(len(window.selected_ids), 2)
                window.table.cellWidget(0, 5).findChild(QPushButton).click()
                window.table.cellWidget(0, 5).findChild(QPushButton).click()
                self.assertEqual(window.view, 'all')

                # Selected view with nothing selected shows the empty state.
                window.set_view('selected')
                self.assertEqual(window.table.rowCount(), 0)
                self.assertTrue(window.empty_state.isVisibleTo(window.table_card))
                self.assertFalse(window.table_header.isVisible())
                window.go_select.click()
                self.assertEqual(window.view, 'all')
                self.assertEqual(window.table.rowCount(), 2)
                window.table.cellWidget(1, 0).findChild(QCheckBox).setChecked(True)
                window.move_row(1, 0)

                # Collapsed passing summary with a single arrow; problems auto-expand.
                window.check_report = {'assistants': [{'id': 'zenless-zone-zero', 'status': 'ready'}]}
                window.check_collapsed = True
                window.refresh_checklist()
                self.assertEqual(window.checklist.count(), 1)
                summary = window.checklist.itemAt(0).widget()
                self.assertTrue(any('检查通过' in label.text() for label in summary.findChildren(QLabel)))
                window.check_report = {'assistants': [{'id': 'zenless-zone-zero', 'status': 'blocked',
                                                      'blockers': ['desktop_environment_interrupted']}]}
                window.refresh_checklist()
                self.assertFalse(window.check_collapsed)
                window.recheck_timer.stop()

                window.map_log_line('Running: 60s elapsed; game detected: True')
                self.assertGreaterEqual(window.node_elapsed(), 60)
                window.map_log_line('[2/2] wuthering-waves: checking saved assistant entry...')
                self.assertLess(window.node_elapsed(), 1)

                window.process = Process(); window.action = 'run-assistants'; window.session = root
                window.started = time.monotonic()
                window.refresh_controls()
                self.assertTrue(window.start.isHidden())
                self.assertFalse(window.progress_card.isHidden())
                self.assertFalse(window.result.isEnabled())
                self.assertFalse(window.seg_box.isVisibleTo(window.table_card))
                window.render_running_state({}, {'id': 'zenless-zone-zero', 'status': 'running'})
                self.assertTrue(window.table.isColumnHidden(5))
                window.request_stop()
                self.assertTrue((root / 'stop.request').exists())
                window.render_running_state({}, {'id': 'zenless-zone-zero', 'status': 'running'})
                self.assertIn('停止中', window.running_title.text())

                window.process.active = False
                result = dict(id='zenless-zone-zero', status='partial_failure', duration_seconds=75)
                window.results = {result['id']: result}
                window.render_finished_states(dict(status='completed_with_failures', assistants=[result]))
                self.assertFalse(window.start.isHidden())
                self.assertTrue(window.start.isEnabled())
                self.assertTrue(window.progress_card.isHidden())
                self.assertTrue(window.result.isEnabled())
                labels = window.table.cellWidget(0, 4).findChildren(QLabel)
                self.assertIn('部分失败', [label.text() for label in labels])
                self.assertTrue(window.problems_box.isVisibleTo(window.table_card))
                self.assertFalse(window.recheck_timer.isActive(), 'Rendering must not schedule another check')
                previous_session = window.session
                check_session = root / 'check'; check_session.mkdir()
                (check_session / 'worker.log').write_text(json.dumps({'assistants': [
                    {'id': 'zenless-zone-zero', 'status': 'ready'}]}), encoding='utf-8')
                window.check_origin = (previous_session, window.summary_path)
                window.session = check_session; window.action = 'check-assistants'
                window.process.active = True
                window.selection_changed(schedule_check=False)
                self.assertEqual(window.start.text(), '检查中…')
                window.process.active = False
                window.finished(0, QProcess.ExitStatus.NormalExit)
                self.assertEqual(window.session, previous_session)
                self.assertFalse(window.recheck_timer.isActive(), 'Check completion must not loop')
                self.assertTrue(window.problems_box.isVisibleTo(window.table_card), 'Precheck must preserve previous failures')
                window.recheck_timer.stop(); window.close()

            with patch.object(desktop, 'workspace_root', return_value=root), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': True}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', exercise, create=True), \
                 patch.object(QApplication, 'exec', return_value=0), \
                 patch('sys.argv', ['desktop-test', '--config', str(path)]):
                self.assertEqual(desktop.main(), 0)

        self._release_qt()

    def test_check_progress_hint_names_current_assistant_and_elapsed(self):
        # While the check worker runs, the checklist names the assistant
        # being checked with live elapsed seconds (issue #28): the worker
        # records start events in the session's check-progress.jsonl and
        # the poll keeps the line current instead of a static placeholder.
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtCore import QProcess
        from PySide6.QtWidgets import QApplication, QLabel
        from gachaops import desktop

        class Process:
            active = True
            def state(self):
                return QProcess.ProcessState.Running if self.active else QProcess.ProcessState.NotRunning

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            path = root / 'fixture.json'
            path.write_text(json.dumps(dict(schema_version=1, assistants=[dict(
                id='girls-frontline-2', adapter='maa-gf2',
                installation_root=str(root), enabled=True)])), encoding='utf-8')

            def exercise(window):
                window.timer.stop(); window.recheck_timer.stop()
                check = root / 'runs' / 'gui-check-fixture'
                check.mkdir(parents=True)
                window.process = Process(); window.action = 'check-assistants'
                window.session = check
                started = (datetime.now(timezone.utc) - timedelta(seconds=3)).isoformat()
                (check / 'check-progress.jsonl').write_text(
                    json.dumps({'event': 'start', 'id': 'girls-frontline-2', 'utc': started},
                               ensure_ascii=False) + '\n', encoding='utf-8')
                window.refresh_checklist()
                hint = window.check_progress_hint
                self.assertIn('少女前线2', hint.text())
                self.assertRegex(hint.text(), r'已用 \d+ 秒')
                self.assertNotIn('已用 0 秒', hint.text())
                # Without any progress events yet the line stays neutral.
                window.session = root / 'runs' / 'gui-empty-fixture'
                window.session.mkdir(parents=True)
                window.refresh_check_progress()
                self.assertEqual(window.check_progress_hint.text(), '正在检查…')
                window.process.active = False
                window.recheck_timer.stop(); window.close()

            with patch.object(desktop, 'workspace_root', return_value=root), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': True}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', exercise, create=True), \
                 patch.object(QApplication, 'exec', return_value=0), \
                 patch('sys.argv', ['desktop-test', '--config', str(path)]):
                self.assertEqual(desktop.main(), 0)

        self._release_qt()

    def test_check_progress_hint_follows_latest_start_and_clears_when_check_ends(self):
        # The live line follows the most recent start event, and once the
        # check worker is no longer running the rebuilt checklist drops the
        # line entirely instead of leaving a stale "checking" row behind.
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtCore import QProcess
        from PySide6.QtWidgets import QApplication
        from gachaops import desktop

        class Process:
            active = True
            def state(self):
                return QProcess.ProcessState.Running if self.active else QProcess.ProcessState.NotRunning

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            path = root / 'fixture.json'
            path.write_text(json.dumps(dict(schema_version=1, assistants=[dict(
                id='girls-frontline-2', adapter='maa-gf2',
                installation_root=str(root), enabled=True)])), encoding='utf-8')

            def exercise(window):
                window.timer.stop(); window.recheck_timer.stop()
                check = root / 'runs' / 'gui-check-fixture'
                check.mkdir(parents=True)
                window.process = Process(); window.action = 'check-assistants'
                window.session = check
                now = datetime.now(timezone.utc)
                older = (now - timedelta(seconds=30)).isoformat()
                newer = (now - timedelta(seconds=3)).isoformat()
                (check / 'check-progress.jsonl').write_text('\n'.join(json.dumps(e, ensure_ascii=False) for e in [
                    {'event': 'start', 'id': 'girls-frontline-2', 'utc': older},
                    {'event': 'start', 'id': 'wuthering-waves', 'utc': newer},
                ]) + '\n', encoding='utf-8')
                window.refresh_checklist()
                # The latest start wins, not the first one.
                self.assertIn(desktop.NAMES['wuthering-waves'], window.check_progress_hint.text())
                self.assertNotIn(desktop.NAMES['girls-frontline-2'], window.check_progress_hint.text())
                # The check worker is gone: the rebuilt checklist must not
                # recreate the hint row at all.
                window.process.active = False
                window.refresh_checklist()
                self.assertIsNone(getattr(window, 'check_progress_hint', None))
                for index in range(window.checklist.count()):
                    item = window.checklist.itemAt(index)
                    widget = item.widget() if item else None
                    if widget is not None:
                        self.assertNotIn('正在检查', getattr(widget, 'text', lambda: '')())
                window.recheck_timer.stop(); window.close()

            with patch.object(desktop, 'workspace_root', return_value=root), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': True}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', exercise, create=True), \
                 patch.object(QApplication, 'exec', return_value=0), \
                 patch('sys.argv', ['desktop-test', '--config', str(path)]):
                self.assertEqual(desktop.main(), 0)

        self._release_qt()

    def test_check_assistants_cli_end_to_end_feeds_the_window(self):
        # Real end-to-end (issue #28): the same worker entry the GUI spawns
        # runs `check-assistants` via __main__ on a synthetic config. The
        # session ends up with the genuinely emitted start/done events, the
        # worker log stays exactly the whole JSON report, and the window's
        # own poll() turns the progress file into the live label text.
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtCore import QProcess
        from PySide6.QtWidgets import QApplication
        from gachaops import desktop

        class Process:
            active = True
            def state(self):
                return QProcess.ProcessState.Running if self.active else QProcess.ProcessState.NotRunning

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            config = root / 'fixture.json'
            config.write_text(json.dumps(dict(schema_version=1, assistants=[dict(
                id='wuthering-waves', adapter='ok-ww',
                installation_root=str(root / 'missing-install'), enabled=True)]),
                ensure_ascii=False), encoding='utf-8')
            session = root / 'session'
            session.mkdir()
            log = session / 'worker.log'
            saved_out, saved_err = sys.stdout, sys.stderr
            try:
                code = desktop.worker(['--log', str(log), 'check-assistants',
                                       '--config', str(config), '--output', str(session)])
            finally:
                sys.stdout, sys.stderr = saved_out, saved_err
            self.assertEqual(code, 2)  # the synthetic installation is blocked
            report = json.loads(log.read_text(encoding='utf-8'))
            self.assertEqual(report['mode'], 'check_only')
            self.assertEqual([row['status'] for row in report['assistants']], ['blocked'])
            events = [json.loads(line) for line
                      in (session / 'check-progress.jsonl').read_text(encoding='utf-8').splitlines()]
            self.assertEqual([(e['event'], e['id']) for e in events],
                             [('start', 'wuthering-waves'), ('done', 'wuthering-waves')])
            self.assertIn('seconds', events[1])

            def exercise(window):
                window.timer.stop(); window.recheck_timer.stop()
                window.process = Process(); window.action = 'check-assistants'
                window.session = session
                window.refresh_checklist()
                window.poll()
                self.assertIn(desktop.NAMES['wuthering-waves'], window.check_progress_hint.text())
                self.assertRegex(window.check_progress_hint.text(), r'已用 \d+ 秒')
                # A later start event must reach the label through poll()
                # alone — that is the live-refresh contract.
                later = (datetime.now(timezone.utc) + timedelta(seconds=1)).isoformat()
                with (session / 'check-progress.jsonl').open('a', encoding='utf-8') as stream:
                    stream.write(json.dumps({'event': 'start', 'id': 'girls-frontline-2',
                                             'utc': later}, ensure_ascii=False) + '\n')
                window.poll()
                self.assertIn(desktop.NAMES['girls-frontline-2'], window.check_progress_hint.text())
                self.assertNotIn(desktop.NAMES['wuthering-waves'], window.check_progress_hint.text())
                window.process.active = False
                window.recheck_timer.stop(); window.close()

            with patch.object(desktop, 'workspace_root', return_value=root), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': True}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', exercise, create=True), \
                 patch.object(QApplication, 'exec', return_value=0), \
                 patch('sys.argv', ['desktop-test', '--config', str(config)]):
                self.assertEqual(desktop.main(), 0)

        self._release_qt()

    def test_unreadable_check_result_clears_the_progress_hint(self):
        # When the finished check worker's log cannot be read as a report,
        # the failure branch must still rebuild the checklist so the stale
        # "checking <assistant>" line does not survive a failed check.
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtCore import QProcess
        from PySide6.QtWidgets import QApplication
        from gachaops import desktop

        class Process:
            active = True
            def state(self):
                return QProcess.ProcessState.Running if self.active else QProcess.ProcessState.NotRunning

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            path = root / 'fixture.json'
            path.write_text(json.dumps(dict(schema_version=1, assistants=[dict(
                id='girls-frontline-2', adapter='maa-gf2',
                installation_root=str(root), enabled=True)])), encoding='utf-8')

            def exercise(window):
                window.timer.stop(); window.recheck_timer.stop()
                session = root / 'runs' / 'gui-check-fixture'
                session.mkdir(parents=True)
                window.process = Process(); window.action = 'check-assistants'
                window.session = session
                started = (datetime.now(timezone.utc) - timedelta(seconds=2)).isoformat()
                (session / 'check-progress.jsonl').write_text(
                    json.dumps({'event': 'start', 'id': 'girls-frontline-2', 'utc': started},
                               ensure_ascii=False) + '\n', encoding='utf-8')
                (session / 'worker.log').write_text('not a report at all\n', encoding='utf-8')
                window.refresh_checklist()
                self.assertIsNotNone(window.check_progress_hint)
                window.process.active = False
                window.finished(0, QProcess.ExitStatus.NormalExit)
                self.assertIsNone(getattr(window, 'check_progress_hint', None))
                window.recheck_timer.stop(); window.close()

            with patch.object(desktop, 'workspace_root', return_value=root), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': True}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', exercise, create=True), \
                 patch.object(QApplication, 'exec', return_value=0), \
                 patch('sys.argv', ['desktop-test', '--config', str(path)]):
                self.assertEqual(desktop.main(), 0)

        self._release_qt()

    def test_assistant_icons_bundled_with_letter_badge_fallback(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtCore import QProcess
        from PySide6.QtWidgets import QApplication, QLabel
        from gachaops import desktop

        for game_id in desktop.NAMES:
            self.assertTrue((desktop.ICON_DIR / f'{game_id}.png').is_file(), game_id)

        class Process:
            active = True
            def state(self):
                return QProcess.ProcessState.Running if self.active else QProcess.ProcessState.NotRunning

        def icon_labels(cell):
            return [label for label in cell.findChildren(QLabel)
                    if label.pixmap() is not None and not label.pixmap().isNull()]

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            path = root / 'fixture.json'
            rows = [dict(id='wuthering-waves', adapter='ok-ww', installation_root=str(root), enabled=True,
                         game_start='assistant'),
                    dict(id='genshin', adapter='bettergi', installation_root=None, enabled=False,
                         game_start='assistant')]
            path.write_text(json.dumps(dict(schema_version=1, assistants=rows)), encoding='utf-8')

            def exercise(window):
                window.timer.stop(); window.recheck_timer.stop()
                window.set_view('all')
                self.assertEqual(window.table.rowCount(), 2)
                # Enabled row: circular game icon instead of the letter badge.
                active = icon_labels(window.table.cellWidget(0, 1))
                self.assertEqual(len(active), 1)
                self.assertEqual(active[0].pixmap().width(), 30)
                self.assertEqual(active[0].text(), '')
                # An unregistered row keeps its icon but uses the disabled palette.
                pending = icon_labels(window.table.cellWidget(1, 1))
                self.assertEqual(len(pending), 1)
                available = window.identity_cell(dict(id='genshin', adapter='bettergi'), False, None)
                washed = pending[0].pixmap().toImage()
                unwashed = [label for label in available.findChildren(QLabel)
                            if label.pixmap() is not None and not label.pixmap().isNull()][0].pixmap().toImage()
                self.assertNotEqual(washed.pixelColor(15, 15), unwashed.pixelColor(15, 15))
                # A missing icon resource degrades to the first-letter badge.
                with patch.object(desktop, 'ICON_DIR', root / 'no-icons'):
                    fallback = window.identity_cell(dict(id='endfield', adapter='maa-end'), False, None)
                badges = [label for label in fallback.findChildren(QLabel) if label.text() == '终']
                self.assertTrue(badges and badges[0].pixmap().isNull())
                window.recheck_timer.stop(); window.close()

            with patch.object(desktop, 'workspace_root', return_value=root), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': True}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', exercise, create=True), \
                 patch.object(QApplication, 'exec', return_value=0), \
                 patch('sys.argv', ['desktop-test', '--config', str(path)]):
                self.assertEqual(desktop.main(), 0)
        self._release_qt()

    def test_checklist_names_an_unreadable_march7_setting_in_words(self):
        # An unreadable config entry blocks on a code; the checklist must show
        # what is wrong and what to do, name the setting in the words the
        # assistant's own UI uses, and never surface the raw code alone.
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtWidgets import QApplication, QLabel
        from gachaops import desktop

        def checklist_text(window):
            return ' '.join(label.text() for row in range(window.checklist.count())
                            for label in window.checklist.itemAt(row).widget().findChildren(QLabel))

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            path = root / 'fixture.json'
            path.write_text(json.dumps(dict(schema_version=1, assistants=[dict(
                id='honkai-star-rail', adapter='march7', installation_root=str(root), enabled=True)])), encoding='utf-8')

            def exercise(window):
                window.timer.stop(); window.recheck_timer.stop()
                window.check_report = {'assistants': [dict(
                    id='honkai-star-rail', status='blocked',
                    blockers=['march7_config_entry_unreadable'], unreadable_config_key='control_backend')]}
                window.refresh_checklist()
                shown = checklist_text(window)
                self.assertIn('三月七', shown)
                self.assertIn('无法识别', shown)
                self.assertIn('控制方式', shown)        # the setting, in the user's words
                self.assertIn('重新保存', shown)        # what to do
                self.assertNotIn('march7_config_entry_unreadable', shown)
                # Structure problems name no single setting but stay actionable.
                window.check_report['assistants'][0].update(
                    blockers=['march7_config_structure_unreadable'])
                window.refresh_checklist()
                shown = checklist_text(window)
                self.assertIn('配置文件格式无法识别', shown)
                self.assertIn('重新保存', shown)
                self.assertNotIn('march7_config_structure_unreadable', shown)
                window.recheck_timer.stop(); window.close()

            with patch.object(desktop, 'workspace_root', return_value=root), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': True}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', exercise, create=True), \
                 patch.object(QApplication, 'exec', return_value=0), \
                 patch('sys.argv', ['desktop-test', '--config', str(path)]):
                self.assertEqual(desktop.main(), 0)
        self._release_qt()

    def test_idle_views_share_columns_and_full_row_tint(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtCore import QProcess
        from PySide6.QtGui import QColor
        from PySide6.QtWidgets import QApplication
        from gachaops import desktop

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            path = root / 'fixture.json'
            rows = [dict(id='wuthering-waves', adapter='ok-ww', installation_root=str(root), enabled=True,
                         game_start='assistant'),
                    dict(id='zenless-zone-zero', adapter='zzz-onedragon', installation_root=str(root),
                         game_path=str(root / 'fixture-game.exe'), enabled=True, game_start='assistant')]
            path.write_text(json.dumps(dict(schema_version=1, assistants=rows)), encoding='utf-8')

            def exercise(window):
                window.timer.stop(); window.recheck_timer.stop()
                header = window.table.horizontalHeader()
                window.set_view('all')
                QApplication.processEvents()
                self.assertFalse(window.table.isColumnHidden(5))
                positions = [header.sectionViewportPosition(column) for column in (2, 3, 4)]
                window.set_view('selected')
                QApplication.processEvents()
                self.assertFalse(window.table.isColumnHidden(5))
                self.assertEqual([header.sectionViewportPosition(column) for column in (2, 3, 4)], positions)
                # The selected-view tint covers the remove column too (HYB-46).
                self.assertEqual(window.table.item(0, 5).background().color(), QColor('#f0f6ff'))
                window.recheck_timer.stop(); window.close()

            with patch.object(desktop, 'workspace_root', return_value=root), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': True}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', exercise, create=True), \
                 patch.object(QApplication, 'exec', return_value=0), \
                 patch('sys.argv', ['desktop-test', '--config', str(path)]):
                self.assertEqual(desktop.main(), 0)
        self._release_qt()

    def test_run_view_fits_rows_and_keeps_icons_colored(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtCore import QProcess
        from PySide6.QtWidgets import QApplication, QLabel
        from gachaops import desktop

        class Process:
            active = True
            def state(self):
                return QProcess.ProcessState.Running if self.active else QProcess.ProcessState.NotRunning

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            path = root / 'fixture.json'
            entries = [('wuthering-waves', 'ok-ww'), ('zenless-zone-zero', 'zzz-onedragon'),
                       ('honkai-star-rail', 'march7'), ('endfield', 'maa-end'),
                       ('neverness-to-everness', 'ok-nte'), ('girls-frontline-2', 'maa-gf2')]
            rows = []
            for game_id, adapter in entries:
                row = dict(id=game_id, adapter=adapter, installation_root=str(root), enabled=True,
                           game_start='assistant')
                if adapter == 'zzz-onedragon':
                    row['game_path'] = str(root / 'fixture-game.exe')
                rows.append(row)
            path.write_text(json.dumps(dict(schema_version=1, assistants=rows)), encoding='utf-8')

            def exercise(window):
                window.timer.stop(); window.recheck_timer.stop()
                window.set_view('all')
                QApplication.processEvents()
                self.assertGreaterEqual(window.table.viewport().height(), 320)
                window.process = Process(); window.action = 'run-assistants'; window.session = root
                window.started = time.monotonic()
                window.refresh_controls()
                window.render_running_state({}, {'id': 'wuthering-waves', 'status': 'running'})
                QApplication.processEvents()
                self.assertTrue(window.table.isColumnHidden(5))
                # The list keeps vertical priority at the 1080x894 reference size;
                # six 52px rows were the Windows fixture complaint (HYB-6/35).
                self.assertGreaterEqual(window.table.viewport().height(), 260)
                # The table stays usable in run state (reason entry, HYB-33); real
                # icons must keep their colors (HYB-18).
                self.assertTrue(window.table.isEnabled())
                avatar = [label for label in window.table.cellWidget(0, 1).findChildren(QLabel)
                          if label.pixmap() is not None and not label.pixmap().isNull()][0]
                rendered = avatar.grab().toImage()
                self.assertEqual(rendered.pixelColor(15, 15),
                                 avatar.pixmap().toImage().pixelColor(15, 15))
                window.recheck_timer.stop(); window.close()

            with patch.object(desktop, 'workspace_root', return_value=root), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': True}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', exercise, create=True), \
                 patch.object(QApplication, 'exec', return_value=0), \
                 patch('sys.argv', ['desktop-test', '--config', str(path)]):
                self.assertEqual(desktop.main(), 0)
        self._release_qt()

    def test_display_translations_and_duration_format(self):
        from gachaops import desktop

        self.assertEqual(desktop.fmt_dur(415), '6:55')
        self.assertEqual(desktop.fmt_dur(7200), '2:00:00')
        self.assertEqual(desktop.fmt_dur(0), '0:00')
        detail = desktop.sanitize_detail('[Errno 2] C:\\SyntheticFixture\\y.exe at 0x7ff gachaops.preflight.check')
        self.assertNotIn('C:\\', detail); self.assertNotIn('0x7ff', detail); self.assertNotIn('gachaops.', detail)
        self.assertIn('系统调用失败', detail); self.assertIn('程序文件路径', detail)
        self.assertEqual(desktop.sanitize_detail('Traceback (most recent call last): boom'),
                         '程序内部异常，详情见运行日志')
        self.assertEqual(desktop.SEG_COLORS['cancelled'], '#64748b')
        for status in ('timeout', 'completion_unconfirmed', 'desktop_environment_interrupted',
                       'ownership_or_cleanup_unconfirmed', 'stopped_cleanup_unconfirmed', 'interrupted'):
            self.assertEqual(desktop.SEG_COLORS[status], '#c77d00', status)
        self.assertEqual(desktop.SEG_COLORS['execution_error'], '#c0392b')
        self.assertEqual(desktop.RUNNING_PILL['stopped_cleanup_unconfirmed'][0], '清理未确认')
        self.assertEqual(desktop.RUNNING_PILL['execution_error'][0], '运行异常')
        # Elapsed floors and remaining ceils add up to the budget with no lost second (HYB-47).
        elapsed, budget = 415.4, 1200
        self.assertEqual(int(elapsed) + math.ceil(budget - elapsed), budget)

    def test_review_round_three_ui_fixes(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtCore import QProcess
        from PySide6.QtWidgets import QApplication, QLabel
        from gachaops import desktop

        class Process:
            active = True
            def state(self):
                return QProcess.ProcessState.Running if self.active else QProcess.ProcessState.NotRunning

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            path = root / 'fixture.json'
            rows = [dict(id='wuthering-waves', adapter='ok-ww', installation_root=str(root), enabled=True,
                         game_start='assistant'),
                    dict(id='zenless-zone-zero', adapter='zzz-onedragon', installation_root=str(root),
                         game_path=str(root / 'fixture-game.exe'), enabled=False, game_start='assistant')]
            path.write_text(json.dumps(dict(schema_version=1, assistants=rows)), encoding='utf-8')

            def exercise(window):
                window.timer.stop(); window.recheck_timer.stop()
                # Retained problems hide the idle placeholder (HYB-41).
                window.set_problems([dict(name='鸣潮', summary='任务完成，含失败项', detail='情报板')])
                self.assertTrue(window.problems_box.isVisibleTo(window.run_card))
                self.assertFalse(window.run_placeholder.isVisibleTo(window.run_card))
                window.set_problems([])
                self.assertTrue(window.run_placeholder.isVisibleTo(window.run_card))
                # Removal holds the auto recheck until the undo window is over (HYB-43).
                window.set_view('selected')
                window.remove_assistant('wuthering-waves')
                self.assertEqual(window.recheck_timer.interval(), 6000)
                self.assertTrue(window.recheck_timer.isActive())
                self.assertTrue(window.undo_label.isVisibleTo(window.table_card))
                window.undo_remove()
                self.assertEqual(window.selected_ids, ['wuthering-waves'])
                # Fixed primary-button width (HYB-52).
                self.assertGreaterEqual(window.start.minimumWidth(), 160)
                # Suggestions match the blocker; extra blockers are labelled as such (HYB-54).
                window.check_report = {'assistants': [dict(id='wuthering-waves', status='blocked',
                                                           blockers=['official_launcher_path_unverified',
                                                                     'existing_runner_not_exclusive'])]}
                window.check_collapsed = False
                window.refresh_checklist()
                texts = []
                for index in range(window.checklist.count()):
                    texts.extend(label.text() for label in
                                 window.checklist.itemAt(index).widget().findChildren(QLabel))
                self.assertTrue(any('官方启动器路径需要检查' in text for text in texts))
                self.assertTrue(any('核实官方启动器路径' in text for text in texts))
                self.assertTrue(any('另外：请退出已有助手' in text for text in texts))
                # Partial-failure rows expose an in-row reason entry (HYB-33).
                window.process = Process(); window.action = 'run-assistants'; window.session = root
                window.started = time.monotonic()
                window.node_started = time.monotonic() - 415.4
                window.results = {'wuthering-waves': dict(status='partial_failure', duration_seconds=113,
                                                          completion={'failed_applications': ['情报板']})}
                window.refresh_controls()
                window.render_running_state({}, {'id': 'wuthering-waves'})
                QApplication.processEvents()
                self.assertEqual(window.stat_labels['node'].text(), '6:55')
                self.assertEqual(window.stat_labels['left'].text(), '23:05')
                cell = window.table.cellWidget(0, 4)
                self.assertTrue([label for label in cell.findChildren(QLabel) if label.text() == '查看原因'])
                window.recheck_timer.stop(); window.close()

            with patch.object(desktop, 'workspace_root', return_value=root), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': True}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', exercise, create=True), \
                 patch.object(QApplication, 'exec', return_value=0), \
                 patch('sys.argv', ['desktop-test', '--config', str(path)]):
                self.assertEqual(desktop.main(), 0)
        self._release_qt()

    def test_review_round_four_fixes(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtCore import QProcess
        from PySide6.QtWidgets import QApplication, QCheckBox, QLabel
        from gachaops import desktop

        class Process:
            active = True
            def state(self):
                return QProcess.ProcessState.Running if self.active else QProcess.ProcessState.NotRunning

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            path = root / 'fixture.json'
            rows = [dict(id='wuthering-waves', adapter='ok-ww', installation_root=str(root), enabled=True,
                         game_start='assistant'),
                    dict(id='zenless-zone-zero', adapter='zzz-onedragon', installation_root=str(root),
                         game_path=str(root / 'fixture-game.exe'), enabled=True, game_start='assistant'),
                    dict(id='honkai-star-rail', adapter='march7', installation_root=str(root), enabled=True,
                         game_start='assistant')]
            path.write_text(json.dumps(dict(schema_version=1, assistants=rows)), encoding='utf-8')

            def pill_text(cell):
                pills = [label for label in cell.findChildren(QLabel) if label.text() in
                         ('排队中', '需处理', '部分失败', '已完成', '超时', '失败', '结果未确认',
                          '运行中', '已停止', '清理未确认', '运行异常', '已中断', '桌面中断',
                          '手动游戏仍在运行')]
                return pills[0] if pills else None

            def exercise(window):
                window.timer.stop(); window.recheck_timer.stop()
                # Undo after removing the last selected item re-checks the box in
                # the all view (HYB-43 review case).
                window.set_view('selected')
                window.remove_assistant('wuthering-waves')
                window.remove_assistant('zenless-zone-zero')
                window.remove_assistant('honkai-star-rail')
                self.assertEqual(window.view, 'all')
                checkbox = window.table.cellWidget(2, 0).findChild(QCheckBox)
                self.assertFalse(checkbox.isChecked())
                window.undo_remove()
                checkbox = window.table.cellWidget(2, 0).findChild(QCheckBox)
                self.assertTrue(checkbox.isChecked())
                self.assertIn('honkai-star-rail', window.selected_ids)
                window.set_selected('wuthering-waves', True)
                window.set_selected('zenless-zone-zero', True)
                # Not-started rows stay queued; only unknown terminals read as
                # 需处理 (HYB-37 review case).
                window.process = Process(); window.action = 'run-assistants'; window.session = root
                window.started = time.monotonic()
                window.results = {'wuthering-waves': dict(status='partial_failure', duration_seconds=113,
                                                          completion={'failed_applications': ['情报板']}),
                                  'honkai-star-rail': dict(status='mystery_terminal')}
                window.refresh_controls()
                window.render_running_state({}, {'id': 'zenless-zone-zero', 'status': 'running'})
                QApplication.processEvents()
                # Run rows keep the reason entry clickable (HYB-33 review case 1).
                self.assertTrue(window.table.isEnabled())
                cell = window.table.cellWidget(0, 4)
                link = [label for label in cell.findChildren(QLabel) if label.text() == '查看原因'][0]
                self.assertTrue(link.isEnabled())
                # Pill and detail line share the 52px row without clipping (case 2).
                pill = pill_text(cell)
                self.assertIsNotNone(pill)
                self.assertGreaterEqual(pill.height(), pill.minimumSizeHint().height())
                self.assertEqual(pill_text(window.table.cellWidget(1, 4)).text(), '排队中')
                self.assertEqual(pill_text(window.table.cellWidget(2, 4)).text(), '需处理')
                window.recheck_timer.stop(); window.close()

            with patch.object(desktop, 'workspace_root', return_value=root), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': True}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', exercise, create=True), \
                 patch.object(QApplication, 'exec', return_value=0), \
                 patch('sys.argv', ['desktop-test', '--config', str(path)]):
                self.assertEqual(desktop.main(), 0)
        self._release_qt()

    def test_review_round_five_fixes(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtCore import QProcess, Qt
        from PySide6.QtGui import QColor
        from PySide6.QtWidgets import QApplication
        from gachaops import desktop

        class Process:
            active = True
            def state(self):
                return QProcess.ProcessState.Running if self.active else QProcess.ProcessState.NotRunning

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            path = root / 'fixture.json'
            entries = [('wuthering-waves', 'ok-ww'), ('zenless-zone-zero', 'zzz-onedragon'),
                       ('honkai-star-rail', 'march7'), ('endfield', 'maa-end'),
                       ('neverness-to-everness', 'ok-nte'), ('girls-frontline-2', 'maa-gf2')]
            rows = []
            for game_id, adapter in entries:
                row = dict(id=game_id, adapter=adapter, installation_root=str(root), enabled=True,
                           game_start='assistant')
                if adapter == 'zzz-onedragon':
                    row['game_path'] = str(root / 'fixture-game.exe')
                rows.append(row)
            path.write_text(json.dumps(dict(schema_version=1, assistants=rows)), encoding='utf-8')
            write_registry(root, {adapter: ({'installation_root': str(root),
                                             'game_path': str(root / 'fixture-game.exe')}
                                            if adapter == 'zzz-onedragon'
                                            else {'installation_root': str(root)})
                                  for _, adapter in entries})

            def exercise(window):
                window.timer.stop(); window.recheck_timer.stop()
                window.table.set_hover_row(None)
                window.set_view('all')
                window.set_selected('zenless-zone-zero', False)
                QApplication.processEvents()
                window.table._hover_timer.stop()
                window.table.set_hover_row(None)
                # Row hover covers the whole row; blue still means selected only (HYB-17).
                window.table.selectRow(1)
                self.assertEqual(window.table.item(1, 4).background().style(), Qt.BrushStyle.NoBrush)
                self.assertEqual(window.table.item(0, 4).background().color().name(), '#f0f6ff')
                window.table.set_hover_row(1)
                self.assertEqual(window.table.item(1, 4).background().color().name(), '#f5f8fc')
                self.assertEqual(window.table.item(0, 4).background().color().name(), '#f0f6ff')
                window.table.set_hover_row(0)
                self.assertEqual(window.table.item(0, 4).background().color().name(), '#e2ecfd')
                window.table.set_hover_row(None)
                self.assertEqual(window.table.item(0, 4).background().color().name(), '#f0f6ff')
                self.assertEqual(window.table.item(1, 4).background().style(), Qt.BrushStyle.NoBrush)
                # Six rows stay fully visible with three problems and log content (HYB-6).
                window.set_selected('zenless-zone-zero', True)
                window.process = Process(); window.action = 'run-assistants'; window.session = root
                window.started = time.monotonic()
                window.refresh_controls()
                window.render_running_state({}, {'id': 'endfield', 'status': 'running'})
                window.set_problems([dict(name=f'游戏{n}', summary='部分任务失败', detail='用时 59:37')
                                     for n in range(3)])
                for line in range(4):
                    window.log.appendPlainText(f'{line:02d}:00:00  [鸣潮] 任务完成，用时 10:20')
                window.resize(1080, 960)
                QApplication.processEvents()
                self.assertGreaterEqual(window.table.viewport().height(), 312)
                window.recheck_timer.stop(); window.close()

            with patch.object(desktop, 'workspace_root', return_value=root), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': True}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', exercise, create=True), \
                 patch.object(QApplication, 'exec', return_value=0), \
                 patch('sys.argv', ['desktop-test', '--config', str(path)]):
                self.assertEqual(desktop.main(), 0)
        self._release_qt()

    def test_review_round_six_hover_boundaries(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtCore import QPoint, QProcess, Qt
        from PySide6.QtWidgets import QApplication
        from gachaops import desktop

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            path = root / 'fixture.json'
            rows = [dict(id='wuthering-waves', adapter='ok-ww', installation_root=str(root), enabled=True,
                         game_start='assistant'),
                    dict(id='zenless-zone-zero', adapter='zzz-onedragon', installation_root=str(root),
                         game_path=str(root / 'fixture-game.exe'), enabled=True, game_start='assistant')]
            path.write_text(json.dumps(dict(schema_version=1, assistants=rows)), encoding='utf-8')
            write_registry(root, {'ok-ww': {'installation_root': str(root)},
                                  'zzz-onedragon': {'installation_root': str(root),
                                                    'game_path': str(root / 'fixture-game.exe')}})

            def exercise(window):
                window.timer.stop(); window.recheck_timer.stop()
                window.table._hover_timer.stop()
                window.table.set_hover_row(None)
                window.set_view('all')
                QApplication.processEvents()
                viewport = window.table.viewport()
                # Polling path: cursor beside the table at the same y must not highlight.
                outside = viewport.mapToGlobal(QPoint(-100, 26))
                window.table._cursor_global_pos = lambda: outside
                window.table.refresh_hover()
                self.assertIsNone(window.table._hover_row)
                self.assertEqual(window.table.item(0, 4).background().color().name(), '#f0f6ff')
                # Cursor inside row 0 highlights it through refresh_hover.
                window.table._cursor_global_pos = lambda: viewport.mapToGlobal(QPoint(10, 26))
                window.table.refresh_hover()
                self.assertEqual(window.table._hover_row, 0)
                self.assertEqual(window.table.item(0, 4).background().color().name(), '#e2ecfd')
                # Re-render rebuilds base colors; the hover paint must come back.
                window.render()
                self.assertEqual(window.table.item(0, 4).background().color().name(), '#e2ecfd')
                # Moving the cursor away clears the highlight again.
                window.table._cursor_global_pos = lambda: outside
                window.table.refresh_hover()
                self.assertIsNone(window.table._hover_row)
                self.assertEqual(window.table.item(0, 4).background().color().name(), '#f0f6ff')
                window.recheck_timer.stop(); window.close()

            with patch.object(desktop, 'workspace_root', return_value=root), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': True}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', exercise, create=True), \
                 patch.object(QApplication, 'exec', return_value=0), \
                 patch('sys.argv', ['desktop-test', '--config', str(path)]):
                self.assertEqual(desktop.main(), 0)
        self._release_qt()

    def test_handoff_overlay_keeps_provenance_repeat_and_saves_over_source(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtWidgets import QApplication
        from gachaops import desktop
        from gachaops.desktop_model import write_handoff
        from gachaops.profiles import ProfileStore
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            write_registry(root, {'ok-ww': {'installation_root': str(root)}})
            store = ProfileStore(root)
            base_row = {'id': 'one', 'adapter': 'ok-ww', 'enabled': False,
                        'game_start': 'assistant', 'timeout_seconds': 1800}
            created = store.create_profile('源组合', {'repeat_limit': 0,
                                                      'assistants': [dict(base_row)]})
            source_path = {p['id']: p['path'] for p in store.list_profiles()}[created['id']]
            draft = {'repeat_limit': 3, 'assistants': [
                dict(base_row, enabled=True, timeout_seconds=2400)]}
            handoff = root / 'runs/gui-setup-test/handoff.json'
            write_handoff(handoff, created['id'], 1, 1, draft)

            def exercise(window):
                window.timer.stop(); window.recheck_timer.stop()
                # The overlay keeps its handoff provenance and run fields.
                self.assertEqual(window.profiles.currentData(), source_path)
                self.assertEqual(window.draft_source, (created['id'], 1))
                self.assertEqual(window.repeat_input.value(), 3)
                self.assertEqual(window.selected_ids, ['one'])
                window.save_selection()
                document = store.load_profile(created['id'])
                self.assertEqual(document['revision'], 2)
                self.assertEqual(document['repeat_limit'], 3)
                self.assertTrue(document['assistants'][0]['enabled'])
                self.assertEqual(document['assistants'][0]['timeout_seconds'], 2400)
                # Saved over the source; no extra profile appeared.
                self.assertEqual(len(store.list_profiles()), 1)
                self.assertIsNone(window.draft_source)
                window.close()
            with patch.object(desktop, 'workspace_root', return_value=root), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': True}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', exercise, create=True), \
                 patch.object(QApplication, 'exec', return_value=0), \
                 patch('sys.argv', ['desktop-test', '--handoff', str(handoff)]):
                self.assertEqual(desktop.main(), 0)
        self._release_qt()

    def test_prepared_transaction_blocks_run_and_check_until_continued(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtCore import QProcess
        from PySide6.QtWidgets import QApplication, QMessageBox
        from gachaops import desktop, registration_migration
        from gachaops.profiles import ProfileStore
        from gachaops.registration_migration import (commit_registration_import,
                                                     continue_registration_transaction,
                                                     preview_registration_import)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            write_registry(root, {'ok-ww': {'installation_root': str(root)}})
            store = ProfileStore(root)
            store.create_profile('现组合', {'repeat_limit': 0, 'assistants': [
                {'id': 'one', 'adapter': 'ok-ww', 'enabled': True,
                 'game_start': 'assistant', 'timeout_seconds': 1800}]})
            source = root.parent / 'external-import.json'
            source.write_text(json.dumps(dict(schema_version=1, repeat_limit=0, assistants=[
                dict(id='one', adapter='ok-ww', installation_root=str(root / 'imported'),
                     enabled=True)])), encoding='utf-8')

            def exercise(window):
                window.timer.stop(); window.recheck_timer.stop()
                # An import interrupted before any publication leaves its
                # journal prepared while the window stays open.
                preview = preview_registration_import(root, source, '导入组合')
                real_publish = registration_migration._publish_targets

                def flaky(root_arg, targets):
                    real_publish(root_arg, targets[:0])
                    raise PermissionError('fixture interruption')
                with patch.object(registration_migration, '_publish_targets', flaky):
                    with self.assertRaises(PermissionError):
                        commit_registration_import(root, preview, {'ok-ww': 'keep'})
                # Running and checking are both refused against the half-open
                # transaction instead of composing from a mid-publish library.
                with patch.object(QMessageBox, 'warning') as warned:
                    window.begin('run-assistants')
                    window.begin('check-assistants')
                self.assertEqual(warned.call_count, 2)
                self.assertIn('未完成的迁移/导入事务', warned.call_args.args[2])
                self.assertIsNone(window.process)
                # Once the continuation completes, begin works again.
                continue_registration_transaction(root)
                with patch.object(QProcess, 'start', return_value=None):
                    window.begin('run-assistants')
                self.assertEqual(window.action, 'run-assistants')
                self.assertIsNotNone(window.process)
                window.close()
            with patch.object(desktop, 'workspace_root', return_value=root), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': True}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', exercise, create=True), \
                 patch.object(QApplication, 'exec', return_value=0), \
                 patch('sys.argv', ['desktop-test']):
                self.assertEqual(desktop.main(), 0)
        self._release_qt()

    def test_import_shows_summary_and_requires_confirmation(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox
        from gachaops import desktop
        from gachaops.profiles import ProfileStore
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            source = root.parent / 'external-schema1.json'
            source.write_text(json.dumps(dict(schema_version=1, repeat_limit=2, assistants=[
                dict(id='one', adapter='ok-ww', installation_root=str(root), enabled=True)])),
                encoding='utf-8')

            def exercise(window):
                window.timer.stop(); window.recheck_timer.stop()
                questions = []
                verdicts = [QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes]

                def answer(*args, **kwargs):
                    questions.append(args[2])
                    return verdicts.pop(0)
                store = ProfileStore(root)
                with patch.object(QFileDialog, 'getOpenFileName',
                                  return_value=(str(source), '')), \
                     patch.object(QMessageBox, 'question', answer):
                    window.browse()  # declined
                    # Nothing beyond the default profile startup created.
                    self.assertEqual([p['name'] for p in store.list_profiles()], ['默认组合'])
                    window.browse()  # confirmed
                # The import summary was shown both times, identical.
                self.assertEqual(len(questions), 2)
                self.assertIn('将新建组合', questions[0])
                self.assertEqual(questions[0], questions[1])
                profiles = store.list_profiles()
                self.assertEqual(len(profiles), 2)
                registry = json.loads((root / 'config/assistant-registry.json')
                                      .read_text(encoding='utf-8-sig'))
                self.assertEqual(registry['assistants']['ok-ww'],
                                 {'installation_root': str(root)})
                imported = next(p for p in profiles if p['name'] != '默认组合')
                document = store.load_profile(imported['id'])
                self.assertEqual(document['repeat_limit'], 2)
                self.assertTrue(document['assistants'][0]['enabled'])
                window.close()
            with patch.object(desktop, 'workspace_root', return_value=root), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': True}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', exercise, create=True), \
                 patch.object(QApplication, 'exec', return_value=0), \
                 patch('sys.argv', ['desktop-test']):
                self.assertEqual(desktop.main(), 0)
        self._release_qt()

    def test_profile_switch_with_registry_change_keeps_new_profile_fields(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtWidgets import QApplication
        from gachaops import desktop
        from gachaops.profiles import ProfileStore
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            write_registry(root, {'ok-ww': {'installation_root': str(root)}})
            store = ProfileStore(root)
            store.create_profile('甲', {'repeat_limit': 2, 'assistants': [
                {'id': 'one', 'adapter': 'ok-ww', 'enabled': True,
                 'game_start': 'assistant', 'timeout_seconds': 1800}]})
            second = store.create_profile('乙', {'repeat_limit': 5, 'assistants': [
                {'id': 'one', 'adapter': 'ok-ww', 'enabled': False,
                 'game_start': 'assistant', 'timeout_seconds': 1800},
                {'id': 'two', 'adapter': 'zzz-onedragon', 'enabled': True,
                 'game_start': 'assistant', 'timeout_seconds': 1800}]})
            paths = {p['id']: p['path'] for p in store.list_profiles()}

            def exercise(window):
                window.timer.stop(); window.recheck_timer.stop()
                self.assertEqual(window.repeat_input.value(), 2)
                # A registry revision change between renders must not leak the
                # previous profile's repeat limit or selection into 乙.
                write_registry(root, {'ok-ww': {'installation_root': str(root)},
                                      'zzz-onedragon': {'installation_root': str(root),
                                                        'game_path': str(root / 'fixture-game.exe')}},
                               revision=2)
                window.profiles.setCurrentIndex(window.profiles.findData(paths[second['id']]))
                self.assertEqual(window.repeat_input.value(), 5)
                self.assertEqual(window.selected_ids, ['two'])
                self.assertFalse(window.data['assistants'][0]['enabled'])
                self.assertTrue(window.start.isEnabled())
                window.close()
            with patch.object(desktop, 'workspace_root', return_value=root), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': True}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', exercise, create=True), \
                 patch.object(QApplication, 'exec', return_value=0), \
                 patch('sys.argv', ['desktop-test']):
                self.assertEqual(desktop.main(), 0)
        self._release_qt()

    @staticmethod
    def write_legacy_profile(root, identity, enabled=True):
        """Seed a schema 1 profile the way pre-registry versions stored it."""
        directory = root / 'config/profiles' / identity
        directory.mkdir(parents=True)
        (directory / 'config.json').write_text(json.dumps(dict(
            schema_version=1, repeat_limit=0, assistants=[
                dict(id='wuthering-waves', adapter='ok-ww',
                     installation_root=str(root), enabled=enabled)]),
            ensure_ascii=False), encoding='utf-8')
        (directory / 'name.json').write_text(json.dumps(
            {'name': '旧组合', 'created': '2026-01-01T00:00:00+00:00'}),
            encoding='utf-8')

    @staticmethod
    def write_execution_journal(root, document):
        path = root / 'state' / 'execution.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(document), encoding='utf-8')

    def test_quarantined_execution_defers_migration_until_recovery(self):
        """Legacy profiles plus a quarantined journal must not deadlock startup:
        the migration commit refuses to run before recovery, while recovery only
        became reachable after the window was built (issue #5)."""
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtWidgets import QApplication, QMessageBox
        from gachaops import desktop
        from gachaops.registry import RegistrationStore
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            self.write_legacy_profile(root, 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa')
            self.write_execution_journal(root, {
                'schema_version': 1, 'phase': 'quarantined', 'run_id': 'fixture'})
            resumed = []

            def exercise(window):
                window.timer.stop(); window.recheck_timer.stop()
                # The gate opened recovery-only: no migration was attempted, the
                # registry does not exist yet, and the window stays locked.
                self.assertTrue(window._pending_migration)
                self.assertIsNone(window.registry)
                self.assertFalse((root / 'config/assistant-registry.json').exists())
                self.assertEqual(window.profiles.count(), 0)
                self.assertFalse(window.choose.isEnabled())
                self.assertFalse(window.save_button.isEnabled())
                self.assertEqual(window.start.text(), '检查并恢复运行资格')
                self.assertTrue(window.recovery_locked())
                # Running and checking stay unreachable; start routes to recovery.
                with patch.object(window, 'begin') as begin, \
                     patch.object(QMessageBox, 'warning') as warned:
                    window.begin_run()
                    begin.assert_called_once_with('recover-assistants')
                    window.begin('run-assistants')
                    window.begin('check-assistants')
                    warned.assert_not_called()
                self.assertIsNone(window.process)
                # Simulate a completed recovery: journal idle, cleanup verified.
                self.write_execution_journal(root, {
                    'schema_version': 1, 'phase': 'idle', 'run_id': 'fixture',
                    'cleanup_verified': True})
                with patch.object(type(window), '_migration_dialog',
                                  return_value={}) as dialog:
                    window._resume_startup_gate()
                self.assertEqual(dialog.call_count, 1)
                resumed.append(True)
                # The deferred migration published the registry, converted the
                # legacy profile and unlocked the window.
                self.assertFalse(window._pending_migration)
                self.assertIsNotNone(window.registry)
                registry = RegistrationStore(root).read_required()
                self.assertEqual(registry['assistants']['ok-ww'],
                                 {'installation_root': str(root)})
                document = window.profile_store.load_profile(
                    window.profile_ids[window.profiles.itemData(0)])
                self.assertEqual(document['schema_version'], 2)
                self.assertEqual(window.profiles.count(), 1)
                self.assertIsNotNone(window.data)
                self.assertTrue(window.choose.isEnabled())
                self.assertTrue(window.save_button.isEnabled())
                self.assertFalse(window.recovery_locked())
                window.close()
            with patch.object(desktop, 'workspace_root', return_value=root), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': True}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', exercise, create=True), \
                 patch.object(QApplication, 'exec', return_value=0), \
                 patch('sys.argv', ['desktop-test']):
                self.assertEqual(desktop.main(), 0)
            self.assertTrue(resumed)
        self._release_qt()

    def test_recovery_deferred_migration_closes_when_declined(self):
        """Declining the deferred migration after recovery must end the program
        the same way declining the migration at startup would."""
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtWidgets import QApplication
        from gachaops import desktop
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            self.write_legacy_profile(root, 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa')
            self.write_execution_journal(root, {
                'schema_version': 1, 'phase': 'quarantined', 'run_id': 'fixture'})

            def exercise(window):
                window.timer.stop(); window.recheck_timer.stop()
                self.assertTrue(window._pending_migration)
                self.write_execution_journal(root, {
                    'schema_version': 1, 'phase': 'idle', 'run_id': 'fixture',
                    'cleanup_verified': True})
                with patch.object(type(window), '_migration_flow',
                                  return_value=False):
                    window._resume_startup_gate()
                self.assertFalse(window.isVisible())
                window.close()
            with patch.object(desktop, 'workspace_root', return_value=root), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': True}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', exercise, create=True), \
                 patch.object(QApplication, 'exec', return_value=0), \
                 patch('sys.argv', ['desktop-test']):
                self.assertEqual(desktop.main(), 0)
        self._release_qt()

    def test_registration_form_pins_revision_against_concurrent_publication(self):
        """A form opened before another window published must not commit over
        the newer paths: the expected revision is pinned at open time and a
        stale commit is refused loudly (review finding H)."""
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtCore import QProcess
        from PySide6.QtWidgets import QApplication, QDialog, QLineEdit, QMessageBox
        from gachaops import desktop
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve(); path = root / 'fixture.json'
            rows = [dict(id='wuthering-waves', adapter='ok-ww',
                         installation_root=str(root), enabled=True)]
            path.write_text(json.dumps(dict(schema_version=1, assistants=rows)), encoding='utf-8')
            write_registry(root, {'ok-ww': {'installation_root': str(root)}})
            other_path = str(root / 'elsewhere')
            mine = root / 'mine'; mine.mkdir()
            reopened = []

            def exercise(window):
                window.timer.stop(); window.recheck_timer.stop()
                registry_path = root / 'config' / 'assistant-registry.json'
                def open_then_interleave(dialog):
                    dialog.findChild(QLineEdit, 'installation_root').setText(str(mine))
                    # Another window publishes while this form sits open; the
                    # activation change then refreshes this window's copy.
                    write_registry(root, {'ok-ww': {'installation_root': other_path}}, revision=2)
                    window.refresh_registry()
                    self.assertEqual(window.registry['revision'], 2)
                    return QDialog.DialogCode.Accepted
                with patch.object(QDialog, 'exec', open_then_interleave), \
                     patch('gachaops.registration.prepare_assistant', return_value={'blockers': []}), \
                     patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes), \
                     patch.object(QMessageBox, 'warning') as warned:
                    window.register_assistant('wuthering-waves')
                warned.assert_called_once()
                self.assertEqual(warned.call_args.args[1], '登记冲突')
                self.assertIn('重新打开', warned.call_args.args[2])
                # The stale form never reached the disk: the other window's
                # paths and revision are intact.
                on_disk = json.loads(registry_path.read_text(encoding='utf-8-sig'))
                self.assertEqual(on_disk['revision'], 2)
                self.assertEqual(on_disk['assistants']['ok-ww'], {'installation_root': other_path})
                self.assertEqual(window.registry['revision'], 2)
                # After the conflict the normal flow still works: reopen and
                # commit against the refreshed revision.
                def accept_only(dialog):
                    dialog.findChild(QLineEdit, 'installation_root').setText(str(mine))
                    return QDialog.DialogCode.Accepted
                with patch.object(QDialog, 'exec', accept_only), \
                     patch('gachaops.registration.prepare_assistant', return_value={'blockers': []}), \
                     patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes), \
                     patch.object(QMessageBox, 'warning') as warned_again:
                    window.register_assistant('wuthering-waves')
                warned_again.assert_not_called()
                on_disk = json.loads(registry_path.read_text(encoding='utf-8-sig'))
                self.assertEqual(on_disk['revision'], 3)
                self.assertEqual(on_disk['assistants']['ok-ww'],
                                 {'installation_root': str(mine)})
                reopened.append(True)
                window.recheck_timer.stop(); window.close()
            with patch.object(desktop, 'workspace_root', return_value=root), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': True}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', exercise, create=True), \
                 patch.object(QProcess, 'start', side_effect=AssertionError('no process launch')), \
                 patch.object(QApplication, 'exec', return_value=0), \
                 patch('sys.argv', ['desktop-test']):
                self.assertEqual(desktop.main(), 0)
            self.assertTrue(reopened)
        self._release_qt()

    def test_bettergi_link_pins_revision_against_concurrent_publication(self):
        """The BetterGI entry point pins the revision before its file chooser:
        a publication that lands while it is open turns the commit into a
        refused conflict instead of a silent overwrite."""
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtCore import QProcess
        from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox
        from gachaops import desktop
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve(); path = root / 'fixture.json'
            rows = [dict(id='wuthering-waves', adapter='ok-ww', installation_root=str(root), enabled=True),
                    dict(id='genshin', adapter='bettergi', installation_root=None, enabled=False)]
            path.write_text(json.dumps(dict(schema_version=1, assistants=rows)), encoding='utf-8')
            write_registry(root, {'ok-ww': {'installation_root': str(root)}})
            executable = root / 'BetterGI.exe'; executable.touch()
            other_entry = {'installation_root': str(root), 'entry_executable': str(root / 'other.exe')}
            refused = []

            def exercise(window):
                window.timer.stop(); window.recheck_timer.stop(); window.set_view('all')
                registry_path = root / 'config' / 'assistant-registry.json'
                def chooser(*args, **kwargs):
                    # The other window publishes while the file dialog is open.
                    write_registry(root, dict({'ok-ww': {'installation_root': str(root)}},
                                              bettergi=other_entry), revision=2)
                    window.refresh_registry()
                    self.assertEqual(window.registry['revision'], 2)
                    return (str(executable), '')
                with patch.object(QFileDialog, 'getOpenFileName', side_effect=chooser), \
                     patch('gachaops.registration.prepare_assistant', return_value={'blockers': []}), \
                     patch.object(QMessageBox, 'warning') as warned, \
                     patch.object(QMessageBox, 'information') as info:
                    window.register_local_bettergi('genshin')
                warned.assert_called_once()
                self.assertEqual(warned.call_args.args[1], '登记冲突')
                info.assert_not_called()  # the stale commit was refused outright
                on_disk = json.loads(registry_path.read_text(encoding='utf-8-sig'))
                self.assertEqual(on_disk['revision'], 2)
                self.assertEqual(on_disk['assistants']['bettergi'], other_entry)
                refused.append(True)
                window.recheck_timer.stop(); window.close()
            with patch.object(desktop, 'workspace_root', return_value=root), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': True}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', exercise, create=True), \
                 patch.object(QProcess, 'start', side_effect=AssertionError('no process launch')), \
                 patch.object(QApplication, 'exec', return_value=0), \
                 patch('sys.argv', ['desktop-test']):
                self.assertEqual(desktop.main(), 0)
            self.assertTrue(refused)
        self._release_qt()


    def _begin_run_fixture(self, root):
        """Shared fixture: one enabled registered row plus a --config draft."""
        path = root / 'fixture.json'
        path.write_text(json.dumps(dict(schema_version=1, assistants=[dict(
            id='one', adapter='ok-ww', installation_root=str(root), enabled=True)])), encoding='utf-8')
        write_registry(root, {'ok-ww': {'installation_root': str(root)}})
        return path

    def test_run_minimize_waits_for_confirmed_running_start(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtCore import QProcess
        from PySide6.QtWidgets import QApplication
        from gachaops import desktop
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            path = self._begin_run_fixture(root)
            order = []
            minimized = []
            def exercise(window):
                window.timer.stop(); window.recheck_timer.stop()
                window.run_confirm_timeout_ms = 3600000
                with patch.object(window, 'showMinimized',
                                  side_effect=lambda: (minimized.append(True), order.append('minimize'))), \
                     patch('gachaops.foreground.allow_foreground',
                           side_effect=lambda pid: order.append('foreground')):
                    window.begin('run-assistants')
                    self.assertFalse(window.isMinimized())
                    self.assertEqual(minimized, [])
                    # The worker started: the foreground handover must happen
                    # immediately (before any assistant raises a game window)...
                    window.process.started.emit()
                    self.assertEqual(order, ['foreground'])
                    self.assertEqual(minimized, [])
                    self.assertFalse(window.isMinimized())
                    # ...but the admission gate has not been crossed yet, so
                    # the window stays visible and nothing is minimized.
                    # (QProcess.start is stubbed, so the running state comes
                    # from a stub like the other worker-flow tests.)
                    with patch.object(window, 'running', return_value=True):
                        window.poll()
                        self.assertEqual(minimized, [])
                        self.assertFalse(window.isMinimized())
                        # The first chain summary is written inside the
                        # admission gate: reaching it means the flow is
                        # confirmed running.
                        chain = window.session / 'assistants-fixture'
                        chain.mkdir()
                        (chain / 'summary.json').write_text(
                            json.dumps(dict(status='running', assistants=[])), encoding='utf-8')
                        window.poll()
                        self.assertEqual(order, ['foreground', 'minimize'])
                        self.assertEqual(minimized, [True])
                window.close()
            with patch.object(desktop, 'workspace_root', return_value=root), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': True}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', exercise, create=True), \
                 patch.object(QProcess, 'start', return_value=None), \
                 patch.object(QApplication, 'exec', return_value=0), \
                 patch('sys.argv', ['desktop-test', '--config', str(path)]):
                self.assertEqual(desktop.main(), 0)
        self._release_qt()

    def test_run_gate_refusal_never_minimizes_and_shows_recovery_state(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtCore import QProcess
        from PySide6.QtWidgets import QApplication
        from gachaops import desktop
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            path = self._begin_run_fixture(root)
            minimized = []
            def exercise(window):
                window.timer.stop(); window.recheck_timer.stop()
                with patch.object(window, 'showMinimized',
                                  side_effect=lambda: minimized.append(True)), \
                     patch('gachaops.foreground.allow_foreground', return_value=None):
                    window.begin('run-assistants')
                    self.assertIsNotNone(window.process)
                    window.process.started.emit()
                    window.poll()
                    self.assertEqual(minimized, [])
                    self.assertFalse(window.isMinimized())
                    # Gate refusal: the worker exits without writing a
                    # summary. The window must never have minimized and the
                    # recovery state must be visible right away (the old code
                    # had already minimized the window by this point).
                    with patch.object(window, 'needs_recovery', return_value=True):
                        window.finished(2, QProcess.ExitStatus.NormalExit)
                    self.assertFalse(window.isMinimized())
                    self.assertEqual(minimized, [])
                    self.assertEqual(window.start.text(), '检查并恢复运行资格')
                    from PySide6.QtWidgets import QLabel
                    self.assertTrue(any('未能完成启动' in label.text()
                                        for label in window.findChildren(QLabel)))
                window.close()
            with patch.object(desktop, 'workspace_root', return_value=root), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': True}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', exercise, create=True), \
                 patch.object(QProcess, 'start', return_value=None), \
                 patch.object(QApplication, 'exec', return_value=0), \
                 patch('sys.argv', ['desktop-test', '--config', str(path)]):
                self.assertEqual(desktop.main(), 0)
        self._release_qt()

    def test_run_confirm_timeout_keeps_window_visible_without_modal(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtCore import QProcess, QCoreApplication
        from PySide6.QtWidgets import QApplication
        from gachaops import desktop
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            path = self._begin_run_fixture(root)
            minimized = []
            def exercise(window):
                window.timer.stop(); window.recheck_timer.stop()
                window.run_confirm_timeout_ms = 0
                with patch.object(window, 'showMinimized',
                                  side_effect=lambda: minimized.append(True)), \
                     patch('gachaops.foreground.allow_foreground', return_value=None), \
                     patch.object(window, 'running', return_value=True):
                    window.begin('run-assistants')
                    window.process.started.emit()
                    for _ in range(5):
                        QCoreApplication.processEvents()
                        time.sleep(0.02)
                    self.assertEqual(minimized, [])
                    self.assertFalse(window.isMinimized())
                    self.assertIn('尚未确认开始运行', window.running_title.text())
                    # A late confirmation still minimizes: the flow is now
                    # confirmed running, which is the only minimize trigger.
                    chain = window.session / 'assistants-fixture'
                    chain.mkdir()
                    (chain / 'summary.json').write_text(
                        json.dumps(dict(status='running', assistants=[])), encoding='utf-8')
                    window.poll()
                    self.assertEqual(minimized, [True])
                window.close()
            with patch.object(desktop, 'workspace_root', return_value=root), \
                 patch.object(desktop, 'elevation_report', return_value={'elevated': True}), \
                 patch.object(desktop, 'PREVIEW_FACTORY', exercise, create=True), \
                 patch.object(QProcess, 'start', return_value=None), \
                 patch.object(QApplication, 'exec', return_value=0), \
                 patch('sys.argv', ['desktop-test', '--config', str(path)]):
                self.assertEqual(desktop.main(), 0)
        self._release_qt()
