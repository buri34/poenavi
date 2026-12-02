from concurrent.futures import Future
from datetime import datetime, timezone

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPixmap
from PySide6.QtWidgets import QLabel, QPushButton, QWidget

from src.poetore.exchange_icon_cache import IconResult
from src.poetore.poe2.market import (
    EQUIPMENT_FILTER_OPTIONS,
    MISC_OPTION_FILTER_OPTIONS,
    MISC_RANGE_FILTER_OPTIONS,
    REQUIREMENT_FILTER_OPTIONS,
    MarketStatDefinition,
)
from src.ui.poetore_market_window import PoetoreMarketWindow


def test_market_window_is_resizable_non_modal_shell(qapp):
    window = PoetoreMarketWindow()
    try:
        assert window.windowTitle() == "条件を指定して検索"
        assert window.title_label.text() == "条件を指定して検索"
        assert window.subtitle_label.text() == "条件を指定してアイテムを検索"
        assert window.windowModality() == Qt.NonModal
        assert window.minimumWidth() == 900
        assert window.minimumHeight() == 640
    finally:
        window.close()


def test_market_window_builds_confirmed_search_payload(qapp):
    window = PoetoreMarketWindow(leagues=("Runes of Aldur", "Standard"))
    try:
        window.category_combo.setCurrentIndex(window.category_combo.findData("weapon"))
        window.rarity_combo.setCurrentIndex(window.rarity_combo.findData("rare"))
        window.pdps_min_edit.setText("900")

        payload = window.current_search_payload()
        assert window.selected_league() == "Runes of Aldur"
        assert payload["query"]["status"] == {"option": "securable"}
        assert payload["query"]["filters"]["type_filters"]["filters"] == {
            "category": {"option": "weapon"},
            "rarity": {"option": "rare"},
        }
        assert payload["query"]["filters"]["equipment_filters"]["filters"] == {
            "pdps": {"min": 900},
        }
    finally:
        window.close()


def test_market_window_clear_and_filter_toggle(qapp):
    window = PoetoreMarketWindow(leagues=("Standard",))
    try:
        window.category_combo.setCurrentIndex(window.category_combo.findData("weapon"))
        window.pdps_min_edit.setText("900")
        window.clear_button.click()

        assert window.category_combo.currentData() is None
        assert window.pdps_min_edit.text() == ""
        assert window.status_combo.currentData() == "securable"

        assert window.filters_panel.isVisibleTo(window)
        window.filter_toggle_button.click()
        assert not window.filters_panel.isVisible()
        assert window.filter_toggle_button.text() == "フィルターを表示"
    finally:
        window.close()


def test_market_window_emits_search_request_with_league_and_payload(qapp):
    window = PoetoreMarketWindow(leagues=("Standard",), search_executor=None)
    emitted = []
    window.search_requested.connect(lambda league, payload: emitted.append((league, payload)))
    try:
        window.search_button.click()
        assert emitted == [("Standard", window.current_search_payload())]
    finally:
        window.close()


def test_market_window_sort_change_researches_with_current_conditions(qapp):
    window = PoetoreMarketWindow(leagues=("Standard",), search_executor=None)
    emitted = []
    window.search_requested.connect(
        lambda league, payload: emitted.append((league, payload))
    )
    try:
        window.category_combo.setCurrentIndex(window.category_combo.findData("weapon"))
        window._render_search_page({
            "query_id": "query-id",
            "total": 1,
            "result_ids": ("listing-1",),
            "rows": ({"item": {"name": "結果"}, "listing": {}},),
        })
        window._last_search_request = ("Standard", window.current_search_payload())

        window.sort_combo.setCurrentIndex(
            window.sort_combo.findData("pdps:desc")
        )

        assert len(emitted) == 1
        assert emitted[0][0] == "Standard"
        assert emitted[0][1]["sort"] == {"pdps": "desc"}
        assert emitted[0][1]["query"]["filters"]["type_filters"]["filters"] == {
            "category": {"option": "weapon"},
        }
    finally:
        window.close()


