from unittest.mock import MagicMock, patch

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QGroupBox, QLabel

from src.ui.poetore_settings_dialog import PoetoreSettingsDialog
from src.ui.settings_dialog import SettingsDialog
from src.utils.poe_version_data import POE1, POE2


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def prevent_zone_master_write(monkeypatch):
    """設定保存テストが追跡中のエリア正本を書き換えないよう隔離する。"""
    monkeypatch.setattr(
        "src.ui.settings_dialog.save_zone_master_data", lambda *_args: None
    )


def test_settings_app_mode_uses_one_shared_startup_checkbox(monkeypatch, qapp):
    monkeypatch.setattr("src.ui.settings_dialog.save_zone_master_data", lambda *_args: None)
    dialog = SettingsDialog(current_config={
        "startup": {
            "preferred_mode": "poetore",
            "show_mode_selector": False,
        }
    })

    assert dialog.app_mode_radios["poetore"].isChecked()
    assert not dialog.skip_startup_selector_checkbox.isChecked()
    dialog.app_mode_radios["poenavi"].setChecked(True)
    dialog.skip_startup_selector_checkbox.setChecked(True)
    settings = dialog.get_settings()

    assert settings["startup"] == {
        "preferred_mode": "poenavi",
        "show_mode_selector": False,
        "windows_autostart_poetore": False,
    }
    assert settings["poe_version_mode"] == settings["poe_version"]
    dialog.close()


def test_unchanged_zone_master_is_not_rewritten(monkeypatch, qapp):
    save_zone_master = MagicMock()
    monkeypatch.setattr(
        "src.ui.settings_dialog.save_zone_master_data",
        save_zone_master,
    )
    dialog = SettingsDialog(current_config={"poe_version": POE2})
    try:
        dialog.get_settings()

        assert dialog.zone_data_changed is False
        save_zone_master.assert_not_called()
    finally:
        dialog.close()


def test_edited_town_zones_are_saved_and_marked_for_reload(monkeypatch, qapp):
    save_zone_master = MagicMock()
    monkeypatch.setattr(
        "src.ui.settings_dialog.save_zone_master_data",
        save_zone_master,
    )
    dialog = SettingsDialog(current_config={"poe_version": POE2})
    try:
        dialog.town_zones_edit.append("差分適用テスト用の街")
        dialog.get_settings()

        assert dialog.zone_data_changed is True
        save_zone_master.assert_called_once()
    finally:
        dialog.close()


def test_settings_dialog_uses_readable_shared_theme(qapp):
    dialog = SettingsDialog(current_config={})
    style = dialog.styleSheet()

    assert dialog.objectName() == "settingsDialog"
    assert dialog.property("dialogTheme") == "poenavi"
    assert "#B0FF7B" in style
    assert "#E6ECEA" in style
    assert "#E9FFBD" not in style
    assert "#111416" in style
    assert "#171B1D" in style
    assert "Noto Sans JP" in style
    assert "font-size: 13px" in style
    dialog.close()


def test_mini_navi_topmost_setting_uses_three_modes_and_poe_only_default(
    monkeypatch, qapp
):
    monkeypatch.setattr("src.ui.settings_dialog.save_zone_master_data", lambda *_args: None)
    dialog = SettingsDialog(current_config={"mini_guide_overlay": {}})
    try:
        assert [
            dialog.mini_navi_topmost_mode_combo.itemData(index)
            for index in range(dialog.mini_navi_topmost_mode_combo.count())
        ] == ["poe_only", "always", "never"]
        assert dialog.mini_navi_topmost_mode_combo.currentData() == "poe_only"
        assert dialog.mini_navi_topmost_mode_combo.width() == 250
        assert (
            dialog.mini_navi_topmost_mode_combo.styleSheet()
            == dialog.mini_navi_display_mode_combo.styleSheet()
        )

        dialog.mini_navi_topmost_mode_combo.setCurrentIndex(
            dialog.mini_navi_topmost_mode_combo.findData("always")
        )
        settings = dialog.get_settings()

        assert settings["mini_guide_overlay"]["topmost_mode"] == "always"
        assert "always_on_top" not in settings["mini_guide_overlay"]
    finally:
        dialog.close()


