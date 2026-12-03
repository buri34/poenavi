import pytest

from src.poetore import trade as shared_trade
from src.poetore.poe2 import trade as poe2_trade


def test_market_search_page_posts_then_fetches_first_ten(monkeypatch):
    calls = []

    def fake_request(url, payload=None, **options):
        calls.append((url, payload, options))
        if payload is not None:
            return ({
                "id": "query-id",
                "total": 12,
                "result": [f"item-{index}" for index in range(12)],
            }, {"X-Rate-Limit-Ip-State": "ok"}, False)
        return ({"result": [{"id": "item-0"}]}, {}, True)

    monkeypatch.setattr(poe2_trade, "_cached_request_json", fake_request)
    payload = {"query": {"status": {"option": "securable"}}}

    page = poe2_trade.search_market_page("Runes of Aldur", payload)

    assert page["query_id"] == "query-id"
    assert page["total"] == 12
    assert page["rows"] == ({"id": "item-0"},)
    assert page["fetched_count"] == 1
    assert page["offset"] == 0
    assert page["cached"]
    assert page["rate_limit"] == "ok"
    assert calls[0][1] == payload
    assert calls[0][2]["prevent_queue"] is True
    assert calls[0][0].endswith("/search/poe2/Runes%20of%20Aldur")
    assert calls[1][0].endswith(
        "/fetch/item-0,item-1,item-2,item-3,item-4,item-5,item-6,item-7,item-8,item-9?query=query-id&realm=poe2"
    )
    assert calls[1][0].startswith(
        "https://jp.pathofexile.com/api/trade2/fetch/"
    )


def test_fetch_market_result_page_fetches_requested_ten(monkeypatch):
    calls = []

    def fake_request(url, **options):
        calls.append((url, options))
        return ({"result": [{"id": "item-10"}]}, {}, False)

    monkeypatch.setattr(poe2_trade, "_cached_request_json", fake_request)
    result_ids = tuple(f"item-{index}" for index in range(25))

    page = poe2_trade.fetch_market_result_page(
        "query-id", result_ids, offset=10,
    )

    assert page == {
        "query_id": "query-id",
        "result_ids": result_ids,
        "rows": ({"id": "item-10"},),
        "fetched_count": 1,
        "offset": 10,
        "limit": 10,
        "cached": False,
    }
    assert calls[0][0].endswith(
        "/fetch/item-10,item-11,item-12,item-13,item-14,item-15,item-16,item-17,item-18,item-19?query=query-id&realm=poe2"
    )
    assert calls[0][0].startswith(
        "https://jp.pathofexile.com/api/trade2/fetch/"
    )


def test_fetch_market_result_page_checks_cancellation_after_fetch(monkeypatch):
    cancelled = False

    def fake_request(_url, **_options):
        nonlocal cancelled
        cancelled = True
        return ({"result": []}, {}, False)

    monkeypatch.setattr(poe2_trade, "_cached_request_json", fake_request)

    with pytest.raises(shared_trade.TradeSearchCancelled):
        poe2_trade.fetch_market_result_page(
            "query-id", ("item-0",), cancelled=lambda: cancelled,
        )


def test_market_search_page_stops_after_post_when_cancelled(monkeypatch):
    cancelled = False
    calls = []

    def fake_request(url, payload=None, **options):
        nonlocal cancelled
        calls.append(url)
        cancelled = True
        return ({"id": "old-query", "total": 1, "result": ["old-id"]}, {}, False)

    monkeypatch.setattr(poe2_trade, "_cached_request_json", fake_request)

    with pytest.raises(shared_trade.TradeSearchCancelled):
        poe2_trade.search_market_page(
            "Standard", {"query": {}}, cancelled=lambda: cancelled,
        )

    assert len(calls) == 1
