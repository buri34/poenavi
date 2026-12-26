import errno
import io
import json
import ssl
import sys
import threading
import time
from urllib.error import HTTPError, URLError

import pytest

from src.poetore import exchange_tls
from src.poetore import official_exchange
from src.poetore.official_exchange import (
    CHAOS,
    DIVINE,
    EXALTED,
    HOUR_SECONDS,
    PROFILES,
    WINDOW_HOURS,
    HourlySample,
    OfficialExchangeShadowService,
    classify_sync_failure,
    evaluate_route,
    latest_completed_hour,
    poe_ninja_reference_base,
    resolve_divine_rate,
    resolve_reference_prices,
)
from src.poetore.poe_ninja import PoeNinjaPrice
from src.utils.poe_version_data import POE1, POE2

ITEM = "Metadata/Items/Test/TestItem"
DIVINE_ONLY = "Metadata/Items/Test/DivineOnly"


def market(league, left, right, left_units, right_units):
    return {
        "league": league,
        "market_pair": [left, right],
        "volume_traded": {left: left_units, right: right_units},
    }


def metadata_root(tmp_path, *, swapped=False, missing_item=False):
    root = tmp_path / "metadata"
    root.mkdir()
    common = {
        CHAOS: "Divine Orb" if swapped else "Chaos Orb",
        DIVINE: "Chaos Orb" if swapped else "Divine Orb",
        EXALTED: "Exalted Orb",
        DIVINE_ONLY: "Divine Only",
    }
    if not missing_item:
        common[ITEM] = "Test Item"
    for realm in ("poe1", "poe2"):
        (root / f"{realm}_item_names.json").write_text(
            json.dumps(common), encoding="utf-8",
        )
    return root


def payload(league, profile, hour):
    direct_price = 7 if profile.realm == "poe1" else 70
    return {
        "markets": [
            market(league, ITEM, profile.base_currency, 2, direct_price * 2),
            market(league, DIVINE_ONLY, DIVINE, 2, 1),
            market(league, DIVINE, profile.base_currency, 1, 200),
            # A different league must never enter the selected league's cache.
            market("Other League", ITEM, profile.base_currency, 1, 999999),
        ],
        "next_change_id": f"change-{hour}",
    }


def make_service(tmp_path, league="Test League", **kwargs):
    calls = []
    metadata = kwargs.pop("metadata", None)
    if metadata is None:
        metadata = metadata_root(tmp_path)

    def fetcher(profile, hour):
        calls.append((profile.realm, hour))
        return payload(league, profile, hour)

    service = OfficialExchangeShadowService(
        cache_root=tmp_path / "cache",
        metadata_root=metadata,
        fetcher=kwargs.pop("fetcher", fetcher),
        clock=kwargs.pop("clock", lambda: 100 * HOUR_SECONDS + 1),
        **kwargs,
    )
    return service, calls


def test_latest_completed_hour_never_uses_the_open_hour():
    assert latest_completed_hour(7201) == 3600


@pytest.mark.parametrize(("error", "expected"), (
    (HTTPError("https://example.invalid", 404, "missing", None, None),
     "clock_or_unpublished"),
    (HTTPError("https://example.invalid", 429, "busy", None, None),
     "rate_limited"),
    (HTTPError("https://example.invalid", 403, "denied", None, None),
     "access_denied"),
    (HTTPError("https://example.invalid", 503, "down", None, None),
     "service_unavailable"),
    (URLError(ssl.SSLError("TLS handshake failed")), "tls_handshake"),
    (URLError(TimeoutError("slow")), "timeout"),
    (URLError("name resolution failed"), "network"),
    (PermissionError(errno.EACCES, "denied"), "storage_permission"),
    (OSError(errno.ENOSPC, "full"), "storage_full"),
    (OSError(errno.EIO, "disk error"), "storage_io"),
    (json.JSONDecodeError("bad", "{", 0), "invalid_response"),
    (RuntimeError("cache gap"), "data_inconsistent"),
    (LookupError("unexpected"), "unexpected"),
))
def test_sync_failure_classification_is_stable_and_safe(error, expected):
    assert classify_sync_failure(error) == expected


def _certificate_error(verify_code: int | None, message: str):
    error = ssl.SSLCertVerificationError(1, message)
    error.verify_code = verify_code
    error.verify_message = message
    return URLError(error)


