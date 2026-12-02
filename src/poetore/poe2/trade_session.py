"""Authenticated Trade2 browser session for user-triggered hideout travel."""

from __future__ import annotations

from copy import deepcopy
import json

from PySide6.QtCore import QObject, QTimer, QUrl, Signal
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
from PySide6.QtWebEngineWidgets import QWebEngineView


TRADE_HOME_URL = "https://www.pathofexile.com/trade2"


def build_hideout_action_script(listing_id: str, league: str, payload: dict) -> str:
    """Build an authenticated search/fetch followed by one travel action POST."""
    listing_json = json.dumps(str(listing_id))
    league_json = json.dumps(str(league))
    payload_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return f"""
window.__poenaviHideoutResult = null;
(async () => {{
  const listingId = {listing_json};
  const league = {league_json};
  const searchPayload = {payload_json};
  try {{
    const searchUrl = '/api/trade2/search/poe2/' + encodeURIComponent(league);
    const searchResponse = await fetch(searchUrl, {{
      method: 'POST',
      credentials: 'include',
      referrer: 'https://www.pathofexile.com/trade2',
      headers: {{
        'Accept': 'application/json',
        'Content-Type': 'application/json',
        'X-Requested-With': 'XMLHttpRequest'
      }},
      body: JSON.stringify(searchPayload)
    }});
    if (searchResponse.status === 401 || searchResponse.status === 403) {{
      return {{status: 'login_required'}};
    }}
    if (searchResponse.status === 429) return {{status: 'rate_limited'}};
    if (!searchResponse.ok) {{
      return {{status: 'search_error', httpStatus: searchResponse.status}};
    }}
    const searchData = await searchResponse.json();
    const queryId = searchData && searchData.id;
    if (!queryId) return {{status: 'search_error'}};

    const fetchUrl = '/api/trade2/fetch/' + encodeURIComponent(listingId)
      + '?query=' + encodeURIComponent(queryId) + '&realm=poe2';
    const listingResponse = await fetch(fetchUrl, {{
      credentials: 'include',
      referrer: 'https://www.pathofexile.com/trade2',
      headers: {{
        'Accept': 'application/json',
        'X-Requested-With': 'XMLHttpRequest'
      }}
    }});
    if (listingResponse.status === 401 || listingResponse.status === 403) {{
      return {{status: 'login_required'}};
    }}
    if (listingResponse.status === 429) return {{status: 'rate_limited'}};
    if (!listingResponse.ok) {{
      return {{status: 'fetch_error', httpStatus: listingResponse.status}};
    }}
    const listingData = await listingResponse.json();
    const row = listingData && listingData.result && listingData.result[0];
    const token = row && row.listing
      && (row.listing.hideout_token || row.listing.whisper_token);
    if (!token) return {{status: 'token_missing'}};

    const actionResponse = await fetch('/api/trade2/whisper', {{
      method: 'POST',
      credentials: 'include',
      referrer: 'https://www.pathofexile.com/trade2',
      headers: {{
        'Content-Type': 'application/json',
        'X-Requested-With': 'XMLHttpRequest'
      }},
      body: JSON.stringify({{token}})
    }});
    if (actionResponse.status === 401 || actionResponse.status === 403) {{
      return {{status: 'login_required'}};
    }}
    if (actionResponse.status === 429) return {{status: 'rate_limited'}};
    let actionData = {{}};
    try {{ actionData = await actionResponse.json(); }} catch (_error) {{}}
    if (!actionResponse.ok) {{
      return {{
        status: 'action_error',
        httpStatus: actionResponse.status,
        message: actionData.message || actionData.error || ''
      }};
    }}
    if (actionData.success) return {{status: 'success'}};
    return {{
      status: 'rejected',
      message: actionData.message || actionData.error || ''
    }};
  }} catch (error) {{
    return {{status: 'network_error', message: String(error)}};
  }}
}})().then((result) => {{
  window.__poenaviHideoutResult = result;
}}).catch((error) => {{
  window.__poenaviHideoutResult = {{
    status: 'network_error', message: String(error)
  }};
}});
true;
"""


def hideout_action_message(result) -> tuple[bool, str]:
    """Map the browser result to a short Japanese UI message."""
    result = result if isinstance(result, dict) else {}
    status = str(result.get("status", ""))
    raw_message = str(result.get("message", "")).strip()
    if status == "success":
        return True, "隠れ家への移動をリクエストしました"
    if status == "login_required":
        return False, "公式サイトへログインしてください"
    if status == "token_missing":
        return False, "認証済み検索でも移動情報を取得できませんでした。出品状態を確認してください"
    if status == "search_error":
        return False, "認証済み検索を実行できませんでした。条件を再検索してからお試しください"
    if status == "rate_limited":
        return False, "リクエスト制限中です。しばらく待ってから再実行してください"
    if "must be in-game" in raw_message.casefold():
        return False, "ゲームを起動し、キャラクターへログインしてから再実行してください"
    if status == "rejected":
        return False, raw_message or "移動できませんでした。出品が売却済みの可能性があります"
    if status == "fetch_error":
        return False, "対象出品を再取得できませんでした"
    if status == "action_error":
        return False, raw_message or "隠れ家への移動リクエストに失敗しました"
    return False, "通信に失敗しました。接続を確認して再実行してください"


def parse_browser_action_result(result):
    """Decode Qt WebEngine's JSON-string result without accepting invalid data."""
    try:
        parsed = json.loads(result) if isinstance(result, str) else result
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


