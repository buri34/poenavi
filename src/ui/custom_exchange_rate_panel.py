"""Custom Currency Exchange rate rows for the ぽえとれ main window."""

from __future__ import annotations

import math
import time
from collections.abc import Callable
from decimal import ROUND_HALF_UP, Decimal

from PySide6.QtCore import QObject, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QPainter
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QStyle,
    QVBoxLayout,
    QWidget,
)

from src.poetore.exchange_catalog import exchange_catalog_by_id
from src.poetore.exchange_icon_cache import ExchangeIconCache
from src.poetore.exchange_rate_cache import ExchangeRateValueCache
from src.poetore.exchange_rate_settings import MAX_RATE_PAIRS, ExchangeRatePairStore
from src.poetore.official_exchange import OfficialExchangeShadowService
from src.ui.app_theme import POETORE_THEME

RATE_CHECK_INTERVAL_MSEC = 10 * 60 * 1000
MAX_VISIBLE_RATE_ROWS = 6
RATE_ROW_DISPLAY_MODES = (
    ("auto", "自動"),
    ("6", "6件"),
    ("10", "10件"),
    ("20", "20件"),
)
VALID_RATE_ROW_DISPLAY_MODES = frozenset(
    mode for mode, _label in RATE_ROW_DISPLAY_MODES
)
OFFICIAL_DATA_TOOLTIP = (
    "公式Currency Exchange APIは、完了した1時間ごとの取引データを提供する仕様です。"
    "ぽえとれは新しい時間データの公開を自動確認します。"
)

SYNC_FAILURE_MESSAGES = {
    "invalid_request": (
        "リーグ設定を確認してください（プライベートリーグは未対応です）"
    ),
    "clock_or_unpublished": (
        "公式データの時刻が見つかりません（Windowsの日時を同期してください）"
    ),
    "rate_limited": (
        "公式データへのアクセスが集中しています（時間を置いて再確認してください）"
    ),
    "access_denied": (
        "公式データへの接続が拒否されました（VPN・プロキシ・セキュリティ設定を確認）"
    ),
    "service_unavailable": (
        "公式データ配信側が一時停止しています（時間を置いて再確認してください）"
    ),
    "network": (
        "公式データ配信先に接続できません（回線・DNS・VPN・セキュリティ設定を確認）"
    ),
    "tls": (
        "[TLS-00] 公式データとの安全な接続に失敗しました"
        "（VPN・プロキシ・セキュリティ設定を確認）"
    ),
    "tls_certificate_not_yet_valid": (
        "[TLS-01] 証明書がまだ有効ではありません"
        "（Windowsの日時を同期してください）"
    ),
    "tls_certificate_expired": (
        "[TLS-02] 証明書を期限切れと判定しました"
        "（Windowsの日時を同期し、直らなければ時間を置いて再確認）"
    ),
    "tls_untrusted_issuer": (
        "[TLS-03] 証明書の発行元を確認できません"
        "（Windows Update・VPN・HTTPS検査を確認）"
    ),
    "tls_self_signed": (
        "[TLS-04] 自己署名証明書を検出しました"
        "（VPN・プロキシ・セキュリティソフトを確認）"
    ),
    "tls_hostname_mismatch": (
        "[TLS-05] 証明書の接続先名が一致しません"
        "（DNS・VPN・プロキシ設定を確認）"
    ),
    "tls_certificate_revoked": (
        "[TLS-06] 失効した証明書が検出されました"
        "（Windows Updateまたはネットワーク管理者に確認）"
    ),
    "tls_certificate": (
        "[TLS-07] 証明書を検証できません"
        "（Windows Update・VPN・セキュリティ設定を確認）"
    ),
    "tls_handshake": (
        "[TLS-08] 暗号化通信を確立できません"
        "（VPN・プロキシ・セキュリティソフトを確認）"
    ),
    "timeout": (
        "公式データの取得がタイムアウトしました（回線を確認して再取得してください）"
    ),
    "storage_permission": (
        "交換データを保存できません（PoENavi保存先の書き込み権限を確認）"
    ),
    "storage_full": "交換データを保存できません（ドライブの空き容量を確認）",
    "storage_io": (
        "交換データの保存中にエラーが発生しました（保存先ドライブを確認）"
    ),
    "invalid_response": (
        "公式データの応答を読み取れませんでした（時間を置いて再確認してください）"
    ),
    "data_inconsistent": (
        "交換データが不整合です（「最新データ確認」で再取得してください）"
    ),
    "unexpected": "交換データの取得に失敗しました（時間を置いて再確認してください）",
}

