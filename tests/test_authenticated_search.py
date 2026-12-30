import json
from types import SimpleNamespace

import pytest

from src.poetore.poe2 import authenticated_search
from src.poetore.trade import TradeApiError, TradeSearchCancelled


class _Process:
    def __init__(self):
        self.terminated = False

    def poll(self):
        return None

    def terminate(self):
        self.terminated = True


@pytest.fixture(autouse=True)
def clear_authenticated_rate_limit():
    authenticated_search._clear_rate_limit_for_tests()
    yield
    authenticated_search._clear_rate_limit_for_tests()


def test_authenticated_search_setting_is_opt_in_only():
    assert not authenticated_search.authenticated_search_enabled({})
    assert not authenticated_search.authenticated_search_enabled({
        "poetore": {"authenticated_price_search": {"enabled": False}},
    })
    assert authenticated_search.authenticated_search_enabled({
        "poetore": {"authenticated_price_search": {"enabled": True}},
    })


def test_browser_request_returns_result_and_removes_ipc_files(tmp_path):
    request_path = tmp_path / "request.json"
    result_path = tmp_path / "result.json"
    request_path.write_text("{}", encoding="utf-8")
    result_path.write_text(json.dumps({"status": "success"}), encoding="utf-8")
    process = _Process()

    result = authenticated_search.run_browser_request(
        "search",
        launcher=lambda *_args, **_kwargs: SimpleNamespace(
            process=process,
            request_path=request_path,
            result_path=result_path,
        ),
    )

    assert result == {"status": "success"}
    assert not request_path.exists()
    assert not result_path.exists()


def test_browser_request_cancellation_terminates_helper(tmp_path):
    request_path = tmp_path / "request.json"
    result_path = tmp_path / "result.json"
    request_path.write_text("{}", encoding="utf-8")
    process = _Process()

    with pytest.raises(TradeSearchCancelled):
        authenticated_search.run_browser_request(
            "search",
            cancelled=lambda: True,
            launcher=lambda *_args, **_kwargs: SimpleNamespace(
                process=process,
                request_path=request_path,
                result_path=result_path,
            ),
        )

    assert process.terminated


def test_authenticated_rate_limit_shows_retry_after_seconds(monkeypatch):
    monkeypatch.setattr(authenticated_search.time, "monotonic", lambda: 100.0)

    with pytest.raises(TradeApiError) as exc_info:
        authenticated_search.require_successful_trade_result({
            "status": "rate_limited",
            "retryAfter": "580",
        })

    assert str(exc_info.value) == (
        "認証済み価格検索が利用制限に達しました。"
        "580秒後に再実行してください。"
    )


def test_authenticated_rate_limit_without_retry_after_keeps_generic_message():
    with pytest.raises(TradeApiError) as exc_info:
        authenticated_search.require_successful_trade_result({
            "status": "rate_limited",
        })

    assert str(exc_info.value) == (
        "認証済み価格検索が利用制限に達しました。"
        "しばらく待ってから再実行してください。"
    )
    assert authenticated_search._remaining_rate_limit_seconds() == 0


def test_authenticated_rate_limit_blocks_trade_requests_until_deadline(monkeypatch):
    now = [100.0]
    calls = []
    monkeypatch.setattr(authenticated_search.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(
        authenticated_search,
        "run_resident_browser_request",
        lambda operation, **_values: calls.append(operation) or {"status": "success"},
    )
    with pytest.raises(TradeApiError):
        authenticated_search.require_successful_trade_result({
            "status": "rate_limited",
            "retryAfter": "3",
        })

    with pytest.raises(TradeApiError, match="3秒後"):
        authenticated_search.run_browser_request("search")
    now[0] = 101.2
    with pytest.raises(TradeApiError, match="2秒後"):
        authenticated_search.run_browser_request("fetch")
    assert calls == []

    now[0] = 103.0
    assert authenticated_search.run_browser_request("search") == {"status": "success"}
    assert calls == ["search"]


def test_authenticated_rate_limit_does_not_block_session_management(monkeypatch):
    now = [100.0]
    calls = []
    monkeypatch.setattr(authenticated_search.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(
        authenticated_search,
        "run_resident_browser_request",
        lambda operation, **_values: calls.append(operation) or {"status": "logged_in"},
    )
    with pytest.raises(TradeApiError):
        authenticated_search.require_successful_trade_result({
            "status": "rate_limited",
            "retryAfter": "60",
        })

    assert authenticated_search.run_browser_request("check") == {"status": "logged_in"}
    assert calls == ["check"]


def test_authenticated_native_failure_records_sanitized_diagnostics(monkeypatch):
    events = []
    monkeypatch.setattr(
        authenticated_search,
        "record_trade_api_event",
        lambda event, **details: events.append((event, details)),
    )

    with pytest.raises(TradeApiError, match="通信に失敗"):
        authenticated_search.require_successful_trade_result({
            "status": "network_error",
            "stage": "fetch",
            "errorType": "HttpRequestException",
            "containsCookieValues": False,
        })

    assert events == [("authenticated_browser_failure", {
        "status": "network_error",
        "stage": "fetch",
        "error_type": "HttpRequestException",
    })]


def test_resident_helper_startup_error_becomes_trade_error(monkeypatch):
    def fail(*_args, **_kwargs):
        raise RuntimeError("helper startup failed")

    monkeypatch.setattr(
        authenticated_search,
        "run_resident_browser_request",
        fail,
    )

    with pytest.raises(TradeApiError, match="helper startup failed"):
        authenticated_search.run_browser_request("check")


@pytest.mark.parametrize(("reason", "expected"), [
    ("query_too_complex", {"api_error_reason": "query_too_complex"}),
    ("user-private unexpected server text", {}),
])
def test_auth_search_error_records_only_allowlisted_api_diagnostics(monkeypatch, reason, expected):
    events = []
    monkeypatch.setattr(
        authenticated_search, "record_trade_api_event",
        lambda event, **fields: events.append((event, fields)),
    )
    with pytest.raises(TradeApiError, match="認証済み価格検索を実行できませんでした"):
        authenticated_search.require_successful_trade_result({
            "status": "search_error", "stage": "search",
            "httpStatus": 400, "apiErrorCode": 2, "apiErrorReason": reason,
            "message": "private response", "cookie": "private cookie",
        })
    assert events == [("authenticated_browser_failure", {
        "status": "search_error", "stage": "search", "error_type": "unknown",
        "http_status": 400, "api_error_code": 2, **expected,
    })]


@pytest.mark.parametrize(("message", "expected"), [
    ("Invalid filter [redacted] value.", {"api_error_message": "Invalid filter [redacted] value."}),
    ("Invalid value: https://example.com/private", {}),
    ("Invalid filter\nprivate account", {}),
])
def test_auth_search_error_records_safe_helper_message(monkeypatch, message, expected):
    events = []
    monkeypatch.setattr(
        authenticated_search, "record_trade_api_event",
        lambda _event, **fields: events.append(fields),
    )
    with pytest.raises(TradeApiError):
        authenticated_search.require_successful_trade_result({
            "status": "search_error", "stage": "search", "apiErrorMessage": message,
        })
    assert events == [{
        "status": "search_error", "stage": "search", "error_type": "unknown", **expected,
    }]