class Poe2TradeSession(QObject):
    """Share one official-site browser session with manual Trade2 actions."""

    status_changed = Signal(str)
    browser_requested = Signal(str)
    action_succeeded = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._profile = QWebEngineProfile("poenavi-poe2-trade", self)
        self._profile.setPersistentCookiesPolicy(
            QWebEngineProfile.PersistentCookiesPolicy.ForcePersistentCookies
        )
        self._has_poe_session = False
        cookie_store = self._profile.cookieStore()
        cookie_store.cookieAdded.connect(self._on_cookie_added)
        cookie_store.cookieRemoved.connect(self._on_cookie_removed)
        cookie_store.loadAllCookies()
        self._view = QWebEngineView()
        page = QWebEnginePage(self._profile, self._view)
        self._view.setPage(page)
        page.newWindowRequested.connect(lambda request: request.openIn(page))
        self._pending_action = None
        self._page_ready = False
        self._execute_after_load = False
        self._running = False
        self._poll_attempts = 0
        self._view.loadStarted.connect(self._on_load_started)
        self._view.loadFinished.connect(self._on_load_finished)
        self._view.load(QUrl(TRADE_HOME_URL))

    @property
    def browser_view(self):
        """Return the official-site view so the owning Market window can embed it."""
        return self._view

    def request_hideout(
        self, listing_id: str, league: str, payload: dict, web_url: str
    ):
        """Execute exactly one action for one explicit result-card click."""
        listing_id = str(listing_id).strip()
        league = str(league).strip()
        if not listing_id or not league or not isinstance(payload, dict):
            self.status_changed.emit("対象出品の情報が不足しています")
            return
        if self._running:
            self.status_changed.emit("前の移動リクエストを処理中です")
            return
        self._pending_action = (
            listing_id, league, deepcopy(payload), str(web_url)
        )
        self.status_changed.emit("隠れ家への移動情報を確認しています…")
        if self._page_ready:
            if self._current_page_is_poe():
                self._execute_pending_action()
            else:
                self._load_trade_home_for_pending_action()
        else:
            self._execute_after_load = True

    def reload_browser(self):
        """Reload only the current login page without consuming the action."""
        self._execute_after_load = False
        self._page_ready = False
        self._view.reload()

    def retry_pending_action(self):
        if not self._pending_action:
            self.status_changed.emit("再実行する出品がありません")
            return
        if not self._current_page_is_poe():
            self._load_trade_home_for_pending_action()
            return
        self._execute_pending_action()

    def _current_page_is_poe(self) -> bool:
        return self._view.url().host().casefold().endswith("pathofexile.com")

    def _load_trade_home_for_pending_action(self):
        self._page_ready = False
        self._execute_after_load = True
        self._view.load(QUrl(TRADE_HOME_URL))

    def _on_load_started(self):
        self._page_ready = False

    @staticmethod
    def _cookie_name(cookie) -> str:
        try:
            return bytes(cookie.name()).decode("ascii", errors="ignore")
        except (AttributeError, TypeError, ValueError):
            return ""

    def _on_cookie_added(self, cookie):
        if self._cookie_name(cookie) == "POESESSID":
            self._has_poe_session = True

    def _on_cookie_removed(self, cookie):
        if self._cookie_name(cookie) == "POESESSID":
            self._has_poe_session = False

    def _on_load_finished(self, ok: bool):
        self._page_ready = bool(ok)
        execute_after_load = self._execute_after_load
        self._execute_after_load = False
        if ok and self._pending_action and execute_after_load:
            self._execute_pending_action()
        elif not ok and self._pending_action:
            self.status_changed.emit("公式サイトを読み込めませんでした")
            self.browser_requested.emit(self._view.url().toString())

    def _execute_pending_action(self):
        if self._running or not self._pending_action:
            return
        listing_id, league, payload, _web_url = self._pending_action
        self._running = True
        self._poll_attempts = 0
        self._view.page().runJavaScript(
            build_hideout_action_script(listing_id, league, payload)
        )
        QTimer.singleShot(100, self._poll_action_result)

    def _poll_action_result(self):
        if not self._running:
            return
        self._poll_attempts += 1
        self._view.page().runJavaScript(
            "JSON.stringify(window.__poenaviHideoutResult || null)",
            self._receive_polled_result,
        )

    def _receive_polled_result(self, result):
        if not self._running:
            return
        parsed = parse_browser_action_result(result)
        if isinstance(parsed, dict) and parsed.get("status"):
            self._handle_action_result(parsed)
            return
        if self._poll_attempts >= 300:
            self._handle_action_result({"status": "network_error"})
            return
        QTimer.singleShot(100, self._poll_action_result)

    def _handle_action_result(self, result):
        self._running = False
        if (
            isinstance(result, dict)
            and result.get("status") == "token_missing"
            and not self._has_poe_session
        ):
            result = {"status": "login_required"}
        success, message = hideout_action_message(result)
        self.status_changed.emit(message)
        if success:
            self._pending_action = None
            self.action_succeeded.emit()
            return
        if isinstance(result, dict) and result.get("status") == "login_required":
            self.browser_requested.emit(self._view.url().toString())

    def close(self):
        self._pending_action = None
        self._execute_after_load = False
        self._running = False
        self._view.stop()
        self._view.page().deleteLater()
        self._view.deleteLater()

    def hide_browser(self):
        """The owner controls visibility; keeping the view alive preserves cookies."""