def test_market_window_prefers_selected_current_league(qapp):
    window = PoetoreMarketWindow(
        leagues=("Standard",), selected_league="Runes of Aldur",
    )
    try:
        assert window.selected_league() == "Runes of Aldur"
    finally:
        window.close()


def test_market_window_renders_every_official_equipment_filter(qapp):
    window = PoetoreMarketWindow(leagues=("Standard",))
    try:
        assert tuple(window.equipment_range_edits) == tuple(
            row[0] for row in EQUIPMENT_FILTER_OPTIONS
        )
        assert len(window.equipment_range_edits) == 15
        minimum, maximum = window.equipment_range_edits["total_augment_sockets"]
        minimum.setText("2")
        maximum.setText("4")
        sent = window.current_search_payload()["query"]["filters"]
        assert sent["equipment_filters"]["filters"] == {
            "total_augment_sockets": {"min": 2, "max": 4},
        }
    finally:
        window.close()


def test_market_window_renders_and_sends_remaining_basic_filters(qapp):
    window = PoetoreMarketWindow(leagues=("Standard",))
    try:
        assert tuple(window.requirement_range_edits) == tuple(
            row[0] for row in REQUIREMENT_FILTER_OPTIONS
        )
        assert tuple(window.misc_range_edits) == tuple(
            row[0] for row in MISC_RANGE_FILTER_OPTIONS
        )
        assert tuple(window.misc_option_combos) == tuple(
            row[0] for row in MISC_OPTION_FILTER_OPTIONS
        )

        window.requirement_range_edits["lvl"][0].setText("70")
        window.misc_range_edits["gem_level"][1].setText("20")
        identified = window.misc_option_combos["identified"]
        identified.setCurrentIndex(identified.findData("false"))
        window.seller_account_edit.setText("Seller#1234")
        window.collapse_listings_combo.setCurrentIndex(
            window.collapse_listings_combo.findData("true")
        )
        window.indexed_combo.setCurrentIndex(window.indexed_combo.findData("1day"))
        window.sale_type_combo.setCurrentIndex(
            window.sale_type_combo.findData("priced_with_info")
        )
        window.gold_fee_min_edit.setText("1000")
        window.buyout_currency_combo.setCurrentIndex(
            window.buyout_currency_combo.findData("divine")
        )
        window.buyout_price_max_edit.setText("5")

        filters = window.current_search_payload()["query"]["filters"]
        assert filters["req_filters"]["filters"] == {"lvl": {"min": 70}}
        assert filters["misc_filters"]["filters"] == {
            "gem_level": {"max": 20},
            "identified": {"option": "false"},
        }
        assert filters["trade_filters"]["filters"] == {
            "account": {"input": "Seller#1234"},
            "collapse": {"option": "true"},
            "indexed": {"option": "1day"},
            "sale_type": {"option": "priced_with_info"},
            "fee": {"min": 1000},
            "price": {"max": 5, "option": "divine"},
        }
    finally:
        window.close()


def test_market_window_clear_resets_remaining_basic_filters(qapp):
    window = PoetoreMarketWindow(leagues=("Standard",))
    try:
        window.requirement_range_edits["lvl"][0].setText("70")
        window.misc_range_edits["gem_level"][0].setText("15")
        window.misc_option_combos["identified"].setCurrentIndex(1)
        window.seller_account_edit.setText("Seller")
        window.collapse_listings_combo.setCurrentIndex(1)
        window.indexed_combo.setCurrentIndex(1)
        window.sale_type_combo.setCurrentIndex(2)
        window.gold_fee_min_edit.setText("100")
        window.buyout_currency_combo.setCurrentIndex(1)
        window.buyout_price_max_edit.setText("5")

        window.clear_button.click()

        assert window.requirement_range_edits["lvl"][0].text() == ""
        assert window.misc_range_edits["gem_level"][0].text() == ""
        assert window.misc_option_combos["identified"].currentData() is None
        assert window.seller_account_edit.text() == ""
        assert window.collapse_listings_combo.currentData() is None
        assert window.indexed_combo.currentData() is None
        assert window.sale_type_combo.currentData() is None
        assert window.gold_fee_min_edit.text() == ""
        assert window.buyout_currency_combo.currentData() is None
        assert window.buyout_price_max_edit.text() == ""
        assert window.current_search_payload()["query"]["filters"] == {}
    finally:
        window.close()


