import json
from types import SimpleNamespace

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QMessageBox

from src.poetore.poe2.webview2_helper_pack import HelperPackStatus
from src.ui.dialog_theme import POETORE_DIALOG_THEME
from src.ui.poetore_authenticated_search_dialog import (
    CONSENT_HTML,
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


class _ExitedProcess(_Process):
    def __init__(self, exit_code):
        super().__init__()
        self.exit_code = exit_code

    def poll(self):
        return self.exit_code


class _Signal:
    def __init__(self):
        self._callbacks = []

    def connect(self, callback):
        self._callbacks.append(callback)

    def emit(self, value):
        for callback in tuple(self._callbacks):
            callback(value)


class _HelperPackController:
    def __init__(self, state="idle"):
        self.status = HelperPackStatus(state)
        self.status_changed = _Signal()
        self.started = 0
        self.closed = False

    def ensure_started(self):
        self.started += 1

    def publish(self, state, detail="", done=0, total=0):
        self.status = HelperPackStatus(state, detail, done, total)
        self.status_changed.emit(self.status)

    def close(self):
        self.closed = True


def test_consent_requires_explicit_checkbox(qapp):
    dialog = AuthenticatedSearchConsentDialog()
    assert not dialog.enable_button.isEnabled()
    dialog.understood_checkbox.setChecked(True)
    assert dialog.enable_button.isEnabled()
    assert "パスワードそのもの" in CONSENT_TEXT
    assert "公式公開APIになるわけではありません" not in CONSENT_TEXT
    assert dialog.body_label.textFormat() == Qt.RichText
    assert (
        "<strong>ログイン後に発行されるセッション情報をPC内に保存します。"
        "</strong>" in CONSENT_HTML
    )
    assert (
        "<strong>パスワードそのものは、ぽえとれには保存されません。"
        "</strong>" in CONSENT_HTML
    )
    user_facing_storage_copy = (
        "保存されたセッション情報は、認証済み価格検索のためにだけ使用され、"
        "ぽえとれの設定ファイルやログには記録されません。価格検索時の送信先も"
        "公式PoEサイトに限定しています。"
    )
    assert user_facing_storage_copy in CONSENT_TEXT
    assert f"<strong>{user_facing_storage_copy}</strong>" in CONSENT_HTML
    for implementation_term in ("C#", "Python", "通信ヘルパー", "メモリ内"):
        assert implementation_term not in CONSENT_TEXT
        assert implementation_term not in CONSENT_HTML
    assert (
        "<strong>ただし、PoENaviやその配布経路が侵害され、"
        "悪意のある改変版が実行された場合、保存されたセッション情報が盗まれ、"
        "アカウントへ不正にアクセスされる可能性があります。</strong>"
        in CONSENT_HTML
    )
    expected_risks = (
        "非公開のキャラクター・インベントリ・スタッシュ情報を閲覧される",
        "アイテムフィルターを変更される可能性",
        "フォーラム投稿など、本人名義の操作をされる可能性",
    )
    expected_unconfirmed_actions = (
        "ゲームクライアントへのログイン",
        "スタッシュ内アイテムの移動・削除・他人へのトレード",
        "メール・パスワードそのものの取得",
        "クレジットカード情報の取得",
    )
    expected_risk_heading = (
        "もし万が一セッション情報が盗まれた場合に想定される被害の例"
    )
    expected_unconfirmed_heading = (
        "一方、セッション情報だけで直ちにできるとは確認できないことの例"
    )
    for heading in (expected_risk_heading, expected_unconfirmed_heading):
        assert heading in CONSENT_TEXT
        assert f"<strong>{heading}</strong>" in CONSENT_HTML
    for item in (*expected_risks, *expected_unconfirmed_actions):
        assert item in CONSENT_TEXT
        assert f"<li>{item}</li>" in CONSENT_HTML
    assert "Steam・" not in CONSENT_TEXT
    assert "Steam・" not in CONSENT_HTML
    assert CONSENT_HTML.count("<ul") == 2
    assert "公式公開APIになるわけではありません" not in CONSENT_HTML
    assert CONSENT_HTML.count(
        f'color: {POETORE_DIALOG_THEME.accent}; font-weight: 700;'
    ) == 4


def test_helper_download_starts_only_after_explicit_consent_button(
    qapp, monkeypatch,
):
    from src.ui import poetore_authenticated_search_dialog as dialog_module

    controller = _HelperPackController()
    launches = []
    available = {"value": False}

    def launcher(operation):
        launches.append(operation)

    monkeypatch.setattr(dialog_module.sys, "platform", "win32")
    monkeypatch.setattr(dialog_module, "launch_webview2_browser_request", launcher)
    monkeypatch.setattr(
        dialog_module,
        "is_webview2_login_poc_available",
        lambda: available["value"],
    )
    consent_calls = []
    monkeypatch.setattr(
        dialog_module.AuthenticatedSearchConsentDialog,
        "exec",
        lambda self: consent_calls.append("accepted") or QDialog.Accepted,
    )
    dialog = AuthenticatedSearchDialog(
        settings={"enabled": False}, helper_pack_controller=controller,
    )

    assert controller.started == 0
    assert launches == []
    dialog._enable_or_login()

    assert consent_calls == ["accepted"]
    assert controller.started == 1
    assert launches == []
    assert dialog._pending_operation == "login"

    available["value"] = True
    controller.publish("ready")

    assert launches == ["login"]
    assert dialog._pending_operation is None
    dialog.close()


def test_helper_download_error_can_retry_without_repeating_consent(
    qapp, monkeypatch,
):
    from src.ui import poetore_authenticated_search_dialog as dialog_module

    controller = _HelperPackController()
    monkeypatch.setattr(dialog_module.sys, "platform", "win32")
    monkeypatch.setattr(
        dialog_module, "is_webview2_login_poc_available", lambda: False
    )
    consent_calls = []
    monkeypatch.setattr(
        dialog_module.AuthenticatedSearchConsentDialog,
        "exec",
        lambda self: consent_calls.append("accepted") or QDialog.Accepted,
    )
    dialog = AuthenticatedSearchDialog(
        settings={"enabled": False}, helper_pack_controller=controller,
    )

    dialog._enable_or_login()
    controller.publish("error", "network disconnected")
    dialog._enable_or_login()

    assert consent_calls == ["accepted"]
    assert controller.started == 2
    assert "再試行" in dialog.message_label.text()
    dialog.close()


def test_installed_helper_skips_download_and_opens_login(qapp, monkeypatch):
    from src.ui import poetore_authenticated_search_dialog as dialog_module

    controller = _HelperPackController("ready")
    launches = []
    monkeypatch.setattr(dialog_module.sys, "platform", "win32")
    monkeypatch.setattr(
        dialog_module, "is_webview2_login_poc_available", lambda: True
    )
    monkeypatch.setattr(
        dialog_module.AuthenticatedSearchConsentDialog,
        "exec",
        lambda self: QDialog.Accepted,
    )

    def launcher(operation):
        launches.append(operation)

    monkeypatch.setattr(dialog_module, "launch_webview2_browser_request", launcher)
    dialog = AuthenticatedSearchDialog(
        settings={"enabled": False}, helper_pack_controller=controller,
    )
    dialog._enable_or_login()

    assert controller.started == 0
    assert launches == ["login"]
    dialog.close()


def test_auth_dialog_enables_only_after_login_result(qapp, tmp_path):
    launches = []
    prewarm_calls = []

    def launcher(operation):
        request = tmp_path / f"{operation}.request.json"
        result = tmp_path / f"{operation}.result.json"
        request.write_text("{}", encoding="utf-8")
        launch = SimpleNamespace(process=_Process(), request_path=request, result_path=result)
        launches.append((operation, launch))
        return launch

    dialog = AuthenticatedSearchDialog(
        settings={"enabled": False}, launcher=launcher,
        prewarm=lambda: prewarm_calls.append("started"),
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
    assert dialog.status_label.text() == "機能：有効（認証済み価格検索を使用します）"
    assert dialog.login_status_label.text() == "ログイン状態：確認済み"
    assert dialog.login_status_label.property("state") == "success"
    assert prewarm_calls == ["started"]


def test_auth_dialog_rewarms_after_successful_relogin(qapp):
    prewarm_calls = []
    dialog = AuthenticatedSearchDialog(
        settings={"enabled": True},
        launcher=lambda _operation: None,
        prewarm=lambda: prewarm_calls.append("started"),
    )

    dialog._finish({"status": "logged_in"})

    assert dialog.settings()["enabled"]
    assert prewarm_calls == ["started"]


def test_auth_dialog_clear_disables_setting(qapp, tmp_path):
    prewarm_calls = []

    def launcher(operation):
        request = tmp_path / f"{operation}.request.json"
        result = tmp_path / f"{operation}.result.json"
        request.write_text("{}", encoding="utf-8")
        result.write_text(json.dumps({"status": "cleared"}), encoding="utf-8")
        return SimpleNamespace(process=_Process(), request_path=request, result_path=result)

    dialog = AuthenticatedSearchDialog(
        settings={"enabled": True}, launcher=launcher,
        prewarm=lambda: prewarm_calls.append("started"),
    )
    dialog._start("clear")
    dialog._poll()
    assert not dialog.settings()["enabled"]
    assert not prewarm_calls


def test_auth_dialog_clear_confirmation_uses_visible_poetore_theme(qapp):
    dialog = AuthenticatedSearchDialog(
        settings={"enabled": True}, launcher=lambda _operation: None,
    )
    message = dialog._build_clear_confirmation()

    assert "ログイン情報を削除" in message.text()
    assert message.property("dialogTheme") == "poetore"
    assert POETORE_DIALOG_THEME.background in message.styleSheet()
    assert POETORE_DIALOG_THEME.text in message.styleSheet()
    assert message.button(QMessageBox.Yes).text() == "削除して無効にする"
    assert message.button(QMessageBox.No).text() == "キャンセル"
    assert message.defaultButton() == message.button(QMessageBox.No)
    dialog.close()


def test_auth_dialog_clear_confirmation_starts_clear_only_after_yes(
    qapp, monkeypatch,
):
    dialog = AuthenticatedSearchDialog(
        settings={"enabled": True}, launcher=lambda _operation: None,
    )
    operations = []
    monkeypatch.setattr(dialog, "_start", operations.append)
    monkeypatch.setattr(QMessageBox, "exec", lambda self: QMessageBox.No)
    dialog._confirm_clear()
    assert operations == []

    monkeypatch.setattr(QMessageBox, "exec", lambda self: QMessageBox.Yes)
    dialog._confirm_clear()
    assert operations == ["clear"]
    dialog.close()


def test_auth_dialog_distinguishes_unchecked_and_signed_out_states(qapp):
    prewarm_calls = []
    dialog = AuthenticatedSearchDialog(
        settings={"enabled": True}, launcher=lambda _operation: None,
        prewarm=lambda: prewarm_calls.append("started"),
    )

    assert dialog.status_label.text() == "機能：有効（認証済み価格検索を使用します）"
    assert dialog.login_status_label.text() == "ログイン状態：未確認"
    assert dialog.login_status_label.property("state") == "warning"

    dialog._finish({"status": "not_logged_in"})

    assert dialog.login_status_label.text() == "ログイン状態：未ログイン"
    assert dialog.login_status_label.property("state") == "warning"
    assert not prewarm_calls


def test_auth_dialog_is_wide_enough_for_session_management_actions(qapp):
    dialog = AuthenticatedSearchDialog(
        settings={"enabled": True}, launcher=lambda _operation: None,
    )
    dialog.show()
    qapp.processEvents()

    assert dialog.minimumWidth() == 550
    assert dialog.width() >= 550
    assert dialog.clear_button.width() >= dialog.clear_button.sizeHint().width()

    dialog.close()


def test_auth_dialog_explains_authenticated_search_benefit_below_title(qapp):
    dialog = AuthenticatedSearchDialog(
        settings={"enabled": False}, launcher=lambda _operation: None,
    )
    dialog.show()
    qapp.processEvents()

    assert dialog.benefit_label.textFormat() == Qt.RichText
    assert "価格検索をよく使う方におすすめ" in dialog.benefit_label.text()
    assert "匿名検索よりAPIの利用制限に達しにくくなり" in dialog.benefit_label.text()
    assert "利用制限が完全になくなるわけではありません" in dialog.benefit_label.text()
    rare_auto_search = (
        "さらに、認証済み検索では、レア装備もコピー後に「検索」ボタンを"
        "押すことなく、そのまま価格検索できます。"
    )
    assert rare_auto_search in dialog.benefit_label.text()
    assert (
        "また、検索結果の「Mod詳細」から、"
        "出品アイテムの画像・要求値・Mod・Tierを確認できます。"
        in dialog.benefit_label.text()
    )
    assert dialog.benefit_label.text().index(rare_auto_search) < (
        dialog.benefit_label.text().index("Mod詳細")
    )
    assert "日本語で確認できます" not in dialog.benefit_label.text()
    assert dialog.layout().itemAt(1).widget() is dialog.benefit_label
    assert dialog.layout().itemAt(2).widget() is dialog.status_label
    assert dialog.benefit_label.geometry().bottom() < dialog.status_label.geometry().top()

    dialog.close()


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


def test_auth_dialog_reports_runner_exit_instead_of_generic_network_error(qapp, tmp_path):
    request = tmp_path / "login.request.json"
    result = tmp_path / "login.result.json"
    request.write_text("{}", encoding="utf-8")
    dialog = AuthenticatedSearchDialog(
        settings={"enabled": False},
        launcher=lambda _operation: SimpleNamespace(
            process=_ExitedProcess(2), request_path=request, result_path=result,
        ),
    )

    dialog._start("login")
    dialog._poll()

    assert "起動処理" in dialog.message_label.text()
    assert "終了コード: 2" in dialog.message_label.text()


def test_auth_dialog_explains_prerequisite_and_browser_initialization_errors(qapp):
    dialog = AuthenticatedSearchDialog(
        settings={"enabled": False}, launcher=lambda _operation: None,
    )

    dialog._finish({
        "status": "prerequisite_error",
        "missing": [".NET 8 SDK", "Microsoft Edge WebView2 Runtime"],
    })
    assert ".NET 8 SDK" in dialog.message_label.text()
    assert "WebView2 Runtime" in dialog.message_label.text()

    dialog._finish({
        "status": "network_error", "stage": "browser",
        "errorType": "UnauthorizedAccessException",
    })
    assert "初期化" in dialog.message_label.text()
    assert "UnauthorizedAccessException" in dialog.message_label.text()