def test_main_topmost_setting_uses_same_three_modes(monkeypatch, qapp):
    monkeypatch.setattr("src.ui.settings_dialog.save_zone_master_data", lambda *_args: None)
    dialog = SettingsDialog(current_config={"topmost_mode": "poe_only"})
    try:
        assert [
            dialog.topmost_mode_combo.itemData(index)
            for index in range(dialog.topmost_mode_combo.count())
        ] == ["poe_only", "always", "never"]
        assert dialog.topmost_mode_combo.currentData() == "poe_only"
        assert dialog.topmost_mode_combo.width() == 250
        assert (
            dialog.topmost_mode_combo.styleSheet()
            == dialog.mini_navi_topmost_mode_combo.styleSheet()
        )

        dialog.topmost_mode_combo.setCurrentIndex(
            dialog.topmost_mode_combo.findData("never")
        )
        settings = dialog.get_settings()

        assert settings["topmost_mode"] == "never"
        assert "always_on_top" not in settings
    finally:
        dialog.close()


def test_mini_navi_position_reset_clears_standard_and_compact_positions(qapp):
    dialog = SettingsDialog(current_config={
        "mini_guide_overlay": {
            "position": {"x": 120, "y": 220},
            "width": 700,
            "height": 140,
            "compact_geometry": {
                "position": {"x": 30, "y": 40},
                "width": 420,
                "height": 100,
            },
        }
    })
    try:
        dialog.reset_mini_navi_position_button.click()
        settings = dialog.get_settings()["mini_guide_overlay"]

        assert "position" not in settings
        assert "compact_geometry" not in settings
        assert settings["width"] == 700
        assert settings["height"] == 140
        assert dialog.mini_navi_position_reset_note.text() == "保存時にリセットします"
        assert not dialog.reset_mini_navi_position_button.isEnabled()
    finally:
        dialog.close()


def test_general_group_titles_use_shared_left_aligned_style(qapp):
    dialog = SettingsDialog(current_config={})
    general_group_titles = {
        "PoE ログファイル",
        "起動設定",
        "ホットキー",
        "ウィンドウ設定（本体）",
    }
    groups = {
        group.title(): group
        for group in dialog.findChildren(QGroupBox)
        if group.title() in general_group_titles
    }

    assert groups.keys() == general_group_titles
    for group in groups.values():
        assert group.styleSheet() == ""

    assert "subcontrol-position: top left" in dialog.styleSheet()

    dialog.close()


def test_startup_position_reset_is_saved_and_enables_monitor_choice(qapp):
    dialog = SettingsDialog(current_config={
        "snap_to_right_edge": False,
        "reset_window_position_on_startup": True,
    })
    try:
        assert dialog.reset_window_position_on_startup_cb.isChecked()
        assert dialog.monitor_combo.isEnabled()
        assert (
            dialog.get_settings()["reset_window_position_on_startup"] is True
        )

        dialog.reset_window_position_on_startup_cb.setChecked(False)
        assert not dialog.monitor_combo.isEnabled()
    finally:
        dialog.close()


def test_poe_version_and_app_mode_are_in_one_startup_group(qapp):
    dialog = SettingsDialog(current_config={})
    groups = [group for group in dialog.findChildren(QGroupBox) if group.title() == "起動設定"]
    labels = [label.text() for label in groups[0].findChildren(QLabel)]
    assert len(groups) == 1
    assert "PoEバージョン" in labels
    assert "起動モード" in labels
    dialog.close()


