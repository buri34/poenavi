"""PoE2 Market検索の専用ウィンドウ。"""

import re
import threading
from datetime import datetime, timezone

from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QDoubleValidator,
    QGuiApplication,
    QIcon,
    QIntValidator,
    QPainter,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialogButtonBox,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from src.poetore.exchange_icon_cache import ExchangeIconCache
from src.poetore.poe2.market import (
    CATEGORY_OPTIONS,
    ENDGAME_RANGE_FILTER_OPTIONS,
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
    ULTIMATUM_HINT_OPTIONS,
    YES_NO_OPTIONS,
    MarketOptionFilter,
    MarketRangeFilter,
    MarketSearchCriteria,
    MarketStatDefinition,
    MarketStatFilter,
    build_market_search_payload,
    market_stat_definitions,
    search_market_stat_definitions,
)
from src.poetore.poe2.market_saved_searches import MarketSavedSearchRepository
from src.poetore.poe2.trade import (
    FALLBACK_LEAGUES,
    default_pc_league,
    fetch_market_result_page,
    search_market_page,
)
from src.poetore.trade import TradeSearchCancelled
from src.ui.app_theme import POETORE_THEME, poe_trade_tier_color
from src.ui.dialog_theme import (
    POETORE_DIALOG_THEME,
    apply_dialog_theme,
    apply_menu_theme,
    theme_asset_path,
)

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
MARKET_PRICE_ICON_SIZE = 32
MARKET_PRICE_CURRENCY_ICONS = {
    "divine": ("DivineOrb2.png", "神のオーブ"),
    "exalted": ("ExaltedOrb2.png", "高貴なオーブ"),
    "chaos": ("ChaosOrb2.png", "カオスオーブ"),
}


class _MarketSignals(QObject):
    succeeded = Signal(int, object)
    failed = Signal(int, str)
    icon_loaded = Signal(int, str, object)


class _FavoriteListWidget(QListWidget):
    """お気に入りの内部ドラッグを永続順序へ通知する。"""

    favorite_drop_requested = Signal(str, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)

    def _handle_drop(self, source, target, indicator) -> bool:
        if source is None or target is None:
            return False
        search_id = source.data(Qt.UserRole)
        if not search_id or not target.data(Qt.UserRole):
            return False
        source_index = self.row(source)
        target_index = self.row(target)
        if indicator == QAbstractItemView.DropIndicatorPosition.BelowItem:
            target_index += 1
        if source_index < target_index:
            target_index -= 1
        self.favorite_drop_requested.emit(str(search_id), target_index)
        return True

    def dropEvent(self, event):
        target = self.itemAt(event.position().toPoint())
        if self._handle_drop(
            self.currentItem(), target, self.dropIndicatorPosition(),
        ):
            event.setDropAction(Qt.DropAction.MoveAction)
            event.accept()
            return
        event.ignore()


class _SavedSearchTreeWidget(QTreeWidget):
    """フォルダと保存検索の内部ドラッグを安全な移動要求へ変換する。"""

    folder_drop_requested = Signal(str, int)
    search_drop_requested = Signal(str, object, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)

    @staticmethod
    def _kind(item):
        return item.data(0, Qt.UserRole) if item is not None else None

    def _folder_items(self):
        return [
            self.topLevelItem(index)
            for index in range(self.topLevelItemCount())
            if self._kind(self.topLevelItem(index)) == "folder"
        ]

    def _handle_drop(self, source, target, indicator) -> bool:
        source_kind = self._kind(source)
        target_kind = self._kind(target)
        if source_kind == "folder":
            target_root = target if target is not None and target.parent() is None else None
            target_kind = self._kind(target_root)
            if target_kind not in {"folder", "unfiled"}:
                return False
            folders = self._folder_items()
            source_index = folders.index(source)
            if target_kind == "unfiled":
                target_index = len(folders)
            else:
                target_index = folders.index(target_root)
                if indicator == QAbstractItemView.DropIndicatorPosition.BelowItem:
                    target_index += 1
            if source_index < target_index:
                target_index -= 1
            self.folder_drop_requested.emit(
                str(source.data(0, Qt.UserRole + 1)), target_index,
            )
            return True

        if source_kind != "search" or target is None:
            return False
        container = target.parent() if target_kind == "search" else target
        container_kind = self._kind(container)
        if container_kind not in {"folder", "unfiled"}:
            return False
        folder_id = (
            container.data(0, Qt.UserRole + 1)
            if container_kind == "folder" else None
        )
        source_container = source.parent()
        source_index = source_container.indexOfChild(source)
        if target_kind == "search":
            target_index = container.indexOfChild(target)
            if indicator == QAbstractItemView.DropIndicatorPosition.BelowItem:
                target_index += 1
            if source_container is container and source_index < target_index:
                target_index -= 1
        else:
            target_index = container.childCount()
        self.search_drop_requested.emit(
            str(source.data(0, Qt.UserRole + 1)), folder_id, target_index,
        )
        return True

    def dropEvent(self, event):
        target = self.itemAt(event.position().toPoint())
        if self._handle_drop(
            self.currentItem(), target, self.dropIndicatorPosition(),
        ):
            event.setDropAction(Qt.DropAction.MoveAction)
            event.accept()
            return
        event.ignore()


