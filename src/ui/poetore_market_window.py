"""PoE2 Market検索の専用ウィンドウ。"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QDoubleValidator, QIntValidator
from PySide6.QtWidgets import (
    QComboBox,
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
    RARITY_OPTIONS,
    STATUS_OPTIONS,
    MarketSearchCriteria,
    build_market_search_payload,
)
from src.poetore.poe2.trade import FALLBACK_LEAGUES, default_pc_league
from src.ui.app_theme import POETORE_THEME


class PoetoreMarketWindow(QMainWindow):
    """条件指定検索を収容する、リサイズ可能な非モーダル画面。"""

    search_requested = Signal(str, dict)

    def __init__(self, parent=None, *, leagues=None, selected_league=None):
        super().__init__(parent, Qt.Window)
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
        self.pdps_min_edit, self.pdps_max_edit = self._add_range_row(
            grid, 0, "物理DPS", integer=False,
        )
        return group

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
            QWidget#poetoreMarketFiltersPanel {{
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
            pdps_min=self._number(self.pdps_min_edit),
            pdps_max=self._number(self.pdps_max_edit),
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
            self.pdps_min_edit, self.pdps_max_edit,
        ):
            edit.clear()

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
