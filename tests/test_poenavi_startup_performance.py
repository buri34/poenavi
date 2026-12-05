from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from src.ui.main_window import ConfigManager, MainWindow, POE2, StashTabScrollController


def test_poenavi_startup_prepares_trade_window_without_warming_metadata(qapp, monkeypatch):
    # Exercise the real PoENavi window construction without external integrations.
    config = ConfigManager.load_config()
    config.update(poe_version=POE2, client_log_paths={}, auto_open_map=False,
                  stash_tab_scroll_enabled=False)
    monkeypatch.setattr(ConfigManager, "load_config", lambda: config)
    monkeypatch.setattr(ConfigManager, "save_config", lambda _cfg: None)
    monkeypatch.setattr("src.ui.main_window.fill_missing_client_log_paths", lambda _cfg: False)
    monkeypatch.setattr(StashTabScrollController, "start", lambda _self: None)
    for name in ("register_hotkeys", "_build_tray_icon", "_show_area_note_migration_notice_once",
                 "_sync_voicevox_service"):
        monkeypatch.setattr(MainWindow, name, lambda _self: None)
    monkeypatch.setattr(MainWindow, "_run_startup_update_gate", lambda _self: True)
    with patch.object(MainWindow, "_prepare_poetore_window") as prepare:
        window = MainWindow()
        try:
            assert window.dashboard.current_page == "home"
            prepare.assert_called_once_with(prewarm=False)
        finally:
            QApplication.instance().removeEventFilter(window)
            window.deleteLater()


def test_prepared_trade_window_is_reused_and_warms_on_first_use(qapp):
    from types import SimpleNamespace
    from src.poetore.ui import prepare_poetore_window

    owner = SimpleNamespace(config={"poe_version": POE2})
    with patch("src.poetore.prewarm.start_search_metadata_prewarm") as warm:
        window = prepare_poetore_window(owner, prewarm=False)
        try:
            warm.assert_not_called()
            assert not window.isVisible()
            assert prepare_poetore_window(owner) is window
            warm.assert_called_once_with(POE2)
        finally:
            window.close()
            window.deleteLater()
