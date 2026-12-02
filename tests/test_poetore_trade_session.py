import json

from PySide6.QtNetwork import QNetworkCookie

from src.poetore.poe2.trade_session import (
    Poe2TradeSession,
    build_hideout_action_script,
    hideout_action_message,
    parse_browser_action_result,
)


def test_trade_session_exposes_embeddable_browser_instead_of_login_window():
    assert isinstance(Poe2TradeSession.browser_view, property)
    assert hasattr(Poe2TradeSession, "browser_requested")
    assert hasattr(Poe2TradeSession, "action_succeeded")
    assert not hasattr(Poe2TradeSession, "show_login_window")


def test_hideout_action_script_researches_with_authenticated_session_then_posts_once():
    payload = {
        "query": {"status": {"option": "securable"}},
        "sort": {"price": "asc"},
    }
    script = build_hideout_action_script("listing/id", "Standard", payload)

    assert "/api/trade2/search/poe2/" in script
    assert "/api/trade2/fetch/" in script
    assert "&realm=poe2" in script
    assert "/api/trade2/whisper" in script
    assert "X-Requested-With" in script
    assert "row.listing.hideout_token || row.listing.whisper_token" in script
    assert script.count("method: 'POST'") == 2
    assert json.dumps("listing/id") in script
    assert json.dumps("Standard") in script
    assert json.dumps(payload, ensure_ascii=False, separators=(",", ":")) in script
    assert "searchData.id" in script
    assert "window.__poenaviHideoutResult = result" in script


def test_hideout_action_messages_cover_login_expiry_game_and_rate_limit():
    assert hideout_action_message({"status": "success"}) == (
        True, "隠れ家への移動をリクエストしました"
    )
    assert hideout_action_message({"status": "login_required"}) == (
        False, "公式サイトへログインしてください"
    )
    assert "認証済み検索" in hideout_action_message({"status": "token_missing"})[1]
    assert "ゲーム" in hideout_action_message({
        "status": "rejected",
        "message": "Your account must be in-game to use this feature",
    })[1]
    assert "しばらく" in hideout_action_message({"status": "rate_limited"})[1]
    assert "認証済み検索" in hideout_action_message({"status": "search_error"})[1]


def test_browser_action_result_decodes_qt_json_string():
    assert parse_browser_action_result('{"status":"success"}') == {
        "status": "success"
    }
    assert parse_browser_action_result("") is None
    assert parse_browser_action_result("null") is None


def test_trade_session_manual_reload_does_not_auto_execute_pending_action(
    qapp, qtbot, monkeypatch
):
    session = Poe2TradeSession()
    session._pending_action = ("listing", "Standard", {}, "https://example.invalid")
    session._execute_after_load = True
    calls = []
    reloads = []
    monkeypatch.setattr(session, "_execute_pending_action", lambda: calls.append(True))
    monkeypatch.setattr(session.browser_view, "reload", lambda: reloads.append(True))

    session.reload_browser()
    session._on_load_finished(True)

    assert reloads == [True]
    assert calls == []
    session.close()
    session.deleteLater()
    qtbot.wait(50)


def test_token_missing_without_poe_session_reopens_login(qapp, qtbot):
    session = Poe2TradeSession()
    session._pending_action = ("listing", "Standard", {}, "https://example.invalid")
    session._has_poe_session = False
    statuses = []
    browser_requests = []
    session.status_changed.connect(statuses.append)
    session.browser_requested.connect(browser_requests.append)

    session._handle_action_result({"status": "token_missing"})

    assert statuses[-1] == "公式サイトへログインしてください"
    assert browser_requests
    session.close()
    session.deleteLater()
    qtbot.wait(50)


def test_trade_session_tracks_poe_session_cookie_without_copying_value(qapp, qtbot):
    session = Poe2TradeSession()
    cookie = QNetworkCookie(b"POESESSID", b"test-session-value")

    session._on_cookie_added(cookie)
    assert session._has_poe_session

    session._on_cookie_removed(cookie)
    assert not session._has_poe_session
    session.close()
    session.deleteLater()
    qtbot.wait(50)


def test_trade_session_returns_from_external_login_host_before_action(
    qapp, qtbot, monkeypatch
):
    session = Poe2TradeSession()
    session._page_ready = True
    loads = []
    actions = []
    monkeypatch.setattr(session, "_current_page_is_poe", lambda: False)
    monkeypatch.setattr(session.browser_view, "load", loads.append)
    monkeypatch.setattr(session, "_execute_pending_action", lambda: actions.append(True))

    session.request_hideout(
        "listing", "Standard", {"query": {}}, "https://example.invalid"
    )

    assert actions == []
    assert loads[-1].toString() == "https://www.pathofexile.com/trade2"
    assert session._execute_after_load
    session.close()
    session.deleteLater()
    qtbot.wait(50)
