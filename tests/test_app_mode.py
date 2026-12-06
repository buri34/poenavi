import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QApplication, QDialog, QLabel

import main
from src.app_mode import (
    POENAVI_MODE,
    POETORE_MODE,
    normalize_app_mode,
    save_startup_preferences,
    startup_preferences,
)
from src.ui.startup_dialogs import StartupSelectionDialog
from src.ui.styles import Styles
from src.utils.poe_version_data import POE1, POE2


class AppModeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_missing_startup_settings_show_selector_with_safe_default(self):
        self.assertEqual(startup_preferences({}), (POENAVI_MODE, True))

    def test_audio_smoke_test_writes_success_result(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            result_path = Path(temp_dir) / "audio-smoke-result.txt"
            with patch.dict(
                os.environ,
                {"POENAVI_AUDIO_SMOKE_RESULT": str(result_path)},
            ), patch(
                "src.poetore.notification_audio.verify_audio_runtime"
            ) as verify:
                self.assertEqual(main.run_audio_smoke_test(), 0)
            verify.assert_called_once_with()
            self.assertEqual(result_path.read_text(encoding="utf-8"), "OK")

    def test_audio_smoke_test_records_missing_cffi_backend(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            result_path = Path(temp_dir) / "audio-smoke-result.txt"
            error = ModuleNotFoundError("No module named '_cffi_backend'")
            with patch.dict(
                os.environ,
                {"POENAVI_AUDIO_SMOKE_RESULT": str(result_path)},
            ), patch(
                "src.poetore.notification_audio.verify_audio_runtime",
                side_effect=error,
            ):
                self.assertEqual(main.run_audio_smoke_test(), 1)
            self.assertIn(
                "No module named '_cffi_backend'",
                result_path.read_text(encoding="utf-8"),
            )

    def test_valid_saved_mode_can_skip_selector(self):
        config = {
            "startup": {
                "preferred_mode": POETORE_MODE,
                "show_mode_selector": False,
            }
        }
        self.assertEqual(startup_preferences(config), (POETORE_MODE, False))

    def test_invalid_mode_falls_back_to_poennavi(self):
        self.assertEqual(normalize_app_mode("unknown"), POENAVI_MODE)

    def test_save_preferences_does_not_mutate_original(self):
        original = {"startup": {"preferred_mode": POENAVI_MODE}, "other": 1}
        updated = save_startup_preferences(original, POETORE_MODE, True)

        self.assertEqual(original["startup"]["preferred_mode"], POENAVI_MODE)
        self.assertEqual(updated["startup"]["preferred_mode"], POETORE_MODE)
        self.assertFalse(updated["startup"]["show_mode_selector"])
        self.assertEqual(updated["other"], 1)

    def test_dialog_uses_previous_mode_but_does_not_skip_by_default(self):
        dialog = StartupSelectionDialog(current_mode=POETORE_MODE)

        self.assertTrue(dialog.poetore_card.isChecked())
        self.assertFalse(dialog.skip_selector)
        self.assertIn("border: 2px solid", dialog.skip_selector_checkbox.styleSheet())
        self.assertFalse(dialog.poenavi_card.icon().isNull())
        self.assertFalse(dialog.poetore_card.icon().isNull())
        for icon_name in ("icon.ico", "icon2.ico"):
            icon_path = Path(StartupSelectionDialog._app_icon_path(icon_name))
            self.assertEqual(icon_path.parts[-3:], ("assets", "app", icon_name))

    def test_dialog_accepts_poetore_when_poe2_is_selected(self):
        dialog = StartupSelectionDialog(current_mode=POENAVI_MODE)
        dialog.poe2_tile.setChecked(True)
        dialog.poetore_card.setChecked(True)
        dialog._accept_selection()

        self.assertEqual(dialog.selected_version, POE2)
        self.assertEqual(dialog.selected_mode, POETORE_MODE)

    def test_dialog_has_one_shared_fix_checkbox_and_requested_notice(self):
        dialog = StartupSelectionDialog()

        checkboxes = dialog.findChildren(type(dialog.skip_selector_checkbox))
        self.assertEqual(checkboxes, [dialog.skip_selector_checkbox])
        self.assertEqual(
            dialog.skip_selector_checkbox.text(),
            "次回からこの設定で直接起動",
        )
        labels = [label.text() for label in dialog.findChildren(QLabel)]
        self.assertIn(
            "※デフォルトでは起動時に毎回確認します。以下のチェックボックスをONにすると固定にもできます。設定画面からも変更可能です。",
            labels,
        )
        notice = next(
            label
            for label in dialog.findChildren(QLabel)
            if label.text().startswith("※デフォルトでは")
        )
        self.assertIn("font-size: 13px", notice.styleSheet())
        self.assertIn("font-size: 13px", dialog.skip_selector_checkbox.styleSheet())

    def test_version_labels_are_centered_below_their_logos(self):
        dialog = StartupSelectionDialog()

        for tile, title in ((dialog.poe1_tile, "PoE1"), (dialog.poe2_tile, "PoE2")):
            self.assertEqual(tile.text(), title)
            self.assertEqual(tile.toolButtonStyle(), Qt.ToolButtonTextUnderIcon)
            self.assertEqual(tile.sizePolicy().horizontalPolicy(), tile.sizePolicy().Policy.Expanding)

    def test_feature_cards_use_the_same_text_color(self):
        dialog = StartupSelectionDialog()

        expected = f"color: {Styles.TEXT_COLOR}".lower()
        self.assertIn(expected, dialog.poenavi_card.styleSheet().lower())
        self.assertIn(expected, dialog.poetore_card.styleSheet().lower())

    def test_dialog_enables_poetore_when_poe2_is_selected(self):
        dialog = StartupSelectionDialog(
            current_mode=POETORE_MODE,
            poe_version=POE2,
        )

        self.assertEqual(dialog.selected_mode, POETORE_MODE)
        self.assertTrue(dialog.poetore_card.isChecked())
        self.assertTrue(dialog.poetore_card.isEnabled())
        self.assertEqual(dialog.poetore_card.toolTip(), "")
        self.assertNotIn("PoE2版は現在テスト中です", dialog.poetore_card.text())

    def test_switching_from_poe1_poetore_to_poe2_keeps_poetore(self):
        dialog = StartupSelectionDialog(
            current_mode=POETORE_MODE,
            poe_version=POE1,
        )

        dialog.poe2_tile.setChecked(True)

        self.assertTrue(dialog.poetore_card.isChecked())
        self.assertTrue(dialog.poetore_card.isEnabled())

    def test_fixed_version_and_mode_skip_combined_selector(self):
        dialog = MagicMock()
        dialog.exec.return_value = QDialog.Accepted
        dialog.selected_mode = POENAVI_MODE
        dialog.skip_selector = False
        config = {
            "poe_version": POE2,
            "startup": {
                "preferred_mode": POETORE_MODE,
                "show_mode_selector": False,
            },
        }

        config["poe_version_mode"] = POE2
        with patch(
            "src.ui.startup_dialogs.StartupSelectionDialog",
            return_value=dialog,
        ) as dialog_class, patch.object(main.ConfigManager, "save_config"):
            result = main.select_startup_options(config)

        selected, mode = result
        self.assertEqual(mode, POETORE_MODE)
        self.assertEqual(selected["poe_version"], POE2)
        dialog_class.assert_not_called()

    def test_combined_dialog_saves_both_selections_as_fixed(self):
        dialog = MagicMock()
        dialog.exec.return_value = QDialog.Accepted
        dialog.selected_version = POE2
        dialog.selected_mode = POETORE_MODE
        dialog.skip_selector = True
        config = {"poe_version": POE1, "poe_version_mode": "ask"}

        with patch(
            "src.ui.startup_dialogs.StartupSelectionDialog",
            return_value=dialog,
        ) as dialog_class, patch.object(
            main.ConfigManager, "save_config",
        ) as save_config:
            selected, mode = main.select_startup_options(config)

        self.assertEqual(selected["poe_version"], POE2)
        self.assertEqual(selected["poe_version_mode"], POE2)
        self.assertFalse(selected["startup"]["show_mode_selector"])
        self.assertEqual(mode, POETORE_MODE)
        self.assertEqual(selected["startup"]["preferred_mode"], POETORE_MODE)
        dialog_class.assert_called_once_with(current_mode=POENAVI_MODE, poe_version=POE1)
        save_config.assert_called_once_with(selected)

    def test_unchecked_combined_dialog_keeps_both_selectors_on_ask(self):
        dialog = MagicMock()
        dialog.exec.return_value = QDialog.Accepted
        dialog.selected_version = POE2
        dialog.selected_mode = POETORE_MODE
        dialog.skip_selector = False

        with patch("src.ui.startup_dialogs.StartupSelectionDialog", return_value=dialog), \
             patch.object(main.ConfigManager, "save_config"):
            selected, _ = main.select_startup_options({"poe_version_mode": POE1})

        self.assertEqual(selected["poe_version_mode"], "ask")
        self.assertTrue(selected["startup"]["show_mode_selector"])

    def test_cancelling_combined_selection_stops_startup(self):
        dialog = MagicMock()
        dialog.exec.return_value = QDialog.Rejected

        with patch(
            "src.ui.startup_dialogs.StartupSelectionDialog",
            return_value=dialog,
        ), patch.object(main.ConfigManager, "save_config") as save_config:
            selected = main.select_startup_options({"poe_version_mode": "ask"})

        self.assertIsNone(selected)
        save_config.assert_not_called()

    def test_mode_icons_have_transparent_corners(self):
        for icon_name in ("icon.ico", "icon2.ico"):
            pixmap = QPixmap(StartupSelectionDialog._app_icon_path(icon_name))
            self.assertFalse(pixmap.isNull())
            image = pixmap.toImage()
            corners = (
                (0, 0),
                (image.width() - 1, 0),
                (0, image.height() - 1),
                (image.width() - 1, image.height() - 1),
            )
            self.assertTrue(
                all(image.pixelColor(x, y).alpha() < 64 for x, y in corners),
                icon_name,
            )

    def test_update_gate_runs_before_mode_selection(self):
        events = []
        app = MagicMock()
        app.exec.return_value = 0
        window = MagicMock()

        def load_config():
            events.append("load_config")
            return {}

        def update_gate(_config):
            events.append("update_gate")
            return True

        def select_startup(config):
            events.append("select_startup")
            return {**config, "poe_version": POE2}, POENAVI_MODE

        def start_prewarm(poe_version):
            events.append(("prewarm", poe_version))

        def create_mode_window(mode, poe_version):
            events.append(("create_window", mode, poe_version))
            return window

        update_module = SimpleNamespace(run_startup_update_gate=update_gate)
        prewarm_module = SimpleNamespace(
            start_search_metadata_prewarm=start_prewarm,
        )
        composition_module = SimpleNamespace(create_mode_window=create_mode_window)
        single_instance = MagicMock()
        single_instance.start.return_value = True
        with patch.object(main, "QApplication", return_value=app), \
             patch.object(main, "SingleInstanceGuard", return_value=single_instance), \
             patch.object(main.ConfigManager, "load_config", side_effect=load_config), \
             patch.object(main, "select_startup_options", side_effect=select_startup), \
             patch.object(main.QTimer, "singleShot"), \
             patch.dict(
                 "sys.modules",
                 {
                    "src.update.startup_gate": update_module,
                    "src.poetore.prewarm": prewarm_module,
                    "src.app_composition": composition_module,
                 },
             ):
            self.assertEqual(main.run(), 0)

        self.assertEqual(
            events,
            [
                "load_config",
                "update_gate",
                "load_config",
                "select_startup",
                ("prewarm", POE2),
                ("create_window", POENAVI_MODE, POE2),
            ],
        )
        app.setProperty.assert_any_call("startupUpdateChecked", True)
        app.setProperty.assert_any_call("startupPoeVersionSelected", True)
        app.setProperty.assert_any_call("appMode", POENAVI_MODE)
        single_instance.set_window.assert_called_once_with(window)
        window.show.assert_called_once_with()

    def test_enabled_poe2_poetore_prewarms_authenticated_helper(self):
        app = MagicMock()
        app.exec.return_value = 0
        window = MagicMock()
        config = {
            "poe_version": POE2,
            "poetore": {"authenticated_price_search": {"enabled": True}},
        }
        start_resident = MagicMock()
        close_resident = MagicMock()
        update_module = SimpleNamespace(run_startup_update_gate=lambda _config: True)
        prewarm_module = SimpleNamespace(start_search_metadata_prewarm=MagicMock())
        composition_module = SimpleNamespace(create_mode_window=lambda *_args: window)
        authenticated_module = SimpleNamespace(
            authenticated_search_enabled=lambda value: bool(
                value["poetore"]["authenticated_price_search"]["enabled"]
            ),
        )
        webview_module = SimpleNamespace(
            close_webview2_resident=close_resident,
            start_webview2_resident_prewarm=start_resident,
        )
        single_instance = MagicMock()
        single_instance.start.return_value = True

        with patch.object(main, "QApplication", return_value=app), \
             patch.object(main, "SingleInstanceGuard", return_value=single_instance), \
             patch.object(main.ConfigManager, "load_config", return_value=config), \
             patch.object(
                 main, "select_startup_options", return_value=(config, POETORE_MODE),
             ), patch.object(main.QTimer, "singleShot"), patch.dict(
                 "sys.modules",
                 {
                     "src.update.startup_gate": update_module,
                     "src.poetore.prewarm": prewarm_module,
                     "src.app_composition": composition_module,
                     "src.poetore.poe2.authenticated_search": authenticated_module,
                     "src.poetore.poe2.webview2_login_poc": webview_module,
                 },
             ):
            self.assertEqual(main.run(), 0)

        app.aboutToQuit.connect.assert_called_once_with(close_resident)
        start_resident.assert_called_once_with()
        prewarm_module.start_search_metadata_prewarm.assert_not_called()

    def test_config_recovery_notice_explains_backup_and_is_shown_once(self):
        notice = {"backup_path": r"C:\\Users\\test\\config.backup-broken.json"}
        with patch.object(
            main.ConfigManager,
            "consume_recovery_notice",
            side_effect=[notice, None],
        ), patch.object(main.QMessageBox, "warning") as warning:
            self.assertTrue(main.show_config_recovery_notice())
            self.assertFalse(main.show_config_recovery_notice())

        warning.assert_called_once()
        title = warning.call_args.args[1]
        message = warning.call_args.args[2]
        self.assertEqual(title, "設定ファイルを復旧しました")
        self.assertIn("初期設定で起動", message)
        self.assertIn(notice["backup_path"], message)
        self.assertIn("不具合報告", message)

    def test_second_instance_exits_before_loading_config(self):
        app = MagicMock()
        single_instance = MagicMock()
        single_instance.start.return_value = False

        with patch.object(main, "QApplication", return_value=app), \
             patch.object(main, "SingleInstanceGuard", return_value=single_instance), \
             patch.object(main.QMessageBox, "information") as information, \
             patch.object(main.ConfigManager, "load_config") as load_config:
            self.assertEqual(main.run(), 0)

        information.assert_called_once_with(
            None,
            "ぽえなびは起動済みです",
            "ぽえなびはすでに起動しています。\n"
            "起動中の画面を前面に表示します。",
        )
        load_config.assert_not_called()
        app.exec.assert_not_called()

    def test_mode_selection_dialog_uses_act_support_label(self):
        dialog = StartupSelectionDialog()

        self.assertEqual(dialog.poenavi_card.text(), "ぽえなび\nAct攻略支援")
        self.assertNotIn("レベリング・進行支援", dialog.poenavi_card.text())


if __name__ == "__main__":
    unittest.main()