def test_poENavi_startup_controls_do_not_show_poetore_autostart(qapp):
    dialog = SettingsDialog(current_config={})
    assert [radio.text() for radio in dialog.app_mode_radios.values()] == [
        "ぽえなび", "ぽえとれ"
    ]
    assert dialog.skip_startup_selector_checkbox.text() == "次回からこの設定で直接起動"
    layout = dialog.skip_startup_selector_checkbox.parentWidget().layout()
    direct_index = layout.indexOf(dialog.skip_startup_selector_checkbox)
    assert layout.itemAt(direct_index + 1).widget() is dialog.startup_change_note
    assert dialog.startup_change_note.text() == (
        "PoEバージョン・起動モードの変更は、次回起動時から適用されます。"
    )
    assert layout.count() == direct_index + 2
    assert not hasattr(dialog, "windows_autostart_poetore_checkbox")
    assert not hasattr(dialog, "windows_autostart_note")
    assert not hasattr(dialog, "poe_version_mode_combo")
    assert not hasattr(dialog, "app_mode_startup_combo")
    dialog.close()


def test_poENavi_settings_preserve_hidden_windows_poetore_autostart(qapp):
    dialog = SettingsDialog(current_config={
        "startup": {"windows_autostart_poetore": True}
    })

    assert not hasattr(dialog, "windows_autostart_poetore_checkbox")
    assert dialog.get_settings()["startup"]["windows_autostart_poetore"] is True
    dialog.close()


def test_fixed_startup_mode_selects_the_fixed_app(qapp):
    dialog = SettingsDialog(current_config={
        "startup": {"preferred_mode": "poenavi", "show_mode_selector": True}
    })
    dialog.app_mode_radios["poetore"].setChecked(True)
    dialog.skip_startup_selector_checkbox.setChecked(True)

    assert dialog.get_settings()["startup"] == {
        "preferred_mode": "poetore",
        "show_mode_selector": False,
        "windows_autostart_poetore": False,
    }
    dialog.close()


def test_poe2_enables_poetore_mode_and_fixed_startup(qapp):
    dialog = SettingsDialog(current_config={
        "poe_version": POE2,
        "poe_version_mode": POE2,
        "startup": {"preferred_mode": "poetore", "show_mode_selector": False},
    })

    assert dialog.app_mode_radios["poetore"].isEnabled()
    assert dialog.app_mode_radios["poetore"].isChecked()
    assert dialog.skip_startup_selector_checkbox.isChecked()
    assert dialog.get_settings()["startup"] == {
        "preferred_mode": "poetore",
        "show_mode_selector": False,
        "windows_autostart_poetore": False,
    }
    dialog.close()


def test_legacy_partially_fixed_startup_defaults_to_showing_selector(qapp):
    dialog = SettingsDialog(current_config={
        "poe_version": POE2,
        "poe_version_mode": "ask",
        "startup": {"preferred_mode": "poetore", "show_mode_selector": False},
    })

    assert not dialog.skip_startup_selector_checkbox.isChecked()
    settings = dialog.get_settings()
    assert settings["poe_version_mode"] == "ask"
    assert settings["startup"]["show_mode_selector"] is True
    dialog.close()


def test_general_settings_save_note_is_at_bottom(qapp):
    dialog = SettingsDialog(current_config={})
    note = dialog.findChild(QLabel, "generalSettingsSaveNote")
    layout = note.parentWidget().layout()

    assert "変更は保存後すぐ反映されます" in note.text()
    assert "保存後に再起動を確認します" in note.text()
    assert layout.indexOf(note) == layout.count() - 2
    assert layout.itemAt(layout.count() - 1).spacerItem() is not None
    dialog.close()


def test_general_settings_does_not_expose_poetore_result_position_reset(monkeypatch, qapp):
    monkeypatch.setattr("src.ui.settings_dialog.save_zone_master_data", lambda *_args: None)
    dialog = SettingsDialog(current_config={
        "poetore": {
            "league": "Standard",
            "result_positions": {
                "stash": {"x_ratio": 0.2, "y_ratio": 0.3},
                "inventory": {"x_ratio": 0.8, "y_ratio": 0.4},
            },
        }
    })

    poetore = dialog.get_settings()["poetore"]

    assert poetore["league"] == "Standard"
    assert poetore["result_positions"] == {
        "stash": {"x_ratio": 0.2, "y_ratio": 0.3},
        "inventory": {"x_ratio": 0.8, "y_ratio": 0.4},
    }
    assert not hasattr(dialog, "reset_poetore_result_positions_button")
    dialog.close()