def test_market_window_searches_adds_and_sends_stat_filters(qapp):
    window = PoetoreMarketWindow(leagues=("Standard",))
    try:
        window.add_stat_button.click()
        window.stat_search_edit.setText("火 耐性")
        assert window.stat_match_list.count() > 0
        assert "火耐性合計" in window.stat_match_list.item(0).text()

        window.confirm_stat_button.click()
        stat_id = "pseudo.pseudo_total_fire_resistance"
        assert tuple(window.stat_filter_rows) == (stat_id,)
        _row, enabled, minimum, maximum, _definition = window.stat_filter_rows[stat_id]
        minimum.setText("30")
        maximum.setText("45")

        filters = window.current_search_payload()["query"]["stats"][0]["filters"]
        assert filters == [{
            "id": stat_id,
            "value": {"min": 30, "max": 45},
        }]

        enabled.setChecked(False)
        assert window.current_search_payload()["query"]["stats"][0]["filters"] == []
    finally:
        window.close()


def test_market_window_stat_filter_delete_duplicate_and_clear(qapp):
    window = PoetoreMarketWindow(leagues=("Standard",))
    definition = MarketStatDefinition(
        "explicit.stat_3299347043", "explicit", "最大ライフ #",
    )
    try:
        first = window.add_stat_filter(definition)
        second = window.add_stat_filter(definition)
        assert first is second
        assert len(window.stat_filter_rows) == 1

        window._remove_stat_filter(definition.stat_id)
        assert window.stat_filter_rows == {}

        window.add_stat_filter(definition)
        window.clear_button.click()
        assert window.stat_filter_rows == {}
        assert window.current_search_payload()["query"]["stats"] == [{
            "type": "and",
            "filters": [],
        }]
    finally:
        window.close()


def test_market_window_renders_search_result_cards(qapp):
    window = PoetoreMarketWindow(leagues=("Standard",))
    page = {
        "query_id": "query-id",
        "total": 1885,
        "fetched_count": 1,
        "rows": ({
            "id": "listing-id",
            "listing": {
                "indexed": "2026-12-01T10:00:00Z",
                "fee": 94539,
                "price": {"amount": 10, "currency": "divine"},
                "account": {"name": "Seller"},
            },
            "item": {
                "name": "従昔の激励",
                "typeLine": "夢見るクォータースタッフ",
                "ilvl": 78,
                "stackSize": 20,
                "maxStackSize": 40,
                "properties": [{
                    "name": "物理ダメージ",
                    "values": [["123-456", 1]],
                }],
                "extended": {"dps": 321.4, "pdps": 300.1, "edps": 21.3},
                "explicitMods": [{
                    "description": "物理ダメージが36%増加する",
                    "domain": "explicit",
                    "mods": [{"name": "残酷な", "tier": "P3"}],
                }],
            },
        },),
        "result_ids": tuple(f"listing-{index}" for index in range(20)),
        "offset": 0,
    }
    try:
        window._render_search_page(page)
        assert window.results_scroll.isVisibleTo(window)
        assert window.result_status_label.text() == (
            "1〜1件を表示中（1885件が条件一致／上位20件を取得）"
        )
        assert window.page_label.text() == "1 / 2ページ"
        assert not window.previous_page_button.isEnabled()
        assert window.next_page_button.isEnabled()
        card = window.result_cards_widget.findChild(QWidget, "poetoreMarketResultCard")
        assert card is not None
        text = "\n".join(label.text() for label in card.findChildren(QLabel))
        assert "従昔の激励" in text
        assert "DPS: 321.4" in text
        assert "物理DPS: 300.1" in text
        assert "元素DPS: 21.3" in text
        assert "スタック: 20 / 40" in text
        assert "物理ダメージが36%増加する" in text
        assert "P3" in text
        assert "10 divine" in text
        assert "ゴールド手数料: 94,539" in text
        assert "Seller" in text
        assert "掲載:" in text
        assert "2026-12-01T10:00:00Z" not in text
    finally:
        window.close()


