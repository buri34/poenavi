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


def test_authenticated_errors_are_actionable():
    with pytest.raises(TradeApiError, match="利用制限"):
        authenticated_search.require_successful_trade_result({
            "status": "rate_limited",
        })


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
