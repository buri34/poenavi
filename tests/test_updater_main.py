from argparse import Namespace
from pathlib import Path
import zipfile

from PySide6.QtCore import QTimer

import updater_main
from src.update.updater_engine import StaleFailedUpdateError


def test_failed_recovery_prompt_returns_retry_on_real_button_click(qapp):
    failed = Path("C:/Users/test/Downloads/PoENavi.failed")
    dialog, buttons = updater_main.build_failed_recovery_dialog(failed)
    QTimer.singleShot(0, buttons["retry"].click)

    action = updater_main.exec_failed_recovery_dialog(dialog, buttons)

    assert action == "retry"
    assert "削除せず" in dialog.text()


def test_apply_update_retries_after_archiving_failed_directory(
    tmp_path, monkeypatch,
):
    failed = tmp_path / "PoENavi.failed"
    failed.mkdir()
    backup = tmp_path / "PoENavi.backup"
    calls = []

    def fake_apply(*_args, **_kwargs):
        calls.append("apply")
        if len(calls) == 1:
            raise StaleFailedUpdateError("stale", failed)
        return backup

    archived = []
    monkeypatch.setattr(updater_main, "apply_update", fake_apply)
    monkeypatch.setattr(
        updater_main,
        "prompt_failed_update_recovery",
        lambda _path: "retry",
    )
    monkeypatch.setattr(
        updater_main,
        "archive_failed_update_directory",
        lambda path: archived.append(path),
    )

    result = updater_main.apply_update_with_recovery(
        Namespace(
            archive=tmp_path / "PoENavi.zip",
            install_dir=tmp_path / "PoENavi",
            work_dir=tmp_path / "work",
        ),
        launcher=lambda _exe: object(),
    )

    assert result == backup
    assert calls == ["apply", "apply"]
    assert archived == [failed]


def test_recovery_retries_the_real_update_without_deleting_failed_copy(
    tmp_path, monkeypatch,
):
    install = tmp_path / "PoENavi"
    install.mkdir()
    (install / "PoENavi.exe").write_text("old", encoding="utf-8")
    (install / "PoENaviUpdater.exe").write_text("updater", encoding="utf-8")
    failed = tmp_path / "PoENavi.failed"
    failed.mkdir()
    (failed / "PoENavi.exe").write_text("first-failure", encoding="utf-8")
    archive = tmp_path / "PoENavi.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("PoENavi/PoENavi.exe", "new")
        bundle.writestr("PoENavi/PoENaviUpdater.exe", "updater")

    monkeypatch.setattr(
        updater_main,
        "prompt_failed_update_recovery",
        lambda _path: "retry",
    )
    monkeypatch.setattr(updater_main, "startup_stable", lambda _process: True)

    backup = updater_main.apply_update_with_recovery(
        Namespace(
            archive=archive,
            install_dir=install,
            work_dir=tmp_path / "work",
        ),
        launcher=lambda _exe: object(),
    )

    archived = list(tmp_path.glob("PoENavi.failed-old-*"))
    assert (install / "PoENavi.exe").read_text(encoding="utf-8") == "new"
    assert backup == tmp_path / "PoENavi.backup"
    assert len(archived) == 1
    assert (archived[0] / "PoENavi.exe").read_text(encoding="utf-8") == (
        "first-failure"
    )


def test_apply_update_does_not_archive_when_recovery_is_cancelled(
    tmp_path, monkeypatch,
):
    failed = tmp_path / "PoENavi.failed"
    monkeypatch.setattr(
        updater_main,
        "apply_update",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            StaleFailedUpdateError("stale", failed)
        ),
    )
    monkeypatch.setattr(
        updater_main,
        "prompt_failed_update_recovery",
        lambda _path: "cancel",
    )
    archived = []
    monkeypatch.setattr(
        updater_main,
        "archive_failed_update_directory",
        lambda path: archived.append(path),
    )

    result = updater_main.apply_update_with_recovery(
        Namespace(
            archive=tmp_path / "PoENavi.zip",
            install_dir=tmp_path / "PoENavi",
            work_dir=tmp_path / "work",
        ),
        launcher=lambda _exe: object(),
    )

    assert result is None
    assert archived == []
