"""Opt-in and session-management UI for PoE2 authenticated price search."""

from __future__ import annotations

import json
import sys

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
)

from src.poetore.poe2.authenticated_search import (
    normalized_authenticated_search_settings,
)
from src.poetore.poe2.webview2_helper_pack import (
    HelperPackStatus,
    WebView2HelperPackController,
)
from src.poetore.poe2.webview2_login_poc import (
    is_webview2_login_poc_available,
    launch_webview2_browser_request,
    start_webview2_resident_prewarm,
)
from src.ui.dialog_theme import POETORE_DIALOG_THEME, apply_dialog_theme

COOKIE_THEFT_RISK_EXAMPLES = (
    "非公開のキャラクター・インベントリ・スタッシュ情報を閲覧される",
    "アイテムフィルターを変更される可能性",
    "フォーラム投稿など、本人名義の操作をされる可能性",
)
COOKIE_ONLY_UNCONFIRMED_ACTIONS = (
    "ゲームクライアントへのログイン",
    "スタッシュ内アイテムの移動・削除・他人へのトレード",
    "メール・パスワードそのものの取得",
    "クレジットカード情報の取得",
)


def _consent_bullets(items: tuple[str, ...]) -> str:
    return "\n".join(f"・{item}" for item in items)


def _consent_list_html(items: tuple[str, ...]) -> str:
    return "".join(f"<li>{item}</li>" for item in items)


CONSENT_TEXT = f"""この機能を有効にすると、内蔵ブラウザで公式トレードサイトへログインし、ログイン後に発行されるセッション情報をPC内に保存します。パスワードそのものは、ぽえとれには保存されません。

セッション情報が有効な間は、第三者に取得されると、パスワードを入力せずに公式サイト上のアカウントへアクセスされる可能性があります。そのため、パスワードに準じる重要な情報として扱う必要があります。

セッション情報は、あなたのPCにある内蔵ブラウザ専用の保存領域に保存されます。保存されたセッション情報は、認証済み価格検索のためにだけ使用され、ぽえとれの設定ファイルやログには記録されません。価格検索時の送信先も公式PoEサイトに限定しています。ログイン時のみ、選択したログイン方法に応じて認証サービスと通信します。

ただし、PoENaviやその配布経路が侵害され、悪意のある改変版が実行された場合、保存されたセッション情報が盗まれ、アカウントへ不正にアクセスされる可能性があります。

もし万が一セッション情報が盗まれた場合に想定される被害の例
{_consent_bullets(COOKIE_THEFT_RISK_EXAMPLES)}

一方、セッション情報だけで直ちにできるとは確認できないことの例
{_consent_bullets(COOKIE_ONLY_UNCONFIRMED_ACTIONS)}"""

CONSENT_HIGHLIGHT_STYLE = (
    f"color: {POETORE_DIALOG_THEME.accent}; font-weight: 700;"
)
CONSENT_HTML = f"""
<p style="margin: 0 0 12px 0;">この機能を有効にすると、内蔵ブラウザで公式トレードサイトへログインし、<span style="{CONSENT_HIGHLIGHT_STYLE}"><strong>ログイン後に発行されるセッション情報をPC内に保存します。</strong></span><span style="{CONSENT_HIGHLIGHT_STYLE}"><strong>パスワードそのものは、ぽえとれには保存されません。</strong></span></p>
<p style="margin: 0 0 12px 0;">セッション情報が有効な間は、第三者に取得されると、パスワードを入力せずに公式サイト上のアカウントへアクセスされる可能性があります。そのため、パスワードに準じる重要な情報として扱う必要があります。</p>
<p style="margin: 0 0 12px 0;">セッション情報は、あなたのPCにある内蔵ブラウザ専用の保存領域に保存されます。<span style="{CONSENT_HIGHLIGHT_STYLE}"><strong>保存されたセッション情報は、認証済み価格検索のためにだけ使用され、ぽえとれの設定ファイルやログには記録されません。価格検索時の送信先も公式PoEサイトに限定しています。</strong></span>ログイン時のみ、選択したログイン方法に応じて認証サービスと通信します。</p>
<p style="margin: 0 0 12px 0;"><span style="{CONSENT_HIGHLIGHT_STYLE}"><strong>ただし、PoENaviやその配布経路が侵害され、悪意のある改変版が実行された場合、保存されたセッション情報が盗まれ、アカウントへ不正にアクセスされる可能性があります。</strong></span></p>
<p style="margin: 0 0 2px 0;"><strong>もし万が一セッション情報が盗まれた場合に想定される被害の例</strong></p>
<ul style="margin: 0 0 10px 20px; padding: 0;">{_consent_list_html(COOKIE_THEFT_RISK_EXAMPLES)}</ul>
<p style="margin: 0 0 2px 0;"><strong>一方、セッション情報だけで直ちにできるとは確認できないことの例</strong></p>
<ul style="margin: 0 0 0 20px; padding: 0;">{_consent_list_html(COOKIE_ONLY_UNCONFIRMED_ACTIONS)}</ul>
""".strip()