def test_voicevox_is_off_by_default_and_visible_only_for_poe2(monkeypatch, qapp):
    monkeypatch.setattr("src.ui.settings_dialog.save_zone_master_data", lambda *_args: None)
    dialog = SettingsDialog(current_config={"poe_version": POE2})
    assert dialog.voicevox_group.isVisibleTo(dialog)
    assert not dialog.voicevox_enabled_cb.isChecked()
    assert dialog.voicevox_speed_spin.value() == 1.2
    assert dialog.voicevox_speed_spin.singleStep() == 0.05
    assert dialog.voicevox_speed_spin.decimals() == 2
    assert dialog.voicevox_pause_length_spin.value() == 1.5
    assert dialog.voicevox_pause_length_spin.singleStep() == 0.05
    assert dialog.voicevox_pause_length_spin.decimals() == 2
    assert dialog.voicevox_post_phoneme_spin.value() == 0.3
    assert dialog.voicevox_post_phoneme_spin.singleStep() == 0.01
    assert dialog.voicevox_post_phoneme_spin.decimals() == 2
    labels = {label.text() for label in dialog.voicevox_group.findChildren(QLabel)}
    assert "読点の無音時間の長さ:" in labels
    assert "読点等の無音時間の長さ:" not in labels
    assert "文末の無音時間の長さ:" in labels
    assert dialog.voicevox_volume_spin.singleStep() == 0.1
    assert dialog.voicevox_volume_spin.decimals() == 1
    assert dialog.get_settings()["voicevox"] == {
        "enabled": False,
        "speaker_id": 3,
        "speed_scale": 1.2,
        "pause_length_scale": 1.5,
        "post_phoneme_length": 0.3,
        "volume_scale": 1.0,
    }
    dialog._on_poe_version_changed(POE1, True)
    assert not dialog.voicevox_group.isVisible()
    dialog.close()


def test_monastery_hotkey_is_visible_only_for_poe1(monkeypatch, qapp):
    monkeypatch.setattr("src.ui.settings_dialog.save_zone_master_data", lambda *_args: None)
    dialog = SettingsDialog(current_config={"poe_version": POE2})

    assert not dialog.monastery_row.isVisibleTo(dialog)
    assert not dialog.map_check_row.isVisibleTo(dialog)
    assert not dialog.gem_shop_search_settings.isVisibleTo(dialog)

    dialog._on_poe_version_changed(POE1, True)
    assert dialog.monastery_row.isVisibleTo(dialog)
    assert dialog.map_check_row.isVisibleTo(dialog)
    assert dialog.gem_shop_search_settings.isVisibleTo(dialog)
    dialog.close()


def test_poe2_hidden_monastery_hotkey_is_not_checked_for_duplicates(qapp):
    dialog = SettingsDialog(current_config={
        "poe_version": POE2,
        "hotkeys": {
            "start_stop": "F7",
            "reset": "F8",
            "lap": "none",
            "undo_lap": "none",
            "click_through": "F6",
            "logout": "none",
            "exit": "F5",
            "monastery": "F12",
            "search_string_test": "F12",
            "poetore_capture": "alt+d",
            "poetore_auto_hide": "ctrl+d",
            "poetore_close": "alt+w",
            "map_check": "alt+f",
            "gem_shop_search": "F2",
            "cheat_sheets_toggle": "shift+space",
        },
    })

    with patch("src.ui.settings_dialog.QMessageBox.warning") as warning:
        dialog.accept()

    warning.assert_not_called()
    assert dialog.result() == QDialog.Accepted
    dialog.close()


