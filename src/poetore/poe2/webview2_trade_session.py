"""Windows WebView2-backed Trade2 action session."""

from __future__ import annotations

import json

from PySide6.QtCore import QObject, QTimer, Signal

from .trade_session import format_trade_diagnostic, hideout_action_message
from .webview2_login_poc import launch_webview2_trade_action


class WebView2TradeSession(QObject):
    """Run one explicit hideout action in the persistent WebView2 profile."""

    status_changed = Signal(str)
    action_succeeded = Signal()

    def __init__(self, parent=None, *, launcher=launch_webview2_trade_action):
        super().__init__(parent)
        self._launcher = launcher
        self._launch = None
        self._last_diagnostic = {"status": "not_started", "stage": "idle"}
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(200)
        self._poll_timer.timeout.connect(self._poll_result)

    def request_hideout(self, listing_id, league, payload, _web_url=""):
        if self._launch is not None:
            self.status_changed.emit("前の移動リクエストを処理中です")
            return
        self._last_diagnostic = {"status": "pending", "stage": "waiting"}
        self.status_changed.emit("WebView2で隠れ家への移動情報を確認しています…")
        try:
            self._launch = self._launcher(listing_id, league, payload)
        except (OSError, ValueError) as error:
            self._last_diagnostic = {
                "status": "network_error", "stage": "browser",
            }
            self.status_changed.emit(f"WebView2を起動できませんでした: {error}")
            return
        self._poll_timer.start()

    def _poll_result(self):
        if self._launch is None:
            self._poll_timer.stop()
            return
        result_path = self._launch.result_path
        if result_path.is_file():
            try:
                result = json.loads(result_path.read_text(encoding="utf-8-sig"))
            except (OSError, json.JSONDecodeError):
                return
            if isinstance(result, dict) and result.get("status"):
                self._finish(result)
                return
        process = self._launch.process
        if process.poll() is not None:
            self._finish({"status": "network_error", "stage": "browser"})

    def _finish(self, result):
        launch = self._launch
        self._poll_timer.stop()
        self._launch = None
        self._last_diagnostic = dict(result)
        success, message = hideout_action_message(result)
        self.status_changed.emit(message)
        if success:
            self.action_succeeded.emit()
        if launch is not None:
            self._cleanup_launch_when_exited(launch)

    def _cleanup_launch_when_exited(self, launch, attempts=0):
        if launch.process.poll() is None and attempts < 50:
            QTimer.singleShot(
                200,
                lambda: self._cleanup_launch_when_exited(launch, attempts + 1),
            )
            return
        for path in (launch.request_path, launch.result_path):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass

    def diagnostic_text(self):
        return format_trade_diagnostic(
            self._last_diagnostic,
            has_poe_session=bool(self._last_diagnostic.get("hasPoeSession")),
            current_host=str(self._last_diagnostic.get("currentHost", "")),
        )

    def hide_browser(self):
        """WebView2 helper owns its login window when re-authentication is needed."""
