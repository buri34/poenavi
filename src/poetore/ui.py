from __future__ import annotations

import math
import re
import sys
import threading
import time
from collections import deque
from datetime import datetime, timezone
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRect, QSize, Qt, QTimer, Signal, QUrl
from PySide6.QtGui import (
    QBrush, QColor, QCursor, QDesktopServices, QFontMetrics, QIcon, QIntValidator, QLinearGradient, QPainter,
    QKeySequence, QPalette, QPen, QPixmap, QPolygonF,
)
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import (
    QAbstractItemView, QButtonGroup, QLayout,
    QApplication, QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
    QMenu, QScrollArea, QSizeGrip, QSizePolicy, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
    QPlainTextEdit,
    QHeaderView, QWidgetAction,
)

from src.ui.styles import Styles
from src.ui.app_theme import poe_trade_tier_color
from src.utils.window_focus import (
    focus_window, get_foreground_window, is_path_of_exile_window,
)
from src.utils.feature_support import POETORE_CLOSE_CHAT
from src.utils.global_hotkeys import canonical_hotkey_name
from src.utils.poe_version_data import POE1, POE2

from .parser import ItemParseError, parse_item_text
from .clipboard import clipboard_change_token, read_item_clipboard
from .categories import (
    is_armour_category, is_equipment_category, is_flask_category, is_gem_category,
    is_weapon_category,
)
from .window_position import (
    PlacementContext,
    capture_placement_context,
    placement_side,
    position_for_context,
    position_from_relative,
    relative_panel_position,
)
from .trade import (
    PRESET_BASE, PRESET_FINISHED, ListingItemDetail, ListingItemMod, PriceResult,
    TradeApiError,
    TradeSearchCancelled, TradeStatFilter,
    available_pc_leagues, available_trade_presets, default_pc_league,
    apply_search_range, english_trade_identity, gem_metadata,
    elemental_dps, physical_dps_at_20_quality,
    japanese_trade_item_label,
    preset_item_level_filter, resolve_trade_stat_filters, search_prices, unique_candidate_details,
    unique_variants, unresolved_modifier_warnings, uses_dedicated_exact_preset,
    is_inscribed_ultimatum, is_special_chart_area,
)
from .poe_ninja import (
    PoeNinjaPrice,
    default_poe_ninja_service,
    is_poe1_exchange_price_item,
    is_poe2_exchange_price_item,
)
from .official_exchange import (
    CHAOS,
    DIVINE,
    EXALTED,
    default_official_exchange_shadow_service,
    poe_ninja_reference_base,
    resolve_divine_rate,
    resolve_reference_prices,
)
from .metadata import related_item_group
from .disenchant import disenchant_dust
from .poe2.metadata import (
    related_item_group as poe2_related_item_group,
    resolve_identity as resolve_poe2_identity,
)
from .poe2.authenticated_search import (
    AUTH_SETTING_KEY,
    authenticated_search_enabled,
)
from .performance import SearchPerformanceTrace, start_search_trace
from .exchange_icon_cache import ExchangeIconCache


_MAX_UNIQUE_ICON_REQUESTS = 6
DIVINE_RATE_TIMEOUT_MS = 45_000
DIVINE_RATE_RETRY_SECONDS = 4 * 60
TIER_MINIMUM_RANGE = "tier_minimum"


def _key_event_matches_hotkey(event, configured_hotkey: str) -> bool:
    """Compare one Qt key event with a saved portable hotkey string."""
    configured = canonical_hotkey_name(configured_hotkey)
    if not configured or configured == "none":
        return False
    sequence = QKeySequence(event.key() | event.modifiers().value).toString(
        QKeySequence.PortableText
    )
    return canonical_hotkey_name(sequence) == configured


def _compact_dust_amount(value: int) -> str:
    """Fit an estimated dust amount in the compact search-condition header."""
    if value >= 1_000_000:
        return f"{value / 1_000_000:.2f}".rstrip("0").rstrip(".") + "M"
    if value >= 1_000:
        return f"{value / 1_000:.1f}".rstrip("0").rstrip(".") + "K"
    return f"{value:,}"


class _TradeSignals(QObject):
    completed = Signal(object, object, int)
    partial_completed = Signal(object, int)
    cancelled = Signal(int)
    additional_completed = Signal(object, int)
    additional_failed = Signal(str, int)
    failed = Signal(str, int)
    unique_candidates_ready = Signal(object, int)
    unique_variants_ready = Signal(object, int)
    leagues_ready = Signal(object)
    poe_ninja_ready = Signal(object, object)
    reference_price_ready = Signal(object, object, object, bool)
    official_exchange_synced = Signal(str, str)
    poe_ninja_failed = Signal(object)
    related_items_ready = Signal(object, object)
    related_items_failed = Signal(object)
    divine_rate_ready = Signal(object, int, object)
    divine_rate_failed = Signal(object, int)
    augment_values_ready = Signal(object, int)
    global_mouse_pressed = Signal(int, int)
    global_mouse_moved = Signal(int, int)
    listing_detail_icon_ready = Signal(int, str, object)


_INFLUENCE_CHIPS = {
    "shaper": ("Shaper", "pseudo.pseudo_has_shaper_influence", "influence:shaper"),
    "elder": ("Elder", "pseudo.pseudo_has_elder_influence", "influence:elder"),
    "crusader": ("Crusader", "pseudo.pseudo_has_crusader_influence", "influence:crusader"),
    "hunter": ("Hunter", "pseudo.pseudo_has_hunter_influence", "influence:hunter"),
    "redeemer": ("Redeemer", "pseudo.pseudo_has_redeemer_influence", "influence:redeemer"),
    "warlord": ("Warlord", "pseudo.pseudo_has_warlord_influence", "influence:warlord"),
    "eater": ("Eater", None, "tangled_item"),
    "exarch": ("Exarch", None, "searing_item"),
}


def _user_facing_trade_error(message: str) -> str:
    normalized = message.casefold()
    too_complex = (
        "query is too complex" in normalized
        or "検索条件が複雑過ぎ" in message
        or "検索条件が複雑すぎ" in message
    )
    if not too_complex:
        return message
    return "検索条件が多すぎます。条件を減らして、もう一度検索してください。"

_HEIST_JOB_LABELS = {
    "property.heist_lockpicking": "錠前破り",
    "property.heist_brute_force": "怪力",
    "property.heist_perception": "知覚能力",
    "property.heist_demolition": "爆破",
    "property.heist_counter_thaumaturgy": "対魔術",
    "property.heist_trap_disarmament": "罠解除",
    "property.heist_agility": "敏捷性",
    "property.heist_deception": "欺瞞",
    "property.heist_engineering": "工作",
}

_MOD_COLUMN_CHECK = 0
_MOD_COLUMN_KIND = 1
_MOD_COLUMN_TIER = 2
_MOD_COLUMN_TEXT = 3
_MOD_COLUMN_MIN = 4
_MOD_COLUMN_MAX = 5
_MOD_CHECK_COLUMN_WIDTH = 40
_MOD_TIER_COLUMN_WIDTH = 62
_MOD_KIND_COLUMN_MAX_WIDTH = 104
_MOD_TEXT_COLUMN_WIDTH = 320
_MOD_VALUE_EDITOR_WIDTH = 48
_MOD_VALUE_LEADING_GAP = 8
_MOD_ROW_HEIGHT = 36
_EMPTY_AFFIX_ROW_HEIGHT = 64
_UNIQUE_ROLL_ROW_HEIGHT = 62
_UNIQUE_CANDIDATE_ROW_HEIGHT = 64
_UNIQUE_CANDIDATE_ROW_SPACING = 6
_UNIQUE_CANDIDATE_VISIBLE_ROWS = 3
_UNIQUE_CANDIDATE_VIEWPORT_HEIGHT = (
    _UNIQUE_CANDIDATE_ROW_HEIGHT * _UNIQUE_CANDIDATE_VISIBLE_ROWS
    + _UNIQUE_CANDIDATE_ROW_SPACING * (_UNIQUE_CANDIDATE_VISIBLE_ROWS - 1)
)
_ACTION_CLUSTER_HORIZONTAL_GAP = 6
_ACTION_CLUSTER_VERTICAL_GAP = 10
_AUTH_SEARCH_LABELS = {
    "anonymous": "検索方式：匿名",
    "authenticated": "検索方式：認証済み",
    "login_required": "検索方式：要ログイン",
    "settings": "検索方式：設定",
}
_RELATED_ITEMS_TREE_HEIGHT = 180
_RELATED_ITEMS_PRICE_HEIGHT_REDUCTION = 180
_DISPLAY_SIZE_PROFILES = {
    "small": {
        "font": 12, "width": 560, "height": 1039,
        "mod_value_font": 11,
        "mod_value_height": 26,
        "search_button_width": 105,
        "minimum_width": 540, "minimum_height": 620,
        "mod_height": 230, "price_height": 434,
        "button_v_padding": 5, "button_h_padding": 9,
    },
    "medium": {
        "font": 14, "width": 650, "height": 1039,
        "mod_value_font": 12,
        "mod_value_height": 30,
        "search_button_width": 122,
        "minimum_width": 610, "minimum_height": 620,
        "mod_height": 250, "price_height": 434,
        "button_v_padding": 6, "button_h_padding": 11,
    },
    "large": {
        "font": 16, "width": 740, "height": 1039,
        "mod_value_font": 14,
        "mod_value_height": 34,
        "search_button_width": 140,
        "minimum_width": 680, "minimum_height": 620,
        "mod_height": 270, "price_height": 434,
        "button_v_padding": 7, "button_h_padding": 13,
    },
}


def normalize_result_font_size(value) -> str:
    normalized = str(value or "medium").casefold()
    return normalized if normalized in _DISPLAY_SIZE_PROFILES else "medium"


def _outside_listing_detail_position(
    *, owner_rect: QRect, anchor_y: int, card_size: QSize,
    available_rect: QRect, gap: int = 8,
) -> QPoint:
    """Place a detail card outside its owner, preferring the left side."""
    margin = 8
    left_x = owner_rect.left() - card_size.width() - gap
    right_x = owner_rect.right() + 1 + gap
    left_fits = left_x >= available_rect.left() + margin
    right_fits = (
        right_x + card_size.width() - 1
        <= available_rect.right() - margin
    )
    if left_fits:
        x = left_x
    elif right_fits:
        x = right_x
    else:
        left_space = owner_rect.left() - available_rect.left()
        right_space = available_rect.right() - owner_rect.right()
        if left_space >= right_space:
            x = max(available_rect.left() + margin, left_x)
        else:
            x = min(
                right_x,
                available_rect.right() - margin - card_size.width() + 1,
            )
    minimum_y = available_rect.top() + margin
    maximum_y = max(
        minimum_y,
        available_rect.bottom() - margin - card_size.height() + 1,
    )
    return QPoint(x, max(minimum_y, min(int(anchor_y), maximum_y)))


class _ListingDetailHoverButton(QPushButton):
    hover_changed = Signal(bool)

    def enterEvent(self, event):
        self.hover_changed.emit(True)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.hover_changed.emit(False)
        super().leaveEvent(event)


class _ListingItemDetailCard(QFrame):
    """Interactive authenticated-listing detail owned by the result window."""

    hover_changed = Signal(bool)
    close_requested = Signal()

    _RARITY_COLORS = {
        0: "#C8C8C8", 1: "#8888FF", 2: "#FFFF77", 3: "#AF6025",
        4: "#B0C8FF", 5: "#AA9E82", 6: "#FF6444", 7: "#FF6444",
        9: "#36B3E2",
    }
    _MOD_COLORS = {
        "enchant": "#B4B4FF", "implicit": "#8888FF",
        "fractured": "#A29162", "explicit": "#8888FF",
        "crafted": "#B4B4FF", "veiled": "#D7C7A3",
        "rune": "#88CCFF", "desecrated": "#D36BFF",
        "sanctified": "#FFD86B", "mutated": "#C58CFF",
    }

    def __init__(self, parent: QWidget):
        super().__init__(
            parent,
            Qt.Tool | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        owner = parent.window()
        profile = _DISPLAY_SIZE_PROFILES[normalize_result_font_size(
            getattr(owner, "_result_font_size", "medium")
        )]
        self._body_font_size = max(10, profile["font"] - 2)
        self._title_font_size = self._body_font_size + 1
        self.preferred_width = min(620, max(500, profile["width"] - 24))
        self._image_box_width = max(92, min(120, profile["width"] // 6))
        self.setObjectName("listingItemDetailCard")
        self.setStyleSheet(
            "QFrame#listingItemDetailCard { background: #090B0C; "
            "border: 1px solid #5A5144; border-radius: 3px; }"
            "QLabel { border: none; background: transparent; }"
        )
        self.setMinimumWidth(500)
        self.setMaximumWidth(620)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 8, 8, 8)
        outer.setSpacing(0)
        controls = QWidget(self)
        controls.setObjectName("listingItemDetailControls")
        controls.setFixedHeight(22)
        controls.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        controls_layout = QHBoxLayout(controls)
        controls_layout.setContentsMargins(0, 0, 0, 2)
        controls_layout.setSpacing(4)
        self._pin_status = QLabel("固定中", controls)
        self._pin_status.setObjectName("listingItemDetailPinnedStatus")
        self._pin_status.setStyleSheet(
            f"color: #6EE7C8; font-size: {max(9, self._body_font_size - 1)}px;"
        )
        self._pin_status.hide()
        controls_layout.addWidget(self._pin_status)
        controls_layout.addStretch(1)
        close_button = QPushButton("×", controls)
        close_button.setObjectName("listingItemDetailCloseButton")
        close_button.setAccessibleName("Mod詳細を閉じる")
        close_button.setToolTip("Mod詳細を閉じる")
        close_button.setFocusPolicy(Qt.NoFocus)
        close_button.setFixedSize(22, 20)
        close_button.setStyleSheet(
            "QPushButton { color: #C8C8C8; background: #151A1C; "
            "border: 1px solid #465054; border-radius: 2px; padding: 0; }"
            "QPushButton:hover { color: #FFFFFF; border-color: #6EE7C8; }"
        )
        close_button.clicked.connect(self.close_requested.emit)
        controls_layout.addWidget(close_button)
        outer.addWidget(controls)
        self._scroll = QScrollArea(self)
        self._scroll.setObjectName("listingItemDetailScroll")
        self._scroll.setFrameShape(QFrame.NoFrame)
        self._scroll.setWidgetResizable(True)
        self._content = QWidget()
        self._content.setObjectName("listingItemDetailContent")
        self._scroll.setStyleSheet(
            "QScrollArea#listingItemDetailScroll, "
            "QScrollArea#listingItemDetailScroll > QWidget > QWidget {"
            " background: #090B0C; border: none; }"
            "QWidget#listingItemDetailContent { background: #090B0C; }"
            "QScrollBar:vertical { background: #111416; width: 10px; }"
            "QScrollBar::handle:vertical { background: #49655C; min-height: 24px; }"
        )
        self._layout = QVBoxLayout(self._content)
        self._layout.setContentsMargins(5, 4, 5, 4)
        self._layout.setSpacing(5)
        self._scroll.setWidget(self._content)
        body = QWidget(self)
        body.setObjectName("listingItemDetailBody")
        body_layout = QHBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(8)
        self._image = QLabel(body)
        self._image.setObjectName("listingItemDetailImage")
        self._image.setFixedSize(
            self._image_box_width,
            round(self._image_box_width * 1.55),
        )
        self._image.setAlignment(Qt.AlignCenter)
        self._image.setStyleSheet(
            f"color: #98A39F; font-size: {max(9, self._body_font_size - 1)}px;"
        )
        self._image.hide()
        body_layout.addWidget(self._image, 0, Qt.AlignVCenter)
        body_layout.addWidget(self._scroll, 1)
        outer.addWidget(body)
        self.hide()

    def set_pinned(self, pinned: bool):
        self._pin_status.setVisible(bool(pinned))
        self.layout().activate()

    def enterEvent(self, event):
        self.hover_changed.emit(True)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.hover_changed.emit(False)
        super().leaveEvent(event)

    def set_detail(self, detail: ListingItemDetail, listed_times: int = 1):
        self.set_image_pending("")
        while self._layout.count():
            child = self._layout.takeAt(0)
            widget = child.widget()
            if widget is not None:
                widget.deleteLater()

        title = QLabel("\n".join(
            part for part in (detail.name, detail.base_type) if part
        ))
        title.setObjectName("listingItemDetailTitle")
        title.setAlignment(Qt.AlignCenter)
        title.setWordWrap(True)
        title.setTextInteractionFlags(Qt.TextSelectableByMouse)
        title.setStyleSheet(
            f"color: {self._RARITY_COLORS.get(detail.frame_type, '#C8C8C8')}; "
            f"font-weight: 700; font-size: {self._title_font_size}px; "
            "padding: 7px; border: 1px solid #5A5144;"
        )
        self._layout.addWidget(title)

        if detail.sockets:
            socket_text = " — ".join(
                f"G{group + 1}:{colour or '?'}" for colour, group in detail.sockets
            )
            self._add_section("ソケット / リンク", (socket_text,), "#C8C8C8")
        self._add_section("プロパティ", detail.properties, "#C8C8C8")
        self._add_requirements_section(detail.requirements)
        headings = {
            "enchant": "エンチャント", "implicit": "暗黙",
            "fractured": "フラクチャー", "explicit": "明示",
            "crafted": "クラフト", "veiled": "ヴェール",
            "rune": "ルーン", "desecrated": "冒涜",
            "sanctified": "聖別", "mutated": "変異",
        }
        for kind, heading in headings.items():
            mods = tuple(mod for mod in detail.mods if mod.kind == kind)
            self._add_mod_section(
                heading, mods, self._MOD_COLORS.get(kind, "#D5DDDA"),
            )
        self._add_section("状態", detail.states, "#D7C7A3")
        if listed_times > 1:
            note = QLabel(f"同条件の出品 ×{listed_times}（先頭1件を表示）")
            note.setAlignment(Qt.AlignCenter)
            note.setStyleSheet(
                f"color: #98A39F; font-size: {max(9, self._body_font_size - 1)}px;"
            )
            self._layout.addWidget(note)
        self._layout.addStretch(1)

    def set_image_pending(self, icon_url: str):
        icon_url = str(icon_url or "").strip()
        self._image.clear()
        self._image.setProperty("iconUrl", icon_url)
        if not icon_url:
            self._image.hide()
            return
        self._image.setText("画像読込中…")
        self._image.show()

    def apply_image(self, icon_url: str, result):
        if self._image.property("iconUrl") != icon_url:
            return
        if result is None or getattr(result, "is_placeholder", False):
            self.set_image_pending("")
            return
        try:
            image_data = result.path.read_bytes()
        except (AttributeError, OSError):
            self.set_image_pending("")
            return
        pixmap = QPixmap()
        if not pixmap.loadFromData(image_data):
            self.set_image_pending("")
            return
        scaled = pixmap.scaled(
            self._image.width() - 8,
            self._image.height() - 8,
            Qt.KeepAspectRatio,
            Qt.SmoothTransformation,
        )
        self._image.clear()
        self._image.setProperty("iconUrl", icon_url)
        self._image.setPixmap(scaled)
        self._image.show()

    def _add_heading(self, heading: str):
        heading_label = QLabel(heading)
        heading_label.setAlignment(Qt.AlignCenter)
        heading_label.setStyleSheet(
            f"color: #98A39F; font-size: {max(9, self._body_font_size - 1)}px; "
            "padding-top: 3px; border-top: 1px solid #403A34;"
        )
        self._layout.addWidget(heading_label)

    def _add_section(self, heading: str, rows: tuple[str, ...], color: str):
        if not rows:
            return
        self._add_heading(heading)
        for row in rows:
            label = QLabel(str(row))
            label.setAlignment(Qt.AlignCenter)
            label.setWordWrap(True)
            label.setTextInteractionFlags(Qt.TextSelectableByMouse)
            label.setStyleSheet(
                f"color: {color}; font-size: {self._body_font_size}px;"
            )
            self._layout.addWidget(label)

    def _add_requirements_section(self, rows: tuple[str, ...]):
        if not rows:
            return
        self._add_heading("要求値")
        label = QLabel("　　".join(str(row) for row in rows))
        label.setObjectName("listingItemDetailRequirements")
        label.setAlignment(Qt.AlignCenter)
        label.setWordWrap(False)
        label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        label.setStyleSheet(
            f"color: #C8C8C8; font-size: {self._body_font_size}px;"
        )
        label.setFixedHeight(label.sizeHint().height())
        self._layout.addWidget(label)

    def _add_mod_section(
        self, heading: str, mods: tuple[ListingItemMod, ...], color: str,
    ):
        if not mods:
            return
        self._add_heading(heading)
        metrics = QFontMetrics(self.font())
        tier_width = max(
            54,
            max((
                metrics.horizontalAdvance(f"[{mod.tier}]") + 8
                for mod in mods if mod.tier
            ), default=0),
        )
        for mod in mods:
            row = QWidget(self._content)
            row.setObjectName("listingItemDetailModRow")
            row.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            layout = QHBoxLayout(row)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(6)
            leading = QWidget(row)
            leading.setFixedWidth(tier_width)
            layout.addWidget(leading)
            text = QLabel(mod.text, row)
            text.setObjectName("listingItemDetailModText")
            text.setAlignment(Qt.AlignCenter)
            text.setWordWrap(False)
            text.setMinimumWidth(0)
            text.setTextInteractionFlags(Qt.TextSelectableByMouse)
            text.setToolTip(mod.text)
            text.setStyleSheet(
                f"color: {color}; font-size: {self._body_font_size}px;"
            )
            layout.addWidget(text, 1)
            tier = QLabel(f"[{mod.tier}]" if mod.tier else "", row)
            tier.setObjectName("listingItemDetailModTier")
            tier.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            tier.setFixedWidth(tier_width)
            tier.setTextInteractionFlags(Qt.TextSelectableByMouse)
            tier_color = poe_trade_tier_color(mod.tier, color)
            tier.setStyleSheet(
                f"color: {tier_color}; font-size: {self._body_font_size}px;"
            )
            layout.addWidget(tier)
            self._layout.addWidget(row)


def _auto_mod_layout_sizes(
    *, profile_height: int, profile_mod_height: int,
    profile_price_height: int, minimum_price_height: int,
    content_height: int, available_height: int, minimum_height: int,
) -> tuple[int, int, int]:
    """Mod行へ価格欄の高さも振り替え、ウィンドウを作業領域内へ収める。"""
    wanted_mod_height = max(profile_mod_height, content_height)
    fixed_height = profile_height - profile_mod_height - profile_price_height
    wanted_window_height = fixed_height + wanted_mod_height + profile_price_height
    window_height = min(
        wanted_window_height,
        max(minimum_height, available_height - 16),
    )
    flexible_height = max(
        80 + minimum_price_height,
        window_height - fixed_height,
    )
    # Mod条件を優先する。ただし検索結果が操作不能にならない最低高は残す。
    mod_height = min(
        wanted_mod_height,
        max(80, flexible_height - minimum_price_height),
    )
    price_height = max(
        minimum_price_height,
        min(profile_price_height, flexible_height - mod_height),
    )
    return mod_height, price_height, window_height
_SPECIAL_CHIP_FILTER_IDS = {
    "property.map_tier", "property.area_level", "property.heist_wings",
    "property.base_percentile",
    "property.map_blighted", "property.map_uberblighted",
    "property.map_completion_reward",
}


def _roll_decimal_places(value: float, decimal: bool) -> int:
    """Match Awakened's stat-specific display precision."""
    if not decimal or abs(value) >= 10:
        return 0
    return 2 if abs(value) < 2.3 else 1


def _rounded_slider_value(value: float, decimal: bool, *, upper: bool) -> float:
    places = _roll_decimal_places(value, decimal)
    scale = 10 ** places
    adjusted = value * scale
    rounded = math.ceil(adjusted - 1e-9) if upper else math.floor(adjusted + 1e-9)
    return rounded / scale


class _UniqueRollSlider(QWidget):
    """Qt counterpart of Awakened's StatRollSlider for comparable unique rolls."""

    valueCommitted = Signal(object, object)

    def __init__(
        self, bounds: tuple[float, float], roll: float, better: int,
        decimal: bool, parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._low, self._high = bounds
        self._roll = min(max(roll, self._low), self._high)
        self._better = better
        self._decimal = decimal
        self._minimum: float | None = None
        self._maximum: float | None = None
        self._preview: float | None = None
        self._dragging = False
        self.setMinimumHeight(24)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("クリックまたはドラッグで検索値を調整")

    def searchValues(self) -> tuple[float | None, float | None]:
        return self._minimum, self._maximum

    def setSearchValues(self, minimum: float | None, maximum: float | None):
        self._minimum = minimum
        self._maximum = maximum
        self.update()

    def _value_at(self, x: float) -> float:
        width = max(1.0, float(self.width()))
        ratio = min(1.0, max(0.0, x / width))
        raw = self._low + (self._high - self._low) * ratio
        value = _rounded_slider_value(
            raw, self._decimal, upper=self._better < 0,
        )
        return min(self._high, max(self._low, value))

    def _position(self, value: float) -> float:
        span = self._high - self._low
        if span <= 0:
            return 0.0
        return min(
            float(self.width()),
            max(0.0, (value - self._low) / span * self.width()),
        )

    @staticmethod
    def _format(value: float) -> str:
        return f"{value:g}"

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return super().mousePressEvent(event)
        self._dragging = True
        self._preview = self._value_at(event.position().x())
        self.update()
        event.accept()

    def mouseMoveEvent(self, event):
        if not self._dragging:
            return super().mouseMoveEvent(event)
        self._preview = self._value_at(event.position().x())
        self.update()
        event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.LeftButton or not self._dragging:
            return super().mouseReleaseEvent(event)
        self._preview = self._value_at(event.position().x())
        if self._better > 0:
            self._minimum, self._maximum = self._preview, None
        else:
            self._minimum, self._maximum = None, self._preview
        self._dragging = False
        self._preview = None
        self.update()
        self.valueCommitted.emit(self._minimum, self._maximum)
        event.accept()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = self.rect().adjusted(0, 3, -1, -3)
        painter.setPen(QPen(QColor("#46504D"), 1))
        painter.setBrush(QColor("#202628"))
        painter.drawRoundedRect(rect, 3, 3)

        active = self._preview
        if active is None:
            active = self._minimum if self._better > 0 else self._maximum
        if active is not None:
            x = int(self._position(active))
            fill = QRect(
                x if self._better > 0 else 0,
                rect.top(),
                max(1, rect.right() - x + 1) if self._better > 0 else max(1, x),
                rect.height(),
            )
            painter.setPen(Qt.NoPen)
            gradient = QLinearGradient(fill.left(), 0, fill.right(), 0)
            if self._better > 0:
                gradient.setColorAt(0.0, QColor("#7f8781"))
                gradient.setColorAt(1.0, QColor("#eef1ed"))
            else:
                gradient.setColorAt(0.0, QColor("#eef1ed"))
                gradient.setColorAt(1.0, QColor("#7f8781"))
            painter.setBrush(gradient)
            painter.drawRoundedRect(fill, 3, 3)

        roll_x = int(self._position(self._roll))
        painter.setPen(QPen(QColor("#111111"), 2))
        painter.drawLine(roll_x, rect.top(), roll_x, rect.bottom())

        metrics = painter.fontMetrics()
        low, high = self._format(self._low), self._format(self._high)
        labels = [
            (rect.left() + 1, low),
            (rect.right() - metrics.horizontalAdvance(high) - 8, high),
        ]
        if self._dragging and self._preview is not None:
            preview = self._format(self._preview)
            labels.append(
                (
                    rect.center().x()
                    - (metrics.horizontalAdvance(preview) + 8) // 2,
                    preview,
                )
            )
        for left, text in labels:
            box = QRect(
                left,
                rect.top() + 1,
                metrics.horizontalAdvance(text) + 8,
                rect.height() - 2,
            )
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor("#151a19"))
            painter.drawRoundedRect(box, 3, 3)
            painter.setPen(QColor("#edf3ee"))
            painter.drawText(box, Qt.AlignCenter, text)


def _is_valdo_map(item) -> bool:
    return (
        item.category == "map"
        and (item.base_type or "").strip().casefold()
        in {"valdo map", "ヴァルドマップ"}
    )


_FILTER_KIND_LABELS = {
    "explicit": "明示",
    "prefix": "プレフィックス",
    "suffix": "サフィックス",
    "prefix_suffix": "プレフィックス／サフィックス",
    "crafted": "クラフト",
    "fractured": "フラクチャー",
    "implicit": "暗黙",
    "enchant": "エンチャント",
    "veiled": "ヴェール",
    "desecrated": "冒涜",
    "necropolis": "ネクロポリス",
    "imbued": "注入",
    "foulborn": "ファウルボーン",
    "vestigial": "痕跡",
    "essence": "エッセンス",
    "infamous": "悪名高い",
    "rareonly": "レアのみ",
    "corrupted": "コラプト",
    "catalyst": "カタリスト",
    "volatile": "ヴォラタイル・ヴァール",
    "reflecting": "リフレクティング・ミスト",
    "eldritch": "エルドリッチ",
    "synthesised": "シンセシス",
    "delve": "デルブ",
    "incursion": "インカージョン",
    "veiled": "ヴェール",
    "shaper": "シェイパー",
    "elder": "エルダー",
    "hunter": "ハンター",
    "warlord": "ウォーロード",
    "redeemer": "リディーマー",
    "crusader": "クルセーダー",
    "pseudo": "疑似",
    "property": "アイテム特性",
    "base": "ベース",
    "cluster": "クラスター",
    "craft": "クラフト",
    "expedition": "エクスペディション",
    "flask hybrid": "フラスコ複合",
    "gem": "ジェム",
    "heist": "ハイスト",
    "influence": "インフルエンス",
    "map": "マップ",
    "map pseudo": "マップ",
    "map safety": "マップ危険",
    "sanctum": "サンクタム",
    "socket": "ソケット",
    "special": "特殊",
    "unique exception": "ユニーク例外",
    "mercenary": "MERCENARY",
}

def _filter_kind_label(stat_filter: TradeStatFilter) -> str:
    provenance_labels = tuple(
        _FILTER_KIND_LABELS[provenance]
        for provenance in stat_filter.provenance_tags
        if provenance in {
            "crafted", "fractured", "desecrated", "catalyst", "volatile",
            "reflecting", "corrupted", "rareonly",
        }
    )
    kind = (
        stat_filter.generation
        if stat_filter.generation in _FILTER_KIND_LABELS
        else stat_filter.affix
        if stat_filter.affix in {"prefix", "suffix"}
        else stat_filter.kind
    )
    kind_label = _FILTER_KIND_LABELS.get(kind, "特殊")
    if provenance_labels:
        labels = (
            (kind_label, *provenance_labels)
            if kind not in {"explicit", "implicit", "prefix", "suffix"}
            else provenance_labels
        )
        return "／".join(dict.fromkeys(labels))
    return kind_label


def _replace_filters_with_special_chips(
    filters: tuple[TradeStatFilter, ...],
    influence_filters: tuple[TradeStatFilter, ...],
    special_filters: tuple[TradeStatFilter, ...],
) -> tuple[TradeStatFilter, ...]:
    """専用チップへ移した条件を、元のフィルターと二重送信しない。"""
    replaced_ids = _SPECIAL_CHIP_FILTER_IDS | {
        row.stat_id for row in influence_filters + special_filters
    }
    return tuple(
        row for row in filters
        if row.stat_id not in replaced_ids and row.kind != "influence"
    ) + influence_filters + special_filters


def _influence_chip_icon(label: str, active: bool) -> QIcon:
    """チェック、Influence画像の順で1つのボタンアイコンへ合成する。"""
    result = QPixmap(38, 20)
    result.fill(Qt.transparent)
    painter = QPainter(result)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(QColor("#E6ECEA" if active else "#737D79"))
    painter.drawText(QRect(0, 0, 16, 20), Qt.AlignCenter, "☑" if active else "☐")
    icon_path = Path(__file__).resolve().parents[2] / "assets" / "icons" / f"{label}.png"
    influence = QPixmap(str(icon_path))
    if not influence.isNull():
        painter.drawPixmap(18, 0, 20, 20, influence)
    painter.end()
    return QIcon(result)


_PRICE_CURRENCY_ICON_STEMS = {
    "chaos": "ChaosOrb",
    "divine": "DivineOrb",
    "exalted": "ExaltedOrb",
    "mirror": "MirrorofKalandra",
    "alch": "OrbofAlchemy",
    "aug": "OrbofAugmentation",
    "chance": "OrbofChance",
    "transmute": "OrbofTransmutation",
    "regal": "RegalOrb",
    "vaal": "VaalOrb",
    "annul": "OrbofAnnulment",
}
_POE2_EXTRA_PRICE_CURRENCIES = {
    "mirror", "alch", "aug", "chance", "transmute", "regal", "vaal", "annul",
}
_PRICE_CURRENCY_TOOLTIPS = {
    "chaos": "Chaos Orb",
    "divine": "Divine Orb",
    "exalted": "Exalted Orb",
    "mirror": "Mirror of Kalandra",
    "alch": "Orb of Alchemy",
    "aug": "Orb of Augmentation",
    "chance": "Orb of Chance",
    "transmute": "Orb of Transmutation",
    "regal": "Regal Orb",
    "vaal": "Vaal Orb",
    "annul": "Orb of Annulment",
}
_PRICE_LIST_CURRENCY_ICON_SIZE = 18


def _price_currency_icon_filename(currency: str, poe_version: str) -> str:
    stem = _PRICE_CURRENCY_ICON_STEMS[currency]
    return f"{stem}2.png" if poe_version == POE2 else f"{stem}.png"


def _is_poe2_exchange_price_item(item, poe_version: str) -> bool:
    return poe_version == POE2 and is_poe2_exchange_price_item(item)


def _asset_icon_path(filename: str) -> Path | None:
    """開発実行・配布EXEのどちらでも同梱アイコンを解決する。"""
    source_root = Path(__file__).resolve().parents[2]
    executable_root = Path(sys.executable).resolve().parent
    roots = (executable_root, Path(getattr(sys, "_MEIPASS", source_root)), source_root)
    for root in roots:
        path = root / "assets" / "icons" / filename
        if path.is_file():
            return path
    return None


class _FlowLayout(QLayout):
    """表示中の検索チップを利用可能な横幅で自動折り返しするレイアウト。"""

    def __init__(self, parent=None, margin: int = 0, h_spacing: int = 6, v_spacing: int = 6):
        super().__init__(parent)
        self._items = []
        self._h_spacing = h_spacing
        self._v_spacing = v_spacing
        self.setContentsMargins(margin, margin, margin, margin)

    def addItem(self, item):
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientations()

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect: QRect):
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            if item.widget() is not None and item.widget().isHidden():
                continue
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        return size + QSize(margins.left() + margins.right(), margins.top() + margins.bottom())

    def ordered_widgets(self) -> tuple[QWidget, ...]:
        return tuple(item.widget() for item in self._items if item.widget() is not None)

    def _do_layout(self, rect: QRect, *, test_only: bool) -> int:
        margins = self.contentsMargins()
        available = rect.adjusted(margins.left(), margins.top(), -margins.right(), -margins.bottom())
        x = available.x()
        y = available.y()
        line_height = 0
        for item in self._items:
            widget = item.widget()
            if widget is not None and widget.isHidden():
                continue
            hint = item.sizeHint()
            next_x = x + hint.width()
            if line_height and next_x > available.right() + 1:
                x = available.x()
                y += line_height + self._v_spacing
                next_x = x + hint.width()
                line_height = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x = next_x + self._h_spacing
            line_height = max(line_height, hint.height())
        return y + line_height - rect.y() + margins.bottom()


class _BinaryToggle(QWidget):
    """2つの状態をプルダウンなしで切り替えるセグメント型トグル。"""

    currentIndexChanged = Signal(int)

    def __init__(self, first: tuple[str, object], second: tuple[str, object], parent=None):
        super().__init__(parent)
        self._options = (first, second)
        self._current_index = 0
        self._second_available = True
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self._buttons = []
        for index, (label, _) in enumerate(self._options):
            button = QPushButton(label)
            button.setObjectName("binaryToggle")
            button.setCheckable(True)
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            button.clicked.connect(lambda checked=False, value=index: self.setCurrentIndex(value))
            layout.addWidget(button, 1)
            self._buttons.append(button)
        # 片側しか使わない場合も、2択時の1セグメントと同じ幅を保つ。
        # 非表示にした第2ボタンの代わりに、同じ伸縮率の空領域を置く。
        self._empty_segment = QWidget()
        self._empty_segment.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self._empty_segment.hide()
        layout.addWidget(self._empty_segment, 1)
        self._sync_buttons()

    def _sync_buttons(self):
        for index, button in enumerate(self._buttons):
            button.setChecked(index == self._current_index)

    def setCurrentIndex(self, index: int):
        index = 1 if index == 1 and self._second_available else 0
        if index == self._current_index:
            self._sync_buttons()
            return
        self._current_index = index
        self._sync_buttons()
        self.currentIndexChanged.emit(index)

    def currentData(self):
        return self._options[self._current_index][1]

    def currentText(self) -> str:
        return self._options[self._current_index][0]

    def itemData(self, index: int):
        return self._options[index][1]

    def itemText(self, index: int) -> str:
        return self._options[index][0]

    def setItemText(self, index: int, text: str):
        if index not in (0, 1):
            raise IndexError(index)
        options = list(self._options)
        options[index] = (str(text), options[index][1])
        self._options = tuple(options)
        self._buttons[index].setText(str(text))

    def setItemData(self, index: int, data):
        if index not in (0, 1):
            raise IndexError(index)
        options = list(self._options)
        options[index] = (options[index][0], data)
        self._options = tuple(options)

    def count(self) -> int:
        return 2 if self._second_available else 1

    def setSecondAvailable(self, available: bool):
        self._second_available = available
        self._buttons[1].setVisible(available)
        self._empty_segment.setVisible(not available)
        if not available and self._current_index == 1:
            self.setCurrentIndex(0)


class _CycleButton(QPushButton):
    """1つのボタンで複数の検索状態を順番に切り替える。"""

    currentIndexChanged = Signal(int)

    def __init__(self, options: tuple[tuple[str, object, bool], ...], parent=None):
        super().__init__(parent)
        if not options:
            raise ValueError("options must not be empty")
        self._options = options
        self._current_index = 0
        self.setObjectName("cycleToggle")
        self.clicked.connect(self._advance)
        self._sync_state()

    def _advance(self):
        self.setCurrentIndex((self._current_index + 1) % len(self._options))

    def _sync_state(self):
        label, _, alert = self._options[self._current_index]
        self.setText(label)
        # チェック表示を持たない状態チップも、現在選択中の検索方針として
        # 常に有効色で表示する。状態によってAPI条件が未指定になる場合でも、
        # UI上ではユーザーが選んだ方針であることを明確にする。
        self.setProperty("active", True)
        self.setProperty("alert", alert)
        self.style().unpolish(self)
        self.style().polish(self)

    def setCurrentIndex(self, index: int):
        index = int(index) % len(self._options)
        if index == self._current_index:
            self._sync_state()
            return
        self._current_index = index
        self._sync_state()
        self.currentIndexChanged.emit(index)

    def currentData(self):
        return self._options[self._current_index][1]

    def currentText(self) -> str:
        return self._options[self._current_index][0]

    def itemData(self, index: int):
        return self._options[index][1]

    def itemText(self, index: int) -> str:
        return self._options[index][0]

    def count(self) -> int:
        return len(self._options)

    def setOptions(self, options: tuple[tuple[str, object, bool], ...]):
        if not options:
            raise ValueError("options must not be empty")
        self._options = options
        self._current_index = 0
        self._sync_state()


class _AreaSegmentedControl(QWidget):
    """Logbookの最大5エリアを横並びで選ぶ専用セグメント。"""

    currentIndexChanged = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(0)
        self._buttons = []
        self._current = 0
        self.hide()

    def setLabels(self, labels):
        while self._buttons:
            self._buttons.pop().deleteLater()
        for index, label in enumerate(tuple(labels)[:5]):
            button = QPushButton(str(label))
            button.setObjectName("binaryToggle")
            button.setCheckable(True)
            button.setMinimumWidth(
                button.fontMetrics().horizontalAdvance(str(label)) + 24
            )
            button.clicked.connect(lambda checked=False, value=index: self.setCurrentIndex(value))
            self._layout.addWidget(button)
            self._buttons.append(button)
        self._current = 0
        self._sync()
        self.setVisible(bool(self._buttons))

    def setCurrentIndex(self, index):
        if not self._buttons:
            return
        index = max(0, min(int(index), len(self._buttons) - 1))
        changed = index != self._current
        self._current = index
        self._sync()
        if changed:
            self.currentIndexChanged.emit(index)

    def _sync(self):
        for index, button in enumerate(self._buttons):
            button.setChecked(index == self._current)
            button.ensurePolished()
            button.setMinimumWidth(
                button.fontMetrics().horizontalAdvance(button.text()) + 24
            )


class _NumericFilterChip(QFrame):
    """ON/OFFと最小値（必要なら最大値）を持つ共通検索チップ。"""

    def __init__(
        self, label: str, minimum: int, maximum: int, parent=None, suffix: str = "",
    ):
        super().__init__(parent)
        self.setObjectName("numericFilterTag")
        self._active = True
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 2, 6, 2)
        layout.setSpacing(1)
        self.toggle = QPushButton()
        self.toggle.setObjectName("numericFilterToggle")
        self._label = label
        self.toggle.clicked.connect(lambda: self.setActive(not self._active))
        layout.addWidget(self.toggle)
        self.minimum_edit = QLineEdit()
        self.minimum_edit.setObjectName("numericFilterEdit")
        self.minimum_edit.setValidator(QIntValidator(minimum, maximum, self.minimum_edit))
        self.minimum_edit.setProperty("wheelStepNumeric", True)
        self.minimum_edit.setAlignment(Qt.AlignCenter)
        self.minimum_edit.setFixedWidth(30)
        self.minimum_edit.textEdited.connect(lambda _text: self.setActive(True))
        layout.addWidget(self.minimum_edit)
        self.separator = QLabel("～")
        self.maximum_edit = QLineEdit()
        self.maximum_edit.setObjectName("numericFilterEdit")
        self.maximum_edit.setValidator(QIntValidator(minimum, maximum, self.maximum_edit))
        self.maximum_edit.setProperty("wheelStepNumeric", True)
        self.maximum_edit.setAlignment(Qt.AlignCenter)
        self.maximum_edit.setFixedWidth(30)
        self.maximum_edit.textEdited.connect(lambda _text: self.setActive(True))
        layout.addWidget(self.separator)
        layout.addWidget(self.maximum_edit)
        self.suffix_label = QLabel(suffix)
        self.suffix_label.setVisible(bool(suffix))
        layout.addWidget(self.suffix_label)
        self.setRangeVisible(False)
        self.setActive(True)

    def setValues(self, minimum: float | None, maximum: float | None = None):
        self.minimum_edit.setText("" if minimum is None else f"{minimum:g}")
        self.maximum_edit.setText("" if maximum is None else f"{maximum:g}")
        self.setRangeVisible(maximum is not None)

    def setLabel(self, label: str):
        self._label = str(label)
        self.setActive(self._active)

    def values(self) -> tuple[float | None, float | None]:
        minimum = self.minimum_edit.text().strip()
        maximum = self.maximum_edit.text().strip() if not self.maximum_edit.isHidden() else ""
        return (float(minimum) if minimum else None, float(maximum) if maximum else None)

    def setRangeVisible(self, visible: bool):
        self.separator.setVisible(visible)
        self.maximum_edit.setVisible(visible)

    def setActive(self, active: bool):
        self._active = bool(active)
        self.setProperty("active", self._active)
        self.toggle.setText(f"{'☑' if self._active else '☐'} {self._label}：")
        for editor in (self.minimum_edit, self.maximum_edit):
            font = editor.font()
            font.setStrikeOut(not self._active)
            editor.setFont(font)
        self.style().unpolish(self)
        self.style().polish(self)

    def isActive(self) -> bool:
        return self._active


class _RequiredNumericFilterChip(QFrame):
    """常に有効で、値だけを編集できる単一数値の検索チップ。"""

    def __init__(self, label: str, minimum: int, maximum: int, parent=None):
        super().__init__(parent)
        self.setObjectName("numericFilterTag")
        self.setProperty("active", True)
        self._minimum = minimum
        self._maximum = maximum
        self._last_valid_value = minimum
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 2, 6, 2)
        layout.setSpacing(1)
        label_widget = QLabel(f"{label}：")
        label_widget.setObjectName("numericFilterLabel")
        layout.addWidget(label_widget)
        self.value_edit = QLineEdit()
        self.value_edit.setObjectName("numericFilterEdit")
        self.value_edit.setValidator(QIntValidator(minimum, maximum, self.value_edit))
        self.value_edit.setProperty("wheelStepNumeric", True)
        self.value_edit.setAlignment(Qt.AlignCenter)
        self.value_edit.setFixedWidth(30)
        self.value_edit.editingFinished.connect(self._restore_valid_value)
        layout.addWidget(self.value_edit)

    def setValue(self, value: int):
        self._last_valid_value = int(value)
        self.value_edit.setText(str(value))

    def value(self) -> int:
        text = self.value_edit.text().strip()
        try:
            value = int(text)
        except ValueError:
            value = self._last_valid_value
        if not self._minimum <= value <= self._maximum:
            value = self._last_valid_value
        return value

    def _restore_valid_value(self):
        value = self.value()
        self._last_valid_value = value
        self.value_edit.setText(str(value))


class _SparklineWidget(QWidget):
    """poe.ninjaの7日変動率を追加依存なしで描画する。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._points: tuple[float, ...] = ()
        self.setFixedSize(116, 24)
        self.setToolTip("poe.ninja 7日推移")

    def setPoints(self, points: tuple[float, ...]):
        self._points = tuple(points)
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor("#56615D"), 1, Qt.DashLine))
        middle = self.height() / 2
        painter.drawLine(0, round(middle), self.width(), round(middle))
        if len(self._points) < 2:
            return
        low, high = min(self._points), max(self._points)
        spread = max(high - low, 1.0)
        polygon = QPolygonF()
        for index, value in enumerate(self._points):
            x = index * (self.width() - 2) / (len(self._points) - 1) + 1
            y = 1 + (high - value) * (self.height() - 2) / spread
            polygon.append(QPointF(x, y))
        color = "#65FFCA" if self._points[-1] >= self._points[0] else "#ff6b6b"
        painter.setPen(QPen(QColor(color), 1.5))
        painter.drawPolyline(polygon)


class _PoetoreTitleBar(QWidget):
    """Small draggable title bar for the frameless price-check panel."""

    def __init__(self, window: "PoetoreWindow"):
        super().__init__(window)
        self.setObjectName("poetoreTitleBar")
        self._window = window
        self._drag_offset: QPoint | None = None
        self._drag_start_position: QPoint | None = None
        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 2, 2, 2)
        self._obs_title_label = QLabel("ぽえとれ検索ウィンドウ")
        self._obs_title_label.setObjectName("obsSearchWindowTitle")
        self._obs_title_label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._obs_title_label.hide()
        layout.addWidget(self._obs_title_label)
        self._expanded_controls = QWidget(self)
        controls_layout = QHBoxLayout(self._expanded_controls)
        controls_layout.setContentsMargins(0, 0, 0, 0)
        controls_layout.setSpacing(0)
        layout.addWidget(self._expanded_controls, 1)
        window.divine_rate_button = QPushButton("⇄ …", self._expanded_controls)
        window.divine_rate_button.setObjectName("divineRateButton")
        quote_name = "Exalted" if window.poe_version == POE2 else "Chaos"
        window.divine_rate_button.setToolTip(f"Divine Orbの{quote_name}換算早見表")
        window.divine_rate_button.setEnabled(False)
        window.divine_rate_button.hide()
        window.divine_rate_menu = QMenu(window.divine_rate_button)
        window.divine_rate_menu.setObjectName("divineRateMenu")
        window.divine_rate_button.setMenu(window.divine_rate_menu)
        controls_layout.addWidget(window.divine_rate_button)
        controls_layout.addStretch()
        controls_layout.addWidget(window.trade_league_combo)
        window.league_popup_button = QPushButton("▼", self._expanded_controls)
        window.league_popup_button.setObjectName("leaguePopupButton")
        window.league_popup_button.setToolTip("リーグ一覧を開く")
        window.league_popup_button.setFixedSize(28, 28)
        window.league_popup_button.clicked.connect(window.trade_league_combo.showPopup)
        controls_layout.addWidget(window.league_popup_button)
        controls_layout.addSpacing(4)
        window.league_refresh_button = QPushButton("再取得", self._expanded_controls)
        window.league_refresh_button.setObjectName("leagueRefreshButton")
        window.league_refresh_button.setToolTip("公式サイトからリーグ一覧を再取得")
        window.league_refresh_button.setFixedSize(62, 28)
        window.league_refresh_button.clicked.connect(
            lambda: window.refresh_trade_leagues(force_refresh=True)
        )
        controls_layout.addWidget(window.league_refresh_button)
        controls_layout.addSpacing(4)
        window.poetore_close_button = QPushButton("×", self._expanded_controls)
        window.poetore_close_button.setToolTip("閉じる")
        window.poetore_close_button.setFixedSize(28, 24)
        window.poetore_close_button.clicked.connect(window._close_and_return_to_poe)
        controls_layout.addWidget(window.poetore_close_button)

    def set_obs_collapsed(self, collapsed: bool):
        if collapsed:
            self._expanded_controls.hide()
            self._obs_title_label.show()
            self.setFixedHeight(24)
            return
        self._obs_title_label.hide()
        self._expanded_controls.show()
        self.setMinimumHeight(0)
        self.setMaximumHeight(16777215)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self._window.frameGeometry().topLeft()
            self._drag_start_position = self._window.pos()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag_offset is not None and event.buttons() & Qt.LeftButton:
            self._window.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        moved = (
            self._drag_offset is not None
            and self._drag_start_position is not None
            and self._window.pos() != self._drag_start_position
        )
        self._drag_offset = None
        self._drag_start_position = None
        if moved:
            self._window._persist_manual_result_position()
        super().mouseReleaseEvent(event)


class PoetoreWindow(QWidget):
    """貼り付け解析だけを行う、Trade API未接続のローカル試作画面。"""

    def __init__(
        self, parent=None, app_config=None, save_config=None,
        listing_detail_icon_cache=None,
    ):
        super().__init__(parent)
        self._app_config = app_config if isinstance(app_config, dict) else {}
        self.poe_version = str(self._app_config.get("poe_version", POE1))
        self._save_app_config = save_config
        self._league_refresh_started = False
        self._auto_league: str | None = None
        self._has_searched_current_item = False
        self._search_dirty = False
        self._search_generation = 0
        self._active_search_cancel_event: threading.Event | None = None
        self._active_item_key: str | None = None
        self._auto_search_queued = False
        self._unique_icon_manager = QNetworkAccessManager(self)
        self._unique_icon_manager.finished.connect(self._unique_icon_downloaded)
        self._unique_icon_requests: dict[QNetworkReply, tuple[QPushButton, str]] = {}
        self._unique_icon_queue: deque[tuple[QPushButton, str]] = deque()
        self._unique_icon_cache: dict[str, QIcon] = {}
        self._listing_detail_icon_cache = listing_detail_icon_cache
        self._owns_listing_detail_icon_cache = listing_detail_icon_cache is None
        self._listing_detail_card: _ListingItemDetailCard | None = None
        self._listing_detail_trigger_hovered = False
        self._listing_detail_card_hovered = False
        self._listing_detail_pinned_key: int | None = None
        self._listing_detail_pinned_button: QPushButton | None = None
        self._listing_detail_focus_close_guard = False
        self._listing_detail_hide_token = 0
        self._listing_detail_active_key: int | None = None
        self._listing_detail_image_token = 0
        self.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        # PoENavi本体には入力透過（クリックスルー）機能があるため、
        # ぽえとれ側では常にマウス入力を受け取れる状態を明示する。
        self.setWindowFlag(Qt.WindowTransparentForInput, False)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, False)
        # 非アクティブ表示を明示した場合だけフォーカスを奪わない。
        # Alt+Dの検索結果はAwakenedの操作可能モード同様、明示的にactivateWindow()する。
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setEnabled(True)
        # Alt+Dで表示した直後に編集欄へ文字が入らないよう、ウィンドウ自身を
        # 安全なフォーカス先にする。各入力欄は必要な時だけ個別にフォーカスする。
        self.setFocusPolicy(Qt.StrongFocus)
        self.setWindowTitle("ぽえとれ")
        self._result_font_size = normalize_result_font_size(
            self._app_config.get("poetore", {}).get("result_font_size", "medium")
        )
        profile = _DISPLAY_SIZE_PROFILES[self._result_font_size]
        self.resize(profile["width"], profile["height"])
        self.setMinimumSize(profile["minimum_width"], profile["minimum_height"])
        self.trade_league_combo = QComboBox()
        self.trade_league_combo.setEditable(True)
        # Private Leagueの直接入力は維持しつつ、ウィンドウ表示時やTab移動では
        # リーグ欄を自動フォーカス対象にしない。
        self.trade_league_combo.setFocusPolicy(Qt.ClickFocus)
        self.trade_league_combo.lineEdit().setFocusPolicy(Qt.ClickFocus)
        self.trade_league_combo.setFixedWidth(238)
        self.trade_league_combo.setMinimumContentsLength(12)
        self.trade_league_combo.setToolTip("一覧から選択、またはPrivate League IDを直接入力")
        saved_league = self._saved_trade_league()
        if self.poe_version == POE2:
            from .poe2.trade import FALLBACK_LEAGUES, default_pc_league as poe2_default_pc_league
            self._auto_league = poe2_default_pc_league(FALLBACK_LEAGUES)
            self.trade_league_combo.addItem(
                f"自動（現行SC: {self._auto_league}）", "auto"
            )
            for league in FALLBACK_LEAGUES:
                label = f"{league.id}（HC）" if league.hardcore else league.id
                self.trade_league_combo.addItem(label, league.id)
        else:
            self.trade_league_combo.addItem("自動（現行SCを取得中）", "auto")
        if saved_league != "auto" and self.trade_league_combo.findData(saved_league) < 0:
            self.trade_league_combo.addItem(saved_league, saved_league)
        if saved_league != "auto":
            self.trade_league_combo.setCurrentIndex(
                max(0, self.trade_league_combo.findData(saved_league))
            )
        self.trade_league_combo.currentIndexChanged.connect(self._persist_trade_league)
        self.trade_league_combo.lineEdit().editingFinished.connect(self._persist_trade_league)
        self._placement_context: PlacementContext | None = None
        self._poe_window_hwnd: int | None = None
        self._chat_capture_result = False
        self._chat_close_key: int | None = None
        self._focus_signal_connected = False
        self._outside_click_listener = None
        self._passive_hotkey_display = False
        self._capture_auto_hide = False
        self._heist_unique_mod_item_key: str | None = None
        self._heist_unique_mod_stable_id: str | None = None
        self._heist_trinket_mod_item_key: str | None = None
        self._heist_trinket_mod_filters = ()
        self._capture_hotkey = str(
            self._app_config.get("hotkeys", {}).get("poetore_capture", "alt+d")
        )
        self._auto_hide_hotkey_released = False
        self._auto_hide_origin: QPoint | None = None
        self._auto_hide_interactive = False
        self._obs_streaming_mode = False
        self._obs_collapsed = False
        self._obs_transitioning = False
        self._auth_status_override: str | None = None
        self._helper_update_controller = None
        self._pending_helper_search = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self._panel = QFrame(self)
        self._panel.setObjectName("poetorePanel")
        panel_layout = QVBoxLayout(self._panel)
        panel_layout.setContentsMargins(10, 5, 10, 9)
        panel_layout.setSpacing(7)
        self._title_bar = _PoetoreTitleBar(self)
        panel_layout.addWidget(self._title_bar)
        self._obs_content = QWidget(self._panel)
        self._obs_content.setObjectName("poetoreSearchContent")
        content_layout = QVBoxLayout(self._obs_content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(7)
        panel_layout.addWidget(self._obs_content)
        layout.addWidget(self._panel)

        self.item_header = QFrame()
        self.item_header.setObjectName("itemHeader")
        item_header_layout = QVBoxLayout(self.item_header)
        item_header_layout.setContentsMargins(10, 7, 10, 7)
        item_header_layout.setSpacing(1)
        self.item_name_label = QLabel("アイテムを読み取ってください")
        self.item_name_label.setObjectName("itemName")
        self.base_scope_toggle = _BinaryToggle(("ベース名", True), ("同一クラスすべて", False))
        self.base_scope_toggle.setToolTip(
            "読み取ったベースタイプに絞るか、同じアイテムクラス全体から探すかを切り替えます。"
        )
        self.base_scope_toggle.currentIndexChanged.connect(self._base_scope_changed)
        self.base_scope_toggle.hide()
        self.chart_area_chip = QPushButton()
        self.chart_area_chip.setObjectName("secondaryActionButton")
        self.chart_area_chip.setProperty("mutedText", True)
        self.chart_area_chip.setCheckable(True)
        self.chart_area_chip.setChecked(True)
        self.chart_area_chip.setToolTip(
            "ONなら同じ海域、OFFならすべての海図を検索します。"
        )
        self.chart_area_chip.toggled.connect(self._chart_area_changed)
        self.chart_area_chip.hide()
        self.runemastered_tag = QFrame()
        self.runemastered_tag.setObjectName("runemasteredTag")
        self.runemastered_tag.setFixedWidth(126)
        runemastered_layout = QHBoxLayout(self.runemastered_tag)
        runemastered_layout.setContentsMargins(8, 2, 6, 2)
        runemastered_layout.setSpacing(1)
        self.runemastered_chip = QPushButton("☑ ルーンマスター")
        self.runemastered_chip.setObjectName("runemasteredToggle")
        self.runemastered_chip.setCheckable(True)
        self.runemastered_chip.setChecked(True)
        self.runemastered_chip.setToolTip(
            "ONならルーンマスター版、OFFなら通常版のベースを検索します。"
        )
        self.runemastered_chip.toggled.connect(self._runemastered_changed)
        runemastered_layout.addWidget(self.runemastered_chip)
        self.runemastered_tag.hide()
        self.corrupted_combo = _CycleButton((
            ("コラプトのみ", "only", True),
            ("非コラプトのみ", False, False),
            ("コラプト品含む", True, False),
        ))
        self.corrupted_combo.setToolTip("クリックするたびにコラプト条件を切り替えます")
        self.corrupted_combo.setCurrentIndex(1)
        item_header_layout.addWidget(self.item_name_label)
        item_scope_layout = QHBoxLayout()
        item_scope_layout.setContentsMargins(0, 0, 0, 0)
        item_scope_layout.setSpacing(6)
        item_scope_layout.addWidget(self.base_scope_toggle, stretch=1)
        item_scope_layout.addStretch()
        item_scope_layout.addWidget(self.chart_area_chip)
        item_scope_layout.addWidget(self.corrupted_combo)
        item_header_layout.addLayout(item_scope_layout)
        content_layout.addWidget(self.item_header)

        # poe.ninjaデータ取得は後続タスク。先に共通情報階層と差し込み口を固定する。
        self.poe_ninja_price_panel = QFrame()
        self.poe_ninja_price_panel.setObjectName("poeNinjaPricePanel")
        ninja_layout = QHBoxLayout(self.poe_ninja_price_panel)
        ninja_layout.setContentsMargins(8, 5, 8, 5)
        ninja_layout.setSpacing(8)
        self.poe_ninja_price_label = QLabel("poe.ninja 参考価格")
        self.poe_ninja_price_label.setObjectName("poeNinjaPriceLabel")
        self.poe_ninja_price_value = QLabel("—")
        self.poe_ninja_price_value.setObjectName("poeNinjaPriceValue")
        self.poe_ninja_price_multiplier = QLabel("×")
        self.poe_ninja_price_multiplier.setObjectName("poeNinjaPriceMultiplier")
        self.poe_ninja_currency_icon = QLabel()
        self.poe_ninja_currency_icon.setObjectName("poeNinjaCurrencyIcon")
        self.poe_ninja_currency_icon.setFixedSize(28, 28)
        self.poe_ninja_currency_icon.setAlignment(Qt.AlignCenter)
        self.poe_ninja_trend_label = QLabel("")
        self.poe_ninja_trend_label.setObjectName("poeNinjaTrendLabel")
        self.poe_ninja_trend_chart = _SparklineWidget()
        # 旧テスト・後続実装から差し込み口を参照できる別名。
        self.poe_ninja_trend_placeholder = self.poe_ninja_trend_chart
        self.poe_ninja_open_button = QPushButton("poe.ninja  ↗")
        self.poe_ninja_open_button.setObjectName("poeNinjaOpenButton")
        self.poe_ninja_open_button.clicked.connect(self._open_poe_ninja_url)
        ninja_layout.addStretch()
        ninja_layout.addWidget(self.poe_ninja_price_label)
        ninja_layout.addWidget(self.poe_ninja_price_value)
        ninja_layout.addWidget(self.poe_ninja_price_multiplier)
        ninja_layout.addWidget(self.poe_ninja_currency_icon)
        ninja_layout.addWidget(self.poe_ninja_trend_label)
        ninja_layout.addWidget(self.poe_ninja_trend_chart)
        ninja_layout.addWidget(self.poe_ninja_open_button)
        self.poe_ninja_price_panel.hide()
        content_layout.addWidget(self.poe_ninja_price_panel)

        self.disenchant_dust_panel = QFrame()
        self.disenchant_dust_panel.setObjectName("disenchantDustPanel")
        dust_layout = QHBoxLayout(self.disenchant_dust_panel)
        dust_layout.setContentsMargins(8, 3, 8, 3)
        dust_layout.setSpacing(6)
        self.disenchant_dust_label = QLabel("ダスト")
        self.disenchant_dust_label.setObjectName("disenchantDustLabel")
        self.disenchant_dust_value = QLabel("—")
        self.disenchant_dust_value.setObjectName("disenchantDustValue")
        dust_layout.addWidget(self.disenchant_dust_label)
        dust_layout.addWidget(self.disenchant_dust_value)
        self.disenchant_dust_panel.setSizePolicy(
            QSizePolicy.Maximum, QSizePolicy.Fixed,
        )
        self.disenchant_dust_panel.hide()

        self.related_items_panel = QFrame()
        self.related_items_panel.setObjectName("relatedItemsPanel")
        related_layout = QVBoxLayout(self.related_items_panel)
        related_layout.setContentsMargins(8, 6, 8, 6)
        related_layout.setSpacing(4)
        related_title = QLabel("関連アイテムの参考価格")
        related_title.setObjectName("relatedItemsTitle")
        related_layout.addWidget(related_title)
        self.related_items_tree = QTreeWidget()
        self.related_items_tree.setObjectName("relatedItemsTree")
        self.related_items_tree.setColumnCount(2)
        self.related_items_tree.setHeaderLabels(("アイテム", "価格"))
        self.related_items_tree.setRootIsDecorated(True)
        self.related_items_tree.setAlternatingRowColors(True)
        self.related_items_tree.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.related_items_tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.related_items_tree.header().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.related_items_tree.setMaximumHeight(_RELATED_ITEMS_TREE_HEIGHT)
        related_layout.addWidget(self.related_items_tree)
        self.related_items_panel.hide()
        content_layout.addWidget(self.related_items_panel)

        top_options = QHBoxLayout()
        top_options.setSpacing(6)
        self.trade_preset_combo = _BinaryToggle(
            ("完成品", PRESET_FINISHED), ("ベースアイテム", PRESET_BASE),
        )
        self.trade_preset_combo.currentIndexChanged.connect(self._trade_preset_changed)
        # 検索プリセットは左半分だけを使い、下のMod表との視線移動を短くする。
        # 切替候補がない場合は固定状態を説明するだけのボタンを出さず、同じ幅の空白を
        # 残して右側のMod数値コントロールの位置を動かさない。
        top_options.addWidget(self.trade_preset_combo, 1)
        self.trade_preset_placeholder = QWidget()
        self.trade_preset_placeholder.hide()
        top_options.addWidget(self.trade_preset_placeholder, 1)
        top_options.addStretch(1)
        self.search_range_combo = QComboBox()
        self.search_range_combo.setObjectName("filterControl")
        self.search_range_combo.addItem("Mod数値：完全一致", 0)
        if self.poe_version == POE2:
            self.search_range_combo.addItem(
                "Mod数値：同Tier下限", TIER_MINIMUM_RANGE,
            )
        for percent in (5, 10, 15, 20, 30, 50):
            self.search_range_combo.addItem(
                f"Mod数値：-{percent}%まで許容", percent,
            )
        saved_range = self._app_config.get("poetore", {}).get("search_stat_range", 10)
        if saved_range != TIER_MINIMUM_RANGE:
            try:
                saved_range = int(saved_range)
            except (TypeError, ValueError):
                saved_range = 10
        index = self.search_range_combo.findData(saved_range)
        self.search_range_combo.setCurrentIndex(index if index >= 0 else 2)
        self.search_range_combo.setToolTip(
            "各Modの読取値を基準に、どこまで低い数値を検索に含めるか設定します。\n"
            "例：読取値100・-10%まで許容 → 最小値90で検索\n"
            "同Tierの最低値では直接Modを同一Tierの下限にし、集約条件は右の許容率を使います。\n"
            "ユニーク品はModの可変範囲を基準に調整します。"
        )
        self.search_range_combo.currentIndexChanged.connect(self._search_range_changed)
        top_options.addWidget(self.search_range_combo)
        self.tier_fallback_combo = QComboBox()
        self.tier_fallback_combo.setObjectName("filterControl")
        for percent in (0, 5, 10, 15, 20, 30, 50):
            self.tier_fallback_combo.addItem(
                f"Tierなし：-{percent}%", percent,
            )
        saved_fallback = self._app_config.get("poetore", {}).get(
            "search_stat_tier_fallback", 10,
        )
        try:
            saved_fallback = int(saved_fallback)
        except (TypeError, ValueError):
            saved_fallback = 10
        fallback_index = self.tier_fallback_combo.findData(saved_fallback)
        self.tier_fallback_combo.setCurrentIndex(
            fallback_index if fallback_index >= 0 else 2
        )
        self.tier_fallback_combo.setToolTip(
            "Pseudo・DPS・防御値など、単一Tierを持たない条件に使う許容率です。"
        )
        self.tier_fallback_combo.currentIndexChanged.connect(
            self._tier_fallback_changed
        )
        self.tier_fallback_combo.setVisible(
            self.search_range_combo.currentData() == TIER_MINIMUM_RANGE
        )
        top_options.addWidget(self.tier_fallback_combo)
        self.magic_rarity_toggle = _BinaryToggle(
            ("非ユニーク", False), ("マジック完全一致", True),
        )
        self.magic_rarity_toggle.setToolTip(
            "マジックのベースアイテムだけに絞る場合は「マジック完全一致」を選択"
        )
        self.magic_rarity_toggle.hide()
        self.rarity_condition_chip = QPushButton()
        self.rarity_condition_chip.setObjectName("readonlyFilterChip")
        self.rarity_condition_chip.setEnabled(False)
        self.rarity_condition_chip.hide()
        self.tablet_rarity_combo = _CycleButton((
            ("非ユニーク", "nonunique", False),
        ))
        self.tablet_rarity_combo.setToolTip(
            "クリックするたびに石板のレアリティ条件を切り替えます"
        )
        self.tablet_rarity_combo.hide()

        self.trade_status_combo = QComboBox()
        self.trade_status_combo.setObjectName("filterControl")
        self.trade_status_combo.setProperty("compactAction", True)
        self.trade_status_combo.setProperty("mutedText", True)
        self.trade_status_combo.addItem("インスタントバイアウトのみ", "instant")
        self.trade_status_combo.addItem("インスタント＋対面", "available")
        self.trade_status_combo.addItem("対面トレードのみ", "online")
        self.trade_status_combo.addItem("オフライン出品も含む", "offline")
        self.trade_currency_combo = QComboBox()
        self.trade_currency_combo.setObjectName("filterControl")
        self.trade_currency_combo.setProperty("compactAction", True)
        self.trade_currency_combo.setProperty("mutedText", True)
        self.trade_currency_combo.addItem("すべての通貨", "any")
        if self.poe_version == POE2:
            if authenticated_search_enabled(self._app_config):
                self.trade_currency_combo.addItem(
                    "全通貨・換算順", "any_converted"
                )
            self.trade_currency_combo.addItem("高貴・カオス・神", "exalted_chaos_divine")
            self.trade_currency_combo.addItem("高貴なオーブのみ", "exalted")
            self.trade_currency_combo.addItem("神のオーブのみ", "divine")
            self.trade_currency_combo.addItem("カオスオーブのみ", "chaos")
            self.trade_currency_combo.addItem(
                "高貴または神", "exalted_divine"
            )
            self.trade_currency_combo.addItem(
                "カオスまたは神", "chaos_divine"
            )
        else:
            self.trade_currency_combo.addItem("カオスオーブのみ", "chaos")
            self.trade_currency_combo.addItem("神のオーブのみ", "divine")
            self.trade_currency_combo.addItem(
                "カオスまたは神のオーブ", "chaos_divine"
            )
        currency_tooltips = {
            "any": "出品価格の通貨を指定しません",
            "any_converted": "ぽえとれ側で高貴なオーブ換算して安い順",
            "chaos": "カオスオーブ建ての出品のみ",
            "divine": "神のオーブ建ての出品のみ",
            "chaos_divine": "カオスオーブまたは神のオーブ建ての出品",
            "exalted": "高貴なオーブ建ての出品のみ",
            "exalted_divine": "高貴なオーブまたは神のオーブ建ての出品",
            "exalted_chaos_divine": "高貴なオーブ・カオスオーブ・神のオーブ建ての出品",
        }
        for index in range(self.trade_currency_combo.count()):
            value = str(self.trade_currency_combo.itemData(index))
            self.trade_currency_combo.setItemData(
                index, currency_tooltips[value], Qt.ToolTipRole
            )
        self.listed_within_combo = QComboBox()
        self.listed_within_combo.setObjectName("filterControl")
        self.listed_within_combo.setProperty("compactAction", True)
        self.listed_within_combo.setProperty("mutedText", True)
        for label, value in (
            ("期間指定なし", "any"), ("24時間以内", "1day"), ("3日以内", "3days"),
            ("1週間以内", "1week"), ("2週間以内", "2weeks"),
            ("1か月以内", "1month"), ("2か月以内", "2months"),
        ):
            self.listed_within_combo.addItem(label, value)
        self._remember_trade_options = bool(
            self._app_config.get("poetore", {}).get(
                "remember_trade_options", True,
            )
        )
        self._restore_trade_options()
        self._update_trade_currency_tooltip()

        unique_options = QVBoxLayout()
        self.unique_name_label = QLabel("未鑑定ユニーク候補:")
        self.unique_name_container = QWidget()
        self.unique_name_container.setObjectName("uniqueCandidateContainer")
        self.unique_name_layout = _FlowLayout(
            self.unique_name_container,
            h_spacing=6,
            v_spacing=_UNIQUE_CANDIDATE_ROW_SPACING,
        )
        self.unique_name_scroll = QScrollArea()
        self.unique_name_scroll.setObjectName("uniqueCandidateScroll")
        self.unique_name_scroll.setWidgetResizable(True)
        self.unique_name_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.unique_name_scroll.setFixedHeight(_UNIQUE_CANDIDATE_VIEWPORT_HEIGHT)
        self.unique_name_scroll.setFrameShape(QFrame.NoFrame)
        self.unique_name_scroll.setWidget(self.unique_name_container)
        self.unique_name_group = QButtonGroup(self)
        self.unique_name_group.setExclusive(True)
        self.unique_name_label.hide()
        self.unique_name_container.hide()
        self.unique_name_scroll.hide()
        unique_options.addWidget(self.unique_name_label)
        unique_options.addWidget(self.unique_name_scroll)
        variant_options = QHBoxLayout()
        self.unique_variant_label = QLabel("ユニークVariant:")
        self.unique_variant_combo = QComboBox()
        self.unique_variant_label.hide()
        self.unique_variant_combo.hide()
        variant_options.addWidget(self.unique_variant_label)
        variant_options.addWidget(self.unique_variant_combo)
        self.virtual_augment_label = QLabel("ルーン／ソウルコア構成:")
        self.virtual_augment_count_combo = QComboBox()
        self.virtual_augment_count_combo.setObjectName("filterControl")
        self.virtual_augment_count_combo.setToolTip(
            "空きソケットへの追加、または装着済みを含む全ソケットの置換を選びます。"
        )
        self.virtual_augment_combo = QComboBox()
        self.virtual_augment_combo.setMinimumWidth(220)
        self.virtual_augment_combo.setToolTip(
            "空きソケットへの追加、または全ソケットを置換した性能で検索します。\n"
            "実際のアイテムやゲーム内ソケットは変更しません。"
        )
        self.virtual_augment_label.hide()
        self.virtual_augment_count_combo.hide()
        self.virtual_augment_combo.hide()
        self.virtual_augment_count_combo.currentIndexChanged.connect(
            self._virtual_augment_count_changed
        )
        self.virtual_augment_combo.currentIndexChanged.connect(
            self._virtual_augment_changed
        )
        variant_options.addWidget(self.virtual_augment_label)
        variant_options.addWidget(self.virtual_augment_count_combo)
        variant_options.addWidget(self.virtual_augment_combo)
        variant_options.addStretch()
        unique_options.addLayout(variant_options)
        content_layout.addLayout(unique_options)

        self.filter_chip_container = QWidget()
        self.filter_chip_container.setObjectName("filterChipContainer")
        self.filter_chip_layout = _FlowLayout(self.filter_chip_container, h_spacing=6, v_spacing=6)
        self.item_level_tag = QFrame()
        self.item_level_tag.setObjectName("itemLevelTag")
        self.item_level_tag.setFixedWidth(92)
        item_level_layout = QHBoxLayout(self.item_level_tag)
        item_level_layout.setContentsMargins(8, 2, 6, 2)
        item_level_layout.setSpacing(1)
        self.item_level_toggle = QPushButton("☑ ilvl：")
        self.item_level_toggle.setObjectName("itemLevelToggle")
        self.item_level_toggle.setToolTip("クリックしてアイテムレベル条件を有効／無効にします")
        self.item_level_toggle.clicked.connect(self._toggle_item_level_filter)
        item_level_layout.addWidget(self.item_level_toggle)
        self.item_level_edit = QLineEdit()
        self.item_level_edit.setObjectName("itemLevelEdit")
        self.item_level_edit.setValidator(QIntValidator(1, 100, self.item_level_edit))
        self.item_level_edit.setProperty("wheelStepNumeric", True)
        self.item_level_edit.setAlignment(Qt.AlignCenter)
        self.item_level_edit.setFixedWidth(34)
        self.item_level_edit.setToolTip("検索対象の最小アイテムレベル（1～100）")
        self.item_level_edit.textEdited.connect(self._enable_item_level_filter)
        item_level_layout.addWidget(self.item_level_edit)
        self.item_level_range_separator = QLabel("～")
        self.item_level_range_separator.hide()
        item_level_layout.addWidget(self.item_level_range_separator)
        self.item_level_max_edit = QLineEdit()
        self.item_level_max_edit.setObjectName("itemLevelMaxEdit")
        self.item_level_max_edit.setValidator(QIntValidator(1, 100, self.item_level_max_edit))
        self.item_level_max_edit.setProperty("wheelStepNumeric", True)
        self.item_level_max_edit.setAlignment(Qt.AlignCenter)
        self.item_level_max_edit.setFixedWidth(34)
        self.item_level_max_edit.setToolTip("検索対象の最大アイテムレベル（1～100）")
        self.item_level_max_edit.textEdited.connect(self._enable_item_level_filter)
        self.item_level_max_edit.hide()
        item_level_layout.addWidget(self.item_level_max_edit)
        self.item_level_tag.hide()
        self.gem_level_tag = QFrame()
        self.gem_level_tag.setObjectName("gemLevelTag")
        self.gem_level_tag.setFixedWidth(178)
        gem_level_layout = QHBoxLayout(self.gem_level_tag)
        gem_level_layout.setContentsMargins(8, 2, 6, 2)
        gem_level_layout.setSpacing(1)
        self.gem_level_toggle = QPushButton("☑ ジェムLv：")
        self.gem_level_toggle.setObjectName("gemLevelToggle")
        self.gem_level_toggle.clicked.connect(self._toggle_gem_level_filter)
        gem_level_layout.addWidget(self.gem_level_toggle)
        self.gem_level_edit = QLineEdit()
        self.gem_level_edit.setObjectName("gemLevelEdit")
        self.gem_level_edit.setValidator(QIntValidator(1, 40, self.gem_level_edit))
        self.gem_level_edit.setProperty("wheelStepNumeric", True)
        self.gem_level_edit.setAlignment(Qt.AlignCenter)
        self.gem_level_edit.setFixedWidth(30)
        self.gem_level_edit.setToolTip("検索対象の最小ジェムレベル（1～40）")
        self.gem_level_edit.textEdited.connect(self._enable_gem_level_filter)
        gem_level_layout.addWidget(self.gem_level_edit)
        self.gem_level_range_separator = QLabel("～")
        gem_level_layout.addWidget(self.gem_level_range_separator)
        self.gem_level_max_edit = QLineEdit()
        self.gem_level_max_edit.setObjectName("gemLevelMaxEdit")
        self.gem_level_max_edit.setValidator(QIntValidator(1, 40, self.gem_level_max_edit))
        self.gem_level_max_edit.setProperty("wheelStepNumeric", True)
        self.gem_level_max_edit.setAlignment(Qt.AlignCenter)
        self.gem_level_max_edit.setFixedWidth(30)
        self.gem_level_max_edit.setToolTip("検索対象の最大ジェムレベル（1～40）")
        self.gem_level_max_edit.textEdited.connect(self._enable_gem_level_filter)
        gem_level_layout.addWidget(self.gem_level_max_edit)
        self.gem_level_tag.hide()
        self.gem_quality_tag = QFrame()
        self.gem_quality_tag.setObjectName("gemQualityTag")
        self.gem_quality_tag.setFixedWidth(116)
        gem_quality_layout = QHBoxLayout(self.gem_quality_tag)
        gem_quality_layout.setContentsMargins(8, 2, 6, 2)
        gem_quality_layout.setSpacing(1)
        self.gem_quality_toggle = QPushButton("☑ 品質：")
        self.gem_quality_toggle.setObjectName("gemQualityToggle")
        self.gem_quality_toggle.clicked.connect(self._toggle_gem_quality_filter)
        gem_quality_layout.addWidget(self.gem_quality_toggle)
        self.gem_quality_edit = QLineEdit()
        self.gem_quality_edit.setObjectName("gemQualityEdit")
        self.gem_quality_edit.setValidator(QIntValidator(0, 100, self.gem_quality_edit))
        self.gem_quality_edit.setProperty("wheelStepNumeric", True)
        self.gem_quality_edit.setAlignment(Qt.AlignCenter)
        self.gem_quality_edit.setFixedWidth(30)
        self.gem_quality_edit.textEdited.connect(self._enable_gem_quality_filter)
        gem_quality_layout.addWidget(self.gem_quality_edit)
        self.gem_quality_tag.hide()
        self.gem_socket_tag = QFrame()
        self.gem_socket_tag.setObjectName("gemSocketTag")
        self.gem_socket_tag.setFixedWidth(150)
        gem_socket_layout = QHBoxLayout(self.gem_socket_tag)
        gem_socket_layout.setContentsMargins(8, 2, 6, 2)
        gem_socket_layout.setSpacing(1)
        self.gem_socket_toggle = QPushButton("☑ Gem Socket：")
        self.gem_socket_toggle.setObjectName("gemSocketToggle")
        self.gem_socket_toggle.clicked.connect(self._toggle_gem_socket_filter)
        gem_socket_layout.addWidget(self.gem_socket_toggle)
        self.gem_socket_edit = QLineEdit()
        self.gem_socket_edit.setObjectName("gemSocketEdit")
        self.gem_socket_edit.setValidator(QIntValidator(1, 10, self.gem_socket_edit))
        self.gem_socket_edit.setProperty("wheelStepNumeric", True)
        self.gem_socket_edit.setAlignment(Qt.AlignCenter)
        self.gem_socket_edit.setFixedWidth(24)
        self.gem_socket_edit.textEdited.connect(self._enable_gem_socket_filter)
        gem_socket_layout.addWidget(self.gem_socket_edit)
        self.gem_socket_tag.hide()
        self.links_tag = QFrame()
        self.links_tag.setObjectName("linksTag")
        self.links_tag.setFixedWidth(116)
        links_layout = QHBoxLayout(self.links_tag)
        links_layout.setContentsMargins(8, 2, 6, 2)
        links_layout.setSpacing(1)
        self.links_toggle = QPushButton("☑ リンク：")
        self.links_toggle.setObjectName("linksToggle")
        self.links_toggle.clicked.connect(self._toggle_links_filter)
        links_layout.addWidget(self.links_toggle)
        self.links_edit = QLineEdit()
        self.links_edit.setObjectName("linksEdit")
        self.links_edit.setValidator(QIntValidator(1, 6, self.links_edit))
        self.links_edit.setProperty("wheelStepNumeric", True)
        self.links_edit.setAlignment(Qt.AlignCenter)
        self.links_edit.setFixedWidth(24)
        self.links_edit.textEdited.connect(self._enable_links_filter)
        links_layout.addWidget(self.links_edit)
        self.links_tag.hide()
        self.influence_chips = {}
        self._influence_chip_enabled = {}
        for influence, (label, _stat_id, _item_flag) in _INFLUENCE_CHIPS.items():
            button = QPushButton(label)
            button.setObjectName("influenceChip")
            button.setIcon(_influence_chip_icon(label, False))
            button.setIconSize(QSize(38, 20))
            button.clicked.connect(
                lambda checked=False, value=influence: self._toggle_influence_filter(value)
            )
            button.hide()
            self.influence_chips[influence] = button
        self.unidentified_chip = _CycleButton(
            (("未鑑定のみ", True, False), ("未鑑定を含む", False, False)),
        )
        self.unidentified_chip.hide()
        self.unidentified_tier_chip = _RequiredNumericFilterChip(
            "未鑑定Tier", 1, 99,
        )
        self.unidentified_tier_chip.setToolTip(
            "コピー元のTierを初期値にして、検索するTierを変更できます"
        )
        self.unidentified_tier_chip.hide()
        self.viscera_slot_chip = QPushButton()
        self.viscera_slot_chip.setObjectName("readonlyFilterChip")
        self.viscera_slot_chip.setEnabled(False)
        self.viscera_slot_chip.hide()
        self.viscera_grade_chip = QPushButton()
        self.viscera_grade_chip.setObjectName("readonlyFilterChip")
        self.viscera_grade_chip.setEnabled(False)
        self.viscera_grade_chip.hide()
        self.veiled_chip = _CycleButton(
            (("同一Veiled Modあり", True, False), ("Veiled指定なし", False, False)),
        )
        self.veiled_chip.hide()
        self.foil_chip = _CycleButton(
            (("Foil Unique", True, False), ("通常Unique", False, False)),
        )
        self.foil_chip.hide()
        self.map_area_chip = QPushButton()
        self.map_area_chip.setObjectName("readonlyFilterChip")
        self.map_area_chip.setEnabled(False)
        self.map_area_chip.setToolTip("コピー元から判定した検索対象のマップエリア")
        self.map_area_chip.hide()
        self.map_tier_chip = _NumericFilterChip("Tier", 1, 17)
        self.map_tier_chip.setFixedWidth(116)
        self.nightmare_map_chip = QPushButton("ナイトメア")
        self.nightmare_map_chip.setObjectName("readonlyFilterChip")
        self.nightmare_map_chip.setEnabled(False)
        self.nightmare_map_chip.hide()
        self.base_percentile_chip = _NumericFilterChip(
            "ベース防御値", 0, 100, suffix="%",
        )
        self.base_percentile_chip.setFixedWidth(174)
        self.area_level_chip = _NumericFilterChip("Area Lv", 1, 100)
        self.heist_wings_chip = _NumericFilterChip("公開Wing", 1, 4)
        self.heist_job_chip = _NumericFilterChip("Job Lv", 1, 5)
        self.cluster_passives_chip = _NumericFilterChip("パッシブ数", 1, 35)
        for chip in (
            self.map_tier_chip, self.base_percentile_chip,
            self.area_level_chip, self.heist_wings_chip, self.heist_job_chip,
            self.cluster_passives_chip,
        ):
            chip.hide()
        self.blighted_chip = QPushButton()
        self.blighted_chip.setObjectName("readonlyFilterChip")
        self.blighted_chip.hide()
        self.completion_reward_chip = QPushButton()
        self.completion_reward_chip.setObjectName("readonlyFilterChip")
        self.completion_reward_chip.hide()
        self.gem_variant_chip = QPushButton()
        self.gem_variant_chip.setObjectName("readonlyFilterChip")
        self.gem_variant_chip.setEnabled(False)
        self.gem_variant_chip.hide()
        self.heist_target_chip = QPushButton()
        self.heist_target_chip.setObjectName("readonlyFilterChip")
        self.heist_target_chip.setEnabled(False)
        self.heist_target_chip.hide()
        self.cluster_enchant_chip = QPushButton()
        self.cluster_enchant_chip.setObjectName("readonlyFilterChip")
        self.cluster_enchant_chip.setEnabled(False)
        self.cluster_enchant_chip.hide()
        self.cluster_socket_chip = QPushButton()
        self.cluster_socket_chip.setObjectName("readonlyFilterChip")
        self.cluster_socket_chip.setEnabled(False)
        self.cluster_socket_chip.hide()
        self.logbook_area_selector = _AreaSegmentedControl()
        self.logbook_area_selector.currentIndexChanged.connect(self._logbook_area_changed)
        self.logbook_area_container = QWidget()
        self.logbook_area_container.setObjectName("logbookAreaContainer")
        logbook_area_layout = QHBoxLayout(self.logbook_area_container)
        logbook_area_layout.setContentsMargins(0, 0, 0, 0)
        logbook_area_layout.setSpacing(0)
        logbook_area_layout.addWidget(self.logbook_area_selector, 0, Qt.AlignLeft)
        logbook_area_layout.addStretch()
        self.logbook_area_container.hide()
        self.split_combo = _CycleButton(
            (("スプリット品含む", True, False), ("非スプリット", False, False)),
        )
        self.split_combo.hide()
        self.mirrored_combo = _CycleButton(
            (("ミラー品含む", True, False), ("ミラー品を除外", False, False)),
        )
        self.mirrored_combo.hide()
        self.sanctified_combo = _CycleButton((
            ("聖別品のみ", "only", False),
            ("非聖別品のみ", False, False),
            ("聖別品含む", True, False),
        ))
        self.sanctified_combo.setToolTip("クリックするたびに聖別化条件を切り替えます")
        self.sanctified_combo.hide()
        self._filter_chips = (
            ("map_area", self.map_area_chip),
            ("viscera_slot", self.viscera_slot_chip),
            ("viscera_grade", self.viscera_grade_chip),
            ("links", self.links_tag),
            ("nightmare_map", self.nightmare_map_chip),
            ("map_tier", self.map_tier_chip),
            ("completion_reward", self.completion_reward_chip),
            ("area_level", self.area_level_chip),
            ("heist_wings", self.heist_wings_chip),
            ("heist_job", self.heist_job_chip),
            ("heist_target", self.heist_target_chip),
            ("cluster_enchant", self.cluster_enchant_chip),
            ("cluster_passives", self.cluster_passives_chip),
            ("cluster_sockets", self.cluster_socket_chip),
            ("blighted", self.blighted_chip),
            ("item_level", self.item_level_tag),
            ("base_percentile", self.base_percentile_chip),
            ("gem_variant", self.gem_variant_chip),
            ("gem_level", self.gem_level_tag),
            ("quality", self.gem_quality_tag),
            ("runemastered", self.runemastered_tag),
            ("gem_sockets", self.gem_socket_tag),
            *((f"influence_{name}", self.influence_chips[name]) for name in _INFLUENCE_CHIPS),
            ("rarity", self.rarity_condition_chip),
            ("magic_rarity", self.magic_rarity_toggle),
            ("tablet_rarity", self.tablet_rarity_combo),
            ("unidentified", self.unidentified_chip),
            ("unidentified_tier", self.unidentified_tier_chip),
            ("veiled", self.veiled_chip),
            ("foil", self.foil_chip),
            ("mirrored", self.mirrored_combo),
            ("sanctified", self.sanctified_combo),
            ("split", self.split_combo),
        )
        for _name, chip in self._filter_chips:
            self.filter_chip_layout.addWidget(chip)
        content_layout.addWidget(self.filter_chip_container)
        content_layout.addLayout(top_options)
        content_layout.addWidget(self.logbook_area_container)

        self.weapon_property_label = QLabel("武器性能・検索Mod")
        self.weapon_property_label.setObjectName("sectionTitle")
        self.weapon_dps_label = QLabel()
        self.weapon_dps_label.setObjectName("weaponDpsSummary")
        self.weapon_dps_label.hide()
        self.weapon_property_header = QHBoxLayout()
        self.weapon_property_header.setContentsMargins(0, 0, 0, 0)
        self.weapon_property_header.setSpacing(8)
        self.weapon_property_header.addWidget(self.weapon_property_label)
        self.weapon_property_header.addWidget(self.weapon_dps_label)
        self.weapon_property_header.addStretch(1)
        self.weapon_property_header.addWidget(self.disenchant_dust_panel)
        content_layout.addLayout(self.weapon_property_header)
        self.clear_mod_conditions_button = QPushButton("一覧のチェックを全て選択")
        self.clear_mod_conditions_button.setObjectName("secondaryActionButton")
        self.clear_mod_conditions_button.setProperty("mutedText", True)
        self.clear_mod_conditions_button.setToolTip(
            "上の条件一覧のみ。ilvlなどの基本条件は変更しません"
        )
        self.clear_mod_conditions_button.clicked.connect(
            self._toggle_all_mod_condition_checks
        )

        self._debug_parse_area = QWidget()
        self._debug_parse_area.hide()
        self.input_edit = QPlainTextEdit()
        self.input_edit.setPlaceholderText("ここにアイテムの詳細コピー文を貼り付けます")
        self.result_tree = QTreeWidget()
        self.result_tree.setHeaderLabels(["項目", "解析結果"])
        self.result_tree.setAlternatingRowColors(True)
        self.result_tree.setRootIsDecorated(True)
        self.result_tree.setUniformRowHeights(True)
        self.result_tree.setEditTriggers(QAbstractItemView.NoEditTriggers)
        header = self.result_tree.header()
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        debug_layout = QVBoxLayout(self._debug_parse_area)
        debug_layout.addWidget(self.input_edit)
        debug_layout.addWidget(self.result_tree)
        content_layout.addWidget(self._debug_parse_area)
        self.mod_filter_tree = QTreeWidget()
        self.mod_filter_tree.setHeaderLabels([
            "", "種別", "ティア", "検索条件", "最小", "最大",
        ])
        self.mod_filter_tree.setRootIsDecorated(False)
        # 検索条件は行ごとの色分けをせず、同じ暗色背景で一覧性を保つ。
        self.mod_filter_tree.setAlternatingRowColors(False)
        # 行選択は使わない。Mod文章クリックはチェック切替だけを行い、
        # セルウィジェット（最小・最大欄）と選択背景の見た目が分離しないようにする。
        self.mod_filter_tree.setSelectionMode(QAbstractItemView.NoSelection)
        self.mod_filter_tree.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.mod_filter_tree.setVerticalScrollMode(QAbstractItemView.ScrollPerItem)
        self.mod_filter_tree.setMinimumHeight(profile["mod_height"])
        mod_header = self.mod_filter_tree.header()
        mod_header.hide()
        # Qtは既定で最終列を余白まで伸ばす。最大欄ではなくMod文章欄へ
        # 余った幅を渡すため、最終列の自動伸長を無効化する。
        mod_header.setStretchLastSection(False)
        mod_header.setSectionResizeMode(_MOD_COLUMN_CHECK, QHeaderView.Fixed)
        self.mod_filter_tree.setColumnWidth(
            _MOD_COLUMN_CHECK, _MOD_CHECK_COLUMN_WIDTH
        )
        mod_header.setSectionResizeMode(
            _MOD_COLUMN_KIND,
            QHeaderView.Fixed if self.poe_version == POE2 else QHeaderView.ResizeToContents,
        )
        mod_header.setSectionResizeMode(_MOD_COLUMN_TIER, QHeaderView.Fixed)
        self.mod_filter_tree.setColumnWidth(_MOD_COLUMN_TIER, _MOD_TIER_COLUMN_WIDTH)
        # 操作列を常に表示領域内へ収め、余った幅だけをMod文章へ割り当てる。
        # 固定幅の文章列は狭い画面で横スクロールを発生させ、最大欄へ
        # フォーカスした際に一覧全体が右へ移動する原因になる。
        mod_header.setSectionResizeMode(_MOD_COLUMN_TEXT, QHeaderView.Stretch)
        mod_header.setSectionResizeMode(_MOD_COLUMN_MIN, QHeaderView.ResizeToContents)
        mod_header.setSectionResizeMode(_MOD_COLUMN_MAX, QHeaderView.ResizeToContents)
        self.mod_filter_tree.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.mod_filter_tree.itemClicked.connect(
            self._toggle_mod_condition_from_text
        )
        content_layout.addWidget(self.mod_filter_tree, stretch=3)
        self.mod_conditions_toggle = QPushButton("mod条件をたたむ∧")
        self.mod_conditions_toggle.setObjectName("secondaryActionButton")
        self.mod_conditions_toggle.setProperty("mutedText", True)
        self.mod_conditions_toggle.setToolTip("Mod検索条件の一覧を折りたたむ")
        self.mod_conditions_toggle.clicked.connect(self._toggle_mod_conditions)
        self.hidden_mods_toggle = QPushButton("隠し候補を表示")
        self.hidden_mods_toggle.setObjectName("secondaryActionButton")
        self.hidden_mods_toggle.setProperty("mutedText", True)
        self.hidden_mods_toggle.setCheckable(True)
        self.hidden_mods_toggle.setToolTip(
            "数値が固定され、同じアイテム同士の価格比較に影響しないため、\n"
            "通常は隠している検索候補を表示します。"
        )
        self.hidden_mods_toggle.toggled.connect(self._toggle_hidden_mods)
        self.mod_sources_toggle = QPushButton("計算元Modを表示")
        self.mod_sources_toggle.setObjectName("secondaryActionButton")
        self.mod_sources_toggle.setProperty("mutedText", True)
        self.mod_sources_toggle.setCheckable(True)
        self.mod_sources_toggle.setToolTip(
            "合計ライフや防御力など、複数の数値をまとめた検索条件について、\n"
            "計算に使われた元のMod文章を表示します。"
        )
        self.mod_sources_toggle.toggled.connect(self._toggle_mod_sources)
        self.mercenary_supports_toggle = QPushButton("傭兵のサポートジェムを表示")
        self.mercenary_supports_toggle.setObjectName("secondaryActionButton")
        self.mercenary_supports_toggle.setProperty("mutedText", True)
        self.mercenary_supports_toggle.setCheckable(True)
        self.mercenary_supports_toggle.setToolTip(
            "傭兵の召喚状に含まれるサポートジェムの検索条件を表示します"
        )
        self.mercenary_supports_toggle.toggled.connect(
            self._toggle_mercenary_supports
        )
        self.mercenary_supports_toggle.hide()
        mod_conditions_actions = QHBoxLayout()
        mod_conditions_actions.setContentsMargins(0, 0, 0, 0)
        mod_conditions_actions.setSpacing(_ACTION_CLUSTER_HORIZONTAL_GAP)
        mod_conditions_actions.addWidget(self.mod_conditions_toggle)
        mod_conditions_actions.addWidget(self.clear_mod_conditions_button)
        mod_conditions_actions.addWidget(self.hidden_mods_toggle)
        mod_conditions_actions.addWidget(self.mod_sources_toggle)
        mod_conditions_actions.addStretch()
        self.mod_conditions_actions_layout = mod_conditions_actions
        self.mercenary_supports_actions_widget = QWidget()
        mercenary_supports_actions = QHBoxLayout(
            self.mercenary_supports_actions_widget
        )
        mercenary_supports_actions.setContentsMargins(0, 0, 0, 0)
        mercenary_supports_actions.setSpacing(_ACTION_CLUSTER_HORIZONTAL_GAP)
        mercenary_supports_actions.addWidget(self.mercenary_supports_toggle)
        mercenary_supports_actions.addStretch()
        self.mercenary_supports_actions_widget.hide()
        self.mercenary_supports_actions_layout = mercenary_supports_actions
        self.mod_warning = QLabel("")
        self.mod_warning.setWordWrap(True)
        self.mod_warning.setStyleSheet("color: #d6a84b;")
        self.mod_warning.hide()
        content_layout.addWidget(self.mod_warning)
        self.search_scope_notice = QLabel("")
        self.search_scope_notice.setWordWrap(True)
        self.search_scope_notice.setStyleSheet("color: #d6a84b;")
        self.search_scope_notice.hide()
        content_layout.addWidget(self.search_scope_notice)

        action_row = QHBoxLayout()
        action_row.setContentsMargins(0, 0, 0, 0)
        action_row.setSpacing(_ACTION_CLUSTER_HORIZONTAL_GAP)
        action_row.setAlignment(Qt.AlignLeft)
        self.trade_action_layout = action_row
        self.price_button = QPushButton("検索")
        self.price_button.setObjectName("primaryButton")
        self.price_button.clicked.connect(self.search_current_item)
        action_row.addWidget(self.price_button)
        action_row.addWidget(self.trade_status_combo)
        action_row.addWidget(self.trade_currency_combo)
        action_row.addWidget(self.listed_within_combo)
        self.remember_trade_options_checkbox = QCheckBox("選択を記憶")
        self.remember_trade_options_checkbox.setObjectName(
            "rememberTradeOptionsCheckbox"
        )
        self.remember_trade_options_checkbox.setToolTip(
            "ONの間は取引方式・通貨・出品期間の選択を記憶します"
        )
        Styles.apply_checkbox_style(
            self.remember_trade_options_checkbox,
            checked_color="#257A64",
            match_native_indicator=True,
        )
        self.remember_trade_options_checkbox.setStyleSheet(
            self.remember_trade_options_checkbox.styleSheet()
            + "QCheckBox#rememberTradeOptionsCheckbox { color: #E6ECEA; }"
        )
        self.remember_trade_options_checkbox.setChecked(
            self._remember_trade_options
        )
        action_row.addWidget(self.remember_trade_options_checkbox)
        self.trade_url_button = QPushButton("公式トレード  ↗")
        self.trade_url_button.setObjectName("filterActionButton")
        self.trade_url_button.setProperty("compactAction", True)
        self.trade_url_button.setProperty("mutedText", True)
        self.trade_url_button.setToolTip("日本語公式Tradeをブラウザで開く")
        self.trade_url_button.setEnabled(False)
        self.trade_url_button.clicked.connect(self._open_trade_url)
        action_row.addWidget(self.trade_url_button)

        self.price_status = QLabel("検索条件を読み取っています…")
        self.price_status.setWordWrap(True)
        self.price_status.setObjectName("priceStatus")
        status_row = QHBoxLayout()
        status_row.setContentsMargins(0, 0, 0, 0)
        status_row.setSpacing(_ACTION_CLUSTER_HORIZONTAL_GAP)
        status_row.addWidget(self.price_status, stretch=1)
        self.helper_update_button = QPushButton("更新して検索")
        self.helper_update_button.clicked.connect(self._start_search_helper_update)
        status_row.addWidget(self.helper_update_button)
        self.helper_update_button.hide()
        self.helper_update_later_button = QPushButton("あとで")
        self.helper_update_later_button.clicked.connect(self._defer_search_helper_update)
        status_row.addWidget(self.helper_update_later_button)
        self.helper_update_later_button.hide()
        self.auth_search_button = QPushButton()
        self.auth_search_button.setObjectName("filterActionButton")
        self.auth_search_button.setProperty("compactAction", True)
        self.auth_search_button.clicked.connect(
            self._open_authenticated_search_settings
        )
        status_row.addWidget(self.auth_search_button)
        self._refresh_authenticated_search_button()
        self.price_status_layout = status_row
        action_cluster = QVBoxLayout()
        action_cluster.setContentsMargins(0, 0, 0, 0)
        action_cluster.setSpacing(_ACTION_CLUSTER_VERTICAL_GAP)
        action_cluster.addLayout(mod_conditions_actions)
        action_cluster.addWidget(self.mercenary_supports_actions_widget)
        action_cluster.addLayout(action_row)
        action_cluster.addLayout(status_row)
        self.action_cluster_layout = action_cluster
        content_layout.addLayout(action_cluster)
        self._set_price_status_layout(compact=False)
        self.price_list = QTreeWidget()
        self.price_list.setObjectName("priceList")
        self.price_list.setHeaderLabels(["価格", "出品日時"])
        self.price_list.setRootIsDecorated(False)
        self.price_list.setAlternatingRowColors(True)
        self.price_list.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.price_list.setMinimumHeight(profile["price_height"])
        price_header = self.price_list.header()
        price_header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        price_header.setSectionResizeMode(1, QHeaderView.Stretch)
        content_layout.addWidget(self.price_list, stretch=2)
        self.virtual_augment_cost_label = QLabel("")
        self.virtual_augment_cost_label.setObjectName("virtualAugmentCost")
        self.virtual_augment_cost_label.setToolTip(
            "検索で仮挿入した素材のカレンシー交換の直近価格を優先し、"
            "取得できない場合はpoe.ninja参考価格で計算した目安です。"
        )
        self.virtual_augment_cost_label.hide()
        content_layout.addWidget(self.virtual_augment_cost_label)
        self.installed_augment_recovery_panel = QWidget()
        self.installed_augment_recovery_panel.setObjectName("installedAugmentRecovery")
        recovery_layout = QVBoxLayout(self.installed_augment_recovery_panel)
        recovery_layout.setContentsMargins(0, 0, 0, 0)
        recovery_layout.setSpacing(1)
        self.installed_augment_recovery_value = QLabel("")
        self.installed_augment_recovery_comparison = QLabel("")
        self.installed_augment_recovery_hint = QLabel(
            "オーグメント抽出に価値がある可能性あり"
        )
        self.installed_augment_recovery_hint.setStyleSheet("color: #79b8b2;")
        for label in (
            self.installed_augment_recovery_value,
            self.installed_augment_recovery_comparison,
            self.installed_augment_recovery_hint,
        ):
            recovery_layout.addWidget(label)
        self.installed_augment_recovery_panel.setToolTip(
            "コピー元装備の装着素材と抽出のオーブはカレンシー交換の直近価格を"
            "優先し、取得できない場合はpoe.ninja参考価格を使用して、"
            "出品最安と比較した目安です。"
        )
        self.installed_augment_recovery_panel.hide()
        self.additional_results_button = QPushButton("次の10件を取得")
        self.additional_results_button.setObjectName("filterActionButton")
        self.additional_results_button.clicked.connect(self._fetch_additional_results)
        self.additional_results_button.hide()
        additional_results_row = QHBoxLayout()
        additional_results_row.setContentsMargins(0, 0, 0, 0)
        additional_results_row.addStretch()
        additional_results_row.addWidget(self.additional_results_button)
        additional_results_row.addStretch()
        self.additional_results_layout = additional_results_row
        content_layout.addLayout(additional_results_row)
        content_layout.addWidget(self.installed_augment_recovery_panel)
        resize_row = QHBoxLayout()
        resize_row.addStretch()
        resize_row.addWidget(QSizeGrip(self))
        content_layout.addLayout(resize_row)
        self.apply_result_display_size()
        self._trade_signals = _TradeSignals(self)
        self._trade_signals.completed.connect(self._search_completed)
        self._trade_signals.partial_completed.connect(self._search_partially_completed)
        self._trade_signals.cancelled.connect(self._search_cancelled)
        self._trade_signals.additional_completed.connect(self._additional_results_completed)
        self._trade_signals.additional_failed.connect(self._additional_results_failed)
        self._trade_signals.failed.connect(self._show_price_error)
        self._trade_signals.unique_candidates_ready.connect(self._show_unique_candidates)
        self._trade_signals.unique_variants_ready.connect(self._show_unique_variants)
        self._trade_signals.leagues_ready.connect(self._show_trade_leagues)
        self._trade_signals.poe_ninja_ready.connect(self._show_poe_ninja_price)
        self._trade_signals.reference_price_ready.connect(self._show_reference_price)
        self._trade_signals.official_exchange_synced.connect(
            self._refresh_reference_price_after_official_sync
        )
        self._trade_signals.poe_ninja_failed.connect(self._hide_poe_ninja_price)
        self._trade_signals.related_items_ready.connect(self._show_related_items)
        self._trade_signals.related_items_failed.connect(self._hide_related_items)
        self._trade_signals.divine_rate_ready.connect(
            self._accept_divine_rate_result
        )
        self._trade_signals.divine_rate_failed.connect(
            self._reject_divine_rate_result
        )
        self._trade_signals.augment_values_ready.connect(self._show_augment_values)
        self._trade_signals.global_mouse_pressed.connect(self._handle_global_mouse_press)
        self._trade_signals.global_mouse_moved.connect(self._handle_global_mouse_move)
        self._trade_signals.listing_detail_icon_ready.connect(
            self._apply_listing_detail_icon
        )
        self._trade_base_type = None
        self._trade_item_name = None
        self._parsed_item = None
        self._parsed_item_source_text: str | None = None
        self._parsed_item_poe_version: str | None = None
        self._preset_item_key = None
        self._state_item_key = None
        self._base_scope_item_key = None
        self._tablet_rarity_item_key = None
        self._runemastered_item_key = None
        self._unique_selector_item_key = None
        self._last_trade_url = ""
        self._last_poe_ninja_url = ""
        self._poe_ninja_item_key = None
        self._poe_ninja_performance_traces = {}
        self._pending_performance_trace = None
        self._current_performance_trace = None
        self._search_performance_traces = {}
        self._divine_rate_key = None
        self._divine_rate_retry_after = 0.0
        self._divine_rate_generation = 0
        self._divine_rate_pending_generation = None
        self._divine_rate_watchdog = QTimer(self)
        self._divine_rate_watchdog.setSingleShot(True)
        self._divine_rate_watchdog.timeout.connect(
            self._divine_rate_request_timed_out
        )
        self._official_exchange_timer = QTimer(self)
        self._official_exchange_timer.setInterval(60 * 60 * 1000)
        self._official_exchange_timer.timeout.connect(
            self._queue_official_exchange_shadow_sync
        )
        self._official_exchange_timer.start()
        self._connect_search_trigger_signals()
        self.installEventFilter(self)
        for child in self.findChildren(QWidget):
            child.installEventFilter(self)

    def _connect_search_trigger_signals(self):
        """Awakened準拠の検索待ち・即時再検索トリガーを接続する。"""
        for control in (
            self.trade_preset_combo, self.base_scope_toggle, self.magic_rarity_toggle,
            self.tablet_rarity_combo,
            self.corrupted_combo, self.unidentified_chip, self.veiled_chip,
            self.foil_chip, self.split_combo, self.mirrored_combo,
            self.sanctified_combo,
            self.logbook_area_selector,
        ):
            control.currentIndexChanged.connect(self._mark_search_dirty)
        for button in (
            self.item_level_toggle, self.gem_level_toggle, self.gem_quality_toggle,
            self.gem_socket_toggle,
            self.links_toggle, *self.influence_chips.values(),
        ):
            button.clicked.connect(self._mark_search_dirty)
        for editor in (
            self.item_level_edit, self.item_level_max_edit,
            self.gem_level_edit, self.gem_level_max_edit,
            self.gem_quality_edit, self.gem_socket_edit, self.links_edit,
        ):
            editor.textEdited.connect(self._mark_search_dirty)
        for chip in (
            self.map_tier_chip, self.base_percentile_chip, self.area_level_chip,
            self.heist_wings_chip, self.heist_job_chip, self.cluster_passives_chip,
        ):
            chip.toggle.clicked.connect(self._mark_search_dirty)
            chip.minimum_edit.textEdited.connect(self._mark_search_dirty)
            chip.maximum_edit.textEdited.connect(self._mark_search_dirty)
        self.unique_name_group.buttonClicked.connect(self._mark_search_dirty)
        self.unique_variant_combo.currentIndexChanged.connect(self._mark_search_dirty)
        for combo in (
            self.trade_status_combo, self.trade_currency_combo, self.listed_within_combo,
        ):
            combo.currentIndexChanged.connect(self._auto_search_after_trade_option_change)
            combo.currentIndexChanged.connect(self._fit_compact_action_widths)
        self.trade_status_combo.currentIndexChanged.connect(self._persist_trade_options)
        self.trade_currency_combo.currentIndexChanged.connect(self._persist_trade_options)
        self.listed_within_combo.currentIndexChanged.connect(
            self._persist_trade_options
        )
        self.remember_trade_options_checkbox.toggled.connect(
            self._remember_trade_options_changed
        )
        self.trade_currency_combo.currentIndexChanged.connect(
            self._update_trade_currency_tooltip
        )
        self.trade_league_combo.currentIndexChanged.connect(
            self._auto_search_after_trade_option_change
        )
        self.trade_league_combo.lineEdit().editingFinished.connect(
            self._auto_search_after_trade_option_change
        )

    def _set_price_status_layout(self, *, compact: bool):
        """Keep guidance full-width and use the second row only for compact results."""
        self.remember_trade_options_checkbox.setVisible(compact)
        target_layout = (
            self.price_status_layout if compact else self.trade_action_layout
        )
        other_layout = (
            self.trade_action_layout if compact else self.price_status_layout
        )
        if target_layout.indexOf(self.trade_url_button) < 0:
            other_layout.removeWidget(self.trade_url_button)
            target_layout.addWidget(self.trade_url_button)

    def _set_price_status(self, text: str, *, compact: bool = False):
        """Show status text; new call sites safely default to full-width guidance."""
        self.price_status.setText(text)
        self._set_price_status_layout(compact=compact)

    def _refresh_authenticated_search_button(self):
        if self.poe_version != POE2:
            self.auth_search_button.hide()
            return
        self._sync_authenticated_currency_option()
        self.auth_search_button.show()
        enabled = authenticated_search_enabled(self._app_config)
        state = self._auth_status_override or ("authenticated" if enabled else "anonymous")
        visual_state = state if state in _AUTH_SEARCH_LABELS else "settings"
        self.auth_search_button.setText(_AUTH_SEARCH_LABELS[visual_state])
        self.auth_search_button.setProperty("authState", visual_state)
        tooltips = {
            "anonymous": "現在は匿名で価格検索します",
            "authenticated": "現在は認証済み価格検索を使用します",
            "login_required": "認証済み価格検索を使うには再ログインが必要です",
            "settings": "価格検索の認証設定を確認します",
        }
        self.auth_search_button.setToolTip(
            f"{tooltips[visual_state]}\nクリックして認証設定を開く"
        )
        self.auth_search_button.style().unpolish(self.auth_search_button)
        self.auth_search_button.style().polish(self.auth_search_button)

    def _sync_authenticated_currency_option(self):
        """Expose local all-currency conversion only in authenticated mode."""
        if self.poe_version != POE2:
            return
        combo = self.trade_currency_combo
        index = combo.findData("any_converted")
        enabled = authenticated_search_enabled(self._app_config)
        if enabled and index < 0:
            combo.insertItem(1, "全通貨・換算順", "any_converted")
            combo.setItemData(
                1,
                "ぽえとれ側で高貴なオーブ換算して安い順",
                Qt.ToolTipRole,
            )
            return
        if enabled or index < 0:
            return

        was_selected = combo.currentData() == "any_converted"
        previous_blocked = combo.blockSignals(True)
        combo.removeItem(index)
        if was_selected:
            combo.setCurrentIndex(combo.findData("any"))
        combo.blockSignals(previous_blocked)
        if was_selected:
            self._persist_trade_options()
            self._mark_search_dirty()
        self._update_trade_currency_tooltip()

    def _open_authenticated_search_settings(self):
        from src.ui.poetore_authenticated_search_dialog import (
            AuthenticatedSearchDialog,
        )

        poetore = self._app_config.setdefault("poetore", {})
        current = poetore.get(AUTH_SETTING_KEY)
        dialog = AuthenticatedSearchDialog(self, settings=current)
        dialog.exec()
        poetore[AUTH_SETTING_KEY] = dialog.settings()
        self._auth_status_override = None
        if self._save_app_config is not None:
            self._save_app_config(self._app_config)
        self._refresh_authenticated_search_button()
        self._fit_compact_action_widths()

    def _wait_for_search_helper_update(self, launch_search) -> bool:
        from .poe2.webview2_helper_pack import PACK_VERSION, legacy_pack_needs_update
        from .poe2.webview2_login_poc import is_webview2_login_poc_available

        if (sys.platform != "win32" or is_webview2_login_poc_available()
                or not legacy_pack_needs_update()):
            return False
        self._pending_helper_search = launch_search
        self.price_button.setEnabled(True)
        controller = self._helper_update_controller
        if controller is not None and controller.status.state in {
            "checking", "downloading", "installing",
        }:
            self._show_search_helper_update_progress(controller.status)
            return True
        settings = self._app_config.setdefault("poetore", {})
        first = settings.get("helper_update_notice_version") != PACK_VERSION
        if first:
            settings["helper_update_notice_version"] = PACK_VERSION
            if self._save_app_config is not None:
                self._save_app_config(self._app_config)
        self._set_price_status(
            "認証済み検索に必要な更新があります\n"
            "一部のアイテム名が文字化けし、検索できなくなる不具合を修正するための更新です。"
            "更新が終わると、今の条件で検索を再開します。通常はログインし直す必要はありません。"
            if first else "認証済み検索を続けるには更新が必要です。"
        )
        self.helper_update_button.show()
        self.helper_update_later_button.setVisible(first)
        return True

    def _defer_search_helper_update(self):
        self.helper_update_later_button.hide()
        self._set_price_status("認証済み検索を続けるには更新が必要です。")

    def _start_search_helper_update(self):
        from .poe2.webview2_helper_pack import WebView2HelperPackController

        if self._pending_helper_search is None:
            return
        if self._helper_update_controller is None:
            self._helper_update_controller = WebView2HelperPackController(self)
            self._helper_update_controller.status_changed.connect(
                self._show_search_helper_update_progress,
            )
        self._set_price_status("認証済み検索に必要な更新を確認しています…")
        self.helper_update_button.hide()
        self.helper_update_later_button.hide()
        self._helper_update_controller.ensure_started()

    def _show_search_helper_update_progress(self, status):
        if self._pending_helper_search is None:
            return
        if status.state in {"checking", "downloading", "installing"}:
            self.helper_update_button.hide()
            self.helper_update_later_button.hide()
            self._set_price_status("認証済み検索に必要な更新を取得しています…")
        elif status.state == "ready":
            launch = self._pending_helper_search
            self._pending_helper_search = None
            self.helper_update_button.hide()
            self.helper_update_later_button.hide()
            launch()
        elif status.state in {"error", "idle"}:
            self._set_price_status("更新できませんでした。「更新して検索」から再試行できます。")
            self.helper_update_button.show()
            self.helper_update_later_button.hide()

    def _clear_price_status(self):
        """An empty row cannot collide, so retain access to the memory toggle."""
        self.price_status.clear()
        self._set_price_status_layout(compact=True)

    def _mark_search_dirty(self, *_args):
        if not self._has_searched_current_item or getattr(self, "_parsed_item", None) is None:
            return
        self._invalidate_search_cycle()
        self._search_dirty = True
        self._clear_displayed_trade_result()
        self.price_button.setEnabled(True)

    def _clear_displayed_trade_result(self):
        """Remove result state that belongs to the previously captured item."""
        self.price_list.clear()
        self._rendered_price_rows = None
        self._clear_price_status()
        self._last_price_result = None
        self._last_trade_url = ""
        self.trade_url_button.setEnabled(False)
        self.additional_results_button.setEnabled(False)
        self.additional_results_button.hide()
        self._hide_augment_values()

    def _auto_search_after_trade_option_change(self, *_args):
        if not self._has_searched_current_item or getattr(self, "_parsed_item", None) is None:
            return
        self._invalidate_search_cycle()
        self._search_dirty = False
        self._clear_displayed_trade_result()
        if self._auto_search_queued:
            return
        self._auto_search_queued = True
        QTimer.singleShot(0, self._run_queued_auto_search)

    def _run_queued_auto_search(self):
        self._auto_search_queued = False
        self.search_current_item()

    def _apply_poetore_style(self):
        """情報はニュートラル面に載せ、選択・操作だけ青緑で示す。"""
        profile = _DISPLAY_SIZE_PROFILES[self._result_font_size]
        style = """
            QWidget {
                color: #E6ECEA;
                font-family: "Noto Sans JP", sans-serif;
                font-size: 12px;
            }
            QFrame#poetorePanel {
                background: rgba(17, 20, 22, 246);
                border: 1px solid #343B3E;
                border-radius: 5px;
            }
            QFrame#itemHeader {
                background: rgba(20, 24, 26, 220);
                border: none;
                border-radius: 4px;
            }
            QFrame#poeNinjaPricePanel {
                background: rgba(26, 31, 33, 220);
                border: none;
                border-radius: 4px;
            }
            QFrame#disenchantDustPanel {
                background: rgba(26, 31, 33, 220);
                border: none;
                border-radius: 4px;
            }
            QLabel#disenchantDustLabel { color: #98A39F; font-weight: 700; }
            QLabel#disenchantDustValue { color: #E6ECEA; font-size: 14px; font-weight: 700; }
            QLabel#poeNinjaPriceLabel { color: #98A39F; font-weight: 700; }
            QLabel#poeNinjaPriceValue { color: #E6ECEA; font-size: 14px; font-weight: 700; }
            QLabel#poeNinjaPriceMultiplier { color: #E6ECEA; font-size: 13px; }
            QLabel#poeNinjaTrendLabel { color: #98A39F; font-size: 10px; }
            QPushButton#poeNinjaOpenButton { padding: 3px 7px; }
            QPushButton#divineRateButton {
                color: #E6ECEA;
                padding: 2px 7px;
                font-weight: 700;
                border: none;
            }
            QMenu#divineRateMenu {
                background: #1A1F21;
                color: #E6ECEA;
                border: 1px solid #3A4245;
                padding: 4px;
            }
            QMenu#divineRateMenu::item { padding: 4px 18px 4px 10px; }
            QMenu#divineRateMenu::item:selected { background: rgba(101, 255, 202, 45); }
            QPushButton#leaguePopupButton {
                color: #D8E3DF;
                padding: 0;
                font-size: 11px;
                border: none;
            }
            QPushButton#leagueRefreshButton {
                color: #D8E3DF;
                background: #202629;
                border: 1px solid #3A4245;
                border-radius: 4px;
                padding: 0 6px;
                font-size: 11px;
            }
            QPushButton#leagueRefreshButton:hover,
            QPushButton#leagueRefreshButton:focus { border-color: #65FFCA; }
            QPushButton#leagueRefreshButton:disabled { color: #66706D; }
            QLabel#itemName {
                color: #D8E3DF;
                font-size: 15px;
                font-weight: 700;
            }
            QLabel#itemBase { color: #98A39F; font-size: 11px; }
            QLabel#sectionTitle {
                color: #65FFCA;
                font-weight: 700;
                border-bottom: 1px solid rgba(101, 255, 202, 70);
                padding: 4px 2px;
            }
            QLabel#weaponDpsSummary {
                color: #E6ECEA;
                padding: 4px 2px;
            }
            QLabel#priceStatus { color: #98A39F; padding: 1px 0; }
            QPushButton {
                background: rgba(26, 31, 33, 225);
                color: #E6ECEA;
                border: none;
                border-radius: 3px;
                padding: 5px 9px;
            }
            QPushButton:hover { background: rgba(37, 51, 47, 230); }
            QPushButton:pressed { background: #111; }
            QPushButton:disabled { color: #66706C; background: rgba(23, 27, 29, 180); }
            QPushButton#secondaryActionButton,
            QPushButton#filterActionButton {
                border: 1px solid #465154;
            }
            QPushButton#secondaryActionButton:hover,
            QPushButton#filterActionButton:hover {
                border-color: #65FFCA;
            }
            QPushButton#secondaryActionButton:checked {
                background: rgba(37, 122, 100, 135);
                border-color: #65FFCA;
            }
            QPushButton#filterActionButton:disabled {
                border-color: #343B3E;
            }
            QPushButton#binaryToggle {
                border: 1px solid #465154;
                border-radius: 0;
                padding: 4px 7px;
            }
            QPushButton#binaryToggle:hover {
                border-color: #65FFCA;
            }
            QPushButton#binaryToggle:first-child { border-radius: 3px 0 0 3px; }
            QPushButton#binaryToggle:last-child { border-radius: 0 3px 3px 0; }
            QPushButton#binaryToggle:checked {
                background: rgba(37, 122, 100, 225);
                border-color: #65FFCA;
                color: #E6ECEA;
                font-weight: 700;
            }
            QPushButton#cycleToggle {
                background: rgba(28, 83, 73, 210);
                color: #E6ECEA;
                border: 1px solid #65FFCA;
                padding: 3px 7px;
                min-height: __FILTER_CHIP_MIN_HEIGHT__px;
                font-weight: 700;
            }
            QPushButton#cycleToggle[alert="true"] { color: #ff5757; }
            QPushButton#influenceChip {
                background: rgba(20, 20, 20, 180);
                color: #737D79;
                border: none;
                padding: 3px 7px;
                font-weight: 700;
            }
            QPushButton#influenceChip[active="true"] {
                background: rgba(28, 83, 73, 210);
                color: #E6ECEA;
                border: 1px solid #65FFCA;
            }
            QFrame#numericFilterTag {
                background: rgba(28, 83, 73, 210);
                border: 1px solid #65FFCA;
                border-radius: 3px;
            }
            QFrame#numericFilterTag[active="false"] {
                background: rgba(20, 20, 20, 180);
                border: none;
            }
            QPushButton#numericFilterToggle, QLineEdit#numericFilterEdit {
                background: transparent;
                color: #E6ECEA;
                border: none;
                padding: 0;
                font-weight: 700;
            }
            QFrame#numericFilterTag[active="false"] QPushButton,
            QFrame#numericFilterTag[active="false"] QLineEdit,
            QFrame#numericFilterTag[active="false"] QLabel { color: #737D79; }
            QPushButton#readonlyFilterChip {
                background: rgba(28, 83, 73, 210);
                color: #E6ECEA;
                border: 1px solid #65FFCA;
                padding: 3px 7px;
                font-weight: 700;
            }
            QFrame#itemLevelTag {
                background: rgba(28, 83, 73, 210);
                border: 1px solid #65FFCA;
                border-radius: 3px;
            }
            QFrame#gemLevelTag {
                background: rgba(28, 83, 73, 210);
                border: 1px solid #65FFCA;
                border-radius: 3px;
            }
            QFrame#gemQualityTag, QFrame#runemasteredTag, QFrame#gemSocketTag {
                background: rgba(28, 83, 73, 210);
                border: 1px solid #65FFCA;
                border-radius: 3px;
            }
            QFrame#linksTag {
                background: rgba(28, 83, 73, 210);
                border: 1px solid #65FFCA;
                border-radius: 3px;
            }
            QFrame#itemLevelTag QLabel {
                color: #E6ECEA;
                font-weight: 700;
            }
            QPushButton#itemLevelToggle, QPushButton#gemLevelToggle, QPushButton#gemQualityToggle, QPushButton#runemasteredToggle, QPushButton#gemSocketToggle, QPushButton#linksToggle {
                background: transparent;
                color: #E6ECEA;
                border: none;
                padding: 0;
                font-weight: 700;
            }
            QLineEdit#itemLevelEdit, QLineEdit#itemLevelMaxEdit, QLineEdit#gemLevelEdit, QLineEdit#gemQualityEdit, QLineEdit#gemSocketEdit, QLineEdit#linksEdit {
                background: transparent;
                color: #E6ECEA;
                border: none;
                padding: 0;
                min-height: 20px;
                font-weight: 700;
            }
            QLineEdit#itemLevelEdit:focus, QLineEdit#itemLevelMaxEdit:focus, QLineEdit#gemLevelEdit:focus, QLineEdit#gemQualityEdit:focus, QLineEdit#gemSocketEdit:focus, QLineEdit#linksEdit:focus {
                border: none;
                color: #D8E3DF;
            }
            QFrame#itemLevelTag[active="false"] {
                border: none;
                background: rgba(20, 20, 20, 180);
            }
            QFrame#gemLevelTag[active="false"] {
                border: none;
                background: rgba(20, 20, 20, 180);
            }
            QFrame#gemQualityTag[active="false"], QFrame#runemasteredTag[active="false"], QFrame#gemSocketTag[active="false"] {
                border: none;
                background: rgba(20, 20, 20, 180);
            }
            QFrame#linksTag[active="false"] {
                border: none;
                background: rgba(20, 20, 20, 180);
            }
            QFrame#itemLevelTag[active="false"] QPushButton,
            QFrame#itemLevelTag[active="false"] QLineEdit,
            QFrame#itemLevelTag[active="false"] QLabel {
                color: #737D79;
            }
            QFrame#gemLevelTag[active="false"] QPushButton,
            QFrame#gemLevelTag[active="false"] QLineEdit {
                color: #737D79;
            }
            QFrame#gemQualityTag[active="false"] QPushButton,
            QFrame#gemQualityTag[active="false"] QLineEdit {
                color: #737D79;
            }
            QFrame#runemasteredTag[active="false"] QPushButton {
                color: #737D79;
            }
            QFrame#gemSocketTag[active="false"] QPushButton,
            QFrame#gemSocketTag[active="false"] QLineEdit {
                color: #766a79;
            }
            QFrame#linksTag[active="false"] QPushButton,
            QFrame#linksTag[active="false"] QLineEdit {
                color: #737D79;
            }
            QPushButton#primaryButton {
                background: rgba(37, 122, 100, 225);
                color: #E6ECEA;
                font-weight: 700;
                min-width: 0;
            }
            QComboBox, QLineEdit {
                background: rgba(26, 31, 33, 235);
                color: #D8E3DF;
                border: 1px solid transparent;
                border-radius: 3px;
                padding: 4px 6px;
                min-height: 20px;
                selection-background-color: rgba(37, 122, 100, 220);
            }
            QComboBox:hover, QLineEdit:focus { border-color: #65FFCA; }
            QComboBox#filterControl {
                border: 1px solid #465154;
            }
            QComboBox#filterControl:hover,
            QComboBox#filterControl:on {
                border-color: #65FFCA;
            }
            QComboBox#filterControl[compactAction="true"] {
                font-size: __COMPACT_ACTION_FONT__px;
                padding: 2px 1px;
                min-height: 18px;
            }
            QComboBox#filterControl[compactAction="true"]::drop-down {
                width: 8px;
            }
            QPushButton#filterActionButton[compactAction="true"] {
                font-size: __COMPACT_ACTION_FONT__px;
                padding: 3px 5px;
            }
            QPushButton[mutedText="true"],
            QComboBox[mutedText="true"] {
                color: #98A39F;
            }
            QPushButton#filterActionButton[authState="anonymous"] {
                color: #98A39F;
            }
            QPushButton#filterActionButton[authState="authenticated"] {
                color: #65FFCA;
            }
            QPushButton#filterActionButton[authState="login_required"] {
                color: #F6C85F;
            }
            QComboBox::drop-down { border: none; width: 18px; }
            QComboBox QAbstractItemView {
                background: #1b1b1b;
                color: #D8E3DF;
                border: 1px solid #3D8F7B;
                selection-background-color: #286C5D;
            }
            QTreeWidget {
                background: rgba(17, 20, 22, 235);
                alternate-background-color: rgba(25, 30, 32, 205);
                color: #D5DDDA;
                border: none;
                border-radius: 3px;
                gridline-color: #2A3033;
                outline: none;
            }
            QTreeWidget::item { padding: 4px 2px; border-bottom: 1px solid #272D30; }
            QTreeWidget::item:selected { background: rgba(37, 122, 100, 125); color: white; }
            QTreeWidget#priceList::item { padding: 4px 7px; }
            QScrollArea#uniqueCandidateScroll,
            QScrollArea#uniqueCandidateScroll > QWidget > QWidget,
            QWidget#uniqueCandidateContainer {
                background: #111416;
            }
            QHeaderView::section {
                background: rgba(28, 34, 36, 245);
                color: #D5DDDA;
                border: none;
                border-right: none;
                border-bottom: 1px solid #343B3E;
                padding: 5px 4px;
                font-weight: 600;
            }
            QTreeWidget#priceList QHeaderView::section { padding: 5px 7px; }
            QScrollBar:vertical { background: #15191B; width: 10px; margin: 0; }
            QScrollBar::handle:vertical { background: rgba(101, 255, 202, 125); min-height: 26px; border-radius: 4px; }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
            QSizeGrip { background: transparent; }
        """
        font = profile["font"]
        font_sizes = {
            10: max(10, font - 2),
            11: max(11, font - 1),
            12: font,
            13: font + 1,
            14: font + 2,
            15: font + 3,
        }
        style = re.sub(
            r"font-size: (10|11|12|13|14|15)px;",
            lambda match: f"font-size: {font_sizes[int(match.group(1))]}px;",
            style,
        )
        style = style.replace(
            "padding: 5px 9px;",
            f"padding: {profile['button_v_padding']}px "
            f"{profile['button_h_padding']}px;",
        )
        style = style.replace(
            "__FILTER_CHIP_MIN_HEIGHT__", str(profile["font"] + 3)
        )
        style = style.replace(
            "__COMPACT_ACTION_FONT__", str(profile["mod_value_font"])
        )
        self.setStyleSheet(style)

    def _display_scale(self) -> float:
        return _DISPLAY_SIZE_PROFILES[self._result_font_size]["font"] / 12

    def _scaled_display_value(self, value: int) -> int:
        return round(value * self._display_scale())

    def _apply_mod_value_editor_size(
        self, editor: QLineEdit, *, leading_gap: bool = False,
    ):
        profile = _DISPLAY_SIZE_PROFILES[self._result_font_size]
        editor_height = profile["mod_value_height"]
        content_height = max(0, editor_height - 4)  # padding上下＋border上下
        editor.setFixedWidth(self._scaled_display_value(_MOD_VALUE_EDITOR_WIDTH))
        editor.setStyleSheet(
            f"font-size: {profile['mod_value_font']}px;"
            " padding: 1px 4px;"
            f" min-height: {content_height}px; max-height: {content_height}px;"
        )

    def _apply_mod_kind_font_size(self, row: QTreeWidgetItem):
        """種別列を、コンパクトな最小・最大入力欄と同じ文字サイズにする。"""
        font = row.font(_MOD_COLUMN_KIND)
        font.setPixelSize(
            _DISPLAY_SIZE_PROFILES[self._result_font_size]["mod_value_font"]
        )
        row.setFont(_MOD_COLUMN_KIND, font)
        row.setForeground(_MOD_COLUMN_KIND, QBrush(QColor("#98A39F")))

    def _fit_mod_kind_column(self):
        if self.poe_version != POE2:
            return
        content_width = self.mod_filter_tree.sizeHintForColumn(_MOD_COLUMN_KIND)
        self.mod_filter_tree.setColumnWidth(
            _MOD_COLUMN_KIND,
            min(content_width, self._scaled_display_value(_MOD_KIND_COLUMN_MAX_WIDTH)),
        )

    def _make_mod_value_cell(
        self, editor: QLineEdit, *, leading_gap: bool = False,
    ) -> QWidget:
        """入力欄の背景を行全高へ伸ばさず、セル中央へ配置する。"""
        gap = self._scaled_display_value(_MOD_VALUE_LEADING_GAP) if leading_gap else 0
        container = QWidget()
        container.setObjectName("modValueCell")
        layout = QHBoxLayout(container)
        layout.setContentsMargins(gap, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(editor, 0, Qt.AlignVCenter)
        container.setFixedWidth(editor.width() + gap)
        return container

    @staticmethod
    def _mod_value_editor(widget: QWidget | None) -> QLineEdit | None:
        if isinstance(widget, QLineEdit):
            return widget
        if widget is not None:
            return widget.findChild(QLineEdit)
        return None

    def _fit_search_range_width(self):
        """Mod数値とTierなしmod許容値を内容幅へ詰める。"""
        profile = _DISPLAY_SIZE_PROFILES[self._result_font_size]
        for combo in (self.search_range_combo, self.tier_fallback_combo):
            font = combo.font()
            font.setPixelSize(profile["font"])
            metrics = QFontMetrics(font)
            text_width = max(
                (metrics.horizontalAdvance(combo.itemText(index))
                 for index in range(combo.count())),
                default=0,
            )
            combo.setFixedWidth(text_width + 34)

    def _fit_compact_action_widths(self, *_args):
        """検索操作列を、現在表示中の文言に合う最小幅へ揃える。"""
        profile = _DISPLAY_SIZE_PROFILES[self._result_font_size]
        for combo in (
            self.trade_status_combo,
            self.trade_currency_combo,
            self.listed_within_combo,
        ):
            font = combo.font()
            font.setPixelSize(profile["mod_value_font"])
            metrics = QFontMetrics(font)
            text_width = metrics.horizontalAdvance(combo.currentText())
            # コンパクト操作列用の左右パディング、矢印、境界分を確保する。
            compact_width = text_width + 12
            combo.setFixedWidth(compact_width)

            if combo is self.trade_currency_combo:
                # 閉じた状態は現在値へ詰め、長い選択肢は一覧側だけ広く表示する。
                popup_text_width = max(
                    (
                        metrics.horizontalAdvance(combo.itemText(index))
                        for index in range(combo.count())
                    ),
                    default=0,
                )
                combo.view().setMinimumWidth(popup_text_width + 24)

        button_font = self.trade_url_button.font()
        button_font.setPixelSize(profile["mod_value_font"])
        button_metrics = QFontMetrics(button_font)
        self.trade_url_button.setFixedWidth(
            button_metrics.horizontalAdvance(self.trade_url_button.text()) + 12
        )
        auth_font = self.auth_search_button.font()
        auth_font.setPixelSize(profile["mod_value_font"])
        auth_metrics = QFontMetrics(auth_font)
        self.auth_search_button.setFixedWidth(
            max(
                auth_metrics.horizontalAdvance(label)
                for label in _AUTH_SEARCH_LABELS.values()
            ) + 20
        )

    def _update_trade_currency_tooltip(self, *_args):
        """省略表示した通貨条件の正式な意味をホバーで示す。"""
        index = self.trade_currency_combo.currentIndex()
        tooltip = self.trade_currency_combo.itemData(index, Qt.ToolTipRole) or ""
        self.trade_currency_combo.setToolTip(str(tooltip))

    def apply_result_display_size(self):
        """設定済みの小／中／大を既存の検索画面へ即時反映する。"""
        selected = normalize_result_font_size(
            self._app_config.get("poetore", {}).get("result_font_size", "medium")
        )
        profile = _DISPLAY_SIZE_PROFILES[selected]
        self._result_font_size = selected
        if getattr(self, "_obs_collapsed", False):
            # ホットキー受付時にもこの処理が走る。待機バーの実サイズは30pxの
            # まま維持し、完成後に使う展開サイズだけを更新する。
            self.setMinimumWidth(profile["minimum_width"])
            self.setMinimumHeight(0)
            self._obs_expanded_size = QSize(profile["width"], profile["height"])
        else:
            self.setMinimumSize(profile["minimum_width"], profile["minimum_height"])
            self.resize(profile["width"], profile["height"])
        self.mod_filter_tree.setMinimumHeight(profile["mod_height"])
        self._apply_related_items_layout(
            not self.related_items_panel.isHidden()
        )
        self.trade_league_combo.setFixedWidth(self._scaled_display_value(238))
        self.league_popup_button.setFixedSize(
            self._scaled_display_value(28), self._scaled_display_value(28)
        )
        self.league_refresh_button.setFixedSize(
            self._scaled_display_value(62), self._scaled_display_value(28)
        )
        self.poetore_close_button.setFixedSize(
            self._scaled_display_value(28), self._scaled_display_value(24)
        )
        self.poe_ninja_currency_icon.setFixedSize(
            self._scaled_display_value(28), self._scaled_display_value(28)
        )
        self._fit_search_range_width()
        self._refresh_authenticated_search_button()
        self._fit_compact_action_widths()
        self.mod_filter_tree.setColumnWidth(
            _MOD_COLUMN_CHECK, self._scaled_display_value(_MOD_CHECK_COLUMN_WIDTH)
        )
        self.mod_filter_tree.setColumnWidth(
            _MOD_COLUMN_TIER, self._scaled_display_value(_MOD_TIER_COLUMN_WIDTH)
        )
        for index in range(self.mod_filter_tree.topLevelItemCount()):
            self._apply_mod_kind_font_size(
                self.mod_filter_tree.topLevelItem(index)
            )
        self._fit_mod_kind_column()
        for column in (_MOD_COLUMN_MIN, _MOD_COLUMN_MAX):
            for index in range(self.mod_filter_tree.topLevelItemCount()):
                cell = self.mod_filter_tree.itemWidget(
                    self.mod_filter_tree.topLevelItem(index), column
                )
                editor = self._mod_value_editor(cell)
                if editor is not None:
                    self._apply_mod_value_editor_size(
                        editor, leading_gap=column == _MOD_COLUMN_MIN,
                    )
                    if cell is not editor:
                        gap = self._scaled_display_value(_MOD_VALUE_LEADING_GAP) if column == _MOD_COLUMN_MIN else 0
                        cell.setFixedWidth(editor.width() + gap)
        self._apply_poetore_style()
        # Qt/OSのスタイルによって、同じpaddingでもdisabledの読み取り専用
        # チップと操作可能な状態チップのsizeHintがずれる。表示サイズごとの
        # 基準高を明示し、Windowsを含む全環境で同じ行高に揃える。
        filter_chip_height = profile["font"] + 11
        for _name, chip in self._filter_chips:
            if isinstance(chip, QPushButton) and chip.objectName() in {
                "readonlyFilterChip", "cycleToggle",
            }:
                chip.setFixedHeight(filter_chip_height)
        # テキストだけのRunemastered条件も、編集欄を持つ品質チップと
        # 同じ行高に固定してFlow内の上下位置を揃える。
        self.runemastered_tag.setFixedHeight(self.gem_quality_tag.sizeHint().height())
        # スタイルのmin-width適用後に固定し、レイアウトによる再拡張を防ぐ。
        search_button_width = profile["search_button_width"]
        search_button_content_width = max(
            1, search_button_width - 2 * profile["button_h_padding"]
        )
        self.price_button.setStyleSheet(
            f"min-width: {search_button_content_width}px;"
            f" max-width: {search_button_content_width}px;"
        )
        self._adjust_window_height_to_mod_rows()
    def _toggle_mod_conditions(self):
        collapsed = self.mod_filter_tree.isVisible()
        self._set_mod_conditions_collapsed(collapsed)

    def _set_mod_conditions_collapsed(self, collapsed: bool):
        self.mod_filter_tree.setVisible(not collapsed)
        self.mod_conditions_toggle.setText(
            "mod条件をひらく∨" if collapsed else "mod条件をたたむ∧"
        )
        self.mod_conditions_toggle.setToolTip(
            "Mod検索条件の一覧を展開する" if collapsed
            else "Mod検索条件の一覧を折りたたむ"
        )
        self._adjust_window_height_to_mod_rows()

    def _reset_mod_conditions_for_item(self):
        has_visible_conditions = any(
            not self.mod_filter_tree.topLevelItem(index).isHidden()
            for index in range(self.mod_filter_tree.topLevelItemCount())
        )
        self._set_mod_conditions_collapsed(not has_visible_conditions)

    def _toggle_hidden_mods(self, visible: bool):
        self.hidden_mods_toggle.setText(
            "通常候補を表示" if visible else "隠し候補を表示"
        )
        for index in range(self.mod_filter_tree.topLevelItemCount()):
            row = self.mod_filter_tree.topLevelItem(index)
            stat_filter = row.data(_MOD_COLUMN_CHECK, Qt.UserRole + 4)
            is_hidden_candidate = bool(
                getattr(stat_filter, "hidden_reason", "")
            )
            checkbox_container = self.mod_filter_tree.itemWidget(
                row, _MOD_COLUMN_CHECK
            )
            checkbox = (
                checkbox_container.findChild(QCheckBox, "modFilterCheckbox")
                if checkbox_container is not None else None
            )
            is_checked = checkbox is not None and checkbox.isChecked()
            hidden_by_candidate_filter = (
                is_hidden_candidate != visible
                and not (is_hidden_candidate and is_checked)
            )
            row.setHidden(
                hidden_by_candidate_filter or self._mercenary_support_row_is_hidden(row)
            )
        self._adjust_window_height_to_mod_rows()

    def _refresh_hidden_mods_toggle_visibility(self):
        has_hidden_candidates = any(
            bool(getattr(
                self.mod_filter_tree.topLevelItem(index).data(
                    _MOD_COLUMN_CHECK, Qt.UserRole + 4
                ),
                "hidden_reason",
                "",
            ))
            for index in range(self.mod_filter_tree.topLevelItemCount())
        )
        if not has_hidden_candidates:
            self.hidden_mods_toggle.setChecked(False)
        self.hidden_mods_toggle.setVisible(has_hidden_candidates)

    def _mercenary_support_row_is_hidden(self, row: QTreeWidgetItem) -> bool:
        stat_filter = row.data(_MOD_COLUMN_CHECK, Qt.UserRole + 4)
        return bool(
            isinstance(stat_filter, TradeStatFilter)
            and stat_filter.stat_id.startswith("mercenary.support")
            and not self.mercenary_supports_toggle.isChecked()
        )

    def _toggle_mercenary_supports(self, visible: bool):
        self.mercenary_supports_toggle.setText(
            "傭兵のサポートジェムを隠す"
            if visible else "傭兵のサポートジェムを表示"
        )
        self._toggle_hidden_mods(self.hidden_mods_toggle.isChecked())

    def _toggle_mod_sources(self, visible: bool):
        self.mod_sources_toggle.setText(
            "計算元Modを隠す" if visible else "計算元Modを表示"
        )
        for index in range(self.mod_filter_tree.topLevelItemCount()):
            row = self.mod_filter_tree.topLevelItem(index)
            row.setExpanded(visible and row.childCount() > 0)
        self._adjust_window_height_to_mod_rows()

    def _visible_mod_content_height(self) -> int:
        # Alt+Dの再取得中はトップレベルウィンドウが一時的に非表示でも、
        # Mod一覧そのものが折り畳まれていなければ全行分の高さを計算する。
        # QWidget.isVisible() は親ウィンドウの非表示まで反映するため、
        # 同一アイテムの連続検索だけ既定高へ縮む原因になっていた。
        if self.mod_filter_tree.isHidden():
            return 0
        height = self.mod_filter_tree.frameWidth() * 2 + 4
        default_row_height = self._scaled_display_value(_MOD_ROW_HEIGHT)
        for index in range(self.mod_filter_tree.topLevelItemCount()):
            row = self.mod_filter_tree.topLevelItem(index)
            if row.isHidden():
                continue
            height += max(row.sizeHint(_MOD_COLUMN_TEXT).height(), default_row_height)
            if row.isExpanded():
                for child_index in range(row.childCount()):
                    child = row.child(child_index)
                    height += max(child.sizeHint(0).height(), default_row_height)
        return height

    def _fixed_layout_height(self, profile: dict, price_height: int) -> int:
        """Return the real height required outside the two flexible trees.

        The display profile predates several action rows.  Deriving this value
        from the current Qt layout prevents those rows from being squeezed on
        top of the final Mod row when the screen is short.
        """
        for layout in (
            self.layout(), self._panel.layout(), self._obs_content.layout(),
        ):
            if layout is not None:
                layout.activate()
        measured = (
            self.minimumSizeHint().height()
            - self.mod_filter_tree.minimumHeight()
            - self.price_list.minimumHeight()
        )
        profile_fixed = profile["height"] - profile["mod_height"] - price_height
        return max(profile_fixed, measured)

    def _adjust_window_height_to_mod_rows(self):
        """通常候補が収まる分だけ縦へ拡張し、画面超過時だけスクロールを残す。"""
        if not hasattr(self, "mod_filter_tree"):
            return
        # 初期表示サイズは従来どおり維持し、アイテム解析後だけ内容に合わせる。
        if self.mod_filter_tree.topLevelItemCount() == 0:
            return
        profile = _DISPLAY_SIZE_PROFILES[self._result_font_size]
        screen = QApplication.screenAt(self.frameGeometry().center())
        if screen is None:
            screen = QApplication.primaryScreen()
        available = screen.availableGeometry() if screen is not None else self.screen().availableGeometry()
        content_height = (
            self._visible_mod_content_height()
            if not self.mod_filter_tree.isHidden() else profile["mod_height"]
        )
        related_visible = not self.related_items_panel.isHidden()
        price_height = profile["price_height"]
        if related_visible:
            price_height = max(
                120,
                price_height
                - self._scaled_display_value(_RELATED_ITEMS_PRICE_HEIGHT_REDUCTION),
            )
        fixed_height = self._fixed_layout_height(profile, price_height)
        mod_height, price_height, window_height = _auto_mod_layout_sizes(
            profile_height=fixed_height + profile["mod_height"] + price_height,
            profile_mod_height=profile["mod_height"],
            profile_price_height=price_height,
            minimum_price_height=self._scaled_display_value(120),
            content_height=content_height,
            available_height=available.height(),
            minimum_height=profile["minimum_height"],
        )
        if content_height > mod_height and not self.mod_filter_tree.isHidden():
            # 画面高が足りない時だけ、末尾に半端な行を見せず一覧内スクロールへ
            # 切り替える。セルWidgetが直下の操作ボタンへ重なって見えるのを防ぐ。
            frame_height = self.mod_filter_tree.frameWidth() * 2 + 4
            row_height = self._scaled_display_value(_MOD_ROW_HEIGHT)
            visible_rows = max(2, (mod_height - frame_height) // row_height)
            mod_height = frame_height + visible_rows * row_height
        self.mod_filter_tree.setMinimumHeight(mod_height)
        self.mod_filter_tree.setMaximumHeight(mod_height)
        self.price_list.setMinimumHeight(price_height)
        if getattr(self, "_obs_collapsed", False):
            # 解析中は待機ラベルだけが見えている。ここで実ウィンドウを
            # resizeすると、結果完成前に大きな空タイルが描画される。
            self._obs_expanded_size = QSize(
                max(self.width(), profile["width"]), window_height,
            )
            return
        self.resize(max(self.width(), profile["width"]), window_height)
        if self.y() < available.top():
            self.move(self.x(), available.top())
        elif self.frameGeometry().bottom() > available.bottom():
            self.move(self.x(), available.bottom() - self.frameGeometry().height() + 1)

    def _mod_condition_checkboxes(self) -> tuple[QCheckBox, ...]:
        """Mod条件一覧にある検索可能なチェックボックスを返す。"""
        checkboxes = []
        for index in range(self.mod_filter_tree.topLevelItemCount()):
            row = self.mod_filter_tree.topLevelItem(index)
            checkbox_container = self.mod_filter_tree.itemWidget(
                row, _MOD_COLUMN_CHECK
            )
            checkbox = (
                checkbox_container.findChild(QCheckBox, "modFilterCheckbox")
                if checkbox_container is not None else None
            )
            if checkbox is not None:
                checkboxes.append(checkbox)
        return tuple(checkboxes)

    def _update_all_mod_conditions_button(self):
        """1件でも選択中なら解除、全解除時なら選択を次の操作にする。"""
        has_checked_condition = any(
            checkbox.isChecked()
            for checkbox in self._mod_condition_checkboxes()
        )
        self.clear_mod_conditions_button.setText(
            "一覧のチェックを全て解除"
            if has_checked_condition else "一覧のチェックを全て選択"
        )

    def _toggle_all_mod_condition_checks(self):
        """Mod条件だけを一括選択／解除し、基本条件チップは変更しない。"""
        checkboxes = self._mod_condition_checkboxes()
        should_check = not any(checkbox.isChecked() for checkbox in checkboxes)
        for checkbox in checkboxes:
            checkbox.setChecked(should_check)
        self._update_all_mod_conditions_button()

    def _update_item_header(self, item):
        is_nonunique_equipment = (
            is_equipment_category(item.category)
            and item.rarity.casefold() not in {"unique", "ユニーク"}
        )
        is_nonunique_abyss_jewel = (
            item.category == "abyss_jewel"
            and item.rarity.casefold() not in {"unique", "ユニーク"}
        )
        display_name = (
            self._display_base_type(item)
            if (is_nonunique_equipment or is_nonunique_abyss_jewel
                or item.category in {"captured_beast", "waystone", "chart"})
            else self._display_item_name(item)
        )
        if item.name.strip() == "傭兵の召喚状":
            build = str(item.properties.get("ビルド") or "").strip()
            if build:
                display_name = f"{display_name} ({build})"
        self.item_name_label.setText(display_name)
        show_base_scope = (
            is_nonunique_equipment or is_nonunique_abyss_jewel
            or item.category == "chart"
        )
        self.item_name_label.setVisible(not show_base_scope)
        self.base_scope_toggle.setVisible(show_base_scope)
        if show_base_scope:
            key = item.raw_text
            self.base_scope_toggle.setItemText(0, display_name)
            self.base_scope_toggle.setItemText(
                1,
                "すべての海図"
                if item.category == "chart"
                else "すべてのアビスジュエル"
                if is_nonunique_abyss_jewel
                else f"すべての{self._item_class_label(item.item_class)}",
            )
            if key != self._base_scope_item_key:
                self._base_scope_item_key = key
                # 非ユニークのアビスジュエルは従来のカテゴリ検索を初期値にし、
                # 必要な時だけコピー元の基底へ限定できるようにする。
                self.base_scope_toggle.setCurrentIndex(
                    1 if is_nonunique_abyss_jewel or item.category == "chart" else 0
                )
        chart_relaxed = bool(
            item.category == "chart" and not self.base_scope_toggle.currentData()
        )
        self.chart_area_chip.blockSignals(True)
        self.chart_area_chip.setText(
            item.properties.get("マップエリア", "海域不明")
        )
        self.chart_area_chip.setChecked(True)
        self.chart_area_chip.setVisible(chart_relaxed)
        self.chart_area_chip.blockSignals(False)
        is_runemastered = self.poe_version == POE2 and "runemastered" in item.flags
        self.runemastered_chip.blockSignals(True)
        if item.raw_text != self._runemastered_item_key:
            self._runemastered_item_key = item.raw_text
            self.runemastered_chip.setChecked(True)
        self.runemastered_tag.setVisible(is_runemastered)
        self._refresh_runemastered_chip_style()
        self.runemastered_chip.blockSignals(False)
        self.weapon_property_label.setText(
            "武器性能・検索Mod" if is_weapon_category(item.category) else "検索条件一覧"
        )
        self._update_weapon_dps_summary(item)

    def _display_item_name(self, item) -> str:
        """検索identityは変えず、コピー元に対応する日本語表示名を返す。"""
        if item.category == "viscera":
            grade = str(item.properties.get("臓器等級") or "").strip()
            identity = str(item.base_type or item.name or "").strip()
            return f"{identity} ({grade})" if grade else identity

        if item.category == "currency" and item.base_type in {"透視のオーブ", "Scrying Orb"}:
            area = str(
                item.properties.get("マップエリア")
                or item.properties.get("Map Area")
                or ""
            ).strip()
            if area:
                return f"透視のオーブ ({area})"

        identity = str(item.base_type or item.name or "").strip()
        if is_gem_category(item.category) and identity.casefold().startswith("vaal "):
            from src.utils.gem_resolver import load_gem_names_ja

            normal_english = identity[5:].strip()
            normal_japanese = load_gem_names_ja().get(normal_english.casefold())
            if normal_japanese:
                return f"ヴァール{normal_japanese}"

        if self.poe_version == POE2:
            is_unique = item.rarity.casefold() in {"unique", "ユニーク"}
            is_unidentified_unique = is_unique and "unidentified" in item.flags
            namespace = (
                "ITEM"
                if is_unidentified_unique
                else "UNIQUE" if is_unique
                else "GEM" if is_gem_category(item.category)
                else "ITEM"
            )
            candidates = (
                (item.name, item.base_type)
                if namespace == "UNIQUE"
                else (item.base_type, item.name)
            )
            for candidate in candidates:
                entry = resolve_poe2_identity(str(candidate or ""), namespace)
                localized = str((entry or {}).get("names", {}).get("ja", "")).strip()
                if localized:
                    return localized

        return item.name or item.base_type or "名称不明"

    def _update_weapon_dps_summary(self, item):
        self.weapon_dps_label.setToolTip("")
        if not is_weapon_category(item.category):
            self.weapon_dps_label.clear()
            self.weapon_dps_label.hide()
            return
        pdps = physical_dps_at_20_quality(item) or 0.0
        chaos_dps = 0.0
        if self.poe_version == POE2:
            from .poe2.trade import poe2_chaos_dps, poe2_elemental_dps

            edps = poe2_elemental_dps(item) or 0.0
            chaos_dps = poe2_chaos_dps(item) or 0.0
        else:
            edps = elemental_dps(item) or 0.0
        components = tuple(
            (label, value)
            for label, value in (
                ("pDPS", pdps), ("eDPS", edps), ("混沌DPS", chaos_dps),
            )
            if value
        )
        if len(components) > 1:
            breakdown = " / ".join(
                f"{label} {value:.1f}" for label, value in components
            )
            quality_note = "、pDPSは品質20%換算" if pdps and not chaos_dps else ""
            if pdps and chaos_dps:
                self.weapon_dps_label.setToolTip("pDPSは品質20%換算")
            self.weapon_dps_label.setText(
                f"合計DPS：{pdps + edps + chaos_dps:.1f}（{breakdown}{quality_note}）"
            )
        elif pdps:
            self.weapon_dps_label.setText(f"pDPS：{pdps:.1f}（品質20%換算）")
        elif edps:
            self.weapon_dps_label.setText(f"eDPS：{edps:.1f}")
        elif chaos_dps:
            self.weapon_dps_label.setText(f"混沌DPS：{chaos_dps:.1f}")
        else:
            self.weapon_dps_label.clear()
            self.weapon_dps_label.hide()
            return
        self.weapon_dps_label.show()

    def _display_base_type(self, item) -> str:
        """日本語Magicの1行名から表示用ベース名を取り出す。

        詳細コピー側で復元した英語ベースは検索用に保持し、
        表示は通常コピーの日本語名を優先する。
        """
        candidate = str(item.base_type or item.name or "").strip()
        if not candidate:
            return "ベース名"
        if item.category == "waystone":
            match = re.fullmatch(
                r"Waystone\s*\(\s*Tier\s*(\d+)\s*\)", candidate,
                flags=re.IGNORECASE,
            )
            if match:
                return f"ウェイストーン (ティア{match.group(1)})"
        if re.search(r"[\u3040-\u30ff\u3400-\u9fff]", candidate):
            return candidate.split()[-1]
        if self.poe_version == POE2:
            identity = resolve_poe2_identity(candidate, "ITEM")
            localized = str((identity or {}).get("names", {}).get("ja", "")).strip()
            if localized:
                return localized
        if item.name == item.base_type and self._trade_base_type:
            return self._trade_base_type
        return candidate

    @staticmethod
    def _item_class_label(item_class: str) -> str:
        labels = {
            "Body Armours": "鎧", "Boots": "ブーツ", "Gloves": "グローブ",
            "Helmets": "ヘルメット", "Shields": "盾", "Bows": "弓",
            "Claws": "鉤爪", "Daggers": "短剣", "Rune Daggers": "ルーンの短剣",
            "Fishing Rods": "釣り竿", "One Hand Axes": "片手斧",
            "One Hand Maces": "片手メイス", "Sceptres": "セプター",
            "One Hand Swords": "片手剣", "Staves": "スタッフ",
            "Warstaves": "ウォースタッフ", "Two Hand Axes": "両手斧",
            "Two Hand Maces": "両手メイス", "Two Hand Swords": "両手剣",
            "Wands": "ワンド", "Rings": "指輪", "Amulets": "アミュレット",
            "Belts": "ベルト", "指輪": "指輪", "アミュレット": "アミュレット",
            "ベルト": "ベルト", "Crossbows": "クロスボウ", "Spears": "槍",
            "Flails": "フレイル", "Quarterstaves": "クォータースタッフ",
            "Foci": "フォーカス", "Focus": "フォーカス", "Bucklers": "バックラー",
        }
        return labels.get(item_class.strip(), item_class.strip() or "同一クラス")

    def _base_scope_changed(self, _index):
        if not hasattr(self, "price_list"):
            return
        self.price_list.clear()
        self.trade_url_button.setEnabled(False)
        item = getattr(self, "_parsed_item", None)
        if item is not None and item.category == "chart":
            relaxed = not bool(self.base_scope_toggle.currentData())
            self.chart_area_chip.setVisible(relaxed)
            self._set_price_status(
                "同じ海域の海図を検索します。"
                if relaxed and self.chart_area_chip.isChecked()
                else "すべての海図を検索します。"
                if relaxed
                else "この海図のベースタイプだけを検索します。"
            )
            self._mark_search_dirty()
            return
        self._set_price_status(
            "ベースタイプを限定して検索します。"
            if self.base_scope_toggle.currentData()
            else "同じアイテムクラスの全ベースを対象に検索します。"
        )

    def _chart_area_changed(self, checked: bool):
        item = getattr(self, "_parsed_item", None)
        if item is None or item.category != "chart":
            return
        self.price_list.clear()
        self.trade_url_button.setEnabled(False)
        self._set_price_status(
            "同じ海域の海図を検索します。"
            if checked else "すべての海図を検索します。"
        )
        self._mark_search_dirty()

    def _runemastered_changed(self, checked: bool):
        self._refresh_runemastered_chip_style()
        item = getattr(self, "_parsed_item", None)
        if item is None or "runemastered" not in item.flags:
            return
        if "unidentified" in item.flags:
            self._reset_unique_candidates()
        self.price_list.clear()
        self.trade_url_button.setEnabled(False)
        self._set_price_status(
            "ルーンマスター版を検索します。"
            if checked else "通常版のベースを検索します。"
        )
        self._mark_search_dirty()

    def _refresh_runemastered_chip_style(self):
        checked = self.runemastered_chip.isChecked()
        self.runemastered_chip.setText(
            "☑ ルーンマスター" if checked else "☐ ルーンマスター"
        )
        self.runemastered_tag.setProperty("active", checked)
        self.runemastered_tag.style().unpolish(self.runemastered_tag)
        self.runemastered_tag.style().polish(self.runemastered_tag)

    def _poe2_search_item(self, item):
        """Runemasteredチップの選択をTrade2のtypeへ反映する。"""
        if (
            self.poe_version == POE2
            and "runemastered" in item.flags
            and not self.runemastered_tag.isHidden()
            and not self.runemastered_chip.isChecked()
        ):
            base_type = re.sub(
                r"^Runemastered\s+", "", item.base_type, flags=re.IGNORECASE,
            ).strip()
            if base_type and base_type != item.base_type:
                return replace(item, base_type=base_type)
        return item

    def _searches_exact_base_type(self, item) -> bool:
        if item.category == "chart":
            return bool(self.base_scope_toggle.currentData())
        # isVisible() は親ウィンドウがまだ表示されていない初期化中にもFalseとなる。
        # ここではアイテム種別に応じて明示的に隠したかどうかを判定する。
        if not self.base_scope_toggle.isHidden():
            return bool(self.base_scope_toggle.currentData())
        nonunique_jewel_group = (
            item.category in {"jewel", "abyss_jewel"}
            and item.rarity.casefold() not in {"unique", "ユニーク"}
        )
        return not nonunique_jewel_group

    def _searches_exact_chart_area(self, item) -> bool:
        return bool(
            item.category == "chart"
            and not self._searches_exact_base_type(item)
            and self.chart_area_chip.isChecked()
        )

    def eventFilter(self, watched, event):
        if (
            event.type() == QEvent.Wheel
            and isinstance(watched, QLineEdit)
            and watched.property("wheelStepNumeric")
            and watched.isEnabled()
        ):
            text = watched.text().strip()
            delta = event.angleDelta().y()
            if text and delta:
                try:
                    value = float(text) + (1 if delta > 0 else -1)
                except ValueError:
                    pass
                else:
                    validator = watched.validator()
                    if isinstance(validator, QIntValidator):
                        value = max(validator.bottom(), min(validator.top(), value))
                    watched.setText(f"{value:g}")
                    self._mark_search_dirty()
                    event.accept()
                    return True
        condition_checkbox = getattr(
            watched, "_mod_condition_checkbox", None
        )
        if (
            condition_checkbox is not None
            and event.type() == QEvent.MouseButtonRelease
            and event.button() == Qt.LeftButton
        ):
            condition_checkbox.toggle()
            event.accept()
            return True
        if self.isVisible() and self._chat_capture_result and self.poe_version == POE2:
            if event.type() == QEvent.KeyPress and _key_event_matches_hotkey(
                event, self._app_config.get("hotkeys", {}).get(POETORE_CLOSE_CHAT, "none"),
            ):
                self._chat_close_key = event.key()
                event.accept()
                return True
            if event.type() == QEvent.KeyRelease and self._chat_close_key == event.key():
                event.accept()
                if not event.isAutoRepeat():
                    self._close_and_return_to_poe(close_chat=True)
                return True
        if event.type() == QEvent.KeyPress and self.isVisible():
            is_escape = event.key() == Qt.Key_Escape
            if (
                is_escape
                and self._listing_detail_pinned_key is not None
                and self._listing_detail_card is not None
                and self._listing_detail_card.isVisible()
            ):
                event.accept()
                self._hide_listing_item_detail()
                return True
            close_hotkey = self._app_config.get("hotkeys", {}).get(
                "poetore_close", "alt+w"
            )
            if is_escape or _key_event_matches_hotkey(event, close_hotkey):
                event.accept()
                self._close_and_return_to_poe()
                return True
            if (
                self._search_dirty
                and isinstance(watched, QLineEdit)
                and event.key() in (Qt.Key_Return, Qt.Key_Enter)
            ):
                event.accept()
                self.search_current_item()
                return True
        if (
            event.type() == QEvent.Enter
            and watched is self.price_button
            and (
                self._search_dirty
                or (
                    not self._has_searched_current_item
                    and getattr(self, "_parsed_item", None) is not None
                    and self._should_defer_initial_trade_search(self._parsed_item)
                )
            )
        ):
            self.search_current_item()
            return True
        return super().eventFilter(watched, event)

    def _toggle_mod_condition_from_text(self, row, column):
        """Awakened同様、Mod文章のクリックでも条件をON/OFFする。"""
        if column != _MOD_COLUMN_TEXT:
            return
        # ユニークロール行の文章はセル内QLabelが直接処理する。
        if self.mod_filter_tree.itemWidget(row, _MOD_COLUMN_TEXT) is not None:
            return
        checkbox_container = self.mod_filter_tree.itemWidget(
            row, _MOD_COLUMN_CHECK
        )
        checkbox = (
            checkbox_container.findChild(QCheckBox, "modFilterCheckbox")
            if checkbox_container is not None else None
        )
        if checkbox is not None:
            checkbox.toggle()

    def _close_when_focus_leaves_panel(self, old, new):
        if getattr(self, "_obs_transitioning", False):
            return
        if self._listing_detail_interaction_is_protected():
            return
        if self._keep_normal_search_open_on_focus_loss():
            return
        old_belongs = self._widget_belongs_to_panel(old)
        new_belongs = self._widget_belongs_to_panel(new)
        if new is None and self._widget_is_panel_popup(old):
            return
        if self.isVisible() and old_belongs and not new_belongs:
            if new is not None:
                self._dismiss_result()
                return
            # Popupを閉じる瞬間は一時的にnew=Noneになる。次のイベントループで
            # 実際のフォーカス先がパネル外かを確定する。
            QTimer.singleShot(0, self._close_if_focus_is_still_outside)

    def _close_if_focus_is_still_outside(self):
        app = QApplication.instance()
        if getattr(self, "_obs_transitioning", False):
            return
        if self._listing_detail_interaction_is_protected():
            return
        if self._keep_normal_search_open_on_focus_loss():
            return
        if not self.isVisible():
            return
        if self._widget_belongs_to_panel(app.focusWidget()):
            return
        if self._widget_belongs_to_panel(app.activePopupWidget()):
            return
        if app.activeWindow() is self:
            return
        self._dismiss_result()

    def _keep_normal_search_open_on_focus_loss(self) -> bool:
        """Keep interactive results open while controller input returns focus to PoE."""
        poetore_config = self._app_config.get("poetore", {})
        return bool(
            not self._capture_auto_hide
            and isinstance(poetore_config, dict)
            and poetore_config.get("keep_normal_search_open_on_focus_loss", False)
        )

    def _widget_belongs_to_panel(self, widget) -> bool:
        """QComboBoxの別ウィンドウPopupも、親コンボ経由でパネル内とみなす。"""
        current = widget if isinstance(widget, QWidget) else None
        visited = set()
        while current is not None and id(current) not in visited:
            if current is self:
                return True
            visited.add(id(current))
            current = current.parentWidget()
        return False

    def _listing_detail_interaction_is_protected(self) -> bool:
        card = self._listing_detail_card
        return bool(
            self._listing_detail_focus_close_guard
            or (
                self._listing_detail_pinned_key is not None
                and card is not None
                and card.isVisible()
            )
        )

    def _widget_is_panel_popup(self, widget) -> bool:
        return bool(
            isinstance(widget, QWidget) and
            widget.window().windowType() == Qt.Popup and
            self._widget_belongs_to_panel(widget)
        )

    def refresh_trade_leagues(self, *, force_refresh: bool = False):
        if self._league_refresh_started:
            return
        self._league_refresh_started = True
        self.league_refresh_button.setEnabled(False)
        self.league_refresh_button.setText("取得中…")

        def run():
            try:
                if self.poe_version == POE2:
                    from .poe2.trade import available_pc_leagues as poe2_available_pc_leagues
                    leagues = poe2_available_pc_leagues(force_refresh=force_refresh)
                else:
                    leagues = available_pc_leagues()
            except Exception:
                if self.poe_version == POE2:
                    from .poe2.trade import FALLBACK_LEAGUES
                    leagues = FALLBACK_LEAGUES
                else:
                    leagues = ()
            self._trade_signals.leagues_ready.emit(leagues)

        threading.Thread(target=run, daemon=True).start()

    def _show_trade_leagues(self, leagues):
        self._league_refresh_started = False
        self.league_refresh_button.setEnabled(True)
        self.league_refresh_button.setText("再取得")
        saved = self._saved_trade_league()
        if self.poe_version == POE2:
            from .poe2.trade import default_pc_league as poe2_default_pc_league
            self._auto_league = poe2_default_pc_league(tuple(leagues))
        else:
            self._auto_league = default_pc_league(tuple(leagues))
        listed_ids = {league.id for league in leagues}
        is_private = bool(re.search(r"\(PL\d+\)$", saved))
        if saved != "auto" and saved not in listed_ids and not is_private:
            saved = "auto"

        self.trade_league_combo.blockSignals(True)
        self.trade_league_combo.clear()
        self.trade_league_combo.addItem(f"自動（現行SC: {self._auto_league}）", "auto")
        for league in leagues:
            label = f"{league.id}（HC）" if league.hardcore else league.id
            self.trade_league_combo.addItem(label, league.id)
        if is_private and self.trade_league_combo.findData(saved) < 0:
            self.trade_league_combo.addItem(saved, saved)
        index = self.trade_league_combo.findData(saved)
        self.trade_league_combo.setCurrentIndex(max(0, index))
        self.trade_league_combo.blockSignals(False)
        if saved == "auto":
            self._persist_trade_league()
        self._queue_official_exchange_shadow_sync()

    def _selected_trade_league(self) -> str | None:
        selected = self._league_selection_value()
        if selected == "auto":
            return self._auto_league
        return selected or self._auto_league

    def _persist_trade_league(self):
        value = self._league_selection_value()
        if not value:
            value = "auto"
        poetore = self._app_config.setdefault("poetore", {})
        if self.poe_version == POE2:
            poetore["league_poe2"] = value
        else:
            poetore["league"] = value
        if self._save_app_config is not None:
            self._save_app_config(self._app_config)
        self._queue_official_exchange_shadow_sync()
        item = getattr(self, "_parsed_item", None)
        if item is not None:
            self._refresh_hidden_split_default(item)
            self._poe_ninja_item_key = None
            self._queue_poe_ninja_price(item)

    def _saved_trade_league(self) -> str:
        poetore = self._app_config.get("poetore", {})
        key = "league_poe2" if self.poe_version == POE2 else "league"
        return str(poetore.get(key, "auto")).strip() or "auto"

    def _selected_search_range(self) -> int:
        if self.search_range_combo.currentData() == TIER_MINIMUM_RANGE:
            return int(self.tier_fallback_combo.currentData() or 0)
        return int(self.search_range_combo.currentData() or 0)

    def _uses_tier_minimum(self) -> bool:
        return self.search_range_combo.currentData() == TIER_MINIMUM_RANGE

    def _resolved_trade_filters(self, item, preset):
        if self.poe_version == POE2:
            from .poe2.trade import poe2_trade_filters
            virtual_ref = (
                self.virtual_augment_combo.currentData()
                if not self.virtual_augment_combo.isHidden() else None
            )
            virtual_count = (
                self.virtual_augment_count_combo.currentData()
                if not self.virtual_augment_count_combo.isHidden() else None
            )
            return apply_search_range(
                poe2_trade_filters(item, virtual_ref, preset, virtual_count),
                self._selected_search_range(),
                item,
                poe2_rules=True,
                preset=preset,
                tier_minimum=self._uses_tier_minimum(),
            )
        resolved = apply_search_range(
            resolve_trade_stat_filters(
                item, preset, self._trade_base_type, self._trade_item_name,
            ),
            self._selected_search_range(),
            item,
        )
        generated = ()
        if (
            item.raw_text == self._heist_unique_mod_item_key
            and self._heist_unique_mod_stable_id
        ):
            from src.poetore.heist_curio import curio_unique_mod_filters

            existing = {(row.stat_id, row.ref) for row in resolved}
            generated = tuple(
                row
                for row in curio_unique_mod_filters(self._heist_unique_mod_stable_id)
                if (row.stat_id, row.ref) not in existing
            )
        if item.raw_text == self._heist_trinket_mod_item_key:
            existing = {(row.stat_id, row.ref) for row in (*resolved, *generated)}
            generated = (
                *generated,
                *(
                    row
                    for row in self._heist_trinket_mod_filters
                    if (row.stat_id, row.ref) not in existing
                ),
            )
        return (*resolved, *generated)

    def _search_range_changed(self):
        value = self.search_range_combo.currentData()
        self._app_config.setdefault("poetore", {})["search_stat_range"] = value
        self.tier_fallback_combo.setVisible(value == TIER_MINIMUM_RANGE)
        self._fit_search_range_width()
        if self._save_app_config is not None:
            self._save_app_config(self._app_config)
        self._recalculate_search_range()

    def _tier_fallback_changed(self):
        value = int(self.tier_fallback_combo.currentData() or 0)
        self._app_config.setdefault("poetore", {})[
            "search_stat_tier_fallback"
        ] = value
        if self._save_app_config is not None:
            self._save_app_config(self._app_config)
        if self._uses_tier_minimum():
            self._recalculate_search_range()

    def _recalculate_search_range(self):
        item = getattr(self, "_parsed_item", None)
        if item is not None:
            previous_filters = self._selected_stat_filters()
            preset = str(self.trade_preset_combo.currentData() or PRESET_FINISHED)
            resolved_filters = self._resolved_trade_filters(item, preset)
            enabled_by_key: dict[tuple, list[bool]] = {}
            for row in previous_filters:
                key = self._stat_filter_identity(row)
                enabled_by_key.setdefault(key, []).append(row.enabled)
            adjusted_filters = []
            for row in resolved_filters:
                states = enabled_by_key.get(self._stat_filter_identity(row))
                adjusted_filters.append(
                    replace(row, enabled=states.pop(0)) if states else row
                )
            self._populate_stat_filters(tuple(adjusted_filters))
            # Area Lv等の上部チップも共通許容幅から再生成する。以前はMod一覧
            # だけが更新され、表示と実際の送信値に古い値が残っていた。
            self._special_chip_item_key = None
            self._configure_special_filter_chips(item, resolved_filters)
            self._mark_search_dirty()

    def _trade_options_mode_key(self) -> str:
        return POE2 if self.poe_version == POE2 else POE1

    def _restore_trade_options(self):
        poetore = self._app_config.get("poetore", {})
        options = poetore.get("trade_options", {})
        mode_options = options.get(self._trade_options_mode_key(), {})
        if not isinstance(mode_options, dict):
            mode_options = {}
        if not self._remember_trade_options:
            mode_options = {}
        for combo, key, fallback in (
            (self.trade_status_combo, "status", "instant"),
            (self.trade_currency_combo, "currency", "any"),
            (self.listed_within_combo, "listed_within", "any"),
        ):
            index = combo.findData(mode_options.get(key, fallback))
            combo.setCurrentIndex(index if index >= 0 else combo.findData(fallback))

    def _reset_trade_options_to_defaults(self):
        for combo, fallback in (
            (self.trade_status_combo, "instant"),
            (self.trade_currency_combo, "any"),
            (self.listed_within_combo, "any"),
        ):
            index = combo.findData(fallback)
            if index >= 0:
                combo.setCurrentIndex(index)

    def _remember_trade_options_changed(self, checked: bool):
        self._remember_trade_options = bool(checked)
        poetore = self._app_config.setdefault("poetore", {})
        poetore["remember_trade_options"] = self._remember_trade_options
        if self._remember_trade_options:
            self._persist_trade_options()
            return
        self._reset_trade_options_to_defaults()
        if self._save_app_config is not None:
            self._save_app_config(self._app_config)

    def _persist_trade_options(self):
        if not self._remember_trade_options:
            return
        poetore = self._app_config.setdefault("poetore", {})
        options = poetore.setdefault("trade_options", {})
        if not isinstance(options, dict):
            options = {}
            poetore["trade_options"] = options
        options[self._trade_options_mode_key()] = {
            "status": str(self.trade_status_combo.currentData() or "instant"),
            "currency": str(self.trade_currency_combo.currentData() or "any"),
            "listed_within": str(
                self.listed_within_combo.currentData() or "any"
            ),
        }
        if self._save_app_config is not None:
            self._save_app_config(self._app_config)

    def _configure_virtual_augments(self, item, *, preserve_selection: bool = False):
        if self.poe_version != POE2:
            self.virtual_augment_label.hide()
            self.virtual_augment_count_combo.hide()
            self.virtual_augment_combo.hide()
            return
        from .poe2.trade import (
            available_virtual_augments, augment_socket_edit_counts,
            virtual_augment_choice_label,
        )
        selected_ref = self.virtual_augment_combo.currentData() if preserve_selection else None
        selected_count = (
            self.virtual_augment_count_combo.currentData() if preserve_selection else None
        )
        choices = available_virtual_augments(item)
        counts = augment_socket_edit_counts(item)
        self.virtual_augment_count_combo.blockSignals(True)
        self.virtual_augment_count_combo.clear()
        for count, label in counts:
            self.virtual_augment_count_combo.addItem(label, count)
        count_index = self.virtual_augment_count_combo.findData(selected_count)
        self.virtual_augment_count_combo.setCurrentIndex(max(count_index, 0))
        self.virtual_augment_count_combo.blockSignals(False)
        selected_count = self.virtual_augment_count_combo.currentData()
        self.virtual_augment_combo.blockSignals(True)
        self.virtual_augment_combo.clear()
        self.virtual_augment_combo.addItem("仮挿入しない", None)
        for choice in choices:
            label = virtual_augment_choice_label(item, choice, selected_count)
            self.virtual_augment_combo.addItem(
                label, choice["ref_name"],
            )
            self.virtual_augment_combo.setItemData(
                self.virtual_augment_combo.count() - 1, label, Qt.ToolTipRole,
            )
        popup_width = self.virtual_augment_combo.view().sizeHintForColumn(0) + 36
        self.virtual_augment_combo.view().setMinimumWidth(min(760, max(220, popup_width)))
        augment_index = self.virtual_augment_combo.findData(selected_ref)
        self.virtual_augment_combo.setCurrentIndex(max(augment_index, 0))
        self.virtual_augment_combo.blockSignals(False)
        visible = bool(choices)
        self.virtual_augment_label.setVisible(visible)
        self.virtual_augment_count_combo.setVisible(visible)
        self.virtual_augment_combo.setVisible(visible)

    def _virtual_augment_count_changed(self, _index):
        item = getattr(self, "_parsed_item", None)
        if item is None:
            return
        from .poe2.trade import available_virtual_augments, virtual_augment_choice_label
        selected_ref = self.virtual_augment_combo.currentData()
        selected_count = self.virtual_augment_count_combo.currentData()
        self.virtual_augment_combo.blockSignals(True)
        self.virtual_augment_combo.clear()
        self.virtual_augment_combo.addItem("仮挿入しない", None)
        for choice in available_virtual_augments(item):
            label = virtual_augment_choice_label(item, choice, selected_count)
            self.virtual_augment_combo.addItem(label, choice["ref_name"])
            self.virtual_augment_combo.setItemData(
                self.virtual_augment_combo.count() - 1, label, Qt.ToolTipRole,
            )
        index = self.virtual_augment_combo.findData(selected_ref)
        self.virtual_augment_combo.setCurrentIndex(max(index, 0))
        self.virtual_augment_combo.blockSignals(False)
        self._virtual_augment_changed(0)

    def _virtual_augment_changed(self, _index):
        item = getattr(self, "_parsed_item", None)
        if item is None:
            return
        preset = str(self.trade_preset_combo.currentData() or PRESET_FINISHED)
        self._populate_stat_filters(self._resolved_trade_filters(item, preset))
        self._mark_search_dirty()

    @staticmethod
    def _stat_filter_identity(row: TradeStatFilter) -> tuple:
        """数値範囲と選択状態を除いた、再生成前後で安定する行識別子。"""
        return (
            row.stat_id,
            row.ref,
            row.text,
            row.kind,
            row.option_value,
            row.group_type,
            row.group_key,
            row.selection_reason,
        )

    def _league_selection_value(self) -> str:
        index = self.trade_league_combo.currentIndex()
        text = self.trade_league_combo.currentText().strip()
        if index >= 0 and text == self.trade_league_combo.itemText(index):
            selected = self.trade_league_combo.itemData(index)
            if selected:
                return str(selected)
        return text

    def _queue_poe_ninja_price(self, item):
        league = self._selected_trade_league()
        self._queue_official_exchange_shadow_sync()
        trade_name = self._trade_item_name
        trade_base_type = self._trade_base_type
        key = (
            item.raw_text, league, str(trade_name or ""),
            str(trade_base_type or ""),
        )
        if key == self._poe_ninja_item_key:
            return
        self._poe_ninja_item_key = key
        trace = self._current_performance_trace
        self._hide_poe_ninja_price(key)
        self._hide_related_items(key)
        self._queue_divine_rate(league)
        if trace is not None:
            self._poe_ninja_performance_traces[key] = trace
            trace.mark("poe_ninja_queued", league=league)
        if not league:
            return

        self._queue_related_items(item, league, key)

        official_expected = (
            is_poe2_exchange_price_item(item)
            if self.poe_version == POE2
            else is_poe1_exchange_price_item(item)
        )

        def run():
            if trace is not None:
                trace.mark("poe_ninja_lookup_started")
            result = None
            ninja_failed = False
            try:
                if self.poe_version == POE2:
                    if _is_poe2_exchange_price_item(item, self.poe_version):
                        result = default_poe_ninja_service.lookup_poe2_exchange(
                            item, league,
                            trade_name=trade_name,
                            trade_base_type=trade_base_type,
                        )
                    else:
                        result = default_poe_ninja_service.lookup_poe2_unique(
                            item, league,
                            trade_name=trade_name,
                            trade_base_type=trade_base_type,
                        )
                else:
                    result = default_poe_ninja_service.lookup(
                        item, league,
                        trade_name=trade_name,
                        trade_base_type=trade_base_type,
                    )
            except Exception:
                ninja_failed = True
                if trace is not None:
                    trace.mark("poe_ninja_lookup_failed")
            else:
                if trace is not None:
                    trace.mark(
                        "poe_ninja_lookup_completed",
                        matched=result is not None,
                    )

            official = self._record_official_exchange_shadow(
                item, league, result, trade_name, trade_base_type,
            )
            official_accepted = bool(
                official is not None
                and official.status in {"accepted_direct", "accepted_divine"}
            )
            if result is not None or official_accepted:
                self._trade_signals.reference_price_ready.emit(
                    key, result, official, official_expected,
                )
            else:
                self._trade_signals.poe_ninja_failed.emit(key)
            if ninja_failed and official_accepted and trace is not None:
                trace.mark("official_reference_price_used_after_ninja_failure")

        threading.Thread(target=run, daemon=True).start()

    def _queue_related_items(self, item, league: str, key) -> None:
        """Resolve related prices independently from the primary ninja request."""
        def run():
            try:
                related = (
                    self._lookup_poe2_related_items(item, league)
                    if self.poe_version == POE2
                    else self._lookup_related_items(item, league)
                )
            except Exception:  # noqa: BLE001 - related prices are optional
                related = None
            if related:
                self._trade_signals.related_items_ready.emit(key, related)
            else:
                self._trade_signals.related_items_failed.emit(key)

        threading.Thread(target=run, daemon=True).start()

    def _queue_official_exchange_shadow_sync(self):
        """Refresh the official price table outside the UI thread."""
        league = self._selected_trade_league()
        default_official_exchange_shadow_service.queue_sync(
            self.poe_version,
            league,
            on_complete=self._official_exchange_sync_completed,
        )

    def _official_exchange_sync_completed(self, summary):
        self._trade_signals.official_exchange_synced.emit(
            str(summary.get("poe_version") or ""),
            str(summary.get("league") or ""),
        )

    def _refresh_reference_price_after_official_sync(self, poe_version, league):
        if poe_version != self.poe_version or league != self._selected_trade_league():
            return
        item = getattr(self, "_parsed_item", None)
        if item is None:
            return
        self._poe_ninja_item_key = None
        self._invalidate_divine_rate_request()
        self._queue_poe_ninja_price(item)

    def _record_official_exchange_shadow(
        self, item, league, poe_ninja_price, trade_name=None, trade_base_type=None,
    ):
        """Compare one searched item, append an audit event, and return its decision."""
        if not league:
            return None
        divine_rate = None
        if poe_ninja_price is not None:
            try:
                if self.poe_version == POE2:
                    divine_rate = default_poe_ninja_service.divine_exalted_rate(league)
                else:
                    divine_rate = (
                        float(poe_ninja_price.divine_chaos)
                        if poe_ninja_price.divine_chaos
                        else default_poe_ninja_service.divine_chaos_rate(league)
                    )
            except Exception:
                # A robust multi-hour official price does not depend on the
                # comparison source's Divine rate.
                divine_rate = None
        try:
            reference_base = poe_ninja_reference_base(
                self.poe_version, poe_ninja_price, divine_rate=divine_rate,
            )
            return default_official_exchange_shadow_service.record_search(
                self.poe_version,
                league,
                (
                    trade_name,
                    trade_base_type,
                    getattr(poe_ninja_price, "name", None),
                    item.name,
                    item.base_type,
                ),
                reference_base_price=reference_base,
                reference_divine_rate=divine_rate,
            )
        except Exception:  # noqa: BLE001 - official mode must preserve fallback display
            return None

    def _lookup_related_items(self, item, league, primary_price=None):
        namespace = (
            "UNIQUE" if item.rarity.casefold() in {"unique", "ユニーク"}
            else "GEM" if is_gem_category(item.category)
            else "DIVINATION_CARD" if item.category == "divination_card"
            else "ITEM"
        )
        names = tuple(dict.fromkeys(
            str(value).strip() for value in (
                self._trade_item_name, self._trade_base_type,
                getattr(primary_price, "name", None), item.name, item.base_type,
            ) if value and str(value).strip()
        ))
        variant = str(
            getattr(primary_price, "variant", None) or self._trade_base_type or ""
        ) if namespace == "UNIQUE" else None
        group = next(
            (found for name in names
             if (found := related_item_group(namespace, name, variant)) is not None),
            None,
        )
        if group is None:
            return None

        all_rows = tuple(group.get("query", ())) + tuple(group.get("items", ()))
        price_by_id = resolve_reference_prices(
            POE1,
            league,
            (
                (
                    str(row.get("id", "")),
                    (str(row.get("name", "")),),
                    None,
                )
                for row in all_rows
            ),
            reference_divine_rate=None,
        )
        unresolved_rows = tuple(
            row for row in all_rows
            if price_by_id.get(str(row.get("id", ""))) is None
        )
        if unresolved_rows:
            identities = tuple(
                (
                    str(row.get("namespace", "")),
                    str(row.get("name", "")),
                    row.get("variant"),
                )
                for row in unresolved_rows
            )
            try:
                prices = default_poe_ninja_service.lookup_identities(
                    identities, league,
                )
            except Exception:  # noqa: BLE001 - official results remain usable
                prices = tuple(None for _ in identities)
            ninja_by_id = {
                str(row.get("id", "")): price
                for row, price in zip(unresolved_rows, prices)
            }
            price_by_id.update(resolve_reference_prices(
                POE1,
                league,
                (
                    (
                        str(row.get("id", "")),
                        (str(row.get("name", "")),),
                        ninja_by_id.get(str(row.get("id", ""))),
                    )
                    for row in unresolved_rows
                ),
                reference_divine_rate=None,
            ))

        def priced(rows):
            return tuple(
                ({
                    **dict(row),
                    "display_name": japanese_trade_item_label(
                        str(row.get("namespace", "")),
                        str(row.get("name", "")),
                        row.get("variant"),
                    ),
                }, price_by_id.get(str(row.get("id", ""))))
                for row in rows
            )

        return {
            "query": priced(group.get("query", ())),
            "items": priced(group.get("items", ())),
            "query_label": str(group.get("query_label") or "関連素材・同系統"),
            "current": (namespace, names[0].casefold()),
        }

    def _lookup_poe2_related_items(self, item, league, primary_price=None):
        namespace = (
            "UNIQUE" if item.rarity.casefold() in {"unique", "ユニーク"}
            else "GEM" if is_gem_category(item.category)
            else "ITEM"
        )
        names = tuple(dict.fromkeys(
            str(value).strip() for value in (
                self._trade_item_name, self._trade_base_type,
                getattr(primary_price, "name", None), item.name, item.base_type,
            ) if value and str(value).strip()
        ))
        variant = str(
            self._trade_base_type or item.base_type
            or getattr(primary_price, "variant", None) or ""
        ) if namespace == "UNIQUE" else None
        group = next(
            (found for name in names
             if (found := poe2_related_item_group(namespace, name, variant)) is not None),
            None,
        )
        if group is None:
            return None
        all_rows = tuple(group.get("query", ())) + tuple(group.get("items", ()))
        price_by_id = resolve_reference_prices(
            POE2,
            league,
            (
                (
                    str(row.get("id", "")),
                    (str(row.get("name", "")),),
                    None,
                )
                for row in all_rows
            ),
            reference_divine_rate=None,
        )
        unresolved_rows = tuple(
            row for row in all_rows
            if price_by_id.get(str(row.get("id", ""))) is None
        )
        if unresolved_rows:
            identities = tuple((
                str(row.get("namespace", "")), str(row.get("name", "")),
                row.get("variant"), row.get("ninja_type"),
            ) for row in unresolved_rows)
            try:
                prices = default_poe_ninja_service.lookup_poe2_identities(
                    identities, league,
                )
            except Exception:  # noqa: BLE001 - official results remain usable
                prices = tuple(None for _ in identities)
            ninja_by_id = {
                str(row.get("id", "")): price
                for row, price in zip(unresolved_rows, prices)
            }
            ninja_divine_rate = None
            if any(
                str(getattr(price, "quote_currency", "") or "").casefold()
                == "divine"
                for price in prices if price is not None
            ):
                try:
                    ninja_divine_rate = (
                        default_poe_ninja_service.divine_exalted_rate(league)
                    )
                except Exception:  # noqa: BLE001 - Exalted fallbacks still work
                    ninja_divine_rate = None
            price_by_id.update(resolve_reference_prices(
                POE2,
                league,
                (
                    (
                        str(row.get("id", "")),
                        (str(row.get("name", "")),),
                        ninja_by_id.get(str(row.get("id", ""))),
                    )
                    for row in unresolved_rows
                ),
                reference_divine_rate=ninja_divine_rate,
            ))
        return {
            "query": tuple((row, price_by_id.get(str(row.get("id", ""))))
                           for row in group.get("query", ())),
            "items": tuple((row, price_by_id.get(str(row.get("id", ""))))
                           for row in group.get("items", ())),
            "query_label": "関連素材・同系統",
            "current": (namespace, names[0].casefold()),
        }

    def _queue_divine_rate(self, league):
        key = str(league or "")
        if (
            key == self._divine_rate_key
            and (self.divine_rate_button.isEnabled() or time.monotonic() < self._divine_rate_retry_after)
        ):
            return
        self._divine_rate_generation += 1
        generation = self._divine_rate_generation
        self._divine_rate_key = key
        self._divine_rate_pending_generation = generation
        self._divine_rate_retry_after = float("inf")
        self.divine_rate_button.setText("⇄ …")
        self.divine_rate_button.setEnabled(False)
        self.divine_rate_button.setVisible(bool(league))
        self.divine_rate_menu.clear()
        if not league:
            self._divine_rate_pending_generation = None
            self._divine_rate_retry_after = 0.0
            self._divine_rate_watchdog.stop()
            return
        self._divine_rate_watchdog.start(DIVINE_RATE_TIMEOUT_MS)

        def run():
            try:
                rate = resolve_divine_rate(self.poe_version, league, None)
                if rate is None:
                    try:
                        ninja_rate = (
                            default_poe_ninja_service.divine_exalted_rate(league)
                            if self.poe_version == POE2
                            else default_poe_ninja_service.divine_chaos_rate(league)
                        )
                    except Exception:  # noqa: BLE001 - no fallback is available
                        ninja_rate = None
                    rate = resolve_divine_rate(
                        self.poe_version, league, ninja_rate,
                    )
            except Exception:
                self._trade_signals.divine_rate_failed.emit(key, generation)
            else:
                if rate is None:
                    self._trade_signals.divine_rate_failed.emit(key, generation)
                else:
                    self._trade_signals.divine_rate_ready.emit(
                        key, generation, rate,
                    )

        threading.Thread(target=run, daemon=True).start()

    def _accept_divine_rate_result(self, key, generation, rate):
        if (
            key != self._divine_rate_key
            or generation != self._divine_rate_pending_generation
        ):
            return
        self._divine_rate_pending_generation = None
        self._divine_rate_watchdog.stop()
        self._show_divine_rate(key, rate)

    def _reject_divine_rate_result(self, key, generation):
        if (
            key != self._divine_rate_key
            or generation != self._divine_rate_pending_generation
        ):
            return
        self._divine_rate_pending_generation = None
        self._divine_rate_watchdog.stop()
        self._hide_divine_rate(key)

    def _divine_rate_request_timed_out(self):
        generation = self._divine_rate_pending_generation
        if generation is None:
            return
        self._reject_divine_rate_result(self._divine_rate_key, generation)

    def _invalidate_divine_rate_request(self):
        self._divine_rate_generation += 1
        self._divine_rate_pending_generation = None
        self._divine_rate_watchdog.stop()
        self._divine_rate_key = None
        self._divine_rate_retry_after = 0.0

    @staticmethod
    def _awakened_round(value: float) -> int:
        return math.floor(value + 0.5)

    def _show_divine_rate(self, key, rate):
        if key != self._divine_rate_key:
            return
        source = getattr(rate, "source", "poe_ninja")
        rate_value = float(getattr(rate, "base_amount", rate))
        self.divine_rate_button.setText(f"⇄ {self._awakened_round(rate_value)}")
        self.divine_rate_button.setEnabled(True)
        self._divine_rate_retry_after = 0.0
        self.divine_rate_button.show()
        self.divine_rate_menu.clear()
        divine_icon_path = _asset_icon_path(
            _price_currency_icon_filename("divine", self.poe_version)
        )
        quote_currency = "exalted" if self.poe_version == POE2 else "chaos"
        quote_abbreviation = "ex" if self.poe_version == POE2 else "c"
        quote_icon_path = _asset_icon_path(
            _price_currency_icon_filename(quote_currency, self.poe_version)
        )
        for step in range(1, 10):
            divine = step / 10
            quote_amount = self._awakened_round(rate_value * divine)
            action = QWidgetAction(self.divine_rate_menu)
            action.setText(
                f"{divine:.1f} div  →  {quote_amount} {quote_abbreviation}"
            )
            row = QWidget(self.divine_rate_menu)
            layout = QHBoxLayout(row)
            layout.setContentsMargins(10, 3, 14, 3)
            layout.setSpacing(5)
            for icon_path, text in (
                (divine_icon_path, f"{divine:.1f}"),
                (None, "→"),
                (quote_icon_path, str(quote_amount)),
            ):
                if icon_path is not None:
                    icon = QLabel()
                    pixmap = QPixmap(str(icon_path))
                    icon.setPixmap(pixmap.scaled(
                        18, 18, Qt.KeepAspectRatio, Qt.SmoothTransformation,
                    ))
                    layout.addWidget(icon)
                label = QLabel(text)
                label.setStyleSheet("color: #E6ECEA; background: transparent;")
                layout.addWidget(label)
            action.setDefaultWidget(row)
            self.divine_rate_menu.addAction(action)
        source_label = (
            "公式Currency Exchangeの直近価格"
            if source == "official" else "poe.ninja参考価格"
        )
        quote_name = "Exalted" if self.poe_version == POE2 else "Chaos"
        self.divine_rate_button.setToolTip(
            f"Divine Orbの{quote_name}換算早見表（{source_label}）"
        )

    def _hide_divine_rate(self, key=None):
        if key is not None and key != self._divine_rate_key:
            return
        self.divine_rate_button.hide()
        self.divine_rate_button.setEnabled(False)
        self.divine_rate_menu.clear()
        self._divine_rate_retry_after = (
            time.monotonic() + DIVINE_RATE_RETRY_SECONDS
        )

    def _show_poe_ninja_price(self, key, price: PoeNinjaPrice):
        if key != self._poe_ninja_item_key:
            trace = self._poe_ninja_performance_traces.pop(key, None)
            if trace is not None:
                trace.mark("stale_poe_ninja_result_discarded")
            return
        self.poe_ninja_price_label.setText("poe.ninja 参考価格")
        self.poe_ninja_price_label.setToolTip("")
        amount, currency = price.display_price_parts()
        self.poe_ninja_price_value.setText(amount)
        icon_path = _asset_icon_path(
            _price_currency_icon_filename(currency, self.poe_version)
        )
        pixmap = QPixmap(str(icon_path)) if icon_path else QPixmap()
        self.poe_ninja_currency_icon.setPixmap(
            pixmap.scaled(26, 26, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            if not pixmap.isNull() else QPixmap()
        )
        currency_name = {
            "divine": "Divine Orb",
            "chaos": "Chaos Orb",
            "exalted": "Exalted Orb",
        }[currency]
        self.poe_ninja_currency_icon.setToolTip(currency_name)
        self.poe_ninja_price_multiplier.setVisible(not pixmap.isNull())
        self.poe_ninja_currency_icon.setVisible(not pixmap.isNull())
        if pixmap.isNull():
            self.poe_ninja_price_value.setText(price.display_price())
        trend = price.trend_summary()
        self.poe_ninja_trend_label.setText(
            f"{trend[0]} {trend[1]}\n7日推移" if trend else "7日データなし"
        )
        self.poe_ninja_trend_chart.setPoints(price.graph_points())
        self._last_poe_ninja_url = price.url
        self.poe_ninja_open_button.show()
        self.poe_ninja_price_panel.show()
        trace = self._poe_ninja_performance_traces.pop(key, None)
        if trace is not None:
            trace.mark("poe_ninja_result_displayed")

    @staticmethod
    def _official_display_parts(price) -> tuple[str, str] | None:
        amount = getattr(price, "display_amount", None)
        currency_id = getattr(price, "display_currency", None)
        currency = {CHAOS: "chaos", DIVINE: "divine", EXALTED: "exalted"}.get(
            currency_id
        )
        if amount is None or currency is None:
            return None
        value = float(amount)
        if abs(value) < 1:
            text = f"{value:.2f}".rstrip("0").rstrip(".")
        elif abs(value) < 10:
            text = f"{value:.1f}".rstrip("0").rstrip(".")
        else:
            text = str(round(value))
        return text, currency

    def _show_reference_price(
        self, key, ninja_price, official_price, official_expected=False,
    ):
        """Render an official accepted price, otherwise the poe.ninja fallback."""
        if key != self._poe_ninja_item_key:
            trace = self._poe_ninja_performance_traces.pop(key, None)
            if trace is not None:
                trace.mark("stale_reference_price_discarded")
            return

        accepted = bool(
            official_price is not None
            and official_price.status in {"accepted_direct", "accepted_divine"}
        )
        if ninja_price is not None:
            self._show_poe_ninja_price(key, ninja_price)
        elif not accepted:
            self._hide_poe_ninja_price(key)
            return
        else:
            self.poe_ninja_trend_label.clear()
            self.poe_ninja_trend_chart.setPoints(())
            self._last_poe_ninja_url = ""
            self.poe_ninja_open_button.hide()
            trace = self._poe_ninja_performance_traces.pop(key, None)
            if trace is not None:
                trace.mark("official_reference_price_displayed_without_ninja")

        if not accepted:
            if official_expected or official_price is not None:
                self.poe_ninja_price_label.setText("poe.ninja 参考価格")
                self.poe_ninja_price_label.setToolTip(
                    "カレンシー交換の直近価格が未確定のため、"
                    "poe.ninjaの参考価格を表示しています"
                )
            else:
                self.poe_ninja_price_label.setToolTip(
                    "Currency Exchange対象外のため、"
                    "poe.ninjaの参考価格を表示しています"
                )
            return

        parts = self._official_display_parts(official_price)
        if parts is None:
            if ninja_price is None:
                self._hide_poe_ninja_price(key)
            return
        amount, currency = parts
        self.poe_ninja_price_label.setText("カレンシー交換 直近価格")
        route = getattr(official_price, "selected_route", None)
        route_label = "Divine直接" if route == "direct_divine" else (
            "Chaos直接" if self.poe_version == POE1 else "Exalted直接"
        )
        self.poe_ninja_price_label.setToolTip(
            "公式Currency Exchangeで直近24時間以内に取引が成立した"
            "最新1時間の平均価格"
            f"（{route_label}）"
        )
        self.poe_ninja_price_value.setText(amount)
        icon_path = _asset_icon_path(
            _price_currency_icon_filename(currency, self.poe_version)
        )
        pixmap = QPixmap(str(icon_path)) if icon_path else QPixmap()
        self.poe_ninja_currency_icon.setPixmap(
            pixmap.scaled(26, 26, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            if not pixmap.isNull() else QPixmap()
        )
        currency_name = {
            "divine": "Divine Orb",
            "chaos": "Chaos Orb",
            "exalted": "Exalted Orb",
        }[currency]
        self.poe_ninja_currency_icon.setToolTip(currency_name)
        self.poe_ninja_price_multiplier.setVisible(not pixmap.isNull())
        self.poe_ninja_currency_icon.setVisible(not pixmap.isNull())
        if ninja_price is not None:
            trend = ninja_price.trend_summary()
            self.poe_ninja_trend_label.setText(
                f"{trend[0]} {trend[1]}\npoe.ninja 7日推移"
                if trend else "poe.ninja 7日データなし"
            )
        self.poe_ninja_price_panel.show()

    def _hide_poe_ninja_price(self, key=None):
        if key is not None and key != self._poe_ninja_item_key:
            trace = self._poe_ninja_performance_traces.pop(key, None)
            if trace is not None:
                trace.mark("stale_poe_ninja_error_discarded")
            return
        trace = self._poe_ninja_performance_traces.pop(key, None) if key is not None else None
        if trace is not None:
            trace.mark("poe_ninja_result_unavailable")
        self.poe_ninja_price_label.setText("poe.ninja 参考価格")
        self.poe_ninja_price_label.setToolTip("")
        self.poe_ninja_price_panel.hide()
        self.poe_ninja_price_value.setText("—")
        self.poe_ninja_price_multiplier.show()
        self.poe_ninja_currency_icon.clear()
        self.poe_ninja_currency_icon.setToolTip("")
        self.poe_ninja_trend_label.clear()
        self.poe_ninja_trend_chart.setPoints(())
        self._last_poe_ninja_url = ""
        self.poe_ninja_open_button.show()

    def _show_related_items(self, key, result):
        if key != self._poe_ninja_item_key:
            return
        self.related_items_tree.clear()
        current = result.get("current")
        for title, rows in (
            (str(result.get("query_label") or "関連素材・同系統"), result.get("query", ())),
            ("報酬・派生品", result.get("items", ())),
        ):
            if not rows:
                continue
            parent = QTreeWidgetItem([title, ""])
            self.related_items_tree.addTopLevelItem(parent)
            for row, price in rows:
                is_current = (
                    str(row.get("namespace", "")), str(row.get("name", "")).casefold()
                ) == current
                display_name = str(row.get("display_name") or row["name"])
                label = f"● {display_name}" if is_current else display_name
                child = QTreeWidgetItem([
                    label, price.display_price() if price is not None else "—",
                ])
                if price is not None:
                    child.setToolTip(
                        1,
                        "カレンシー交換 直近価格"
                        if getattr(price, "source", "poe_ninja") == "official"
                        else "poe.ninja 参考価格",
                    )
                parent.addChild(child)
            parent.setExpanded(True)
        visible = self.related_items_tree.topLevelItemCount() > 0
        self.related_items_panel.setVisible(visible)
        self._apply_related_items_layout(visible)

    def _hide_related_items(self, key=None):
        if key is not None and key != self._poe_ninja_item_key:
            return
        self.related_items_tree.clear()
        self.related_items_panel.hide()
        self._apply_related_items_layout(False)

    def _apply_related_items_layout(self, visible: bool):
        """関連品がある時だけ価格結果欄の一部を関連品一覧へ割り当てる。"""
        profile = _DISPLAY_SIZE_PROFILES[self._result_font_size]
        related_height = self._scaled_display_value(_RELATED_ITEMS_TREE_HEIGHT)
        self.related_items_tree.setMinimumHeight(related_height if visible else 0)
        self.related_items_tree.setMaximumHeight(related_height)
        price_height = profile["price_height"]
        if visible:
            price_height = max(
                120,
                price_height
                - self._scaled_display_value(_RELATED_ITEMS_PRICE_HEIGHT_REDUCTION),
            )
        self.price_list.setMinimumHeight(price_height)
        self._adjust_window_height_to_mod_rows()

    def _open_poe_ninja_url(self):
        if self._last_poe_ninja_url:
            QDesktopServices.openUrl(QUrl(self._last_poe_ninja_url))

    def showEvent(self, event):
        if not self._focus_signal_connected:
            QApplication.instance().focusChanged.connect(self._close_when_focus_leaves_panel)
            self._focus_signal_connected = True
        item = getattr(self, "_parsed_item", None)
        if item is not None:
            self._queue_poe_ninja_price(item)
        super().showEvent(event)
        self._notify_native_hwnd_changed()
        # Qt may recreate the native window immediately after showEvent,
        # especially after hide/show or a window-flag change. Refresh once
        # more after the event queue settles so the owner never keeps the
        # previous HWND.
        QTimer.singleShot(0, self._notify_native_hwnd_changed)

    def _notify_native_hwnd_changed(self):
        callback = getattr(self, "_native_hwnd_changed", None)
        if callback is None:
            return
        try:
            callback(int(self.winId()))
        except (RuntimeError, TypeError, ValueError):
            callback(None)

    def event(self, event):
        if (
            event.type() == QEvent.WindowDeactivate
            and self.isVisible()
            and not getattr(self, "_obs_collapsed", False)
            and not getattr(self, "_obs_transitioning", False)
            and not self._keep_normal_search_open_on_focus_loss()
        ):
            # Windows上でPoEなど別プロセスをクリックした場合、Qt内の
            # focusChangedが発生しないことがあるため非アクティブ化も拾う。
            QTimer.singleShot(0, self._close_if_focus_is_still_outside)
        return super().event(event)

    def closeEvent(self, event):
        if self._pending_helper_search is not None:
            self._invalidate_search_cycle()
        self._clear_chat_close_context()
        self._hide_listing_item_detail()
        self._passive_hotkey_display = False
        self._auto_hide_interactive = False
        self._stop_outside_click_listener()
        self._cancel_unique_icon_requests()
        cache = self._listing_detail_icon_cache
        if cache is not None and self._owns_listing_detail_icon_cache:
            cache.close(wait=False)
            self._listing_detail_icon_cache = None
        if self._focus_signal_connected:
            QApplication.instance().focusChanged.disconnect(self._close_when_focus_leaves_panel)
            self._focus_signal_connected = False
        super().closeEvent(event)

    def set_obs_streaming_mode(self, enabled: bool):
        """Keep one stable HWND alive and collapse it to its title bar for OBS."""
        enabled = bool(enabled)
        was_enabled = getattr(self, "_obs_streaming_mode", False)
        self._obs_streaming_mode = enabled
        self.setWindowTitle("ぽえとれ - 検索結果ウィンドウ" if enabled else "ぽえとれ")
        if enabled:
            if not was_enabled:
                # OBSはQt.Toolウィンドウを列挙しない環境がある。配信モードへ
                # 切り替える時だけ通常のトップレベルウィンドウを作成し直し、
                # 以後の折りたたみ／展開では同じHWNDを維持する。
                self.setWindowFlags(
                    Qt.Window | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                )
                self.setWindowFlag(Qt.WindowTransparentForInput, False)
            self._restore_obs_geometry()
            self.collapse_for_obs()
            self.show()
        elif self.isVisible():
            self.setWindowOpacity(1.0)
            self._obs_collapsed = False
            self._title_bar.set_obs_collapsed(False)
            self._obs_content.show()
            self._panel.layout().setContentsMargins(10, 5, 10, 9)
            self.setMaximumHeight(16777215)
            self.hide()
            self.setWindowFlags(
                Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
            )
            self.setWindowFlag(Qt.WindowTransparentForInput, False)

    def collapse_for_obs(self):
        self._hide_listing_item_detail()
        if not getattr(self, "_obs_streaming_mode", False):
            self.close()
            return
        if not getattr(self, "_obs_collapsed", False) and (
            self.isVisible() or not hasattr(self, "_obs_expanded_size")
        ):
            self._obs_expanded_size = self.size()
        self._obs_collapsed = True
        self._obs_content.hide()
        self._title_bar.set_obs_collapsed(True)
        self._panel.layout().setContentsMargins(6, 2, 6, 2)
        collapsed_height = 30
        self.setMinimumHeight(0)
        self.setMaximumHeight(collapsed_height)
        self.resize(self.width(), collapsed_height)
        self._apply_obs_title_bar_opacity()
        self.show()
        self.raise_()
        self._persist_obs_geometry()

    def _expand_for_obs(self):
        if not getattr(self, "_obs_streaming_mode", False):
            return
        # 折りたたみ高の上限を解除した瞬間に、空の大きな中間フレームが
        # Windowsへ描画されないよう、完成状態まで非表示で組み替える。
        self._obs_transitioning = True
        self.hide()
        self.setWindowOpacity(1.0)
        self._obs_collapsed = False
        self._title_bar.set_obs_collapsed(False)
        self._obs_content.show()
        self._panel.layout().setContentsMargins(10, 5, 10, 9)
        self.setMaximumHeight(16777215)
        target = getattr(self, "_obs_expanded_size", None)
        if target is not None:
            self.resize(target)

    def _dismiss_result(self):
        if self._pending_helper_search is not None:
            self._invalidate_search_cycle()
        self._clear_chat_close_context()
        if getattr(self, "_obs_streaming_mode", False):
            self.collapse_for_obs()
        else:
            self.close()

    def _obs_config(self):
        poetore = self._app_config.setdefault("poetore", {})
        return poetore.setdefault("obs_streaming", {})

    def _apply_obs_title_bar_opacity(self):
        """Apply the configured opacity only while the OBS waiting bar is shown."""
        try:
            opacity_pct = int(self._obs_config().get("title_bar_opacity", 100))
        except (TypeError, ValueError):
            opacity_pct = 100
        self.setWindowOpacity(max(0, min(opacity_pct, 100)) / 100.0)

    def _restore_obs_geometry(self):
        geometry = self._obs_config().get("geometry", {})
        if not isinstance(geometry, dict):
            return
        try:
            if geometry.get("width") and geometry.get("height"):
                self._obs_expanded_size = QSize(
                    int(geometry["width"]), int(geometry["height"])
                )
            if geometry.get("x") is not None and geometry.get("y") is not None:
                self.move(int(geometry["x"]), int(geometry["y"]))
        except (TypeError, ValueError):
            return

    def _persist_obs_geometry(self):
        if not getattr(self, "_obs_streaming_mode", False):
            return
        size = getattr(self, "_obs_expanded_size", self.size())
        self._obs_config()["geometry"] = {
            "x": self.x(), "y": self.y(),
            "width": size.width(), "height": size.height(),
        }
        if self._save_app_config is not None:
            self._save_app_config(self._app_config)

    def capture_from_poe(
        self,
        performance_trace: SearchPerformanceTrace | None = None,
        *,
        auto_hide: bool = False,
        capture_hotkey: str | None = None,
        open_chat: bool = False,
    ):
        """PoE 3.29以降の詳細形式コピーを一度だけ取得して解析する。"""
        from pynput.keyboard import Controller, Key

        trace = performance_trace or start_search_trace("alt_d_direct")
        self._pending_performance_trace = trace
        trace.mark("capture_started")

        # この時点ではPoEが前面。コピー後にぽえとれがフォーカスを取る前に保存する。
        self._placement_context = capture_placement_context()
        self._capture_auto_hide = auto_hide
        self._clear_chat_close_context()
        self._capture_open_chat = open_chat
        # Cancel a pending clipboard read from a previous capture.
        self._clipboard_wait_generation = getattr(self, "_clipboard_wait_generation", 0) + 1
        self._capture_hotkey = str(
            capture_hotkey
            or self._app_config.get("hotkeys", {}).get(
                "poetore_auto_hide" if auto_hide else "poetore_capture",
                "ctrl+d" if auto_hide else "alt+d",
            )
        )
        self._auto_hide_hotkey_released = False
        self._auto_hide_origin = self._placement_context.cursor_pos
        self._auto_hide_interactive = False
        foreground = get_foreground_window()
        self._poe_window_hwnd = (
            foreground if is_path_of_exile_window(foreground) else None
        )
        self._capture_keyboard = Controller()
        generation = getattr(self, "_capture_release_generation", 0) + 1
        self._capture_release_generation = generation
        self._capture_copy_started = False
        self._capture_modifier_waits = 0
        self._capture_modifier_retry_pending = False
        hold_modifier = next(
            (
                token.strip().casefold()
                for token in self._capture_hotkey.split("+")
                if token.strip().casefold() in {"ctrl", "control", "alt"}
            ),
            None,
        )
        self._capture_copy_keys = (
            ("c",) if auto_hide and hold_modifier in {"ctrl", "control"}
            else (Key.ctrl, "c")
        )
        if open_chat:
            # The chat-specific action is dispatched only on key release.
            self._start_capture_copy(generation, "chat_hotkey_released")
            return
        if (
            auto_hide
            and self._capture_target_is_foreground()
            and self._release_auto_hide_trigger_key(self._capture_hotkey, Key)
        ):
            trace.mark("copy_scheduled", release_wait_timeout_ms=30)
            QTimer.singleShot(
                30,
                lambda: self._start_capture_copy(generation, "trigger_key_released"),
            )
        trace.mark("copy_scheduled", release_wait_timeout_ms=250)
        QTimer.singleShot(
            250,
            lambda: self._start_capture_copy(generation, "release_timeout"),
        )

    def _release_auto_hide_trigger_key(self, hotkey: str | None, key_enum) -> bool:
        """Release only the non-modifier key, matching Awakened's hold-key mode."""
        tokens = [token.strip().casefold() for token in str(hotkey or "").split("+")]
        trigger_keys = [
            token for token in tokens
            if token and token not in {"ctrl", "control", "alt", "shift", "win", "meta"}
        ]
        if len(trigger_keys) != 1:
            return False
        token = trigger_keys[0]
        key = token if len(token) == 1 else getattr(key_enum, token, None)
        if key is None:
            return False
        from src.utils.internal_key_input import internal_key_input

        try:
            # Suppress only this synthetic release, not the user's following Ctrl-up.
            with internal_key_input(cooldown_seconds=0):
                self._capture_keyboard.release(key)
        except Exception:
            return False
        return True

    def capture_hotkey_released(self):
        """Start copying once every key in the configured capture hotkey is up."""
        if self._capture_auto_hide:
            self._auto_hide_hotkey_released = True
        generation = getattr(self, "_capture_release_generation", None)
        if generation is not None:
            self._start_capture_copy(generation, "hotkey_released")

    def _start_capture_copy(self, generation: int, source: str):
        if generation != getattr(self, "_capture_release_generation", None):
            return
        if getattr(self, "_capture_copy_started", False):
            return
        trace = self._pending_performance_trace
        if not self._capture_target_is_foreground():
            self._capture_copy_started = True
            if trace is not None:
                trace.mark("copy_aborted", reason="foreground_changed")
            self._pending_performance_trace = None
            return
        if (
            not self._capture_auto_hide
            and self._physical_capture_extra_modifier_down()
        ):
            if self._capture_modifier_retry_pending:
                return
            if self._capture_modifier_waits >= 75:
                self._capture_copy_started = True
                if trace is not None:
                    trace.mark("copy_aborted", reason="modifier_still_held")
                self._pending_performance_trace = None
                return
            self._capture_modifier_waits += 1
            self._capture_modifier_retry_pending = True
            QTimer.singleShot(
                20,
                lambda: self._retry_capture_after_modifier(generation),
            )
            return
        self._capture_copy_started = True
        keys = self._capture_copy_keys
        if keys == ("c",) and not self._physical_capture_ctrl_down():
            from pynput.keyboard import Key

            keys = (Key.ctrl, "c")
        if trace is not None:
            trace.mark("copy_triggered", source=source)
        if getattr(self, "_capture_open_chat", False):
            if self._physical_capture_ctrl_down():
                self._pending_performance_trace = None
                return
            self._press_capture_enter()
            QTimer.singleShot(100, lambda: self._copy_after_opening_chat(generation, keys))
            return
        self._send_copy(keys, self._capture_item_copy)

    def _press_capture_enter(self):
        from pynput.keyboard import Key
        from src.utils.internal_key_input import internal_key_input

        with internal_key_input():
            self._capture_keyboard.press(Key.enter)
            self._capture_keyboard.release(Key.enter)

    def _copy_after_opening_chat(self, generation: int, keys):
        if generation != self._capture_release_generation:
            return
        if not self._capture_target_is_foreground() or (
            self._physical_capture_extra_modifier_down() or self._physical_capture_ctrl_down()
        ):
            self._pending_performance_trace = None
            return
        self._send_copy(keys, self._capture_item_copy)

    def _retry_capture_after_modifier(self, generation: int):
        if generation == self._capture_release_generation:
            self._capture_modifier_retry_pending = False
            self._start_capture_copy(generation, "modifier_wait")

    @staticmethod
    def _physical_capture_extra_modifier_down() -> bool:
        if sys.platform == "win32":
            import ctypes

            get_state = ctypes.windll.user32.GetAsyncKeyState
            return any(
                get_state(key) & 0x8000 for key in (0x12, 0x10)
            )  # Alt, Shift
        return bool(
            QApplication.queryKeyboardModifiers()
            & (Qt.AltModifier | Qt.ShiftModifier)
        )

    def _capture_target_is_foreground(self) -> bool:
        target = self._poe_window_hwnd
        return target is not None and get_foreground_window() == target

    @staticmethod
    def _physical_capture_ctrl_down() -> bool:
        if sys.platform == "win32":
            import ctypes

            return bool(ctypes.windll.user32.GetAsyncKeyState(0x11) & 0x8000)
        return bool(QApplication.queryKeyboardModifiers() & Qt.ControlModifier)

    def _send_copy(self, keys, callback):
        from src.utils.internal_key_input import internal_key_input

        trace = self._pending_performance_trace
        if trace is not None:
            trace.mark("copy_keys_started")
        previous_token = clipboard_change_token(QApplication.clipboard())
        with internal_key_input(
            cooldown_seconds=0 if self._capture_auto_hide else 0.12,
        ):
            for key in keys:
                self._capture_keyboard.press(key)
            for key in reversed(keys):
                self._capture_keyboard.release(key)
        if trace is not None:
            trace.mark(
                "copy_keys_sent", clipboard_poll_ms=10, callback_timeout_ms=300,
            )
        generation = getattr(self, "_clipboard_wait_generation", 0) + 1
        self._clipboard_wait_generation = generation
        self._wait_for_clipboard_update(previous_token, callback, generation, 0)

    def _wait_for_clipboard_update(self, previous_token, callback, generation, elapsed_ms):
        """Continue as soon as Ctrl+C rewrites the clipboard, with a safe timeout."""
        if generation != getattr(self, "_clipboard_wait_generation", None):
            return
        current_token = clipboard_change_token(QApplication.clipboard())
        trace = self._pending_performance_trace
        if current_token != previous_token:
            if trace is not None:
                trace.mark("clipboard_change_detected", wait_ms=elapsed_ms)
            callback()
            return
        if elapsed_ms >= 300:
            if trace is not None:
                trace.mark("clipboard_change_timeout", wait_ms=elapsed_ms)
            self._pending_performance_trace = None
            self._last_capture_parse_error = "クリップボードに新しいアイテム情報が届きませんでした。"
            if self._capture_error_notification_enabled():
                self._build_capture_error_dialog().exec()
            return
        delay_ms = min(10, 300 - elapsed_ms)
        QTimer.singleShot(
            delay_ms,
            lambda: self._wait_for_clipboard_update(
                previous_token, callback, generation, elapsed_ms + delay_ms,
            ),
        )

    def _build_capture_error_dialog(self) -> QMessageBox:
        """Create a readable error dialog that matches the dark poetore theme."""
        hotkey = QKeySequence(self._capture_hotkey).toString(
            QKeySequence.PortableText
        ) or self._capture_hotkey
        hotkey = " + ".join(part.strip() for part in hotkey.split("+"))
        message = QMessageBox(self)
        message.setObjectName("poetoreCaptureError")
        message.setIcon(QMessageBox.Icon.Warning)
        message.setText(
            "アイテムを取得できませんでした。\n"
            "PoEがアクティブでない可能性があります。\n"
            "PoEを前面にしてアイテムへカーソルを合わせ、\n"
            f"もう一度 {hotkey} を押してください。"
        )
        if getattr(self, "_capture_open_chat", False):
            message.setText(
                "アイテムを取得できませんでした。\n"
                "チャットを閉じてからパッドでアイテムを選び、"
                f"もう一度 {hotkey} を押してください。"
            )
        message.setStandardButtons(QMessageBox.StandardButton.Ok)
        parse_error = str(getattr(self, "_last_capture_parse_error", "") or "").strip()
        if parse_error:
            message.setDetailedText(f"解析エラー: {parse_error}")
        # QMessageBox may reset an empty application title while configuring its buttons.
        message.setWindowTitle("取り込めませんでした")
        message.setStyleSheet("""
            QMessageBox {
                background-color: #111111;
                color: #E6ECEA;
            }
            QMessageBox QLabel {
                background-color: transparent;
                color: #E6ECEA;
                font-family: "Noto Sans JP", sans-serif;
                font-size: 12px;
            }
            QMessageBox QPushButton {
                min-width: 54px;
                padding: 5px 12px;
                background-color: #1a1a1a;
                color: #65FFCA;
                border: 1px solid #65FFCA;
                border-radius: 3px;
                font-weight: 700;
            }
            QMessageBox QPushButton:hover {
                background-color: #2a2a2a;
                border-color: #ffffff;
            }
            QMessageBox QPushButton:pressed {
                background-color: #000000;
            }
        """)
        return message

    def _capture_error_notification_enabled(self) -> bool:
        """Return whether clipboard/parse failures should open a dialog."""
        poetore = self._app_config.get("poetore", {})
        poetore = poetore if isinstance(poetore, dict) else {}
        return bool(poetore.get("capture_error_notification_enabled", False))

    def _capture_item_copy(self):
        trace = self._pending_performance_trace
        copied_text = read_item_clipboard(QApplication.clipboard())
        if trace is not None:
            trace.mark("clipboard_read", characters=len(copied_text))
        # Invalidate an older asynchronous search before parsing the new copy.
        # Otherwise an old result can arrive during a slower PoE2 parse and be
        # painted briefly for the newly captured item.
        self._invalidate_search_cycle()
        self._parsed_item = None
        self._parsed_item_source_text = None
        self._parsed_item_poe_version = None
        try:
            item = self._parse_item_text(copied_text)
        except (ItemParseError, ValueError) as error:
            if trace is not None:
                trace.mark("clipboard_parse_failed")
            self._last_capture_parse_error = str(error)
            self._pending_performance_trace = None
            if self._capture_error_notification_enabled():
                self._build_capture_error_dialog().exec()
            return
        self._last_capture_parse_error = ""
        if trace is not None:
            trace.mark(
                "clipboard_parsed", category=item.category, modifiers=len(item.modifiers),
            )
        copied_name = item.name if item.rarity.casefold() in {"unique", "ユニーク"} else None
        if item.category == "viscera":
            # 日英itemsは臓器だけ件数が一致せず共通IDもない。日本語公式名を
            # jp Trade APIへ直接送るため、英語への位置対応変換を行わない。
            self._trade_base_type, self._trade_item_name = item.base_type, None
        elif self.poe_version == POE2:
            self._trade_base_type, self._trade_item_name = item.base_type, copied_name
        else:
            try:
                self._trade_base_type, self._trade_item_name = english_trade_identity(
                    item, item.base_type, copied_name,
                )
            except TradeApiError:
                # 公式items取得が一時的に失敗しても、検索スレッド側で再試行できる。
                self._trade_base_type, self._trade_item_name = item.base_type, copied_name
        if trace is not None:
            trace.mark("capture_identity_resolved")
        self._preset_item_key = None
        self._reset_unique_candidates()
        self.mod_filter_tree.clear()
        self._clear_displayed_trade_result()
        # A fresh capture is a fresh search cycle even when the copied text is
        # byte-for-byte identical to the previously searched rare item.
        self._has_searched_current_item = False
        self._search_dirty = False
        self.input_edit.setPlainText(copied_text)
        defer_initial_search = self._should_defer_initial_trade_search(item)
        self.parse_current_text(
            parsed_item=item,
            search_cycle_already_invalidated=True,
        )
        if trace is not None:
            trace.mark("capture_ui_populated")
        self._chat_capture_result = bool(getattr(self, "_capture_open_chat", False))
        self.show_at_context(
            self._placement_context, activate=not self._capture_auto_hide,
        )
        if trace is not None:
            trace.mark("window_shown")
        if defer_initial_search:
            if trace is not None:
                trace.mark("initial_search_deferred")
            self._pending_performance_trace = None
            self._set_price_status("検索条件を確認して「検索」を押してください。")
            self.price_button.setEnabled(True)
            return
        # Run every initial search through the same fully populated UI state as
        # a manual re-search.  Starting the worker while Mod rows were still
        # being built created a second request path whose effective filters
        # could differ from the conditions shown on screen.
        self.search_current_item()

    def show_heist_curio_match(self, match, placement_context):
        """Open one trusted Curio identity in the normal PoE1 price checker."""
        from src.poetore.heist_curio import curio_item_text, trinket_mod_filters

        item = match.item
        copied_text = curio_item_text(item)
        self._invalidate_search_cycle()
        search = item.search
        self._placement_context = placement_context
        self._capture_auto_hide = False
        self._trade_base_type = str(
            search.get("base_type_en") or item.base_type_en or item.name_en
        )
        self._trade_item_name = (
            str(search.get("name_en") or item.name_en)
            if item.category in {"replica_unique", "replacement_unique"}
            else None
        )
        self._heist_optional_item_level_key = (
            copied_text if bool(search.get("optional_item_level")) else None
        )
        self._heist_unique_mod_item_key = (
            copied_text
            if item.category in {"replica_unique", "replacement_unique"}
            else None
        )
        self._heist_unique_mod_stable_id = (
            item.stable_id if self._heist_unique_mod_item_key else None
        )
        self._heist_trinket_mod_item_key = (
            copied_text if item.category == "trinket" else None
        )
        self._heist_trinket_mod_filters = (
            trinket_mod_filters(match.trinket_mods)
            if self._heist_trinket_mod_item_key
            else ()
        )
        self._preset_item_key = None
        self._reset_unique_candidates()
        self.mod_filter_tree.clear()
        self._clear_displayed_trade_result()
        self._has_searched_current_item = False
        self._search_dirty = False
        self.input_edit.setPlainText(copied_text)
        # CurioItem is catalog metadata, not the ParsedItem consumed by the
        # shared price-check UI.  Keep the established synthetic-copy parse
        # path while retaining the generation invalidation above.
        self.parse_current_text(search_cycle_already_invalidated=True)
        self.show_at_context(placement_context, activate=True)
        self.search_current_item()

    def _should_defer_initial_trade_search(self, item) -> bool:
        """Guard anonymous PoE2 rare searches while auth mode runs immediately."""
        return (
            self.poe_version == POE2
            and not authenticated_search_enabled(self._app_config)
            and item.rarity.casefold() in {"rare", "レア"}
            and is_equipment_category(item.category)
        )

    def _clear_chat_close_context(self):
        self._chat_capture_result = False
        self._chat_close_key = None

    def _close_and_return_to_poe(self, *, close_chat=False):
        """操作可能なぽえとれを閉じ、アイテム取得元のPoEへ戻る。"""
        target_hwnd = self._poe_window_hwnd
        close_chat = close_chat and self.poe_version == POE2 and self._chat_capture_result
        self._poe_window_hwnd = None
        self._dismiss_result()
        if target_hwnd is None:
            return
        if not close_chat:
            QTimer.singleShot(0, lambda: focus_window(target_hwnd))
            return
        generation = getattr(self, "_capture_release_generation", None)

        def refocus():
            if getattr(self, "_capture_release_generation", None) != generation:
                return
            if not is_path_of_exile_window(target_hwnd):
                return
            focus_window(target_hwnd)
            self._close_poe_chat_when_released(target_hwnd, generation, attempts=50)

        QTimer.singleShot(0, refocus)

    def _close_poe_chat_when_released(self, target_hwnd, generation, *, attempts):
        if (
            getattr(self, "_capture_release_generation", None) != generation
            or self.poe_version != POE2
            or get_foreground_window() != target_hwnd
        ):
            return
        if (
            self._physical_capture_extra_modifier_down()
            or self._physical_capture_ctrl_down()
            or QApplication.queryKeyboardModifiers() & Qt.MetaModifier
        ):
            if attempts:
                QTimer.singleShot(
                    20, lambda: self._close_poe_chat_when_released(
                        target_hwnd, generation, attempts=attempts - 1,
                    ),
                )
            return
        self._press_capture_enter()

    def show_at_context(self, context: PlacementContext | None = None, activate: bool = True):
        context = context or capture_placement_context()
        self._placement_context = context
        poetore_config = self._app_config.get("poetore", {})
        saved_positions = (
            poetore_config.get("result_positions", {})
            if isinstance(poetore_config, dict) else {}
        )
        saved_position = (
            saved_positions.get(placement_side(context))
            if isinstance(saved_positions, dict) else None
        )
        if getattr(self, "_obs_streaming_mode", False):
            self._expand_for_obs()
        else:
            position = position_from_relative(context, self.size(), saved_position)
            self.move(position or position_for_context(context, self.size()))
        self._passive_hotkey_display = not activate
        self.show()
        self._obs_transitioning = False
        self.raise_()
        if activate:
            # QtのWindowDeactivateはWindows上でまれに届かないため、
            # 操作モードでも外側クリック監視を保険として併用する。
            self._start_outside_click_listener()
            self.activateWindow()
            self.setFocus(Qt.OtherFocusReason)
        else:
            self._start_outside_click_listener()

    def _persist_manual_result_position(self):
        """タイトルバーのドラッグ終了時だけ、検索元の側へ位置を保存する。"""
        if getattr(self, "_obs_streaming_mode", False):
            self._persist_obs_geometry()
            return
        context = self._placement_context
        if context is None:
            return
        poetore_config = self._app_config.setdefault("poetore", {})
        positions = poetore_config.setdefault("result_positions", {})
        if not isinstance(positions, dict):
            positions = {}
            poetore_config["result_positions"] = positions
        positions[placement_side(context)] = relative_panel_position(
            context, self.pos(), self.size(),
        )
        if self._save_app_config is not None:
            self._save_app_config(self._app_config)

    def _start_outside_click_listener(self):
        """Alt+D表示中だけ、ぽえとれ外のクリックを検知する。"""
        if sys.platform != "win32" or self._outside_click_listener is not None:
            return
        from pynput import mouse

        def on_click(x, y, _button, pressed):
            if pressed:
                self._trade_signals.global_mouse_pressed.emit(round(x), round(y))

        def on_move(x, y):
            self._trade_signals.global_mouse_moved.emit(round(x), round(y))

        self._outside_click_listener = mouse.Listener(
            on_click=on_click, on_move=on_move,
        )
        self._outside_click_listener.start()

    def _stop_outside_click_listener(self):
        listener = self._outside_click_listener
        self._outside_click_listener = None
        if listener is not None:
            listener.stop()

    def _handle_global_mouse_press(self, x: int, y: int):
        if not self.isVisible():
            return
        if self._auto_hide_area_contains(self._global_cursor_point(x, y)):
            if self._passive_hotkey_display and self._capture_auto_hide:
                self._enter_auto_hide_interactive()
        else:
            self._dismiss_result()

    def _handle_global_mouse_move(self, x: int, y: int):
        """Mirror Awakened's AUTO-HIDE behavior without stealing PoE focus."""
        if not self.isVisible() or not (
            self._passive_hotkey_display or self._auto_hide_interactive
        ):
            return
        point = self._global_cursor_point(x, y)
        if self._auto_hide_interactive:
            if not self._auto_hide_area_contains(point):
                self._stop_outside_click_listener()
                self._close_and_return_to_poe()
            return
        if not self._auto_hide_hotkey_released:
            if self._auto_hide_area_contains(point):
                self._enter_auto_hide_interactive()
            return
        origin = self._auto_hide_origin
        if origin is not None and (
            (point.x() - origin.x()) ** 2 + (point.y() - origin.y()) ** 2
        ) >= 40 ** 2:
            self._dismiss_result()

    def _enter_auto_hide_interactive(self):
        self._passive_hotkey_display = False
        self._auto_hide_interactive = True
        self.activateWindow()
        self.setFocus(Qt.OtherFocusReason)

    def _global_cursor_point(self, x: int, y: int) -> QPoint:
        """Use Qt's coordinate space on Windows to avoid per-monitor DPI drift."""
        if sys.platform == "win32":
            return QCursor.pos()
        return QPoint(x, y)

    def _auto_hide_area_contains(self, point: QPoint) -> bool:
        if self.frameGeometry().contains(point):
            return True
        card = self._listing_detail_card
        if (
            card is not None
            and card.isVisible()
            and card.frameGeometry().contains(point)
        ):
            return True
        popup = QApplication.instance().activePopupWidget()
        return bool(
            popup is not None
            and self._widget_belongs_to_panel(popup)
            and popup.window().frameGeometry().contains(point)
        )

    def parse_current_text(
        self,
        *,
        preserve_virtual_augment_selection: bool = False,
        parsed_item=None,
        search_cycle_already_invalidated: bool = False,
    ):
        trace = self._current_performance_trace or self._pending_performance_trace
        if trace is not None:
            trace.mark("ui_parse_started")
        self._parsed_item = None
        self._parsed_item_source_text = None
        self._parsed_item_poe_version = None
        current_text = self.input_edit.toPlainText()
        if current_text != self._heist_unique_mod_item_key:
            self._heist_unique_mod_item_key = None
            self._heist_unique_mod_stable_id = None
        if current_text != self._heist_trinket_mod_item_key:
            self._heist_trinket_mod_item_key = None
            self._heist_trinket_mod_filters = ()
        try:
            item = parsed_item or self._parse_item_text(current_text)
        except (ItemParseError, ValueError) as exc:
            if trace is not None:
                trace.mark("ui_parse_failed")
            QMessageBox.warning(self, "解析できませんでした", str(exc))
            return
        if trace is not None:
            trace.mark("ui_parse_completed", modifiers=len(item.modifiers))
        is_new_item = item.raw_text != self._active_item_key
        if is_new_item:
            self._active_item_key = item.raw_text
            self._has_searched_current_item = False
            self._search_dirty = False
            if not search_cycle_already_invalidated:
                self._invalidate_search_cycle()
            if not self._remember_trade_options:
                self._reset_trade_options_to_defaults()
        if item.raw_text != self._unique_selector_item_key:
            self._reset_unique_candidates()
            self._unique_selector_item_key = item.raw_text
        self._configure_trade_presets(item)
        self._configure_item_state_filters(item)
        self._configure_item_level(item, force=is_new_item)
        self._configure_gem_level(item)
        self._configure_quality(item)
        self._configure_gem_sockets(item)
        self._configure_links(item)
        self._configure_influence_chips(item)
        self._configure_special_filter_chips(item)
        self._configure_virtual_augments(
            item,
            preserve_selection=preserve_virtual_augment_selection,
        )
        self._update_item_header(item)
        self._parsed_item = item
        self._parsed_item_source_text = current_text
        self._parsed_item_poe_version = self.poe_version
        initial_filters = None
        if self.mod_filter_tree.topLevelItemCount() == 0:
            preset = str(self.trade_preset_combo.currentData() or PRESET_FINISHED)
            if trace is not None:
                trace.mark("initial_filter_resolution_started")
            initial_filters = self._resolved_trade_filters(item, preset)
            if trace is not None:
                trace.mark(
                    "initial_filter_resolution_completed", filters=len(initial_filters),
                )
        self.result_tree.clear()
        for label, value in (
            ("アイテムクラス", item.item_class), ("レアリティ", item.rarity),
            ("名前", item.name), ("ベースタイプ", item.base_type),
            ("カテゴリ", item.category), ("アイテムレベル", item.item_level),
            ("状態", ", ".join(item.flags) or "なし"),
        ):
            QTreeWidgetItem(self.result_tree, [label, "" if value is None else str(value)])
        properties = QTreeWidgetItem(self.result_tree, ["プロパティ", str(len(item.properties))])
        for label, value in item.properties.items():
            QTreeWidgetItem(properties, [label, value])
        modifiers = QTreeWidgetItem(self.result_tree, ["Mod", str(len(item.modifiers))])
        for mod in item.modifiers:
            values = ", ".join(f"{value:g}" for value in mod.values)
            QTreeWidgetItem(modifiers, [mod.kind, f"{mod.text}" + (f"  [{values}]" if values else "")])
        self.result_tree.expandAll()
        self.result_tree.scrollToTop()
        self._update_disenchant_dust(item)
        if initial_filters is not None:
            self._populate_stat_filters(initial_filters)
        if is_new_item:
            self._reset_mod_conditions_for_item()
        if self.poe_version == POE2:
            warnings = tuple(mod.text for mod in item.modifiers if not mod.stat_id)
        else:
            self._update_mod_warning(item)
            warnings = ()
        if self.poe_version == POE2 and warnings:
            preview = " / ".join(warnings[:3])
            suffix = f" ほか{len(warnings) - 3}件" if len(warnings) > 3 else ""
            self.mod_warning.setText(
                f"⚠ メタデータ未解決 {len(warnings)}件（検索時に公式API照合を試行）: {preview}{suffix}"
            )
            self.mod_warning.show()
        elif self.poe_version == POE2:
            self.mod_warning.clear()
            self.mod_warning.hide()
        if _is_poe2_exchange_price_item(item, self.poe_version):
            self.search_scope_notice.setText(
                "ℹ 「カレンシー交換」の対象品です。通常トレード出品検索は行わず、"
                "カレンシー交換の直近価格を優先して表示します。"
            )
            self.search_scope_notice.show()
            self.price_button.setEnabled(True)
        elif _is_valdo_map(item) and (
            item.properties.get("報酬") or item.properties.get("Reward")
            or item.properties.get("マップ完了報酬")
            or item.properties.get("Map Completion Reward")
        ):
            self.search_scope_notice.setText(
                "⚠ Valdo Mapの報酬条件を使った検索は初版では対応していません。"
                "報酬を除く条件で検索します。"
            )
            self.search_scope_notice.show()
            self.price_button.setEnabled(True)
        elif self.poe_version != POE2 and is_inscribed_ultimatum(item):
            self.search_scope_notice.setText(
                "⚠ チャレンジタイプ・報酬種類・必要なアイテム・報酬などの条件を使った検索には対応しておりません。"
            )
            self.search_scope_notice.show()
            self.price_button.setEnabled(True)
        else:
            self.search_scope_notice.clear()
            self.search_scope_notice.hide()
            self.price_button.setEnabled(True)
        if self.isVisible():
            self._queue_poe_ninja_price(item)
        if trace is not None:
            trace.mark("ui_parse_applied")

    def _parse_item_text(self, text: str):
        if self.poe_version == POE2:
            from .poe2.parser import parse_item_text as parse_poe2_item_text
            return parse_poe2_item_text(text)
        return parse_item_text(text)

    def _update_mod_warning(self, item):
        warnings = unresolved_modifier_warnings(
            item, tuple(getattr(self, "_special_chip_rows", {}).values()),
        )
        if warnings:
            preview = " / ".join(warnings[:3])
            suffix = f" ほか{len(warnings) - 3}件" if len(warnings) > 3 else ""
            self.mod_warning.setText(
                f"⚠ メタデータ未解決 {len(warnings)}件（検索時に公式API照合を試行）: {preview}{suffix}"
            )
            self.mod_warning.show()
        else:
            self.mod_warning.clear()
            self.mod_warning.hide()

    def search_current_item(
        self, *, initial_filters: tuple[TradeStatFilter, ...] | None = None,
    ):
        trace = self._pending_performance_trace or start_search_trace("manual_search")
        self._pending_performance_trace = None
        self._current_performance_trace = trace
        trace.mark("search_invoked")
        # 前回のUniqueで隠し候補を開いたまま次を検索すると、通常候補が
        # 空に見えて誤解を招く。チェック状態は検索へ残し、表示だけ戻す。
        self.hidden_mods_toggle.setChecked(False)
        current_text = self.input_edit.toPlainText()
        can_reuse_parsed_item = (
            getattr(self, "_parsed_item", None) is not None
            and self._parsed_item_source_text == current_text
            and self._parsed_item_poe_version == self.poe_version
        )
        if can_reuse_parsed_item:
            trace.mark("search_parse_reused")
        else:
            self.parse_current_text(preserve_virtual_augment_selection=True)
        item = getattr(self, "_parsed_item", None)
        if item is None:
            trace.mark("search_parse_failed")
            self._current_performance_trace = None
            return
        if _is_poe2_exchange_price_item(item, self.poe_version):
            trace.mark("poe2_exchange_trade_search_skipped")
            self._has_searched_current_item = True
            self._search_dirty = False
            self.price_button.setEnabled(True)
            self.trade_url_button.setEnabled(False)
            self.additional_results_button.hide()
            self.price_list.clear()
            self._set_price_status(
                "「カレンシー交換」の対象品のため、カレンシー交換の直近価格を"
                "優先して表示します。"
            )
            self._current_performance_trace = None
            return
        trace.mark("search_ui_prepared")
        self._has_searched_current_item = True
        self._search_dirty = False
        search_generation = self._invalidate_search_cycle()
        self._search_performance_traces[search_generation] = trace
        self.price_button.setEnabled(False)
        self.trade_url_button.setEnabled(False)
        self.additional_results_button.hide()
        self._last_price_result = None
        self.price_list.clear()
        trade_status = str(self.trade_status_combo.currentData())
        self._active_trade_status = trade_status
        trade_status_label = self.trade_status_combo.currentText()
        trade_currency = str(self.trade_currency_combo.currentData())
        trade_currency_label = self.trade_currency_combo.currentText()
        listed_within = str(self.listed_within_combo.currentData() or "any")
        listed_within_label = self.listed_within_combo.currentText()
        preset = str(self.trade_preset_combo.currentData() or PRESET_FINISHED)
        preset_label = self.trade_preset_combo.currentText()
        include_corrupted = (
            self.corrupted_combo.currentData()
            if not self.corrupted_combo.isHidden() else None
        )
        include_split = (
            bool(self.split_combo.currentData())
            if not self.split_combo.isHidden()
            else bool(getattr(self, "_hidden_include_split", True))
        )
        include_mirrored = (
            bool(self.mirrored_combo.currentData())
            if not self.mirrored_combo.isHidden()
            else bool(getattr(self, "_hidden_include_mirrored", True))
        )
        include_sanctified = (
            self.sanctified_combo.currentData()
            if not self.sanctified_combo.isHidden() else None
        )
        item_level_min, item_level_max = self._selected_item_level_range()
        gem_level_min, gem_level_max = self._selected_gem_level_range()
        quality_min = self._selected_quality()
        gem_sockets_min = self._selected_gem_sockets()
        links_min = self._selected_links()
        links_chip_visible = not self.links_tag.isHidden()
        influence_filters = self._selected_influence_filters()
        include_searing, include_tangled = self._selected_eldritch_influences()
        special_filters = self._selected_special_chip_filters()
        include_unidentified = (
            bool(self.unidentified_chip.currentData())
            if not self.unidentified_chip.isHidden() else None
        )
        if not self.unidentified_tier_chip.isHidden():
            selected_unidentified_tier = self.unidentified_tier_chip.value()
            if selected_unidentified_tier != item.unidentified_tier:
                item = replace(item, unidentified_tier=selected_unidentified_tier)
        include_veiled = bool(self.veiled_chip.currentData()) if not self.veiled_chip.isHidden() else None
        include_foil = bool(self.foil_chip.currentData()) if not self.foil_chip.isHidden() else None
        magic_exact = bool(
            self.magic_rarity_toggle.isVisible() and self.magic_rarity_toggle.currentData()
        )
        tablet_rarity = (
            str(self.tablet_rarity_combo.currentData())
            if self.tablet_rarity_combo.isVisible() else None
        )
        league = self._selected_trade_league()
        league_label = league or "現行SC（自動）"
        self._set_price_status(
            f"{league_label}で「{preset_label} / {trade_status_label} / "
            f"{trade_currency_label} / {listed_within_label}」を検索中…"
        )
        filters = self._selected_stat_filters()
        needs_initial_filters = initial_filters is not None or (
            self.mod_filter_tree.topLevelItemCount() == 0
        )
        selected_button = self.unique_name_group.checkedButton()
        selected_unique_name = (
            selected_button.property("uniqueName")
            if not self.unique_name_container.isHidden() and selected_button is not None
            else None
        )
        selected_discriminator = (
            self.unique_variant_combo.currentData() if self.unique_variant_combo.isVisible() else None
        )
        exact_base_type = self._searches_exact_base_type(item)
        chart_area_exact = self._searches_exact_chart_area(item)
        poe_version = self.poe_version
        use_authenticated_search = (
            poe_version == POE2 and authenticated_search_enabled(self._app_config)
        )
        search_cancel_event = threading.Event()
        self._active_search_cancel_event = search_cancel_event
        trade_base_type = self._trade_base_type
        unique_variant_selector_visible = self.unique_variant_combo.isVisible()
        poe2_search_item = self._poe2_search_item(item) if poe_version == POE2 else None
        if poe_version == POE2:
            trade_name = (
                str(selected_unique_name or "").strip() or None
                if "unidentified" in item.flags
                else str(poe2_search_item.name or self._trade_item_name or "").strip() or None
            )
        else:
            trade_name = str(selected_unique_name or self._trade_item_name or "").strip() or None

        # Resolve an empty tree on the GUI thread.  Besides allowing the worker
        # to start before the expensive result/mod widgets finish building,
        # this prevents the worker from reading mutable Qt controls.
        resolved_initial_filters = initial_filters
        if needs_initial_filters and resolved_initial_filters is None:
            resolved_initial_filters = self._resolved_trade_filters(item, preset)
        resolved_initial_filters = tuple(resolved_initial_filters or ())

        def run():
            try:
                trace.mark("filter_resolution_started")
                effective_filters = (
                    resolved_initial_filters if needs_initial_filters else filters
                )
                # ilvlは上部の共通チップだけを正本にする。Mod一覧が空の専用検索では
                # 初期フィルターのproperty.item_levelが復活し、チップOFFでも送信
                # されていたため、最終送信前に必ず除外する。
                effective_filters = tuple(
                    row for row in effective_filters
                    if row.stat_id != "property.item_level"
                )
                if (is_gem_category(item.category) or is_equipment_category(item.category)
                        or is_flask_category(item.category)
                        or item.category in {"tincture", "charm"}):
                    effective_filters = tuple(
                        row for row in effective_filters
                        if row.stat_id not in {
                            "property.gem_level", "property.quality", "property.gem_sockets",
                        }
                    )
                if links_chip_visible:
                    effective_filters = tuple(
                        row for row in effective_filters
                        if row.stat_id not in {"property.links", "property.sockets"}
                    )
                effective_filters = _replace_filters_with_special_chips(
                    effective_filters, influence_filters, special_filters,
                )
                trace.mark(
                    "filter_resolution_completed", filters=len(effective_filters),
                )
                if (
                    item.rarity.casefold() in {"unique", "ユニーク"}
                    and "unidentified" in item.flags and not trade_name
                ):
                    if poe_version == POE2:
                        from .poe2.trade import (
                            unique_candidate_details as poe2_unique_candidate_details,
                        )
                        candidates = poe2_unique_candidate_details(
                            poe2_search_item.base_type
                        )
                    else:
                        candidates = unique_candidate_details(
                            trade_base_type or item.base_type
                        )
                    if len(candidates) > 1:
                        self._trade_signals.unique_candidates_ready.emit(
                            candidates, search_generation,
                        )
                        return
                    if not candidates:
                        raise TradeApiError("未鑑定ユニークの候補を公式データから特定できませんでした。")
                    resolved_trade_name = candidates[0].name
                else:
                    resolved_trade_name = trade_name
                if (
                    poe_version != POE2
                    and resolved_trade_name
                    and item.rarity.casefold() in {"unique", "ユニーク"}
                ):
                    variants = unique_variants(resolved_trade_name, trade_base_type or item.base_type)
                    if len(variants) > 1 and not unique_variant_selector_visible:
                        self._trade_signals.unique_variants_ready.emit(
                            variants, search_generation,
                        )
                        return
                if poe_version == POE2:
                    if use_authenticated_search:
                        from .poe2.trade import (
                            search_prices_authenticated as search_poe2_prices,
                        )
                    else:
                        from .poe2.trade import search_prices as search_poe2_prices
                    target_poe2_item = (
                        replace(poe2_search_item, name=resolved_trade_name)
                        if (
                            resolved_trade_name
                            and item.rarity.casefold() in {"unique", "ユニーク"}
                            and "unidentified" in item.flags
                        )
                        else poe2_search_item
                    )
                    result = search_poe2_prices(
                        target_poe2_item, league,
                        status=trade_status,
                        stat_filters=effective_filters,
                        quality_min=quality_min,
                        item_level_min=item_level_min,
                        item_level_max=item_level_max,
                        gem_level_min=gem_level_min,
                        gem_level_max=gem_level_max,
                        gem_sockets_min=gem_sockets_min,
                        exact_base_type=exact_base_type,
                        magic_exact=magic_exact,
                        rarity_override=tablet_rarity,
                        trade_currency=trade_currency,
                        listed_within=listed_within,
                        include_corrupted=include_corrupted,
                        include_mirrored=include_mirrored,
                        include_sanctified=include_sanctified,
                        partial_result_callback=lambda partial: (
                            self._trade_signals.partial_completed.emit(
                                partial, search_generation,
                            )
                        ),
                        cancelled=search_cancel_event.is_set,
                    )
                else:
                    result = search_prices(
                        item, trade_base_type, league=league, stat_filters=effective_filters,
                        trade_status=trade_status, trade_name=resolved_trade_name,
                        preset=preset,
                        trade_currency=trade_currency,
                        include_corrupted=include_corrupted,
                        include_split=include_split,
                        include_mirrored=include_mirrored,
                        trade_discriminator=str(selected_discriminator) if selected_discriminator else None,
                        listed_within=listed_within,
                        magic_exact=magic_exact,
                        exact_base_type=exact_base_type,
                        item_level_min=item_level_min,
                        item_level_max=item_level_max,
                        gem_level_min=gem_level_min,
                        gem_level_max=gem_level_max,
                        quality_min=quality_min,
                        links_min=links_min,
                        include_unidentified=include_unidentified,
                        include_veiled=include_veiled,
                        include_foil=include_foil,
                        include_searing=include_searing,
                        include_tangled=include_tangled,
                        chart_area_exact=chart_area_exact,
                        performance_trace=trace,
                        partial_result_callback=lambda partial: (
                            self._trade_signals.partial_completed.emit(
                                partial, search_generation,
                            )
                        ),
                        cancelled=search_cancel_event.is_set,
                    )
            except TradeSearchCancelled:
                trace.mark("stale_search_cancelled")
                self._trade_signals.cancelled.emit(search_generation)
            except (TradeApiError, ValueError) as exc:
                trace.mark("search_failed", error_type=type(exc).__name__)
                self._trade_signals.failed.emit(str(exc), search_generation)
            else:
                trace.mark("search_result_signal_emitted")
                # Early auto-search already populates the same filters while
                # this worker runs, so completion must not rebuild the widgets.
                filters_for_ui = (
                    () if initial_filters is not None else resolved_initial_filters
                )
                self._trade_signals.completed.emit(
                    result, filters_for_ui, search_generation,
                )

        def launch_search():
            if search_generation != self._search_generation or search_cancel_event.is_set():
                return
            self.price_button.setEnabled(False)
            threading.Thread(target=run, daemon=True).start()

        if not (use_authenticated_search and self._wait_for_search_helper_update(launch_search)):
            launch_search()
        self._current_performance_trace = None

    def _invalidate_search_cycle(self) -> int:
        self._pending_helper_search = None
        self.helper_update_button.hide()
        self.helper_update_later_button.hide()
        cancel_event = self._active_search_cancel_event
        if cancel_event is not None:
            cancel_event.set()
            self._active_search_cancel_event = None
        self._search_generation += 1
        return self._search_generation

    def _configure_trade_presets(self, item):
        key = item.raw_text
        if key == self._preset_item_key:
            return
        self._preset_item_key = key
        presets = available_trade_presets(
            item, allow_low_level_magic=self.poe_version == POE2,
        )
        dedicated_exact = uses_dedicated_exact_preset(item)
        self.trade_preset_combo.blockSignals(True)
        rarity = (item.rarity or "").strip().casefold()
        self.trade_preset_combo.setItemData(0, PRESET_FINISHED)
        self.trade_preset_combo.setItemData(1, PRESET_BASE)
        self.trade_preset_combo.setItemText(1, "ベースアイテム")
        if dedicated_exact and rarity in {"normal", "ノーマル"}:
            primary_label = "ベースアイテム"
        elif dedicated_exact:
            primary_label = "専用検索"
        else:
            primary_label = "完成品"
        self.trade_preset_combo.setItemText(0, primary_label)
        self.trade_preset_combo.setSecondAvailable(PRESET_BASE in presets)
        defaults_to_magic_base = bool(
            self.poe_version == POE2
            and rarity in {"magic", "マジック"}
            and PRESET_BASE in presets
            and (is_equipment_category(item.category)
                 or item.category in {"cluster_jewel", "jewel", "abyss_jewel"})
        )
        self.trade_preset_combo.setCurrentIndex(1 if defaults_to_magic_base else 0)
        if dedicated_exact:
            self.trade_preset_combo.setToolTip(
                "このアイテム種別に必要な条件だけを使う専用検索です。"
            )
        else:
            self.trade_preset_combo.setToolTip(
                "未完成でクラフト価値がある装備は、完成品とベースアイテムを切り替えて検索できます。"
            )
        has_choice = len(presets) > 1
        self.trade_preset_combo.setEnabled(has_choice)
        self.trade_preset_combo.setVisible(has_choice)
        self.trade_preset_placeholder.setVisible(not has_choice)
        self.trade_preset_combo.blockSignals(False)
        self._configure_magic_rarity_toggle(item)
        self.mod_filter_tree.clear()

    def _configure_magic_rarity_toggle(self, item=None):
        item = item or getattr(self, "_parsed_item", None)
        rarity = (item.rarity if item is not None else "").casefold()
        magic_base_search = bool(
            item is not None
            and self.trade_preset_combo.currentData() == PRESET_BASE
            and rarity in {"magic", "マジック"}
            and (is_equipment_category(item.category)
                 or item.category in {"cluster_jewel", "jewel", "abyss_jewel"})
        )
        is_poe2_search_rarity = bool(
            self.poe_version == POE2
            and item is not None
            and (is_equipment_category(item.category)
                 or item.category in {"cluster_jewel", "jewel", "abyss_jewel"})
            and rarity in {"normal", "ノーマル", "magic", "マジック", "rare", "レア", "unique", "ユニーク"}
        )
        self.magic_rarity_toggle.setItemText(
            0, "非ユニーク" if self.poe_version == POE2 else "ユニーク以外",
        )
        self.magic_rarity_toggle.setVisible(magic_base_search)
        tablet_rarity_search = bool(
            self.poe_version == POE2
            and item is not None
            and item.category == "tablet"
            and rarity not in {"unique", "ユニーク"}
        )
        self.tablet_rarity_combo.setVisible(tablet_rarity_search)
        self.rarity_condition_chip.setVisible(
            is_poe2_search_rarity and not magic_base_search and not tablet_rarity_search,
        )
        if tablet_rarity_search:
            item_key = item.raw_text
            if item_key != self._tablet_rarity_item_key:
                self._tablet_rarity_item_key = item_key
                detected_rarity = {
                    "ノーマル": "normal",
                    "マジック": "magic",
                    "レア": "rare",
                }.get(rarity, rarity)
                rarity_label = {
                    "normal": "ノーマル限定",
                    "magic": "マジック限定",
                    "rare": "レア限定",
                }[detected_rarity]
                self.tablet_rarity_combo.setOptions((
                    (rarity_label, detected_rarity, False),
                    ("非ユニーク", "nonunique", False),
                ))
        else:
            self._tablet_rarity_item_key = None
        if magic_base_search:
            self.magic_rarity_toggle.setCurrentIndex(
                1 if self.poe_version == POE2
                or item.category in {"jewel", "abyss_jewel"} else 0
            )
        elif is_poe2_search_rarity:
            if rarity in {"unique", "ユニーク"}:
                label = "ユニーク"
            elif (rarity in {"normal", "ノーマル"}
                  and uses_dedicated_exact_preset(item)):
                label = "ノーマル"
            else:
                label = "非ユニーク"
            self.rarity_condition_chip.setText(label)

    def _configure_item_state_filters(self, item):
        """元アイテムが変わった時だけ推奨状態へ戻し、再検索時は選択を保持する。"""
        key = item.raw_text
        if key == self._state_item_key:
            return
        self._state_item_key = key
        self.corrupted_combo.setOptions((
            (
                "二重コラプト" if "twice_corrupted" in item.flags else "コラプトのみ",
                "only", True,
            ),
            ("非コラプトのみ", False, False),
            ("コラプト品含む", True, False),
        ))
        self.corrupted_combo.setCurrentIndex(0 if "corrupted" in item.flags else 1)
        is_split = "split" in item.flags
        self.split_combo.setCurrentIndex(0)
        self.split_combo.setVisible(is_split)
        supports_corruption_filter = item.category in {
            "weapon", "armour", "accessory", "cluster_jewel", "jewel", "abyss_jewel",
            "gem", "map", "flask", "tincture", "heist_equipment", "sanctum_relic",
            "charm", "idol",
        }
        if self.poe_version == POE2:
            from .poe2.parser import TRADE_CATEGORY_BY_CATEGORY
            trade_category = TRADE_CATEGORY_BY_CATEGORY.get(item.category, "")
            supports_corruption_filter = trade_category.startswith((
                "weapon.", "armour.", "accessory.", "map.", "gem", "flask.",
            )) or trade_category == "jewel"
        self.corrupted_combo.setVisible(supports_corruption_filter)
        self.corrupted_combo.setEnabled(supports_corruption_filter)
        rarity = item.rarity.casefold()
        craftable = (
            rarity not in {"unique", "ユニーク"}
            and not is_flask_category(item.category)
            and item.category not in {
                "gem", "currency", "divination_card", "captured_beast", "viscera",
            }
        )
        has_special_state = (
            "corrupted" in item.flags
            or "mirrored" in item.flags
            or "synthesised" in item.flags
            or any(flag.startswith("influence:") for flag in item.flags)
            or any(modifier.kind == "fractured" for modifier in item.modifiers)
        )
        self._split_item_is_craftable = craftable
        self._split_item_has_special_state = has_special_state
        self._refresh_hidden_split_default(item)
        is_mirrored = "mirrored" in item.flags
        self.mirrored_combo.setCurrentIndex(0)
        self.mirrored_combo.setVisible(is_mirrored)
        self._hidden_include_mirrored = not (craftable and "corrupted" not in item.flags)
        is_sanctified = self.poe_version == POE2 and "sanctified" in item.flags
        self.sanctified_combo.setCurrentIndex(0)
        self.sanctified_combo.setVisible(is_sanctified)

    def _refresh_hidden_split_default(self, item):
        """Awakened準拠で、非表示のSplit条件をリーグ・プリセット別に決める。"""
        if "split" in item.flags:
            return
        craftable = bool(getattr(self, "_split_item_is_craftable", False))
        has_special_state = bool(getattr(self, "_split_item_has_special_state", False))
        league = str(self._selected_trade_league() or "")
        preset = str(self.trade_preset_combo.currentData() or PRESET_FINISHED)
        exact = preset == PRESET_BASE or uses_dedicated_exact_preset(item)
        auto_exclude = (
            (league != "Standard" or exact)
            and craftable
            and not has_special_state
        )
        self._hidden_include_split = not auto_exclude

    def _configure_item_level(self, item, *, force: bool = False):
        """Awakenedのプリセット規則に合わせて共通ilvl条件を設定する。"""
        key = item.raw_text
        preset = str(self.trade_preset_combo.currentData() or PRESET_FINISHED)
        state_key = (key, preset)
        if not force and state_key == getattr(self, "_item_level_item_key", None):
            return
        self._item_level_item_key = state_key
        preset_filter = preset_item_level_filter(
            item, preset, self._trade_base_type,
        )
        # 完成品の通常装備とFlask/Tinctureは任意条件として表示するが初期OFF。
        # 母胎ギフトは価値への影響が大きいため初期ONにする。
        # Exact／クラフトベースはpreset_filterの値・初期状態を正本にする。
        is_wombgift = self.poe_version == POE2 and item.category == "wombgift"
        optional_finished = (
            preset == PRESET_FINISHED
            and (is_equipment_category(item.category) or is_wombgift
                 or is_flask_category(item.category) or item.category == "tincture")
            and item.rarity.casefold() not in {"unique", "ユニーク"}
        )
        heist_optional = (
            getattr(self, "_heist_optional_item_level_key", None) == item.raw_text
        )
        has_item_level = heist_optional or (
            item.item_level is not None and (
                preset_filter is not None or optional_finished
            )
        )
        self.item_level_tag.setVisible(has_item_level)
        self._set_item_level_filter_enabled(
            has_item_level and (
                is_wombgift
                or (preset_filter is not None and preset_filter.enabled)
            )
        )
        is_cluster = has_item_level and item.category == "cluster_jewel"
        self.item_level_range_separator.setVisible(is_cluster)
        self.item_level_max_edit.setVisible(is_cluster)
        self.item_level_tag.setFixedWidth(157 if is_cluster else 104)
        if heist_optional:
            self.item_level_edit.clear()
            self.item_level_max_edit.clear()
            self._set_item_level_filter_enabled(False)
        elif preset_filter is not None:
            self.item_level_edit.setText(f"{preset_filter.min_value:g}")
            self.item_level_max_edit.setText(
                f"{preset_filter.max_value:g}"
                if preset_filter.max_value is not None else ""
            )
        else:
            self.item_level_edit.setText(str(item.item_level) if has_item_level else "")
            self.item_level_max_edit.clear()

    def _selected_item_level(self) -> int | None:
        return self._selected_item_level_range()[0]

    def _toggle_item_level_filter(self):
        self._set_item_level_filter_enabled(not getattr(self, "_item_level_filter_enabled", False))

    def _enable_item_level_filter(self, _text: str = ""):
        self._set_item_level_filter_enabled(True)

    def _set_item_level_filter_enabled(self, enabled: bool):
        self._item_level_filter_enabled = bool(enabled)
        self.item_level_tag.setProperty("active", self._item_level_filter_enabled)
        self.item_level_toggle.setText("☑ ilvl：" if self._item_level_filter_enabled else "☐ ilvl：")
        for editor in (self.item_level_edit, self.item_level_max_edit):
            font = editor.font()
            font.setStrikeOut(not self._item_level_filter_enabled)
            editor.setFont(font)
        self.item_level_tag.style().unpolish(self.item_level_tag)
        self.item_level_tag.style().polish(self.item_level_tag)
        self.item_level_toggle.setToolTip(
            "クリックしてアイテムレベル条件を無効にします"
            if self._item_level_filter_enabled else
            "クリックしてアイテムレベル条件を有効にします"
        )

    def _selected_item_level_range(self) -> tuple[int | None, int | None]:
        if self.item_level_tag.isHidden() or not getattr(self, "_item_level_filter_enabled", False):
            return None, None
        minimum_text = self.item_level_edit.text().strip()
        maximum_text = self.item_level_max_edit.text().strip() if not self.item_level_max_edit.isHidden() else ""
        return (
            int(minimum_text) if minimum_text else None,
            int(maximum_text) if maximum_text else None,
        )

    def _configure_gem_level(self, item):
        key = item.raw_text
        if key == getattr(self, "_gem_level_item_key", None):
            return
        self._gem_level_item_key = key
        raw_level = (
            item.properties.get("ジェムレベル")
            or item.properties.get("Gem Level")
            or item.properties.get("レベル")
            or item.properties.get("Level")
        ) if is_gem_category(item.category) else None
        match = re.search(r"\d+", str(raw_level or ""))
        level = int(match.group()) if match else None
        self.gem_level_tag.setVisible(level is not None)
        self.gem_level_edit.setText(str(level) if level is not None else "")
        self.gem_level_max_edit.clear()
        enabled = level is not None and (
            self.poe_version != POE2 or level >= 19
        )
        self._set_gem_level_filter_enabled(enabled)

    def _toggle_gem_level_filter(self):
        self._set_gem_level_filter_enabled(not getattr(self, "_gem_level_filter_enabled", False))

    def _enable_gem_level_filter(self, _text: str = ""):
        self._set_gem_level_filter_enabled(True)

    def _set_gem_level_filter_enabled(self, enabled: bool):
        self._gem_level_filter_enabled = bool(enabled)
        self.gem_level_tag.setProperty("active", self._gem_level_filter_enabled)
        self.gem_level_toggle.setText(
            "☑ ジェムLv：" if self._gem_level_filter_enabled else "☐ ジェムLv："
        )
        for editor in (self.gem_level_edit, self.gem_level_max_edit):
            font = editor.font()
            font.setStrikeOut(not self._gem_level_filter_enabled)
            editor.setFont(font)
        self.gem_level_tag.style().unpolish(self.gem_level_tag)
        self.gem_level_tag.style().polish(self.gem_level_tag)
        action = "無効" if self._gem_level_filter_enabled else "有効"
        self.gem_level_toggle.setToolTip(
            f"クリックしてジェムレベル範囲条件を{action}にします"
        )

    def _selected_gem_level(self) -> int | None:
        return self._selected_gem_level_range()[0]

    def _selected_gem_level_range(self) -> tuple[int | None, int | None]:
        if self.gem_level_tag.isHidden() or not getattr(self, "_gem_level_filter_enabled", False):
            return None, None
        minimum_text = self.gem_level_edit.text().strip()
        maximum_text = self.gem_level_max_edit.text().strip()
        return (
            int(minimum_text) if minimum_text else None,
            int(maximum_text) if maximum_text else None,
        )

    def _configure_quality(self, item):
        preset = str(self.trade_preset_combo.currentData() or PRESET_FINISHED)
        key = (item.raw_text, preset)
        if key == getattr(self, "_gem_quality_item_key", None):
            return
        self._gem_quality_item_key = key
        raw_quality = item.properties.get("品質") or item.properties.get("Quality")
        match = re.search(r"\d+", str(raw_quality or ""))
        quality = int(match.group()) if match else None
        visible = False
        if self.poe_version == POE2:
            from .poe2.parser import TRADE_CATEGORY_BY_CATEGORY
            trade_category = TRADE_CATEGORY_BY_CATEGORY.get(item.category, "")
            poe2_equipment = trade_category.startswith(("weapon.", "armour.")) or item.category in {
                "ring", "amulet", "belt",
            }
        else:
            poe2_equipment = False
        if poe2_equipment:
            visible = quality is not None and quality > 0
        elif is_gem_category(item.category):
            visible = quality is not None and quality > 0
        elif self.poe_version == POE2 and item.category == "charm":
            visible = quality is not None and quality > 0
        elif is_equipment_category(item.category):
            visible = quality is not None and (
                quality > 20
                or (preset == PRESET_BASE and quality >= 20)
            )
        elif is_flask_category(item.category) or item.category == "tincture":
            visible = quality is not None and quality >= 20
        self.gem_quality_tag.setVisible(visible)
        self.gem_quality_edit.setText(str(quality) if quality is not None else "")
        enabled = False
        if visible and is_gem_category(item.category):
            if self.poe_version == POE2:
                enabled = quality >= 16
            else:
                info = gem_metadata(self._trade_base_type or item.base_type)
                maximum = int(info.get("max_level", 20))
                enabled = (
                    maximum == 1
                    or (maximum == 20 and not info.get("transfigured") and quality >= 16)
                    or ((maximum != 20 or info.get("transfigured")) and quality >= 20)
                )
        elif visible and self.poe_version == POE2 and item.category == "charm":
            enabled = quality >= 10
        elif visible:
            enabled = quality > 20
        self._set_gem_quality_filter_enabled(enabled)

    def _toggle_gem_quality_filter(self):
        self._set_gem_quality_filter_enabled(not getattr(self, "_gem_quality_filter_enabled", False))

    def _enable_gem_quality_filter(self, _text: str = ""):
        self._set_gem_quality_filter_enabled(True)

    def _set_gem_quality_filter_enabled(self, enabled: bool):
        self._gem_quality_filter_enabled = bool(enabled)
        self.gem_quality_tag.setProperty("active", self._gem_quality_filter_enabled)
        self.gem_quality_toggle.setText(
            "☑ 品質：" if self._gem_quality_filter_enabled else "☐ 品質："
        )
        font = self.gem_quality_edit.font()
        font.setStrikeOut(not self._gem_quality_filter_enabled)
        self.gem_quality_edit.setFont(font)
        self.gem_quality_tag.style().unpolish(self.gem_quality_tag)
        self.gem_quality_tag.style().polish(self.gem_quality_tag)
        self.gem_quality_toggle.setToolTip(
            "クリックして品質条件を無効にします"
            if self._gem_quality_filter_enabled else
            "クリックして品質条件を有効にします"
        )

    def _selected_quality(self) -> int | None:
        if self.gem_quality_tag.isHidden() or not getattr(self, "_gem_quality_filter_enabled", False):
            return None
        text = self.gem_quality_edit.text().strip()
        return int(text) if text else None

    def _configure_gem_sockets(self, item):
        from .poe2.trade import gem_socket_count

        key = item.raw_text
        if key == getattr(self, "_gem_socket_item_key", None):
            return
        self._gem_socket_item_key = key
        sockets = gem_socket_count(item) or 0
        visible = self.poe_version == POE2 and is_gem_category(item.category) and sockets > 0
        self.gem_socket_tag.setVisible(visible)
        self.gem_socket_edit.setText(str(sockets) if visible else "")
        self._set_gem_socket_filter_enabled(visible and sockets >= 3)

    def _toggle_gem_socket_filter(self):
        self._set_gem_socket_filter_enabled(
            not getattr(self, "_gem_socket_filter_enabled", False)
        )

    def _enable_gem_socket_filter(self, _text: str = ""):
        self._set_gem_socket_filter_enabled(True)

    def _set_gem_socket_filter_enabled(self, enabled: bool):
        self._gem_socket_filter_enabled = bool(enabled)
        self.gem_socket_tag.setProperty("active", self._gem_socket_filter_enabled)
        self.gem_socket_toggle.setText(
            "☑ Gem Socket：" if self._gem_socket_filter_enabled else "☐ Gem Socket："
        )
        font = self.gem_socket_edit.font()
        font.setStrikeOut(not self._gem_socket_filter_enabled)
        self.gem_socket_edit.setFont(font)
        self.gem_socket_tag.style().unpolish(self.gem_socket_tag)
        self.gem_socket_tag.style().polish(self.gem_socket_tag)

    def _selected_gem_sockets(self) -> int | None:
        if self.gem_socket_tag.isHidden() or not getattr(
            self, "_gem_socket_filter_enabled", False
        ):
            return None
        text = self.gem_socket_edit.text().strip()
        return int(text) if text else None

    def _configure_links(self, item):
        key = item.raw_text
        if key == getattr(self, "_links_item_key", None):
            return
        self._links_item_key = key
        socket_text = item.properties.get("ソケット") or item.properties.get("Sockets") or ""
        groups = re.findall(r"[RGBW](?:-[RGBW])*", socket_text.upper())
        linked = max((len(group.split("-")) for group in groups), default=0)
        visible = linked >= 1 and item.category in {"weapon", "armour"}
        self.links_tag.setVisible(visible)
        self.links_edit.setText(str(linked) if visible else "")
        self._set_links_filter_enabled(visible and linked in {5, 6})

    def _toggle_links_filter(self):
        self._set_links_filter_enabled(not getattr(self, "_links_filter_enabled", False))

    def _enable_links_filter(self, _text: str = ""):
        self._set_links_filter_enabled(True)

    def _set_links_filter_enabled(self, enabled: bool):
        self._links_filter_enabled = bool(enabled)
        self.links_tag.setProperty("active", self._links_filter_enabled)
        self.links_toggle.setText("☑ リンク：" if enabled else "☐ リンク：")
        font = self.links_edit.font()
        font.setStrikeOut(not enabled)
        self.links_edit.setFont(font)
        self.links_tag.style().unpolish(self.links_tag)
        self.links_tag.style().polish(self.links_tag)
        self.links_toggle.setToolTip(
            "クリックしてリンク条件を無効にします" if enabled
            else "クリックしてリンク条件を有効にします"
        )

    def _selected_links(self) -> int | None:
        if self.links_tag.isHidden() or not getattr(self, "_links_filter_enabled", False):
            return None
        text = self.links_edit.text().strip()
        return int(text) if text else None

    def _configure_influence_chips(self, item):
        preset = str(self.trade_preset_combo.currentData() or PRESET_FINISHED)
        key = (item.raw_text, preset)
        if key == getattr(self, "_influence_item_key", None):
            return
        self._influence_item_key = key
        influences = [
            influence for influence, (_label, _stat_id, item_flag) in _INFLUENCE_CHIPS.items()
            if item_flag in item.flags
        ]
        visible = set(influences) if 1 <= len(influences) <= 2 else set()
        exact = preset == PRESET_BASE or uses_dedicated_exact_preset(item)
        for influence, button in self.influence_chips.items():
            button.setVisible(influence in visible)
            eldritch = influence in {"eater", "exarch"}
            self._set_influence_filter_enabled(
                influence, influence in visible and (exact or eldritch),
            )

    def _toggle_influence_filter(self, influence: str):
        self._set_influence_filter_enabled(
            influence, not self._influence_chip_enabled.get(influence, False),
        )

    def _set_influence_filter_enabled(self, influence: str, enabled: bool):
        self._influence_chip_enabled[influence] = bool(enabled)
        button = self.influence_chips[influence]
        label = _INFLUENCE_CHIPS[influence][0]
        button.setText(label)
        button.setIcon(_influence_chip_icon(label, bool(enabled)))
        button.setProperty("active", bool(enabled))
        button.style().unpolish(button)
        button.style().polish(button)

    def _selected_influence_filters(self) -> tuple[TradeStatFilter, ...]:
        rows = []
        for influence, enabled in self._influence_chip_enabled.items():
            if not enabled or self.influence_chips[influence].isHidden():
                continue
            label, stat_id, _item_flag = _INFLUENCE_CHIPS[influence]
            if stat_id is None:
                continue
            rows.append(TradeStatFilter(stat_id, f"{label}影響", None, "influence", True))
        return tuple(rows)

    def _selected_eldritch_influences(self) -> tuple[bool | None, bool | None]:
        """表示中のEldritchチップをTrade APIのmisc条件へ変換する。"""
        selected = []
        for influence in ("exarch", "eater"):
            button = self.influence_chips[influence]
            selected.append(
                None if button.isHidden()
                else bool(self._influence_chip_enabled.get(influence, False))
            )
        return tuple(selected)

    def _configure_special_filter_chips(self, item, resolved_rows=None):
        preset = str(self.trade_preset_combo.currentData() or PRESET_FINISHED)
        key = (item.raw_text, preset)
        if key == getattr(self, "_special_chip_item_key", None):
            return
        self._special_chip_item_key = key
        rows = (
            tuple(resolved_rows) if resolved_rows is not None
            else self._resolved_trade_filters(item, preset)
        )
        by_id = {row.stat_id: row for row in rows}
        self._special_chip_rows = by_id

        self.unidentified_chip.setVisible("unidentified" in item.flags)
        self.unidentified_chip.setCurrentIndex(
            0 if (
                item.rarity.casefold() in {"unique", "ユニーク"}
                or item.unidentified_tier is not None
            ) else 1
        )
        self.unidentified_tier_chip.setVisible(item.unidentified_tier is not None)
        if item.unidentified_tier is not None:
            self.unidentified_tier_chip.setValue(item.unidentified_tier)
        viscera_slot = str(item.properties.get("臓器部位") or "").strip()
        viscera_grade = str(item.properties.get("臓器等級") or "").strip()
        self.viscera_slot_chip.setVisible(
            item.category == "viscera" and bool(viscera_slot)
        )
        self.viscera_slot_chip.setText(
            f"臓器：{viscera_slot}" if viscera_slot else ""
        )
        self.viscera_grade_chip.setVisible(
            item.category == "viscera" and bool(viscera_grade)
        )
        self.viscera_grade_chip.setText(
            f"等級：{viscera_grade}" if viscera_grade else ""
        )
        self.veiled_chip.setVisible("veiled" in item.flags)
        self.veiled_chip.setCurrentIndex(0)
        self.foil_chip.setVisible("foil" in item.flags)
        self.foil_chip.setCurrentIndex(0)

        show_poe1_gem_variant = self.poe_version != POE2 and is_gem_category(item.category)
        self.gem_variant_chip.setVisible(show_poe1_gem_variant)
        if show_poe1_gem_variant:
            info = gem_metadata(self._trade_base_type or item.base_type)
            identity = f"{item.name} {item.base_type}".casefold()
            if info.get("transfigured"):
                variant = "変容ジェム"
            elif info.get("vaal") or "vaal " in identity or "ヴァール" in identity:
                variant = "ヴァールジェム"
            elif "awakened " in identity or "覚醒" in identity:
                variant = "覚醒ジェム"
            else:
                variant = "通常ジェム"
            self.gem_variant_chip.setText(f"Variant：{variant}")

        self._configure_logbook_areas(item)

        map_area = str(
            item.properties.get("マップエリア")
            or item.properties.get("Map Area")
            or ""
        ).strip()
        self.map_area_chip.setVisible(item.category == "map" and bool(map_area))
        self.map_area_chip.setText(f"マップ：{map_area}" if map_area else "")

        map_identity = " ".join(filter(None, (
            item.name, item.base_type, self._trade_base_type,
        ))).casefold()
        is_nightmare_map = (
            item.category == "map"
            and ("nightmare map" in map_identity or "ナイトメアマップ" in map_identity)
        )
        self.nightmare_map_chip.setVisible(is_nightmare_map)

        numeric = (
            (self.map_tier_chip, "property.map_tier", True),
            (self.base_percentile_chip, "property.base_percentile", False),
            (self.area_level_chip, "property.area_level", False),
            (self.heist_wings_chip, "property.heist_wings", False),
        )
        for chip, stat_id, exact in numeric:
            row = by_id.get(stat_id)
            chip.setVisible(row is not None and not (
                chip is self.map_tier_chip and is_nightmare_map
            ))
            if row is not None:
                # Map Tierは完全一致だが、同じ値を2欄へ重複表示しない。
                # 選択条件へ戻す段階でmin=maxに復元する。
                maximum = None if exact else row.max_value
                chip.setValues(row.min_value, maximum)
                chip.setActive(row.enabled)

        job = next((row for row in rows if row.stat_id.startswith("property.heist_")
                    and row.stat_id not in {
                        "property.heist_wings", "property.heist_objective_value",
                    }), None)
        self._heist_job_row = job
        self.heist_job_chip.setVisible(job is not None)
        if job is not None:
            job_name = _HEIST_JOB_LABELS.get(job.stat_id)
            self.heist_job_chip.setLabel(
                f"Job Lv（{job_name}）" if job_name else "Job Lv"
            )
            self.heist_job_chip.setValues(job.min_value, job.max_value)
            self.heist_job_chip.setActive(job.enabled)
        target = by_id.get("property.heist_objective_value")
        self.heist_target_chip.setVisible(target is not None)
        self.heist_target_chip.setText(target.text if target else "")

        passive = next((row for row in rows if row.ref == "Adds # Passive Skills"), None)
        self._cluster_passive_row = passive
        self.cluster_passives_chip.setVisible(passive is not None)
        if passive is not None:
            self.cluster_passives_chip.setValues(passive.min_value, passive.max_value)
            self.cluster_passives_chip.setActive(passive.enabled)
        enchants = tuple(
            row for row in rows
            if row.kind == "enchant" and row.ref != "Adds # Passive Skills"
        )
        self._cluster_enchant_rows = enchants if item.category == "cluster_jewel" else ()
        self.cluster_enchant_chip.setVisible(bool(self._cluster_enchant_rows))
        self.cluster_enchant_chip.setText(
            "Enchant効果：" + " / ".join(row.text for row in self._cluster_enchant_rows)
            if self._cluster_enchant_rows else ""
        )
        socket_mod = next((mod for mod in item.modifiers
                           if mod.ref == "# Added Passive Skills are Jewel Sockets"), None)
        self.cluster_socket_chip.setVisible(socket_mod is not None)
        if socket_mod is not None:
            count = int(socket_mod.values[0]) if socket_mod.values else 0
            self.cluster_socket_chip.setText(f"ジュエルソケット：{count}")

        blight = by_id.get("property.map_uberblighted") or by_id.get("property.map_blighted")
        self.blighted_chip.setVisible(blight is not None)
        self.blighted_chip.setText(blight.text if blight else "")
        reward = by_id.get("property.map_completion_reward")
        if _is_valdo_map(item):
            reward = None
        self.completion_reward_chip.setVisible(reward is not None)
        self.completion_reward_chip.setText(reward.text if reward else "")

    def _selected_special_chip_filters(self) -> tuple[TradeStatFilter, ...]:
        rows = getattr(self, "_special_chip_rows", {})
        selected = []
        for chip, stat_id in (
            (self.map_tier_chip, "property.map_tier"),
            (self.base_percentile_chip, "property.base_percentile"),
            (self.area_level_chip, "property.area_level"),
            (self.heist_wings_chip, "property.heist_wings"),
        ):
            row = rows.get(stat_id)
            if row is None or chip.isHidden() or not chip.isActive():
                continue
            minimum, maximum = chip.values()
            if stat_id == "property.map_tier":
                maximum = minimum
            selected.append(replace(row, min_value=minimum, max_value=maximum, enabled=True))
        for stat_id in ("property.map_blighted", "property.map_uberblighted"):
            row = rows.get(stat_id)
            if row is not None:
                selected.append(replace(row, enabled=True))
        reward = rows.get("property.map_completion_reward")
        if reward is not None and not self.completion_reward_chip.isHidden():
            selected.append(replace(reward, enabled=True))
        job = getattr(self, "_heist_job_row", None)
        if job is not None and not self.heist_job_chip.isHidden() and self.heist_job_chip.isActive():
            minimum, maximum = self.heist_job_chip.values()
            selected.append(replace(job, min_value=minimum, max_value=maximum, enabled=True))
        target = rows.get("property.heist_objective_value")
        if target is not None and not self.heist_target_chip.isHidden():
            selected.append(replace(target, enabled=True))
        passive = getattr(self, "_cluster_passive_row", None)
        if passive is not None and not self.cluster_passives_chip.isHidden() \
                and self.cluster_passives_chip.isActive():
            minimum, maximum = self.cluster_passives_chip.values()
            selected.append(replace(passive, min_value=minimum, max_value=maximum, enabled=True))
        selected.extend(replace(row, enabled=True) for row in getattr(
            self, "_cluster_enchant_rows", (),
        ))
        return tuple(selected)

    def _configure_logbook_areas(self, item):
        if item.category != "expedition_logbook":
            self._logbook_area_groups = ()
            self.logbook_area_selector.setLabels(())
            self.logbook_area_container.hide()
            return
        groups = []
        for group in sorted({mod.group for mod in item.modifiers if mod.group is not None}):
            mods = tuple(mod for mod in item.modifiers if mod.group == group)
            if not mods:
                continue
            faction = next((mod.text for mod in mods if mod.stat_id and
                            mod.stat_id.startswith("pseudo.pseudo_logbook_faction_")), None)
            groups.append((group, faction or f"エリア{len(groups) + 1}"))
        self._logbook_area_groups = tuple(groups[:5])
        self.logbook_area_selector.setLabels(
            tuple(f"エリア{index + 1}：{label}" for index, (_group, label)
                  in enumerate(self._logbook_area_groups))
        )
        self.logbook_area_container.setVisible(bool(self._logbook_area_groups))

    def _logbook_area_changed(self, index):
        groups = getattr(self, "_logbook_area_groups", ())
        if not groups or index >= len(groups):
            return
        selected_group = groups[index][0]
        for row_index in range(self.mod_filter_tree.topLevelItemCount()):
            row = self.mod_filter_tree.topLevelItem(row_index)
            original = row.data(0, Qt.UserRole + 4)
            reason = original.selection_reason if isinstance(original, TradeStatFilter) else ""
            if reason.startswith("logbook-area:"):
                checkbox_container = self.mod_filter_tree.itemWidget(
                    row, _MOD_COLUMN_CHECK
                )
                checkbox = (
                    checkbox_container.findChild(QCheckBox, "modFilterCheckbox")
                    if checkbox_container is not None else None
                )
                enabled = reason == f"logbook-area:{selected_group}"
                if checkbox is not None:
                    checkbox.setChecked(enabled)
                row.setData(_MOD_COLUMN_CHECK, Qt.UserRole + 5, enabled)

    def _trade_preset_changed(self):
        if not hasattr(self, "mod_filter_tree"):
            return
        self.mod_filter_tree.clear()
        self.price_list.clear()
        preset = str(self.trade_preset_combo.currentData() or PRESET_FINISHED)
        item = getattr(self, "_parsed_item", None)
        if item is not None and not self.corrupted_combo.isHidden():
            if preset == PRESET_BASE:
                # ベース検索はコピー元のコラプト状態を引き継がず、
                # 加工可能な非コラプト品に固定する。
                self.corrupted_combo.setCurrentIndex(1)
                self.corrupted_combo.setEnabled(False)
            else:
                self.corrupted_combo.setEnabled(True)
                self.corrupted_combo.setCurrentIndex(
                    0 if "corrupted" in item.flags else 1
                )
        self._configure_magic_rarity_toggle(item)
        if item is not None:
            self._refresh_hidden_split_default(item)
            self._configure_item_level(item, force=True)
            self._configure_quality(item)
            self._configure_gem_sockets(item)
            self._configure_influence_chips(item)
            self._configure_special_filter_chips(item)
            self._populate_stat_filters(self._resolved_trade_filters(item, preset))
            self._update_mod_warning(item)
        if preset == PRESET_BASE:
            self._set_price_status(
                "ベースアイテムとして、ベースタイプとアイテムレベルを中心に検索します。"
            )
        elif item is not None and uses_dedicated_exact_preset(item):
            self._set_price_status(
                "アイテム種別に合わせた専用条件で検索します。"
            )
        else:
            self._set_price_status("完成品として、実際の性能を中心に検索します。")

    def _reset_unique_candidates(self):
        self._cancel_unique_icon_requests()
        while self.unique_name_layout.count():
            item = self.unique_name_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                self.unique_name_group.removeButton(widget)
                widget.deleteLater()
        self.unique_name_container.hide()
        self.unique_name_scroll.hide()
        self.unique_name_label.hide()
        self.unique_variant_combo.clear()
        self.unique_variant_combo.hide()
        self.unique_variant_label.hide()

    def _update_disenchant_dust(self, item, unique_name=None, base_type=None):
        value = None
        if self.poe_version != POE2 and item is not None:
            resolved_base = str(
                base_type or self._trade_base_type or item.base_type or ""
            ).strip()
            resolved_name = str(unique_name or self._trade_item_name or "").strip()
            if not unique_name and not resolved_name:
                try:
                    resolved_base, resolved_name = english_trade_identity(
                        item, resolved_base, item.name,
                    )
                except TradeApiError:
                    resolved_name = str(item.name or "").strip()
            value = disenchant_dust(
                item,
                unique_name=resolved_name or None,
                base_type=resolved_base or None,
            )
        if value is None:
            self.disenchant_dust_value.setText("—")
            self.disenchant_dust_panel.setToolTip("")
            self.disenchant_dust_panel.hide()
            return
        tooltip = f"解呪ダスト（推定）：{value:,}"
        self.disenchant_dust_value.setText(_compact_dust_amount(value))
        self.disenchant_dust_panel.setToolTip(tooltip)
        self.disenchant_dust_label.setToolTip(tooltip)
        self.disenchant_dust_value.setToolTip(tooltip)
        self.disenchant_dust_panel.show()

    def _show_unique_candidates(self, candidates, search_generation: int | None = None):
        if (
            search_generation is not None
            and search_generation != self._search_generation
        ):
            return
        self._active_search_cancel_event = None
        self.price_button.setEnabled(True)
        self._reset_unique_candidates()
        for candidate in candidates:
            name = str(getattr(candidate, "name", candidate))
            display_name = str(getattr(candidate, "display_name", None) or name)
            icon_url = getattr(candidate, "icon_url", None)
            button = QPushButton(display_name)
            button.setObjectName("uniqueCandidateButton")
            button.setCheckable(True)
            button.setProperty("uniqueName", name)
            button.setProperty("iconUrl", icon_url)
            button.setIconSize(QSize(48, 48))
            button.setMinimumSize(150, 64)
            button.setToolTip(
                display_name if display_name == name
                else f"{display_name}\n{name}"
            )
            button.clicked.connect(
                lambda checked, selected=name: checked and self._update_disenchant_dust(
                    getattr(self, "_parsed_item", None),
                    unique_name=selected,
                    base_type=self._trade_base_type or (
                        self._parsed_item.base_type if getattr(self, "_parsed_item", None) else ""
                    ),
                )
            )
            button.setStyleSheet(
                "QPushButton#uniqueCandidateButton {"
                " text-align: left; padding: 6px; border: 1px solid #555; border-radius: 4px;"
                "}"
                "QPushButton#uniqueCandidateButton:hover { border-color: #65FFCA; }"
                "QPushButton#uniqueCandidateButton:checked {"
                " border: 2px solid #65FFCA; background: #183B34;"
                "}"
            )
            self.unique_name_group.addButton(button)
            self.unique_name_layout.addWidget(button)
            if icon_url:
                cached = self._unique_icon_cache.get(icon_url)
                if cached is not None:
                    button.setIcon(cached)
                else:
                    self._unique_icon_queue.append((button, icon_url))
        self._start_unique_icon_requests()
        first_button = next(iter(self.unique_name_group.buttons()), None)
        if first_button is not None:
            first_button.setChecked(True)
            self._update_disenchant_dust(
                getattr(self, "_parsed_item", None),
                unique_name=str(first_button.property("uniqueName") or ""),
                base_type=self._trade_base_type or (
                    self._parsed_item.base_type if getattr(self, "_parsed_item", None) else ""
                ),
            )
        self.unique_name_label.show()
        self.unique_name_container.show()
        self.unique_name_scroll.show()
        self._set_price_status(
            f"同じベースの未鑑定ユニークが{len(candidates)}種類あります。候補を選んで「価格を検索」を押してください。"
        )

    def _start_unique_icon_requests(self):
        while (
            self._unique_icon_queue
            and len(self._unique_icon_requests) < _MAX_UNIQUE_ICON_REQUESTS
        ):
            button, icon_url = self._unique_icon_queue.popleft()
            if (
                button not in self.unique_name_group.buttons()
                or button.property("iconUrl") != icon_url
            ):
                continue
            cached = self._unique_icon_cache.get(icon_url)
            if cached is not None:
                button.setIcon(cached)
                continue
            reply = self._unique_icon_manager.get(QNetworkRequest(QUrl(icon_url)))
            self._unique_icon_requests[reply] = (button, icon_url)

    def _cancel_unique_icon_requests(self):
        self._unique_icon_queue.clear()
        replies = tuple(self._unique_icon_requests)
        self._unique_icon_requests.clear()
        for reply in replies:
            reply.abort()
            reply.deleteLater()

    def _unique_icon_downloaded(self, reply: QNetworkReply):
        request = self._unique_icon_requests.pop(reply, None)
        try:
            if request is None or reply.error() != QNetworkReply.NoError:
                return
            button, icon_url = request
            pixmap = QPixmap()
            if not pixmap.loadFromData(reply.readAll()):
                return
            icon = QIcon(pixmap)
            self._unique_icon_cache[icon_url] = icon
            if (button in self.unique_name_group.buttons()
                    and button.property("iconUrl") == icon_url):
                button.setIcon(icon)
        finally:
            reply.deleteLater()
            self._start_unique_icon_requests()

    def _show_unique_variants(self, variants, search_generation: int | None = None):
        if (
            search_generation is not None
            and search_generation != self._search_generation
        ):
            return
        self._active_search_cancel_event = None
        self.price_button.setEnabled(True)
        self.unique_variant_combo.clear()
        for label, discriminator in variants:
            self.unique_variant_combo.addItem(str(label), discriminator)
        self.unique_variant_label.show()
        self.unique_variant_combo.show()
        self._set_price_status(
            f"同名ユニークに{len(variants)}種類のVariantがあります。候補を選んで再検索してください。"
        )

    def _selected_stat_filters(self) -> tuple[TradeStatFilter, ...]:
        filters = []
        for index in range(self.mod_filter_tree.topLevelItemCount()):
            row = self.mod_filter_tree.topLevelItem(index)
            checkbox_container = self.mod_filter_tree.itemWidget(
                row, _MOD_COLUMN_CHECK
            )
            checkbox = (
                checkbox_container.findChild(QCheckBox, "modFilterCheckbox")
                if checkbox_container is not None else None
            )
            enabled = (
                checkbox.isChecked() if checkbox is not None
                else bool(row.data(_MOD_COLUMN_CHECK, Qt.UserRole + 5))
            )
            editor = self._mod_value_editor(
                self.mod_filter_tree.itemWidget(row, _MOD_COLUMN_MIN)
            )
            max_editor = self._mod_value_editor(
                self.mod_filter_tree.itemWidget(row, _MOD_COLUMN_MAX)
            )
            value_text = (
                editor.text().strip() if isinstance(editor, QLineEdit)
                else row.text(_MOD_COLUMN_MIN).strip()
            )
            max_text = (
                max_editor.text().strip() if isinstance(max_editor, QLineEdit)
                else row.text(_MOD_COLUMN_MAX).strip()
            )
            try:
                value = float(value_text) if value_text else None
            except ValueError:
                value = None
            try:
                maximum = float(max_text) if max_text else None
            except ValueError:
                maximum = None
            original = row.data(0, Qt.UserRole + 4)
            if isinstance(original, TradeStatFilter):
                filters.append(replace(
                    original, min_value=value, max_value=maximum,
                    enabled=enabled,
                ))
            else:
                filters.append(TradeStatFilter(
                    row.data(0, Qt.UserRole), row.text(_MOD_COLUMN_TEXT), value,
                    row.text(_MOD_COLUMN_KIND),
                    enabled,
                    maximum, row.data(0, Qt.UserRole + 1), row.data(0, Qt.UserRole + 2) or 0.0,
                    bool(row.data(0, Qt.UserRole + 3)),
                ))
        return tuple(filters)

    def _populate_stat_filters(self, filters: tuple[TradeStatFilter, ...]):
        self.mod_filter_tree.clear()
        has_mercenary_supports = any(
            stat_filter.stat_id.startswith("mercenary.support")
            for stat_filter in filters
        )
        self.mercenary_supports_toggle.setChecked(False)
        self.mercenary_supports_toggle.setVisible(has_mercenary_supports)
        self.mercenary_supports_actions_widget.setVisible(has_mercenary_supports)
        for stat_filter in filters:
            if stat_filter.stat_id in {"property.item_level", "property.gem_level"}:
                continue
            if (stat_filter.stat_id == "property.quality"
                    and getattr(self, "_parsed_item", None) is not None
                    and (is_gem_category(self._parsed_item.category)
                         or is_equipment_category(self._parsed_item.category)
                         or is_flask_category(self._parsed_item.category)
                         or self._parsed_item.category in {"tincture", "charm"})):
                continue
            if stat_filter.stat_id == "property.gem_sockets" and not self.gem_socket_tag.isHidden():
                continue
            if stat_filter.stat_id == "property.links" and not self.links_tag.isHidden():
                continue
            if stat_filter.stat_id == "property.sockets":
                continue
            if stat_filter.kind == "influence":
                continue
            if stat_filter.stat_id in {
                "property.map_tier", "property.area_level", "property.heist_wings",
                "property.base_percentile",
                "property.map_blighted", "property.map_uberblighted",
                "property.map_completion_reward",
            }:
                continue
            if stat_filter.stat_id == "property.heist_objective_value" or (
                stat_filter.stat_id.startswith("property.heist_")
                and stat_filter.stat_id != "property.heist_wings"
            ):
                continue
            if stat_filter.ref == "Adds # Passive Skills" or (
                getattr(self, "_parsed_item", None) is not None
                and self._parsed_item.category == "cluster_jewel"
                and stat_filter.kind == "enchant"
            ):
                continue
            value = "" if stat_filter.min_value is None else f"{stat_filter.min_value:g}"
            maximum = "" if stat_filter.max_value is None else f"{stat_filter.max_value:g}"
            # The tooltip exists only to reveal text truncated by the compact
            # condition column. Internal matching and selection diagnostics do
            # not help normal price-search operation and make it harder to scan.
            mod_tooltip = stat_filter.text
            tier_tags = stat_filter.tier_tags
            tier_text = " / ".join(f"T{tier}" for tier in tier_tags)
            if not tier_text and stat_filter.tier is not None:
                tier_text = f"T{stat_filter.tier}"
            badge_tiers = tier_tags or (
                (stat_filter.tier,)
                if self.poe_version == POE2 and stat_filter.tier in {1, 2}
                else ()
            )
            row = QTreeWidgetItem([
                "", _filter_kind_label(stat_filter),
                "" if badge_tiers else tier_text,
                stat_filter.text, "", "",
            ])
            row.setData(0, Qt.UserRole, stat_filter.stat_id)
            row.setData(0, Qt.UserRole + 1, stat_filter.ref)
            row.setData(0, Qt.UserRole + 2, stat_filter.confidence)
            row.setData(0, Qt.UserRole + 3, stat_filter.inverted)
            row.setData(0, Qt.UserRole + 4, stat_filter)
            row.setData(0, Qt.UserRole + 5, stat_filter.enabled)
            row.setToolTip(_MOD_COLUMN_TEXT, mod_tooltip)
            row.setToolTip(_MOD_COLUMN_KIND, row.text(_MOD_COLUMN_KIND))
            row.setSizeHint(
                _MOD_COLUMN_TEXT,
                QSize(0, self._scaled_display_value(_MOD_ROW_HEIGHT)),
            )
            self._apply_mod_kind_font_size(row)
            self.mod_filter_tree.addTopLevelItem(row)
            if stat_filter.source_texts:
                source_item = QTreeWidgetItem(row)
                source_item.setFirstColumnSpanned(True)
                source_widget = QWidget()
                source_widget.setObjectName("modSourceDetails")
                source_layout = QVBoxLayout(source_widget)
                source_layout.setContentsMargins(12, 6, 12, 8)
                source_layout.setSpacing(2)
                source_widget.setStyleSheet(
                    "QWidget#modSourceDetails {"
                    " color: #B8C2BE;"
                    " background: rgba(31, 23, 34, 220);"
                    " border-left: 2px solid rgba(101, 255, 202, 90);"
                    "}"
                )
                for source_index, source_text in enumerate(stat_filter.source_texts):
                    heading = QLabel(
                        stat_filter.source_headings[source_index]
                        if source_index < len(stat_filter.source_headings)
                        else "元Mod"
                    )
                    heading.setStyleSheet(
                        "color: #7F8A86; font-style: italic;"
                    )
                    source_layout.addWidget(heading)
                    source_label = QLabel(source_text)
                    source_label.setWordWrap(True)
                    source_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
                    source_layout.addWidget(source_label)
                source_widget.setSizePolicy(
                    QSizePolicy.Expanding, QSizePolicy.Preferred
                )
                source_item.setSizeHint(
                    0, QSize(0, 12 + 42 * len(stat_filter.source_texts))
                )
                self.mod_filter_tree.setItemWidget(source_item, 0, source_widget)
                row.setExpanded(self.mod_sources_toggle.isChecked())
            row.setHidden(
                bool(stat_filter.hidden_reason) != self.hidden_mods_toggle.isChecked()
                or self._mercenary_support_row_is_hidden(row)
            )
            checkbox = QCheckBox()
            checkbox.setObjectName("modFilterCheckbox")
            checkbox.setToolTip("この条件を価格検索に使用する")
            Styles.apply_checkbox_style(checkbox, checked_color="#257A64")
            checkbox.setChecked(stat_filter.enabled)
            checkbox.stateChanged.connect(self._mark_search_dirty)
            checkbox.stateChanged.connect(self._update_all_mod_conditions_button)
            checkbox.stateChanged.connect(
                lambda _state, row=row: self._toggle_hidden_mods(
                    self.hidden_mods_toggle.isChecked()
                )
            )
            checkbox_container = QWidget()
            checkbox_layout = QHBoxLayout(checkbox_container)
            checkbox_layout.setContentsMargins(5, 0, 5, 0)
            checkbox_layout.addWidget(checkbox)
            self.mod_filter_tree.setItemWidget(
                row, _MOD_COLUMN_CHECK, checkbox_container
            )
            if badge_tiers:
                tier_widget = QWidget()
                tier_layout = QHBoxLayout(tier_widget)
                tier_layout.setContentsMargins(1, 0, 1, 0)
                tier_layout.setSpacing(2)
                for tier in badge_tiers:
                    tag = QLabel(f"T{tier}")
                    tag.setAlignment(Qt.AlignCenter)
                    if tier == 1:
                        tag.setStyleSheet(
                            "background: #D8C47A; color: #292416; border-radius: 3px;"
                            " padding: 1px 4px; font-weight: 600;"
                        )
                    else:
                        tag.setStyleSheet(
                            "color: #CDBB78; border: 1px solid #9F9162; border-radius: 3px;"
                            " padding: 0px 2px; font-weight: 600;"
                        )
                    tier_layout.addWidget(tag)
                tier_layout.addStretch(1)
                self.mod_filter_tree.setItemWidget(row, _MOD_COLUMN_TIER, tier_widget)
            editor = QLineEdit(value)
            editor.setProperty("wheelStepNumeric", True)
            editor.installEventFilter(self)
            editor.setPlaceholderText("最小")
            self._apply_mod_value_editor_size(editor, leading_gap=True)
            editor.setEnabled(stat_filter.option_value is None)
            editor.textEdited.connect(self._mark_search_dirty)
            self.mod_filter_tree.setItemWidget(
                row, _MOD_COLUMN_MIN,
                self._make_mod_value_cell(editor, leading_gap=True),
            )
            max_editor = QLineEdit(maximum)
            max_editor.setProperty("wheelStepNumeric", True)
            max_editor.installEventFilter(self)
            max_editor.setPlaceholderText("最大")
            self._apply_mod_value_editor_size(max_editor)
            max_editor.setEnabled(stat_filter.option_value is None)
            max_editor.textEdited.connect(self._mark_search_dirty)
            self.mod_filter_tree.setItemWidget(
                row, _MOD_COLUMN_MAX, self._make_mod_value_cell(max_editor),
            )
            if stat_filter.stat_choices:
                text_widget = QWidget()
                text_widget.setObjectName("emptyAffixChoiceCell")
                text_widget.setAutoFillBackground(True)
                text_palette = text_widget.palette()
                text_palette.setColor(QPalette.Window, QColor("#121212"))
                text_widget.setPalette(text_palette)
                text_widget.setStyleSheet(
                    "QWidget#emptyAffixChoiceCell { background-color: #121212; }"
                    "QWidget#emptyAffixChoiceCell QLabel {"
                    " background-color: #121212; color: #d8ded4;"
                    "}"
                    "QPushButton#emptyAffixChoiceButton {"
                    " background-color: #1B2421; color: #B8C2BE;"
                    " border: 1px solid #46534E; border-radius: 3px;"
                    " padding: 1px 6px; min-height: 18px;"
                    "}"
                    "QPushButton#emptyAffixChoiceButton:checked {"
                    " background-color: #17372E; color: #65FFCA;"
                    " border-color: #65FFCA;"
                    "}"
                )
                text_layout = QVBoxLayout(text_widget)
                text_layout.setContentsMargins(2, 3, 2, 3)
                text_layout.setSpacing(3)
                text_label = QLabel(stat_filter.text)
                text_label.setObjectName("emptyAffixChoiceLabel")
                text_label.setToolTip(mod_tooltip)
                text_label.setCursor(Qt.PointingHandCursor)
                text_label._mod_condition_checkbox = checkbox
                text_label.installEventFilter(self)
                text_layout.addWidget(text_label)
                button_row = QWidget(text_widget)
                button_layout = QHBoxLayout(button_row)
                button_layout.setContentsMargins(0, 0, 0, 0)
                button_layout.setSpacing(4)
                button_group = QButtonGroup(text_widget)
                button_group.setExclusive(True)

                def select_empty_affix(
                    stat_id: str,
                    count: float,
                    *,
                    condition_row=row,
                    minimum_editor=editor,
                    maximum_editor=max_editor,
                    condition_checkbox=checkbox,
                ):
                    current = condition_row.data(
                        _MOD_COLUMN_CHECK, Qt.UserRole + 4
                    )
                    if not isinstance(current, TradeStatFilter):
                        return
                    condition_row.setData(
                        _MOD_COLUMN_CHECK,
                        Qt.UserRole + 4,
                        replace(
                            current,
                            stat_id=stat_id,
                            min_value=count,
                            max_value=None,
                            read_value=count,
                        ),
                    )
                    condition_row.setData(
                        _MOD_COLUMN_CHECK, Qt.UserRole, stat_id
                    )
                    minimum_editor.setText(f"{count:g}")
                    maximum_editor.clear()
                    condition_checkbox.setChecked(True)
                    self._mark_search_dirty()

                for choice_stat_id, choice_label, choice_count in stat_filter.stat_choices:
                    button = QPushButton(choice_label)
                    button.setObjectName("emptyAffixChoiceButton")
                    button.setCheckable(True)
                    button.setProperty("statId", choice_stat_id)
                    button.setProperty("emptyCount", choice_count)
                    button.setChecked(choice_stat_id == stat_filter.stat_id)
                    button.clicked.connect(
                        lambda _checked=False, stat_id=choice_stat_id,
                        count=choice_count: select_empty_affix(stat_id, count)
                    )
                    button_group.addButton(button)
                    button_layout.addWidget(button)
                button_layout.addStretch(1)
                text_layout.addWidget(button_row)
                self.mod_filter_tree.setItemWidget(
                    row, _MOD_COLUMN_TEXT, text_widget
                )
                row.setSizeHint(
                    _MOD_COLUMN_TEXT,
                    QSize(0, self._scaled_display_value(_EMPTY_AFFIX_ROW_HEIGHT)),
                )
            parsed_item = getattr(self, "_parsed_item", None)
            show_unique_slider = (
                parsed_item is not None
                and parsed_item.rarity.casefold() in {"unique", "ユニーク"}
                and stat_filter.roll_min is not None
                and stat_filter.roll_max is not None
                and stat_filter.roll_min < stat_filter.roll_max
                and stat_filter.read_value is not None
                and stat_filter.better in {-1, 1}
                and stat_filter.option_value is None
                and not stat_filter.exact
            )
            if show_unique_slider:
                text_widget = QWidget()
                text_widget.setObjectName("uniqueRollCell")
                # QTreeWidget requires an opaque cell widget; otherwise the native
                # item text is painted through it and appears as a duplicate.
                text_widget.setAutoFillBackground(True)
                text_palette = text_widget.palette()
                text_palette.setColor(QPalette.Window, QColor("#121212"))
                text_widget.setPalette(text_palette)
                text_widget.setStyleSheet(
                    "QWidget#uniqueRollCell { background-color: #121212; }"
                    "QWidget#uniqueRollCell QLabel {"
                    " background-color: #121212; color: #d8ded4;"
                    "}"
                )
                text_layout = QVBoxLayout(text_widget)
                text_layout.setContentsMargins(2, 3, 2, 3)
                text_layout.setSpacing(3)
                text_label = QLabel(stat_filter.text)
                text_label.setToolTip(mod_tooltip)
                text_label.setCursor(Qt.PointingHandCursor)
                text_label._mod_condition_checkbox = checkbox
                text_label.installEventFilter(self)
                text_layout.addWidget(text_label)
                slider = _UniqueRollSlider(
                    (stat_filter.roll_min, stat_filter.roll_max),
                    stat_filter.read_value,
                    stat_filter.better,
                    stat_filter.decimal,
                )
                slider.setObjectName("uniqueRollSlider")
                slider.setSearchValues(stat_filter.min_value, stat_filter.max_value)
                text_layout.addWidget(slider)
                self.mod_filter_tree.setItemWidget(row, _MOD_COLUMN_TEXT, text_widget)
                row.setSizeHint(
                    _MOD_COLUMN_TEXT,
                    QSize(0, self._scaled_display_value(_UNIQUE_ROLL_ROW_HEIGHT))
                )

                def sync_slider(
                    _text="",
                    *,
                    roll_slider=slider,
                    minimum_editor=editor,
                    maximum_editor=max_editor,
                ):
                    def number(text: str) -> float | None:
                        try:
                            return float(text) if text.strip() else None
                        except ValueError:
                            return None
                    roll_slider.setSearchValues(
                        number(minimum_editor.text()),
                        number(maximum_editor.text()),
                    )

                def commit_slider(
                    minimum,
                    maximum,
                    *,
                    minimum_editor=editor,
                    maximum_editor=max_editor,
                    condition_checkbox=checkbox,
                ):
                    minimum_editor.setText("" if minimum is None else f"{minimum:g}")
                    maximum_editor.setText("" if maximum is None else f"{maximum:g}")
                    condition_checkbox.setChecked(True)
                    self._mark_search_dirty()

                editor.textChanged.connect(sync_slider)
                max_editor.textChanged.connect(sync_slider)
                slider.valueCommitted.connect(commit_slider)
        self._fit_mod_kind_column()
        self._refresh_hidden_mods_toggle_visibility()
        self._update_all_mod_conditions_button()
        self._adjust_window_height_to_mod_rows()

    def _search_completed(self, result: PriceResult, initial_filters, search_generation: int):
        trace = self._search_performance_traces.pop(search_generation, None)
        if search_generation != self._search_generation:
            if trace is not None:
                trace.mark("stale_search_result_discarded")
            return
        self._active_search_cancel_event = None
        if initial_filters:
            self._populate_stat_filters(initial_filters)
        self._show_price_result(result)
        self._queue_augment_values(result, search_generation)
        if trace is not None:
            trace.mark(
                "trade_result_displayed",
                listings=len(result.listings),
                candidates=result.total,
                cached=result.cached,
            )

    def _search_partially_completed(self, result: PriceResult, search_generation: int):
        if search_generation != self._search_generation:
            return
        self._show_price_result(result, partial=True)
        trace = self._search_performance_traces.get(search_generation)
        if trace is not None:
            trace.mark(
                "trade_partial_result_displayed", listings=len(result.listings),
            )

    def _search_cancelled(self, search_generation: int):
        trace = self._search_performance_traces.pop(search_generation, None)
        if trace is not None:
            trace.mark("search_cancelled_cleanup")
        if search_generation == self._search_generation:
            self._active_search_cancel_event = None
            self.price_button.setEnabled(True)

    def _fetch_additional_results(self):
        result = getattr(self, "_last_price_result", None)
        if (
            self._search_dirty
            or self.poe_version != POE2
            or result is None
            or not result.has_additional_results
        ):
            return
        search_generation = self._search_generation
        self.additional_results_button.setEnabled(False)
        self.additional_results_button.setText("取得中…")

        def run():
            try:
                from .poe2.trade import fetch_additional_prices
                expanded = fetch_additional_prices(result)
            except (TradeApiError, ValueError) as exc:
                self._trade_signals.additional_failed.emit(
                    str(exc), search_generation,
                )
            else:
                self._trade_signals.additional_completed.emit(
                    expanded, search_generation,
                )

        threading.Thread(target=run, daemon=True).start()

    def _additional_results_completed(self, result: PriceResult, search_generation: int):
        if search_generation != self._search_generation:
            return
        self._show_price_result(result)
        self._queue_augment_values(result, search_generation)

    def _additional_results_failed(self, message: str, search_generation: int):
        if search_generation != self._search_generation:
            return
        self.additional_results_button.setText("次の10件を取得")
        self.additional_results_button.setEnabled(True)
        self._set_price_status(_user_facing_trade_error(message))

    def _show_price_result(self, result: PriceResult, partial: bool = False):
        self._hide_listing_item_detail()
        if not partial:
            self.price_button.setEnabled(True)
            self._last_trade_url = result.web_url
            self.trade_url_button.setEnabled(bool(result.web_url))
            self.trade_url_button.setToolTip(
                "カオス・神は別々の公式検索のため、1つの公式ページでは開けません"
                if result.combined_currencies
                else "日本語公式Tradeをブラウザで開く"
            )
            self._last_price_result = result
            if result.authenticated:
                self._auth_status_override = None
                self._refresh_authenticated_search_button()
        show_additional = (
            not partial
            and self.poe_version == POE2
            and result.has_additional_results
        )
        self.additional_results_button.setText("次の10件を取得")
        self.additional_results_button.setEnabled(show_additional)
        self.additional_results_button.setVisible(show_additional)
        cache_note = " / キャッシュ" if result.cached else ""
        if not result.listings:
            self.price_list.clear()
            self._rendered_price_rows = None
            if result.total == 0:
                message = "条件に一致する出品がありません。検索条件を見直してください。"
            else:
                message = "価格付き出品は取得できませんでした。"
            self._set_price_status(
                f"{result.league}: 検索候補{result.total}件{cache_note}。"
                f"{message}"
            )
            self._adjust_window_height_to_mod_rows()
            return
        progress_note = "取得中 / " if partial else ""
        fetched_count = result.fetched_count or len(result.listings)
        comparison_note = (
            " / カオス換算で価格順"
            if result.combined_currencies and result.comparison_rate is not None
            else " / 通貨別の価格順"
            if result.combined_currencies
            else ""
        )
        self._set_price_status(
            f"{result.league}: {progress_note}候補{result.total}件 / "
            f"取得{fetched_count}件{cache_note}{comparison_note}",
            compact=not partial,
        )
        item = getattr(self, "_parsed_item", None)
        show_stock = any(row.stack_size is not None for row in result.listings)
        # 検索条件が初期OFFでも、参照アイテムと出品のilvl比較には価値がある。
        show_ilvl = (
            item is not None and not is_gem_category(item.category)
            and not self.item_level_tag.isHidden()
        )
        show_gem = item is not None and is_gem_category(item.category)
        show_quality = show_gem or (
            item is not None and not is_gem_category(item.category)
            and self._selected_quality() is not None
        )
        trade_status = str(getattr(
            self, "_active_trade_status", self.trade_status_combo.currentData()
        ))
        show_pricing_method = trade_status not in {"instant", "online"}
        columns = ["価格"]
        if show_stock:
            columns.append("在庫")
        if show_ilvl:
            columns.append("ilvl")
        if show_gem:
            columns.append("ジェムLv")
        if show_quality:
            columns.append("品質")
        columns.append("出品日時")
        if show_pricing_method:
            columns.append("取引方式")
        show_item_detail = bool(result.authenticated)
        if show_item_detail:
            columns.append("Mod詳細")
        self._render_price_rows(
            result,
            columns,
            show_stock=show_stock,
            show_ilvl=show_ilvl,
            show_gem=show_gem,
            show_quality=show_quality,
            show_pricing_method=show_pricing_method,
            show_item_detail=show_item_detail,
        )
        self._adjust_window_height_to_mod_rows()

    def _render_price_rows(
        self,
        result,
        columns,
        *,
        show_stock,
        show_ilvl,
        show_gem,
        show_quality,
        show_pricing_method,
        show_item_detail,
    ):
        """Reuse an unchanged result prefix and append only newly fetched rows."""
        tree = self.price_list
        key = (
            self._search_generation,
            self.poe_version,
            result.league,
            result.query_id,
            tuple(columns),
            bool(show_stock),
            bool(show_ilvl),
            bool(show_gem),
            bool(show_quality),
            bool(show_pricing_method),
            bool(show_item_detail),
        )
        previous = getattr(self, "_rendered_price_rows", None)
        count = tree.topLevelItemCount()
        retained = 0
        if (
            previous is not None
            and previous[0] == key
            and count == len(previous[1])
            and count <= len(result.listings)
            and tuple(result.listings[:count]) == previous[1]
        ):
            retained = count

        if not retained:
            tree.clear()
            tree.setColumnCount(len(columns))
            tree.setHeaderLabels(columns)
            header = tree.header()
            for column in range(len(columns)):
                header.setSectionResizeMode(
                    column,
                    QHeaderView.Fixed if columns[column] == "Mod詳細"
                    else QHeaderView.Stretch if (
                        column == len(columns) - 1
                        or (show_item_detail and column == len(columns) - 2)
                    ) else QHeaderView.ResizeToContents,
                )
            if show_item_detail:
                tree.setColumnWidth(
                    len(columns) - 1, self._scaled_display_value(74),
                )
        else:
            time_column = columns.index("出品日時")
            for index, listing in enumerate(result.listings[:retained]):
                row = tree.topLevelItem(index)
                relative_time = self._relative_listing_time(listing.indexed)
                if row.text(time_column) != relative_time:
                    row.setText(time_column, relative_time)

        # QTreeWidget#setHeaderLabels()は既存より列数が少ない場合に、
        # 余った末尾列を削除しない。Gem→武器などで固有列が減る時は
        # 先に列数を確定し、前カテゴリのヘッダーを残さない。上の再構築経路で
        # 列構成が変わった場合だけ適用し、同一結果の追加描画では既存Widgetを守る。
        for listing in result.listings[retained:]:
            price_text = (
                "値段なし"
                if listing.pricing_method == "unpriced"
                else f"{listing.amount:g} {listing.currency}"
            )
            if listing.listed_times > 1:
                price_text += f" ×{listing.listed_times}"
            values = [price_text]
            if show_stock:
                values.append(str(listing.stack_size) if listing.stack_size is not None else "-")
            if show_ilvl:
                values.append(str(listing.item_level) if listing.item_level is not None else "-")
            if show_gem:
                values.append(str(listing.gem_level) if listing.gem_level is not None else "-")
            if show_quality:
                values.append(str(listing.quality) if listing.quality is not None else "-")
            values.append(self._relative_listing_time(listing.indexed))
            if show_pricing_method:
                values.append({
                    "instant": "インスタント",
                    "unpriced": "値段なし",
                }.get(listing.pricing_method, "対面"))
            if show_item_detail:
                values.append("")
            row = QTreeWidgetItem(self.price_list, values)
            price_widget = self._price_list_currency_widget(listing)
            if price_widget is not None:
                # 選択時のstylesheetはitemの文字色を白へ上書きするため、
                # 透明化した背面テキストを残すとカスタムセルと二重描画になる。
                # 表示文字列は空にし、読み上げ用の価格は専用roleへ保持する。
                row.setData(0, Qt.AccessibleTextRole, price_text)
                row.setText(0, "")
                price_widget.setAccessibleName(price_text)
                widget_hint = price_widget.sizeHint()
                price_width = math.ceil((widget_hint.width() + 20) * 1.3)
                row.setSizeHint(0, QSize(price_width, widget_hint.height()))
                self.price_list.setItemWidget(row, 0, price_widget)
            if show_item_detail:
                detail_column = len(columns) - 1
                detail_button = _ListingDetailHoverButton("Mod詳細")
                detail_button.setObjectName("listingItemDetailButton")
                detail_button.setAccessibleName("Mod詳細")
                detail_button.setToolTip(
                    "マウスを重ねて表示。クリックすると固定できます"
                )
                detail_button.setCheckable(True)
                detail_button.setStyleSheet(
                    "QPushButton#listingItemDetailButton:checked {"
                    " color: #FFFFFF; background: #257A64;"
                    " border: 1px solid #65FFCA; }"
                )
                # 親のQTreeWidgetへ入れてからstyleを確定しないと、Windowsでは
                # 親stylesheet適用後のsizeHintが初期値より広がり、固定幅だけが
                # 古い値のまま残る。
                self.price_list.setItemWidget(row, detail_column, detail_button)
                detail_button.ensurePolished()
                detail_button_hint = detail_button.sizeHint()
                detail_button.setFixedSize(
                    max(
                        self._scaled_display_value(64),
                        detail_button_hint.width(),
                    ),
                    max(
                        self._scaled_display_value(24),
                        detail_button_hint.height(),
                    ),
                )
                tree.setColumnWidth(
                    detail_column,
                    max(
                        tree.columnWidth(detail_column),
                        detail_button.width() + self._scaled_display_value(8),
                    ),
                )
                detail_button.setEnabled(listing.item_detail is not None)
                if listing.item_detail is not None:
                    detail_button.hover_changed.connect(
                        lambda hovered, row_listing=listing, button=detail_button:
                        self._listing_detail_trigger_hover_changed(
                            hovered, row_listing, button,
                        )
                    )
                    detail_button.clicked.connect(
                        lambda _checked, row_listing=listing, button=detail_button:
                        self._listing_detail_trigger_clicked(row_listing, button)
                    )
        self._rendered_price_rows = (key, tuple(result.listings))

    def _listing_detail_trigger_hover_changed(self, hovered, listing, button):
        self._listing_detail_trigger_hovered = bool(hovered)
        if hovered:
            self._listing_detail_hide_token += 1
            if self._listing_detail_pinned_key is None:
                self._show_listing_item_detail(listing, button)
        elif self._listing_detail_pinned_key is None:
            self._schedule_listing_item_detail_hide()

    def _listing_detail_trigger_clicked(self, listing, button):
        listing_key = id(listing)
        if self._listing_detail_pinned_key == listing_key:
            self._hide_listing_item_detail()
            return
        self._clear_listing_detail_pin()
        self._listing_detail_pinned_key = listing_key
        self._listing_detail_pinned_button = button
        button.setChecked(True)
        self._listing_detail_hide_token += 1
        card = self._listing_detail_card
        if (
            self._listing_detail_active_key == listing_key
            and card is not None
            and card.isVisible()
        ):
            card.set_pinned(True)
            return
        self._show_listing_item_detail(listing, button)

    def _listing_detail_card_hover_changed(self, hovered):
        self._listing_detail_card_hovered = bool(hovered)
        if hovered:
            self._listing_detail_hide_token += 1
        elif self._listing_detail_pinned_key is None:
            self._schedule_listing_item_detail_hide()

    def _schedule_listing_item_detail_hide(self):
        if self._listing_detail_pinned_key is not None:
            return
        self._listing_detail_hide_token += 1
        token = self._listing_detail_hide_token
        QTimer.singleShot(
            120, lambda: self._hide_listing_item_detail_if_unhovered(token),
        )

    def _hide_listing_item_detail_if_unhovered(self, token):
        if token != self._listing_detail_hide_token:
            return
        if self._listing_detail_pinned_key is not None:
            return
        if self._listing_detail_trigger_hovered or self._listing_detail_card_hovered:
            return
        self._hide_listing_item_detail()

    def _show_listing_item_detail(self, listing, button):
        detail = listing.item_detail
        if detail is None:
            return
        card = self._listing_detail_card
        if card is None:
            card = _ListingItemDetailCard(self._panel)
            card.hover_changed.connect(self._listing_detail_card_hover_changed)
            card.close_requested.connect(self._hide_listing_item_detail)
            self._listing_detail_card = card
        card.set_detail(detail, listing.listed_times)
        card.set_pinned(self._listing_detail_pinned_key == id(listing))
        self._listing_detail_active_key = id(listing)
        self._listing_detail_image_token += 1
        image_token = self._listing_detail_image_token
        icon_url = str(detail.icon_url or "").strip()
        card.set_image_pending(icon_url)
        card.setMaximumHeight(max(220, self._panel.height() - 24))
        card.adjustSize()
        available_width = max(500, self._panel.width() - 16)
        card.resize(
            min(card.preferred_width, available_width),
            min(
                max(card.sizeHint().height(), 220),
                max(220, self._panel.height() - 24),
            ),
        )
        panel_top_left = self._panel.mapToGlobal(QPoint(0, 0))
        owner_rect = QRect(panel_top_left, self._panel.size())
        button_top_left = button.mapToGlobal(QPoint(0, 0))
        screen = button.screen() or self.screen() or QApplication.primaryScreen()
        available_rect = (
            screen.availableGeometry() if screen is not None else owner_rect
        )
        card.move(_outside_listing_detail_position(
            owner_rect=owner_rect,
            anchor_y=button_top_left.y(),
            card_size=card.size(),
            available_rect=available_rect,
        ))
        card.show()
        card.raise_()
        if icon_url:
            self._request_listing_detail_icon(image_token, icon_url)

    def _ensure_listing_detail_icon_cache(self):
        if self._listing_detail_icon_cache is None:
            self._listing_detail_icon_cache = ExchangeIconCache()
        return self._listing_detail_icon_cache

    def _request_listing_detail_icon(self, image_token: int, icon_url: str):
        future = self._ensure_listing_detail_icon_cache().request(
            "remote", icon_url,
        )

        def finished(completed):
            try:
                result = completed.result()
            except Exception:  # noqa: BLE001 - a missing image hides its slot.
                result = None
            self._trade_signals.listing_detail_icon_ready.emit(
                image_token, icon_url, result,
            )

        future.add_done_callback(finished)

    def _apply_listing_detail_icon(self, image_token, icon_url, result):
        if image_token != self._listing_detail_image_token:
            return
        card = self._listing_detail_card
        if card is None or self._listing_detail_active_key is None:
            return
        card.apply_image(icon_url, result)

    def _hide_listing_item_detail(self):
        self._listing_detail_hide_token += 1
        self._listing_detail_image_token += 1
        self._listing_detail_trigger_hovered = False
        self._listing_detail_card_hovered = False
        card = self._listing_detail_card
        if (
            self._listing_detail_pinned_key is not None
            and card is not None
            and card.isVisible()
        ):
            self._listing_detail_focus_close_guard = True
            QTimer.singleShot(
                100, self._clear_listing_detail_focus_close_guard
            )
        self._clear_listing_detail_pin()
        if card is not None:
            card.set_pinned(False)
            card.hide()
        self._listing_detail_active_key = None

    def _clear_listing_detail_focus_close_guard(self):
        self._listing_detail_focus_close_guard = False

    def _clear_listing_detail_pin(self):
        button = self._listing_detail_pinned_button
        if button is not None:
            try:
                button.setChecked(False)
            except RuntimeError:
                pass
        self._listing_detail_pinned_key = None
        self._listing_detail_pinned_button = None

    def _hide_augment_values(self, *, reflow: bool = True):
        if not hasattr(self, "virtual_augment_cost_label"):
            return
        self.virtual_augment_cost_label.clear()
        self.virtual_augment_cost_label.hide()
        self.installed_augment_recovery_value.clear()
        self.installed_augment_recovery_comparison.clear()
        self.installed_augment_recovery_hint.hide()
        self.installed_augment_recovery_panel.hide()
        if reflow:
            self._adjust_window_height_to_mod_rows()

    def _queue_augment_values(self, result: PriceResult, search_generation: int):
        self._hide_augment_values()
        item = getattr(self, "_parsed_item", None)
        league = self._selected_trade_league()
        if self.poe_version != POE2 or item is None or not league:
            return
        from .poe2.augment_pricing import installed_augment_refs

        virtual_ref = (
            self.virtual_augment_combo.currentData()
            if not self.virtual_augment_combo.isHidden() else None
        )
        virtual_count = int(
            (self.virtual_augment_count_combo.currentData() or 0)
            if not self.virtual_augment_count_combo.isHidden() else 0
        )
        installed_refs = installed_augment_refs(item)
        wanted = tuple(dict.fromkeys(
            ref for ref in (virtual_ref, *installed_refs) if ref
        ))
        if not wanted:
            return

        def run():
            payload = {}
            try:
                from .poe2.augment_pricing import (
                    installed_augment_recovery,
                    virtual_augment_cost,
                )
                requested_names = tuple(dict.fromkeys((
                    *wanted,
                    *(("Orb of Extraction",) if installed_refs else ()),
                )))
                resolved = resolve_reference_prices(
                    POE2,
                    league,
                    (
                        (name, (name,), None) for name in requested_names
                    ),
                    reference_divine_rate=None,
                )
                unresolved = tuple(
                    name for name in requested_names if resolved.get(name) is None
                )
                ninja_by_name = {name: None for name in unresolved}
                augment_names = tuple(
                    name for name in unresolved if name != "Orb of Extraction"
                )
                if augment_names:
                    try:
                        ninja_by_name.update(
                            default_poe_ninja_service.lookup_poe2_augments(
                                augment_names, league,
                            )
                        )
                    except Exception:  # noqa: BLE001, S110 - official results remain usable
                        pass
                if "Orb of Extraction" in unresolved:
                    try:
                        ninja_by_name["Orb of Extraction"] = (
                            default_poe_ninja_service.lookup_poe2_identities((
                                ("ITEM", "Orb of Extraction", None, "Currency"),
                            ), league)[0]
                        )
                    except Exception:  # noqa: BLE001, S110 - official results remain usable
                        pass
                ninja_divine_exalted = None
                if any(
                    str(getattr(price, "quote_currency", "") or "").casefold()
                    == "divine"
                    for price in ninja_by_name.values() if price is not None
                ):
                    try:
                        ninja_divine_exalted = (
                            default_poe_ninja_service.divine_exalted_rate(league)
                        )
                    except Exception:  # noqa: BLE001, S110 - base fallbacks can still work
                        pass
                if any(price is not None for price in ninja_by_name.values()):
                    resolved.update(resolve_reference_prices(
                        POE2,
                        league,
                        (
                            (name, (name,), ninja_by_name.get(name))
                            for name in unresolved
                        ),
                        reference_divine_rate=ninja_divine_exalted,
                    ))
                divine_exalted = None
                if any(
                    str(listing.currency or "").casefold() == "divine"
                    for listing in result.listings
                ):
                    divine_quote = resolve_divine_rate(POE2, league, None)
                    if divine_quote is None:
                        if ninja_divine_exalted is None:
                            try:
                                ninja_divine_exalted = (
                                    default_poe_ninja_service.divine_exalted_rate(
                                        league,
                                    )
                                )
                            except Exception:  # noqa: BLE001, S110 - no fallback is available
                                pass
                        divine_quote = resolve_divine_rate(
                            POE2, league, ninja_divine_exalted,
                        )
                    divine_exalted = (
                        divine_quote.base_amount if divine_quote is not None
                        else ninja_divine_exalted
                    )
                exalted_chaos = None
                if any(
                    str(listing.currency or "").casefold() == "chaos"
                    for listing in result.listings
                ):
                    chaos_quote = resolve_reference_prices(
                        POE2,
                        league,
                        (("Chaos Orb", ("Chaos Orb",), None),),
                        reference_divine_rate=None,
                    ).get("Chaos Orb")
                    chaos_exalted = (
                        float(chaos_quote.base_amount)
                        if chaos_quote is not None else 0.0
                    )
                    if chaos_exalted > 0:
                        # The resolved quote is Exalted per Chaos, while the
                        # existing listing converter expects Chaos per Exalted.
                        exalted_chaos = 1 / chaos_exalted
                    else:
                        try:
                            exalted_chaos = (
                                default_poe_ninja_service.exalted_chaos_rate(league)
                            )
                        except Exception:  # noqa: BLE001, S110 - non-Chaos listings still work
                            pass
                if virtual_ref:
                    payload["virtual"] = virtual_augment_cost(
                        str(virtual_ref), virtual_count,
                        resolved.get(str(virtual_ref)),
                        exalted_chaos,
                    )
                if installed_refs:
                    payload["recovery"] = installed_augment_recovery(
                        item, resolved, resolved.get("Orb of Extraction"), result.listings,
                        exalted_chaos=exalted_chaos,
                        divine_exalted=divine_exalted,
                    )
            except Exception:
                # Optional estimates must never replace or fail the Trade result.
                payload = {}
            self._trade_signals.augment_values_ready.emit(payload, search_generation)

        threading.Thread(target=run, daemon=True).start()

    def _show_augment_values(self, payload: dict, search_generation: int):
        if search_generation != self._search_generation:
            return
        from .poe2.augment_pricing import compact_exalted

        self._hide_augment_values(reflow=False)
        virtual = payload.get("virtual")
        if virtual is not None:
            self.virtual_augment_cost_label.setText(
                "仮挿入オーグメントの参考費用　"
                f"{compact_exalted(virtual.total_exalted)} ex"
            )
            self.virtual_augment_cost_label.show()
        recovery = payload.get("recovery")
        if recovery is not None:
            difference = recovery.difference_exalted
            sign = "+" if difference >= 0 else "−"
            self.installed_augment_recovery_value.setText(
                "装着済みオーグメントの回収参考価値　"
                f"{compact_exalted(recovery.recovery_exalted)} ex"
            )
            self.installed_augment_recovery_comparison.setText(
                f"出品最安 {compact_exalted(recovery.cheapest_listing_exalted)} ex より "
                f"{sign}{compact_exalted(abs(difference))} ex"
                f"（素材 {compact_exalted(recovery.materials_exalted)} − "
                f"抽出 {compact_exalted(recovery.extraction_exalted)}）"
            )
            self.installed_augment_recovery_hint.setVisible(
                recovery.extraction_may_be_worthwhile
            )
            self.installed_augment_recovery_panel.show()
        self._adjust_window_height_to_mod_rows()

    def _price_list_currency_widget(self, listing) -> QWidget | None:
        """対応通貨の価格を数値 × 通貨アイコンで描画する。"""
        currency = str(listing.currency or "").lower()
        supported = (
            currency in _PRICE_CURRENCY_ICON_STEMS
            and (
                currency not in _POE2_EXTRA_PRICE_CURRENCIES
                or self.poe_version == POE2
            )
        )
        icon_filename = (
            _price_currency_icon_filename(currency, self.poe_version)
            if supported
            else None
        )
        icon_path = _asset_icon_path(icon_filename) if icon_filename else None
        if listing.pricing_method == "unpriced" or icon_path is None:
            return None
        pixmap = QPixmap(str(icon_path))
        if pixmap.isNull():
            return None

        cell = QWidget()
        cell.setObjectName("priceCurrencyCell")
        cell.setAttribute(Qt.WA_TransparentForMouseEvents)
        layout = QHBoxLayout(cell)
        layout.setContentsMargins(7, 0, 7, 0)
        layout.setSpacing(4)

        amount = QLabel(f"{listing.amount:g}")
        amount.setObjectName("priceCurrencyAmount")
        multiplier = QLabel("×")
        multiplier.setObjectName("priceCurrencyMultiplier")
        icon = QLabel()
        icon.setObjectName(f"priceCurrencyIcon-{currency}")
        icon.setPixmap(pixmap.scaled(
            _PRICE_LIST_CURRENCY_ICON_SIZE,
            _PRICE_LIST_CURRENCY_ICON_SIZE,
            Qt.KeepAspectRatio,
            Qt.SmoothTransformation,
        ))
        icon.setToolTip(_PRICE_CURRENCY_TOOLTIPS[currency])
        layout.addWidget(amount)
        layout.addWidget(multiplier)
        layout.addWidget(icon)
        if listing.listed_times > 1:
            repeated = QLabel(f"×{listing.listed_times}")
            repeated.setObjectName("priceListingCount")
            layout.addWidget(repeated)
        layout.addStretch(1)
        return cell

    @staticmethod
    def _relative_listing_time(indexed: str, now: datetime | None = None) -> str:
        if not indexed:
            return "-"
        try:
            timestamp = datetime.fromisoformat(indexed.replace("Z", "+00:00"))
        except ValueError:
            return "-"
        current = now or datetime.now(timezone.utc)
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)
        seconds = max(0, int((current.astimezone(timezone.utc) - timestamp.astimezone(timezone.utc)).total_seconds()))
        if seconds < 60:
            return "たった今"
        minutes = seconds // 60
        if minutes < 60:
            return f"{minutes}分前"
        hours = minutes // 60
        if hours < 24:
            return f"{hours}時間前"
        days = hours // 24
        if days < 30:
            return f"{days}日前"
        months = days // 30
        if months < 12:
            return f"{months}か月前"
        return f"{days // 365}年前"

    def _show_price_error(self, message: str, search_generation: int):
        trace = self._search_performance_traces.pop(search_generation, None)
        if search_generation != self._search_generation:
            if trace is not None:
                trace.mark("stale_search_error_discarded")
            return
        self._active_search_cancel_event = None
        self.price_button.setEnabled(True)
        self.price_list.clear()
        self._set_price_status(_user_facing_trade_error(message))
        if "ログイン" in str(message) and authenticated_search_enabled(self._app_config):
            self._auth_status_override = "login_required"
            self._refresh_authenticated_search_button()
        if trace is not None:
            trace.mark("search_error_displayed")

    def _open_trade_url(self):
        if self._last_trade_url:
            QDesktopServices.openUrl(QUrl(self._last_trade_url))


def prepare_poetore_window(owner, *, prewarm=True):
    """Create the reusable poetore window without showing it or making API calls."""
    window = getattr(owner, "_poetore_window", None)
    if window is None:
        # QWidgetの親子関係を持たせると、本体のdisabled/入力透過状態が
        # 別ウィンドウへ波及し得る。寿命はownerの参照で管理し、UIは独立させる。
        from src.utils.config_manager import ConfigManager

        app_config = getattr(owner, "config", None)
        window = PoetoreWindow(
            app_config=app_config,
            save_config=ConfigManager.save_config if isinstance(app_config, dict) else None,
        )
        owner._poetore_window = window
        # Qt may recreate a native HWND after close/show or window-flag changes.
        # Refresh it on every show, always from the GUI thread.
        window._native_hwnd_changed = lambda hwnd: setattr(
            owner, "_poetore_result_hwnd", hwnd,
        )
        try:
            owner._poetore_result_hwnd = int(window.winId())
        except (RuntimeError, TypeError, ValueError):
            owner._poetore_result_hwnd = None
    if prewarm:
        from src.poetore.prewarm import start_search_metadata_prewarm

        app_config = getattr(owner, "config", None)
        preferred_version = (
            str(app_config.get("poe_version", POE1))
            if isinstance(app_config, dict) else POE1
        )
        start_search_metadata_prewarm(preferred_version)
    return window


def show_poetore_window(owner, activate=True):
    """ownerが参照を保持し、二重起動せず独立表示できる公開エントリ。"""
    window = prepare_poetore_window(owner)
    if isinstance(getattr(owner, "config", None), dict):
        window.apply_result_display_size()
        window.refresh_trade_leagues()
    if activate:
        window.show_at_context()
    return window
