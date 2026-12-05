import unittest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog

from src.app_mode import POENAVI_MODE, POETORE_MODE
from src.ui.startup_dialogs import StartupSelectionDialog

try:
    from src.ui.main_window import MainWindow
except ModuleNotFoundError as exc:  # pragma: no cover - local dev without GUI deps
    MainWindow = None
    IMPORT_ERROR = exc
else:
    IMPORT_ERROR = None

from src.utils.poe_version_data import POE1, POE2


@unittest.skipIf(MainWindow is None, f"GUI dependencies unavailable: {IMPORT_ERROR}")
class StartupSelectionFlowTest(unittest.TestCase):
    def test_main_window_does_not_open_a_second_version_dialog(self):
        window = MainWindow.__new__(MainWindow)
        window.config = {
            "poe_version": POE2,
            "poe_version_mode": "ask",
        }

        self.assertTrue(window._ensure_poe_version_selected())

        self.assertEqual(window.config["poe_version"], POE2)

    def test_main_window_does_not_repeat_version_dialog_after_common_startup_selection(self):
        app = QApplication.instance() or QApplication([])
        previous = app.property("startupPoeVersionSelected")
        app.setProperty("startupPoeVersionSelected", True)
        window = MainWindow.__new__(MainWindow)
        window.config = {
            "poe_version": POE1,
            "poe_version_mode": "ask",
        }

        try:
            self.assertTrue(window._ensure_poe_version_selected())
        finally:
            app.setProperty("startupPoeVersionSelected", previous)


class CompactStartupDialogTest(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])

    def test_compact_default_geometry_keeps_controls_visible(self):
        with self.subTest(version=POE1):
            self._assert_compact(POE1)
        with self.subTest(version=POE2):
            self._assert_compact(POE2)

    def _assert_compact(self, version):
        dialog = StartupSelectionDialog(poe_version=version)
        dialog.show()
        self.app.processEvents()
        self.assertTrue(480 <= dialog.width() <= 520, dialog.size())
        self.assertTrue(340 <= dialog.height() <= 420, dialog.size())
        self.assertGreater(dialog.maximumHeight(), dialog.height())
        for button in (dialog.poe1_tile, dialog.poe2_tile, dialog.poenavi_card, dialog.poetore_card):
            self.assertGreaterEqual(button.height(), 44)
            self.assertTrue(dialog.rect().contains(button.geometry()))
            self.assertNotEqual(button.focusPolicy(), Qt.NoFocus)
        dialog.close()

    def test_keyboard_can_choose_switch_and_commit(self):
        dialog = StartupSelectionDialog(current_mode=POETORE_MODE, poe_version=POE1)
        dialog.show()
        self.app.processEvents()
        QTest.keyClick(dialog.poe1_tile, Qt.Key_Right)
        self.assertTrue(dialog.poe2_tile.hasFocus())
        QTest.keyClick(dialog.poe2_tile, Qt.Key_Space)
        self.assertTrue(dialog.poe2_tile.isChecked())
        QTest.keyClick(dialog.poe2_tile, Qt.Key_Tab)
        target = self.app.focusWidget()
        self.assertIn(target, (dialog.poenavi_card, dialog.poetore_card))
        if target is dialog.poetore_card:
            QTest.keyClick(target, Qt.Key_Left)
        self.assertTrue(dialog.poenavi_card.hasFocus())
        QTest.keyClick(dialog.poenavi_card, Qt.Key_Space)
        QTest.keyClick(dialog.poenavi_card, Qt.Key_Tab)
        self.assertTrue(dialog.skip_selector_checkbox.hasFocus())
        QTest.keyClick(dialog.skip_selector_checkbox, Qt.Key_Space)
        QTest.keyClick(dialog.skip_selector_checkbox, Qt.Key_Return)
        self.assertEqual(dialog.result(), QDialog.Accepted)
        self.assertEqual(dialog.selected_version, POE2)
        self.assertEqual(dialog.selected_mode, POENAVI_MODE)
        self.assertTrue(dialog.skip_selector)

    def test_escape_rejects_without_committing_previous_choices(self):
        dialog = StartupSelectionDialog(poe_version=POE1)
        dialog.show()
        QTest.keyClick(dialog.poe2_tile, Qt.Key_Space)
        QTest.keyClick(dialog.poe2_tile, Qt.Key_Escape)
        self.assertEqual(dialog.result(), QDialog.Rejected)
        self.assertEqual(dialog.selected_version, POE1)
        self.assertFalse(dialog.isVisible())


if __name__ == "__main__":
    unittest.main()
