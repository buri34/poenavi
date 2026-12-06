import os
import sys
from time import perf_counter

# srcディレクトリへのパスを通す (VSCodeなどで実行した際のパスずれ対策)
current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.append(current_dir)

from src.qt_platform import configure_qt_platform

# Wayland上でXWaylandが利用可能なら、Qtのクリップボード互換性を優先する。
# PySide6を読み込む前に設定する必要がある。
configure_qt_platform()

from src.app_mode import (
    POENAVI_MODE,
    POETORE_MODE,
    save_startup_preferences,
    startup_preferences,
)
from src.utils.config_manager import ConfigManager
from src.utils.feature_support import POETORE, is_feature_supported
from src.utils.poe_version_data import POE1, POE2
from src.version import APP_VERSION

__version__ = APP_VERSION
AUDIO_SMOKE_RESULT_ENV = "POENAVI_AUDIO_SMOKE_RESULT"

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from src.app_font import apply_bundled_ui_font
from src.single_instance import (
    SingleInstanceGuard,
    consume_restart_pid,
    wait_for_previous_instance,
)
from src.windows_autostart import (
    consume_windows_startup_poetore_argument,
    sync_windows_poetore_autostart_with_error,
)


def run_audio_smoke_test():
    """Verify the audio runtime through the actual packaged executable."""
    result_path = os.environ.get(AUDIO_SMOKE_RESULT_ENV, "")
    try:
        from src.poetore.notification_audio import verify_audio_runtime

        verify_audio_runtime()
    except Exception as error:
        result = f"{type(error).__name__}: {error}"
        if result_path:
            with open(result_path, "w", encoding="utf-8") as output:
                output.write(result)
        return 1
    if result_path:
        with open(result_path, "w", encoding="utf-8") as output:
            output.write("OK")
    return 0


def select_startup_options(config, force_poetore=False):
    """PoEバージョンと使用機能を確定し、必要なら統合選択画面を表示する。"""
    updated = dict(config or {})
    version_mode = updated.get("poe_version_mode", "ask")
    current_version = updated.get("poe_version", POE1)
    if current_version not in (POE1, POE2):
        current_version = POE1
    selected_version = version_mode if version_mode in (POE1, POE2) else current_version

    if force_poetore and is_feature_supported(POETORE, selected_version):
        return updated, POETORE_MODE

    preferred_mode, show_selector = startup_preferences(config)
    if (
        preferred_mode == POETORE_MODE
        and not is_feature_supported(POETORE, selected_version)
    ):
        preferred_mode = POENAVI_MODE
        show_selector = True
    if version_mode in (POE1, POE2) and not show_selector:
        if updated.get("poe_version") != selected_version:
            updated["poe_version"] = selected_version
            ConfigManager.save_config(updated)
        return updated, preferred_mode

    from src.ui.startup_dialogs import StartupSelectionDialog

    dialog = StartupSelectionDialog(
        current_mode=preferred_mode,
        poe_version=selected_version,
    )
    if dialog.exec() != QDialog.Accepted:
        return None

    selected_mode = dialog.selected_mode
    if (
        selected_mode == POETORE_MODE
        and not is_feature_supported(POETORE, dialog.selected_version)
    ):
        selected_mode = POENAVI_MODE

    updated = save_startup_preferences(
        updated,
        selected_mode,
        dialog.skip_selector,
    )
    updated["poe_version"] = dialog.selected_version
    updated["poe_version_mode"] = (
        dialog.selected_version if dialog.skip_selector else "ask"
    )
    ConfigManager.save_config(updated)
    return updated, selected_mode


def show_config_recovery_notice():
    notice = ConfigManager.consume_recovery_notice()
    if notice is None:
        return False
    QMessageBox.warning(
        None,
        "設定ファイルを復旧しました",
        "設定ファイルを読み込めなかったため、初期設定で起動します。\n"
        "壊れた設定ファイルは次の場所へバックアップしました。\n\n"
        f"{notice['backup_path']}\n\n"
        "同じ問題が繰り返す場合は、このバックアップファイルと状況を"
        "不具合報告へ添付してください。",
    )
    return True


def run():
    started_at = perf_counter()
    force_poetore = consume_windows_startup_poetore_argument(sys.argv)
    restart_pid = consume_restart_pid(sys.argv)
    wait_for_previous_instance(restart_pid)
    app = QApplication(sys.argv)
    apply_bundled_ui_font(app)
    single_instance = SingleInstanceGuard(parent=app)
    if not single_instance.start():
        QMessageBox.information(
            None,
            "ぽえなびは起動済みです",
            "ぽえなびはすでに起動しています。\n"
            "起動中の画面を前面に表示します。",
        )
        return 0
    config = ConfigManager.load_config()
    show_config_recovery_notice()
    autostart_error = sync_windows_poetore_autostart_with_error(config)
    if autostart_error:
        print(
            "[startup] Windows自動起動の同期に失敗しました: "
            f"{autostart_error}"
        )

    from src.update.startup_gate import run_startup_update_gate

    if not run_startup_update_gate(config):
        return 0
    app.setProperty("startupUpdateChecked", True)

    config = ConfigManager.load_config()
    if force_poetore:
        startup_selection = select_startup_options(config, force_poetore=True)
    else:
        startup_selection = select_startup_options(config)
    if startup_selection is None:
        return 0
    config, app_mode = startup_selection
    app.setProperty("startupPoeVersionSelected", True)

    poe_version = config.get("poe_version", POE1)
    if app_mode != POETORE_MODE:
        from src.poetore.prewarm import start_search_metadata_prewarm

        start_search_metadata_prewarm(poe_version)

    from src.app_composition import create_mode_window

    app.setProperty("appMode", app_mode)
    window = create_mode_window(app_mode, poe_version)
    single_instance.set_window(window)
    window.show()

    if app_mode == POETORE_MODE and poe_version == POE2:
        from src.poetore.poe2.authenticated_search import authenticated_search_enabled

        if authenticated_search_enabled(config):
            from src.poetore.poe2.webview2_login_poc import (
                close_webview2_resident,
                start_webview2_resident_prewarm,
            )

            app.aboutToQuit.connect(close_webview2_resident)
            start_webview2_resident_prewarm()

    def report_runtime():
        from src.utils.runtime_diagnostics import (
            capture_runtime_snapshot,
            print_runtime_snapshot,
        )

        print_runtime_snapshot(
            capture_runtime_snapshot(app_mode, started_at, window)
        )

    QTimer.singleShot(0, report_runtime)
    return app.exec()

if __name__ == "__main__":
    if "--audio-smoke-test" in sys.argv:
        sys.exit(run_audio_smoke_test())
    sys.exit(run())
