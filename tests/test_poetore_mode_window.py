import json
from unittest.mock import MagicMock, call, patch

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QPushButton,
    QSystemTrayIcon,
)

from src.poetore.exchange_catalog import exchange_catalog_by_id
from src.poetore.trade import TradeLeague
from src.ui.poetore_mode_window import (
    PoetoreModeWindow,
    _expedition_icon,
    _heist_curio_icon,
)
from src.update.release_client import ReleaseInfo
from src.utils.poe_version_data import POE1, POE2
from src.version import APP_VERSION


def test_main_header_shows_short_poe_version_four_pixels_smaller_than_title():
    app = QApplication.instance() or QApplication([])

    for poe_version, expected in (
        (POE1, "（PoE1）"),
        (POE2, "（PoE2）"),
    ):
        with patch(
            "src.ui.poetore_mode_window.ConfigManager.load_config",
            return_value={"poe_version": poe_version, "hotkeys": {}},
        ), patch(
            "src.ui.poetore_mode_window.GlobalHotkeyService",
        ), patch.object(PoetoreModeWindow, "refresh_currency_rate"):
            window = PoetoreModeWindow()

        window.show()
        app.processEvents()
        assert window.title_label.text() == "ぽえとれ"
        assert window.mode_label.text() == expected
        assert window.title_label.width() >= window.title_label.sizeHint().width()
        assert window.mode_label.width() >= window.mode_label.sizeHint().width()
        assert (
            window.mode_label.font().pixelSize()
            == window.title_label.font().pixelSize() - 4
        )
        assert window.mode_label.palette().color(
            window.mode_label.foregroundRole()
        ) == window.title_label.palette().color(
            window.title_label.foregroundRole()
        )
        window.close()
        app.processEvents()


def test_compact_home_puts_hotkey_guide_before_exchange_rate():
    app = QApplication.instance() or QApplication([])
    config = {
        "poe_version": POE1,
        "hotkeys": {
            "poetore_capture": "alt+d",
            "poetore_auto_hide": "ctrl+d",
        },
    }
    with patch(
        "src.ui.poetore_mode_window.ConfigManager.load_config",
        return_value=config,
    ), patch(
        "src.ui.poetore_mode_window.GlobalHotkeyService",
    ), patch.object(PoetoreModeWindow, "refresh_currency_rate"):
        window = PoetoreModeWindow()

    try:
        window.resize(500, 300)
        window.show()
        app.processEvents()
        assert window.capture_hint.y() < window.rate_panel.y()
        assert window.capture_hint.text() == (
            "ゲーム内でアイテムにカーソルを合わせて価格チェック\n"
            "Alt + D：結果を開く  /  Ctrl + D：一時表示"
        )
        assert "background: #1a2220" in window.capture_hint.styleSheet()
        if len(window.rate_panel.row_widgets) == 1:
            assert window.rate_panel.add_button.isHidden()
            window.resize(558, 360)
            app.processEvents()
            assert window.rate_panel.add_button.isVisible()
    finally:
        window.close()
        app.processEvents()


def test_poe2_header_omits_shelved_market_search_entry():
    app = QApplication.instance() or QApplication([])
    with patch(
        "src.ui.poetore_mode_window.ConfigManager.load_config",
        return_value={"poe_version": POE2, "hotkeys": {}},
    ), patch(
        "src.ui.poetore_mode_window.GlobalHotkeyService",
    ), patch.object(PoetoreModeWindow, "refresh_currency_rate"):
        window = PoetoreModeWindow()

    try:
        window.show()
        app.processEvents()
        assert not hasattr(window, "market_search_button")
        assert window.findChild(QLabel, "poetoreMarketSearchHint") is None
        assert window.height() == 338
        assert window.rate_panel.height() >= window.rate_panel.minimumSizeHint().height()
    finally:
        window.close()
        app.processEvents()


def test_poe2_market_header_keeps_four_rate_rows_visible():
    app = QApplication.instance() or QApplication([])
    catalog_ids = list(exchange_catalog_by_id(POE2))
    pairs = [
        {
            "left_item_id": catalog_ids[index],
            "right_item_id": catalog_ids[index + 4],
        }
        for index in range(4)
    ]
    config = {
        "poe_version": POE2,
        "hotkeys": {},
        "poetore": {"exchange_rate_pairs": {POE1: [], POE2: pairs}},
    }
    with patch(
        "src.ui.poetore_mode_window.ConfigManager.load_config",
        return_value=config,
    ), patch(
        "src.ui.poetore_mode_window.GlobalHotkeyService",
    ), patch.object(PoetoreModeWindow, "refresh_currency_rate"):
        window = PoetoreModeWindow()

    try:
        window.show()
        app.processEvents()
        assert len(window.rate_panel.row_widgets) == 4
        assert window.height() == 482
        assert window.rate_panel.height() >= window.rate_panel.minimumSizeHint().height()
        assert all(row.isVisibleTo(window) for row in window.rate_panel.row_widgets)
    finally:
        window.close()
        app.processEvents()


def test_exchange_rate_manage_button_sits_immediately_after_heading():
    app = QApplication.instance() or QApplication([])
    with patch(
        "src.ui.poetore_mode_window.ConfigManager.load_config",
        return_value={"poe_version": POE2, "hotkeys": {}},
    ), patch(
        "src.ui.poetore_mode_window.GlobalHotkeyService",
    ), patch.object(PoetoreModeWindow, "refresh_currency_rate"):
        window = PoetoreModeWindow()

    try:
        window.show()
        app.processEvents()
        heading = window.rate_panel.title_label
        manage = window.rate_panel.manage_button
        gap = manage.geometry().left() - heading.geometry().right() - 1
        assert 0 <= gap <= 12
        # Windows Japanese font metrics can place the end of this left-hand
        # group a few pixels beyond the mathematical panel midpoint.  Verify
        # the actual layout intent instead: 管理 stays attached to the heading,
        # with a meaningful stretch separating it from the right-side toggle.
        stretch_gap = (
            window.rate_panel.collapse_button.geometry().left()
            - manage.geometry().right()
            - 1
        )
        assert stretch_gap >= manage.geometry().width()
    finally:
        window.close()
        app.processEvents()


def test_poetore_update_banner_uses_notified_version_and_hourly_check():
    app = QApplication.instance() or QApplication([])
    config = {
        "poe_version": POE1,
        "hotkeys": {},
        "notified_update_version": "9.9.9",
    }

    with patch(
        "src.ui.poetore_mode_window.ConfigManager.load_config",
        return_value=config,
    ), patch(
        "src.ui.poetore_mode_window.GlobalHotkeyService",
    ), patch.object(PoetoreModeWindow, "refresh_currency_rate"):
        window = PoetoreModeWindow()

    window.show()
    app.processEvents()
    assert window.update_button.isVisible()
    assert window.update_button.text() == "↑ v9.9.9 アップデートあり　更新する"
    assert window.update_button.objectName() == "poetoreUpdateButton"
    assert window.update_button.minimumHeight() == 40
    body_layout = window.update_button.parentWidget().layout()
    assert body_layout.indexOf(window.capture_hint) < body_layout.indexOf(
        window.update_button
    )
    assert window._update_check_timer.interval() == 60 * 60 * 1000
    assert window._update_check_timer.isActive()

    with patch.object(window._background_update_controller, "check") as check:
        window._update_check_timer.timeout.emit()
    check.assert_called_once_with(False)

    with patch(
        "src.update.startup_gate.run_manual_update_check",
        return_value=True,
    ) as manual_check:
        window.update_button.click()
    manual_check.assert_called_once_with(window.config, window)
    assert window._update_check_timer.isActive()

    window.close()
    app.processEvents()


