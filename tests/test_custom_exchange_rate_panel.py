from concurrent.futures import Future
from copy import deepcopy
from unittest.mock import patch

import pytest
from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from src.poetore.exchange_catalog import (
    divination_card_icon_path,
    exchange_catalog_by_id,
)
from src.poetore.exchange_icon_cache import ExchangeIconCache, IconResult
from src.poetore.exchange_rate_cache import ExchangeRateValueCache
from src.poetore.exchange_rate_settings import (
    CHAOS_ORB_ID,
    DIVINE_ORB_ID,
    EXALTED_ORB_ID,
    ExchangeRatePairStore,
    RatePair,
)
from src.poetore.official_exchange import (
    DirectPairPrice,
    ExchangeSyncState,
    SyncCheckResult,
)
from src.ui.app_theme import POETORE_THEME
from src.ui.custom_exchange_rate_panel import (
    NO_MARKET_DATA_MESSAGE,
    OFFICIAL_DATA_TOOLTIP,
    RATE_CHECK_INTERVAL_MSEC,
    SYNC_FAILURE_MESSAGES,
    CustomExchangeRatePanel,
    DecimalAlignedRateLabel,
    format_display_rate,
)
from src.utils.poe_version_data import POE1, POE2


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


class FakeIconCache:
    def __init__(self, path):
        self.path = path

    def request(self, _kind, _url=None, _filename=None):
        future = Future()
        future.set_result(IconResult(self.path, "placeholder", "svg"))
        return future


class FakeService:
    def __init__(self, results=None, ids=()):
        self.results = results or {}
        self.ids = frozenset(ids)
        self.state = ExchangeSyncState(POE1, "League", None, 0, None, False, False)
        self.queued = []
        self.direct_calls = []

    def direct_pair(self, _version, _league, left, right):
        self.direct_calls.append((left, right))
        return self.results.get(
            (left, right), DirectPairPrice("unavailable", left, right, None, None)
        )

    def sync_state(self, *_args):
        return self.state

    def exchange_item_ids(self, *_args):
        return self.ids

    def queue_sync(self, version, league, *, on_complete, on_checked):
        self.queued.append((version, league, on_complete, on_checked))
        return True


def make_panel(
    qapp, tmp_path, *, pairs=None, service=None, version=POE1, icon_cache=None,
):
    default_right = EXALTED_ORB_ID if version == POE2 else CHAOS_ORB_ID
    pairs = pairs if pairs is not None else [RatePair(DIVINE_ORB_ID, default_right)]
    config = {"poetore": {"exchange_rate_pairs": {
        POE1: [pair.to_config() for pair in pairs] if version == POE1 else [],
        POE2: [pair.to_config() for pair in pairs] if version == POE2 else [],
    }}}
    saved = []
    store = ExchangeRatePairStore(config, lambda value: saved.append(deepcopy(value)))
    icon = divination_card_icon_path()
    panel = CustomExchangeRatePanel(
        None,
        poe_version=version,
        store=store,
        league_getter=lambda: "League",
        service=service or FakeService(),
        value_cache=ExchangeRateValueCache(tmp_path / "rates.json", clock=lambda: 1000),
        icon_cache=icon_cache or FakeIconCache(icon),
        on_manage=lambda: None,
    )
    panel.show()
    qapp.processEvents()
    return panel, store, saved


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (174.36, "174.4"),
        (12.345, "12.3"),
        (1.25, "1.3"),
        (1.04, "1"),
        (0.99994, "0.9999"),
        (0.005735260, "0.005735"),
        (12345, "12,345"),
        (1.5000, "1.5"),
        (372.5, "372.5"),
        (372.8, "372.8"),
    ],
)
def test_rates_use_one_decimal_at_or_above_one_and_significant_digits_below_one(
    value,
    expected,
):
    assert format_display_rate(value) == expected


