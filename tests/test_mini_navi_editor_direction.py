import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QLabel

from src.ui.settings_dialog import MiniNaviEditorDialog


class MiniNaviEditorDirectionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(sys.argv)

    def _track_dialog(self, dialog):
        self.addCleanup(self.app.processEvents)
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.close)
        return dialog

    def test_inherit_option_is_available_for_second_visit_and_removes_direction_override(self):
        guide = {
            "objective": "2回目ガイド",
            "direction": "ne",
            "mini_navi": {"text": "2回目みになび", "direction": "ne"},
        }
        dialog = self._track_dialog(MiniNaviEditorDialog(
            None,
            "テスト (act8_area15)",
            [{"kind": "visit", "title": "2回目", "visit": 2, "route": "", "guide": guide}],
        ))
        item = dialog.section_editors[0]
        values = {button.property("dir_value") for button in item["direction"].buttons()}
        self.assertIn("inherit", values)
        item["editor"].setPlainText("2回目みになび")
        for button in item["direction"].buttons():
            if button.property("dir_value") == "inherit":
                button.setChecked(True)
                break

        dialog.apply_to_sections()

        self.assertNotIn("direction", guide)
        self.assertEqual(guide["mini_navi"], {"text": "2回目みになび"})

    def test_inherit_option_is_not_available_for_first_visit_base_guide(self):
        guide = {
            "objective": "1回目ガイド",
            "direction": "ne",
        }
        dialog = self._track_dialog(MiniNaviEditorDialog(
            None,
            "テスト (act8_area15)",
            [{"kind": "visit", "title": "1回目", "visit": 1, "route": "", "guide": guide}],
        ))
        item = dialog.section_editors[0]
        values = {button.property("dir_value") for button in item["direction"].buttons()}

        self.assertNotIn("inherit", values)

    def test_direction_only_change_updates_guide_direction_and_mini_navi(self):
        guide = {
            "objective": "右上へ進み、帝国の庭園へ",
            "direction": "ne",
        }
        dialog = self._track_dialog(MiniNaviEditorDialog(
            None,
            "黒檀の兵舎 (act3_area11)",
            [{"kind": "visit", "title": "2回目", "visit": 2, "route": "", "guide": guide}],
        ))
        item = dialog.section_editors[0]
        item["editor"].setPlainText("")
        for button in item["direction"].buttons():
            if button.property("dir_value") == "e":
                button.setChecked(True)
                break

        dialog.apply_to_sections()

        self.assertEqual(guide["direction"], "e")
        self.assertEqual(guide["mini_navi"], {"text": "", "direction": "e"})

    def test_poe2_mode_hides_direction_and_preserves_unexposed_voice_text(self):
        guide = {
            "objective": "PoE2詳細ガイド",
            "mini_navi": {
                "text": "旧本文",
                "direction": "ne",
                "voice_text": "既存の読み上げ文",
            },
        }
        dialog = self._track_dialog(MiniNaviEditorDialog(
            None,
            "PoE2テスト",
            [{"kind": "default", "title": "通常時", "guide": guide}],
            show_direction=False,
        ))

        labels = {label.text() for label in dialog.findChildren(QLabel)}
        self.assertNotIn("🧭 基本方向", labels)
        self.assertIsNone(dialog.section_editors[0]["direction"])

        dialog.section_editors[0]["editor"].setPlainText("新本文")
        dialog.apply_to_sections()

        self.assertEqual(
            guide["mini_navi"],
            {"voice_text": "既存の読み上げ文", "text": "新本文"},
        )

    def test_poe2_empty_text_keeps_unexposed_voice_text(self):
        guide = {
            "mini_navi": {
                "text": "旧本文",
                "voice_text": "既存の読み上げ文",
            },
        }
        dialog = self._track_dialog(MiniNaviEditorDialog(
            None,
            "PoE2テスト",
            [{"kind": "default", "title": "通常時", "guide": guide}],
            show_direction=False,
        ))

        dialog.section_editors[0]["editor"].clear()
        dialog.apply_to_sections()

        self.assertEqual(guide["mini_navi"], {"voice_text": "既存の読み上げ文"})

    def test_poe2_voice_text_can_be_edited_when_enabled(self):
        guide = {
            "mini_navi": {
                "text": "表示本文",
                "voice_text": "編集前の読み上げ",
            },
        }
        dialog = self._track_dialog(MiniNaviEditorDialog(
            None,
            "PoE2テスト",
            [{"kind": "default", "title": "通常時", "guide": guide}],
            show_direction=False,
            show_voice_text=True,
        ))

        item = dialog.section_editors[0]
        self.assertIsNotNone(item["voice_editor"])
        item["voice_editor"].setPlainText("編集後の読み上げ")
        dialog.apply_to_sections()

        self.assertEqual(
            guide["mini_navi"]["voice_text"], "編集後の読み上げ"
        )


if __name__ == "__main__":
    unittest.main()