def test_official_exchange_retries_expired_certificate_with_certifi(monkeypatch):
    fallback_context = object()
    calls = []

    def fake_urlopen(_request, **kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            raise _certificate_error(10, "certificate has expired")
        return io.BytesIO(b'{"markets": []}')

    monkeypatch.setattr(official_exchange, "urlopen", fake_urlopen)
    monkeypatch.setattr(exchange_tls.certifi, "where", lambda: "/ca/certifi.pem")
    monkeypatch.setattr(
        exchange_tls.ssl,
        "create_default_context",
        lambda *, cafile: fallback_context if cafile == "/ca/certifi.pem" else None,
    )

    result = official_exchange._default_fetcher(PROFILES[POE2], HOUR_SECONDS)

    assert result == {"markets": []}
    assert calls == [
        {"timeout": 45},
        {"timeout": 45, "context": fallback_context},
    ]


def test_official_exchange_sends_versioned_user_agent_header(monkeypatch):
    captured_requests = []

    def fake_urlopen(request, **_kwargs):
        captured_requests.append(request)
        return io.BytesIO(b'{"markets": []}')

    monkeypatch.setattr(official_exchange, "urlopen", fake_urlopen)
    monkeypatch.setattr(official_exchange, "APP_VERSION", "9.9.9-test")

    result = official_exchange._default_fetcher(PROFILES[POE2], HOUR_SECONDS)

    assert result == {"markets": []}
    assert len(captured_requests) == 1
    assert (
        captured_requests[0].get_header("User-agent")
        == "PoENavi/9.9.9-test (contact: https://github.com/buri34/poenavi)"
    )


def _http_429(retry_after: str | None) -> HTTPError:
    headers = {"Retry-After": retry_after} if retry_after is not None else {}
    return HTTPError(
        "https://web.poecdn.com/api/currency-exchange/poe2/3600",
        429,
        "Too Many Requests",
        headers,
        None,
    )


def test_official_exchange_retries_429_with_delta_seconds(monkeypatch):
    sleeps = []
    calls = []

    def fake_urlopen(_request, **_kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise _http_429("3")
        return io.BytesIO(b'{"markets": []}')

    monkeypatch.setattr(official_exchange, "urlopen", fake_urlopen)
    monkeypatch.setattr(official_exchange.time, "sleep", sleeps.append)

    result = official_exchange._default_fetcher(PROFILES[POE2], HOUR_SECONDS)

    assert result == {"markets": []}
    assert len(calls) == 2
    assert sleeps == [3.0]


def test_official_exchange_retries_429_with_http_date(monkeypatch):
    from datetime import datetime, timezone

    sleeps = []
    calls = []
    now = datetime(2026, 12, 22, 0, 0, 0, tzinfo=timezone.utc).timestamp()

    def fake_urlopen(_request, **_kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise _http_429("Tue, 22 Dec 2026 00:00:05 GMT")
        return io.BytesIO(b'{"markets": []}')

    monkeypatch.setattr(official_exchange, "urlopen", fake_urlopen)
    monkeypatch.setattr(official_exchange.time, "time", lambda: now)
    monkeypatch.setattr(official_exchange.time, "sleep", sleeps.append)

    result = official_exchange._default_fetcher(PROFILES[POE2], HOUR_SECONDS)

    assert result == {"markets": []}
    assert len(calls) == 2
    assert sleeps == [5.0]


@pytest.mark.parametrize("retry_after", [None, "", "-1", "not-a-date"])
def test_official_exchange_429_invalid_or_missing_retry_after_reraises_without_retry(
    monkeypatch,
    retry_after,
):
    sleeps = []
    calls = []

    def fake_urlopen(_request, **_kwargs):
        calls.append(1)
        raise _http_429(retry_after)

    monkeypatch.setattr(official_exchange, "urlopen", fake_urlopen)
    monkeypatch.setattr(official_exchange.time, "sleep", sleeps.append)

    with pytest.raises(HTTPError) as exc_info:
        official_exchange._default_fetcher(PROFILES[POE2], HOUR_SECONDS)

    assert exc_info.value.code == 429
    assert len(calls) == 1
    assert sleeps == []


def test_official_exchange_429_second_429_reraises(monkeypatch):
    sleeps = []
    calls = []

    def fake_urlopen(_request, **_kwargs):
        calls.append(1)
        raise _http_429("2")

    monkeypatch.setattr(official_exchange, "urlopen", fake_urlopen)
    monkeypatch.setattr(official_exchange.time, "sleep", sleeps.append)

    with pytest.raises(HTTPError) as exc_info:
        official_exchange._default_fetcher(PROFILES[POE2], HOUR_SECONDS)

    assert exc_info.value.code == 429
    assert len(calls) == 2
    assert sleeps == [2.0]


def test_official_exchange_retries_untrusted_issuer_with_certifi(monkeypatch):
    calls = []

    def fake_urlopen(_request, **kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            raise _certificate_error(20, "unable to get local issuer certificate")
        return io.BytesIO(b'{}')

    monkeypatch.setattr(official_exchange, "urlopen", fake_urlopen)
    monkeypatch.setattr(exchange_tls.certifi, "where", lambda: "/ca/certifi.pem")
    monkeypatch.setattr(
        exchange_tls.ssl,
        "create_default_context",
        lambda *, cafile: f"context:{cafile}",
    )

    assert official_exchange._default_fetcher(PROFILES[POE1], HOUR_SECONDS) == {}
    assert calls[-1]["context"] == "context:/ca/certifi.pem"


@pytest.mark.parametrize(("verify_code", "message"), (
    (9, "certificate is not yet valid"),
    (18, "self-signed certificate"),
    (62, "hostname mismatch"),
    (23, "certificate revoked"),
))
def test_official_exchange_does_not_fallback_for_other_tls_failures(
    monkeypatch,
    verify_code,
    message,
):
    error = _certificate_error(verify_code, message)
    calls = []

    def fake_urlopen(_request, **kwargs):
        calls.append(kwargs)
        raise error

    monkeypatch.setattr(official_exchange, "urlopen", fake_urlopen)
    monkeypatch.setattr(
        exchange_tls.ssl,
        "create_default_context",
        lambda **_kwargs: pytest.fail("certifi fallback must not run"),
    )

    with pytest.raises(URLError) as raised:
        official_exchange._default_fetcher(PROFILES[POE2], HOUR_SECONDS)

    assert raised.value is error
    assert calls == [{"timeout": 45}]


@pytest.mark.parametrize(("error", "expected"), (
    (_certificate_error(9, "certificate is not yet valid"),
     "tls_certificate_not_yet_valid"),
    (_certificate_error(10, "certificate has expired"),
     "tls_certificate_expired"),
    (_certificate_error(20, "unable to get local issuer certificate"),
     "tls_untrusted_issuer"),
    (_certificate_error(18, "self-signed certificate"), "tls_self_signed"),
    (_certificate_error(62, "hostname mismatch"), "tls_hostname_mismatch"),
    (_certificate_error(23, "certificate revoked"), "tls_certificate_revoked"),
    (_certificate_error(None, "certificate verify failed"), "tls_certificate"),
))
def test_tls_failure_classification_preserves_actionable_reason(error, expected):
    assert classify_sync_failure(error) == expected


def test_default_metadata_root_uses_pyinstaller_bundle(tmp_path, monkeypatch):
    executable = tmp_path / "PoENavi" / "PoENavi.exe"
    bundle_root = executable.parent / "_internal"
    expected = bundle_root / "data" / "poetore" / "currency_exchange"
    expected.mkdir(parents=True)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(executable))
    monkeypatch.setattr(sys, "_MEIPASS", str(bundle_root), raising=False)

    service = OfficialExchangeShadowService(cache_root=tmp_path / "cache")

    assert service.metadata_root == expected


def test_exchange_catalog_names_override_lagging_repoe_names(tmp_path):
    metadata = metadata_root(tmp_path)
    path = metadata / "poe1_item_names.json"
    names = json.loads(path.read_text(encoding="utf-8"))
    item_id = "Metadata/Items/Currency/CurrencyWishSupportGemBlue"
    names[item_id] = "Coin of Knowledge"
    path.write_text(json.dumps(names), encoding="utf-8")
    service = OfficialExchangeShadowService(
        cache_root=tmp_path / "cache",
        metadata_root=metadata,
    )

    loaded = service._load_names(PROFILES[POE1])

    assert loaded[item_id] == "Soul Core of Intellect"


def test_exchange_catalog_supplies_new_exalted_orb_market_names(tmp_path):
    service = OfficialExchangeShadowService(
        cache_root=tmp_path / "cache",
        metadata_root=metadata_root(tmp_path),
    )

    loaded = service._load_names(PROFILES[POE1])

    assert loaded["Metadata/Items/Currency/CurrencyStackedExalt"] == (
        "Primordial Exalted Orb"
    )
    assert loaded["Metadata/Items/Currency/CurrencyAddModToRareOriginator"] == (
        "Originator's Exalted Orb"
    )


def test_single_real_trade_uses_reference_only_as_anomaly_detection():
    confirmed = evaluate_route([HourlySample(1, 80, 1)], 75)
    conflict = evaluate_route([HourlySample(1, 80, 1)], 2)
    assert confirmed.valid
    assert confirmed.reason == "single_observation_reference_confirmed"
    assert not conflict.valid
    assert conflict.reason == "single_observation_reference_conflict"


def test_repeated_new_price_overrides_stale_reference():
    result = evaluate_route(
        [
            HourlySample(HOUR_SECONDS, 78, 1),
            HourlySample(2 * HOUR_SECONDS, 82, 1),
        ],
        2,
    )
    assert result.valid
    assert result.price == 82
    assert result.reason == "latest_observation_previous_confirmed"


def test_latest_non_extreme_trade_is_used_instead_of_the_24_hour_median():
    result = evaluate_route([
        HourlySample(1, 7, 100),
        HourlySample(2, 7.2, 100),
        HourlySample(3, 7.4, 100),
        HourlySample(4, 12.71, 146),
    ])
    assert result.valid
    assert result.price == 12.71
    assert result.reason == "latest_observation"
    assert result.baseline_price == 7.2
    assert result.extreme_factor < 3


def test_unconfirmed_single_extreme_hour_is_rejected():
    result = evaluate_route([
        HourlySample(1, 7, 1),
        HourlySample(2, 7, 1),
        HourlySample(3, 7, 1),
        HourlySample(4, 388.5, 1),
    ])
    assert not result.valid
    assert result.price == 388.5
    assert result.reason == "latest_extreme_unconfirmed"
    assert result.extreme_factor == 55.5


def test_extreme_latest_trade_is_accepted_when_previous_hour_confirms_it():
    result = evaluate_route([
        HourlySample(HOUR_SECONDS, 7, 1),
        HourlySample(2 * HOUR_SECONDS, 7, 1),
        HourlySample(3 * HOUR_SECONDS, 80, 1),
        HourlySample(4 * HOUR_SECONDS, 100, 1),
    ])
    assert result.valid
    assert result.price == 100
    assert result.reason == "latest_extreme_confirmed"
    assert result.confirmations == ("previous_hour",)


def test_extreme_latest_trade_is_accepted_when_order_book_confirms_it():
    result = evaluate_route([
        HourlySample(1, 7, 1),
        HourlySample(2, 7, 1),
        HourlySample(3, 7, 1),
        HourlySample(4, 100, 1, order_book_supported=True),
    ])
    assert result.valid
    assert result.price == 100
    assert result.confirmations == ("order_book",)


def test_extreme_latest_trade_is_accepted_when_poe_ninja_confirms_it():
    result = evaluate_route([
        HourlySample(1, 7, 1),
        HourlySample(2, 7, 1),
        HourlySample(3, 7, 1),
        HourlySample(4, 100, 1),
    ], reference_price=80)
    assert result.valid
    assert result.price == 100
    assert result.confirmations == ("poe_ninja",)


def test_exactly_threefold_latest_trade_does_not_require_confirmation():
    result = evaluate_route([
        HourlySample(1, 7, 1),
        HourlySample(2, 7, 1),
        HourlySample(3, 7, 1),
        HourlySample(4, 21, 1),
    ])
    assert result.valid
    assert result.price == 21
    assert result.reason == "latest_observation"


def test_unconfirmed_extreme_direct_trade_falls_back_to_poe_ninja_not_divine(tmp_path):
    league = "Extreme Direct"

    def fetcher(profile, hour):
        direct_price = 100 if hour == 99 * HOUR_SECONDS else 7
        return {"markets": [
            market(league, ITEM, profile.base_currency, 1, direct_price),
            market(league, ITEM, DIVINE, 2, 1),
            market(league, DIVINE, profile.base_currency, 1, 200),
        ]}

    service = OfficialExchangeShadowService(
        cache_root=tmp_path / "cache",
        metadata_root=metadata_root(tmp_path),
        fetcher=fetcher,
        clock=lambda: 100 * HOUR_SECONDS + 1,
    )
    service.sync(POE1, league)
    price = service.lookup(
        POE1,
        league,
        ("Test Item",),
        reference_base_price=7,
        reference_divine_rate=200,
    )
    assert price is not None
    assert price.status == "poe_ninja_fallback"
    assert price.selected_route == "poe_ninja"
    assert price.selected_price == 7


def test_tight_order_book_from_api_confirms_latest_extreme_trade(tmp_path):
    league = "Book Confirmed"

    def fetcher(profile, hour):
        direct_price = 100 if hour == 99 * HOUR_SECONDS else 7
        direct = market(league, ITEM, profile.base_currency, 1, direct_price)
        if direct_price == 100:
            direct.update({
                "lowest_ratio": {ITEM: 1, profile.base_currency: 120},
                "highest_ratio": {ITEM: 1, profile.base_currency: 80},
                "lowest_stock": {ITEM: 10, profile.base_currency: 1000},
                "highest_stock": {ITEM: 20, profile.base_currency: 2000},
            })
        return {"markets": [
            direct,
            market(league, DIVINE, profile.base_currency, 1, 200),
        ]}

    service = OfficialExchangeShadowService(
        cache_root=tmp_path / "cache",
        metadata_root=metadata_root(tmp_path),
        fetcher=fetcher,
        clock=lambda: 100 * HOUR_SECONDS + 1,
    )
    service.sync(POE1, league)
    price = service.lookup(
        POE1,
        league,
        ("Test Item",),
        reference_base_price=7,
        reference_divine_rate=200,
    )
    assert price is not None
    assert price.status == "accepted_direct"
    assert price.selected_price == 100
    assert price.direct_base.confirmations == ("order_book",)


@pytest.mark.parametrize(
    "book_fields",
    (
        {
            "lowest_ratio": {ITEM: 1, CHAOS: 400},
            "highest_ratio": {ITEM: 1, CHAOS: 80},
            "lowest_stock": {ITEM: 10, CHAOS: 1000},
            "highest_stock": {ITEM: 20, CHAOS: 2000},
        },
        {
            "lowest_ratio": {ITEM: 1, CHAOS: 17},
            "highest_ratio": {ITEM: 1, CHAOS: 10},
            "lowest_stock": {ITEM: 10, CHAOS: 1000},
            "highest_stock": {ITEM: 20, CHAOS: 2000},
        },
        {
            "lowest_ratio": {ITEM: 1, CHAOS: 120},
            "highest_ratio": {ITEM: 1, CHAOS: 80},
            "lowest_stock": {ITEM: 0, CHAOS: 1000},
            "highest_stock": {ITEM: 20, CHAOS: 2000},
        },
    ),
)
def test_wide_distant_or_empty_order_book_does_not_confirm_extreme_trade(
    tmp_path, book_fields,
):
    league = "Book Rejected"

    def fetcher(profile, hour):
        direct_price = 100 if hour == 99 * HOUR_SECONDS else 7
        direct = market(league, ITEM, profile.base_currency, 1, direct_price)
        if direct_price == 100:
            direct.update(book_fields)
        return {"markets": [
            direct,
            market(league, DIVINE, profile.base_currency, 1, 200),
        ]}

    service = OfficialExchangeShadowService(
        cache_root=tmp_path / "cache",
        metadata_root=metadata_root(tmp_path),
        fetcher=fetcher,
        clock=lambda: 100 * HOUR_SECONDS + 1,
    )
    service.sync(POE1, league)
    price = service.lookup(
        POE1,
        league,
        ("Test Item",),
        reference_base_price=7,
        reference_divine_rate=200,
    )
    assert price is not None
    assert price.status == "poe_ninja_fallback"
    assert "order_book" not in price.direct_base.confirmations


@pytest.mark.parametrize(
    ("poe_version", "expected_price", "expected_currency"),
    ((POE1, 7, CHAOS), (POE2, 70, EXALTED)),
)
def test_sync_builds_one_shared_engine_with_mode_specific_base_currency(
    tmp_path, poe_version, expected_price, expected_currency,
):
    service, calls = make_service(tmp_path)
    summary = service.sync(poe_version, "Test League")
    price = service.lookup(
        poe_version,
        "Test League",
        ("Test Item",),
        reference_base_price=expected_price,
        reference_divine_rate=200,
    )
    assert summary["fetched"] == WINDOW_HOURS
    assert len(calls) == WINDOW_HOURS
    assert service.cache_file_count(poe_version, "Test League") == WINDOW_HOURS
    assert price is not None
    assert price.selected_route == "direct_base"
    assert price.selected_price == expected_price
    assert price.selected_currency == expected_currency


def test_divine_only_real_trades_are_retained_as_divine_candidates(tmp_path):
    service, _calls = make_service(tmp_path)
    service.sync(POE2, "Test League")
    price = service.lookup(
        POE2,
        "Test League",
        ("Divine Only",),
        reference_divine_rate=200,
    )
    assert price is not None
    assert price.status == "accepted_divine"
    assert price.selected_price == 0.5
    assert price.display_currency == DIVINE
    assert price.base_equivalent == 100


@pytest.mark.parametrize(("poe_version", "name"), ((POE1, "Chaos Orb"), (POE2, "Exalted Orb")))
def test_each_games_base_currency_is_available_at_one_base_unit(tmp_path, poe_version, name):
    service, _calls = make_service(tmp_path)
    service.sync(poe_version, "Test League")
    price = service.lookup(poe_version, "Test League", (name,), reference_base_price=1)
    assert price is not None
    assert price.status == "accepted_direct"
    assert price.selected_price == 1


@pytest.mark.parametrize("poe_version", (POE1, POE2))
def test_divine_orb_uses_the_observed_game_specific_base_rate(tmp_path, poe_version):
    service, _calls = make_service(tmp_path)
    service.sync(poe_version, "Test League")
    price = service.lookup(
        poe_version,
        "Test League",
        ("Divine Orb",),
        reference_base_price=200,
        reference_divine_rate=200,
    )
    assert price is not None
    assert price.selected_route == "direct_base"
    assert price.selected_price == 200
    assert price.display_amount == 1
    assert price.display_currency == DIVINE


def test_base_price_at_one_divine_or_more_uses_divine_only_for_display(tmp_path):
    league = "High Value"

    def fetcher(profile, hour):
        return {"markets": [
            market(league, ITEM, profile.base_currency, 1, 1000),
            market(league, DIVINE, profile.base_currency, 1, 200),
        ]}

    service = OfficialExchangeShadowService(
        cache_root=tmp_path / "cache",
        metadata_root=metadata_root(tmp_path),
        fetcher=fetcher,
        clock=lambda: 100 * HOUR_SECONDS + 1,
    )
    service.sync(POE2, league)
    price = service.lookup(POE2, league, ("Test Item",), reference_divine_rate=200)
    assert price is not None
    assert price.selected_route == "direct_base"
    assert price.selected_price == 1000
    assert price.display_amount == 5
    assert price.display_currency == DIVINE
    assert price.base_equivalent == 1000


def test_next_hour_fetches_only_delta_and_keeps_cache_bounded(tmp_path):
    now = [100 * HOUR_SECONDS + 1]
    service, calls = make_service(tmp_path, clock=lambda: now[0])
    service.sync(POE1, "Test League")
    calls.clear()
    now[0] += HOUR_SECONDS
    summary = service.sync(POE1, "Test League")
    assert summary["fetched"] == 1
    assert summary["pruned"] == 1
    assert len(calls) == 1
    assert service.cache_file_count(POE1, "Test League") == WINDOW_HOURS


def test_new_league_builds_from_first_contiguous_market_hour(tmp_path):
    now = [100 * HOUR_SECONDS + 1]
    start_hour = 99 * HOUR_SECONDS
    calls = []

    def fetcher(profile, hour):
        calls.append(hour)
        if hour < start_hour:
            return {"markets": [
                market("Old League", ITEM, profile.base_currency, 1, 999),
            ]}
        return payload("New League", profile, hour)

    service = OfficialExchangeShadowService(
        cache_root=tmp_path / "cache",
        metadata_root=metadata_root(tmp_path),
        fetcher=fetcher,
        clock=lambda: now[0],
    )

    first = service.sync(POE1, "New League")
    assert first["active_window_hours"] == 1
    assert service.sync_state(POE1, "New League").available
    assert ITEM in service.exchange_item_ids(POE1, "New League")

    calls.clear()
    now[0] += HOUR_SECONDS
    second = service.sync(POE1, "New League")
    assert second["active_window_hours"] == 2
    assert second["fetched"] == 1
    assert calls == [100 * HOUR_SECONDS]


def test_new_league_without_market_data_retries_latest_hour(tmp_path):
    calls = []

    def fetcher(_profile, hour):
        calls.append(hour)
        return {"markets": []}

    service = OfficialExchangeShadowService(
        cache_root=tmp_path / "cache",
        metadata_root=metadata_root(tmp_path),
        fetcher=fetcher,
        clock=lambda: 100 * HOUR_SECONDS + 1,
    )

    summary = service.sync(POE1, "New League")
    assert summary["event"] == "sync_pending"
    assert summary["active_window_hours"] == 0
    assert not service.sync_state(POE1, "New League").available
    assert service.exchange_item_ids(POE1, "New League") == frozenset()

    calls.clear()
    retried = service.sync(POE1, "New League")
    assert retried["event"] == "sync_pending"
    assert calls == [99 * HOUR_SECONDS]


def test_pending_queue_reports_no_market_data_without_table_callback(tmp_path):
    service = OfficialExchangeShadowService(
        cache_root=tmp_path / "cache",
        metadata_root=metadata_root(tmp_path),
        fetcher=lambda _profile, _hour: {"markets": []},
        clock=lambda: 100 * HOUR_SECONDS + 1,
    )
    checked = []
    completed = []
    notified = threading.Event()

    def on_checked(result):
        checked.append(result)
        notified.set()

    assert service.queue_sync(
        POE1, "New League", on_complete=completed.append, on_checked=on_checked,
    )
    assert notified.wait(timeout=2)
    assert checked[0].status == "no_market_data"
    assert completed == []


def test_unpublished_trailing_hour_uses_latest_contiguous_table(tmp_path):
    def fetcher(profile, hour):
        if hour == 99 * HOUR_SECONDS:
            return payload("New League", profile, hour)
        return {"markets": []}

    service = OfficialExchangeShadowService(
        cache_root=tmp_path / "cache",
        metadata_root=metadata_root(tmp_path),
        fetcher=fetcher,
        clock=lambda: 101 * HOUR_SECONDS + 1,
    )

    summary = service.sync(POE1, "New League")
    assert summary["end_hour"] == 99 * HOUR_SECONDS
    assert summary["active_window_hours"] == 1
    state = service.sync_state(POE1, "New League")
    assert state.available
    assert state.lag_hours == 1
    assert ITEM in service.exchange_item_ids(POE1, "New League")


def test_market_gap_keeps_previous_table_and_retries_missing_hour(tmp_path):
    now = [100 * HOUR_SECONDS + 1]
    missing_hours = set()
    calls = []

    def fetcher(profile, hour):
        calls.append(hour)
        if hour in missing_hours:
            return {"markets": []}
        return payload("Test League", profile, hour)

    service = OfficialExchangeShadowService(
        cache_root=tmp_path / "cache",
        metadata_root=metadata_root(tmp_path),
        fetcher=fetcher,
        clock=lambda: now[0],
    )
    service.sync(POE1, "Test League")
    previous = service.direct_pair(POE1, "Test League", ITEM, CHAOS)

    now[0] += 2 * HOUR_SECONDS
    missing_hours.add(100 * HOUR_SECONDS)
    with pytest.raises(RuntimeError, match="market data has gaps"):
        service.sync(POE1, "Test League")
    preserved = service.direct_pair(POE1, "Test League", ITEM, CHAOS)
    assert preserved.end_hour == previous.end_hour

    missing_hours.clear()
    calls.clear()
    recovered = service.sync(POE1, "Test League")
    assert recovered["end_hour"] == 101 * HOUR_SECONDS
    assert calls == [100 * HOUR_SECONDS]


def test_restart_rebuilds_memory_table_from_disk_without_refetching_24_hours(tmp_path):
    service, calls = make_service(tmp_path)
    service.sync(POE1, "Test League")
    assert len(calls) == WINDOW_HOURS

    restarted = OfficialExchangeShadowService(
        cache_root=service.cache_root,
        metadata_root=service.metadata_root,
        fetcher=lambda _profile, _hour: (_ for _ in ()).throw(
            AssertionError("valid disk cache must not be refetched")
        ),
        clock=lambda: 100 * HOUR_SECONDS + 1,
    )
    assert restarted.lookup(POE1, "Test League", ("Test Item",)) is None

    summary = restarted.sync(POE1, "Test League")
    price = restarted.lookup(POE1, "Test League", ("Test Item",))

    assert summary["fetched"] == 0
    assert restarted.cache_file_count(POE1, "Test League") == WINDOW_HOURS
    assert price is not None
    assert price.selected_price == 7


def test_one_week_gap_rebuilds_only_current_window_and_discards_stale_hours(tmp_path):
    now = [100 * HOUR_SECONDS + 1]
    service, calls = make_service(tmp_path, clock=lambda: now[0])
    service.sync(POE1, "Test League")
    calls.clear()
    now[0] += 7 * 24 * HOUR_SECONDS
    assert service.lookup(POE1, "Test League", ("Test Item",)) is None
    summary = service.sync(POE1, "Test League")
    assert summary["fetched"] == WINDOW_HOURS
    assert summary["pruned"] == WINDOW_HOURS
    assert len(calls) == WINDOW_HOURS
    assert service.cache_file_count(POE1, "Test League") == WINDOW_HOURS
    assert service.lookup(POE1, "Test League", ("Test Item",)) is not None


def test_corrupt_cache_hour_is_refetched_before_table_build(tmp_path):
    service, calls = make_service(tmp_path)
    service.sync(POE1, "Test League")
    calls.clear()
    corrupt = next((tmp_path / "cache" / "raw" / "poe1").glob("*/*.json.gz"))
    corrupt.write_bytes(b"broken")
    summary = service.sync(POE1, "Test League")
    assert summary["fetched"] == 1
    assert len(calls) == 1
    assert service.cache_file_count(POE1, "Test League") == WINDOW_HOURS


def test_failed_delta_fetch_keeps_previous_table_and_recovers_on_retry(tmp_path):
    now = [100 * HOUR_SECONDS + 1]
    fail = [False]

    def fetcher(profile, hour):
        if fail[0]:
            raise OSError("temporary network failure")
        return payload("Test League", profile, hour)

    service = OfficialExchangeShadowService(
        cache_root=tmp_path / "cache",
        metadata_root=metadata_root(tmp_path),
        fetcher=fetcher,
        clock=lambda: now[0],
    )
    service.sync(POE1, "Test League")
    now[0] += HOUR_SECONDS
    fail[0] = True
    with pytest.raises(OSError, match="temporary network failure"):
        service.sync(POE1, "Test League")
    assert service.lookup(POE1, "Test League", ("Test Item",)) is not None
    fail[0] = False
    summary = service.sync(POE1, "Test League")
    assert summary["fetched"] == 1
    assert summary["pruned"] == 1
    assert service.cache_file_count(POE1, "Test League") == WINDOW_HOURS


def test_stale_table_is_never_returned_as_current_price(tmp_path):
    service, _calls = make_service(tmp_path)
    service.sync(POE1, "Test League")
    stale_now = (100 + 4) * HOUR_SECONDS + 1
    assert service.lookup(POE1, "Test League", ("Test Item",), now=stale_now) is None


def test_unmapped_id_is_isolated_without_breaking_other_prices(tmp_path):
    service, _calls = make_service(tmp_path, metadata=metadata_root(tmp_path, missing_item=True))
    summary = service.sync(POE1, "Test League")
    assert summary["missing_ids"] == 1
    assert service.lookup(POE1, "Test League", ("Test Item",)) is None
    assert service.lookup(POE1, "Test League", ("Divine Only",)) is not None


def test_item_seen_only_in_unpriced_market_falls_back_without_key_error(tmp_path):
    league = "Unsupported Quote"
    other_quote = "Metadata/Items/Test/OtherQuote"
    metadata = metadata_root(tmp_path)
    for realm in ("poe1", "poe2"):
        path = metadata / f"{realm}_item_names.json"
        names = json.loads(path.read_text(encoding="utf-8"))
        names[other_quote] = "Other Quote"
        path.write_text(json.dumps(names), encoding="utf-8")

    def fetcher(profile, hour):
        return {"markets": [
            market(league, ITEM, other_quote, 1, 3),
            market(league, DIVINE, profile.base_currency, 1, 200),
        ]}

    service = OfficialExchangeShadowService(
        cache_root=tmp_path / "cache",
        metadata_root=metadata,
        fetcher=fetcher,
        clock=lambda: 100 * HOUR_SECONDS + 1,
    )
    service.sync(POE1, league)
    price = service.lookup(
        POE1,
        league,
        ("Test Item",),
        reference_base_price=7,
        reference_divine_rate=200,
    )
    assert price is not None
    assert price.status == "poe_ninja_fallback"
    assert price.direct_base.reason == "no_trades"
    assert price.direct_divine.reason == "no_trades"


def test_swapped_golden_currency_ids_stop_table_creation(tmp_path):
    service, _calls = make_service(tmp_path, metadata=metadata_root(tmp_path, swapped=True))
    with pytest.raises(ValueError, match="golden Currency Exchange ID mismatch"):
        service.sync(POE1, "Test League")


def test_normalized_name_collision_is_isolated(tmp_path):
    metadata = metadata_root(tmp_path)
    for realm in ("poe1", "poe2"):
        path = metadata / f"{realm}_item_names.json"
        names = json.loads(path.read_text(encoding="utf-8"))
        names[ITEM] = "Same  Name"
        names[DIVINE_ONLY] = "Ｓａｍｅ Name"
        path.write_text(json.dumps(names), encoding="utf-8")
    service, _calls = make_service(tmp_path, metadata=metadata)
    summary = service.sync(POE1, "Test League")
    assert summary["ambiguous_names"] == 1
    assert service.lookup(POE1, "Test League", ("Same Name",)) is None


def test_league_cache_and_tables_never_mix(tmp_path):
    prices = {"League A": 7, "League B": 70}

    def fetcher(profile, hour):
        return {"markets": [
            market(league, ITEM, profile.base_currency, 1, price)
            for league, price in prices.items()
        ] + [
            market(league, DIVINE, profile.base_currency, 1, 200)
            for league in prices
        ]}

    service = OfficialExchangeShadowService(
        cache_root=tmp_path / "cache",
        metadata_root=metadata_root(tmp_path),
        fetcher=fetcher,
        clock=lambda: 100 * HOUR_SECONDS + 1,
    )
    service.sync(POE1, "League A")
    service.sync(POE1, "League B")
    price_a = service.lookup(POE1, "League A", ("Test Item",))
    price_b = service.lookup(POE1, "League B", ("Test Item",))
    assert price_a is not None and price_a.selected_price == 7
    assert price_b is not None and price_b.selected_price == 70
    assert service.cache_file_count(POE1, "League A") == WINDOW_HOURS
    assert service.cache_file_count(POE1, "League B") == WINDOW_HOURS


def test_queue_sync_returns_before_slow_network_work_finishes(tmp_path):
    gate = threading.Event()

    def fetcher(profile, hour):
        gate.wait(timeout=2)
        return payload("Test League", profile, hour)

    service = OfficialExchangeShadowService(
        cache_root=tmp_path / "cache",
        metadata_root=metadata_root(tmp_path),
        fetcher=fetcher,
        clock=lambda: 100 * HOUR_SECONDS + 1,
    )
    started = time.perf_counter()
    assert service.queue_sync(POE1, "Test League")
    assert time.perf_counter() - started < 0.1
    assert service.sync_state(POE1, "Test League").syncing
    gate.set()
    deadline = time.monotonic() + 2
    while service.cache_file_count(POE1, "Test League") < WINDOW_HOURS:
        assert time.monotonic() < deadline
        time.sleep(0.01)


def test_queue_sync_notifies_all_waiters_once_after_table_is_ready(tmp_path):
    gate = threading.Event()
    completed = []

    def fetcher(profile, hour):
        gate.wait(timeout=2)
        return payload("Test League", profile, hour)

    service = OfficialExchangeShadowService(
        cache_root=tmp_path / "cache",
        metadata_root=metadata_root(tmp_path),
        fetcher=fetcher,
        clock=lambda: 100 * HOUR_SECONDS + 1,
    )

    def on_complete(summary):
        completed.append(summary)

    assert service.queue_sync(POE1, "Test League", on_complete=on_complete)
    assert not service.queue_sync(POE1, "Test League", on_complete=on_complete)
    gate.set()
    deadline = time.monotonic() + 2
    while not completed:
        assert time.monotonic() < deadline
        time.sleep(0.01)
    assert len(completed) == 1
    assert completed[0]["event"] == "sync_completed"
    assert service.lookup(POE1, "Test League", ("Test Item",)) is not None


def test_search_lookup_does_not_call_network(tmp_path):
    service, calls = make_service(tmp_path)
    service.sync(POE1, "Test League")
    calls.clear()
    service.record_search(
        POE1,
        "Test League",
        ("Test Item",),
        reference_base_price=7,
        reference_divine_rate=200,
    )
    assert calls == []
    event = json.loads(service.log_path.read_text(encoding="utf-8").splitlines()[-1])
    assert event["event"] == "search_shadow"
    assert event["status"] == "accepted_direct"


def test_direct_pair_and_reverse_are_reciprocal(tmp_path):
    service, _calls = make_service(tmp_path)
    service.sync(POE1, "Test League")

    forward = service.direct_pair(POE1, "Test League", ITEM, CHAOS)
    reverse = service.direct_pair(POE1, "Test League", CHAOS, ITEM)

    assert forward.status == "available"
    assert reverse.status == "available"
    assert forward.price == 7
    assert reverse.price == pytest.approx(1 / 7)
    assert forward.price * reverse.price == pytest.approx(1)


def test_direct_pair_does_not_use_bridge_currency_cross_rate(tmp_path):
    league = "No Cross"

    def fetcher(profile, hour):
        return {"markets": [
            market(league, ITEM, DIVINE, 2, 1),
            market(league, DIVINE, profile.base_currency, 1, 200),
        ]}

    service = OfficialExchangeShadowService(
        cache_root=tmp_path / "cache",
        metadata_root=metadata_root(tmp_path),
        fetcher=fetcher,
        clock=lambda: 100 * HOUR_SECONDS + 1,
    )
    service.sync(POE1, league)

    result = service.direct_pair(POE1, league, ITEM, CHAOS)

    assert result.status == "no_trades"
    assert result.price is None
    assert service.direct_pair(POE1, league, ITEM, DIVINE).price == 0.5


def test_order_book_without_real_volume_is_not_an_available_pair(tmp_path):
    league = "Book Only"

    def fetcher(profile, hour):
        book_only = market(league, ITEM, profile.base_currency, 0, 0)
        book_only.update({
            "lowest_ratio": {ITEM: 1, profile.base_currency: 7},
            "highest_ratio": {ITEM: 1, profile.base_currency: 7},
            "lowest_stock": {ITEM: 10, profile.base_currency: 70},
            "highest_stock": {ITEM: 10, profile.base_currency: 70},
        })
        return {"markets": [book_only]}

    service = OfficialExchangeShadowService(
        cache_root=tmp_path / "cache",
        metadata_root=metadata_root(tmp_path),
        fetcher=fetcher,
        clock=lambda: 100 * HOUR_SECONDS + 1,
    )
    service.sync(POE1, league)

    assert service.direct_pair(POE1, league, ITEM, CHAOS).status == "no_trades"


def test_unconfirmed_extreme_pair_is_distinct_from_no_trades(tmp_path):
    league = "Unconfirmed"

    def fetcher(profile, hour):
        price = 100 if hour == 99 * HOUR_SECONDS else 7
        return {"markets": [market(league, ITEM, profile.base_currency, 1, price)]}

    service = OfficialExchangeShadowService(
        cache_root=tmp_path / "cache",
        metadata_root=metadata_root(tmp_path),
        fetcher=fetcher,
        clock=lambda: 100 * HOUR_SECONDS + 1,
    )
    service.sync(POE1, league)

    result = service.direct_pair(POE1, league, ITEM, CHAOS)

    assert result.status == "unconfirmed"
    assert result.price is None
    assert result.decision.price == 100
    assert result.decision.reason == "latest_extreme_unconfirmed"


def test_direct_pair_state_and_observed_ids_require_a_current_table(tmp_path):
    service, _calls = make_service(tmp_path)

    before = service.sync_state(POE1, "Test League")
    assert not before.available
    assert before.end_hour is None
    assert service.direct_pair(POE1, "Test League", ITEM, CHAOS).status == "unavailable"
    assert service.exchange_item_ids(POE1, "Test League") == frozenset()

    service.sync(POE1, "Test League")
    current = service.sync_state(POE1, "Test League")
    assert current.available
    assert current.end_hour == 99 * HOUR_SECONDS
    assert current.lag_hours == 0
    assert {ITEM, CHAOS, DIVINE}.issubset(
        service.exchange_item_ids(POE1, "Test League")
    )

    stale_now = 103 * HOUR_SECONDS + 1
    stale = service.sync_state(POE1, "Test League", now=stale_now)
    assert not stale.available
    assert stale.lag_hours == 3
    assert service.direct_pair(
        POE1, "Test League", ITEM, CHAOS, now=stale_now,
    ).status == "unavailable"


def test_same_completed_hour_check_fetches_nothing_and_reports_no_new_data(tmp_path):
    service, calls = make_service(tmp_path)
    service.sync(POE1, "Test League")
    calls.clear()
    checked = []

    started = service.queue_sync(
        POE1, "Test League", on_checked=checked.append,
    )

    assert not started
    assert calls == []
    assert len(checked) == 1
    assert checked[0].status == "no_new_data"
    assert checked[0].end_hour == 99 * HOUR_SECONDS


def test_new_completed_hour_check_fetches_one_and_reports_updated(tmp_path):
    now = [100 * HOUR_SECONDS + 1]
    service, calls = make_service(tmp_path, clock=lambda: now[0])
    service.sync(POE1, "Test League")
    calls.clear()
    now[0] += HOUR_SECONDS
    completed = threading.Event()
    checked = []

    def on_checked(result):
        checked.append(result)
        completed.set()

    assert service.queue_sync(POE1, "Test League", on_checked=on_checked)
    assert completed.wait(timeout=2)

    assert len(calls) == 1
    assert checked[0].status == "updated"
    assert checked[0].fetched == 1
    assert checked[0].end_hour == 100 * HOUR_SECONDS


def test_failed_check_reports_failure_and_next_check_retries(tmp_path):
    now = [100 * HOUR_SECONDS + 1]
    fail = [False]
    calls = []

    def fetcher(profile, hour):
        calls.append(hour)
        if fail[0]:
            raise OSError("temporary")
        return payload("Test League", profile, hour)

    service = OfficialExchangeShadowService(
        cache_root=tmp_path / "cache",
        metadata_root=metadata_root(tmp_path),
        fetcher=fetcher,
        clock=lambda: now[0],
    )
    service.sync(POE1, "Test League")
    calls.clear()
    now[0] += HOUR_SECONDS
    fail[0] = True
    failed = threading.Event()
    results = []

    def on_failed(result):
        results.append(result)
        failed.set()

    assert service.queue_sync(POE1, "Test League", on_checked=on_failed)
    assert failed.wait(timeout=2)
    assert results[-1].status == "failed"
    assert results[-1].error_type == "OSError"
    assert results[-1].failure_reason == "storage_io"

    fail[0] = False
    recovered = threading.Event()

    def on_recovered(result):
        results.append(result)
        recovered.set()

    assert service.queue_sync(POE1, "Test League", on_checked=on_recovered)
    assert recovered.wait(timeout=2)
    assert results[-1].status == "updated"
    assert calls.count(100 * HOUR_SECONDS) == 2


def test_search_log_drops_none_names_and_suppresses_immediate_duplicates(tmp_path):
    service, _calls = make_service(tmp_path)
    service.sync(POE1, "Test League")

    for _ in range(2):
        service.record_search(
            POE1,
            "Test League",
            (None, "Test Item", "Test Item"),
            reference_base_price=7,
            reference_divine_rate=200,
        )

    events = [
        json.loads(line)
        for line in service.log_path.read_text(encoding="utf-8").splitlines()
        if json.loads(line)["event"] == "search_shadow"
    ]
    assert len(events) == 1
    assert events[0]["candidate_names"] == ["Test Item"]


def test_poe_ninja_reference_conversion_respects_each_game_base_currency():
    poe1 = PoeNinjaPrice("Item", None, 7, (), "https://example.invalid", 200)
    poe2 = PoeNinjaPrice(
        "Item", None, 0, (), "https://example.invalid",
        quote_amount=0.5, quote_currency="divine",
    )
    assert poe_ninja_reference_base(POE1, poe1, divine_rate=200) == 7
    assert poe_ninja_reference_base(POE2, poe2, divine_rate=200) == 100


def test_resolve_reference_prices_prefers_official_and_keeps_ninja_fallback(tmp_path):
    service, _calls = make_service(tmp_path)
    service.sync(POE1, "Test League")
    ninja = PoeNinjaPrice(
        "Test Item", None, 9, (), "https://example.invalid", 200,
    )

    prices = resolve_reference_prices(
        POE1,
        "Test League",
        (
            ("official", ("Test Item",), ninja),
            ("fallback", ("Unknown Item",), ninja),
        ),
        reference_divine_rate=200,
        service=service,
    )

    assert prices["official"].source == "official"
    assert prices["official"].base_amount == 7
    assert prices["official"].display_price() == "7 chaos"
    assert prices["fallback"].source == "poe_ninja"
    assert prices["fallback"].base_amount == 9


def test_resolve_reference_prices_converts_official_divine_to_base(tmp_path):
    service, _calls = make_service(tmp_path)
    service.sync(POE2, "Test League")
    ninja = PoeNinjaPrice(
        "Divine Only", None, 0, (), "https://example.invalid",
        quote_amount=100, quote_currency="exalted",
    )

    price = resolve_reference_prices(
        POE2,
        "Test League",
        (("item", ("Divine Only",), ninja),),
        reference_divine_rate=200,
        service=service,
    )["item"]

    assert price.source == "official"
    assert price.display_price() == "0.5 div"
    assert price.base_amount == 100


def test_resolve_divine_rate_prefers_latest_official_rate(tmp_path):
    service, _calls = make_service(tmp_path)
    service.sync(POE2, "Test League")

    rate = resolve_divine_rate(
        POE2, "Test League", 180, service=service,
    )

    assert rate.source == "official"
    assert rate.base_amount == 200


def test_resolve_divine_rate_works_without_ninja_reference(tmp_path):
    service, _calls = make_service(tmp_path)
    service.sync(POE1, "Test League")

    rate = resolve_divine_rate(
        POE1, "Test League", None, service=service,
    )

    assert rate.source == "official"
    assert rate.base_amount == 200