def test_market_window_renders_official_style_item_image_and_semantic_colors(
    qapp, tmp_path,
):
    class FakeIconCache:
        def __init__(self):
            self.requests = []
            self.future = Future()

        def request(self, kind, url):
            self.requests.append((kind, url))
            return self.future

        def close(self, *, wait=True):
            pass

    icon_cache = FakeIconCache()
    window = PoetoreMarketWindow(
        leagues=("Standard",), icon_cache=icon_cache,
    )
    page = {
        "query_id": "query-id",
        "total": 1,
        "rows": ({
            "id": "listing-id",
            "listing": {"price": {"amount": 20, "currency": "divine"}},
            "item": {
                "name": "催眠の破滅",
                "typeLine": "夢見るクォータースタッフ",
                "rarity": "Rare",
                "frameType": 2,
                "icon": "https://web.poecdn.com/example.png",
                "w": 2,
                "h": 4,
                "corrupted": True,
                "implicitMods": [{
                    "description": "クリティカルダメージボーナス +8%",
                    "mods": [{"tier": "P2", "name": "暗黙名"}],
                }],
                "explicitMods": [{
                    "description": "物理ダメージが207%増加する",
                    "mods": [{"tier": "P2"}, {"tier": "P4"}],
                }],
            },
        },),
        "result_ids": ("listing-id",),
        "offset": 0,
    }
    try:
        window._render_search_page(page)

        image = window.findChild(QLabel, "poetoreMarketItemImage")
        title = window.findChild(QLabel, "poetoreMarketItemName")
        implicit = window.findChild(QLabel, "poetoreMarketModImplicit")
        explicit = window.findChild(QLabel, "poetoreMarketModExplicit")
        corrupted = window.findChild(QLabel, "poetoreMarketCorrupted")
        tiers = window.findChildren(QLabel, "poetoreMarketModTier")
        assert image is not None
        assert image.property("iconUrl") == "https://web.poecdn.com/example.png"
        assert icon_cache.requests == [
            ("remote", "https://web.poecdn.com/example.png"),
        ]
        assert title.text() == "催眠の破滅"
        assert "#FFFF77" in title.styleSheet().upper()
        assert implicit.text() == "クリティカルダメージボーナス +8%"
        assert "#8888FF" in implicit.styleSheet().upper()
        assert explicit.text() == "物理ダメージが207%増加する"
        assert corrupted.text() == "コラプト状態"
        assert "#D20000" in corrupted.styleSheet().upper()
        assert [label.text() for label in tiers] == ["P2", "P2 + P4"]

        icon_path = tmp_path / "item.img"
        pixmap = QPixmap(20, 40)
        pixmap.fill(QColor("#abcdef"))
        assert pixmap.save(str(icon_path), "PNG")
        icon_cache.future.set_result(IconResult(icon_path, "network", "png"))
        qapp.processEvents()
        assert image.pixmap() is not None
        assert not image.pixmap().isNull()
    finally:
        window.close()


