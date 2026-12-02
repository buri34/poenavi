import json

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


def test_hideout_action_script_fetches_token_then_posts_once():
    script = build_hideout_action_script("listing/id", "query id")

    assert "/api/trade2/fetch/" in script
    assert "/api/trade2/whisper" in script
    assert "X-Requested-With" in script
    assert script.count("method: 'POST'") == 1
    assert json.dumps("listing/id") in script
    assert json.dumps("query id") in script
    assert "window.__poenaviHideoutResult = result" in script


def test_hideout_action_messages_cover_login_expiry_game_and_rate_limit():
    assert hideout_action_message({"status": "success"}) == (
        True, "隠れ家への移動をリクエストしました"
    )
    assert hideout_action_message({"status": "login_required"}) == (
        False, "公式サイトへログインしてください"
    )
    assert "期限" in hideout_action_message({"status": "token_missing"})[1]
    assert "ゲーム" in hideout_action_message({
        "status": "rejected",
        "message": "Your account must be in-game to use this feature",
    })[1]
    assert "しばらく" in hideout_action_message({"status": "rate_limited"})[1]


def test_browser_action_result_decodes_qt_json_string():
    assert parse_browser_action_result('{"status":"success"}') == {
        "status": "success"
    }
    assert parse_browser_action_result("") is None
    assert parse_browser_action_result("null") is None
