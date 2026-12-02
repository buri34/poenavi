import json
from types import SimpleNamespace

from src.ui.poetore_authenticated_search_dialog import (
    CONSENT_TEXT,
    AuthenticatedSearchConsentDialog,
    AuthenticatedSearchDialog,
)


class _Process:
    def __init__(self):
        self.terminated = False

    def poll(self):
        return None

    def terminate(self):
        self.terminated = True


def test_consent_requires_explicit_checkbox(qapp):
    dialog = AuthenticatedSearchConsentDialog()
    assert not dialog.enable_button.isEnabled()
    dialog.understood_checkbox.setChecked(True)
    assert dialog.enable_button.isEnabled()
    assert "パスワードそのもの" in CONSENT_TEXT
    assert "公式公開APIになるわけではありません" in CONSENT_TEXT


def test_auth_dialog_enables_only_after_login_result(qapp, tmp_path):
    launches = []

    def launcher(operation):
        request = tmp_path / f"{operation}.request.json"
        result = tmp_path / f"{operation}.result.json"
        request.write_text("{}", encoding="utf-8")
        launch = SimpleNamespace(process=_Process(), request_path=request, result_path=result)
        launches.append((operation, launch))
        return launch

    dialog = AuthenticatedSearchDialog(
        settings={"enabled": False}, launcher=launcher,
    )
    dialog._pending_enable = True
    dialog._start("login")
    assert not dialog.settings()["enabled"]
    launches[0][1].result_path.write_text(
        json.dumps({"status": "logged_in"}), encoding="utf-8",
    )
    dialog._poll()
    assert dialog.settings()["enabled"]
    assert "ログインを確認" in dialog.message_label.text()


def test_auth_dialog_clear_disables_setting(qapp, tmp_path):
    def launcher(operation):
        request = tmp_path / f"{operation}.request.json"
        result = tmp_path / f"{operation}.result.json"
        request.write_text("{}", encoding="utf-8")
        result.write_text(json.dumps({"status": "cleared"}), encoding="utf-8")
        return SimpleNamespace(process=_Process(), request_path=request, result_path=result)

    dialog = AuthenticatedSearchDialog(
        settings={"enabled": True}, launcher=launcher,
    )
    dialog._start("clear")
    dialog._poll()
    assert not dialog.settings()["enabled"]


def test_auth_dialog_close_terminates_pending_helper_and_cleans_files(qapp, tmp_path):
    request = tmp_path / "login.request.json"
    result = tmp_path / "login.result.json"
    request.write_text("{}", encoding="utf-8")
    process = _Process()

    dialog = AuthenticatedSearchDialog(
        settings={"enabled": False},
        launcher=lambda _operation: SimpleNamespace(
            process=process, request_path=request, result_path=result,
        ),
    )
    dialog._start("login")
    dialog.close()

    assert process.terminated
    assert not request.exists()
    assert not result.exists()