def test_market_window_discards_late_item_image_from_previous_page(qapp, tmp_path):
    class FakeIconCache:
        def __init__(self):
            self.futures = {}

        def request(self, _kind, url):
            future = Future()
            self.futures[url] = future
            return future

        def close(self, *, wait=True):
            pass

    cache = FakeIconCache()
    window = PoetoreMarketWindow(leagues=("Standard",), icon_cache=cache)

    def page(listing_id, icon_url):
        return {
            "query_id": "query-id", "total": 1, "offset": 0,
            "result_ids": (listing_id,),
            "rows": ({
                "id": listing_id,
                "listing": {},
                "item": {"typeLine": listing_id, "icon": icon_url},
            },),
        }

    try:
        old_url = "https://web.poecdn.com/old.png"
        new_url = "https://web.poecdn.com/new.png"
        window._render_search_page(page("old", old_url))
        window._render_search_page(page("new", new_url))
        current_image = window.findChild(QLabel, "poetoreMarketItemImage")
        assert current_image.property("iconUrl") == new_url

        icon_path = tmp_path / "old.img"
        pixmap = QPixmap(12, 12)
        pixmap.fill(QColor("red"))
        assert pixmap.save(str(icon_path), "PNG")
        cache.futures[old_url].set_result(IconResult(icon_path, "network", "png"))
        qapp.processEvents()

        assert current_image.pixmap() is None or current_image.pixmap().isNull()
    finally:
        window.close()


def test_market_window_copies_official_face_to_face_whisper(qapp):
    window = PoetoreMarketWindow(leagues=("Standard",))
    clipboard = qapp.clipboard()
    previous = clipboard.text()
    whisper = "@Seller Hi, I would like to buy your item"
    try:
        window._render_search_page({
            "query_id": "query-id",
            "total": 1,
            "rows": ({
                "id": "listing-id",
                "listing": {
                    "whisper": whisper,
                    "price": {"amount": 1, "currency": "divine"},
                },
                "item": {"name": "対面トレード品"},
            },),
            "web_url": "https://www.pathofexile.com/trade2/search/poe2/Standard/query-id",
        })
        card = window.result_cards_widget.findChild(QWidget, "poetoreMarketResultCard")
        buttons = {button.text(): button for button in card.findChildren(QPushButton)}

        assert "Whisperをコピー" in buttons
        buttons["Whisperをコピー"].click()

        assert clipboard.text() == whisper
        assert window.result_status_label.text() == (
            "取引メッセージをコピーしました。ゲーム内チャットへ貼り付けて送信してください"
        )
    finally:
        clipboard.setText(previous)
        window.close()


def test_market_window_requests_authenticated_instant_hideout_action(qapp):
    class FakeSignal:
        def __init__(self):
            self.callback = None

        def connect(self, callback):
            self.callback = callback

    class FakeTradeSession:
        def __init__(self):
            self.status_changed = FakeSignal()
            self.calls = []

        def request_hideout(self, listing_id, league, payload, web_url):
            self.calls.append((listing_id, league, payload, web_url))
            self.status_changed.callback("隠れ家への移動をリクエストしました")

        def diagnostic_text(self):
            return "PoENavi PoE2 移動診断\n状態: success"

    trade_session = FakeTradeSession()
    web_url = "https://www.pathofexile.com/trade2/search/poe2/Standard/query-id"
    window = PoetoreMarketWindow(
        leagues=("Standard",), trade_session=trade_session,
    )
    try:
        payload = window.current_search_payload()
        window._last_search_request = ("Standard", payload)
        window._render_search_page({
            "query_id": "query-id",
            "total": 1,
            "rows": ({
                "id": "listing-id",
                "listing": {
                    "fee": 1234,
                    "price": {"amount": 1, "currency": "divine"},
                },
                "item": {"name": "インスタントバイアウト品"},
            },),
            "web_url": web_url,
        })
        card = window.result_cards_widget.findChild(QWidget, "poetoreMarketResultCard")
        buttons = {button.text(): button for button in card.findChildren(QPushButton)}

        assert "隠れ家に移動する" in buttons
        assert "Whisperをコピー" not in buttons
        assert "1回" in buttons["隠れ家に移動する"].toolTip()
        buttons["隠れ家に移動する"].click()

        assert trade_session.calls == [
            ("listing-id", "Standard", payload, web_url)
        ]
        assert window.result_status_label.text() == "隠れ家への移動をリクエストしました"
        assert not window.trade_diagnostic_button.isHidden()
    finally:
        window.close()