def test_poetore_update_banner_appears_when_periodic_check_finds_release():
    app = QApplication.instance() or QApplication([])
    config = {
        "poe_version": POE1,
        "hotkeys": {},
        "notified_update_version": APP_VERSION,
    }

    with patch(
        "src.ui.poetore_mode_window.ConfigManager.load_config",
        return_value=config,
    ), patch(
        "src.ui.poetore_mode_window.GlobalHotkeyService",
    ), patch.object(PoetoreModeWindow, "refresh_currency_rate"):
        window = PoetoreModeWindow()

    assert window.update_button.isHidden()
    release = ReleaseInfo(
        version="9.9.9",
        notes="test",
        page_url="https://example.com/release",
        zip_url="https://example.com/PoENavi.zip",
        checksum_url="https://example.com/PoENavi.zip.sha256",
    )
    with patch(
        "src.ui.poetore_mode_window.ConfigManager.save_config"
    ) as save_config:
        window._handle_background_update_result(release, False)

    assert config["notified_update_version"] == "9.9.9"
    save_config.assert_called_once_with(config)
    assert not window.update_button.isHidden()
    assert "v9.9.9" in window.update_button.text()
    window._handle_background_update_failure("offline", False)
    assert not window.update_button.isHidden()

    window.close()
    app.processEvents()


def test_poetore_mode_starts_only_common_and_poetore_services():
    app = QApplication.instance() or QApplication([])
    config = {
        "hotkeys": {
            "exit": "F5",
            "monastery": "F12",
            "poetore_capture": "alt+d",
            "poetore_auto_hide": "ctrl+d",
            "map_check": "alt+f",
            "cheat_sheets_toggle": "shift+space",
            "start_stop": "F7",
        },
    }

    with patch(
        "src.ui.poetore_mode_window.ConfigManager.load_config",
        return_value=config,
    ), patch(
        "src.ui.poetore_mode_window.GlobalHotkeyService"
    ) as hotkey_class, patch(
        "src.ui.poetore_mode_window.StashTabScrollController"
    ) as stash_class, patch(
        "src.ui.poetore_mode_window.ForegroundSuppressedHotkeyService"
    ) as suppressed_class, patch(
        "src.ui.poetore_mode_window.suppressed_hotkeys_supported",
        return_value=True,
    ):
        hotkey_service = MagicMock()
        hotkey_service.command.connect = MagicMock()
        hotkey_class.return_value = hotkey_service
        with patch.object(PoetoreModeWindow, "refresh_currency_rate"):
            window = PoetoreModeWindow()

    supplied_hotkeys = hotkey_class.call_args.args[0]
    assert hotkey_class.call_args.kwargs["action_filter"] is not None
    assert supplied_hotkeys == {
        "exit": "F5",
        "search_string_test": "F4",
        "monastery": "F12",
        "poetore_auto_hide": "ctrl+d",
        "map_check": "alt+f",
        "cheat_sheets_toggle": "shift+space",
    }
    suppressed_class.assert_called_once()
    args = suppressed_class.call_args.args
    kwargs = suppressed_class.call_args.kwargs
    assert args == ("poetore_capture", "alt+d")
    assert kwargs["parent"] is window
    assert callable(kwargs["result_window_checker"])
    assert callable(kwargs["poe_target_getter"])
    suppressed_class.return_value.start.assert_called_once_with()
    stash_class.assert_called_once_with(enabled=True)
    stash_class.return_value.start.assert_called_once_with()
    assert not hasattr(window, "log_watcher")
    assert not hasattr(window, "mini_navi_overlay")
    assert not hasattr(window, "timer")
    assert "currency_rate_refresh" in window.active_service_names
    assert "stash_tab_scroll" in window.active_service_names
    header_buttons = (
        window.memo_button,
        window.search_presets_button,
        window.heist_settings_button,
        window.expedition_settings_button,
        window.desecration_settings_button,
        window.map_mods_button,
        window.cheat_sheets_button,
        window.settings_button,
    )
    assert window.header_action_buttons == header_buttons
    assert window.focus_button.text() == "隠れ家滞在通知\nOFF"
    assert window.focus_button.size().width() == 108
    assert window.focus_button.size().height() == 35
    assert "text-align: center" in window.centralWidget().styleSheet()
    assert window._hideout_notification is None
    assert all(button.text() == "" for button in header_buttons)
    assert all(not button.icon().isNull() for button in header_buttons)
    assert all(button.iconSize() == QSize(24, 24) for button in header_buttons)
    assert all(button.focusPolicy() == Qt.NoFocus for button in header_buttons)
    icon_images = [
        button.icon().pixmap(QSize(24, 24)).toImage() for button in header_buttons
    ]
    assert all(image != icon_images[0] for image in icon_images[1:])
    assert window.memo_button.size().width() == 35
    assert window.memo_button.size().height() == 35
    assert all(
        button.height() == window.focus_button.height()
        for button in header_buttons
    )
    assert window.divine_rate_value.text() == "最新データを取得できません"
    assert window.divine_rate_value.alignment() == Qt.AlignCenter
    assert window.minimumWidth() >= 600
    assert window.width() == window.minimumWidth()
    assert window.windowFlags() & Qt.FramelessWindowHint
    assert window.capture_hint.text() == (
        "ゲーム内でアイテムにカーソルを合わせて価格チェック\n"
        "Alt + D：結果を開く  /  Ctrl + D：一時表示"
    )
    minimize_button = window.findChild(QPushButton, "poetoreMinimizeButton")
    close_button = window.findChild(QPushButton, "poetoreCloseButton")
    assert minimize_button.text() == "─"
    assert close_button.text() == "✕"
    assert minimize_button.focusPolicy() == Qt.NoFocus
    assert close_button.focusPolicy() == Qt.NoFocus
    assert window.rate_refresh_button.text() == "最新データ確認"
    assert window.rate_refresh_button.focusPolicy() == Qt.NoFocus
    assert window.tray_icon.toolTip() == "ぽえとれ"
    assert [
        action.text() for action in window.tray_icon.contextMenu().actions()
        if not action.isSeparator()
    ] == ["ぽえとれを表示", "設定", "終了"]
    hotkey_service.start.assert_called_once()
    window.close()
    app.processEvents()
    stash_class.return_value.stop.assert_called_once_with()


def test_search_presets_button_is_immediately_right_of_memo_for_poe2():
    app = QApplication.instance() or QApplication([])
    with patch(
        "src.ui.poetore_mode_window.ConfigManager.load_config",
        return_value={"poe_version": POE2, "hotkeys": {}},
    ), patch(
        "src.ui.poetore_mode_window.GlobalHotkeyService",
    ), patch.object(PoetoreModeWindow, "refresh_currency_rate"):
        window = PoetoreModeWindow()

    window.show()
    app.processEvents()
    assert window.header_action_buttons[:3] == (
        window.memo_button,
        window.search_presets_button,
        window.expedition_settings_button,
    )
    assert window.search_presets_button.isVisibleTo(window)
    assert not window.search_presets_button.icon().isNull()
    assert window.search_presets_button.toolTip() == (
        "検索プリセット（装備・ウェイストーン・石板）"
    )
    assert window.expedition_settings_button.isVisibleTo(window)
    assert window.expedition_settings_button.toolTip() == (
        "エクスペ報酬チェック設定を開く"
    )
    visible_header_buttons = [
        window.focus_button,
        *(
            button
            for button in window.header_action_buttons
            if button.isVisibleTo(window)
        ),
    ]
    assert all(
        left.geometry().right() < right.geometry().left()
        for left, right in zip(
            visible_header_buttons,
            visible_header_buttons[1:],
        )
    )
    assert visible_header_buttons[-1].geometry().right() < window.width()
    window.close()
    app.processEvents()


def test_search_presets_button_is_immediately_right_of_memo_for_poe1():
    app = QApplication.instance() or QApplication([])
    with patch(
        "src.ui.poetore_mode_window.ConfigManager.load_config",
        return_value={"poe_version": POE1, "hotkeys": {}},
    ), patch(
        "src.ui.poetore_mode_window.GlobalHotkeyService",
    ), patch.object(PoetoreModeWindow, "refresh_currency_rate"):
        window = PoetoreModeWindow()

    window.show()
    app.processEvents()
    assert window.header_action_buttons[:3] == (
        window.memo_button,
        window.search_presets_button,
        window.heist_settings_button,
    )
    assert window.search_presets_button.isVisibleTo(window)
    assert not window.search_presets_button.icon().isNull()
    assert window.heist_settings_button.isVisibleTo(window)
    assert not window.heist_settings_button.icon().isNull()
    assert window.heist_settings_button.toolTip() == "ハイスト報酬OCR設定を開く"
    assert not _heist_curio_icon().isNull()
    window.close()
    app.processEvents()