def test_rate_rows_share_the_same_units_and_decimal_anchor(qapp, tmp_path):
    ids = list(exchange_catalog_by_id(POE1))[:4]
    pairs = [RatePair(ids[0], ids[2]), RatePair(ids[1], ids[3])]
    results = {
        (pairs[0].left_item_id, pairs[0].right_item_id): DirectPairPrice(
            "available", pairs[0].left_item_id, pairs[0].right_item_id, 681, 720
        ),
        (pairs[1].left_item_id, pairs[1].right_item_id): DirectPairPrice(
            "available", pairs[1].left_item_id, pairs[1].right_item_id, 7.398, 720
        ),
    }
    panel, *_ = make_panel(qapp, tmp_path, pairs=pairs, service=FakeService(results))
    try:
        values = [
            panel.findChild(DecimalAlignedRateLabel, f"customRateValue{index}")
            for index in range(2)
        ]
        assert [value.text() for value in values] == ["1 ＝ 681", "1 ＝ 7.4"]
        anchors = [value.mapTo(panel, value.decimal_anchor()).x() for value in values]
        assert anchors[0] == anchors[1]
        assert all(
            value.integer_rect().right() + 1 == value.decimal_anchor().x()
            for value in values
        )
        cached = panel.value_cache.get(
            POE1,
            "League",
            pairs[1].left_item_id,
            pairs[1].right_item_id,
        )
        assert cached is not None
        assert cached.price == 7.398
    finally:
        panel.stop()
        panel.close()


def test_locked_optional_value_cache_does_not_break_rate_rendering(
    qapp, tmp_path, capsys,
):
    pair = RatePair(DIVINE_ORB_ID, CHAOS_ORB_ID)
    service = FakeService({
        (pair.left_item_id, pair.right_item_id): DirectPairPrice(
            "available", pair.left_item_id, pair.right_item_id, 203.9, 720,
        ),
    })

    with (
        patch(
            "src.poetore.exchange_rate_cache.os.replace",
            side_effect=PermissionError(13, "locked", tmp_path / "rates.json"),
        ),
        patch("src.poetore.exchange_rate_cache.time.sleep"),
    ):
        panel, *_ = make_panel(qapp, tmp_path, pairs=[pair], service=service)

    try:
        value = panel.findChild(DecimalAlignedRateLabel, "customRateValue0")
        assert value.text() == "1 ＝ 203.9"
        assert "レートキャッシュの保存を見送りました" in capsys.readouterr().err
    finally:
        panel.stop()
        panel.close()


@pytest.mark.parametrize("count", (0, 1, 6, 7, 10, 19, 20))
def test_zero_through_twenty_rows_scroll_only_past_six_and_plus_until_limit(
    qapp, tmp_path, count,
):
    ids = list(exchange_catalog_by_id(POE1))
    pairs = [RatePair(ids[index], ids[index + 10]) for index in range(count)]
    panel, *_ = make_panel(qapp, tmp_path, pairs=pairs)
    try:
        assert len(panel.row_widgets) == count
        assert panel.add_button is not None if count < 20 else panel.add_button is None
        assert (panel.rate_scroll.verticalScrollBar().maximum() > 0) is (count > 6)
        assert panel.findChildren(type(panel)) == []
    finally:
        panel.stop()
        panel.close()


def test_rate_list_temporarily_collapses_but_management_stays_available(
    qapp, tmp_path,
):
    ids = list(exchange_catalog_by_id(POE1))
    pairs = [RatePair(ids[index], ids[index + 10]) for index in range(10)]
    panel, *_ = make_panel(qapp, tmp_path, pairs=pairs)
    try:
        assert panel.title_label.text() == "カレンシー交換レート（10件）"
        assert panel.collapse_button.text() == "一覧を隠す"
        assert panel.rate_scroll.isVisibleTo(panel)
        assert panel.footer_widget.isVisibleTo(panel)

        panel.collapse_button.click()
        qapp.processEvents()

        assert panel.collapse_button.text() == "一覧を表示"
        assert panel.collapse_button.accessibleName() == "交換レート一覧を展開"
        assert panel.rate_scroll.isHidden()
        assert panel.footer_widget.isVisibleTo(panel)
        assert panel.status_label.isVisibleTo(panel)
        assert panel.refresh_button.isVisibleTo(panel)
        assert panel.manage_button.isVisibleTo(panel)

        panel.collapse_button.click()
        qapp.processEvents()

        assert panel.collapse_button.text() == "一覧を隠す"
        assert panel.rate_scroll.isVisibleTo(panel)
        assert panel.footer_widget.isVisibleTo(panel)
    finally:
        panel.stop()
        panel.close()