def test_market_window_uses_webview2_session_on_windows(qapp, monkeypatch):
    class FakeSignal:
        def connect(self, _callback):
            pass

    class FakeWebView2Session:
        instance = None

        def __init__(self, _parent):
            self.status_changed = FakeSignal()
            self.action_succeeded = FakeSignal()
            self.calls = []
            FakeWebView2Session.instance = self

        def request_hideout(self, listing_id, league, payload, web_url):
            self.calls.append((listing_id, league, payload, web_url))

    monkeypatch.setattr(
        "src.ui.poetore_market_window.is_webview2_login_poc_available",
        lambda: True,
    )
    monkeypatch.setattr(
        "src.poetore.poe2.webview2_trade_session.WebView2TradeSession",
        FakeWebView2Session,
    )
    window = PoetoreMarketWindow(leagues=("Standard",))
    try:
        window._request_hideout(
            "listing-id", "Standard", {"query": {}}, "https://example.invalid",
        )

        assert window._trade_session is FakeWebView2Session.instance
        assert FakeWebView2Session.instance.calls == [
            (
                "listing-id", "Standard", {"query": {}},
                "https://example.invalid",
            )
        ]
    finally:
        window.close()


def test_market_window_embeds_ee2_style_login_browser_and_returns_to_results(
    qapp, monkeypatch
):
    class FakeTradeSession(QObject):
        status_changed = Signal(str)
        browser_requested = Signal(str)
        action_succeeded = Signal()

        def __init__(self):
            super().__init__()
            self.browser_view = QLabel("official trade browser")
            self.retry_calls = 0
            self.reload_calls = 0

        def diagnostic_text(self):
            return "PoENavi PoE2 移動診断\n状態: token_missing"

        def retry_pending_action(self):
            self.retry_calls += 1

        def reload_browser(self):
            self.reload_calls += 1

        def hide_browser(self):
            pass

    webview2_calls = []
    monkeypatch.setattr(
        "src.ui.poetore_market_window.is_webview2_login_poc_available",
        lambda: True,
    )
    monkeypatch.setattr(
        "src.ui.poetore_market_window.launch_webview2_login_poc",
        lambda: webview2_calls.append(True),
    )
    trade_session = FakeTradeSession()
    window = PoetoreMarketWindow(
        leagues=("Standard",), trade_session=trade_session,
    )
    try:
        assert window.market_stack.currentWidget() is window.market_root

        trade_session.browser_requested.emit(
            "https://www.pathofexile.com/trade2/search/poe2/Standard/query-id"
        )

        assert window.market_stack.currentWidget() is window.trade_browser_panel
        assert trade_session.browser_view.parent() is window.trade_browser_panel
        assert window.trade_browser_reload_button.text() == "ページ更新"
        assert window.trade_browser_retry_button.text() == "ログイン後に移動を実行"
        assert window.trade_browser_diagnostic_button.text() == "状況をコピー"
        assert window.trade_browser_webview2_button.text() == (
            "WebView2ログインを試す"
        )

        window.trade_browser_reload_button.click()
        assert trade_session.reload_calls == 1
        assert trade_session.retry_calls == 0

        window.trade_browser_retry_button.click()
        assert trade_session.retry_calls == 1

        window.trade_browser_webview2_button.click()
        assert webview2_calls == [True]
        assert "別ウィンドウ" in window.result_status_label.text()

        clipboard = QGuiApplication.clipboard()
        previous = clipboard.text()
        try:
            window.trade_browser_diagnostic_button.click()
            assert clipboard.text() == (
                "PoENavi PoE2 移動診断\n状態: token_missing"
            )
        finally:
            clipboard.setText(previous)

        trade_session.action_succeeded.emit()
        assert window.market_stack.currentWidget() is window.market_root
    finally:
        window.close()