def test_settings_uses_dedicated_dialog_for_visible_hotkey_duplicates(qapp):
    dialog = SettingsDialog(current_config={
        "poe_version": POE2,
        "hotkeys": {
            "exit": "F12",
            "search_string_test": "F12",
            "monastery": "F12",
        },
    })

    with patch(
        "src.ui.settings_dialog.show_hotkey_duplicate_dialog"
    ) as duplicate_dialog:
        dialog.accept()

    assert dialog.result() != QDialog.Accepted
    duplicate_dialog.assert_called_once()
    assert duplicate_dialog.call_args.args[1] == {
        "f12": ["exit", "search_string_test"]
    }
    assert duplicate_dialog.call_args.args[2]["search_string_test"] == (
        "検索文字列の貼り付け"
    )
    dialog.close()


@pytest.mark.parametrize(
    ("dialog_type", "button_name", "module"),
    [
        (SettingsDialog, "poetore_capture_chat_btn", "settings_dialog"),
        (PoetoreSettingsDialog, "capture_chat_hotkey", "poetore_settings_dialog"),
    ],
)
def test_poe2_chat_capture_hotkey_visibility_save_and_duplicates(
    qapp, dialog_type, button_name, module
):
    dialog = dialog_type(current_config={
        "poe_version": POE1,
        "hotkeys": {"exit": "alt+j", "reset": "F8"},
    })
    button = getattr(dialog, button_name)
    if dialog_type is SettingsDialog:
        row = dialog.poetore_capture_chat_row
        label = row.findChild(QLabel)
    else:
        row = button
        label = dialog.capture_chat_label

    assert row.isHidden()
    assert button.key_text == "alt+g"
    assert button.toolTip() == label.toolTip()
    assert all(text in button.toolTip() for text in ("閉じ", "空", "Enter", "送信"))

    dialog.poe_version_radios[POE2].setChecked(True)
    assert not row.isHidden()
    assert not label.isHidden()
    button.setChecked(True)
    QTest.keyClick(button, Qt.Key_J, Qt.AltModifier)
    assert dialog.get_settings()["hotkeys"]["poetore_capture_chat"].lower() == "alt+j"

    with patch(f"src.ui.{module}.show_hotkey_duplicate_dialog") as duplicate:
        dialog.accept()
        duplicate.assert_called_once()
        _, conflicts, labels, widgets = duplicate.call_args.args
        assert conflicts == {"alt+j": ["exit", "poetore_capture_chat"]}
        assert labels["poetore_capture_chat"] + ":" == label.text()
        assert widgets["poetore_capture_chat"] is button
        assert dialog.result() != QDialog.Accepted

        duplicate.reset_mock()
        dialog.poe_version_radios[POE1].setChecked(True)
        assert row.isHidden()
        dialog.accept()
        duplicate.assert_not_called()

    assert dialog.result() == QDialog.Accepted
    saved_hotkeys = dialog.get_settings()["hotkeys"]
    assert saved_hotkeys["poetore_capture_chat"].lower() == "alt+j"
    dialog.close()

    reopened = dialog_type(current_config={"poe_version": POE2, "hotkeys": saved_hotkeys})
    assert getattr(reopened, button_name).key_text.lower() == "alt+j"
    reopened.close()