def test_one_row_height_does_not_depend_on_unsettled_parent_layout_hint(
    qapp, tmp_path,
):
    panel, *_ = make_panel(qapp, tmp_path)
    try:
        with patch.object(panel.rows_layout, "sizeHint", return_value=QSize()):
            panel._fit_scroll_height()

        assert panel.rate_scroll.height() >= 88
        assert panel.row_widgets[0].height() >= 38
        assert panel.add_button.height() == 30
    finally:
        panel.stop()
        panel.close()


def test_available_no_trade_unconfirmed_and_unavailable_are_distinct(qapp, tmp_path):
    ids = list(exchange_catalog_by_id(POE1))[:8]
    pairs = [RatePair(ids[index], ids[index + 4]) for index in range(4)]
    statuses = ("available", "no_trades", "unconfirmed", "unavailable")
    results = {
        (pair.left_item_id, pair.right_item_id): DirectPairPrice(
            status,
            pair.left_item_id,
            pair.right_item_id,
            2.5 if status == "available" else None,
            720,
        )
        for pair, status in zip(pairs, statuses, strict=True)
    }
    panel, *_ = make_panel(qapp, tmp_path, pairs=pairs, service=FakeService(results))
    try:
        values = [
            panel.findChild(QLabel, f"customRateValue{index}").text()
            for index in range(4)
        ]
        assert values == [
            "1 ＝ 2.5", "取引データなし", "価格未確定",
            "最新データを取得できません",
        ]
        assert all(
            panel.findChild(QLabel, f"customRateValue{index}").alignment()
            == Qt.AlignCenter
            for index in range(4)
        )
    finally:
        panel.stop()
        panel.close()


def test_base_currency_quote_keeps_fractional_direct_rate(qapp, tmp_path):
    pair = RatePair(DIVINE_ORB_ID, CHAOS_ORB_ID)
    result = DirectPairPrice(
        "available", DIVINE_ORB_ID, CHAOS_ORB_ID, 372.5, 720
    )
    panel, *_ = make_panel(
        qapp,
        tmp_path,
        pairs=[pair],
        service=FakeService({(DIVINE_ORB_ID, CHAOS_ORB_ID): result}),
    )
    try:
        assert panel.findChild(QLabel, "customRateValue0").text() == "1 ＝ 372.5"
    finally:
        panel.stop()
        panel.close()


def test_delete_including_default_is_immediate_and_confirmation_free(qapp, tmp_path):
    panel, store, saved = make_panel(qapp, tmp_path)
    try:
        panel.findChild(QPushButton, "customRateDelete0").click()
        assert store.pairs(POE1) == ()
        assert len(saved) == 1
        assert panel.add_button is not None
    finally:
        panel.stop()
        panel.close()


def test_removed_scarab_pair_is_not_rendered_or_queried(qapp, tmp_path):
    scarab_id = "Metadata/Items/Scarabs/Example"
    service = FakeService()
    panel, store, saved = make_panel(
        qapp,
        tmp_path,
        pairs=[RatePair(scarab_id, CHAOS_ORB_ID)],
        service=service,
    )
    try:
        assert store.pairs(POE1) == ()
        assert panel.row_widgets == []
        assert service.direct_calls == []
        assert saved == []
    finally:
        panel.stop()
        panel.close()


