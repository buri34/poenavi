"""PoE2 Market検索の専用ウィンドウ。"""

import re
import threading
from datetime import datetime, timezone

from PySide6.QtCore import QObject, Qt, QUrl, Signal
from PySide6.QtGui import (
    QDesktopServices,
    QDoubleValidator,
    QGuiApplication,
    QIntValidator,
    QPixmap,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from src.poetore.exchange_icon_cache import ExchangeIconCache
from src.poetore.poe2.market import (
    CATEGORY_OPTIONS,
    EQUIPMENT_FILTER_OPTIONS,
    INDEXED_OPTIONS,
    MISC_OPTION_FILTER_OPTIONS,
    MISC_RANGE_FILTER_OPTIONS,
    PRICE_CURRENCY_OPTIONS,
    RARITY_OPTIONS,
    REQUIREMENT_FILTER_OPTIONS,
    SALE_TYPE_OPTIONS,
    SORT_OPTIONS,
    STATUS_OPTIONS,
    YES_NO_OPTIONS,
    MarketOptionFilter,
    MarketRangeFilter,
    MarketSearchCriteria,
    MarketStatDefinition,
    MarketStatFilter,
    build_market_search_payload,
    search_market_stat_definitions,
)
from src.poetore.poe2.trade import (
    FALLBACK_LEAGUES,
    default_pc_league,
    fetch_market_result_page,
    search_market_page,
)
from src.poetore.poe2.webview2_login_poc import (
    is_webview2_login_poc_available,
    launch_webview2_login_poc,
)
from src.poetore.trade import TradeSearchCancelled
from src.ui.app_theme import POETORE_THEME

TRADE_ITEM_COLORS = {
    "normal": "#C8C8C8",
    "magic": "#8888FF",
    "rare": "#FFFF77",
    "unique": "#AF6025",
    "gem": "#1BA29B",
    "currency": "#AA9E82",
    "divination": "#0EBAFF",
    "quest": "#4AE63A",
}
TRADE_FRAME_COLORS = {
    0: TRADE_ITEM_COLORS["normal"],
    1: TRADE_ITEM_COLORS["magic"],
    2: TRADE_ITEM_COLORS["rare"],
    3: TRADE_ITEM_COLORS["unique"],
    4: TRADE_ITEM_COLORS["gem"],
    5: TRADE_ITEM_COLORS["currency"],
    6: TRADE_ITEM_COLORS["divination"],
    7: TRADE_ITEM_COLORS["quest"],
}
TRADE_MOD_COLORS = {
    "enchant": "#B4B4FF",
    "implicit": "#8888FF",
    "explicit": POETORE_THEME.text,
    "crafted": "#B4B4FF",
    "fractured": "#A29162",
    "rune": "#B4B4FF",
    "desecrated": "#D7A6FF",
    "sanctified": "#FFD37A",
}
TRADE_CORRUPTED_COLOR = "#D20000"
MARKET_ITEM_IMAGE_WIDTH = 170
MARKET_ITEM_IMAGE_HEIGHT = 210


class _MarketSignals(QObject):
    succeeded = Signal(int, object)
    failed = Signal(int, str)
    icon_loaded = Signal(int, str, object)


class PoetoreMarketWindow(QMainWindow):
    """条件指定検索を収容する、リサイズ可能な非モーダル画面。"""

    search_requested = Signal(str, dict)

    def __init__(
        self, parent=None, *, leagues=None, selected_league=None,
        search_executor=search_market_page,
        page_executor=fetch_market_result_page,
        trade_session=None,
        icon_cache=None,
    ):
        super().__init__(parent, Qt.Window)
        self._search_executor = search_executor
        self._page_executor = page_executor
        self._page_size = 10
        self._search_generation = 0
        self._active_search_cancel_event = None
        self._market_query_id = ""
        self._market_result_ids = ()
        self._market_total = 0
        self._market_page_offset = 0
        self._market_web_url = ""
        self._last_search_request = None
        self._trade_session = trade_session
        self._trade_session_connected = False
        self._icon_cache = icon_cache
        self._owns_icon_cache = icon_cache is None
        self._result_render_generation = 0
        self._market_icon_labels = {}
        self._market_closed = False
        self._market_signals = _MarketSignals(self)
        self._market_signals.succeeded.connect(self._show_search_success)
        self._market_signals.failed.connect(self._show_search_error)
        self._market_signals.icon_loaded.connect(self._apply_market_icon)
        self.destroyed.connect(self._shutdown_market_icon_cache)
        if search_executor is not None:
            self.search_requested.connect(self._start_search)
        self.setObjectName("poetoreMarketWindow")
        self.setWindowTitle("条件を指定して検索")
        self.setMinimumSize(900, 640)
        self.resize(1180, 800)

        root = QWidget(self)
        self.market_root = root
        root.setObjectName("poetoreMarketRoot")
        root.setStyleSheet(f"""
            QWidget#poetoreMarketRoot {{
                background: {POETORE_THEME.background};
                color: {POETORE_THEME.text};
            }}
        """)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(10)

        self.title_label = QLabel("条件を指定して検索", root)
        self.title_label.setObjectName("poetoreMarketTitle")
        self.title_label.setStyleSheet(
            f"color: {POETORE_THEME.accent}; font-size: 24px; font-weight: bold;"
        )
        layout.addWidget(self.title_label)

        self.subtitle_label = QLabel("条件を指定してアイテムを検索", root)
        self.subtitle_label.setObjectName("poetoreMarketSubtitle")
        self.subtitle_label.setStyleSheet(
            f"color: {POETORE_THEME.muted_text}; font-size: 12px;"
        )
        layout.addWidget(self.subtitle_label)

        self._build_search_bar(layout, leagues, selected_league)

        self.filters_scroll = QScrollArea(root)
        self.filters_scroll.setObjectName("poetoreMarketFiltersScroll")
        self.filters_scroll.setWidgetResizable(True)
        self.filters_scroll.setFrameShape(QScrollArea.NoFrame)
        self.filters_panel = QWidget(self.filters_scroll)
        self.filters_panel.setObjectName("poetoreMarketFiltersPanel")
        filters_layout = QVBoxLayout(self.filters_panel)
        filters_layout.setContentsMargins(0, 0, 0, 0)
        filters_layout.setSpacing(10)
        filters_layout.addWidget(self._build_type_filters())
        filters_layout.addWidget(self._build_stat_filters())
        filters_layout.addWidget(self._build_equipment_filters())
        filters_layout.addWidget(self._build_requirement_filters())
        filters_layout.addWidget(self._build_misc_filters())
        filters_layout.addWidget(self._build_trade_filters())
        filters_layout.addStretch()
        self.filters_scroll.setWidget(self.filters_panel)
        layout.addWidget(self.filters_scroll, 1)

        self.results_scroll = QScrollArea(root)
        self.results_scroll.setObjectName("poetoreMarketResultsScroll")
        self.results_scroll.setWidgetResizable(True)
        self.results_scroll.setFrameShape(QScrollArea.NoFrame)
        self.result_cards_widget = QWidget(self.results_scroll)
        self.result_cards_widget.setObjectName("poetoreMarketResultCards")
        self.result_cards_layout = QVBoxLayout(self.result_cards_widget)
        self.result_cards_layout.setContentsMargins(0, 0, 0, 0)
        self.result_cards_layout.setSpacing(8)
        self.result_cards_layout.addStretch()
        self.results_scroll.setWidget(self.result_cards_widget)
        self.results_scroll.hide()
        layout.addWidget(self.results_scroll, 2)

        result_footer = QWidget(root)
        result_footer_layout = QHBoxLayout(result_footer)
        result_footer_layout.setContentsMargins(0, 0, 0, 0)
        result_footer_layout.setSpacing(8)
        self.result_status_label = QLabel("検索条件を指定してください", result_footer)
        self.result_status_label.setObjectName("poetoreMarketResultStatus")
        self.result_status_label.setStyleSheet(f"color: {POETORE_THEME.muted_text};")
        result_footer_layout.addWidget(self.result_status_label)
        result_footer_layout.addStretch()

        self.retry_button = QPushButton("再試行", result_footer)
        self.retry_button.setObjectName("poetoreMarketRetry")
        self.retry_button.clicked.connect(self._retry_last_search)
        self.retry_button.hide()
        result_footer_layout.addWidget(self.retry_button)

        self.trade_diagnostic_button = QPushButton("状況をコピー", result_footer)
        self.trade_diagnostic_button.setObjectName("poetoreMarketTradeDiagnostic")
        self.trade_diagnostic_button.clicked.connect(self._copy_trade_diagnostics)
        self.trade_diagnostic_button.hide()
        result_footer_layout.addWidget(self.trade_diagnostic_button)

        self.pagination_widget = QWidget(result_footer)
        self.pagination_widget.setObjectName("poetoreMarketPagination")
        pagination_layout = QHBoxLayout(self.pagination_widget)
        pagination_layout.setContentsMargins(0, 0, 0, 0)
        pagination_layout.setSpacing(6)
        self.previous_page_button = QPushButton("前へ", self.pagination_widget)
        self.previous_page_button.setObjectName("poetoreMarketPreviousPage")
        self.previous_page_button.clicked.connect(self._load_previous_result_page)
        pagination_layout.addWidget(self.previous_page_button)
        self.page_label = QLabel("", self.pagination_widget)
        self.page_label.setObjectName("poetoreMarketPageLabel")
        pagination_layout.addWidget(self.page_label)
        self.next_page_button = QPushButton("次へ", self.pagination_widget)
        self.next_page_button.setObjectName("poetoreMarketNextPage")
        self.next_page_button.clicked.connect(self._load_next_result_page)
        pagination_layout.addWidget(self.next_page_button)
        self.pagination_widget.hide()
        result_footer_layout.addWidget(self.pagination_widget)
        layout.addWidget(result_footer)

        self._apply_styles(root)
        self.market_stack = QStackedWidget(self)
        self.market_stack.setObjectName("poetoreMarketStack")
        self.market_stack.addWidget(root)
        self.trade_browser_panel = None
        self.trade_browser_reload_button = None
        self.trade_browser_retry_button = None
        self.trade_browser_diagnostic_button = None
        self.trade_browser_webview2_button = None
        self.setCentralWidget(self.market_stack)
        self._connect_trade_session()

    def _build_search_bar(self, layout, leagues, selected_league):
        search_row = QHBoxLayout()
        search_row.setSpacing(8)

        self.item_type_edit = QLineEdit(self)
        self.item_type_edit.setObjectName("poetoreMarketItemType")
        self.item_type_edit.setPlaceholderText("アイテムを検索…")
        search_row.addWidget(self.item_type_edit, 3)

        self.league_combo = QComboBox(self)
        self.league_combo.setObjectName("poetoreMarketLeague")
        league_values = tuple(leagues) if leagues is not None else FALLBACK_LEAGUES
        league_ids = tuple(
            str(league.id if hasattr(league, "id") else league)
            for league in league_values
        )
        for league_id in league_ids:
            self.league_combo.addItem(league_id, league_id)
        preferred = str(selected_league or "").strip()
        if preferred and self.league_combo.findData(preferred) < 0:
            self.league_combo.insertItem(0, preferred, preferred)
        if not preferred:
            preferred = default_pc_league(FALLBACK_LEAGUES) if leagues is None else (
                league_ids[0] if league_ids else "Standard"
            )
        preferred_index = self.league_combo.findData(preferred)
        self.league_combo.setCurrentIndex(max(0, preferred_index))
        search_row.addWidget(self.league_combo, 2)

        self.status_combo = QComboBox(self)
        self.status_combo.setObjectName("poetoreMarketStatus")
        for label, value in STATUS_OPTIONS:
            self.status_combo.addItem(label, value)
        self.status_combo.setCurrentIndex(self.status_combo.findData("securable"))
        search_row.addWidget(self.status_combo, 2)
        layout.addLayout(search_row)

        action_row = QHBoxLayout()
        action_row.setSpacing(8)
        sort_label = QLabel("並べ替え", self)
        action_row.addWidget(sort_label)
        self.sort_combo = QComboBox(self)
        self.sort_combo.setObjectName("poetoreMarketSort")
        for label, key, direction in SORT_OPTIONS:
            self.sort_combo.addItem(label, f"{key}:{direction}")
        self.sort_combo.currentIndexChanged.connect(self._on_sort_changed)
        action_row.addWidget(self.sort_combo)

        self.search_button = QPushButton("検索", self)
        self.search_button.setObjectName("poetoreMarketSearch")
        self.search_button.clicked.connect(self._emit_search_request)
        action_row.addWidget(self.search_button, 1)

        self.clear_button = QPushButton("クリア", self)
        self.clear_button.setObjectName("poetoreMarketClear")
        self.clear_button.clicked.connect(self.clear_filters)
        action_row.addWidget(self.clear_button)

        self.filter_toggle_button = QPushButton("フィルターを隠す", self)
        self.filter_toggle_button.setObjectName("poetoreMarketFilterToggle")
        self.filter_toggle_button.clicked.connect(self._toggle_filters)
        action_row.addWidget(self.filter_toggle_button)
        layout.addLayout(action_row)

    def _build_type_filters(self):
        group = QGroupBox("種類フィルター", self)
        group.setObjectName("poetoreMarketTypeFilters")
        grid = QGridLayout(group)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)

        grid.addWidget(QLabel("アイテムカテゴリー", group), 0, 0)
        self.category_combo = QComboBox(group)
        self.category_combo.setObjectName("poetoreMarketCategory")
        for label, value in CATEGORY_OPTIONS:
            self.category_combo.addItem(label, value)
        grid.addWidget(self.category_combo, 0, 1, 1, 3)

        grid.addWidget(QLabel("アイテムレアリティ", group), 1, 0)
        self.rarity_combo = QComboBox(group)
        self.rarity_combo.setObjectName("poetoreMarketRarity")
        for label, value in RARITY_OPTIONS:
            self.rarity_combo.addItem(label, value)
        grid.addWidget(self.rarity_combo, 1, 1, 1, 3)

        self.item_level_min_edit, self.item_level_max_edit = self._add_range_row(
            grid, 2, "アイテムレベル", integer=True,
        )
        self.quality_min_edit, self.quality_max_edit = self._add_range_row(
            grid, 3, "アイテム品質", integer=True,
        )
        return group

    def _build_equipment_filters(self):
        group = QGroupBox("装備フィルター", self)
        group.setObjectName("poetoreMarketEquipmentFilters")
        grid = QGridLayout(group)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)

        options = {
            filter_id: (label, tip)
            for filter_id, label, tip in EQUIPMENT_FILTER_OPTIONS
        }
        rows = (
            ("damage", "aps"),
            ("crit", "dps"),
            ("pdps", "edps"),
            ("reload_time", None),
            ("ar", "ev"),
            ("es", "ward"),
            ("block", "spirit"),
            ("rune_sockets", "total_augment_sockets"),
        )
        self.equipment_range_edits = {}
        for row, filter_ids in enumerate(rows):
            for column, filter_id in enumerate(filter_ids):
                if filter_id is None:
                    continue
                label, tip = options[filter_id]
                control, minimum, maximum = self._range_control(
                    group, label, tip,
                )
                grid.addWidget(control, row, column)
                self.equipment_range_edits[filter_id] = (minimum, maximum)
        self.pdps_min_edit, self.pdps_max_edit = self.equipment_range_edits["pdps"]
        return group

    def _build_requirement_filters(self):
        group = QGroupBox("装備要求", self)
        group.setObjectName("poetoreMarketRequirementFilters")
        grid = self._two_column_filter_grid(group)
        options = {
            filter_id: (label, tip)
            for filter_id, label, tip in REQUIREMENT_FILTER_OPTIONS
        }
        rows = (("lvl", "str"), ("dex", "int"))
        self.requirement_range_edits = {}
        for row, filter_ids in enumerate(rows):
            for column, filter_id in enumerate(filter_ids):
                label, tip = options[filter_id]
                control, minimum, maximum = self._range_control(group, label, tip)
                grid.addWidget(control, row, column)
                self.requirement_range_edits[filter_id] = (minimum, maximum)
        return group

    def _build_stat_filters(self):
        group = QGroupBox("スタットフィルター", self)
        group.setObjectName("poetoreMarketStatFilters")
        layout = QVBoxLayout(group)
        layout.setSpacing(8)

        self.add_stat_button = QPushButton("スタットフィルターを追加", group)
        self.add_stat_button.clicked.connect(self._toggle_stat_picker)
        layout.addWidget(self.add_stat_button)

        self.stat_picker = QFrame(group)
        self.stat_picker.setObjectName("poetoreMarketStatPicker")
        picker_layout = QVBoxLayout(self.stat_picker)
        picker_layout.setContentsMargins(0, 0, 0, 0)
        picker_layout.setSpacing(6)
        self.stat_search_edit = QLineEdit(self.stat_picker)
        self.stat_search_edit.setPlaceholderText("スタット名を検索…")
        self.stat_search_edit.textChanged.connect(self._refresh_stat_matches)
        picker_layout.addWidget(self.stat_search_edit)
        self.stat_match_list = QListWidget(self.stat_picker)
        self.stat_match_list.setMaximumHeight(220)
        self.stat_match_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.stat_match_list.setWordWrap(True)
        self.stat_match_list.setStyleSheet(f"""
            QListWidget {{
                background: {POETORE_THEME.panel};
                color: {POETORE_THEME.text};
                border: 1px solid #34403D;
            }}
            QListWidget::item:selected {{
                background: {POETORE_THEME.accent};
                color: {POETORE_THEME.background};
            }}
            QScrollBar:vertical {{
                background: {POETORE_THEME.panel};
                width: 14px;
            }}
            QScrollBar::handle:vertical {{
                background: #46524F;
                min-height: 24px;
            }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                height: 0;
            }}
        """)
        self.stat_match_list.itemDoubleClicked.connect(self._add_selected_stat)
        picker_layout.addWidget(self.stat_match_list)
        self.confirm_stat_button = QPushButton("選択したスタットを追加", self.stat_picker)
        self.confirm_stat_button.clicked.connect(self._add_selected_stat)
        picker_layout.addWidget(self.confirm_stat_button)
        self.stat_picker.hide()
        layout.addWidget(self.stat_picker)

        self.stat_rows_widget = QWidget(group)
        self.stat_rows_layout = QVBoxLayout(self.stat_rows_widget)
        self.stat_rows_layout.setContentsMargins(0, 0, 0, 0)
        self.stat_rows_layout.setSpacing(6)
        layout.addWidget(self.stat_rows_widget)
        self.stat_filter_rows = {}
        return group

    def _toggle_stat_picker(self):
        visible = not self.stat_picker.isVisible()
        self.stat_picker.setVisible(visible)
        if visible:
            self.stat_search_edit.setFocus()

    def _refresh_stat_matches(self, query):
        self.stat_match_list.clear()
        for definition in search_market_stat_definitions(query, limit=100):
            type_label = self._stat_type_label(definition.stat_type)
            text = definition.text.replace("\n", " / ")
            item = QListWidgetItem(f"[{type_label}] {text}")
            item.setData(Qt.UserRole, definition)
            self.stat_match_list.addItem(item)
        if self.stat_match_list.count():
            self.stat_match_list.setCurrentRow(0)

    def _add_selected_stat(self, _item=None):
        item = self.stat_match_list.currentItem()
        if item is None:
            return
        definition = item.data(Qt.UserRole)
        if not isinstance(definition, MarketStatDefinition):
            return
        self.add_stat_filter(definition)
        self.stat_search_edit.clear()
        self.stat_picker.hide()

    @staticmethod
    def _stat_type_label(stat_type):
        return {
            "pseudo": "疑似",
            "explicit": "明示",
            "implicit": "暗黙",
            "fractured": "フラクチャー",
            "crafted": "クラフト済み",
            "enchant": "エンチャント",
            "rune": "オーグメント",
            "desecrated": "冒涜された",
            "sanctum": "Sanctum",
            "skill": "スキル",
        }.get(stat_type, stat_type)

    def add_stat_filter(self, definition):
        existing = self.stat_filter_rows.get(definition.stat_id)
        if existing is not None:
            existing[1].setChecked(True)
            return existing[0]

        row = QFrame(self.stat_rows_widget)
        row.setObjectName("poetoreMarketStatFilterRow")
        layout = QHBoxLayout(row)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(6)
        enabled = QCheckBox(row)
        enabled.setChecked(True)
        enabled.setToolTip("このスタット条件を検索に含める")
        layout.addWidget(enabled)
        kind = QLabel(self._stat_type_label(definition.stat_type), row)
        kind.setMinimumWidth(70)
        layout.addWidget(kind)
        text = QLabel(definition.text.replace("\n", " / "), row)
        text.setToolTip(definition.text)
        layout.addWidget(text, 1)
        minimum = QLineEdit(row)
        maximum = QLineEdit(row)
        minimum.setPlaceholderText("最小")
        maximum.setPlaceholderText("最大")
        minimum.setValidator(QDoubleValidator(-999999, 999999, 2, minimum))
        maximum.setValidator(QDoubleValidator(-999999, 999999, 2, maximum))
        minimum.setMaximumWidth(96)
        maximum.setMaximumWidth(96)
        layout.addWidget(minimum)
        layout.addWidget(QLabel("—", row))
        layout.addWidget(maximum)
        delete_button = QPushButton("削除", row)
        delete_button.clicked.connect(
            lambda _checked=False, stat_id=definition.stat_id:
            self._remove_stat_filter(stat_id)
        )
        layout.addWidget(delete_button)
        self.stat_rows_layout.addWidget(row)
        self.stat_filter_rows[definition.stat_id] = (
            row, enabled, minimum, maximum, definition,
        )
        return row

    def _remove_stat_filter(self, stat_id):
        values = self.stat_filter_rows.pop(stat_id, None)
        if values is None:
            return
        values[0].deleteLater()

    def _build_misc_filters(self):
        group = QGroupBox("その他", self)
        group.setObjectName("poetoreMarketMiscFilters")
        grid = self._two_column_filter_grid(group)
        range_options = {
            filter_id: (label, tip)
            for filter_id, label, tip in MISC_RANGE_FILTER_OPTIONS
        }
        option_labels = dict(MISC_OPTION_FILTER_OPTIONS)
        rows = (
            (("range", "gem_level"), ("range", "gem_sockets")),
            (("range", "area_level"), ("range", "stack_size")),
            (("option", "identified"), ("option", "fractured_item")),
            (("option", "corrupted"), ("option", "sanctified")),
            (("option", "twice_corrupted"), ("option", "mutated")),
            (("option", "veiled"), ("option", "desecrated")),
            (("option", "crafted"), ("option", "foreseeing")),
            (("option", "mirrored"), ("range", "sanctum_gold")),
            (("range", "unidentified_tier"), None),
        )
        self.misc_range_edits = {}
        self.misc_option_combos = {}
        for row, controls in enumerate(rows):
            for column, spec in enumerate(controls):
                if spec is None:
                    continue
                kind, filter_id = spec
                if kind == "range":
                    label, tip = range_options[filter_id]
                    control, minimum, maximum = self._range_control(group, label, tip)
                    self.misc_range_edits[filter_id] = (minimum, maximum)
                else:
                    control, combo = self._option_control(
                        group, option_labels[filter_id], YES_NO_OPTIONS,
                    )
                    self.misc_option_combos[filter_id] = combo
                grid.addWidget(control, row, column)
        return group

    def _build_trade_filters(self):
        group = QGroupBox("トレードフィルター", self)
        group.setObjectName("poetoreMarketTradeFilters")
        layout = QVBoxLayout(group)
        layout.setSpacing(8)

        account_control = QWidget(group)
        account_layout = QHBoxLayout(account_control)
        account_layout.setContentsMargins(0, 0, 0, 0)
        account_layout.setSpacing(6)
        account_label = QLabel("販売者アカウント", account_control)
        account_label.setMinimumWidth(174)
        account_layout.addWidget(account_label)
        self.seller_account_edit = QLineEdit(account_control)
        self.seller_account_edit.setPlaceholderText("アカウント名を入力…")
        account_layout.addWidget(self.seller_account_edit, 1)
        layout.addWidget(account_control)

        collapse_control, self.collapse_listings_combo = self._option_control(
            group,
            "アカウントごとに出品を折りたたむ",
            (("いいえ", None), ("はい", "true")),
        )
        layout.addWidget(collapse_control)
        indexed_control, self.indexed_combo = self._option_control(
            group, "掲載日時", INDEXED_OPTIONS,
        )
        layout.addWidget(indexed_control)
        sale_control, self.sale_type_combo = self._option_control(
            group, "販売タイプ", SALE_TYPE_OPTIONS,
        )
        layout.addWidget(sale_control)

        fee_control, self.gold_fee_min_edit, self.gold_fee_max_edit = (
            self._range_control(group, "ゴールド手数料", "")
        )
        layout.addWidget(fee_control)

        price_control = QWidget(group)
        price_grid = QGridLayout(price_control)
        price_grid.setContentsMargins(0, 0, 0, 0)
        price_grid.setHorizontalSpacing(6)
        price_label = QLabel("バイアウト価格", price_control)
        price_label.setMinimumWidth(174)
        price_grid.addWidget(price_label, 0, 0)
        self.buyout_currency_combo = QComboBox(price_control)
        for label, value in PRICE_CURRENCY_OPTIONS:
            self.buyout_currency_combo.addItem(label, value)
        price_grid.addWidget(self.buyout_currency_combo, 0, 1)
        self.buyout_price_min_edit = QLineEdit(price_control)
        self.buyout_price_max_edit = QLineEdit(price_control)
        self.buyout_price_min_edit.setPlaceholderText("最小")
        self.buyout_price_max_edit.setPlaceholderText("最大")
        self.buyout_price_min_edit.setValidator(
            QDoubleValidator(0, 999999, 2, self.buyout_price_min_edit)
        )
        self.buyout_price_max_edit.setValidator(
            QDoubleValidator(0, 999999, 2, self.buyout_price_max_edit)
        )
        price_grid.addWidget(self.buyout_price_min_edit, 0, 2)
        price_grid.addWidget(QLabel("—", price_control), 0, 3)
        price_grid.addWidget(self.buyout_price_max_edit, 0, 4)
        price_grid.setColumnStretch(1, 2)
        price_grid.setColumnStretch(2, 1)
        price_grid.setColumnStretch(4, 1)
        layout.addWidget(price_control)
        return group

    @staticmethod
    def _two_column_filter_grid(group):
        grid = QGridLayout(group)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        return grid

    def _option_control(self, parent, label, options):
        control = QWidget(parent)
        layout = QHBoxLayout(control)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        label_widget = QLabel(label, control)
        label_widget.setMinimumWidth(174)
        layout.addWidget(label_widget)
        combo = QComboBox(control)
        for option_label, value in options:
            combo.addItem(option_label, value)
        layout.addWidget(combo, 1)
        return control, combo

    def _range_control(self, parent, label, tip):
        control = QWidget(parent)
        control.setObjectName("poetoreMarketRangeControl")
        grid = QGridLayout(control)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(6)

        label_widget = QLabel(label, control)
        label_widget.setMinimumWidth(174)
        if tip:
            label_widget.setToolTip(tip)
        grid.addWidget(label_widget, 0, 0)

        minimum = QLineEdit(control)
        maximum = QLineEdit(control)
        minimum.setPlaceholderText("最小")
        maximum.setPlaceholderText("最大")
        minimum.setValidator(QDoubleValidator(0, 999999, 2, minimum))
        maximum.setValidator(QDoubleValidator(0, 999999, 2, maximum))
        if tip:
            minimum.setToolTip(tip)
            maximum.setToolTip(tip)
        grid.addWidget(minimum, 0, 1)
        grid.addWidget(QLabel("—", control), 0, 2)
        grid.addWidget(maximum, 0, 3)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)
        return control, minimum, maximum

    def _add_range_row(self, grid, row, label, *, integer):
        grid.addWidget(QLabel(label, grid.parentWidget()), row, 0)
        minimum = QLineEdit(grid.parentWidget())
        maximum = QLineEdit(grid.parentWidget())
        minimum.setPlaceholderText("最小")
        maximum.setPlaceholderText("最大")
        validator = QIntValidator(0, 999999, minimum) if integer else QDoubleValidator(
            0, 999999, 2, minimum,
        )
        minimum.setValidator(validator)
        maximum.setValidator(
            QIntValidator(0, 999999, maximum) if integer else QDoubleValidator(
                0, 999999, 2, maximum,
            )
        )
        grid.addWidget(minimum, row, 1)
        grid.addWidget(QLabel("—", grid.parentWidget()), row, 2)
        grid.addWidget(maximum, row, 3)
        return minimum, maximum

    def _apply_styles(self, root):
        root.setStyleSheet(root.styleSheet() + f"""
            QScrollArea#poetoreMarketFiltersScroll,
            QScrollArea#poetoreMarketFiltersScroll > QWidget > QWidget,
            QWidget#poetoreMarketFiltersPanel,
            QScrollArea#poetoreMarketResultsScroll,
            QScrollArea#poetoreMarketResultsScroll > QWidget > QWidget,
            QWidget#poetoreMarketResultCards {{
                background: {POETORE_THEME.background};
                border: none;
            }}
            QLabel {{
                color: {POETORE_THEME.text};
            }}
            QGroupBox {{
                background: {POETORE_THEME.panel};
                border: 1px solid #34403D;
                border-radius: 6px;
                margin-top: 12px;
                padding: 12px 10px 10px 10px;
                font-weight: bold;
            }}
            QGroupBox::title {{
                color: {POETORE_THEME.accent};
                subcontrol-origin: margin;
                left: 10px;
                padding: 0 4px;
            }}
            QLineEdit, QComboBox {{
                background: #202629;
                color: {POETORE_THEME.text};
                border: 1px solid #46524F;
                border-radius: 4px;
                min-height: 30px;
                padding: 0 8px;
            }}
            QPushButton {{
                background: #263230;
                color: {POETORE_THEME.text};
                border: 1px solid #4B5B57;
                border-radius: 4px;
                min-height: 30px;
                padding: 0 14px;
            }}
            QPushButton#poetoreMarketSearch {{
                background: #174A43;
                border-color: {POETORE_THEME.accent};
                font-weight: bold;
            }}
            QFrame#poetoreMarketResultCard {{
                background: {POETORE_THEME.panel};
                border: 1px solid #34403D;
                border-radius: 6px;
            }}
        """)

    @staticmethod
    def _number(edit):
        text = edit.text().strip()
        if not text:
            return None
        value = float(text)
        return int(value) if value.is_integer() else value

    def selected_league(self):
        return str(self.league_combo.currentData() or self.league_combo.currentText()).strip()

    def current_search_criteria(self):
        sort_value = str(self.sort_combo.currentData() or "price:asc")
        sort_key, sort_direction = sort_value.split(":", 1)
        return MarketSearchCriteria(
            item_type=self.item_type_edit.text(),
            status=str(self.status_combo.currentData() or "securable"),
            category=self.category_combo.currentData(),
            rarity=self.rarity_combo.currentData(),
            item_level_min=self._number(self.item_level_min_edit),
            item_level_max=self._number(self.item_level_max_edit),
            quality_min=self._number(self.quality_min_edit),
            quality_max=self._number(self.quality_max_edit),
            equipment_filters=tuple(
                MarketRangeFilter(
                    filter_id,
                    self._number(minimum),
                    self._number(maximum),
                )
                for filter_id, (minimum, maximum)
                in self.equipment_range_edits.items()
            ),
            requirement_filters=tuple(
                MarketRangeFilter(
                    filter_id,
                    self._number(minimum),
                    self._number(maximum),
                )
                for filter_id, (minimum, maximum)
                in self.requirement_range_edits.items()
            ),
            misc_range_filters=tuple(
                MarketRangeFilter(
                    filter_id,
                    self._number(minimum),
                    self._number(maximum),
                )
                for filter_id, (minimum, maximum)
                in self.misc_range_edits.items()
            ),
            misc_option_filters=tuple(
                MarketOptionFilter(filter_id, combo.currentData())
                for filter_id, combo in self.misc_option_combos.items()
            ),
            seller_account=self.seller_account_edit.text(),
            collapse_listings=self.collapse_listings_combo.currentData() == "true",
            indexed=self.indexed_combo.currentData(),
            sale_type=self.sale_type_combo.currentData(),
            gold_fee_min=self._number(self.gold_fee_min_edit),
            gold_fee_max=self._number(self.gold_fee_max_edit),
            buyout_price_min=self._number(self.buyout_price_min_edit),
            buyout_price_max=self._number(self.buyout_price_max_edit),
            buyout_currency=self.buyout_currency_combo.currentData(),
            stat_filters=tuple(
                MarketStatFilter(
                    stat_id,
                    self._number(minimum),
                    self._number(maximum),
                    enabled.isChecked(),
                )
                for stat_id, (
                    _row, enabled, minimum, maximum, _definition,
                ) in self.stat_filter_rows.items()
            ),
            sort_key=str(sort_key),
            sort_direction=str(sort_direction),
        )

    def current_search_payload(self):
        return build_market_search_payload(self.current_search_criteria())

    def clear_filters(self):
        if self._active_search_cancel_event is not None:
            self._active_search_cancel_event.set()
            self._active_search_cancel_event = None
        self._search_generation += 1
        self.item_type_edit.clear()
        self.category_combo.setCurrentIndex(0)
        self.rarity_combo.setCurrentIndex(0)
        self.status_combo.setCurrentIndex(self.status_combo.findData("securable"))
        self.sort_combo.blockSignals(True)
        self.sort_combo.setCurrentIndex(0)
        self.sort_combo.blockSignals(False)
        for edit in (
            self.item_level_min_edit, self.item_level_max_edit,
            self.quality_min_edit, self.quality_max_edit,
        ):
            edit.clear()
        for minimum, maximum in self.equipment_range_edits.values():
            minimum.clear()
            maximum.clear()
        for minimum, maximum in self.requirement_range_edits.values():
            minimum.clear()
            maximum.clear()
        for minimum, maximum in self.misc_range_edits.values():
            minimum.clear()
            maximum.clear()
        for combo in self.misc_option_combos.values():
            combo.setCurrentIndex(0)
        self.seller_account_edit.clear()
        self.collapse_listings_combo.setCurrentIndex(0)
        self.indexed_combo.setCurrentIndex(0)
        self.sale_type_combo.setCurrentIndex(0)
        self.gold_fee_min_edit.clear()
        self.gold_fee_max_edit.clear()
        self.buyout_currency_combo.setCurrentIndex(0)
        self.buyout_price_min_edit.clear()
        self.buyout_price_max_edit.clear()
        for stat_id in tuple(self.stat_filter_rows):
            self._remove_stat_filter(stat_id)
        self.stat_search_edit.clear()
        self.stat_picker.hide()
        self._clear_result_cards()
        self._reset_market_result_state()
        self._last_search_request = None
        self.retry_button.hide()
        self.results_scroll.hide()
        self.filters_scroll.setMaximumHeight(16777215)
        self.result_status_label.setText("検索条件を指定してください")

    def _toggle_filters(self):
        visible = self.filters_scroll.isHidden()
        self.filters_scroll.setVisible(visible)
        self.filter_toggle_button.setText(
            "フィルターを隠す" if visible else "フィルターを表示"
        )

    def _emit_search_request(self):
        payload = self.current_search_payload()
        self._last_search_request = (self.selected_league(), payload)
        self.retry_button.hide()
        self.result_status_label.setText("検索を開始しました")
        self.search_requested.emit(self.selected_league(), payload)

    def _on_sort_changed(self, _index):
        if self._last_search_request is not None:
            self._emit_search_request()

    def _retry_last_search(self):
        if self._last_search_request is None:
            return
        league, payload = self._last_search_request
        self.retry_button.hide()
        self.result_status_label.setText("再試行しています…")
        self.search_requested.emit(league, payload)

    def _start_search(self, league, payload):
        if self._active_search_cancel_event is not None:
            self._active_search_cancel_event.set()
        self._search_generation += 1
        generation = self._search_generation
        cancel_event = threading.Event()
        self._active_search_cancel_event = cancel_event
        self._last_search_request = (league, payload)
        self.retry_button.hide()
        self._reset_market_result_state()
        self._clear_result_cards()
        self.results_scroll.hide()
        self.search_button.setText("再検索")
        self.result_status_label.setText("検索中…")

        def run():
            try:
                page = self._search_executor(
                    league, payload, cancelled=cancel_event.is_set,
                )
            except TradeSearchCancelled:
                return
            except Exception as exc:  # noqa: BLE001 - worker errors belong in the UI.
                self._market_signals.failed.emit(generation, str(exc))
                return
            self._market_signals.succeeded.emit(generation, page)

        threading.Thread(target=run, daemon=True).start()

    def _show_search_success(self, generation, page):
        if generation != self._search_generation:
            return
        self._active_search_cancel_event = None
        self.search_button.setText("検索")
        self.retry_button.hide()
        self._render_search_page(page)

    def _show_search_error(self, generation, message):
        if generation != self._search_generation:
            return
        self._active_search_cancel_event = None
        self.search_button.setText("検索")
        normalized = str(message)
        if any(value in normalized.casefold() for value in (
            "通信間隔", "rate limit", "429",
        )):
            prefix = "API制限中"
        else:
            prefix = "検索に失敗しました"
        self.result_status_label.setText(f"{prefix}: {normalized}")
        self.retry_button.setVisible(self._last_search_request is not None)
        self._update_pagination_controls()

    def _clear_result_cards(self):
        self._result_render_generation += 1
        self._market_icon_labels.clear()
        while self.result_cards_layout.count() > 1:
            item = self.result_cards_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()

    def _reset_market_result_state(self):
        self._market_query_id = ""
        self._market_result_ids = ()
        self._market_total = 0
        self._market_page_offset = 0
        self._market_web_url = ""
        self.pagination_widget.hide()

    def _update_pagination_controls(self):
        result_count = len(self._market_result_ids)
        if result_count <= self._page_size:
            self.pagination_widget.hide()
            return
        page_count = (result_count + self._page_size - 1) // self._page_size
        current_page = self._market_page_offset // self._page_size + 1
        busy = self._active_search_cancel_event is not None
        self.page_label.setText(f"{current_page} / {page_count}ページ")
        self.previous_page_button.setEnabled(
            not busy and self._market_page_offset > 0
        )
        self.next_page_button.setEnabled(
            not busy and self._market_page_offset + self._page_size < result_count
        )
        self.pagination_widget.show()

    def _load_previous_result_page(self):
        self._load_result_page(max(0, self._market_page_offset - self._page_size))

    def _load_next_result_page(self):
        self._load_result_page(self._market_page_offset + self._page_size)

    def _load_result_page(self, offset):
        if self._page_executor is None or not self._market_query_id:
            return
        offset = int(offset)
        if offset < 0 or offset >= len(self._market_result_ids):
            return
        if self._active_search_cancel_event is not None:
            self._active_search_cancel_event.set()
        self._search_generation += 1
        generation = self._search_generation
        cancel_event = threading.Event()
        self._active_search_cancel_event = cancel_event
        query_id = self._market_query_id
        result_ids = self._market_result_ids
        total = self._market_total
        web_url = self._market_web_url
        self.result_status_label.setText(
            f"{offset + 1}〜{min(offset + self._page_size, len(result_ids))}件を読み込み中…"
        )
        self._update_pagination_controls()

        def run():
            try:
                page = dict(self._page_executor(
                    query_id, result_ids, offset=offset, limit=self._page_size,
                    cancelled=cancel_event.is_set,
                ))
            except TradeSearchCancelled:
                return
            except Exception as exc:  # noqa: BLE001 - worker errors belong in the UI.
                self._market_signals.failed.emit(generation, str(exc))
                return
            page["total"] = total
            page["web_url"] = web_url
            self._market_signals.succeeded.emit(generation, page)

        threading.Thread(target=run, daemon=True).start()

    @staticmethod
    def _price_text(listing):
        price = listing.get("price") or {}
        amount = price.get("amount")
        currency = str(price.get("currency", "")).strip()
        if amount is None or not currency:
            return "価格指定なし"
        numeric = float(amount)
        formatted = str(int(numeric)) if numeric.is_integer() else f"{numeric:g}"
        return f"{formatted} {currency}"

    @staticmethod
    def _display_trade_text(value):
        text = str(value or "").strip()
        return re.sub(r"\[(?:[^\]|]+\|)?([^\]]+)\]", r"\1", text)

    @staticmethod
    def _metric_text(value):
        numeric = float(value)
        return str(int(numeric)) if numeric.is_integer() else f"{numeric:g}"

    @staticmethod
    def _indexed_text(value, *, now=None):
        text = str(value or "").strip()
        if not text:
            return ""
        try:
            indexed = datetime.fromisoformat(text.replace("Z", "+00:00"))
            if indexed.tzinfo is None:
                indexed = indexed.replace(tzinfo=timezone.utc)
        except ValueError:
            return text
        current = now or datetime.now(timezone.utc)
        seconds = max(0, int((current.astimezone(timezone.utc) - indexed).total_seconds()))
        if seconds < 60:
            return "たった今"
        if seconds < 3600:
            return f"{seconds // 60}分前"
        if seconds < 86400:
            return f"{seconds // 3600}時間前"
        if seconds < 7 * 86400:
            return f"{seconds // 86400}日前"
        return indexed.astimezone().strftime("%Y/%m/%d %H:%M")

    @staticmethod
    def _item_title_color(item):
        rarity = str(item.get("rarity", "")).strip().casefold()
        if rarity in TRADE_ITEM_COLORS:
            return TRADE_ITEM_COLORS[rarity]
        try:
            frame_type = int(item.get("frameType"))
        except (TypeError, ValueError):
            frame_type = -1
        return TRADE_FRAME_COLORS.get(frame_type, POETORE_THEME.accent)

    @classmethod
    def _mod_display(cls, value):
        if not isinstance(value, dict):
            return cls._display_trade_text(value), "", ""
        description = cls._display_trade_text(value.get("description"))
        tiers = []
        names = []
        for mod in value.get("mods") or ():
            tier = str(mod.get("tier", "")).strip()
            name = cls._display_trade_text(mod.get("name"))
            if tier and tier not in tiers:
                tiers.append(tier)
            if name and name not in names:
                names.append(name)
        return description, " + ".join(tiers), " / ".join(names)

    @staticmethod
    def _add_colored_line(
        layout, text, *, color, object_name="", bold=False, tooltip="",
    ):
        label = QLabel(str(text), layout.parentWidget())
        if object_name:
            label.setObjectName(object_name)
        weight = "font-weight: bold;" if bold else ""
        label.setStyleSheet(f"color: {color}; {weight}")
        label.setWordWrap(True)
        label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        if tooltip:
            label.setToolTip(tooltip)
        layout.addWidget(label)
        return label

    @classmethod
    def _add_mod_line(cls, layout, value, kind):
        text, tiers, names = cls._mod_display(value)
        if not text and not tiers:
            return
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        color = TRADE_MOD_COLORS.get(kind, POETORE_THEME.text)
        text_label = QLabel(text or "—", layout.parentWidget())
        text_label.setObjectName(
            "poetoreMarketMod" + kind[:1].upper() + kind[1:]
        )
        text_label.setStyleSheet(f"color: {color};")
        text_label.setWordWrap(True)
        text_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        if names:
            text_label.setToolTip(names)
        row.addWidget(text_label, 1)
        if tiers:
            tier_label = QLabel(tiers, layout.parentWidget())
            tier_label.setObjectName("poetoreMarketModTier")
            tier_label.setStyleSheet(f"color: {color}; font-weight: bold;")
            tier_label.setAlignment(Qt.AlignRight | Qt.AlignTop)
            if names:
                tier_label.setToolTip(names)
            row.addWidget(tier_label)
        layout.addLayout(row)

    def _ensure_market_icon_cache(self):
        if self._icon_cache is None:
            self._icon_cache = ExchangeIconCache()
        return self._icon_cache

    def _shutdown_market_icon_cache(self, *_args):
        self._market_closed = True
        if self._icon_cache is not None and self._owns_icon_cache:
            self._icon_cache.close(wait=False)

    def _request_market_icon(self, label, icon_url):
        icon_url = str(icon_url or "").strip()
        if not icon_url:
            label.setText("画像なし")
            return
        generation = self._result_render_generation
        label.setProperty("iconUrl", icon_url)
        label.setProperty("renderGeneration", generation)
        self._market_icon_labels.setdefault((generation, icon_url), []).append(label)
        future = self._ensure_market_icon_cache().request("remote", icon_url)

        def finished(completed):
            if self._market_closed:
                return
            try:
                result = completed.result()
            except Exception:  # noqa: BLE001 - image failure keeps the card usable.
                return
            self._market_signals.icon_loaded.emit(generation, icon_url, result)

        future.add_done_callback(finished)

    def _apply_market_icon(self, generation, icon_url, result):
        labels = self._market_icon_labels.pop((generation, icon_url), ())
        if generation != self._result_render_generation:
            return
        if getattr(result, "is_placeholder", False):
            for label in labels:
                try:
                    label.setText("画像なし")
                except RuntimeError:
                    continue
            return
        try:
            image_data = result.path.read_bytes()
        except (AttributeError, OSError):
            return
        pixmap = QPixmap()
        if not pixmap.loadFromData(image_data):
            return
        scaled = pixmap.scaled(
            MARKET_ITEM_IMAGE_WIDTH - 16,
            MARKET_ITEM_IMAGE_HEIGHT - 16,
            Qt.KeepAspectRatio,
            Qt.SmoothTransformation,
        )
        for label in labels:
            try:
                if (
                    label.property("iconUrl") != icon_url
                    or label.property("renderGeneration") != generation
                ):
                    continue
                label.clear()
                label.setPixmap(scaled)
            except RuntimeError:
                continue

    def _render_search_page(self, page):
        self._clear_result_cards()
        rows = tuple(page.get("rows", ()))
        total = int(page.get("total", len(rows)) or 0)
        self._market_query_id = str(page.get("query_id", self._market_query_id))
        self._market_result_ids = tuple(
            page.get("result_ids", self._market_result_ids)
        )
        self._market_total = total
        self._market_page_offset = int(page.get("offset", 0) or 0)
        self._market_web_url = str(page.get("web_url", self._market_web_url))
        if total == 0:
            self.result_status_label.setText("条件に一致するアイテムはありません")
            self.pagination_widget.hide()
            self.results_scroll.hide()
            self.filters_scroll.setMaximumHeight(16777215)
            return
        result_scope = f"{total}件が条件一致"
        if self._market_result_ids and total > len(self._market_result_ids):
            result_scope += f"／上位{len(self._market_result_ids)}件を取得"
        if rows:
            first = self._market_page_offset + 1
            last = self._market_page_offset + len(rows)
            status = f"{first}〜{last}件を表示中（{result_scope}）"
        else:
            status = f"0件を表示中（{result_scope}）"
        self.result_status_label.setText(status)
        web_url = str(page.get("web_url", ""))
        for row in rows:
            self.result_cards_layout.insertWidget(
                self.result_cards_layout.count() - 1,
                self._build_result_card(row, web_url),
            )
        self.filters_scroll.setMaximumHeight(360)
        self.results_scroll.show()
        self._update_pagination_controls()

    def _build_result_card(self, row, web_url):
        listing = row.get("listing") or {}
        item = row.get("item") or {}
        card = QFrame(self.result_cards_widget)
        card.setObjectName("poetoreMarketResultCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(16)

        image_label = QLabel("画像を読み込み中…", card)
        image_label.setObjectName("poetoreMarketItemImage")
        image_label.setMinimumSize(
            MARKET_ITEM_IMAGE_WIDTH, MARKET_ITEM_IMAGE_HEIGHT,
        )
        image_label.setMaximumWidth(MARKET_ITEM_IMAGE_WIDTH)
        image_label.setAlignment(Qt.AlignCenter)
        image_label.setStyleSheet(
            f"color: {POETORE_THEME.muted_text}; background: #101315;"
            "border: 1px solid #2A3331; border-radius: 4px; padding: 6px;"
        )
        image_label.setToolTip(
            f"アイテム画像（{item.get('w', '?')}×{item.get('h', '?')}マス）"
        )
        body.addWidget(image_label, 0, Qt.AlignTop)

        detail_widget = QWidget(card)
        detail_widget.setObjectName("poetoreMarketItemDetails")
        details_layout = QVBoxLayout(detail_widget)
        details_layout.setContentsMargins(0, 0, 0, 0)
        details_layout.setSpacing(3)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(16)
        heading = QVBoxLayout()
        heading.setContentsMargins(0, 0, 0, 0)
        heading.setSpacing(1)

        name = str(item.get("name", "")).strip()
        type_line = str(item.get("typeLine") or item.get("baseType") or "").strip()
        title = name or type_line or "名称不明"
        title_label = QLabel(title, detail_widget)
        title_label.setObjectName("poetoreMarketItemName")
        title_label.setStyleSheet(
            f"color: {self._item_title_color(item)};"
            "font-weight: bold; font-size: 14px;"
        )
        title_label.setWordWrap(True)
        title_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        heading.addWidget(title_label)
        if type_line and type_line != title:
            type_label = QLabel(type_line, detail_widget)
            type_label.setObjectName("poetoreMarketItemTypeLine")
            type_label.setStyleSheet(f"color: {TRADE_ITEM_COLORS['normal']};")
            type_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
            heading.addWidget(type_label)
        header.addLayout(heading, 1)

        metrics_layout = QVBoxLayout()
        metrics_layout.setContentsMargins(0, 0, 0, 0)
        metrics_layout.setSpacing(1)
        extended = item.get("extended") or {}
        for key, label in (
            ("dps", "DPS"), ("pdps", "物理DPS"), ("edps", "元素DPS"),
            ("ar", "アーマー"), ("ev", "回避力"),
            ("es", "エナジーシールド"),
        ):
            value = extended.get(key)
            if value in (None, 0, 0.0):
                continue
            metric = QLabel(f"{label}: {self._metric_text(value)}", detail_widget)
            metric.setObjectName("poetoreMarketMetric")
            metric.setStyleSheet(f"color: {POETORE_THEME.text};")
            metric.setAlignment(Qt.AlignRight)
            metrics_layout.addWidget(metric)
        header.addLayout(metrics_layout)
        details_layout.addLayout(header)

        if item.get("ilvl") is not None:
            self._add_colored_line(
                details_layout, f"アイテムレベル: {item['ilvl']}",
                color=POETORE_THEME.text,
                object_name="poetoreMarketItemLevel",
            )
        stack_size = item.get("stackSize")
        max_stack_size = item.get("maxStackSize")
        if stack_size is not None and max_stack_size is not None:
            stack_text = f"スタック: {int(stack_size):,} / {int(max_stack_size):,}"
        elif stack_size is not None and int(stack_size) > 1:
            stack_text = f"スタック: {int(stack_size):,}"
        else:
            stack_text = ""
        if stack_text:
            self._add_colored_line(
                details_layout, stack_text, color=POETORE_THEME.text,
                object_name="poetoreMarketStackSize",
            )
        item_details = tuple(item.get("properties", ())) + tuple(
            item.get("requirements", ())
        )
        for prop in item_details:
            property_name = self._display_trade_text(prop.get("name"))
            raw_values = tuple(value for value in prop.get("values", ()) if value)
            values = ", ".join(
                self._display_trade_text(value[0]) for value in raw_values
            )
            text = (
                f"{property_name}: {values}" if property_name and values
                else property_name or values
            )
            if not text:
                continue
            modified = any(
                len(value) > 1 and value[1] not in (None, 0, "0")
                for value in raw_values
            )
            self._add_colored_line(
                details_layout, text,
                color=TRADE_ITEM_COLORS["magic"] if modified else POETORE_THEME.text,
                object_name="poetoreMarketProperty",
            )
        for key, kind in (
            ("enchantMods", "enchant"), ("implicitMods", "implicit"),
            ("explicitMods", "explicit"), ("craftedMods", "crafted"),
            ("fracturedMods", "fractured"), ("runeMods", "rune"),
            ("desecratedMods", "desecrated"),
            ("sanctifiedMods", "sanctified"),
        ):
            for value in item.get(key, ()):
                self._add_mod_line(details_layout, value, kind)
        if item.get("corrupted"):
            self._add_colored_line(
                details_layout, "コラプト状態", color=TRADE_CORRUPTED_COLOR,
                object_name="poetoreMarketCorrupted", bold=True,
            )

        details_layout.addStretch()
        body.addWidget(detail_widget, 1)
        layout.addLayout(body)
        self._request_market_icon(image_label, item.get("icon"))

        footer = QHBoxLayout()
        price_label = QLabel(self._price_text(listing), card)
        price_label.setStyleSheet("font-weight: bold;")
        footer.addWidget(price_label)
        fee = listing.get("fee")
        if fee is not None:
            footer.addWidget(QLabel(f"ゴールド手数料: {int(fee):,}", card))
        account = str((listing.get("account") or {}).get("name", "")).strip()
        if account:
            footer.addWidget(QLabel(f"販売者: {account}", card))
        indexed = str(listing.get("indexed", "")).strip()
        if indexed:
            indexed_label = QLabel(f"掲載: {self._indexed_text(indexed)}", card)
            indexed_label.setToolTip(f"掲載日時: {indexed}")
            footer.addWidget(indexed_label)
        footer.addStretch()
        whisper = str(listing.get("whisper", "")).strip()
        if whisper:
            whisper_button = QPushButton("Whisperをコピー", card)
            whisper_button.setObjectName("poetoreMarketCopyWhisper")
            whisper_button.setToolTip(
                "公式Trade2が生成した取引メッセージをコピーします。"
                "ゲーム内チャットへの貼り付けと送信は手動で行ってください。"
            )
            whisper_button.clicked.connect(
                lambda _checked=False, text=whisper: self._copy_trade_whisper(text)
            )
            footer.addWidget(whisper_button)
        if web_url:
            instant_buyout = listing.get("fee") is not None
            if instant_buyout:
                action_button = QPushButton("隠れ家に移動する", card)
                action_button.setObjectName("poetoreMarketTravelToHideout")
                action_button.setToolTip(
                    "ユーザーのクリック1回につき、対象出品への移動を1回リクエストします。"
                )
                listing_id = str(row.get("id", ""))
                search_request = self._last_search_request
                league = search_request[0] if search_request else ""
                payload = search_request[1] if search_request else {}
                action_button.clicked.connect(
                    lambda _checked=False, lid=listing_id, lg=league,
                    data=payload, url=web_url:
                    self._request_hideout(lid, lg, data, url)
                )
                footer.addWidget(action_button)
            else:
                open_button = QPushButton("公式サイトで開く", card)
                open_button.setObjectName("poetoreMarketOpenOfficialTrade")
                open_button.clicked.connect(
                    lambda _checked=False, url=web_url:
                    QDesktopServices.openUrl(QUrl(url))
                )
                footer.addWidget(open_button)
        layout.addLayout(footer)
        return card

    def _request_hideout(self, listing_id, league, payload, web_url):
        if self._trade_session is None:
            try:
                if is_webview2_login_poc_available():
                    from src.poetore.poe2.webview2_trade_session import (
                        WebView2TradeSession,
                    )
                    self._trade_session = WebView2TradeSession(self)
                else:
                    from src.poetore.poe2.trade_session import Poe2TradeSession
                    self._trade_session = Poe2TradeSession(self)
            except Exception:
                self.result_status_label.setText(
                    "内蔵ブラウザを起動できないため、公式サイトを開きました"
                )
                QDesktopServices.openUrl(QUrl(web_url))
                return
        self._connect_trade_session()
        self._trade_session.request_hideout(listing_id, league, payload, web_url)

    def _connect_trade_session(self):
        if self._trade_session is None or self._trade_session_connected:
            return
        self._trade_session.status_changed.connect(self._set_trade_status)
        if hasattr(self._trade_session, "browser_requested"):
            self._trade_session.browser_requested.connect(self._show_trade_browser)
        if hasattr(self._trade_session, "action_succeeded"):
            self._trade_session.action_succeeded.connect(self._hide_trade_browser)
        self._trade_session_connected = True

    def _show_trade_browser(self, _url=""):
        """Show the official site inside Market, matching EE2's browser flow."""
        if self._trade_session is None:
            return
        if self.trade_browser_panel is None:
            panel = QWidget(self.market_stack)
            panel.setObjectName("poetoreMarketTradeBrowserPanel")
            panel.setStyleSheet(
                f"background: {POETORE_THEME.background}; color: {POETORE_THEME.text};"
            )
            panel_layout = QVBoxLayout(panel)
            panel_layout.setContentsMargins(12, 12, 12, 12)
            panel_layout.setSpacing(8)

            controls = QHBoxLayout()
            message = QLabel(
                "公式サイトへログイン後、移動を実行してください。", panel
            )
            controls.addWidget(message, 1)
            self.trade_browser_reload_button = QPushButton("ページ更新", panel)
            self.trade_browser_reload_button.setObjectName(
                "poetoreMarketTradeBrowserReload"
            )
            self.trade_browser_reload_button.clicked.connect(
                self._trade_session.reload_browser
            )
            controls.addWidget(self.trade_browser_reload_button)
            self.trade_browser_diagnostic_button = QPushButton(
                "状況をコピー", panel
            )
            self.trade_browser_diagnostic_button.setObjectName(
                "poetoreMarketTradeBrowserDiagnostic"
            )
            self.trade_browser_diagnostic_button.clicked.connect(
                self._copy_trade_diagnostics
            )
            controls.addWidget(self.trade_browser_diagnostic_button)
            if is_webview2_login_poc_available():
                self.trade_browser_webview2_button = QPushButton(
                    "WebView2ログインを試す", panel
                )
                self.trade_browser_webview2_button.setObjectName(
                    "poetoreMarketTradeBrowserWebView2Poc"
                )
                self.trade_browser_webview2_button.clicked.connect(
                    self._launch_webview2_login_poc
                )
                controls.addWidget(self.trade_browser_webview2_button)
            self.trade_browser_retry_button = QPushButton(
                "ログイン後に移動を実行", panel
            )
            self.trade_browser_retry_button.clicked.connect(
                self._trade_session.retry_pending_action
            )
            controls.addWidget(self.trade_browser_retry_button)
            back_button = QPushButton("検索結果に戻る", panel)
            back_button.setObjectName("poetoreMarketTradeBrowserBack")
            back_button.clicked.connect(self._hide_trade_browser)
            controls.addWidget(back_button)
            panel_layout.addLayout(controls)
            panel_layout.addWidget(self._trade_session.browser_view, 1)

            self.trade_browser_panel = panel
            self.market_stack.addWidget(panel)
        self.setWindowTitle("公式サイトへログイン")
        self.market_stack.setCurrentWidget(self.trade_browser_panel)

    def _hide_trade_browser(self):
        self.setWindowTitle("条件を指定して検索")
        self.market_stack.setCurrentWidget(self.market_root)

    def _copy_trade_whisper(self, whisper):
        """Copy the official Trade2 whisper without editing or auto-sending it."""
        QGuiApplication.clipboard().setText(str(whisper))
        self.result_status_label.setText(
            "取引メッセージをコピーしました。ゲーム内チャットへ貼り付けて送信してください"
        )

    def _set_trade_status(self, message):
        self.result_status_label.setText(str(message))
        if self._trade_session is not None and hasattr(
            self._trade_session, "diagnostic_text"
        ):
            self.trade_diagnostic_button.show()

    def _copy_trade_diagnostics(self):
        if self._trade_session is None or not hasattr(
            self._trade_session, "diagnostic_text"
        ):
            self.result_status_label.setText("共有できる診断情報がありません")
            return
        QGuiApplication.clipboard().setText(self._trade_session.diagnostic_text())
        self.result_status_label.setText(
            "診断情報をコピーしました。このまま貼り付けて共有できます"
        )

    def _launch_webview2_login_poc(self):
        try:
            launch_webview2_login_poc()
        except OSError as error:
            self.result_status_label.setText(
                f"WebView2ログイン検証を起動できませんでした: {error}"
            )
            return
        self.result_status_label.setText(
            "WebView2ログイン検証を起動しました。別ウィンドウで操作してください"
        )

    def closeEvent(self, event):
        if self._active_search_cancel_event is not None:
            self._active_search_cancel_event.set()
        if self._trade_session is not None and hasattr(
            self._trade_session, "hide_browser"
        ):
            self._trade_session.hide_browser()
        self._hide_trade_browser()
        super().closeEvent(event)