def test_market_window_formats_listing_age_for_people():
    now = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)

    assert PoetoreMarketWindow._indexed_text(
        "2026-12-01T11:42:00Z", now=now,
    ) == "18分前"
    assert PoetoreMarketWindow._indexed_text(
        "2026-11-29T12:00:00Z", now=now,
    ) == "2日前"
    assert PoetoreMarketWindow._indexed_text("invalid", now=now) == "invalid"


def test_market_window_shows_empty_result_and_retryable_errors(qapp):
    window = PoetoreMarketWindow(leagues=("Standard",), search_executor=None)
    emitted = []
    window.search_requested.connect(
        lambda league, payload: emitted.append((league, payload))
    )
    try:
        window._render_search_page({
            "query_id": "empty-query",
            "total": 0,
            "result_ids": (),
            "rows": (),
        })
        assert window.result_status_label.text() == "条件に一致するアイテムはありません"
        assert not window.retry_button.isVisibleTo(window)

        payload = window.current_search_payload()
        window._last_search_request = ("Standard", payload)
        window._show_search_error(0, "通信間隔を調整中です。約10秒後に再試行")
        assert window.result_status_label.text().startswith("API制限中:")
        assert window.retry_button.isVisibleTo(window)

        window.retry_button.click()
        assert emitted == [("Standard", payload)]
    finally:
        window.close()


def test_market_window_loads_next_and_previous_result_pages(qapp):
    calls = []
    result_ids = tuple(f"listing-{index}" for index in range(25))

    def fetch_page(query_id, ids, *, offset, limit, cancelled):
        calls.append((query_id, ids, offset, limit, cancelled()))
        return {
            "query_id": query_id,
            "result_ids": ids,
            "offset": offset,
            "limit": limit,
            "rows": tuple(
                {"item": {"name": f"結果{index}"}, "listing": {}}
                for index in range(offset, min(offset + limit, len(ids)))
            ),
            "fetched_count": min(limit, len(ids) - offset),
            "cached": False,
        }

    class SynchronousMarketWindow(PoetoreMarketWindow):
        def _load_result_page(self, offset):
            page = dict(self._page_executor(
                self._market_query_id, self._market_result_ids,
                offset=offset, limit=self._page_size, cancelled=lambda: False,
            ))
            page["total"] = self._market_total
            page["web_url"] = self._market_web_url
            self._render_search_page(page)

    window = SynchronousMarketWindow(
        leagues=("Standard",), search_executor=None, page_executor=fetch_page,
    )
    try:
        window._render_search_page({
            "query_id": "query-id",
            "total": 25,
            "result_ids": result_ids,
            "offset": 0,
            "rows": tuple(
                {"item": {"name": f"結果{index}"}, "listing": {}}
                for index in range(10)
            ),
            "web_url": "https://example.test/result",
        })

        window.next_page_button.click()
        assert window.page_label.text() == "2 / 3ページ"
        assert calls[-1][:4] == ("query-id", result_ids, 10, 10)
        assert "11〜20件を表示中（25件が条件一致）" == window.result_status_label.text()
        assert window.previous_page_button.isEnabled()
        assert window.next_page_button.isEnabled()

        window.next_page_button.click()
        assert window.page_label.text() == "3 / 3ページ"
        assert "21〜25件を表示中（25件が条件一致）" == window.result_status_label.text()
        assert window.previous_page_button.isEnabled()
        assert not window.next_page_button.isEnabled()

        window.previous_page_button.click()
        assert window.page_label.text() == "2 / 3ページ"
        assert calls[-1][2] == 10
    finally:
        window.close()


def test_market_window_discards_stale_search_result(qapp):
    window = PoetoreMarketWindow(leagues=("Standard",), search_executor=None)
    try:
        window._search_generation = 2
        window._show_search_success(1, {
            "total": 1,
            "rows": ({"item": {"name": "古い結果"}, "listing": {}},),
        })
        assert not window.results_scroll.isVisible()
        assert window.result_status_label.text() == "検索条件を指定してください"
    finally:
        window.close()