@pytest.mark.parametrize(
    ("dialog_type", "button_name", "module"),
    [
        (SettingsDialog, "poetore_close_chat_btn", "settings_dialog"),
        (PoetoreSettingsDialog, "close_chat_hotkey", "poetore_settings_dialog"),
    ],
)
def test_poe2_chat_close_hotkey_visibility_save_and_duplicates(
    qapp, dialog_type, button_name, module
):
    dialog = dialog_type(current_config={
        "poe_version": POE1,
        "hotkeys": {"reset": "F8"},
    })
    button = getattr(dialog, button_name)
    if dialog_type is SettingsDialog:
        label = dialog.poetore_close_chat_row.findChild(QLabel)
    else:
        label = dialog.close_chat_label

    assert not button.isVisibleTo(dialog)
    assert not label.isVisibleTo(dialog)
    assert button.key_text == "none"
    assert label.text() == "ぽえとれを閉じる（チャット経由）:"

    dialog.poe_version_radios[POE2].setChecked(True)
    assert button.isVisibleTo(dialog)
    assert label.isVisibleTo(dialog)
    button.setChecked(True)
    QTest.keyClick(button, Qt.Key_W, Qt.AltModifier)

    with patch(f"src.ui.{module}.show_hotkey_duplicate_dialog") as duplicate:
        dialog.accept()
        duplicate.assert_called_once()
        _, conflicts, labels, widgets = duplicate.call_args.args
        assert conflicts == {"alt+w": ["poetore_close", "poetore_close_chat"]}
        assert labels["poetore_close_chat"] + ":" == label.text()
        assert widgets["poetore_close_chat"] is button
        assert dialog.result() != QDialog.Accepted

        duplicate.reset_mock()
        dialog.poe_version_radios[POE1].setChecked(True)
        assert not button.isVisibleTo(dialog)
        assert not label.isVisibleTo(dialog)
        dialog.accept()
        duplicate.assert_not_called()

    assert dialog.result() == QDialog.Accepted
    saved_hotkeys = dialog.get_settings()["hotkeys"]
    assert saved_hotkeys["poetore_close_chat"].lower() == "alt+w"
    dialog.close()

    reopened = dialog_type(current_config={"poe_version": POE2, "hotkeys": saved_hotkeys})
    button = getattr(reopened, button_name)
    assert button.key_text.lower() == "alt+w"
    button.setChecked(True)
    QTest.keyClick(button, Qt.Key_J, Qt.AltModifier)
    reopened.accept()
    assert reopened.result() == QDialog.Accepted
    assert reopened.get_settings()["hotkeys"]["poetore_close_chat"].lower() == "alt+j"
    reopened.close()


def test_poe1_route_settings_are_visible_only_for_poe1(monkeypatch, qapp):
    monkeypatch.setattr("src.ui.settings_dialog.save_zone_master_data", lambda *_args: None)
    dialog = SettingsDialog(current_config={
        "poe_version": POE2,
        "poe1_route_act3": "library_detour",
        "poe1_route_act8": "underbelly",
    })

    assert not dialog.poe1_route_act3_row_widget.isVisibleTo(dialog)
    assert not dialog.poe1_route_act8_row_widget.isVisibleTo(dialog)

    dialog._on_poe_version_changed(POE1, True)
    assert dialog.poe1_route_act3_row_widget.isVisibleTo(dialog)
    assert dialog.poe1_route_act8_row_widget.isVisibleTo(dialog)
    assert dialog.poe1_route_act3_combo.currentData() == "library_detour"
    assert dialog.poe1_route_act8_combo.currentData() == "underbelly"

    dialog._on_poe_version_changed(POE2, True)
    assert not dialog.poe1_route_act3_row_widget.isVisibleTo(dialog)
    assert not dialog.poe1_route_act8_row_widget.isVisibleTo(dialog)
    settings = dialog.get_settings()
    assert settings["poe1_route_act3"] == "library_detour"
    assert settings["poe1_route_act8"] == "underbelly"
    dialog.close()


def test_poe1_settings_preserve_voicevox_without_exposing_it(monkeypatch, qapp):
    monkeypatch.setattr("src.ui.settings_dialog.save_zone_master_data", lambda *_args: None)
    existing = {"enabled": True, "speaker_id": 8, "speed_scale": 1.3, "volume_scale": 0.7}
    dialog = SettingsDialog(current_config={"poe_version": POE1, "voicevox": existing})
    assert not dialog.voicevox_group.isVisibleTo(dialog)
    assert dialog.get_settings()["voicevox"] == existing
    dialog.close()
