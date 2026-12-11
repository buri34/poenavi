import argparse
import ctypes
from pathlib import Path
import shutil
import subprocess
import sys
import time

from PySide6.QtWidgets import QApplication, QMessageBox

from src.update.updater_engine import (
    StaleFailedUpdateError,
    UpdateApplyError,
    apply_update,
    archive_failed_update_directory,
    wait_for_process_exit,
)


def process_running(pid: int) -> bool:
    synchronize = 0x00100000
    handle = ctypes.windll.kernel32.OpenProcess(synchronize, False, pid)
    if not handle:
        return False
    try:
        return ctypes.windll.kernel32.WaitForSingleObject(handle, 0) == 0x00000102
    finally:
        ctypes.windll.kernel32.CloseHandle(handle)


def show_error(message: str) -> None:
    app = QApplication.instance() or QApplication([])
    QMessageBox.critical(None, "ぽえなび アップデート", message)
    app.processEvents()


def build_failed_recovery_dialog(failed: Path):
    """前回の失敗フォルダを安全に退避する選択肢を組み立てる。"""
    app = QApplication.instance() or QApplication([])
    dialog = QMessageBox()
    dialog.setWindowTitle("ぽえなび アップデート")
    dialog.setIcon(QMessageBox.Warning)
    dialog.setText(
        "前回のアップデートで作成された失敗フォルダが残っています。\n\n"
        "フォルダを削除せず日時付きの名前へ退避し、"
        "同じアップデートを再試行できます。\n\n"
        f"対象フォルダ:\n{failed}"
    )
    retry_button = dialog.addButton(
        "退避して再試行",
        QMessageBox.AcceptRole,
    )
    open_button = dialog.addButton(
        "フォルダを開く",
        QMessageBox.ActionRole,
    )
    cancel_button = dialog.addButton(
        "キャンセル",
        QMessageBox.RejectRole,
    )
    dialog.setDefaultButton(cancel_button)
    dialog.setEscapeButton(cancel_button)
    # Updater単体起動では、このダイアログがQApplicationの所有者になる。
    dialog._poenavi_app = app
    app.processEvents()
    return dialog, {
        "retry": retry_button,
        "open": open_button,
        "cancel": cancel_button,
    }


def exec_failed_recovery_dialog(dialog, buttons: dict) -> str:
    dialog.exec()
    clicked = dialog.clickedButton()
    if clicked is buttons["retry"]:
        return "retry"
    if clicked is buttons["open"]:
        return "open"
    return "cancel"


def prompt_failed_update_recovery(failed: Path) -> str:
    dialog, buttons = build_failed_recovery_dialog(failed)
    return exec_failed_recovery_dialog(dialog, buttons)


def open_failed_update_location(failed: Path) -> None:
    subprocess.Popen(["explorer.exe", "/select,", str(failed)])


def startup_stable(process) -> bool:
    time.sleep(3)
    return process.poll() is None


def apply_update_with_recovery(
    args,
    launcher,
) -> Path | None:
    """失敗フォルダを利用者の選択で退避し、同じ更新を一度再試行する。"""
    recovery_attempted = False
    while True:
        try:
            return apply_update(
                args.archive,
                args.install_dir,
                args.work_dir,
                launcher,
                startup_check=startup_stable,
            )
        except StaleFailedUpdateError as exc:
            failed = exc.backup
            if failed is None or recovery_attempted:
                show_error(exc.user_message())
                return None
            action = prompt_failed_update_recovery(failed)
            if action == "open":
                open_failed_update_location(failed)
                return None
            if action != "retry":
                return None
            try:
                archive_failed_update_directory(failed)
            except UpdateApplyError as archive_error:
                show_error(archive_error.user_message())
                return None
            recovery_attempted = True


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pid", type=int, required=True)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--install-dir", type=Path, required=True)
    parser.add_argument("--work-dir", type=Path, required=True)
    args = parser.parse_args()

    install_dir = args.install_dir.resolve()
    if install_dir.parent == install_dir or not (install_dir / "PoENavi.exe").is_file():
        show_error("更新対象の PoENavi.exe が見つかりません。")
        return 2
    if not wait_for_process_exit(args.pid, 30, process_running):
        show_error("ぽえなびを終了できなかったため、更新を中止しました。")
        return 3

    try:
        backup = apply_update_with_recovery(
            args,
            lambda exe: subprocess.Popen([str(exe)], cwd=str(exe.parent)),
        )
    except UpdateApplyError as exc:
        show_error(exc.user_message())
        return 4
    if backup is None:
        return 4

    shutil.rmtree(backup, ignore_errors=True)
    shutil.rmtree(args.work_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
