"""PoE2 Market検索の専用ウィンドウ。"""

import threading

from PySide6.QtCore import QObject, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QDoubleValidator, QIntValidator
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from src.poetore.poe2.market import (
    CATEGORY_OPTIONS,
    EQUIPMENT_FILTER_OPTIONS,
    RARITY_OPTIONS,
    STATUS_OPTIONS,
    MarketRangeFilter,
    MarketSearchCriteria,
    build_market_search_payload,
)
from src.poetore.poe2.trade import (
    FALLBACK_LEAGUES,
    default_pc_league,
    search_market_page,
)
from src.poetore.trade import TradeSearchCancelled
from src.ui.app_theme import POETORE_THEME


class _MarketSignals(QObject):
    succeeded = Signal(int, object)
    failed = Signal(int, str)


class PoetoreMarketWindow(QMainWindow):
    """条件指定検索を収容する、リサイズ可能な非モーダル画面。"""

    search_requested = Signal(str, dict)

    def __init__(
        self, parent=None, *, leagues=None, selected_league=None,
        search_executor=search_market_page,
    ):
        super().__init__(parent, Qt.Window)
        self._search_executor = search_executor
        self._search_generation = 0
        self._active_search_cancel_event = None
        self._market_signals = _MarketSignals(self)
        self._market_signals.succeeded.connect(self._show_search_success)
        self._market_signals.failed.connect(self._show_search_error)
        if search_executor is not None:
            self.search_requested.connect(self._start_search)
        self.setObjectName("poetoreMarketWindow")
        self.setWindowTitle("条件を指定して検索")
        self.setMinimumSize(900, 640)
        self.resize(1180, 800)

        root = QWidget(self)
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
        filters_layout.addWidget(self._build_equipment_filters())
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

        self.result_status_label = QLabel("検索条件を指定してください", root)
        self.result_status_label.setObjectName("poetoreMarketResultStatus")
        self.result_status_label.setStyleSheet(f"color: {POETORE_THEME.muted_text};")
        layout.addWidget(self.result_status_label)

        self._apply_styles(root)
        self.setCentralWidget(root)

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
        )

    def current_search_payload(self):
        return build_market_search_payload(self.current_search_criteria())

    def clear_filters(self):
        self.item_type_edit.clear()
        self.category_combo.setCurrentIndex(0)
        self.rarity_combo.setCurrentIndex(0)
        self.status_combo.setCurrentIndex(self.status_combo.findData("securable"))
        for edit in (
            self.item_level_min_edit, self.item_level_max_edit,
            self.quality_min_edit, self.quality_max_edit,
        ):
            edit.clear()
        for minimum, maximum in self.equipment_range_edits.values():
            minimum.clear()
            maximum.clear()
        self._clear_result_cards()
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
        self.result_status_label.setText("検索を開始しました")
        self.search_requested.emit(self.selected_league(), payload)

    def _start_search(self, league, payload):
        if self._active_search_cancel_event is not None:
            self._active_search_cancel_event.set()
        self._search_generation += 1
        generation = self._search_generation
        cancel_event = threading.Event()
        self._active_search_cancel_event = cancel_event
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
        self._render_search_page(page)

    def _show_search_error(self, generation, message):
        if generation != self._search_generation:
            return
        self._active_search_cancel_event = None
        self.search_button.setText("検索")
        self.result_status_label.setText(f"検索に失敗しました: {message}")

    def _clear_result_cards(self):
        while self.result_cards_layout.count() > 1:
            item = self.result_cards_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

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

    def _render_search_page(self, page):
        self._clear_result_cards()
        rows = tuple(page.get("rows", ()))
        total = int(page.get("total", len(rows)) or 0)
        self.result_status_label.setText(
            f"{len(rows)}件を表示中（{total}件が条件一致）"
        )
        web_url = str(page.get("web_url", ""))
        for row in rows:
            self.result_cards_layout.insertWidget(
                self.result_cards_layout.count() - 1,
                self._build_result_card(row, web_url),
            )
        self.filters_scroll.setMaximumHeight(360)
        self.results_scroll.show()

    def _build_result_card(self, row, web_url):
        listing = row.get("listing") or {}
        item = row.get("item") or {}
        card = QFrame(self.result_cards_widget)
        card.setObjectName("poetoreMarketResultCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(5)

        name = str(item.get("name", "")).strip()
        type_line = str(item.get("typeLine") or item.get("baseType") or "").strip()
        title = " ".join(value for value in (name, type_line) if value) or "名称不明"
        title_label = QLabel(title, card)
        title_label.setStyleSheet(
            f"color: {POETORE_THEME.accent}; font-weight: bold; font-size: 14px;"
        )
        layout.addWidget(title_label)

        details = []
        if item.get("ilvl") is not None:
            details.append(f"アイテムレベル: {item['ilvl']}")
        for prop in tuple(item.get("properties", ())) + tuple(item.get("requirements", ())):
            name = str(prop.get("name", "")).strip()
            values = ", ".join(
                str(value[0]) for value in prop.get("values", ()) if value
            )
            if name and values:
                details.append(f"{name}: {values}")
            elif name:
                details.append(name)
            elif values:
                details.append(values)
        for key in ("enchantMods", "implicitMods", "explicitMods", "runeMods"):
            details.extend(str(value) for value in item.get(key, ()))
        if item.get("corrupted"):
            details.append("コラプト状態")
        if details:
            detail_label = QLabel("\n".join(details), card)
            detail_label.setWordWrap(True)
            detail_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
            layout.addWidget(detail_label)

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
            footer.addWidget(QLabel(f"掲載: {indexed}", card))
        footer.addStretch()
        if web_url:
            open_button = QPushButton("公式サイトで開く", card)
            open_button.clicked.connect(
                lambda _checked=False, url=web_url: QDesktopServices.openUrl(QUrl(url))
            )
            footer.addWidget(open_button)
        layout.addLayout(footer)
        return card

    def closeEvent(self, event):
        if self._active_search_cancel_event is not None:
            self._active_search_cancel_event.set()
        super().closeEvent(event)