NO_MARKET_DATA_MESSAGE = (
    "リーグの交換データが見つかりません（リーグ設定・Windowsの日時を確認）"
)


def sync_result_message(result) -> str:
    if result.status == "no_market_data":
        return NO_MARKET_DATA_MESSAGE
    return SYNC_FAILURE_MESSAGES.get(
        result.failure_reason or "unexpected",
        SYNC_FAILURE_MESSAGES["unexpected"],
    )


def format_display_rate(value: float) -> str:
    """Format readable rates without discarding meaningful sub-unit precision."""
    if not math.isfinite(value) or value <= 0:
        raise ValueError("rate must be finite and positive")
    decimal = Decimal(str(value))
    quantum = Decimal("0.1") if decimal >= 1 else Decimal(1).scaleb(
        decimal.adjusted() - 3
    )
    rounded = decimal.quantize(quantum, rounding=ROUND_HALF_UP)
    text = format(rounded, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    integer, separator, fraction = text.partition(".")
    grouped = f"{int(integer):,}"
    return grouped + (separator + fraction if separator else "")


def normalize_rate_row_display_mode(value: object) -> str:
    """Return a safe persisted row-display mode."""
    if isinstance(value, str) and value in VALID_RATE_ROW_DISPLAY_MODES:
        return value
    return "auto"


class _PanelSignals(QObject):
    table_ready = Signal()
    checked = Signal(object)
    icon_ready = Signal(str, str, str)


class ElidedLabel(QLabel):
    """Keep the full accessible text while painting an elided single line."""

    def paintEvent(self, event):
        painter = QPainter(self)
        text = self.fontMetrics().elidedText(self.text(), Qt.ElideRight, self.width())
        painter.setPen(self.palette().color(self.foregroundRole()))
        painter.drawText(self.rect(), int(self.alignment()), text)
        painter.end()


class DecimalAlignedRateLabel(QLabel):
    """Paint rate components in fixed columns so units and decimals align."""

    PREFIX = "1 ＝ "
    INTEGER_SAMPLE = "999,999"
    FRACTION_SAMPLE = ".000000"
    HORIZONTAL_MARGIN = 2

    def _rate_parts(self) -> tuple[str, str] | None:
        text = self.text()
        if not text.startswith(self.PREFIX):
            return None
        integer, separator, fraction = text.removeprefix(self.PREFIX).partition(".")
        return integer, separator + fraction if separator else ""

    def _column_rects(self) -> tuple[QRect, QRect, QRect]:
        rect = self.contentsRect()
        metrics = self.fontMetrics()
        margin = self.HORIZONTAL_MARGIN
        prefix_width = metrics.horizontalAdvance(self.PREFIX.rstrip())
        gap = metrics.horizontalAdvance(" ")
        integer_width = metrics.horizontalAdvance(self.INTEGER_SAMPLE)
        fraction_width = metrics.horizontalAdvance(self.FRACTION_SAMPLE)
        content_width = prefix_width + gap + integer_width + fraction_width
        prefix_left = rect.left() + max(margin, (rect.width() - content_width) // 2)
        prefix_rect = QRect(prefix_left, rect.top(), prefix_width, rect.height())
        integer_left = prefix_rect.right() + 1 + gap
        anchor = integer_left + integer_width
        integer_rect = QRect(
            integer_left,
            rect.top(),
            integer_width,
            rect.height(),
        )
        fraction_rect = QRect(
            anchor,
            rect.top(),
            fraction_width,
            rect.height(),
        )
        return prefix_rect, integer_rect, fraction_rect

    def minimum_rate_width(self) -> int:
        """Return the width required by the fixed alignment columns."""
        metrics = self.fontMetrics()
        return (
            self.HORIZONTAL_MARGIN * 2
            + metrics.horizontalAdvance(self.PREFIX.rstrip())
            + metrics.horizontalAdvance(" ")
            + metrics.horizontalAdvance(self.INTEGER_SAMPLE)
            + metrics.horizontalAdvance(self.FRACTION_SAMPLE)
        )

    def decimal_anchor(self) -> QPoint:
        """Return the local point shared by the units and decimal boundary."""
        _prefix, _integer, fraction = self._column_rects()
        return QPoint(fraction.left(), self.contentsRect().center().y())

    def integer_rect(self) -> QRect:
        """Expose the integer column geometry for layout regression tests."""
        return self._column_rects()[1]

    def paintEvent(self, event) -> None:
        parts = self._rate_parts()
        if parts is None:
            super().paintEvent(event)
            return
        integer, fraction = parts
        prefix_rect, integer_rect, fraction_rect = self._column_rects()
        painter = QPainter(self)
        painter.setPen(self.palette().color(self.foregroundRole()))
        painter.setFont(self.font())
        vertical = Qt.AlignVCenter
        painter.drawText(prefix_rect, vertical | Qt.AlignLeft, self.PREFIX.rstrip())
        painter.drawText(integer_rect, vertical | Qt.AlignRight, integer)
        painter.drawText(fraction_rect, vertical | Qt.AlignLeft, fraction)
        painter.end()


class CustomExchangeRatePanel(QWidget):
    def __init__(
        self,
        parent: QWidget | None,
        *,
        poe_version: str,
        store: ExchangeRatePairStore,
        league_getter: Callable[[], str],
        service: OfficialExchangeShadowService,
        value_cache: ExchangeRateValueCache,
        icon_cache: ExchangeIconCache,
        on_manage: Callable[[], None],
        on_rows_changed: Callable[[], None] | None = None,
        display_mode: str = "auto",
        on_display_mode_changed: Callable[[str], None] | None = None,
        refresh_callback: Callable[..., None] | None = None,
    ):
        super().__init__(parent)
        self.poe_version = poe_version
        self.store = store
        self.league_getter = league_getter
        self.service = service
        self.value_cache = value_cache
        self.icon_cache = icon_cache
        self.on_manage = on_manage
        self.on_rows_changed = on_rows_changed or (lambda: None)
        self.on_display_mode_changed = on_display_mode_changed or (lambda _mode: None)
        self.refresh_callback = refresh_callback or self.refresh
        self.catalog = exchange_catalog_by_id(poe_version)
        self.row_widgets: list[QWidget] = []
        self._signals = _PanelSignals(self)
        self._signals.table_ready.connect(self._table_ready)
        self._signals.checked.connect(self._sync_checked)
        # A disk-cache hit can complete before the row has been attached to this
        # panel. Queue delivery so the label is discoverable when the icon is
        # applied, regardless of whether the Future completed synchronously.
        self._signals.icon_ready.connect(self._apply_icon, Qt.QueuedConnection)
        self._manual_check = False
        self._sync_in_progress = False
        self._collapsed = False
        self._display_mode = normalize_rate_row_display_mode(display_mode)
        self._visible_row_limit = MAX_VISIBLE_RATE_ROWS
        self._build_ui()
        self.render_rows()
        self.check_timer = QTimer(self)
        self.check_timer.setInterval(RATE_CHECK_INTERVAL_MSEC)
        self.check_timer.timeout.connect(self.refresh_callback)
        self.check_timer.start()

    def _build_ui(self) -> None:
        self.setStyleSheet(f"""
            QToolTip {{
                color: {POETORE_THEME.text};
                background-color: {POETORE_THEME.background};
                border: 1px solid #66706C;
                padding: 5px;
            }}
            QComboBox[rateHeaderControl="true"] {{
                color: {POETORE_THEME.text};
                background: #1A2220;
                border: 1px solid #46504D;
                border-radius: 5px;
                padding: 4px 24px 4px 8px;
            }}
            QComboBox[rateHeaderControl="true"]:hover,
            QComboBox[rateHeaderControl="true"]:focus {{
                border-color: {POETORE_THEME.accent};
            }}
            QComboBox[rateHeaderControl="true"] QAbstractItemView {{
                color: {POETORE_THEME.text};
                background: {POETORE_THEME.background};
                border: 1px solid #46504D;
                selection-color: {POETORE_THEME.background};
                selection-background-color: {POETORE_THEME.accent};
            }}
        """)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)
        title_row = QHBoxLayout()
        self.title_label = QLabel("カレンシー交換レート（0件）")
        self.title_label.setStyleSheet(
            f"color: {POETORE_THEME.accent}; font-size: 15px; font-weight: bold;"
        )
        self.title_label.setToolTip(OFFICIAL_DATA_TOOLTIP)
        title_row.addWidget(self.title_label)
        self.rate_list_combo = QComboBox()
        self.rate_list_combo.setProperty("rateHeaderControl", True)
        self.rate_list_combo.setAccessibleName("表示する交換レートリスト")
        self.rate_list_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.rate_list_combo.setMinimumContentsLength(7)
        self.rate_list_combo.setFixedHeight(32)
        self.rate_list_combo.setMaximumWidth(130)
        self.rate_list_combo.currentIndexChanged.connect(self._select_rate_list)
        self.manage_button = QPushButton("管理")
        self.manage_button.setAccessibleName("レート表示の管理を開く")
        self.manage_button.setToolTip("登録、削除、並べ替え")
        self.manage_button.clicked.connect(self.on_manage)
        title_row.addWidget(self.manage_button)
        title_row.addWidget(self.rate_list_combo)
        title_row.addStretch()
        self.display_mode_label = QLabel("表示:")
        self.display_mode_label.setObjectName("customRateDisplayModeLabel")
        self.display_mode_label.setStyleSheet(
            f"color: {POETORE_THEME.text}; font-size: 12px;"
        )
        self.display_mode_label.setToolTip(
            "自動はモニターの高さに合わせて表示件数を調整します"
        )
        title_row.addWidget(self.display_mode_label)
        self.display_mode_combo = QComboBox()
        self.display_mode_combo.setProperty("rateHeaderControl", True)
        self.display_mode_combo.setObjectName("customRateDisplayModeCombo")
        self.display_mode_combo.setAccessibleName("交換レート一覧の表示件数")
        self.display_mode_combo.setFixedHeight(32)
        self.display_mode_combo.setMinimumWidth(72)
        self.display_mode_combo.setToolTip(
            "一覧に同時表示する件数。画面に収まらない場合はスクロールします"
        )
        for mode, label in RATE_ROW_DISPLAY_MODES:
            self.display_mode_combo.addItem(label, mode)
        selected_index = self.display_mode_combo.findData(self._display_mode)
        self.display_mode_combo.setCurrentIndex(selected_index)
        self.display_mode_combo.currentIndexChanged.connect(
            lambda _index: self._display_mode_selected()
        )
        title_row.addWidget(self.display_mode_combo)
        self.collapse_button = QPushButton("一覧を隠す")
        self.collapse_button.setObjectName("customRateCollapseButton")
        self.collapse_button.setFixedHeight(32)
        self.collapse_button.setMinimumWidth(84)
        self.collapse_button.setFocusPolicy(Qt.NoFocus)
        self.collapse_button.setAccessibleName("交換レート一覧を折りたたむ")
        self.collapse_button.setToolTip("交換レート一覧を折りたたむ")
        self.collapse_button.clicked.connect(self._toggle_collapsed)
        title_row.addWidget(self.collapse_button)
        root.addLayout(title_row)

        self.card = QFrame()
        self.card.setObjectName("customExchangeRateCard")
        self.card.setStyleSheet(f"""
            QFrame#customExchangeRateCard {{
                background: {POETORE_THEME.panel}; border: 1px solid #343B3E;
                border-radius: 10px;
            }}
        """)
        self.rows_layout = QVBoxLayout(self.card)
        self.rows_layout.setContentsMargins(10, 8, 10, 8)
        self.rows_layout.setSpacing(4)
        self.rate_scroll = QScrollArea()
        self.rate_scroll.setObjectName("customExchangeRateScroll")
        self.rate_scroll.setWidgetResizable(True)
        self.rate_scroll.setFrameShape(QFrame.NoFrame)
        self.rate_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.rate_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.rate_scroll.setStyleSheet(
            "QScrollArea#customExchangeRateScroll {"
            " background: transparent; border: none; }"
            "QScrollArea#customExchangeRateScroll > QWidget > QWidget {"
            " background: transparent; }"
        )
        self.rate_scroll.setWidget(self.card)
        root.addWidget(self.rate_scroll)

        self.footer_widget = QWidget()
        footer = QHBoxLayout(self.footer_widget)
        footer.setContentsMargins(0, 0, 0, 0)
        self.status_label = QLabel("最新データを確認中…")
        self.status_label.setStyleSheet("color: #98A39F; font-size: 11px;")
        self.status_label.setWordWrap(True)
        self.status_label.setToolTip(OFFICIAL_DATA_TOOLTIP)
        footer.addWidget(self.status_label, 1)
        self.refresh_button = QPushButton("最新データ確認")
        self.refresh_button.setFocusPolicy(Qt.NoFocus)
        self.refresh_button.setToolTip(OFFICIAL_DATA_TOOLTIP)
        self.refresh_button.clicked.connect(
            lambda: self.refresh_callback(manual=True)
        )
        footer.addWidget(self.refresh_button)
        root.addWidget(self.footer_widget)

    def _display_mode_selected(self) -> None:
        mode = normalize_rate_row_display_mode(
            self.display_mode_combo.currentData()
        )
        if mode == self._display_mode:
            return
        self._display_mode = mode
        self.on_display_mode_changed(mode)
        self.on_rows_changed()

    def _toggle_collapsed(self) -> None:
        self._collapsed = not self._collapsed
        expanded = not self._collapsed
        self.rate_scroll.setVisible(expanded)
        self.collapse_button.setText("一覧を隠す" if expanded else "一覧を表示")
        action = "折りたたむ" if expanded else "展開"
        self.collapse_button.setAccessibleName(f"交換レート一覧を{action}")
        self.collapse_button.setToolTip(f"交換レート一覧を{action}")
        self.on_rows_changed()

    @property
    def is_collapsed(self) -> bool:
        return self._collapsed

    @property
    def max_visible_rows(self) -> int:
        return self._visible_row_limit

    @property
    def preferred_visible_rows(self) -> int:
        if self._display_mode == "auto":
            return MAX_RATE_PAIRS
        return int(self._display_mode)

    def set_visible_row_limit(self, value: int) -> None:
        value = max(1, min(MAX_RATE_PAIRS, int(value)))
        if value == self._visible_row_limit:
            return
        self._visible_row_limit = value
        self._fit_scroll_height()

    def _fit_scroll_height(self) -> None:
        widgets = [
            self.rows_layout.itemAt(index).widget()
            for index in range(self.rows_layout.count())
            if self.rows_layout.itemAt(index).widget() is not None
        ]
        if not widgets:
            return
        margins = self.rows_layout.contentsMargins()
        spacing = self.rows_layout.spacing()

        def content_height(items: list[QWidget]) -> int:
            return (
                margins.top()
                + margins.bottom()
                + sum(
                    max(
                        widget.minimumHeight(),
                        widget.minimumSizeHint().height(),
                        widget.sizeHint().height(),
                    )
                    for widget in items
                )
                + spacing * max(0, len(items) - 1)
            )

        full_height = content_height(widgets)
        self.card.setMinimumHeight(full_height)
        if len(self.row_widgets) <= self._visible_row_limit:
            visible_height = full_height
        else:
            visible_widgets = widgets[:self._visible_row_limit]
            visible_height = content_height(visible_widgets)
        self.rate_scroll.setFixedHeight(visible_height + 2)

    def _select_rate_list(self, _index: int) -> None:
        if self.store.select_list(self.poe_version, self.rate_list_combo.currentData()):
            self.render_rows()
            self.rate_scroll.verticalScrollBar().setValue(0)

    def render_rows(self) -> None:
        lists = self.store.lists(self.poe_version)
        active = self.store.active_list(self.poe_version)
        combo = self.rate_list_combo
        blocked = combo.blockSignals(True)
        if tuple((combo.itemData(i), combo.itemText(i)) for i in range(combo.count())) != lists:
            combo.clear()
            for key, name in lists:
                combo.addItem(name, key)
        combo.setCurrentIndex(combo.findData(active))
        combo.setToolTip(combo.currentText())
        combo.blockSignals(blocked)
        while self.rows_layout.count():
            child = self.rows_layout.takeAt(0)
            if child.widget() is not None:
                child.widget().hide()
                child.widget().deleteLater()
        self.row_widgets.clear()
        league = self.league_getter()
        pairs = self.store.pairs(self.poe_version)
        self.title_label.setText(f"カレンシー交換レート（{len(pairs)}件）")
        latest_cached_at = None
        for index, pair in enumerate(pairs):
            display_is_rate = False
            result = self.service.direct_pair(
                self.poe_version, league, pair.left_item_id, pair.right_item_id
            )
            if result.status == "available" and result.price is not None:
                display = format_display_rate(result.price)
                display_is_rate = True
                self.value_cache.put(
                    self.poe_version,
                    league,
                    pair.left_item_id,
                    pair.right_item_id,
                    result.price,
                    result.end_hour or 0,
                )
            elif result.status == "no_trades":
                display = "取引データなし"
            elif result.status == "unconfirmed":
                display = "価格未確定"
            else:
                cached = self.value_cache.get(
                    self.poe_version, league, pair.left_item_id, pair.right_item_id
                )
                if cached is not None:
                    display = format_display_rate(cached.price)
                    display_is_rate = True
                    latest_cached_at = max(latest_cached_at or 0, cached.confirmed_at)
                else:
                    display = (
                        "最新データ取得中…"
                        if self._sync_in_progress
                        else "最新データを取得できません"
                    )
            row = self._make_row(
                index,
                pair.left_item_id,
                pair.right_item_id,
                display,
                display_is_rate=display_is_rate,
            )
            self.rows_layout.addWidget(row)
            self.row_widgets.append(row)

        if len(pairs) < MAX_RATE_PAIRS:
            self.add_button = QPushButton("＋")
            self.add_button.setObjectName("customRateAddButton")
            self.add_button.setAccessibleName("表示する交換レートを追加")
            self.add_button.setToolTip("レート表示の管理を開く")
            self.add_button.setFixedHeight(30 if pairs else 54)
            self.add_button.setStyleSheet(
                "QPushButton { color: #68716E; background: transparent; "
                "border: 1px dashed #3A4245; font-size: 21px; }"
                f"QPushButton:hover, QPushButton:focus {{ color: {POETORE_THEME.accent}; "
                f"border-color: {POETORE_THEME.accent}; }}"
            )
            self.add_button.clicked.connect(self.on_manage)
            self.rows_layout.addWidget(self.add_button)
        else:
            self.add_button = None

        self._fit_scroll_height()

        state = self.service.sync_state(self.poe_version, league)
        if self._sync_in_progress:
            self.status_label.setText("最新データを確認中…")
        elif state.available:
            self.status_label.setText(
                f"{league} ・ 公式取引データ（1時間単位・自動取得）"
            )
        elif latest_cached_at is not None:
            age_hours = max(0, int((time.time() - latest_cached_at) // 3600))
            self.status_label.setText(f"最終確認 {age_hours}時間前")
        self.on_rows_changed()

    def _make_row(
        self,
        index: int,
        left_id: str,
        right_id: str,
        display: str,
        *,
        display_is_rate: bool,
    ) -> QWidget:
        row = QWidget()
        row.setObjectName(f"customRateRow{index}")
        layout = QHBoxLayout(row)
        layout.setContentsMargins(4, 3, 4, 3)
        layout.setSpacing(7)
        left_icon = self._icon_label(left_id, "left")
        layout.addWidget(left_icon)
        left_name = ElidedLabel(self.catalog[left_id].japanese_name)
        left_name.setObjectName(f"customRateLeftName{index}")
        left_name.setToolTip(left_name.text())
        left_name.setAccessibleName(left_name.text())
        left_name.setFixedWidth(125)
        left_name.setStyleSheet(
            f"color: {POETORE_THEME.accent}; font-size: 13px;"
        )
        layout.addWidget(left_name)
        value_text = f"1 ＝ {display}" if display_is_rate else display
        value = (
            DecimalAlignedRateLabel(value_text)
            if display_is_rate
            else QLabel(value_text)
        )
        value.setObjectName(f"customRateValue{index}")
        value.setAlignment(Qt.AlignCenter)
        value.setToolTip(value_text)
        value_font_size = 15 if display_is_rate else 12
        value.setStyleSheet(
            f"color: {POETORE_THEME.text}; font-size: {value_font_size}px; "
            "font-weight: bold;"
        )
        if isinstance(value, DecimalAlignedRateLabel):
            value.setMinimumWidth(value.minimum_rate_width())
        layout.addWidget(value, 1)
        right_icon = self._icon_label(right_id, "right")
        layout.addWidget(right_icon)
        right_name = ElidedLabel(self.catalog[right_id].japanese_name)
        right_name.setObjectName(f"customRateRightName{index}")
        right_name.setToolTip(right_name.text())
        right_name.setAccessibleName(right_name.text())
        right_name.setFixedWidth(88)
        right_name.setStyleSheet(
            f"color: {POETORE_THEME.accent}; font-size: 13px;"
        )
        layout.addWidget(right_name)
        delete = QPushButton()
        delete.setObjectName(f"customRateDelete{index}")
        delete.setIcon(self.style().standardIcon(QStyle.SP_TrashIcon))
        delete.setIconSize(QSize(17, 17))
        delete.setFixedSize(32, 32)
        delete.setToolTip("このレートを削除")
        delete.setAccessibleName("このレートを削除")
        delete.clicked.connect(lambda _checked=False, i=index: self._remove(i))
        layout.addWidget(delete)
        row.setMinimumHeight(
            delete.minimumHeight()
            + layout.contentsMargins().top()
            + layout.contentsMargins().bottom()
        )
        return row

    def _icon_label(self, item_id: str, side: str) -> QLabel:
        label = QLabel()
        label.setObjectName(f"customRateIcon-{side}-{item_id}")
        label.setFixedSize(28, 28)
        label.setToolTip(self.catalog[item_id].japanese_name)
        item = self.catalog[item_id]
        future = self.icon_cache.request(
            item.icon_kind, item.icon_url, item.icon_filename,
        )

        def completed(result_future, selected=item_id, selected_side=side):
            try:
                result = result_future.result()
            except Exception:  # noqa: BLE001  # cache worker contains failures
                return
            self._signals.icon_ready.emit(selected, selected_side, str(result.path))

        future.add_done_callback(completed)
        return label

    def _apply_icon(self, item_id: str, side: str, path: str) -> None:
        icon = QIcon(path)
        pixmap = icon.pixmap(QSize(28, 28))
        for label in self.findChildren(QLabel, f"customRateIcon-{side}-{item_id}"):
            label.setPixmap(pixmap)

    def _remove(self, index: int) -> None:
        self.store.remove(self.poe_version, index)
        self.render_rows()

    def refresh(self, *, manual: bool = False) -> None:
        self._manual_check = self._manual_check or manual
        self._sync_in_progress = True
        self.status_label.setText("最新データを確認中…")
        self.status_label.setToolTip(OFFICIAL_DATA_TOOLTIP)
        self.refresh_button.setEnabled(False)
        self.render_rows()
        league = self.league_getter()
        self.service.queue_sync(
            self.poe_version,
            league,
            on_complete=lambda _result: self._signals.table_ready.emit(),
            on_checked=lambda result: self._signals.checked.emit(result),
        )

    def _table_ready(self) -> None:
        self.render_rows()

    def _sync_checked(self, result) -> None:
        self._sync_in_progress = False
        self.refresh_button.setEnabled(True)
        manual = self._manual_check
        self._manual_check = False
        self.render_rows()
        if result.status == "updated":
            self.status_label.setText("最新の公式データへ更新しました")
            self.status_label.setToolTip(OFFICIAL_DATA_TOOLTIP)
        elif result.status == "no_market_data":
            message = sync_result_message(result)
            self.status_label.setText(message)
            self.status_label.setToolTip(message)
        elif result.status == "no_new_data" and manual:
            self.status_label.setText("新しい公式データはまだありません")
            self.status_label.setToolTip(OFFICIAL_DATA_TOOLTIP)
        elif result.status == "failed":
            has_cached = any(
                self.value_cache.get(
                    self.poe_version,
                    self.league_getter(),
                    pair.left_item_id,
                    pair.right_item_id,
                ) is not None
                for pair in self.store.pairs(self.poe_version)
            )
            message = sync_result_message(result)
            if has_cached:
                message += "／保存済みレートを表示中"
            self.status_label.setText(message)
            self.status_label.setToolTip(message)

    def available_item_ids(self) -> frozenset[str]:
        return self.service.exchange_item_ids(
            self.poe_version, self.league_getter()
        )

    def league_changed(self) -> None:
        self.render_rows()

    def stop(self) -> None:
        self.check_timer.stop()