BENEFIT_HTML = f"""
<p style="margin: 0 0 4px 0; color: {POETORE_DIALOG_THEME.accent};"><strong>価格検索をよく使う方におすすめ</strong></p>
<p style="margin: 0 0 4px 0;">公式サイトにログインして検索することで、匿名検索よりAPIの利用制限に達しにくくなり、続けて価格を確認しやすくなります。</p>
<p style="margin: 0 0 6px 0; color: {POETORE_DIALOG_THEME.muted_text};">※利用制限が完全になくなるわけではありません。</p>
<p style="margin: 0 0 4px 0;">さらに、認証済み検索では、レア装備もコピー後に「検索」ボタンを押すことなく、そのまま価格検索できます。</p>
<p style="margin: 0;">また、検索結果の「Mod詳細」から、出品アイテムの画像・要求値・Mod・Tierを確認できます。</p>
""".strip()


class AuthenticatedSearchConsentDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("認証済み価格検索について")
        self.setMinimumWidth(620)
        apply_dialog_theme(self, POETORE_DIALOG_THEME)
        layout = QVBoxLayout(self)
        title = QLabel("認証済み価格検索について")
        title.setProperty("uiRole", "title")
        layout.addWidget(title)
        self.body_label = QLabel(CONSENT_HTML)
        self.body_label.setTextFormat(Qt.RichText)
        self.body_label.setWordWrap(True)
        self.body_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.body_scroll = QScrollArea()
        self.body_scroll.setObjectName("authenticatedSearchConsentScroll")
        self.body_scroll.setFrameShape(QFrame.NoFrame)
        self.body_scroll.setWidgetResizable(True)
        self.body_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.body_scroll.setMinimumHeight(480)
        self.body_scroll.setWidget(self.body_label)
        layout.addWidget(self.body_scroll)
        self.understood_checkbox = QCheckBox(
            "上記のリスクを理解し、認証済み価格検索を有効にします"
        )
        layout.addWidget(self.understood_checkbox)
        footer = QHBoxLayout()
        footer.addStretch()
        cancel = QPushButton("キャンセル")
        cancel.clicked.connect(self.reject)
        self.enable_button = QPushButton("ログインして有効にする")
        self.enable_button.setProperty("buttonRole", "primary")
        self.enable_button.setEnabled(False)
        self.enable_button.clicked.connect(self.accept)
        self.understood_checkbox.toggled.connect(self.enable_button.setEnabled)
        footer.addWidget(cancel)
        footer.addWidget(self.enable_button)
        layout.addLayout(footer)