def test_refresh_is_nonblocking_and_manual_result_text_is_specific(qapp, tmp_path):
    service = FakeService()
    panel, *_ = make_panel(qapp, tmp_path, service=service)
    try:
        previous_row = panel.row_widgets[0]
        panel.refresh(manual=True)
        assert not previous_row.isVisible()
        assert panel.status_label.text() == "最新データを確認中…"
        loading_value = panel.row_widgets[0].findChild(QLabel, "customRateValue0")
        assert loading_value.text() == "最新データ取得中…"
        assert loading_value.toolTip() == "最新データ取得中…"
        assert "font-size: 12px" in loading_value.styleSheet()
        assert loading_value.sizeHint().width() <= loading_value.width()
        assert not panel.refresh_button.isEnabled()
        callback = service.queued[-1][3]
        callback(SyncCheckResult("no_new_data", POE1, "League", 720))
        qapp.processEvents()
        assert panel.status_label.text() == "新しい公式データはまだありません"
        failed_value = panel.row_widgets[0].findChild(QLabel, "customRateValue0")
        assert failed_value.text() == "最新データを取得できません"
        assert failed_value.toolTip() == "最新データを取得できません"
        assert panel.refresh_button.isEnabled()
        assert panel.check_timer.interval() == RATE_CHECK_INTERVAL_MSEC
    finally:
        panel.stop()
        panel.close()


def test_official_hourly_explanation_is_exact(qapp, tmp_path):
    panel, *_ = make_panel(qapp, tmp_path)
    try:
        assert panel.title_label.toolTip() == OFFICIAL_DATA_TOOLTIP
        assert panel.refresh_button.text() == "最新データ確認"
    finally:
        panel.stop()
        panel.close()


def test_pending_new_league_status_explains_automatic_retry(qapp, tmp_path):
    service = FakeService()
    panel, *_ = make_panel(qapp, tmp_path, service=service)
    try:
        panel.refresh()
        callback = service.queued[-1][3]
        callback(SyncCheckResult("no_market_data", POE1, "League", 720))
        qapp.processEvents()
        assert panel.status_label.text() == NO_MARKET_DATA_MESSAGE
        assert panel.status_label.toolTip() == NO_MARKET_DATA_MESSAGE
        assert panel.check_timer.isActive()
    finally:
        panel.stop()
        panel.close()


@pytest.mark.parametrize("reason", tuple(SYNC_FAILURE_MESSAGES))
def test_failed_sync_shows_safe_specific_reason(qapp, tmp_path, reason):
    service = FakeService()
    panel, *_ = make_panel(qapp, tmp_path, service=service)
    try:
        panel.refresh()
        callback = service.queued[-1][3]
        callback(SyncCheckResult(
            "failed", POE1, "League", None,
            error_type="PrivateImplementationError",
            failure_reason=reason,
        ))
        qapp.processEvents()
        assert panel.status_label.text() == SYNC_FAILURE_MESSAGES[reason]
        assert panel.status_label.toolTip() == SYNC_FAILURE_MESSAGES[reason]
        assert "PrivateImplementationError" not in panel.status_label.text()
    finally:
        panel.stop()
        panel.close()


def test_tls_failure_messages_have_unique_support_codes():
    messages = {
        reason: message
        for reason, message in SYNC_FAILURE_MESSAGES.items()
        if reason.startswith("tls")
    }

    codes = {message.partition("]")[0] + "]" for message in messages.values()}
    assert len(messages) == 9
    assert len(codes) == len(messages)
    assert all(code.startswith("[TLS-") for code in codes)


def test_failed_sync_still_reports_reason_while_showing_cached_rate(qapp, tmp_path):
    service = FakeService()
    panel, *_ = make_panel(qapp, tmp_path, service=service)
    try:
        panel.value_cache.put(
            POE1,
            "League",
            DIVINE_ORB_ID,
            CHAOS_ORB_ID,
            200,
            720,
        )
        panel.refresh()
        service.queued[-1][3](SyncCheckResult(
            "failed", POE1, "League", 720,
            error_type="URLError",
            failure_reason="network",
        ))
        qapp.processEvents()
        assert panel.status_label.text() == (
            f"{SYNC_FAILURE_MESSAGES['network']}／保存済みレートを表示中"
        )
    finally:
        panel.stop()
        panel.close()