def test_search_preset_manager_uses_shared_poe2_storage():
    window = MagicMock()
    window.poe_version = POE2
    window._search_preset_dialog = None
    window._search_presets_path.return_value = "shared-presets.json"

    with patch(
        "src.ui.vendor_search_dialog.VendorSearchPresetDialog"
    ) as dialog_class:
        PoetoreModeWindow.open_search_preset_manager(window)

    dialog_class.assert_called_once_with(
        window,
        presets_path="shared-presets.json",
        poe_version=POE2,
    )
    dialog_class.return_value.show.assert_called_once_with()


def test_poe2_search_preset_path_uses_same_migrated_user_file_as_main_window():
    window = MagicMock()
    window.poe_version = POE2

    with patch(
        "src.ui.poetore_mode_window.ConfigManager.migrate_renamed_user_file",
        return_value="shared-presets.json",
    ) as migrate:
        path = PoetoreModeWindow._search_presets_path(window)

    assert path == "shared-presets.json"
    migrate.assert_called_once_with(
        "vendor_search_presets.json",
        "vendor_search_presets_poe2.json",
    )


def test_search_presets_header_button_opens_manager():
    app = QApplication.instance() or QApplication([])
    with patch(
        "src.ui.poetore_mode_window.ConfigManager.load_config",
        return_value={"poe_version": POE2, "hotkeys": {}},
    ), patch(
        "src.ui.poetore_mode_window.GlobalHotkeyService",
    ), patch.object(
        PoetoreModeWindow, "refresh_currency_rate"
    ), patch.object(
        PoetoreModeWindow, "open_search_preset_manager"
    ) as open_manager:
        window = PoetoreModeWindow()
        window.search_presets_button.click()

    open_manager.assert_called_once_with()
    window.close()
    app.processEvents()