class AuthenticatedSearchDialog(QDialog):
    def __init__(
        self,
        parent=None,
        *,
        settings=None,
        launcher=None,
        prewarm=None,
        helper_pack_controller=None,
    ):
        super().__init__(parent)
        self._settings = normalized_authenticated_search_settings(settings)
        self._launcher = launcher or launch_webview2_browser_request
        self._prewarm = (
            prewarm if prewarm is not None else start_webview2_resident_prewarm
        )
        self._launch = None
        self._pending_enable = False
        self._pending_operation = None
        self._consent_granted = False
        self._login_state = "unchecked"
        self._helper_pack_controller = (
            helper_pack_controller
            if helper_pack_controller is not None
            else WebView2HelperPackController(self)
        )
        self._helper_pack_controller.status_changed.connect(
            self._on_helper_pack_status
        )
        self.setWindowTitle("認証済み価格検索")
        self.setMinimumWidth(550)
        apply_dialog_theme(self, POETORE_DIALOG_THEME)
        layout = QVBoxLayout(self)
        title = QLabel("認証済み価格検索（PoE2）")
        title.setProperty("uiRole", "title")
        layout.addWidget(title)
        self.benefit_label = QLabel(BENEFIT_HTML)
        self.benefit_label.setTextFormat(Qt.RichText)
        self.benefit_label.setWordWrap(True)
        self.benefit_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.benefit_label)
        self.status_label = QLabel()
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)
        self.login_status_label = QLabel()
        self.login_status_label.setWordWrap(True)
        layout.addWidget(self.login_status_label)
        self.message_label = QLabel("")
        self.message_label.setProperty("uiRole", "muted")
        self.message_label.setWordWrap(True)
        layout.addWidget(self.message_label)
        actions = QHBoxLayout()
        self.enable_button = QPushButton()
        self.enable_button.clicked.connect(self._enable_or_login)
        self.check_button = QPushButton("ログイン状態を確認")
        self.check_button.clicked.connect(lambda: self._start("check"))
        self.clear_button = QPushButton("認証データを削除して無効にする")
        self.clear_button.clicked.connect(self._confirm_clear)
        actions.addWidget(self.enable_button)
        actions.addWidget(self.check_button)
        actions.addWidget(self.clear_button)
        layout.addLayout(actions)
        footer = QHBoxLayout()
        footer.addStretch()
        close = QPushButton("閉じる")
        close.clicked.connect(self.accept)
        footer.addWidget(close)
        layout.addLayout(footer)
        self._timer = QTimer(self)
        self._timer.setInterval(200)
        self._timer.timeout.connect(self._poll)
        self._refresh()

    def closeEvent(self, event):
        launch = self._launch
        self._launch = None
        self._timer.stop()
        if launch is not None:
            try:
                if launch.process.poll() is None:
                    launch.process.terminate()
            except OSError:
                pass
            for path in (launch.request_path, launch.result_path):
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass
        self._pending_operation = None
        self._helper_pack_controller.close()
        super().closeEvent(event)

    def settings(self) -> dict:
        return dict(self._settings)

    def _refresh(self):
        enabled = bool(self._settings["enabled"])
        self.status_label.setText(
            "機能：有効（認証済み価格検索を使用します）"
            if enabled else "機能：無効（匿名検索を使用します）"
        )
        login_states = {
            "confirmed": ("ログイン状態：確認済み", "success"),
            "signed_out": ("ログイン状態：未ログイン", "warning"),
            "failed": ("ログイン状態：確認失敗", "error"),
            "unchecked": ("ログイン状態：未確認", "warning"),
        }
        login_text, login_visual_state = (
            ("ログイン状態：確認中…", "warning")
            if self._launch is not None
            else login_states[self._login_state]
        )
        self.login_status_label.setText(login_text)
        self.login_status_label.setProperty("state", login_visual_state)
        self.login_status_label.setVisible(enabled)
        self.login_status_label.style().unpolish(self.login_status_label)
        self.login_status_label.style().polish(self.login_status_label)
        pack_status = self._helper_pack_controller.status
        installing = pack_status.state in {"checking", "downloading", "installing"}
        self.enable_button.setText(
            "取得中…"
            if installing
            else ("ログインし直す" if enabled else "有効にする")
        )
        self.check_button.setVisible(enabled)
        self.clear_button.setVisible(enabled)
        custom_launcher = self._launcher is not launch_webview2_browser_request
        supported = sys.platform == "win32" or custom_launcher
        for button in (self.enable_button, self.check_button, self.clear_button):
            button.setEnabled(supported and self._launch is None and not installing)
        if not supported:
            self.message_label.setText("認証済み価格検索はWindows版で利用できます。")
        elif (
            not custom_launcher
            and not is_webview2_login_poc_available()
            and pack_status.state == "idle"
            and not self.message_label.text()
        ):
            self.message_label.setText(
                "初回のみ、「有効にする」から必要なWebView2ヘルパーを取得します。"
            )

    def _enable_or_login(self):
        if not self._settings["enabled"] and not self._consent_granted:
            consent = AuthenticatedSearchConsentDialog(self)
            if not consent.exec():
                return
            self._consent_granted = True
            self._pending_enable = True
        self._start("login")

    def _on_helper_pack_status(self, status: HelperPackStatus):
        if status.state == "checking":
            self.message_label.setText("WebView2ヘルパーの公開ハッシュを確認しています…")
        elif status.state == "downloading":
            if status.total > 0:
                done_mb = status.done / (1024 * 1024)
                total_mb = status.total / (1024 * 1024)
                self.message_label.setText(
                    f"WebView2ヘルパーを取得しています… {done_mb:.1f}/{total_mb:.1f} MiB"
                )
            else:
                self.message_label.setText("WebView2ヘルパーを取得しています…")
        elif status.state == "installing":
            self.message_label.setText("WebView2ヘルパーを安全に導入しています…")
        elif status.state == "error":
            self.message_label.setText(
                f"WebView2ヘルパーを取得できませんでした: {status.detail}。"
                "「有効にする」から再試行できます。"
            )
        elif status.state == "ready" and self._pending_operation is not None:
            operation = self._pending_operation
            self._pending_operation = None
            self.message_label.setText("WebView2ヘルパーの導入が完了しました。")
            self._refresh()
            self._start(operation)
            return
        self._refresh()

    def _build_clear_confirmation(self) -> QMessageBox:
        message = QMessageBox(self)
        message.setWindowTitle("認証データを削除")
        message.setIcon(QMessageBox.Question)
        message.setText(
            "内蔵ブラウザのログイン情報を削除し、"
            "認証済み価格検索を無効にしますか？"
        )
        message.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        delete_button = message.button(QMessageBox.Yes)
        cancel_button = message.button(QMessageBox.No)
        delete_button.setText("削除して無効にする")
        delete_button.setProperty("buttonRole", "danger")
        cancel_button.setText("キャンセル")
        message.setDefaultButton(cancel_button)
        apply_dialog_theme(message, POETORE_DIALOG_THEME)
        return message

    def _confirm_clear(self):
        message = self._build_clear_confirmation()
        answer = message.exec()
        if answer == QMessageBox.Yes:
            self._start("clear")

    def _start(self, operation: str):
        if self._launch is not None:
            return
        if (
            self._launcher is launch_webview2_browser_request
            and not is_webview2_login_poc_available()
        ):
            if sys.platform != "win32":
                self.message_label.setText("認証済み価格検索はWindows版で利用できます。")
                return
            self._pending_operation = operation
            self._helper_pack_controller.ensure_started()
            self._refresh()
            return
        try:
            self._launch = self._launcher(operation)
        except (OSError, ValueError) as error:
            self.message_label.setText(f"内蔵ブラウザを起動できませんでした: {error}")
            self._pending_enable = False
            return
        self.message_label.setText(
            "公式サイトへのログイン画面を開きました。"
            if operation == "login" else "内蔵ブラウザで処理しています…"
        )
        self._refresh()
        self._timer.start()

    def _poll(self):
        if self._launch is None:
            self._timer.stop()
            return
        if self._launch.result_path.is_file():
            try:
                result = json.loads(
                    self._launch.result_path.read_text(encoding="utf-8-sig")
                )
            except (OSError, json.JSONDecodeError):
                return
            if isinstance(result, dict) and result.get("status"):
                self._finish(result)
                return
        exit_code = self._launch.process.poll()
        if exit_code is not None:
            self._finish({
                "status": "launcher_error",
                "stage": "runner",
                "exitCode": exit_code,
            })

    def _finish(self, result: dict):
        launch = self._launch
        self._launch = None
        self._timer.stop()
        status = str(result.get("status", ""))
        if status == "logged_in":
            if self._pending_enable:
                self._settings["enabled"] = True
            self._login_state = "confirmed"
            self.message_label.setText("公式サイトへのログインを確認しました。")
        elif status == "not_logged_in":
            self._login_state = "signed_out"
            self.message_label.setText("公式サイトへログインしていません。")
        elif status == "cleared":
            self._settings["enabled"] = False
            self._login_state = "unchecked"
            self.message_label.setText("認証データを削除し、匿名検索へ戻しました。")
        elif status == "closed_before_request":
            self._login_state = "unchecked"
            self.message_label.setText("ログインが完了する前に画面が閉じられました。")
        elif status == "prerequisite_error":
            self._login_state = "failed"
            missing = result.get("missing")
            missing_text = "、".join(
                str(value) for value in missing
                if str(value).strip()
            ) if isinstance(missing, list) else "必要な実行環境"
            self.message_label.setText(
                f"内蔵ブラウザに必要な環境が見つかりません: {missing_text}。"
                "WebView2ヘルパーのセットアップを実行してください。"
            )
        elif status == "launcher_error":
            self._login_state = "failed"
            stage = str(result.get("stage", "runner"))
            exit_code = result.get("exitCode")
            details = f"終了コード: {exit_code}" if exit_code is not None else stage
            self.message_label.setText(
                f"内蔵ブラウザの起動処理に失敗しました（{details}）。"
            )
        elif status == "network_error" and result.get("stage") == "browser":
            self._login_state = "failed"
            error_type = str(result.get("errorType", "UnknownError"))
            self.message_label.setText(
                f"内蔵ブラウザを初期化できませんでした（{error_type}）。"
            )
        else:
            self._login_state = "failed"
            self.message_label.setText("内蔵ブラウザの処理に失敗しました。")
        self._pending_enable = False
        if launch is not None:
            for path in (launch.request_path, launch.result_path):
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass
        self._refresh()
        if status == "logged_in" and self._settings["enabled"]:
            self._prewarm()