def test_tooltips_use_high_contrast_dark_theme(qapp, tmp_path):
    panel, *_ = make_panel(qapp, tmp_path)
    try:
        style = panel.styleSheet()
        assert "QToolTip" in style
        assert f"color: {POETORE_THEME.text}" in style
        assert f"background-color: {POETORE_THEME.background}" in style
        assert "border: 1px solid" in style
    finally:
        panel.stop()
        panel.close()


def test_long_names_keep_full_tooltip(qapp, tmp_path):
    panel, *_ = make_panel(qapp, tmp_path)
    try:
        label = panel.findChild(QLabel, "customRateLeftName0")
        assert label.toolTip() == label.text()
        assert label.width() == 125
    finally:
        panel.stop()
        panel.close()


def test_names_use_heading_accent_and_cached_icons_render(qapp, tmp_path):
    panel, *_ = make_panel(qapp, tmp_path)
    try:
        qapp.processEvents()
        for side in ("Left", "Right"):
            name = panel.findChild(QLabel, f"customRate{side}Name0")
            assert POETORE_THEME.accent in name.styleSheet()
        icon_labels = [
            label
            for label in panel.findChildren(QLabel)
            if label.objectName().startswith("customRateIcon-")
        ]
        assert len(icon_labels) == 2
        assert all(label.pixmap() is not None and not label.pixmap().isNull()
                   for label in icon_labels)
    finally:
        panel.stop()
        panel.close()


def test_message_in_a_bottle_uses_bundled_icon_in_main_rate_row(qapp, tmp_path):
    item_id = "Metadata/Items/Deepwater/DeepwaterBottledItem"
    cache = ExchangeIconCache(
        tmp_path / "icons",
        fetcher=lambda _url: (_ for _ in ()).throw(
            AssertionError("bundled icon must not fetch")
        ),
    )
    panel, *_ = make_panel(
        qapp,
        tmp_path,
        pairs=[RatePair(item_id, CHAOS_ORB_ID)],
        icon_cache=cache,
    )
    try:
        qapp.processEvents()
        qapp.processEvents()
        icon = panel.findChild(QLabel, f"customRateIcon-left-{item_id}")
        assert icon is not None
        assert icon.pixmap() is not None and not icon.pixmap().isNull()
    finally:
        panel.stop()
        panel.close()
        cache.close()


def test_switching_rate_list_replaces_top_rows_and_persists_selection(qapp, tmp_path):
    panel, store, saved = make_panel(qapp, tmp_path)
    try:
        store.add_list(POE1, "ファーム")
        store.add(POE1, CHAOS_ORB_ID, DIVINE_ORB_ID)
        panel.render_rows()
        assert panel.rate_list_combo.currentText() == "ファーム"
        panel.rate_list_combo.setCurrentIndex(0)
        assert len(panel.row_widgets) == 1
        assert panel.findChild(QLabel, f"customRateIcon-left-{DIVINE_ORB_ID}") is not None
        assert store.active_list(POE1) == "default"
        assert saved[-1]["poetore"]["exchange_rate_lists"][POE1]["active"] == "default"
    finally:
        panel.close()


def test_rate_list_combo_matches_display_mode_theme(qapp, tmp_path):
    panel, _, _ = make_panel(qapp, tmp_path)
    try:
        pickers = (panel.rate_list_combo, panel.display_mode_combo)
        for picker in pickers:
            assert picker.height() == 32
            assert picker.grab().toImage().pixelColor(5, 12).name() == "#1a2220"
            picker.showPopup()
            try:
                qapp.processEvents()
                assert picker.view().isVisible()
                assert picker.view().viewport().palette().color(
                    picker.view().viewport().backgroundRole()
                ).name() == POETORE_THEME.background.lower()
            finally:
                picker.hidePopup()
    finally:
        panel.close()