def test_load_search_presets_preserves_map_kind_and_enabled_filter(tmp_path):
    presets_path = tmp_path / "vendor_search_presets_poe2.json"
    presets_path.write_text(
        json.dumps(
            {
                "presets": [
                    {
                        "name": "危険Map",
                        "query": "reflect|regen",
                        "enabled": True,
                        "kind": "map",
                    },
                    {
                        "name": "無効",
                        "query": "hidden",
                        "enabled": False,
                        "kind": "equipment",
                    },
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    window = MagicMock()
    window.poe_version = POE2
    window._search_presets_path.return_value = str(presets_path)

    presets = PoetoreModeWindow._load_search_presets(window, enabled_only=True)

    assert presets == [
        {
            "name": "危険Map",
            "query": "reflect|regen",
            "enabled": True,
            "kind": "map",
        }
    ]


def test_search_preset_hotkey_opens_picker_for_external_foreground_window():
    choices = [
        {
            "name": "危険Map",
            "query": "reflect|regen",
            "enabled": True,
            "kind": "map",
        }
    ]
    window = MagicMock()
    window._search_string_test_dialog = None
    window._load_search_presets.return_value = choices
    window._external_foreground_window.return_value = 1234

    with patch(
        "src.ui.search_paste_dialog.SearchStringPasteTestDialog"
    ) as dialog_class:
        PoetoreModeWindow.open_search_string_paste_test(window)

    dialog_class.assert_called_once_with(1234, choices, window)
    dialog_class.return_value.show.assert_called_once_with()
    dialog_class.return_value.raise_.assert_called_once_with()
    dialog_class.return_value.activateWindow.assert_called_once_with()


def test_repeated_search_preset_hotkey_reuses_original_target_window():
    choices = [{"name": "Map", "query": "reflect", "enabled": True}]
    existing = MagicMock()
    existing.target_hwnd = 4321
    window = MagicMock()
    window._search_string_test_dialog = existing
    window._load_search_presets.return_value = choices

    with patch(
        "src.ui.search_paste_dialog.SearchStringPasteTestDialog"
    ) as dialog_class:
        PoetoreModeWindow.open_search_string_paste_test(window)

    existing.hide.assert_called_once_with()
    existing.close.assert_called_once_with()
    window._external_foreground_window.assert_not_called()
    dialog_class.assert_called_once_with(4321, choices, window)


def test_expedition_icon_has_two_upper_curls_and_one_lower_curl():
    QApplication.instance() or QApplication([])
    image = _expedition_icon().pixmap(QSize(24, 24)).toImage()

    def opaque_pixels(left, top, right, bottom):
        return sum(
            image.pixelColor(x, y).alpha() > 20
            for y in range(top, bottom)
            for x in range(left, right)
        )

    top_center = opaque_pixels(8, 0, 16, 8)
    bottom_center = opaque_pixels(8, 16, 16, 24)
    assert bottom_center > top_center * 2


def test_poetore_mode_starts_capture_and_stash_scroll_services_for_poe2():
    app = QApplication.instance() or QApplication([])
    config = {
        "poe_version": POE2,
        "hotkeys": {
            "poetore_capture": "alt+d",
            "poetore_auto_hide": "ctrl+d",
            "map_check": "alt+f",
        },
    }

    with patch(
        "src.ui.poetore_mode_window.ConfigManager.load_config",
        return_value=config,
    ), patch(
        "src.ui.poetore_mode_window.GlobalHotkeyService"
    ) as hotkey_class, patch(
        "src.ui.poetore_mode_window.StashTabScrollController"
    ) as stash_class, patch.object(
        PoetoreModeWindow, "refresh_currency_rate"
    ), patch(
        "src.poetore.ui.prepare_poetore_window"
    ) as prepare_window, patch(
        "src.ui.poetore_mode_window.is_feature_supported",
        side_effect=lambda feature, _version: feature != "map_check",
    ), patch(
        "src.ui.poetore_mode_window.suppressed_hotkeys_supported", return_value=False,
    ):
        window = PoetoreModeWindow()

    supplied_hotkeys = hotkey_class.call_args.args[0]
    assert "poetore_capture" in supplied_hotkeys
    assert "poetore_auto_hide" in supplied_hotkeys
    assert "map_check" not in supplied_hotkeys
    assert "monastery" not in supplied_hotkeys
    assert not window.map_mods_button.isVisibleTo(window)
    stash_class.assert_called_once_with(enabled=True)
    prepare_window.assert_called_once_with(window, prewarm=False)
    assert window.rate_panel.title_label.text() == "カレンシー交換レート（1件）"
    assert len(window.rate_panel.row_widgets) == 1
    window.close()
    app.processEvents()


def test_poe2_expedition_hotkey_starts_only_when_feature_is_enabled():
    app = QApplication.instance() or QApplication([])
    config = {
        "poe_version": POE2,
        "hotkeys": {"expedition_reward_ocr": "alt+e"},
        "poetore": {
            "screen_reading": {"enabled": True},
            "expedition_reward_overlay": {
                "region": {"left": 0.1, "top": 0.1, "right": 0.5, "bottom": 0.9},
            },
        },
    }
    controller = MagicMock()
    with patch(
        "src.ui.poetore_mode_window.ConfigManager.load_config", return_value=config,
    ), patch(
        "src.ui.poetore_mode_window.GlobalHotkeyService",
    ) as hotkey_class, patch(
        "src.ui.poetore_mode_window.ForegroundSuppressedHotkeyService",
    ) as suppressed_class, patch(
        "src.ui.poetore_mode_window.suppressed_hotkeys_supported", return_value=True,
    ), patch(
        "src.ui.poetore_mode_window.sys",
        platform="win32",
    ), patch.object(
        PoetoreModeWindow,
        "_ensure_expedition_reward_controller",
        return_value=controller,
    ), patch.object(PoetoreModeWindow, "refresh_currency_rate"):
        window = PoetoreModeWindow()

    assert "expedition_reward_ocr" not in hotkey_class.call_args.args[0]
    assert [call.args[:2] for call in suppressed_class.call_args_list] == [
        ("poetore_capture", "alt+d"),
        ("poetore_capture_chat", "alt+g"),
        ("expedition_reward_ocr", "alt+e"),
    ]
    assert suppressed_class.call_args_list[1].kwargs["allow_unmodified"] is True
    controller.warm_up.assert_called_once_with()
    window.close()
    app.processEvents()


def test_poe1_heist_ocr_starts_only_when_feature_is_enabled():
    app = QApplication.instance() or QApplication([])
    config = {
        "poe_version": POE1,
        "hotkeys": {"heist_curio_ocr": "alt+shift+h"},
        "poetore": {"heist_curio_ocr": {"enabled": True}},
    }
    controller = MagicMock()
    with patch(
        "src.ui.poetore_mode_window.ConfigManager.load_config", return_value=config,
    ), patch(
        "src.ui.poetore_mode_window.GlobalHotkeyService",
    ) as hotkey_class, patch(
        "src.ui.poetore_mode_window.suppressed_hotkeys_supported", return_value=False,
    ), patch(
        "src.ui.poetore_mode_window.sys", platform="win32",
    ), patch.object(
        PoetoreModeWindow, "_ensure_heist_curio_controller", return_value=controller,
    ), patch.object(PoetoreModeWindow, "refresh_currency_rate"):
        window = PoetoreModeWindow()

    assert hotkey_class.call_args.args[0]["heist_curio_ocr"] == "alt+shift+h"
    controller.warm_up.assert_called_once_with()
    window.close()
    app.processEvents()


def test_poe1_heist_ocr_stays_stopped_when_feature_is_disabled():
    app = QApplication.instance() or QApplication([])
    config = {
        "poe_version": POE1,
        "hotkeys": {"heist_curio_ocr": "alt+shift+h"},
        "poetore": {"heist_curio_ocr": {"enabled": False}},
    }
    with patch(
        "src.ui.poetore_mode_window.ConfigManager.load_config", return_value=config,
    ), patch(
        "src.ui.poetore_mode_window.GlobalHotkeyService"
    ) as hotkey_class, patch(
        "src.ui.poetore_mode_window.sys", platform="win32",
    ), patch.object(
        PoetoreModeWindow, "_ensure_heist_curio_controller"
    ) as ensure_controller, patch.object(PoetoreModeWindow, "refresh_currency_rate"):
        window = PoetoreModeWindow()

    assert "heist_curio_ocr" not in hotkey_class.call_args.args[0]
    ensure_controller.assert_not_called()
    window.close()
    app.processEvents()


def test_separate_ocr_services_receive_multi_modifier_hotkeys():
    app = QApplication.instance() or QApplication([])
    config = {
        "poe_version": POE2,
        "hotkeys": {
            "expedition_reward_ocr": "ctrl+shift+e",
            "desecration_tier_ocr": "ctrl+alt+shift+r",
        },
        "poetore": {
            "screen_reading": {"enabled": True},
            "expedition_reward_overlay": {
                "region": {"left": 0.1, "top": 0.1, "right": 0.5, "bottom": 0.9},
            },
            "desecration_tier_overlay": {
                "inventory_open_region": {
                    "left": 0.2, "top": 0.2, "right": 0.7, "bottom": 0.8,
                },
            },
        },
    }
    with patch(
        "src.ui.poetore_mode_window.ConfigManager.load_config", return_value=config,
    ), patch(
        "src.ui.poetore_mode_window.GlobalHotkeyService",
    ), patch(
        "src.ui.poetore_mode_window.ForegroundSuppressedHotkeyService",
    ) as suppressed_class, patch(
        "src.ui.poetore_mode_window.suppressed_hotkeys_supported", return_value=True,
    ), patch.object(
        PoetoreModeWindow, "_ensure_expedition_reward_controller",
    ), patch.object(
        PoetoreModeWindow, "_ensure_desecration_tier_controller",
    ), patch.object(PoetoreModeWindow, "refresh_currency_rate"):
        window = PoetoreModeWindow()

    assert [call.args[:2] for call in suppressed_class.call_args_list] == [
        ("poetore_capture", "alt+d"),
        ("poetore_capture_chat", "alt+g"),
        ("expedition_reward_ocr", "ctrl+shift+e"),
        ("desecration_tier_ocr", "ctrl+alt+shift+r"),
    ]
    window.close()
    app.processEvents()


def test_poe2_expedition_ocr_does_not_warm_up_before_region_is_set():
    app = QApplication.instance() or QApplication([])
    config = {
        "poe_version": POE2,
        "hotkeys": {"expedition_reward_ocr": "alt+e"},
        "poetore": {
            "screen_reading": {"enabled": True},
            "expedition_reward_overlay": {},
        },
    }
    controller = MagicMock()
    with patch(
        "src.ui.poetore_mode_window.ConfigManager.load_config", return_value=config,
    ), patch(
        "src.ui.poetore_mode_window.GlobalHotkeyService",
    ), patch(
        "src.ui.poetore_mode_window.ForegroundSuppressedHotkeyService",
    ), patch(
        "src.ui.poetore_mode_window.suppressed_hotkeys_supported", return_value=True,
    ), patch(
        "src.ui.poetore_mode_window.sys", platform="win32",
    ), patch.object(
        PoetoreModeWindow,
        "_ensure_expedition_reward_controller",
        return_value=controller,
    ), patch.object(PoetoreModeWindow, "refresh_currency_rate"):
        window = PoetoreModeWindow()

    controller.warm_up.assert_not_called()
    window.close()
    app.processEvents()


def test_expedition_hotkey_dispatches_single_scan():
    window = MagicMock()
    PoetoreModeWindow.handle_hotkey(window, "expedition_reward_ocr")
    window.capture_expedition_rewards.assert_called_once_with()


def test_search_preset_hotkey_dispatches_picker():
    window = MagicMock()

    PoetoreModeWindow.handle_hotkey(window, "search_string_test")

    window.open_search_string_paste_test.assert_called_once_with()


def test_desecration_hotkey_dispatches_single_scan():
    window = MagicMock()
    PoetoreModeWindow.handle_hotkey(window, "desecration_tier_ocr")
    window.capture_desecration_tiers.assert_called_once_with()


def test_heist_curio_hotkey_dispatches_manual_selection_scan():
    window = MagicMock()

    PoetoreModeWindow.handle_hotkey(window, "heist_curio_ocr")

    window.capture_heist_curio.assert_called_once_with()


def test_heist_curio_scan_is_poe1_only():
    window = MagicMock()
    window.poe_version = POE2
    window._heist_curio_enabled.return_value = False

    assert not PoetoreModeWindow.capture_heist_curio(window)
    window._ensure_heist_curio_controller.assert_not_called()


def test_heist_settings_save_enables_only_heist_reader_and_warms_ocr():
    window = MagicMock()
    window.poe_version = POE1
    window.config = {
        "hotkeys": {"heist_curio_ocr": "alt+shift+h"},
        "poetore": {"heist_curio_ocr": {"enabled": False}},
    }
    window._heist_curio_enabled.return_value = False
    controller = MagicMock()
    window._ensure_heist_curio_controller.return_value = controller
    pack_controller = MagicMock()
    window._ensure_ndlocr_pack_controller.return_value = pack_controller

    with patch(
        "src.ui.heist_settings_dialog.HeistSettingsDialog"
    ) as dialog_class, patch(
        "src.ui.poetore_mode_window.ConfigManager.save_config"
    ) as save_config:
        dialog = dialog_class.return_value
        dialog.exec.return_value = True
        dialog.settings.return_value = ("ctrl+shift+h", True, True)

        PoetoreModeWindow.open_heist_settings(window)

    assert window.config["hotkeys"]["heist_curio_ocr"] == "ctrl+shift+h"
    assert window.config["poetore"]["heist_curio_ocr"] == {
        "enabled": True,
        "keep_high_accuracy_ready": True,
    }
    assert dialog_class.call_args.kwargs["ocr_pack_controller"] is pack_controller
    assert dialog_class.call_args.kwargs["keep_high_accuracy_ready"] is False
    pack_controller.ensure_started.assert_called_once_with()
    save_config.assert_called_once_with(window.config)
    window._restart_hotkeys.assert_called_once_with()
    controller.warm_up.assert_called_once_with()


def test_heist_settings_disabling_keep_alive_restores_on_demand_lifecycle():
    window = MagicMock()
    window.poe_version = POE1
    window.config = {
        "hotkeys": {"heist_curio_ocr": "alt+e"},
        "poetore": {
            "heist_curio_ocr": {
                "enabled": True,
                "keep_high_accuracy_ready": True,
            }
        },
    }
    controller = MagicMock()
    window._ensure_heist_curio_controller.return_value = controller
    pack_controller = MagicMock()
    window._ensure_ndlocr_pack_controller.return_value = pack_controller

    with patch(
        "src.ui.heist_settings_dialog.HeistSettingsDialog"
    ) as dialog_class, patch(
        "src.ui.poetore_mode_window.ConfigManager.save_config"
    ):
        dialog = dialog_class.return_value
        dialog.exec.return_value = True
        dialog.settings.return_value = ("alt+e", True, False)

        PoetoreModeWindow.open_heist_settings(window)

    assert window.config["poetore"]["heist_curio_ocr"] == {
        "enabled": True,
        "keep_high_accuracy_ready": False,
    }
    controller.set_keep_high_accuracy_ready.assert_called_once_with(False)
    controller.warm_up.assert_called_once_with()


def test_heist_controller_receives_saved_keep_high_accuracy_setting():
    window = MagicMock()
    window._heist_curio_controller = None
    window.config = {
        "poetore": {
            "heist_curio_ocr": {
                "enabled": True,
                "keep_high_accuracy_ready": True,
            }
        }
    }
    shared = MagicMock()
    window._ensure_screen_reading_coordinator.return_value = shared

    with patch("src.poetore.heist_curio.HeistCurioController") as controller_class:
        controller = PoetoreModeWindow._ensure_heist_curio_controller(window)

    assert controller is controller_class.return_value
    assert controller_class.call_args.kwargs["keep_high_accuracy_ready"] is True


def test_installed_pack_warms_saved_keep_alive_controller():
    window = MagicMock()
    window._heist_curio_enabled.return_value = True
    window._heist_keep_high_accuracy_ready.return_value = True
    controller = window._ensure_heist_curio_controller.return_value
    status = MagicMock(state="ready")

    PoetoreModeWindow._handle_ndlocr_pack_status(window, status)

    controller.warm_up_high_accuracy.assert_called_once_with()


def test_shared_screen_reading_off_stops_both_features_and_keeps_regions():
    window = MagicMock()
    window.poe_version = POE2
    expedition_region = {"left": .1, "top": .1, "right": .5, "bottom": .8}
    desecration_region = {"left": .2, "top": .2, "right": .7, "bottom": .7}
    window.config = {
        "hotkeys": {
            "expedition_reward_ocr": "alt+e",
            "desecration_tier_ocr": "alt+r",
        },
        "poetore": {
            "screen_reading": {"enabled": True},
            "expedition_reward_overlay": {"region": expedition_region},
            "desecration_tier_overlay": {"inventory_open_region": desecration_region},
        },
    }
    with patch("src.ui.poetore_mode_window.ConfigManager.save_config"):
        assert PoetoreModeWindow._save_screen_reading_settings(
            window, "expedition_reward_overlay", {"region": expedition_region},
            "expedition_reward_ocr", "alt+e", False,
        )
    assert window.config["poetore"]["screen_reading"] == {"enabled": False}
    assert window.config["poetore"]["desecration_tier_overlay"]["inventory_open_region"] == desecration_region
    window._shutdown_screen_reading.assert_called_once_with()
    window._restart_hotkeys.assert_called_once_with()


def test_screen_reading_shutdown_closes_desecration_ndlocr_owner():
    window = MagicMock()
    expedition = MagicMock()
    desecration = MagicMock()
    coordinator = MagicMock()
    window._expedition_reward_controller = expedition
    window._desecration_tier_controller = desecration
    window._screen_reading_coordinator = coordinator

    PoetoreModeWindow._shutdown_screen_reading(window)

    expedition.close.assert_called_once_with()
    desecration.close.assert_called_once_with()
    coordinator.close.assert_called_once_with()
    assert window._expedition_reward_controller is None
    assert window._desecration_tier_controller is None
    assert window._screen_reading_coordinator is None


def test_desecration_hotkey_requires_shared_enabled_and_open_region():
    window = MagicMock()
    window.poe_version = POE2
    window.config = {
        "poetore": {
            "screen_reading": {"enabled": True},
            "desecration_tier_overlay": {},
        }
    }
    window._screen_reading_enabled.return_value = True
    window._desecration_ready.return_value = False
    assert not PoetoreModeWindow.capture_desecration_tiers(window)
    window._ensure_desecration_tier_controller.assert_not_called()


def test_expedition_header_button_saves_settings_and_restarts_hotkeys():
    window = MagicMock()
    window.poe_version = POE2
    window.config = {
        "hotkeys": {"expedition_reward_ocr": "alt+e"},
        "poetore": {"screen_reading": {"enabled": False}, "expedition_reward_overlay": {}},
    }
    window._expedition_reward_controller = None
    region = {"left": 0.1, "top": 0.2, "right": 0.6, "bottom": 0.9}
    controller = MagicMock()

    with patch(
        "src.ui.expedition_settings_dialog.ExpeditionSettingsDialog"
    ) as dialog_class, patch(
        "src.ui.poetore_mode_window.ConfigManager.save_config"
    ) as save_config:
        dialog = dialog_class.return_value
        dialog.exec.return_value = True
        dialog.settings.return_value = (
            {"region": region},
            "ctrl+r",
            True,
        )
        window._ensure_expedition_reward_controller.return_value = controller

        PoetoreModeWindow.open_expedition_settings(window)

    assert window.config["hotkeys"]["expedition_reward_ocr"] == "ctrl+r"
    assert window.config["poetore"]["expedition_reward_overlay"] == {
        "region": region,
    }
    assert window.config["poetore"]["screen_reading"] == {"enabled": True}
    save_config.assert_called_once_with(window.config)
    window._restart_hotkeys.assert_called_once_with()
    controller.warm_up.assert_called_once_with()


def test_expedition_header_button_rejects_duplicate_hotkey():
    window = MagicMock()
    window.poe_version = POE2
    window.config = {
        "hotkeys": {
            "poetore_capture": "alt+d",
            "expedition_reward_ocr": "alt+e",
        },
        "poetore": {"screen_reading": {"enabled": False}, "expedition_reward_overlay": {}},
    }

    with patch(
        "src.ui.expedition_settings_dialog.ExpeditionSettingsDialog"
    ) as dialog_class, patch(
        "src.ui.poetore_mode_window.ConfigManager.save_config"
    ) as save_config, patch(
        "src.ui.poetore_mode_window.QMessageBox.warning"
    ) as warning:
        dialog = dialog_class.return_value
        dialog.exec.return_value = True
        dialog.settings.return_value = ({}, "alt+d", True)

        PoetoreModeWindow.open_expedition_settings(window)

    save_config.assert_not_called()
    window._restart_hotkeys.assert_not_called()
    warning.assert_called_once()


def test_desecration_settings_starts_pack_download_even_when_dialog_is_cancelled():
    window = MagicMock()
    window.poe_version = POE2
    window.config = {
        "hotkeys": {"desecration_tier_ocr": "alt+r"},
        "poetore": {
            "screen_reading": {"enabled": True},
            "desecration_tier_overlay": {},
        },
    }
    pack_controller = MagicMock()
    window._ensure_ndlocr_pack_controller.return_value = pack_controller

    with patch(
        "src.ui.desecration_settings_dialog.DesecrationSettingsDialog"
    ) as dialog_class, patch(
        "src.ui.poetore_mode_window.ConfigManager.save_config"
    ) as save_config:
        dialog_class.return_value.exec.return_value = False

        PoetoreModeWindow.open_desecration_settings(window)

    assert dialog_class.call_args.kwargs["ocr_pack_controller"] is pack_controller
    pack_controller.ensure_started.assert_called_once_with()
    save_config.assert_not_called()


def test_expedition_controller_receives_current_saved_region():
    window = MagicMock()
    window._expedition_reward_controller = None
    region = {"left": 0.1, "top": 0.2, "right": 0.5, "bottom": 0.9}
    window.config = {
        "poetore": {"expedition_reward_overlay": {"region": region}}
    }
    window._currency_rate_league = MagicMock()
    with patch(
        "src.poetore.expedition_rewards.ExpeditionRewardController"
    ) as controller_class:
        controller = controller_class.return_value

        result = PoetoreModeWindow._ensure_expedition_reward_controller(window)

    assert result is controller
    region_getter = controller_class.call_args.kwargs["region_getter"]
    assert region_getter() == region


def test_expedition_diagnostic_report_uses_single_message_box():
    window = MagicMock()
    with patch(
        "src.ui.poetore_mode_window.QMessageBox.information"
    ) as information:
        PoetoreModeWindow._show_expedition_diagnostic(window, "diagnostic report")

    information.assert_called_once_with(
        window, "エクスペディションOCR診断", "diagnostic report"
    )


def test_poetore_mode_respects_disabled_stash_scroll_for_poe2():
    app = QApplication.instance() or QApplication([])
    config = {
        "poe_version": POE2,
        "stash_tab_scroll_enabled": False,
        "hotkeys": {},
    }

    with patch(
        "src.ui.poetore_mode_window.ConfigManager.load_config",
        return_value=config,
    ), patch(
        "src.ui.poetore_mode_window.GlobalHotkeyService"
    ), patch(
        "src.ui.poetore_mode_window.StashTabScrollController"
    ) as stash_class, patch.object(
        PoetoreModeWindow, "refresh_currency_rate"
    ), patch(
        "src.ui.poetore_mode_window.is_feature_supported", return_value=True,
    ):
        window = PoetoreModeWindow()

    stash_class.assert_called_once_with(enabled=False)
    window.close()
    app.processEvents()


def test_poetore_mode_starts_obs_window_collapsed_when_enabled():
    app = QApplication.instance() or QApplication([])
    config = {
        "poe_version": "poe1",
        "hotkeys": {},
        "poetore": {"obs_streaming": {"enabled": True, "geometry": {}}},
    }
    with patch(
        "src.ui.poetore_mode_window.ConfigManager.load_config",
        return_value=config,
    ), patch(
        "src.ui.poetore_mode_window.GlobalHotkeyService"
    ), patch(
        "src.ui.poetore_mode_window.StashTabScrollController"
    ), patch.object(PoetoreModeWindow, "refresh_currency_rate"):
        window = PoetoreModeWindow()
        app.processEvents()

    result = window._poetore_window
    assert result.isVisible()
    assert result._obs_collapsed
    assert result.windowTitle() == "ぽえとれ - 検索結果ウィンドウ"
    window.close()
    app.processEvents()


def test_poetore_mode_minimize_button_uses_normal_taskbar_minimize():
    app = QApplication.instance() or QApplication([])
    with patch(
        "src.ui.poetore_mode_window.ConfigManager.load_config",
        return_value={"hotkeys": {}},
    ), patch(
        "src.ui.poetore_mode_window.GlobalHotkeyService"
    ), patch.object(
        PoetoreModeWindow, "refresh_currency_rate"
    ):
        window = PoetoreModeWindow()
        window.show()
        app.processEvents()
        with patch.object(window, "showMinimized") as show_minimized, patch.object(
            window.tray_icon, "show"
        ) as show_tray:
            window.title_bar.minimize_button.click()

    show_minimized.assert_called_once_with()
    show_tray.assert_not_called()
    window.close()
    app.processEvents()


def test_poetore_mode_minimize_does_not_depend_on_system_tray_availability():
    window = MagicMock()
    with patch.object(QSystemTrayIcon, "isSystemTrayAvailable") as available:
        PoetoreModeWindow.minimize_window(window)

    window.showMinimized.assert_called_once_with()
    window.hide.assert_not_called()
    available.assert_not_called()


def test_poetore_mode_tray_settings_restores_before_opening_dialog():
    window = MagicMock()
    with patch.object(QTimer, "singleShot", side_effect=lambda _delay, callback: callback()):
        PoetoreModeWindow.open_settings_from_tray(window)

    assert window.method_calls[:2] == [
        call.restore_from_tray(),
        call.open_settings(),
    ]


def test_poetore_mode_tray_activation_restores_on_click_and_double_click():
    window = MagicMock()

    PoetoreModeWindow._handle_tray_activation(window, QSystemTrayIcon.Trigger)
    PoetoreModeWindow._handle_tray_activation(window, QSystemTrayIcon.DoubleClick)
    PoetoreModeWindow._handle_tray_activation(window, QSystemTrayIcon.Context)

    assert window.restore_from_tray.call_count == 2


def test_poetore_mode_tray_exit_closes_window_and_quits_application():
    window = MagicMock()
    app = MagicMock()
    with patch.object(QApplication, "instance", return_value=app):
        PoetoreModeWindow.quit_from_tray(window)

    window.close.assert_called_once_with()
    app.quit.assert_called_once_with()


def test_poetore_mode_monastery_hotkey_sends_chat_command():
    app = QApplication.instance() or QApplication([])
    config = {"hotkeys": {"monastery": "F12"}}

    with patch(
        "src.ui.poetore_mode_window.ConfigManager.load_config",
        return_value=config,
    ), patch(
        "src.ui.poetore_mode_window.GlobalHotkeyService"
    ), patch.object(PoetoreModeWindow, "refresh_currency_rate"), patch(
        "src.ui.poetore_mode_window.send_chat_command"
    ) as send_command:
        window = PoetoreModeWindow()
        window.handle_hotkey("monastery")

    send_command.assert_called_once_with("/monastery")
    window.close()
    app.processEvents()


def test_poetore_mode_forwards_capture_hotkey_release():
    window = MagicMock()
    window._poetore_window = MagicMock()

    PoetoreModeWindow.handle_hotkey(window, "poetore_capture_released")

    window._poetore_window.capture_hotkey_released.assert_called_once_with()


def test_poetore_mode_starts_auto_hide_capture_and_forwards_release():
    window = MagicMock()
    window._poetore_window = MagicMock()

    PoetoreModeWindow.handle_hotkey(window, "poetore_auto_hide")
    PoetoreModeWindow.handle_hotkey(window, "poetore_auto_hide_released")

    window.capture_poetore_item.assert_called_once_with(auto_hide=True)
    window._poetore_window.capture_hotkey_released.assert_called_once_with()


def test_poetore_mode_capture_hint_uses_configured_hotkey():
    app = QApplication.instance() or QApplication([])
    config = {"hotkeys": {
        "poetore_capture": "Ctrl+Shift+P",
        "poetore_auto_hide": "Alt+Q",
    }}

    with patch(
        "src.ui.poetore_mode_window.ConfigManager.load_config",
        return_value=config,
    ), patch(
        "src.ui.poetore_mode_window.GlobalHotkeyService"
    ), patch.object(PoetoreModeWindow, "refresh_currency_rate"):
        window = PoetoreModeWindow()

    assert window.capture_hint.text() == (
        "ゲーム内でアイテムにカーソルを合わせて価格チェック\n"
        "Ctrl + Shift + P：結果を開く  /  Alt + Q：一時表示"
    )
    window.config["hotkeys"]["poetore_capture"] = "none"
    window.config["hotkeys"]["poetore_auto_hide"] = "none"
    window._update_capture_hint()
    assert window.capture_hint.text() == (
        "価格チェックのキーが未設定です。右上の設定から登録できます。"
    )
    window.close()
    app.processEvents()


def test_poetore_mode_passes_configured_interactive_hotkey_to_capture():
    owner = MagicMock()
    owner.config = {
        "poe_version": POE2,
        "hotkeys": {"poetore_capture": "Ctrl+Shift+P"},
    }
    poetore_window = MagicMock()
    trace = MagicMock()

    with patch(
        "src.poetore.performance.start_search_trace", return_value=trace,
    ), patch(
        "src.poetore.ui.show_poetore_window", return_value=poetore_window,
    ), patch(
        "src.ui.poetore_mode_window.is_feature_supported", return_value=True,
    ):
        PoetoreModeWindow.capture_poetore_item(owner)

    poetore_window.capture_from_poe.assert_called_once_with(
        trace, capture_hotkey="Ctrl+Shift+P",
    )


def test_poetore_mode_enables_desecration_performance_trace():
    owner = MagicMock()
    owner._desecration_tier_controller = None
    owner.config = {"poetore": {"desecration_tier_overlay": {}}}
    shared = MagicMock()
    owner._ensure_screen_reading_coordinator.return_value = shared
    trace = MagicMock()

    with patch(
        "src.poetore.poe2.desecration_overlay.DesecrationTierController",
    ) as controller_class, patch(
        "src.poetore.performance.start_search_trace", return_value=trace,
    ) as start_trace:
        controller = controller_class.return_value
        result = PoetoreModeWindow._ensure_desecration_tier_controller(owner)
        trace_factory = controller_class.call_args.kwargs["trace_factory"]
        assert trace_factory() is trace

    assert result is controller
    start_trace.assert_called_once_with("desecration_tier_scan")
    controller_class.assert_called_once()
    assert controller_class.call_args.kwargs["ocr_server"] is shared
    assert controller_class.call_args.kwargs["scan_coordinator"] is shared


def test_poetore_mode_renders_default_divine_chaos_pair():
    app = QApplication.instance() or QApplication([])
    config = {"hotkeys": {}}

    with patch(
        "src.ui.poetore_mode_window.ConfigManager.load_config",
        return_value=config,
    ), patch(
        "src.ui.poetore_mode_window.GlobalHotkeyService"
    ), patch.object(PoetoreModeWindow, "refresh_currency_rate"):
        window = PoetoreModeWindow()

    assert window.rate_panel.findChild(QLabel, "customRateLeftName0").text() == "神のオーブ"
    assert window.rate_panel.findChild(QLabel, "customRateRightName0").text() == "カオスオーブ"
    assert window.rate_panel.add_button is not None
    style = window.centralWidget().styleSheet()
    assert "#65FFCA" in style
    assert "#343B3E" in style
    assert "#DB86EF" not in style.upper()
    window.close()
    app.processEvents()


def _twenty_rate_pairs():
    catalog_ids = list(exchange_catalog_by_id(POE1))
    return [
        {
            "left_item_id": catalog_ids[index],
            "right_item_id": catalog_ids[index + 20],
        }
        for index in range(20)
    ]


def test_main_window_saved_six_row_mode_scrolls_and_collapse_is_separate():
    app = QApplication.instance() or QApplication([])
    config = {
        "hotkeys": {},
        "poetore": {
            "exchange_rate_display_rows": "6",
            "exchange_rate_pairs": {POE1: _twenty_rate_pairs(), POE2: []},
        },
    }
    with patch(
        "src.ui.poetore_mode_window.ConfigManager.load_config",
        return_value=config,
    ), patch(
        "src.ui.poetore_mode_window.GlobalHotkeyService"
    ), patch.object(PoetoreModeWindow, "refresh_currency_rate"):
        window = PoetoreModeWindow()

    assert len(window.rate_panel.row_widgets) == 20
    assert window.rate_panel.add_button is None
    assert window.rate_panel.display_mode_combo.currentData() == "6"
    assert window.rate_panel.collapse_button.text() == "一覧を隠す"
    assert window.height() == 578
    assert window.rate_panel.rate_scroll.verticalScrollBar().maximum() > 0
    window.rate_panel.collapse_button.click()
    app.processEvents()
    assert window.rate_panel.collapse_button.text() == "一覧を表示"
    assert window.rate_panel.display_mode_combo.currentData() == "6"
    assert window.rate_panel.rate_scroll.isHidden()
    assert window.rate_panel.status_label.isVisibleTo(window)
    assert window.rate_panel.refresh_button.isVisibleTo(window)
    assert window.height() == 300
    window.close()
    app.processEvents()


def test_main_window_twenty_row_mode_shows_every_row_when_screen_fits():
    app = QApplication.instance() or QApplication([])
    config = {
        "hotkeys": {},
        "poetore": {
            "exchange_rate_display_rows": "20",
            "exchange_rate_pairs": {POE1: _twenty_rate_pairs(), POE2: []},
        },
    }
    with patch(
        "src.ui.poetore_mode_window.ConfigManager.load_config",
        return_value=config,
    ), patch(
        "src.ui.poetore_mode_window.GlobalHotkeyService"
    ), patch.object(
        PoetoreModeWindow, "refresh_currency_rate"
    ), patch.object(
        PoetoreModeWindow,
        "_available_rate_row_capacity",
        return_value=20,
        create=True,
    ):
        window = PoetoreModeWindow()

    window.show()
    app.processEvents()
    assert window.rate_panel.display_mode_combo.currentData() == "20"
    assert window.rate_panel.max_visible_rows == 20
    assert window.height() == 1250
    assert window.rate_panel.rate_scroll.verticalScrollBar().maximum() == 0
    window.close()
    app.processEvents()


def test_main_window_twenty_row_mode_clamps_to_screen_and_keeps_scroll():
    app = QApplication.instance() or QApplication([])
    config = {
        "hotkeys": {},
        "poetore": {
            "exchange_rate_display_rows": "20",
            "exchange_rate_pairs": {POE1: _twenty_rate_pairs(), POE2: []},
        },
    }
    with patch(
        "src.ui.poetore_mode_window.ConfigManager.load_config",
        return_value=config,
    ), patch(
        "src.ui.poetore_mode_window.GlobalHotkeyService"
    ), patch.object(
        PoetoreModeWindow, "refresh_currency_rate"
    ), patch.object(
        PoetoreModeWindow,
        "_available_rate_row_capacity",
        return_value=10,
        create=True,
    ):
        window = PoetoreModeWindow()

    window.show()
    app.processEvents()
    assert window.rate_panel.max_visible_rows == 10
    assert window.height() == 770
    assert window.rate_panel.rate_scroll.verticalScrollBar().maximum() > 0
    window.close()
    app.processEvents()


def test_main_window_auto_mode_uses_available_screen_row_capacity():
    app = QApplication.instance() or QApplication([])
    config = {
        "hotkeys": {},
        "poetore": {
            "exchange_rate_display_rows": "auto",
            "exchange_rate_pairs": {POE1: _twenty_rate_pairs(), POE2: []},
        },
    }
    with patch(
        "src.ui.poetore_mode_window.ConfigManager.load_config",
        return_value=config,
    ), patch(
        "src.ui.poetore_mode_window.GlobalHotkeyService"
    ), patch.object(
        PoetoreModeWindow, "refresh_currency_rate"
    ), patch.object(
        PoetoreModeWindow,
        "_available_rate_row_capacity",
        return_value=14,
        create=True,
    ):
        window = PoetoreModeWindow()

    window.show()
    app.processEvents()
    assert window.rate_panel.display_mode_combo.currentData() == "auto"
    assert window.rate_panel.max_visible_rows == 14
    assert window.height() == 962
    assert window.rate_panel.rate_scroll.verticalScrollBar().maximum() > 0
    window.close()
    app.processEvents()


def test_main_window_invalid_saved_display_rows_falls_back_to_auto():
    app = QApplication.instance() or QApplication([])
    config = {
        "hotkeys": {},
        "poetore": {
            "exchange_rate_display_rows": "999",
            "exchange_rate_pairs": {POE1: _twenty_rate_pairs(), POE2: []},
        },
    }
    with patch(
        "src.ui.poetore_mode_window.ConfigManager.load_config",
        return_value=config,
    ), patch(
        "src.ui.poetore_mode_window.GlobalHotkeyService"
    ), patch.object(
        PoetoreModeWindow, "refresh_currency_rate"
    ), patch.object(
        PoetoreModeWindow,
        "_available_rate_row_capacity",
        return_value=12,
        create=True,
    ):
        window = PoetoreModeWindow()

    assert window.rate_panel.display_mode_combo.currentData() == "auto"
    assert window.rate_panel.max_visible_rows == 12
    window.close()
    app.processEvents()


def test_main_window_display_row_selection_saves_and_resizes_immediately():
    app = QApplication.instance() or QApplication([])
    config = {
        "hotkeys": {},
        "poetore": {
            "exchange_rate_display_rows": "6",
            "exchange_rate_pairs": {POE1: _twenty_rate_pairs(), POE2: []},
        },
    }
    with patch(
        "src.ui.poetore_mode_window.ConfigManager.load_config",
        return_value=config,
    ), patch(
        "src.ui.poetore_mode_window.ConfigManager.save_config"
    ) as save_config, patch(
        "src.ui.poetore_mode_window.GlobalHotkeyService"
    ), patch.object(
        PoetoreModeWindow, "refresh_currency_rate"
    ), patch.object(
        PoetoreModeWindow,
        "_available_rate_row_capacity",
        return_value=20,
        create=True,
    ):
        window = PoetoreModeWindow()
        save_config.reset_mock()
        index = window.rate_panel.display_mode_combo.findData("10")
        window.rate_panel.display_mode_combo.setCurrentIndex(index)
        app.processEvents()

        assert config["poetore"]["exchange_rate_display_rows"] == "10"
        save_config.assert_called_once_with(config)
        assert window.rate_panel.max_visible_rows == 10
        assert window.height() == 770
        window.close()
        app.processEvents()


def test_main_window_zero_rows_is_compact_and_shows_centered_plus():
    app = QApplication.instance() or QApplication([])
    config = {
        "hotkeys": {},
        "poetore": {"exchange_rate_pairs": {POE1: [], POE2: []}},
    }
    with patch(
        "src.ui.poetore_mode_window.ConfigManager.load_config",
        return_value=config,
    ), patch(
        "src.ui.poetore_mode_window.GlobalHotkeyService"
    ), patch.object(PoetoreModeWindow, "refresh_currency_rate"):
        window = PoetoreModeWindow()

    assert window.rate_panel.row_widgets == []
    assert window.rate_panel.add_button.text() == "＋"
    assert window.rate_panel.add_button.height() == 54
    assert window.height() == 330
    window.close()
    app.processEvents()


def test_saved_poe_version_change_does_not_partially_switch_running_rate_table():
    app = QApplication.instance() or QApplication([])
    config = {
        "poe_version": "poe1",
        "hotkeys": {},
        "poetore": {"league": "Mirage", "league_poe2": "Runes of Aldur"},
    }

    with patch(
        "src.ui.poetore_mode_window.ConfigManager.load_config",
        return_value=config,
    ), patch(
        "src.ui.poetore_mode_window.GlobalHotkeyService"
    ), patch.object(PoetoreModeWindow, "refresh_currency_rate"):
        window = PoetoreModeWindow()

    config["poe_version"] = "poe2"

    assert window.poe_version == "poe1"
    assert window._configured_league() == "Mirage"
    assert window.rate_quote_currency == "chaos"
    assert window.rate_panel.findChild(QLabel, "customRateRightName0").text() == "カオスオーブ"
    window.close()
    app.processEvents()


def test_poe2_poetore_mode_renders_default_divine_exalted_pair():
    app = QApplication.instance() or QApplication([])
    config = {"poe_version": POE2, "hotkeys": {}}

    with patch(
        "src.ui.poetore_mode_window.ConfigManager.load_config",
        return_value=config,
    ), patch(
        "src.ui.poetore_mode_window.GlobalHotkeyService"
    ), patch.object(PoetoreModeWindow, "refresh_currency_rate"), patch(
        "src.ui.poetore_mode_window.is_feature_supported", return_value=True,
    ):
        window = PoetoreModeWindow()

    assert window.rate_panel.findChild(QLabel, "customRateLeftName0").text() == "神のオーブ"
    assert window.rate_panel.findChild(QLabel, "customRateRightName0").text() == "高貴なオーブ"
    window.close()
    app.processEvents()


def test_poe2_currency_rate_auto_league_uses_live_trade2_league():
    app = QApplication.instance() or QApplication([])
    config = {"poe_version": POE2, "hotkeys": {}, "poetore": {"league_poe2": "auto"}}

    with patch(
        "src.ui.poetore_mode_window.ConfigManager.load_config", return_value=config,
    ), patch(
        "src.ui.poetore_mode_window.GlobalHotkeyService"
    ), patch.object(PoetoreModeWindow, "refresh_currency_rate"), patch(
        "src.ui.poetore_mode_window.is_feature_supported", return_value=True,
    ), patch(
        "src.poetore.poe2.trade.available_pc_leagues",
        return_value=(
            TradeLeague("Conquerors of Wraeclast"),
            TradeLeague("HC Conquerors of Wraeclast", True),
            TradeLeague("Standard"),
        ),
    ) as available_leagues:
        window = PoetoreModeWindow()
        resolved = window._currency_rate_league()

    assert resolved == "Conquerors of Wraeclast"
    available_leagues.assert_called_once_with()
    window.close()
    app.processEvents()


def test_currency_rate_league_failure_identifies_the_failed_stage():
    app = QApplication.instance() or QApplication([])
    config = {"poe_version": POE2, "hotkeys": {}}

    with patch(
        "src.ui.poetore_mode_window.ConfigManager.load_config", return_value=config,
    ), patch(
        "src.ui.poetore_mode_window.GlobalHotkeyService"
    ), patch.object(PoetoreModeWindow, "refresh_currency_rate"), patch(
        "src.ui.poetore_mode_window.is_feature_supported", return_value=True,
    ):
        window = PoetoreModeWindow()

    window._league_request_running = True
    window._show_rate_error("raw implementation detail")

    assert not window._league_request_running
    assert window.rate_status.text() == (
        "リーグ一覧を取得できません（回線・DNS・VPN設定を確認）"
    )
    assert "raw implementation detail" not in window.rate_status.toolTip()
    window.close()
    app.processEvents()


def test_ready_pack_prewarms_abyss_only_when_opted_in():
    window = MagicMock(poe_version=POE2)
    window._heist_curio_enabled.return_value = False
    window._screen_reading_enabled.return_value = True
    window._desecration_ready.return_value = True
    window._desecration_keep_high_accuracy_ready.return_value = False
    status = MagicMock(state="ready")
    PoetoreModeWindow._handle_ndlocr_pack_status(window, status)
    window._ensure_desecration_tier_controller.assert_not_called()
    window._desecration_keep_high_accuracy_ready.return_value = True
    PoetoreModeWindow._handle_ndlocr_pack_status(window, status)
    window._ensure_desecration_tier_controller.return_value.warm_up_high_accuracy.assert_called_once_with()

def test_chat_capture_dispatches_only_after_release():
    window = MagicMock()
    PoetoreModeWindow.handle_hotkey(window, "poetore_capture_chat")
    window.capture_poetore_item.assert_not_called()
    PoetoreModeWindow.handle_hotkey(window, "poetore_capture_chat_released")
    window.capture_poetore_item.assert_called_once_with(open_chat=True)