class PoetoreMarketWindow(QMainWindow):
    """条件指定検索を収容する、リサイズ可能な非モーダル画面。"""

    search_requested = Signal(str, dict)

    def __init__(
        self, parent=None, *, leagues=None, selected_league=None,
        search_executor=search_market_page,
        page_executor=fetch_market_result_page,
        icon_cache=None,
        saved_search_repository=None,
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
        self._icon_cache = icon_cache
        self._owns_icon_cache = icon_cache is None
        self._result_render_generation = 0
        self._market_icon_labels = {}
        self._market_closed = False
        self._saved_search_refresh_pending = False
        self._saved_search_repository = (
            saved_search_repository or MarketSavedSearchRepository()
        )
        self._active_saved_search_id = None
        self._market_signals = _MarketSignals(self)
        self._market_signals.succeeded.connect(self._show_search_success)
        self._market_signals.failed.connect(self._show_search_error)
        self._market_signals.icon_loaded.connect(self._apply_market_icon)
        self.destroyed.connect(self._shutdown_market_icon_cache)
        if search_executor is not None:
            self.search_requested.connect(self._start_search)
        self.setObjectName("poetoreMarketWindow")
        self.setWindowTitle("条件を指定して検索")
        self.setMinimumSize(1100, 640)
        self.resize(1380, 820)

        root = QWidget(self)
        self.market_root = root
        root.setObjectName("poetoreMarketRoot")
        root.setStyleSheet(f"""
            QWidget#poetoreMarketRoot {{
                background: {POETORE_THEME.background};
                color: {POETORE_THEME.text};
            }}
        """)
        root_layout = QHBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)
        self.market_splitter = QSplitter(Qt.Horizontal, root)
        self.market_splitter.setObjectName("poetoreMarketSplitter")
        self.saved_search_sidebar = self._build_saved_search_sidebar(
            self.market_splitter,
        )
        content = QWidget(self.market_splitter)
        content.setObjectName("poetoreMarketContent")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(10)
        self.market_splitter.addWidget(self.saved_search_sidebar)
        self.market_splitter.addWidget(content)
        self.market_splitter.setSizes((300, 1080))
        self.market_splitter.setStretchFactor(0, 0)
        self.market_splitter.setStretchFactor(1, 1)
        self.market_splitter.setCollapsible(0, False)
        root_layout.addWidget(self.market_splitter)

        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        self.title_label = QLabel("条件を指定して検索", content)
        self.title_label.setObjectName("poetoreMarketTitle")
        self.title_label.setStyleSheet(
            f"color: {POETORE_THEME.accent}; font-size: 24px; font-weight: bold;"
        )
        title_row.addWidget(self.title_label)
        title_row.addStretch()
        self.save_search_button = QPushButton("現在の条件を保存", content)
        self.save_search_button.setObjectName("poetoreMarketSaveSearch")
        self.save_search_button.clicked.connect(self._save_current_search_from_button)
        title_row.addWidget(self.save_search_button)
        self.favorite_button = QPushButton("☆", content)
        self.favorite_button.setObjectName("poetoreMarketFavorite")
        self.favorite_button.setFixedWidth(42)
        self.favorite_button.setToolTip("お気に入りに追加")
        self.favorite_button.clicked.connect(self._toggle_active_favorite)
        title_row.addWidget(self.favorite_button)
        layout.addLayout(title_row)

        self.subtitle_label = QLabel("条件を指定してアイテムを検索", content)
        self.subtitle_label.setObjectName("poetoreMarketSubtitle")
        self.subtitle_label.setStyleSheet(
            f"color: {POETORE_THEME.muted_text}; font-size: 12px;"
        )
        layout.addWidget(self.subtitle_label)

        self._build_search_bar(layout, leagues, selected_league)

        self.filters_scroll = QScrollArea(content)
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
        filters_layout.addWidget(self._build_requirement_filters())
        filters_layout.addWidget(self._build_endgame_filters())
        filters_layout.addWidget(self._build_misc_filters())
        filters_layout.addWidget(self._build_trade_filters())
        filters_layout.addWidget(self._build_stat_filters())
        filters_layout.addStretch()
        self.filters_scroll.setWidget(self.filters_panel)
        layout.addWidget(self.filters_scroll, 1)

        self.results_scroll = QScrollArea(content)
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

        result_footer = QWidget(content)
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
        self.setCentralWidget(root)
        self._refresh_saved_search_sidebar()
        self._connect_saved_search_change_tracking()

    def _build_saved_search_sidebar(self, parent):
        sidebar = QWidget(parent)
        sidebar.setObjectName("poetoreMarketSavedSearchSidebar")
        sidebar.setMinimumWidth(270)
        sidebar.setMaximumWidth(380)
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(14, 18, 14, 14)
        layout.setSpacing(12)

        self.sidebar_title_label = QLabel("保存した検索", sidebar)
        self.sidebar_title_label.setObjectName("poetoreMarketSidebarTitle")
        layout.addWidget(self.sidebar_title_label)
        self.sidebar_subtitle_label = QLabel(
            "よく使う条件へすぐアクセス", sidebar,
        )
        self.sidebar_subtitle_label.setObjectName("poetoreMarketSidebarSubtitle")
        layout.addWidget(self.sidebar_subtitle_label)

        self.saved_search_filter_edit = QLineEdit(sidebar)
        self.saved_search_filter_edit.setObjectName("poetoreMarketSavedSearchFilter")
        self.saved_search_filter_edit.setPlaceholderText("保存済み検索を絞り込み…")
        self.saved_search_filter_edit.setClearButtonEnabled(True)
        self.saved_search_filter_edit.textChanged.connect(
            self._filter_saved_search_sidebar,
        )
        layout.addWidget(self.saved_search_filter_edit)

        favorite_card = QWidget(sidebar)
        favorite_card.setObjectName("poetoreMarketSavedSearchCard")
        favorite_card_layout = QVBoxLayout(favorite_card)
        favorite_card_layout.setContentsMargins(10, 10, 10, 10)
        favorite_card_layout.setSpacing(7)
        favorite_header = QHBoxLayout()
        favorite_header.setContentsMargins(0, 0, 0, 0)
        favorite_label = QLabel("★  お気に入り", favorite_card)
        favorite_label.setObjectName("poetoreMarketFavoriteHeading")
        favorite_header.addWidget(favorite_label)
        favorite_header.addStretch()
        self.favorite_count_badge = QLabel("0", favorite_card)
        self.favorite_count_badge.setObjectName("poetoreMarketSidebarCountBadge")
        self.favorite_count_badge.setAlignment(Qt.AlignCenter)
        favorite_header.addWidget(self.favorite_count_badge)
        favorite_card_layout.addLayout(favorite_header)
        self.favorite_list = _FavoriteListWidget(favorite_card)
        self.favorite_list.setObjectName("poetoreMarketFavoriteList")
        self.favorite_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.favorite_list.customContextMenuRequested.connect(
            self._show_favorite_context_menu,
        )
        self.favorite_list.itemClicked.connect(self._on_favorite_item_clicked)
        self.favorite_list.favorite_drop_requested.connect(
            self._move_favorite_from_drop,
        )
        favorite_card_layout.addWidget(self.favorite_list)
        layout.addWidget(favorite_card, 2)

        folder_card = QWidget(sidebar)
        folder_card.setObjectName("poetoreMarketSavedSearchCard")
        folder_card_layout = QVBoxLayout(folder_card)
        folder_card_layout.setContentsMargins(10, 10, 10, 10)
        folder_card_layout.setSpacing(7)

        folder_header = QHBoxLayout()
        folder_header.setContentsMargins(0, 0, 0, 0)
        folder_label = QLabel("▸  フォルダ", folder_card)
        folder_label.setObjectName("poetoreMarketFolderHeading")
        folder_header.addWidget(folder_label)
        folder_header.addStretch()
        self.folder_count_badge = QLabel("0", folder_card)
        self.folder_count_badge.setObjectName("poetoreMarketSidebarCountBadge")
        self.folder_count_badge.setAlignment(Qt.AlignCenter)
        folder_header.addWidget(self.folder_count_badge)
        folder_card_layout.addLayout(folder_header)

        self.saved_search_tree = _SavedSearchTreeWidget(folder_card)
        self.saved_search_tree.setObjectName("poetoreMarketSavedSearchTree")
        self.saved_search_tree.setHeaderHidden(True)
        self.saved_search_tree.setColumnCount(2)
        self.saved_search_tree.header().setStretchLastSection(False)
        self.saved_search_tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.saved_search_tree.header().setSectionResizeMode(1, QHeaderView.Fixed)
        self.saved_search_tree.setColumnWidth(1, 30)
        self.saved_search_tree.setIndentation(18)
        self.saved_search_tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.saved_search_tree.customContextMenuRequested.connect(
            self._show_saved_search_context_menu,
        )
        self.saved_search_tree.itemClicked.connect(
            self._on_saved_search_tree_item_clicked,
        )
        self.saved_search_tree.folder_drop_requested.connect(
            self._move_saved_search_folder_from_drop,
        )
        self.saved_search_tree.search_drop_requested.connect(
            self._move_saved_search_from_drop,
        )
        folder_card_layout.addWidget(self.saved_search_tree)
        layout.addWidget(folder_card, 3)

        self.new_folder_button = QPushButton("＋ 新しいフォルダ", sidebar)
        self.new_folder_button.setObjectName("poetoreMarketNewFolder")
        self.new_folder_button.setToolTip("保存済み検索を整理するフォルダを追加")
        self.new_folder_button.clicked.connect(
            self._prompt_create_saved_search_folder,
        )
        layout.addWidget(self.new_folder_button)
        return sidebar

    def _refresh_saved_search_sidebar(self):
        expanded = {
            item.data(0, Qt.UserRole + 1)
            for index in range(self.saved_search_tree.topLevelItemCount())
            if (item := self.saved_search_tree.topLevelItem(index)).isExpanded()
        }
        self.saved_search_tree.clear()
        folder_icon = self._sidebar_icon("folder", POETORE_THEME.accent)
        unfiled_icon = self._sidebar_icon("folder", POETORE_THEME.muted_text)
        for folder in self._saved_search_repository.folders:
            folder_item = QTreeWidgetItem([folder.name])
            folder_item.setIcon(0, folder_icon)
            folder_item.setToolTip(0, f"{folder.name}\nドラッグして並べ替え")
            folder_item.setData(0, Qt.UserRole, "folder")
            folder_item.setData(0, Qt.UserRole + 1, folder.id)
            folder_item.setFlags(
                folder_item.flags()
                | Qt.ItemFlag.ItemIsDragEnabled
                | Qt.ItemFlag.ItemIsDropEnabled
            )
            self.saved_search_tree.addTopLevelItem(folder_item)
            saved_rows = self._saved_search_repository.searches_in_folder(folder.id)
            folder_item.setText(1, str(len(saved_rows)))
            folder_item.setTextAlignment(1, Qt.AlignRight | Qt.AlignVCenter)
            for saved in saved_rows:
                folder_item.addChild(self._saved_search_item(saved))
            folder_item.setExpanded(folder.id in expanded or not expanded)

        unfiled = QTreeWidgetItem(["未分類"])
        unfiled.setIcon(0, unfiled_icon)
        unfiled.setToolTip(0, "フォルダに入っていない保存済み検索")
        unfiled.setData(0, Qt.UserRole, "unfiled")
        unfiled.setData(0, Qt.UserRole + 1, None)
        unfiled.setFlags(
            (unfiled.flags() & ~Qt.ItemFlag.ItemIsDragEnabled)
            | Qt.ItemFlag.ItemIsDropEnabled
        )
        self.saved_search_tree.addTopLevelItem(unfiled)
        unfiled_rows = self._saved_search_repository.searches_in_folder(None)
        unfiled.setText(1, str(len(unfiled_rows)))
        unfiled.setTextAlignment(1, Qt.AlignRight | Qt.AlignVCenter)
        for saved in unfiled_rows:
            unfiled.addChild(self._saved_search_item(saved))
        unfiled.setExpanded(True)

        self.favorite_list.clear()
        favorites = self._saved_search_repository.favorite_searches
        self.folder_count_badge.setText(str(len(self._saved_search_repository.folders)))
        self.favorite_count_badge.setText(str(len(favorites)))
        if not favorites:
            empty = QListWidgetItem("お気に入りはまだありません")
            empty.setFlags(Qt.NoItemFlags)
            self.favorite_list.addItem(empty)
        else:
            search_icon = self._sidebar_icon("search", "#FFD166")
            for saved in favorites:
                item = QListWidgetItem(f"★ {saved.name}")
                item.setIcon(search_icon)
                item.setToolTip(saved.name)
                item.setData(Qt.UserRole, saved.id)
                item.setFlags(
                    item.flags()
                    | Qt.ItemFlag.ItemIsDragEnabled
                    | Qt.ItemFlag.ItemIsDropEnabled
                )
                self.favorite_list.addItem(item)
        self._sync_active_saved_search_selection()
        self._filter_saved_search_sidebar(self.saved_search_filter_edit.text())
        self._update_favorite_button()

    def _schedule_saved_search_sidebar_refresh(self):
        if self._saved_search_refresh_pending:
            return
        self._saved_search_refresh_pending = True
        # InternalMove removes the drag source after dropEvent returns. Rebuild
        # only after that cleanup so Qt cannot remove a row from the new tree.
        QTimer.singleShot(0, self._finish_saved_search_sidebar_refresh)

    def _finish_saved_search_sidebar_refresh(self):
        self._saved_search_refresh_pending = False
        if not self._market_closed:
            self._refresh_saved_search_sidebar()

    def _move_saved_search_folder_from_drop(self, folder_id, index):
        self._saved_search_repository.place_folder(folder_id, index)
        self._schedule_saved_search_sidebar_refresh()

    def _move_saved_search_from_drop(self, search_id, folder_id, index):
        self._saved_search_repository.place_search(search_id, folder_id, index)
        self._schedule_saved_search_sidebar_refresh()

    def _move_favorite_from_drop(self, search_id, index):
        self._saved_search_repository.place_favorite(search_id, index)
        self._schedule_saved_search_sidebar_refresh()

    def _saved_search_item(self, saved):
        marker = "★" if saved.favorite else "☆"
        item = QTreeWidgetItem([f"{marker} {saved.name}"])
        item.setIcon(0, self._sidebar_icon(
            "search", "#FFD166" if saved.favorite else POETORE_THEME.muted_text,
        ))
        item.setToolTip(0, saved.name)
        item.setData(0, Qt.UserRole, "search")
        item.setData(0, Qt.UserRole + 1, saved.id)
        item.setFlags(
            item.flags()
            | Qt.ItemFlag.ItemIsDragEnabled
            | Qt.ItemFlag.ItemIsDropEnabled
        )
        return item

    @staticmethod
    def _sidebar_icon(kind, color):
        pixmap = QPixmap(16, 16)
        pixmap.fill(Qt.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing)
        tone = QColor(color)
        painter.setPen(QPen(tone, 1.4))
        if kind == "folder":
            painter.setBrush(QColor(tone.red(), tone.green(), tone.blue(), 42))
            painter.drawRoundedRect(1.5, 4.5, 13, 9.5, 2, 2)
            painter.drawRoundedRect(2.5, 2, 6.5, 4.5, 1.5, 1.5)
        else:
            painter.setBrush(QColor(tone.red(), tone.green(), tone.blue(), 28))
            painter.drawRoundedRect(3, 1.5, 10, 13, 1.7, 1.7)
            painter.drawLine(5.5, 6, 10.5, 6)
            painter.drawLine(5.5, 9, 10.5, 9)
            painter.drawLine(5.5, 12, 8.5, 12)
        painter.end()
        return QIcon(pixmap)

    def _filter_saved_search_sidebar(self, value):
        query = str(value or "").strip().casefold()
        for index in range(self.saved_search_tree.topLevelItemCount()):
            folder_item = self.saved_search_tree.topLevelItem(index)
            folder_match = query in folder_item.text(0).casefold()
            child_match = False
            for child_index in range(folder_item.childCount()):
                child = folder_item.child(child_index)
                matches = not query or folder_match or query in child.text(0).casefold()
                child.setHidden(not matches)
                child_match = child_match or matches
            folder_item.setHidden(bool(query) and not folder_match and not child_match)
            if query and child_match:
                folder_item.setExpanded(True)
        for index in range(self.favorite_list.count()):
            item = self.favorite_list.item(index)
            item.setHidden(bool(query) and query not in item.text().casefold())

    def _sync_active_saved_search_selection(self):
        self.saved_search_tree.clearSelection()
        active_id = self._active_saved_search_id
        if not active_id:
            return
        for index in range(self.saved_search_tree.topLevelItemCount()):
            folder_item = self.saved_search_tree.topLevelItem(index)
            for child_index in range(folder_item.childCount()):
                child = folder_item.child(child_index)
                if child.data(0, Qt.UserRole + 1) == active_id:
                    self.saved_search_tree.setCurrentItem(child)
                    return

    def _on_saved_search_tree_item_clicked(self, item, _column):
        if item.data(0, Qt.UserRole) == "search":
            self.activate_saved_search(item.data(0, Qt.UserRole + 1))

    def _on_favorite_item_clicked(self, item):
        search_id = item.data(Qt.UserRole)
        if search_id:
            self.activate_saved_search(search_id)

    def create_saved_search_folder(self, name=None):
        if isinstance(name, bool):
            name = None
        if name is None:
            name = self._next_saved_search_folder_name()
        folder = self._saved_search_repository.create_folder(name)
        self._refresh_saved_search_sidebar()
        return folder

    def _next_saved_search_folder_name(self):
        existing = {folder.name for folder in self._saved_search_repository.folders}
        name = "新しいフォルダ"
        suffix = 2
        while name in existing:
            name = f"新しいフォルダ {suffix}"
            suffix += 1
        return name

    def _prompt_create_saved_search_folder(self):
        name, accepted = self._prompt_saved_search_text(
            "フォルダ名を編集",
            "フォルダ名:",
            self._next_saved_search_folder_name(),
        )
        if accepted and name.strip():
            return self.create_saved_search_folder(name.strip())
        return None

    def save_current_search(self, name, *, folder_id=None, favorite=False):
        saved = self._saved_search_repository.add_search(
            name,
            self.current_search_criteria(),
            folder_id=folder_id,
            favorite=favorite,
        )
        self._active_saved_search_id = saved.id
        self._refresh_saved_search_sidebar()
        self.result_status_label.setText(f"検索条件「{saved.name}」を保存しました")
        return saved

    def _save_current_search_from_button(self):
        self._detach_active_saved_search_if_modified()
        saved = self._saved_search_repository.get_search(
            self._active_saved_search_id or "",
        )
        if saved is not None:
            self._saved_search_repository.update_search(
                saved.id, self.current_search_criteria(),
            )
            self._refresh_saved_search_sidebar()
            self.result_status_label.setText(f"検索条件「{saved.name}」を更新しました")
            return
        name, accepted = self._prompt_saved_search_text(
            "検索条件を保存", "保存名:", "新しい検索",
        )
        if accepted and name.strip():
            self.save_current_search(name)

    def _toggle_active_favorite(self):
        self._detach_active_saved_search_if_modified()
        if self._active_saved_search_id:
            self.toggle_saved_search_favorite(self._active_saved_search_id)
            return
        name, accepted = self._prompt_saved_search_text(
            "お気に入りに保存", "保存名:", "新しい検索",
        )
        if accepted and name.strip():
            self.save_current_search(name, favorite=True)

    def toggle_saved_search_favorite(self, search_id):
        favorite = self._saved_search_repository.toggle_favorite(search_id)
        self._refresh_saved_search_sidebar()
        return favorite

    def rename_saved_search(self, search_id, name):
        self._saved_search_repository.rename_search(search_id, name)
        self._refresh_saved_search_sidebar()

    def overwrite_saved_search_with_current(self, search_id):
        saved = self._saved_search_repository.get_search(search_id)
        if saved is None:
            return False
        self._saved_search_repository.update_search(
            saved.id, self.current_search_criteria(),
        )
        self._active_saved_search_id = saved.id
        self._refresh_saved_search_sidebar()
        self.result_status_label.setText(f"検索条件「{saved.name}」を更新しました")
        return True

    def rename_saved_search_folder(self, folder_id, name):
        self._saved_search_repository.rename_folder(folder_id, name)
        self._refresh_saved_search_sidebar()

    def set_saved_search_folder(self, search_id, folder_id):
        self._saved_search_repository.set_search_folder(search_id, folder_id)
        self._refresh_saved_search_sidebar()

    def move_saved_search(self, search_id, delta):
        saved = self._saved_search_repository.get_search(search_id)
        if saved is None:
            return
        self._saved_search_repository.move_search(
            search_id, saved.folder_id, delta,
        )
        self._refresh_saved_search_sidebar()

    def move_saved_search_to(self, search_id, folder_id, index):
        self._saved_search_repository.place_search(
            search_id, folder_id, index,
        )
        self._refresh_saved_search_sidebar()

    def move_saved_search_folder(self, folder_id, delta):
        self._saved_search_repository.move_folder(folder_id, delta)
        self._refresh_saved_search_sidebar()

    def move_saved_search_folder_to(self, folder_id, index):
        self._saved_search_repository.place_folder(folder_id, index)
        self._refresh_saved_search_sidebar()

    def move_favorite_to(self, search_id, index):
        self._saved_search_repository.place_favorite(search_id, index)
        self._refresh_saved_search_sidebar()

    def delete_saved_search_folder(self, folder_id, *, confirm=True):
        folder = self._saved_search_repository.get_folder(folder_id)
        if folder is None:
            return
        if confirm:
            answer = QMessageBox.question(
                self,
                "フォルダを削除",
                f"「{folder.name}」を削除しますか？\n"
                "中の保存検索は削除せず、未分類へ移動します。",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                return
        self._saved_search_repository.delete_folder(folder_id)
        self._refresh_saved_search_sidebar()

    def delete_saved_search(self, search_id, *, confirm=True):
        saved = self._saved_search_repository.get_search(search_id)
        if saved is None:
            return
        if confirm:
            answer = QMessageBox.question(
                self,
                "保存検索を削除",
                f"「{saved.name}」を削除しますか？",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                return
        self._saved_search_repository.delete_search(search_id)
        if self._active_saved_search_id == search_id:
            self._active_saved_search_id = None
        self._refresh_saved_search_sidebar()

    def _prompt_rename_folder(self, folder_id):
        folder = self._saved_search_repository.get_folder(folder_id)
        if folder is None:
            return
        name, accepted = self._prompt_saved_search_text(
            "フォルダ名を編集", "フォルダ名:", folder.name,
        )
        if accepted and name.strip():
            self.rename_saved_search_folder(folder_id, name)

    def _prompt_rename_search(self, search_id):
        saved = self._saved_search_repository.get_search(search_id)
        if saved is None:
            return
        name, accepted = self._prompt_saved_search_text(
            "保存検索名を編集", "保存名:", saved.name,
        )
        if accepted and name.strip():
            self.rename_saved_search(search_id, name)

    def _add_search_actions(self, menu, search_id, *, include_order=True):
        saved = self._saved_search_repository.get_search(search_id)
        if saved is None:
            return
        menu.addAction("編集").triggered.connect(
            lambda: self._prompt_rename_search(search_id),
        )
        menu.addAction("現在の条件で上書き").triggered.connect(
            lambda: self.overwrite_saved_search_with_current(search_id),
        )
        favorite_label = "お気に入りから解除" if saved.favorite else "お気に入りに追加"
        menu.addAction(favorite_label).triggered.connect(
            lambda: self.toggle_saved_search_favorite(search_id),
        )
        move_menu = menu.addMenu("移動")
        move_menu.addAction("未分類").triggered.connect(
            lambda: self.set_saved_search_folder(search_id, None),
        )
        for folder in self._saved_search_repository.folders:
            move_menu.addAction(folder.name).triggered.connect(
                lambda _checked=False, folder_id=folder.id:
                self.set_saved_search_folder(search_id, folder_id),
            )
        if include_order:
            menu.addAction("上へ").triggered.connect(
                lambda: self.move_saved_search(search_id, -1),
            )
            menu.addAction("下へ").triggered.connect(
                lambda: self.move_saved_search(search_id, 1),
            )
        menu.addSeparator()
        menu.addAction("削除").triggered.connect(
            lambda: self.delete_saved_search(search_id),
        )

    def _build_saved_search_text_dialog(self, title, label, text):
        dialog = QInputDialog(self)
        dialog.setWindowTitle(title)
        dialog.setLabelText(label)
        dialog.setTextValue(text)
        apply_dialog_theme(dialog, POETORE_DIALOG_THEME)

        def style_primary_button():
            button_box = dialog.findChild(QDialogButtonBox)
            if button_box is None:
                return
            ok_button = button_box.button(QDialogButtonBox.Ok)
            if ok_button is not None:
                ok_button.setProperty("buttonRole", "primary")
                ok_button.style().unpolish(ok_button)
                ok_button.style().polish(ok_button)

        # QInputDialog creates its standard buttons lazily when first shown.
        QTimer.singleShot(0, style_primary_button)
        return dialog

    def _prompt_saved_search_text(self, title, label, text):
        dialog = self._build_saved_search_text_dialog(title, label, text)
        accepted = dialog.exec() == QInputDialog.Accepted
        return dialog.textValue(), accepted

    def _new_saved_search_context_menu(self):
        menu = QMenu(self)
        apply_menu_theme(menu, POETORE_DIALOG_THEME)
        return menu

    def _show_saved_search_context_menu(self, position):
        item = self.saved_search_tree.itemAt(position)
        if item is None:
            return
        kind = item.data(0, Qt.UserRole)
        item_id = item.data(0, Qt.UserRole + 1)
        menu = self._new_saved_search_context_menu()
        if kind == "folder":
            menu.addAction("編集").triggered.connect(
                lambda: self._prompt_rename_folder(item_id),
            )
            menu.addAction("上へ").triggered.connect(
                lambda: self.move_saved_search_folder(item_id, -1),
            )
            menu.addAction("下へ").triggered.connect(
                lambda: self.move_saved_search_folder(item_id, 1),
            )
            menu.addSeparator()
            menu.addAction("削除").triggered.connect(
                lambda: self.delete_saved_search_folder(item_id),
            )
        elif kind == "search":
            self._add_search_actions(menu, item_id)
        else:
            return
        menu.exec(self.saved_search_tree.viewport().mapToGlobal(position))

    def _show_favorite_context_menu(self, position):
        item = self.favorite_list.itemAt(position)
        if item is None or not item.data(Qt.UserRole):
            return
        menu = self._new_saved_search_context_menu()
        self._add_search_actions(menu, item.data(Qt.UserRole), include_order=False)
        menu.exec(self.favorite_list.viewport().mapToGlobal(position))

    def _build_search_bar(self, layout, leagues, selected_league):
        search_row = QHBoxLayout()
        search_row.setSpacing(8)

        self.item_type_edit = QLineEdit(self)
        self.item_type_edit.setObjectName("poetoreMarketItemType")
        self.item_type_edit.setPlaceholderText("アイテムを検索…")
        search_row.addWidget(self.item_type_edit, 2)

        self.league_combo = QComboBox(self)
        self.league_combo.setObjectName("poetoreMarketLeague")
        league_values = tuple(leagues) if leagues is not None else FALLBACK_LEAGUES
        league_ids = tuple(
            str(league.id if hasattr(league, "id") else league)
            for league in league_values
        )
        for league_id in league_ids:
            self.league_combo.addItem(league_id, league_id)
        self.league_combo.setSizeAdjustPolicy(
            QComboBox.AdjustToMinimumContentsLengthWithIcon
        )
        self.league_combo.setMinimumContentsLength(10)
        preferred = str(selected_league or "").strip()
        if preferred and self.league_combo.findData(preferred) < 0:
            self.league_combo.insertItem(0, preferred, preferred)
        if not preferred:
            preferred = default_pc_league(FALLBACK_LEAGUES) if leagues is None else (
                league_ids[0] if league_ids else "Standard"
            )
        preferred_index = self.league_combo.findData(preferred)
        self.league_combo.setCurrentIndex(max(0, preferred_index))
        search_row.addWidget(self.league_combo, 1)

        self.status_combo = QComboBox(self)
        self.status_combo.setObjectName("poetoreMarketStatus")
        for label, value in STATUS_OPTIONS:
            self.status_combo.addItem(label, value)
        self.status_combo.setSizeAdjustPolicy(
            QComboBox.AdjustToMinimumContentsLengthWithIcon
        )
        self.status_combo.setMinimumContentsLength(10)
        self.status_combo.setCurrentIndex(self.status_combo.findData("securable"))
        search_row.addWidget(self.status_combo, 1)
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
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)

        category_control, self.category_combo = self._option_control(
            group, "アイテムカテゴリー", CATEGORY_OPTIONS,
        )
        self.category_combo.setObjectName("poetoreMarketCategory")
        grid.addWidget(category_control, 0, 0, 1, 2)

        rarity_control, self.rarity_combo = self._option_control(
            group, "アイテムレアリティ", RARITY_OPTIONS,
        )
        self.rarity_combo.setObjectName("poetoreMarketRarity")
        grid.addWidget(rarity_control, 1, 0, 1, 2)

        level_control, self.item_level_min_edit, self.item_level_max_edit = (
            self._range_control(group, "アイテムレベル", "")
        )
        quality_control, self.quality_min_edit, self.quality_max_edit = (
            self._range_control(group, "アイテム品質", "")
        )
        for edit in (
            self.item_level_min_edit,
            self.item_level_max_edit,
            self.quality_min_edit,
            self.quality_max_edit,
        ):
            edit.setValidator(QIntValidator(0, 999999, edit))
        grid.addWidget(level_control, 2, 0)
        grid.addWidget(quality_control, 2, 1)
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

    def _build_endgame_filters(self):
        group = QGroupBox("エンドゲームフィルター", self)
        group.setObjectName("poetoreMarketEndgameFilters")
        grid = self._two_column_filter_grid(group)
        options = {
            filter_id: (label, tip)
            for filter_id, label, tip in ENDGAME_RANGE_FILTER_OPTIONS
        }
        rows = (
            ("map_tier", "map_packsize"),
            ("map_magic_monsters", "map_iir"),
            ("map_rare_monsters", "map_revives"),
            ("map_bonus", "map_gold"),
            ("map_experience", "ultimatum_hint"),
        )
        self.endgame_range_edits = {}
        for row, filter_ids in enumerate(rows):
            for column, filter_id in enumerate(filter_ids):
                if filter_id == "ultimatum_hint":
                    control, self.ultimatum_hint_combo = self._option_control(
                        group,
                        "アルティメイタムの試練のヒント",
                        ULTIMATUM_HINT_OPTIONS,
                    )
                else:
                    label, tip = options[filter_id]
                    control, minimum, maximum = self._range_control(
                        group, label, tip,
                    )
                    self.endgame_range_edits[filter_id] = (minimum, maximum)
                grid.addWidget(control, row, column)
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
        enabled.clicked.connect(self._detach_active_saved_search_if_modified)
        minimum.textEdited.connect(self._detach_active_saved_search_if_modified)
        maximum.textEdited.connect(self._detach_active_saved_search_if_modified)
        self._detach_active_saved_search_if_modified()
        return row

    def _remove_stat_filter(self, stat_id):
        values = self.stat_filter_rows.pop(stat_id, None)
        if values is None:
            return
        values[0].deleteLater()
        self._detach_active_saved_search_if_modified()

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
        account_layout.addWidget(account_label, 5)
        self.seller_account_edit = QLineEdit(account_control)
        self.seller_account_edit.setPlaceholderText("アカウント名を入力…")
        account_layout.addWidget(self.seller_account_edit, 2)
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
        price_grid.setColumnStretch(0, 6)
        price_grid.setColumnStretch(1, 6)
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
        layout.addWidget(label_widget, 5)
        combo = QComboBox(control)
        for option_label, value in options:
            combo.addItem(option_label, value)
        layout.addWidget(combo, 2)
        return control, combo

    def _range_control(self, parent, label, tip):
        control = QWidget(parent)
        control.setObjectName("poetoreMarketRangeControl")
        grid = QGridLayout(control)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(6)

        label_widget = QLabel(label, control)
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
        grid.setColumnStretch(0, 5)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)
        return control, minimum, maximum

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
            QWidget#poetoreMarketSavedSearchSidebar {{
                background: #121719;
                border-right: 1px solid #34403D;
            }}
            QLabel#poetoreMarketSidebarTitle {{
                color: {POETORE_THEME.text};
                font-size: 18px;
                font-weight: bold;
            }}
            QLabel#poetoreMarketSidebarSubtitle {{
                color: {POETORE_THEME.muted_text};
                font-size: 11px;
            }}
            QLineEdit#poetoreMarketSavedSearchFilter {{
                background: #1A2022;
                border: 1px solid #34403D;
                border-radius: 7px;
                min-height: 34px;
                padding: 0 10px;
            }}
            QLineEdit#poetoreMarketSavedSearchFilter:focus {{
                border: 1px solid {POETORE_THEME.accent};
                background: #1D2526;
            }}
            QWidget#poetoreMarketSavedSearchCard {{
                background: #181E20;
                border: 1px solid #2D3936;
                border-radius: 8px;
            }}
            QLabel#poetoreMarketFolderHeading,
            QLabel#poetoreMarketFavoriteHeading {{
                color: {POETORE_THEME.accent};
                font-weight: bold;
                font-size: 13px;
            }}
            QLabel#poetoreMarketFavoriteHeading {{
                color: #FFD166;
            }}
            QLabel#poetoreMarketSidebarCountBadge {{
                color: #B9C5C1;
                background: #252D2F;
                border: 1px solid #3A4643;
                border-radius: 9px;
                min-width: 18px;
                min-height: 18px;
                font-size: 10px;
                font-weight: bold;
            }}
            QPushButton#poetoreMarketNewFolder {{
                background: #1A2423;
                border: 1px solid #3D5A52;
                border-radius: 7px;
                color: {POETORE_THEME.text};
                min-height: 34px;
                padding: 0 10px;
                font-weight: bold;
            }}
            QPushButton#poetoreMarketNewFolder:hover {{
                color: {POETORE_THEME.accent};
                background: #20312E;
                border-color: {POETORE_THEME.accent};
            }}
            QTreeWidget#poetoreMarketSavedSearchTree,
            QListWidget#poetoreMarketFavoriteList {{
                background: transparent;
                color: {POETORE_THEME.text};
                border: none;
                outline: none;
            }}
            QTreeWidget#poetoreMarketSavedSearchTree {{
                show-decoration-selected: 1;
            }}
            QTreeWidget#poetoreMarketSavedSearchTree::item,
            QListWidget#poetoreMarketFavoriteList::item {{
                min-height: 30px;
                padding: 2px 6px;
            }}
            QListWidget#poetoreMarketFavoriteList::item {{
                border-radius: 5px;
            }}
            QTreeWidget#poetoreMarketSavedSearchTree::item:hover,
            QListWidget#poetoreMarketFavoriteList::item:hover {{
                background: #222B2D;
                color: white;
            }}
            QTreeWidget#poetoreMarketSavedSearchTree::item:selected,
            QListWidget#poetoreMarketFavoriteList::item:selected {{
                background: #174A43;
                color: white;
            }}
            QListWidget#poetoreMarketFavoriteList::item:selected {{
                border-left: 3px solid #65FFCA;
            }}
            QPushButton#poetoreMarketFavorite {{
                color: #FFD166;
                font-size: 18px;
                padding: 0;
            }}
            QSplitter#poetoreMarketSplitter::handle {{
                background: #34403D;
                width: 2px;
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
            QComboBox QAbstractItemView {{
                background: #202629;
                color: {POETORE_THEME.text};
                border: 1px solid #46524F;
                outline: none;
                selection-background-color: #174A43;
                selection-color: white;
            }}
            QComboBox QAbstractItemView::item {{
                color: {POETORE_THEME.text};
                min-height: 28px;
                padding: 2px 8px;
            }}
            QComboBox QAbstractItemView::item:disabled {{
                color: {POETORE_THEME.muted_text};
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

    @property
    def active_saved_search_id(self):
        return self._active_saved_search_id

    @staticmethod
    def _set_combo_data(combo, value):
        index = combo.findData(value)
        combo.setCurrentIndex(max(index, 0))

    @staticmethod
    def _set_number(edit, value):
        edit.setText("" if value is None else str(value))

    def apply_search_criteria(self, criteria):
        """Restore a saved condition set without changing the current league."""
        if not isinstance(criteria, MarketSearchCriteria):
            raise TypeError("criteria must be MarketSearchCriteria")
        self.clear_filters()
        self.item_type_edit.setText(criteria.item_type)
        self._set_combo_data(self.status_combo, criteria.status)
        self._set_combo_data(self.category_combo, criteria.category)
        self._set_combo_data(self.rarity_combo, criteria.rarity)
        for edit, value in (
            (self.item_level_min_edit, criteria.item_level_min),
            (self.item_level_max_edit, criteria.item_level_max),
            (self.quality_min_edit, criteria.quality_min),
            (self.quality_max_edit, criteria.quality_max),
        ):
            self._set_number(edit, value)

        for selected, controls in (
            (criteria.equipment_filters, self.equipment_range_edits),
            (criteria.requirement_filters, self.requirement_range_edits),
            (criteria.endgame_range_filters, self.endgame_range_edits),
            (criteria.misc_range_filters, self.misc_range_edits),
        ):
            for row in selected:
                if row.filter_id not in controls:
                    continue
                minimum, maximum = controls[row.filter_id]
                self._set_number(minimum, row.minimum)
                self._set_number(maximum, row.maximum)
        for row in criteria.misc_option_filters:
            combo = self.misc_option_combos.get(row.filter_id)
            if combo is not None:
                self._set_combo_data(combo, row.option)
        self._set_combo_data(self.ultimatum_hint_combo, criteria.ultimatum_hint)

        self.seller_account_edit.setText(criteria.seller_account)
        self._set_combo_data(
            self.collapse_listings_combo,
            "true" if criteria.collapse_listings else None,
        )
        self._set_combo_data(self.indexed_combo, criteria.indexed)
        self._set_combo_data(self.sale_type_combo, criteria.sale_type)
        self._set_number(self.gold_fee_min_edit, criteria.gold_fee_min)
        self._set_number(self.gold_fee_max_edit, criteria.gold_fee_max)
        self._set_number(self.buyout_price_min_edit, criteria.buyout_price_min)
        self._set_number(self.buyout_price_max_edit, criteria.buyout_price_max)
        self._set_combo_data(self.buyout_currency_combo, criteria.buyout_currency)

        definitions = {row.stat_id: row for row in market_stat_definitions()}
        for selected in criteria.stat_filters:
            definition = definitions.get(selected.stat_id) or MarketStatDefinition(
                selected.stat_id, "unknown", selected.stat_id,
            )
            self.add_stat_filter(definition)
            _row, enabled, minimum, maximum, _definition = self.stat_filter_rows[
                selected.stat_id
            ]
            enabled.setChecked(selected.enabled)
            self._set_number(minimum, selected.minimum)
            self._set_number(maximum, selected.maximum)

        sort_value = f"{criteria.sort_key}:{criteria.sort_direction}"
        self.sort_combo.blockSignals(True)
        self._set_combo_data(self.sort_combo, sort_value)
        self.sort_combo.blockSignals(False)

    def activate_saved_search(self, search_id):
        saved = self._saved_search_repository.get_search(search_id)
        if saved is None:
            return False
        self.apply_search_criteria(saved.criteria)
        self._active_saved_search_id = saved.id
        self._sync_active_saved_search_selection()
        self._update_favorite_button()
        self._emit_search_request()
        return True

    def _update_favorite_button(self):
        saved = self._saved_search_repository.get_search(
            self._active_saved_search_id or "",
        )
        favorite = bool(saved and saved.favorite)
        self.favorite_button.setText("★" if favorite else "☆")
        self.favorite_button.setToolTip(
            "お気に入りから解除" if favorite else "お気に入りに追加"
        )

    def _connect_saved_search_change_tracking(self):
        edits = [
            self.item_type_edit,
            self.item_level_min_edit,
            self.item_level_max_edit,
            self.quality_min_edit,
            self.quality_max_edit,
            self.seller_account_edit,
            self.gold_fee_min_edit,
            self.gold_fee_max_edit,
            self.buyout_price_min_edit,
            self.buyout_price_max_edit,
        ]
        for controls in (
            self.equipment_range_edits,
            self.requirement_range_edits,
            self.endgame_range_edits,
            self.misc_range_edits,
        ):
            for minimum, maximum in controls.values():
                edits.extend((minimum, maximum))
        for edit in edits:
            edit.textEdited.connect(self._detach_active_saved_search_if_modified)

        combos = [
            self.status_combo,
            self.category_combo,
            self.rarity_combo,
            self.ultimatum_hint_combo,
            self.collapse_listings_combo,
            self.indexed_combo,
            self.sale_type_combo,
            self.buyout_currency_combo,
            self.sort_combo,
            *self.misc_option_combos.values(),
        ]
        for combo in combos:
            combo.activated.connect(self._detach_active_saved_search_if_modified)

    def _detach_active_saved_search_if_modified(self, *_args):
        saved = self._saved_search_repository.get_search(
            self._active_saved_search_id or "",
        )
        if saved is None:
            return False
        try:
            unchanged = (
                build_market_search_payload(saved.criteria)
                == self.current_search_payload()
            )
        except ValueError:
            unchanged = False
        if unchanged:
            return False
        self._active_saved_search_id = None
        self.saved_search_tree.clearSelection()
        self.favorite_list.clearSelection()
        self._update_favorite_button()
        return True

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
            endgame_range_filters=tuple(
                MarketRangeFilter(
                    filter_id,
                    self._number(minimum),
                    self._number(maximum),
                )
                for filter_id, (minimum, maximum)
                in self.endgame_range_edits.items()
            ),
            ultimatum_hint=self.ultimatum_hint_combo.currentData(),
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
        for minimum, maximum in self.endgame_range_edits.values():
            minimum.clear()
            maximum.clear()
        self.ultimatum_hint_combo.setCurrentIndex(0)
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
        self._active_saved_search_id = None
        self._update_favorite_button()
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
        self._detach_active_saved_search_if_modified()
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

    @classmethod
    def _build_price_display(cls, listing, parent):
        panel = QFrame(parent)
        panel.setObjectName("poetoreMarketPriceDisplay")
        panel.setMinimumSize(MARKET_ITEM_IMAGE_WIDTH, 58)
        panel.setMaximumWidth(MARKET_ITEM_IMAGE_WIDTH)
        panel.setStyleSheet(
            "QFrame#poetoreMarketPriceDisplay { "
            "background: transparent; border: none; }"
        )
        layout = QHBoxLayout(panel)
        layout.setContentsMargins(10, 6, 10, 6)
        layout.setSpacing(6)
        layout.addStretch(1)

        price = listing.get("price") or {}
        amount = price.get("amount")
        currency = str(price.get("currency", "")).strip().casefold()
        icon_data = MARKET_PRICE_CURRENCY_ICONS.get(currency)
        icon_path = theme_asset_path(icon_data[0]) if icon_data else None
        pixmap = (
            QPixmap(str(icon_path))
            if icon_path is not None and icon_path.is_file()
            else QPixmap()
        )
        if amount is None or not currency:
            amount_text = "価格指定なし"
        else:
            numeric = float(amount)
            amount_text = (
                str(int(numeric)) if numeric.is_integer() else f"{numeric:g}"
            )
        amount_label = QLabel(amount_text, panel)
        amount_label.setObjectName("poetoreMarketPriceAmount")
        amount_label.setStyleSheet(
            f"color: {POETORE_THEME.text}; font-size: 20px; font-weight: 700;"
        )
        layout.addWidget(amount_label)

        if not pixmap.isNull():
            multiplier = QLabel("×", panel)
            multiplier.setObjectName("poetoreMarketPriceMultiplier")
            multiplier.setStyleSheet(
                f"color: {POETORE_THEME.muted_text}; font-size: 14px;"
            )
            layout.addWidget(multiplier)
            icon = QLabel(panel)
            icon.setObjectName("poetoreMarketPriceCurrencyIcon")
            icon.setFixedSize(MARKET_PRICE_ICON_SIZE, MARKET_PRICE_ICON_SIZE)
            icon.setAlignment(Qt.AlignCenter)
            icon.setPixmap(pixmap.scaled(
                MARKET_PRICE_ICON_SIZE,
                MARKET_PRICE_ICON_SIZE,
                Qt.KeepAspectRatio,
                Qt.SmoothTransformation,
            ))
            icon.setToolTip(icon_data[1])
            icon.setAccessibleName(f"{amount_text} {icon_data[1]}")
            layout.addWidget(icon)
        elif amount is not None and currency:
            currency_label = QLabel(currency, panel)
            currency_label.setObjectName("poetoreMarketPriceCurrencyText")
            currency_label.setStyleSheet(
                f"color: {POETORE_THEME.text}; font-size: 14px;"
            )
            layout.addWidget(currency_label)
        layout.addStretch(1)
        return panel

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
            tier_color = poe_trade_tier_color(tiers, color)
            tier_label.setStyleSheet(
                f"color: {tier_color}; font-weight: bold;"
            )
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
        image_label.setFixedSize(
            MARKET_ITEM_IMAGE_WIDTH, MARKET_ITEM_IMAGE_HEIGHT,
        )
        image_label.setAlignment(Qt.AlignCenter)
        image_label.setStyleSheet(
            f"color: {POETORE_THEME.muted_text}; background: #101315;"
            "border: 1px solid #2A3331; border-radius: 4px; padding: 6px;"
        )
        image_label.setToolTip(
            f"アイテム画像（{item.get('w', '?')}×{item.get('h', '?')}マス）"
        )
        media_widget = QWidget(card)
        media_widget.setObjectName("poetoreMarketResultMedia")
        media_layout = QVBoxLayout(media_widget)
        media_layout.setContentsMargins(0, 0, 0, 0)
        media_layout.setSpacing(8)
        media_layout.addWidget(image_label, 0, Qt.AlignTop)
        media_layout.addWidget(
            self._build_price_display(listing, media_widget),
            0,
            Qt.AlignTop,
        )
        media_layout.addStretch(1)
        body.addWidget(media_widget, 0, Qt.AlignTop)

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
            open_button = QPushButton(
                "公式サイトで取引" if instant_buyout else "公式サイトで開く",
                card,
            )
            open_button.setObjectName("poetoreMarketOpenOfficialTrade")
            open_button.setToolTip(
                "公式トレードサイトを開き、取引操作は公式画面で行います。"
            )
            open_button.clicked.connect(
                lambda _checked=False, url=web_url:
                QDesktopServices.openUrl(QUrl(url))
            )
            footer.addWidget(open_button)
        layout.addLayout(footer)
        return card

    def _copy_trade_whisper(self, whisper):
        """Copy the official Trade2 whisper without editing or auto-sending it."""
        QGuiApplication.clipboard().setText(str(whisper))
        self.result_status_label.setText(
            "取引メッセージをコピーしました。ゲーム内チャットへ貼り付けて送信してください"
        )

    def closeEvent(self, event):
        if self._active_search_cancel_event is not None:
            self._active_search_cancel_event.set()
        super().closeEvent(event)
