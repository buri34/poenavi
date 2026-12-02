"""Authenticated Trade2 browser session for user-triggered hideout travel."""

from __future__ import annotations

import json
import re
from copy import deepcopy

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
  const diagnostic = {{stage: 'search'}};
  const finish = (status, extra = {{}}) => Object.assign(
    {{status}}, diagnostic, extra
  );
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
    diagnostic.httpStatus = searchResponse.status;
    if (searchResponse.status === 401 || searchResponse.status === 403) {{
      return finish('login_required');
    }}
    if (searchResponse.status === 429) return finish('rate_limited');
    if (!searchResponse.ok) {{
      return finish('search_error');
    }}
    const searchData = await searchResponse.json();
    const queryId = searchData && searchData.id;
    const searchResults = searchData && Array.isArray(searchData.result)
      ? searchData.result : [];
    diagnostic.searchResultCount = searchResults.length;
    diagnostic.listingInSearch = searchResults.includes(listingId);
    if (!queryId) return finish('search_error');

    diagnostic.stage = 'fetch';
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
    diagnostic.httpStatus = listingResponse.status;
    if (listingResponse.status === 401 || listingResponse.status === 403) {{
      return finish('login_required');
    }}
    if (listingResponse.status === 429) return finish('rate_limited');
    if (!listingResponse.ok) {{
      return finish('fetch_error');
    }}
    const listingData = await listingResponse.json();
    const fetchResults = listingData && Array.isArray(listingData.result)
      ? listingData.result : [];
    const row = fetchResults[0];
    diagnostic.fetchResultCount = fetchResults.length;
    diagnostic.listingFound = Boolean(row && row.listing);
    diagnostic.tokenSource = row && row.listing && row.listing.hideout_token
      ? 'hideout_token'
      : row && row.listing && row.listing.whisper_token
        ? 'whisper_token' : 'none';
    const token = row && row.listing
      && (row.listing.hideout_token || row.listing.whisper_token);
    if (!token) return finish('token_missing');

    diagnostic.stage = 'action';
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
    diagnostic.httpStatus = actionResponse.status;
    if (actionResponse.status === 401 || actionResponse.status === 403) {{
      return finish('login_required');
    }}
    if (actionResponse.status === 429) return finish('rate_limited');
    let actionData = {{}};
    try {{ actionData = await actionResponse.json(); }} catch (_error) {{}}
    if (!actionResponse.ok) {{
      return finish('action_error', {{
        message: actionData.message || actionData.error || ''
      }});
    }}
    if (actionData.success) return finish('success');
    return finish('rejected', {{
      message: actionData.message || actionData.error || ''
    }});
  }} catch (error) {{
    return finish('network_error', {{message: String(error)}});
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


def format_trade_diagnostic(
    result, *, has_poe_session: bool, current_host: str
) -> str:
    """Format a shareable diagnostic using only explicitly safe fields."""
    result = result if isinstance(result, dict) else {}

    def safe_code(name: str, default: str, allowed: set[str]) -> str:
        value = str(result.get(name, default)).strip().casefold()
        return value if value in allowed else default

    def safe_count(name: str) -> str:
        value = result.get(name)
        return str(value) if isinstance(value, int) and not isinstance(value, bool) else "不明"

    def yes_no(name: str) -> str:
        value = result.get(name)
        return "はい" if value is True else "いいえ" if value is False else "不明"

    host_candidate = str(current_host or "").strip()
    host = (
        host_candidate
        if len(host_candidate) <= 120
        and re.fullmatch(r"[A-Za-z0-9.-]+", host_candidate)
        else "不明"
    )
    http_status = result.get("httpStatus")
    http_text = (
        str(http_status)
        if isinstance(http_status, int) and not isinstance(http_status, bool)
        else "不明"
    )
    statuses = {
        "not_started", "pending", "running", "load_error", "success",
        "login_required", "token_missing", "search_error", "fetch_error",
        "action_error", "rate_limited", "rejected", "network_error",
    }
    stages = {"idle", "waiting", "browser", "search", "fetch", "action", "unknown"}
    token_sources = {"hideout_token", "whisper_token", "none", "unknown"}
    token_source = safe_code("tokenSource", "unknown", token_sources)
    token_labels = {
        "hideout_token": "hideout_token",
        "whisper_token": "whisper_token",
        "none": "なし",
        "unknown": "不明",
    }
    browser_failure_kinds = {
        "navigation": "ページ読込",
        "cookie_check": "ログイン状態確認",
        "initialization": "WebView2初期化",
    }
    failure_kind = safe_code(
        "browserFailureKind", "unknown", set(browser_failure_kinds) | {"unknown"}
    )
    error_candidate = str(result.get("browserErrorType", "")).strip()
    browser_error = (
        error_candidate
        if len(error_candidate) <= 80
        and re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]*", error_candidate)
        else "不明"
    )
    return "\n".join((
        "PoENavi PoE2 移動診断",
        f"状態: {safe_code('status', 'not_started', statuses)}",
        f"処理段階: {safe_code('stage', 'unknown', stages)}",
        f"HTTP: {http_text}",
        f"現在ホスト: {host}",
        f"POESESSID: {'検出あり' if has_poe_session else '検出なし'}",
        f"認証検索件数: {safe_count('searchResultCount')}",
        f"対象出品が検索結果内: {yes_no('listingInSearch')}",
        f"fetch結果件数: {safe_count('fetchResultCount')}",
        "出品データ: " + (
            "あり" if result.get("listingFound") is True
            else "なし" if result.get("listingFound") is False
            else "不明"
        ),
        f"移動token種別: {token_labels.get(token_source, '不明')}",
        f"ブラウザ失敗箇所: {browser_failure_kinds.get(failure_kind, '不明')}",
        f"ブラウザエラー種別: {browser_error}",
        "※ Cookie値・出品ID・移動token値は含まれていません",
    ))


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
    if status == "network_error" and result.get("stage") == "browser":
        return False, "WebView2の読込に失敗しました。もう一度お試しください。続く場合は「状況をコピー」で共有してください"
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
        self._last_diagnostic = {"status": "not_started", "stage": "idle"}
        self._view.loadStarted.connect(self._on_load_started)
        self._view.loadFinished.connect(self._on_load_finished)
        self._view.load(QUrl(TRADE_HOME_URL))

    @property
    def browser_view(self):
        """Return the official-site view so the owning Market window can embed it."""
        return self._view

    def diagnostic_text(self) -> str:
        """Return the latest shareable action diagnostic without credentials."""
        return format_trade_diagnostic(
            self._last_diagnostic,
            has_poe_session=self._has_poe_session,
            current_host=self._view.url().host(),
        )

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
        self._last_diagnostic = {"status": "pending", "stage": "waiting"}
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
            self._last_diagnostic = {"status": "load_error", "stage": "browser"}
            self.status_changed.emit("公式サイトを読み込めませんでした")
            self.browser_requested.emit(self._view.url().toString())

    def _execute_pending_action(self):
        if self._running or not self._pending_action:
            return
        listing_id, league, payload, _web_url = self._pending_action
        self._running = True
        self._poll_attempts = 0
        self._last_diagnostic = {"status": "running", "stage": "search"}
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
        if isinstance(result, dict):
            self._last_diagnostic = dict(result)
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
