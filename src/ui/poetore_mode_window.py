"""ぽえとれモードの軽量メイン画面。"""

import json
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, QPointF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QAction,
    QColor,
    QIcon,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
)
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QStyle,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from src.poetore.exchange_icon_cache import ExchangeIconCache
from src.poetore.exchange_rate_cache import ExchangeRateValueCache
from src.poetore.exchange_rate_settings import (
    MAX_RATE_PAIRS,
    ExchangeRatePairStore,
    ensure_rate_pair_config,
)
from src.ui.app_theme import POETORE_THEME
from src.ui.custom_command_settings import (
    custom_command_hotkeys,
    normalized_custom_commands,
)
from src.ui.toolbar_icons import vendor_presets_icon
from src.ui.window_flags import (
    TopmostModeController,
    _with_optional_always_on_top,
)
from src.update.qt_controller import UpdateController
from src.update.release_client import parse_version
from src.utils.chat_command import send_chat_command
from src.utils.config_manager import ConfigManager
from src.utils.feature_support import (
    DEFAULT_POETORE_CAPTURE_CHAT, POETORE_CAPTURE_CHAT, POETORE_CLOSE_CHAT,
    MAP_CHECK,
    POETORE,
    is_feature_hotkey_supported,
    is_feature_supported,
)
from src.utils.global_hotkeys import (
    ForegroundSuppressedHotkeyService,
    GlobalHotkeyService,
    find_duplicate_hotkeys,
    is_hotkey_action_allowed,
    suppressed_hotkeys_supported,
)
from src.utils.log_path_detector import fill_missing_client_log_paths
from src.utils.poe_version_data import POE1, POE2
from src.utils.stash_tab_scroll import StashTabScrollController
from src.utils.window_focus import (
    get_foreground_window,
    get_next_visible_window_after,
)
from src.version import APP_VERSION

POETORE_ACCENT = POETORE_THEME.accent
POETORE_TEXT = POETORE_THEME.text
UPDATE_CHECK_INTERVAL_MS = 60 * 60 * 1000
POETORE_BASE_WIDTH = 600


def _icon_canvas():
    scale = 2
    pixmap = QPixmap(24 * scale, 24 * scale)
    pixmap.setDevicePixelRatio(scale)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    return pixmap, painter


def _finish_icon(pixmap, painter) -> QIcon:
    painter.end()
    return QIcon(pixmap)


def _memo_icon() -> QIcon:
    """Return a compact note page with a folded corner."""
    pixmap, painter = _icon_canvas()
    accent = QColor(POETORE_ACCENT)
    dark = QColor("#15201D")
    page = QPainterPath(QPointF(5.0, 2.8))
    page.lineTo(15.8, 2.8)
    page.lineTo(20.0, 7.0)
    page.lineTo(20.0, 21.0)
    page.lineTo(5.0, 21.0)
    page.closeSubpath()
    painter.setPen(QPen(accent, 1.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.setBrush(QColor(32, 72, 62))
    painter.drawPath(page)
    painter.drawLine(QPointF(15.8, 3.1), QPointF(15.8, 7.0))
    painter.drawLine(QPointF(15.8, 7.0), QPointF(19.7, 7.0))
    painter.setPen(QPen(dark, 1.5, Qt.SolidLine, Qt.RoundCap))
    painter.drawLine(QPointF(8.0, 10.0), QPointF(16.8, 10.0))
    painter.drawLine(QPointF(8.0, 14.0), QPointF(16.8, 14.0))
    painter.drawLine(QPointF(8.0, 18.0), QPointF(14.0, 18.0))
    return _finish_icon(pixmap, painter)


def _heist_curio_icon() -> QIcon:
    """Return the approved mint Heist settings icon."""
    path = (
        Path(__file__).resolve().parents[2]
        / "assets"
        / "icons"
        / "heist_curio_settings.png"
    )
    return QIcon(str(path))


def _expedition_icon() -> QIcon:
    """Return the three-armed Expedition spiral emblem."""
    pixmap, painter = _icon_canvas()
    accent = QColor(POETORE_ACCENT)
    dark = QColor("#15201D")

    # Match the in-game emblem: two curls above and one curl below.
    painter.translate(0.0, 24.0)
    painter.scale(1.0, -1.0)

    arm = QPainterPath(QPointF(12.0, 11.2))
    arm.cubicTo(QPointF(10.9, 10.2), QPointF(9.7, 9.1), QPointF(9.3, 7.5))
    arm.cubicTo(QPointF(8.9, 5.9), QPointF(9.6, 4.2), QPointF(11.1, 3.4))
    arm.cubicTo(QPointF(12.6, 2.5), QPointF(14.4, 3.0), QPointF(15.2, 4.5))
    arm.cubicTo(QPointF(15.8, 5.9), QPointF(15.2, 7.5), QPointF(13.8, 7.9))
    arm.cubicTo(QPointF(12.5, 8.3), QPointF(11.3, 7.3), QPointF(11.5, 6.1))
    arm.cubicTo(QPointF(11.7, 5.2), QPointF(12.8, 4.7), QPointF(13.5, 5.3))
    arm.cubicTo(QPointF(14.1, 5.7), QPointF(13.7, 6.6), QPointF(13.0, 6.6))

    for angle in (0, 120, 240):
        painter.save()
        painter.translate(12.0, 12.0)
        painter.rotate(angle)
        painter.translate(-12.0, -12.0)
        painter.setPen(
            QPen(dark, 1.7, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        )
        painter.drawPath(arm)
        painter.setPen(
            QPen(accent, 1.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        )
        painter.drawPath(arm)
        painter.restore()

    painter.setPen(QPen(dark, 0.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.setBrush(accent)
    painter.drawEllipse(QPointF(12.0, 12.0), 1.5, 1.5)
    return _finish_icon(pixmap, painter)


def _abyss_desecration_icon() -> QIcon:
    """Return the approved green stone-and-concentric-eye Abyss emblem."""
    pixmap, painter = _icon_canvas()
    accent = QColor(POETORE_ACCENT)
    stone = QColor("#34423F")
    edge = QColor("#82918B")
    dark = QColor("#121A18")
    slab = QPolygonF([
        QPointF(4.0, 2.3), QPointF(19.7, 2.8), QPointF(21.8, 5.2),
        QPointF(21.2, 19.7), QPointF(18.8, 21.8), QPointF(4.5, 21.1),
        QPointF(2.4, 18.5), QPointF(2.9, 5.0),
    ])
    painter.setPen(QPen(edge, 1.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.setBrush(stone)
    painter.drawPolygon(slab)
    painter.setPen(QPen(dark, 0.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    for points in (
        ((4.1, 6.0), (6.1, 6.8), (5.0, 8.2)),
        ((17.8, 4.5), (16.8, 6.2), (19.1, 7.0)),
        ((4.0, 16.8), (6.0, 16.1), (5.5, 19.0)),
        ((18.9, 15.7), (17.1, 17.0), (18.3, 19.3)),
    ):
        path = QPainterPath(QPointF(*points[0]))
        path.lineTo(QPointF(*points[1]))
        path.lineTo(QPointF(*points[2]))
        painter.drawPath(path)
    center = QPointF(12.0, 12.0)
    painter.setPen(QPen(dark, 2.8, Qt.SolidLine, Qt.RoundCap))
    for angle in range(0, 360, 45):
        painter.save()
        painter.translate(center)
        painter.rotate(angle)
        painter.drawLine(QPointF(0.0, -8.1), QPointF(0.0, -6.4))
        painter.restore()
    painter.setPen(QPen(accent.darker(155), 1.5))
    painter.setBrush(QColor("#1B2523"))
    painter.drawEllipse(center, 7.0, 7.0)
    painter.setPen(QPen(edge, 1.1))
    painter.setBrush(QColor("#26312F"))
    painter.drawEllipse(center, 4.7, 4.7)
    painter.setPen(QPen(QColor("#161817"), 1.1))
    painter.setBrush(QColor("#0C100F"))
    painter.drawEllipse(center, 2.7, 2.7)
    painter.setPen(QPen(QColor("#A8F5E1"), 0.9))
    painter.setBrush(accent)
    painter.drawEllipse(center, 1.45, 1.45)
    return _finish_icon(pixmap, painter)


def _image_manager_icon() -> QIcon:
    """Return stacked picture cards to convey image management."""
    pixmap, painter = _icon_canvas()
    accent = QColor(POETORE_ACCENT)
    painter.setPen(QPen(QColor(61, 143, 123), 1.3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.setBrush(QColor(24, 49, 43))
    painter.drawRoundedRect(2.8, 3.2, 15.5, 14.5, 2.0, 2.0)
    painter.setPen(QPen(accent, 1.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.setBrush(QColor(32, 72, 62))
    painter.drawRoundedRect(5.5, 6.0, 15.5, 14.5, 2.0, 2.0)
    painter.setBrush(accent)
    painter.setPen(Qt.NoPen)
    painter.drawEllipse(QPointF(16.4, 10.4), 1.7, 1.7)
    mountain = QPainterPath(QPointF(7.4, 18.4))
    mountain.lineTo(11.5, 13.2)
    mountain.lineTo(14.2, 16.1)
    mountain.lineTo(16.1, 14.3)
    mountain.lineTo(19.2, 18.4)
    mountain.closeSubpath()
    painter.setBrush(QColor(52, 166, 137))
    painter.drawPath(mountain)
    return _finish_icon(pixmap, painter)


def _draw_gear(
    painter,
    center: QPointF,
    radius=3.5,
    tooth_length=1.6,
    stroke_color=None,
    fill_color=None,
):
    dark = QColor("#15201D")
    stroke = QColor(stroke_color) if stroke_color else dark
    fill = QColor(fill_color) if fill_color else QColor(POETORE_ACCENT)
    cx, cy = center.x(), center.y()
    painter.setPen(QPen(stroke, 2.6, Qt.SolidLine, Qt.RoundCap))
    diagonal = tooth_length * 0.72
    for start, end in (
        ((cx, cy - radius - tooth_length), (cx, cy - radius)),
        ((cx, cy + radius), (cx, cy + radius + tooth_length)),
        ((cx - radius - tooth_length, cy), (cx - radius, cy)),
        ((cx + radius, cy), (cx + radius + tooth_length, cy)),
        ((cx - radius - diagonal, cy - radius - diagonal), (cx - radius * 0.72, cy - radius * 0.72)),
        ((cx + radius * 0.72, cy + radius * 0.72), (cx + radius + diagonal, cy + radius + diagonal)),
        ((cx - radius - diagonal, cy + radius + diagonal), (cx - radius * 0.72, cy + radius * 0.72)),
        ((cx + radius * 0.72, cy - radius * 0.72), (cx + radius + diagonal, cy - radius - diagonal)),
    ):
        painter.drawLine(QPointF(*start), QPointF(*end))
    painter.setPen(QPen(stroke, 1.2))
    painter.setBrush(fill)
    painter.drawEllipse(center, radius, radius)
    painter.setBrush(dark)
    painter.drawEllipse(center, radius * 0.36, radius * 0.36)


def _settings_icon() -> QIcon:
    """Return a standalone gear matching the map-management overlay."""
    pixmap, painter = _icon_canvas()
    _draw_gear(
        painter,
        QPointF(12.0, 12.0),
        radius=5.5,
        tooth_length=2.4,
        stroke_color=POETORE_ACCENT,
        fill_color="#20483E",
    )
    return _finish_icon(pixmap, painter)


def _map_mod_manager_icon() -> QIcon:
    """Return a compact folded-map icon with a settings gear overlay."""
    pixmap, painter = _icon_canvas()

    map_path = QPainterPath(QPointF(2.5, 4.5))
    map_path.lineTo(8.5, 2.5)
    map_path.lineTo(14.5, 4.5)
    map_path.lineTo(20.5, 2.5)
    map_path.lineTo(20.5, 16.5)
    map_path.lineTo(14.5, 18.5)
    map_path.lineTo(8.5, 16.5)
    map_path.lineTo(2.5, 18.5)
    map_path.closeSubpath()
    painter.setPen(QPen(QColor(POETORE_ACCENT), 1.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.setBrush(QColor(32, 72, 62))
    painter.drawPath(map_path)
    painter.drawLine(QPointF(8.5, 2.8), QPointF(8.5, 16.2))
    painter.drawLine(QPointF(14.5, 4.8), QPointF(14.5, 18.0))

    _draw_gear(painter, QPointF(17.5, 17.0))
    return _finish_icon(pixmap, painter)


class _LeagueSignals(QObject):
    ready = Signal(str, bool)
    failed = Signal(str)


class _PoetoreModeTitleBar(QWidget):
    """ぽえなび本体と同じ構成のドラッグ可能なタイトルバー。"""

    def __init__(self, window):
        super().__init__(window)
        self._window = window
        self._drag_offset = None
        self.setObjectName("poetoreModeTitleBar")
        self.setFixedHeight(38)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(5, 10, 10, 0)
        layout.setSpacing(0)
        layout.addStretch()

        button_style = f"""
            QPushButton {{
                background: transparent;
                color: {POETORE_TEXT};
                border: none;
                font-size: 14px;
                font-weight: bold;
                padding: 2px 8px;
            }}
            QPushButton:hover {{
                background: rgba(101, 255, 202, 0.20);
                border-radius: 3px;
            }}
        """
        close_style = f"""
            QPushButton {{
                background: transparent;
                color: {POETORE_TEXT};
                border: none;
                font-size: 14px;
                font-weight: bold;
                padding: 2px 8px;
            }}
            QPushButton:hover {{
                background: rgba(255, 60, 60, 0.8);
                border-radius: 3px;
                color: #ffffff;
            }}
        """

        self.minimize_button = QPushButton("─")
        self.minimize_button.setObjectName("poetoreMinimizeButton")
        self.minimize_button.setFocusPolicy(Qt.NoFocus)
        self.minimize_button.setFixedSize(30, 22)
        self.minimize_button.setStyleSheet(button_style)
        self.minimize_button.setToolTip("最小化")
        self.minimize_button.clicked.connect(window.minimize_window)
        layout.addWidget(self.minimize_button)

        self.close_button = QPushButton("✕")
        self.close_button.setObjectName("poetoreCloseButton")
        self.close_button.setFocusPolicy(Qt.NoFocus)
        self.close_button.setFixedSize(30, 22)
        self.close_button.setStyleSheet(close_style)
        self.close_button.setToolTip("閉じる")
        self.close_button.clicked.connect(window.close)
        layout.addWidget(self.close_button)

    def mousePressEvent(self, event):
        if (
            event.button() == Qt.LeftButton
            and not self._window.config.get("window_locked", False)
        ):
            self._drag_offset = (
                event.globalPosition().toPoint()
                - self._window.frameGeometry().topLeft()
            )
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
        self._drag_offset = None
        super().mouseReleaseEvent(event)


class PoetoreModeWindow(QMainWindow):
    MODE_ACTION_DEFAULTS = {
        "exit": "F5",
        "search_string_test": "F4",
        "monastery": "F12",
        "poetore_capture": "alt+d",
        POETORE_CAPTURE_CHAT: DEFAULT_POETORE_CAPTURE_CHAT,
        "poetore_auto_hide": "ctrl+d",
        "expedition_reward_ocr": "alt+e",
        "desecration_tier_ocr": "alt+r",
        "heist_curio_ocr": "alt+e",
        "map_check": "alt+f",
        "cheat_sheets_toggle": "shift+space",
    }

    def __init__(self):
        super().__init__()
        self.config = ConfigManager.load_config()
        if fill_missing_client_log_paths(self.config):
            ConfigManager.save_config(self.config)
        ensure_rate_pair_config(self.config)
        poe_version = self.config.get("poe_version", POE1)
        self.poe_version = poe_version
        if not is_feature_supported(POETORE, poe_version):
            raise RuntimeError("PoE2版ぽえとれは現在テスト中です")
        self._cheat_sheet_overlay = None
        self._map_check_window = None
        self._memo_dialog = None
        self._search_preset_dialog = None
        self._search_string_test_dialog = None
        self._expedition_reward_controller = None
        self._desecration_tier_controller = None
        self._heist_curio_controller = None
        self._ndlocr_pack_controller = None
        self._screen_reading_coordinator = None
        self._rate_pair_store = ExchangeRatePairStore(
            self.config, ConfigManager.save_config,
        )
        self._rate_icon_cache = ExchangeIconCache()
        self._rate_value_cache = ExchangeRateValueCache()
        self._resolved_rate_league = self._initial_currency_rate_league()
        self._league_request_running = False
        self._league_signals = _LeagueSignals(self)
        self._league_signals.ready.connect(self._queue_rate_sync)
        self._league_signals.failed.connect(self._show_rate_error)

        self.setWindowTitle("ぽえとれ")
        self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setMinimumSize(500, 300)
        self.resize(POETORE_BASE_WIDTH, 360)
        self._build_ui()
        self.setMinimumWidth(
            max(POETORE_BASE_WIDTH, self.centralWidget().sizeHint().width())
        )
        self.resize(self.minimumWidth(), 360)
        self._background_update_controller = UpdateController(self)
        self._background_update_controller.check_finished.connect(
            self._handle_background_update_result
        )
        self._background_update_controller.check_failed.connect(
            self._handle_background_update_failure
        )
        self._update_check_timer = QTimer(self)
        self._update_check_timer.setInterval(UPDATE_CHECK_INTERVAL_MS)
        self._update_check_timer.timeout.connect(
            self._check_for_updates_in_background
        )
        self._sync_update_button_from_config()
        self._update_check_timer.start()
        self._hideout_notification = None
        self.focus_button.setText("隠れ家滞在通知\nOFF")
        self._apply_rate_panel_height()
        self._build_tray_icon()
        self._topmost_controller = TopmostModeController(self)
        self._apply_window_settings()
        QTimer.singleShot(0, self._apply_startup_position)

        self.stash_tab_scroll = StashTabScrollController(
            enabled=self.config.get("stash_tab_scroll_enabled", True)
        )
        self.stash_tab_scroll.start()
        self._start_hotkeys()
        if sys.platform == "win32" and self._screen_reading_enabled():
            if self._expedition_ready():
                self._ensure_expedition_reward_controller().warm_up()
            if self._desecration_ready():
                self._ensure_desecration_tier_controller().warm_up()
        if sys.platform == "win32" and self._heist_curio_enabled():
            self._ensure_heist_curio_controller().warm_up()

        QTimer.singleShot(0, self.refresh_currency_rate)
        self._prepare_poetore_window(prewarm=False)
        self._apply_obs_streaming_mode()

    def showEvent(self, event):
        super().showEvent(event)
        controller = getattr(self, "_topmost_controller", None)
        if controller is not None:
            controller.configure()
        if getattr(self, "_metadata_prewarm_scheduled", False):
            return
        self._metadata_prewarm_scheduled = True
        QTimer.singleShot(250, self, self._start_metadata_prewarm)

    def _start_metadata_prewarm(self):
        if getattr(self, "_closed_for_shutdown", False):
            return
        from src.poetore.prewarm import start_search_metadata_prewarm

        start_search_metadata_prewarm(self.poe_version)

    @staticmethod
    def _asset_path(filename):
        return Path(__file__).resolve().parents[2] / "assets" / "icons" / filename

    @staticmethod
    def _app_asset_path(filename):
        return Path(__file__).resolve().parents[2] / "assets" / "app" / filename

    def _build_tray_icon(self):
        icon = QIcon(str(self._app_asset_path("icon2.ico")))
        if icon.isNull():
            icon = self.style().standardIcon(QStyle.SP_ComputerIcon)
        self.setWindowIcon(icon)

        self.tray_icon = QSystemTrayIcon(icon, self)
        self.tray_icon.setToolTip("ぽえとれ")
        self.tray_icon.activated.connect(self._handle_tray_activation)

        menu = QMenu(self)
        self.tray_show_action = QAction("ぽえとれを表示", menu)
        self.tray_show_action.triggered.connect(self.restore_from_tray)
        menu.addAction(self.tray_show_action)
        self.tray_settings_action = QAction("設定", menu)
        self.tray_settings_action.triggered.connect(self.open_settings_from_tray)
        menu.addAction(self.tray_settings_action)
        menu.addSeparator()
        self.tray_exit_action = QAction("終了", menu)
        self.tray_exit_action.triggered.connect(self.quit_from_tray)
        menu.addAction(self.tray_exit_action)
        self.tray_icon.setContextMenu(menu)
        self._tray_notification_shown = False

    def minimize_window(self):
        """本体をWindows標準のタスクバー最小化状態にする。"""
        self.showMinimized()

    def restore_from_tray(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()
        self.tray_icon.hide()

    def open_settings_from_tray(self):
        self.restore_from_tray()
        QTimer.singleShot(0, self.open_settings)

    def quit_from_tray(self):
        self.close()
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def _handle_tray_activation(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.restore_from_tray()

    def _build_ui(self):
        self.rate_quote_currency = (
            "exalted" if self.poe_version == POE2 else "chaos"
        )
        self.rate_quote_label = self.rate_quote_currency.title()
        central = QWidget()
        central.setObjectName("poetoreModeRoot")
        central.setStyleSheet(f"""
            QWidget#poetoreModeRoot {{
                background: {POETORE_THEME.background};
                color: {POETORE_TEXT};
                border: 1px solid #343B3E;
                border-radius: 10px;
            }}
            QWidget#poetoreModeTitleBar {{ border: none; background: transparent; }}
            QFrame#rateCard {{
                background: {POETORE_THEME.panel};
                border: 1px solid #343B3E;
                border-radius: 10px;
            }}
            QPushButton {{
                background: #1A1F21;
                color: {POETORE_TEXT};
                border: 1px solid #3A4245;
                border-radius: 7px;
                padding: 7px 12px;
                font-weight: bold;
            }}
            QPushButton:hover {{ background: #25332F; border-color: {POETORE_ACCENT}; }}
            QPushButton:pressed {{ background: #276B5A; }}
            QPushButton#poetoreFocusButton[focusActive="true"] {{
                background: #204C40;
                border-color: {POETORE_ACCENT};
                color: {POETORE_TEXT};
            }}
            QPushButton#poetoreFocusButton {{
                padding: 0;
                font-size: 11px;
                text-align: center;
            }}
            QPushButton#poetoreUpdateButton {{
                background: #5B4018;
                color: #FFE7B3;
                border: 1px solid #D99A35;
                border-radius: 7px;
                padding: 7px 12px;
                font-size: 13px;
                font-weight: bold;
            }}
            QPushButton#poetoreUpdateButton:hover {{
                background: #72521F;
                border-color: #F2B84B;
                color: #FFF4D8;
            }}
            QPushButton#poetoreUpdateButton:pressed {{
                background: #473111;
            }}
        """)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.title_bar = _PoetoreModeTitleBar(self)
        root.addWidget(self.title_bar)

        body = QWidget()
        body.setObjectName("poetoreModeBody")
        body.setStyleSheet("QWidget#poetoreModeBody { border: none; background: transparent; }")
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(24, 2, 24, 12)
        body_layout.setSpacing(7)

        header = QHBoxLayout()
        header.setSpacing(3)
        title_box_widget = QWidget(body)
        title_box = QVBoxLayout(title_box_widget)
        title_box.setContentsMargins(0, 0, 0, 0)
        title_box.setSpacing(1)
        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(6)
        title_style = (
            f"color: {POETORE_ACCENT}; font-size: 26px; font-weight: bold;"
        )
        self.title_label = QLabel("ぽえとれ")
        self.title_label.setStyleSheet(title_style)
        mode_name = "PoE2" if self.poe_version == POE2 else "PoE1"
        self.mode_label = QLabel(f"（{mode_name}）")
        self.mode_label.setStyleSheet(
            f"color: {POETORE_ACCENT}; font-size: 22px; font-weight: bold;"
        )
        self.mode_label.setMinimumWidth(self.mode_label.sizeHint().width())
        title_row.addWidget(self.title_label)
        title_row.addWidget(self.mode_label)
        subtitle = QLabel("価格チェック・トレード支援")
        subtitle.setStyleSheet(
            f"color: {POETORE_THEME.muted_text}; font-size: 12px;"
        )
        title_box.addLayout(title_row)
        title_box.addWidget(subtitle)

        self.focus_button = QPushButton("隠れ家滞在通知\nOFF")
        self.focus_button.setObjectName("poetoreFocusButton")
        self.focus_button.setFocusPolicy(Qt.NoFocus)
        self.focus_button.setToolTip("隠れ家滞在通知の集中モードを切り替える")
        self.focus_button.setFixedSize(108, 35)
        self.focus_button.clicked.connect(self.toggle_focus_mode)

        self.memo_button = self._header_button("", "共通メモを開く")
        self.memo_button.setIcon(_memo_icon())
        self.memo_button.setIconSize(QSize(24, 24))
        self.search_presets_button = self._header_button(
            "", "検索プリセット（装備・ウェイストーン・石板）"
        )
        self.search_presets_button.setIcon(vendor_presets_icon(
            accent_color=POETORE_ACCENT,
            panel_color="#20483E",
            dark_color="#15201D",
        ))
        self.search_presets_button.setIconSize(QSize(24, 24))
        self.heist_settings_button = self._header_button(
            "", "ハイスト報酬OCR設定を開く"
        )
        self.heist_settings_button.setIcon(_heist_curio_icon())
        self.heist_settings_button.setIconSize(QSize(24, 24))
        self.heist_settings_button.setVisible(self.poe_version == POE1)
        self.expedition_settings_button = self._header_button(
            "", "エクスペ報酬チェック設定を開く"
        )
        self.expedition_settings_button.setIcon(_expedition_icon())
        self.expedition_settings_button.setIconSize(QSize(24, 24))
        self.expedition_settings_button.setVisible(self.poe_version == POE2)
        self.desecration_settings_button = self._header_button(
            "", "アビス冒涜Modティアチェック設定を開く"
        )
        self.desecration_settings_button.setIcon(_abyss_desecration_icon())
        self.desecration_settings_button.setIconSize(QSize(24, 24))
        self.desecration_settings_button.setVisible(self.poe_version == POE2)
        self.cheat_sheets_button = self._header_button(
            "", "Cheat sheetsの画像を登録・管理"
        )
        self.cheat_sheets_button.setIcon(_image_manager_icon())
        self.cheat_sheets_button.setIconSize(QSize(24, 24))
        self.map_mods_button = self._header_button("", "Map Modを登録・管理")
        self.map_mods_button.setIcon(_map_mod_manager_icon())
        self.map_mods_button.setIconSize(QSize(24, 24))
        self.map_mods_button.setVisible(
            is_feature_supported(MAP_CHECK, self.poe_version)
        )
        self.settings_button = self._header_button("", "設定画面を開く")
        self.settings_button.setIcon(_settings_icon())
        self.settings_button.setIconSize(QSize(24, 24))
        self.memo_button.clicked.connect(self.open_memo)
        self.search_presets_button.clicked.connect(self.open_search_preset_manager)
        self.heist_settings_button.clicked.connect(self.open_heist_settings)
        self.expedition_settings_button.clicked.connect(
            self.open_expedition_settings
        )
        self.desecration_settings_button.clicked.connect(
            self.open_desecration_settings
        )
        self.map_mods_button.clicked.connect(self.open_map_mod_manager)
        self.cheat_sheets_button.clicked.connect(self.open_cheat_sheet_manager)
        self.settings_button.clicked.connect(self.open_settings)
        version_settings_buttons = (
            (self.heist_settings_button,)
            if self.poe_version == POE1
            else (self.expedition_settings_button, self.desecration_settings_button)
        )
        hidden_version_buttons = (
            (self.expedition_settings_button, self.desecration_settings_button)
            if self.poe_version == POE1
            else (self.heist_settings_button,)
        )
        self.header_action_buttons = (
            self.memo_button,
            self.search_presets_button,
            *version_settings_buttons,
            *hidden_version_buttons,
            self.map_mods_button,
            self.cheat_sheets_button,
            self.settings_button,
        )
        header.addWidget(title_box_widget)
        header.addStretch()
        header.addWidget(self.focus_button)
        for button in self.header_action_buttons:
            header.addWidget(button)
        body_layout.addLayout(header)

        self.focus_message_label = QLabel("")
        self.focus_message_label.setObjectName("focusMessageLabel")
        self.focus_message_label.setStyleSheet(
            f"color: {POETORE_ACCENT}; font-size: 12px;"
        )
        self.focus_message_label.setWordWrap(True)
        self.focus_message_label.hide()
        body_layout.addWidget(self.focus_message_label)

        from src.poetore.official_exchange import (
            default_official_exchange_shadow_service,
        )
        from src.ui.custom_exchange_rate_panel import CustomExchangeRatePanel

        poetore_config = self.config.get("poetore")
        if not isinstance(poetore_config, dict):
            poetore_config = {}

        self.rate_panel = CustomExchangeRatePanel(
            body,
            poe_version=self.poe_version,
            store=self._rate_pair_store,
            league_getter=lambda: self._resolved_rate_league,
            service=default_official_exchange_shadow_service,
            value_cache=self._rate_value_cache,
            icon_cache=self._rate_icon_cache,
            on_manage=self.open_exchange_rate_management,
            on_rows_changed=self._apply_rate_panel_height,
            display_mode=poetore_config.get(
                "exchange_rate_display_rows", "auto"
            ),
            on_display_mode_changed=self._save_rate_display_mode,
            refresh_callback=self.refresh_currency_rate,
        )
        self.rate_status = self.rate_panel.status_label
        self.rate_refresh_button = self.rate_panel.refresh_button
        self.divine_rate_value = self.rate_panel.findChild(QLabel, "customRateValue0")

        self.capture_hint = QLabel()
        self.capture_hint.setObjectName("poetoreCaptureHint")
        self.capture_hint.setAlignment(Qt.AlignLeft)
        self.capture_hint.setWordWrap(True)
        self.capture_hint.setStyleSheet(
            f"color: {POETORE_TEXT}; font-size: 12px; padding: 6px 8px;"
            " background: #1a2220; border-radius: 5px;"
        )
        body_layout.addWidget(self.capture_hint)
        body_layout.addWidget(self.rate_panel)
        body_layout.addStretch()

        self.update_button = QPushButton()
        self.update_button.setObjectName("poetoreUpdateButton")
        self.update_button.setFocusPolicy(Qt.NoFocus)
        self.update_button.setMinimumHeight(40)
        self.update_button.setToolTip(
            "新しいバージョンの内容を確認してアップデートする"
        )
        self.update_button.clicked.connect(self._check_for_updates)
        self.update_button.hide()
        body_layout.addWidget(self.update_button)
        root.addWidget(body, 1)
        self.setCentralWidget(central)
        self._update_capture_hint()

    def _apply_window_settings(self):
        self.setWindowOpacity(
            max(0.05, min(1.0, int(self.config.get("window_opacity", 100)) / 100))
        )
        flags = _with_optional_always_on_top(
            Qt.Window | Qt.FramelessWindowHint,
            self,
        )
        was_visible = self.isVisible()
        self.setWindowFlags(flags)
        if was_visible:
            self.show()
        controller = getattr(self, "_topmost_controller", None)
        if controller is not None:
            controller.configure()
        if self._memo_dialog is not None:
            self._memo_dialog.apply_opacity(
                self.config.get("window_opacity", 100),
                self.config.get("text_opacity", 100),
            )

    def _apply_startup_position(self):
        if not self.config.get("snap_to_right_edge", False):
            return
        screens = QApplication.screens()
        if not screens:
            return
        index = int(self.config.get("display_monitor", 0))
        screen = screens[index] if 0 <= index < len(screens) else screens[0]
        available = screen.availableGeometry()
        self.move(available.right() - self.width() + 1, available.top())

    def _header_button(self, text, tooltip):
        button = QPushButton(text)
        button.setFocusPolicy(Qt.NoFocus)
        button.setToolTip(tooltip)
        button.setFixedSize(35, 35)
        return button

    def toggle_focus_mode(self):
        self._ensure_hideout_notification().toggle()

    def _ensure_hideout_notification(self):
        if self._hideout_notification is not None:
            return self._hideout_notification
        from src.poetore.hideout_notification_controller import (
            HideoutNotificationController,
        )

        controller = HideoutNotificationController(
            self.config, self.poe_version, ConfigManager.save_config, self
        )
        controller.display_changed.connect(self.focus_button.setText)
        controller.focus_changed.connect(self._update_focus_button_state)
        controller.flash_requested.connect(self._flash_focus_button)
        controller.message_requested.connect(self._handle_focus_message)
        self._hideout_notification = controller
        return controller

    def _update_focus_button_state(self, active):
        self.focus_button.setProperty("focusActive", bool(active))
        self.focus_button.style().unpolish(self.focus_button)
        self.focus_button.style().polish(self.focus_button)

    def _flash_focus_button(self):
        self.focus_button.setStyleSheet(
            f"background: {POETORE_ACCENT}; color: #101614;"
        )
        QTimer.singleShot(1800, lambda: self.focus_button.setStyleSheet(""))

    def _handle_focus_message(self, kind, text):
        if kind == "log_missing":
            answer = QMessageBox.question(
                self,
                "隠れ家滞在通知",
                f"{text}\n\n設定画面を開きますか？",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.Yes,
            )
            if answer == QMessageBox.Yes:
                QTimer.singleShot(0, self.open_settings)
            return
        if kind == "poe_not_running":
            QMessageBox.information(self, "隠れ家滞在通知", text)
            return
        self.focus_message_label.setText(text)
        self.focus_message_label.show()
        QTimer.singleShot(6000, self.focus_message_label.hide)

    def _start_hotkeys(self):
        configured = self.config.get("hotkeys", {})
        poe_version = self.poe_version
        mode_hotkeys = {
            action: configured.get(action, default)
            for action, default in self.MODE_ACTION_DEFAULTS.items()
            if is_feature_hotkey_supported(action, poe_version)
        }
        mode_hotkeys.update(custom_command_hotkeys(self.config.get("custom_commands", [])))
        capture_hotkey = mode_hotkeys.get("poetore_capture", "none")
        expedition_hotkey = mode_hotkeys.get("expedition_reward_ocr", "none")
        desecration_hotkey = mode_hotkeys.get("desecration_tier_ocr", "none")
        heist_enabled = self._heist_curio_enabled()
        expedition_enabled = self._screen_reading_enabled() and self._expedition_ready()
        desecration_enabled = self._screen_reading_enabled() and self._desecration_ready()
        if not expedition_enabled:
            mode_hotkeys.pop("expedition_reward_ocr", None)
        if not desecration_enabled:
            mode_hotkeys.pop("desecration_tier_ocr", None)
        if not heist_enabled:
            mode_hotkeys.pop("heist_curio_ocr", None)
        # Preserve existing shortcuts when an older config already uses Alt+G.
        if any(POETORE_CAPTURE_CHAT in actions for actions in find_duplicate_hotkeys(mode_hotkeys).values()):
            mode_hotkeys.pop(POETORE_CAPTURE_CHAT, None)
        use_suppression = suppressed_hotkeys_supported()
        if use_suppression:
            mode_hotkeys.pop("poetore_capture", None)
            chat_capture_hotkey = mode_hotkeys.pop(POETORE_CAPTURE_CHAT, "none")
            mode_hotkeys.pop("expedition_reward_ocr", None)
            mode_hotkeys.pop("desecration_tier_ocr", None)
        self.hotkey_service = GlobalHotkeyService(
            mode_hotkeys, action_filter=is_hotkey_action_allowed, parent=self,
        )
        self.hotkey_service.command.connect(self.handle_hotkey)
        self.hotkey_service.start()
        self.suppressed_capture_hotkey = None
        self.suppressed_chat_capture_hotkey = None
        self.suppressed_expedition_hotkey = None
        self.suppressed_desecration_hotkey = None
        if use_suppression:
            self.suppressed_capture_hotkey = ForegroundSuppressedHotkeyService(
                "poetore_capture", capture_hotkey,
                result_window_checker=self._is_poetore_result_window,
                poe_target_getter=self._poetore_poe_target,
                allow_unmodified=True,
                parent=self,
            )
            self.suppressed_capture_hotkey.command.connect(self.handle_hotkey)
            self.suppressed_capture_hotkey.start()
            if chat_capture_hotkey != "none":
                self.suppressed_chat_capture_hotkey = ForegroundSuppressedHotkeyService(
                    POETORE_CAPTURE_CHAT, chat_capture_hotkey,
                    result_window_checker=lambda _hwnd: False,
                    poe_target_getter=lambda: None, allow_unmodified=True, parent=self,
                )
                self.suppressed_chat_capture_hotkey.command.connect(self.handle_hotkey)
                self.suppressed_chat_capture_hotkey.start()
            if expedition_enabled:
                self.suppressed_expedition_hotkey = ForegroundSuppressedHotkeyService(
                    "expedition_reward_ocr", expedition_hotkey,
                    result_window_checker=lambda _hwnd: False,
                    poe_target_getter=self._poetore_poe_target,
                    allow_unmodified=True,
                    parent=self,
                )
                self.suppressed_expedition_hotkey.command.connect(self.handle_hotkey)
                self.suppressed_expedition_hotkey.start()
            if desecration_enabled:
                self.suppressed_desecration_hotkey = ForegroundSuppressedHotkeyService(
                    "desecration_tier_ocr", desecration_hotkey,
                    result_window_checker=lambda _hwnd: False,
                    poe_target_getter=self._poetore_poe_target,
                    allow_unmodified=True,
                    parent=self,
                )
                self.suppressed_desecration_hotkey.command.connect(self.handle_hotkey)
                self.suppressed_desecration_hotkey.start()

    def _screen_reading_enabled(self):
        return self.poe_version == POE2 and bool(
            self.config.get("poetore", {}).get("screen_reading", {}).get("enabled", False)
        )

    def _heist_curio_enabled(self):
        return self.poe_version == POE1 and bool(
            self.config.get("poetore", {}).get("heist_curio_ocr", {}).get(
                "enabled", False
            )
        )

    def _heist_keep_high_accuracy_ready(self):
        feature = self.config.get("poetore", {}).get("heist_curio_ocr", {})
        feature = feature if isinstance(feature, dict) else {}
        return bool(feature.get("keep_high_accuracy_ready", False))

    def _expedition_ready(self):
        return bool(self.config.get("poetore", {}).get("expedition_reward_overlay", {}).get("region"))

    def _desecration_keep_high_accuracy_ready(self):
        feature = self.config.get("poetore", {}).get("desecration_tier_overlay", {})
        return bool(feature.get("keep_high_accuracy_ready", False))

    def _desecration_ready(self):
        return bool(self.config.get("poetore", {}).get("desecration_tier_overlay", {}).get("inventory_open_region"))

    def _is_poetore_result_window(self, hwnd):
        try:
            return int(getattr(self, "_poetore_result_hwnd", 0) or 0) == int(hwnd)
        except (TypeError, ValueError):
            return False

    def _poetore_poe_target(self):
        window = getattr(self, "_poetore_window", None)
        saved = getattr(window, "_poe_window_hwnd", None) if window is not None else None
        if saved:
            return saved
        result_hwnd = getattr(self, "_poetore_result_hwnd", None)
        if result_hwnd:
            return get_next_visible_window_after(
                result_hwnd, skip_current_process=True,
            )
        return None

    @staticmethod
    def _display_hotkey(hotkey):
        value = str(hotkey or "").strip()
        if not value or value.lower() == "none":
            return ""
        display = QKeySequence(value).toString(QKeySequence.PortableText) or value
        return " + ".join(part.strip() for part in display.split("+"))

    def _update_capture_hint(self):
        hotkeys = self.config.get("hotkeys", {})
        interactive = self._display_hotkey(
            hotkeys.get("poetore_capture", "alt+d")
        )
        auto_hide = self._display_hotkey(
            hotkeys.get("poetore_auto_hide", "ctrl+d")
        )
        modes = []
        if interactive:
            modes.append(f"{interactive}：結果を開く")
        if auto_hide:
            modes.append(f"{auto_hide}：一時表示")
        if modes:
            self.capture_hint.setText(
                "ゲーム内でアイテムにカーソルを合わせて価格チェック\n"
                + "  /  ".join(modes)
            )
        else:
            self.capture_hint.setText(
                "価格チェックのキーが未設定です。右上の設定から登録できます。"
            )

    @property
    def active_service_names(self):
        names = {"global_hotkeys", "stash_tab_scroll", "currency_rate_refresh"}
        if self._cheat_sheet_overlay is not None:
            names.add("cheat_sheets")
        return frozenset(names)

    def _configured_league(self):
        key = "league_poe2" if self.poe_version == POE2 else "league"
        return str(self.config.get("poetore", {}).get(key, "auto"))

    def _currency_rate_league(self):
        configured = self._configured_league()
        if configured != "auto":
            return configured
        if self.poe_version == POE2:
            from src.poetore.poe2.trade import available_pc_leagues, default_pc_league
            return default_pc_league(available_pc_leagues())
        from src.poetore.trade import available_pc_leagues, default_pc_league
        return default_pc_league(available_pc_leagues())

    def _initial_currency_rate_league(self):
        configured = self._configured_league()
        if configured != "auto":
            return configured
        if self.poe_version == POE2:
            from src.poetore.poe2.trade import FALLBACK_LEAGUES, default_pc_league
            return default_pc_league(FALLBACK_LEAGUES)
        return "Standard"

    def refresh_currency_rate(self, *, manual=False):
        if self._league_request_running:
            return
        self._league_request_running = True
        if hasattr(self, "rate_status"):
            self.rate_status.setText("最新データを確認中…")

        def run():
            try:
                self._league_signals.ready.emit(
                    self._currency_rate_league(), bool(manual)
                )
            except Exception as exc:  # noqa: BLE001 - daemon boundary
                self._league_signals.failed.emit(str(exc))

        threading.Thread(target=run, daemon=True).start()

    def _queue_rate_sync(self, league, manual):
        self._league_request_running = False
        self._resolved_rate_league = league
        self.rate_panel.league_changed()
        self.rate_panel.refresh(manual=manual)

    def _show_rate_error(self, message):
        self._league_request_running = False
        self.rate_panel.render_rows()
        reason = "リーグ一覧を取得できません（回線・DNS・VPN設定を確認）"
        self.rate_status.setText(reason)
        self.rate_status.setToolTip(reason)

    def open_exchange_rate_management(self):
        from src.ui.exchange_rate_management_dialog import (
            ExchangeRateManagementDialog,
        )

        dialog = ExchangeRateManagementDialog(
            self,
            poe_version=self.poe_version,
            store=self._rate_pair_store,
            available_item_ids=self.rate_panel.available_item_ids(),
            icon_cache=self._rate_icon_cache,
            available_item_ids_getter=self.rate_panel.available_item_ids,
            on_changed=self._rate_pairs_changed,
        )
        dialog.exec()

    def _rate_pairs_changed(self):
        self.rate_panel.render_rows()
        self.divine_rate_value = self.rate_panel.findChild(
            QLabel, "customRateValue0"
        )
        self._apply_rate_panel_height()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_rate_card()

    def _fit_rate_card(self):
        panel = getattr(self, "rate_panel", None)
        if panel is None:
            return
        short = self.height() <= 305 and len(panel.row_widgets) == 1
        if len(panel.row_widgets) == 1:
            value = panel.row_widgets[0].findChild(QLabel, "customRateValue0")
            if value is not None:
                value.setWordWrap(short and not value.text().startswith("1 ＝"))
        panel.rows_layout.setContentsMargins(
            10, 4 if short else 8, 10, 4 if short else 8
        )
        add_button = getattr(panel, "add_button", None)
        if add_button is not None and len(panel.row_widgets) == 1:
            add_button.setVisible(not short)

    def _apply_rate_panel_height(self):
        if not hasattr(self, "rate_panel"):
            return
        visible_limit = min(
            self.rate_panel.preferred_visible_rows,
            self._available_rate_row_capacity(),
        )
        self.rate_panel.set_visible_row_limit(visible_limit)
        row_count = len(self._rate_pair_store.pairs(self.poe_version))
        visible_rows = min(row_count, self.rate_panel.max_visible_rows)
        target_height = 338 + max(0, visible_rows - 1) * 48
        if self.rate_panel.is_collapsed:
            target_height = self.minimumHeight()
        elif row_count == 0:
            target_height = 330
        self.resize(self.width(), target_height)
        self._fit_rate_card()
        screen = QApplication.screenAt(self.frameGeometry().center())
        if screen is None:
            screen = self.screen()
        if screen is None:
            return
        available = screen.availableGeometry()
        if self.frameGeometry().bottom() > available.bottom():
            self.move(
                self.x(),
                max(available.top(), available.bottom() - self.height() + 1),
            )

    def _available_rate_row_capacity(self) -> int:
        screen = QApplication.screenAt(self.frameGeometry().center())
        if screen is None:
            screen = self.screen()
        if screen is None:
            return 6
        available_height = screen.availableGeometry().height()
        return max(
            1,
            min(MAX_RATE_PAIRS, ((available_height - 338) // 48) + 1),
        )

    def _save_rate_display_mode(self, mode: str) -> None:
        poetore = self.config.get("poetore")
        if not isinstance(poetore, dict):
            poetore = {}
            self.config["poetore"] = poetore
        poetore["exchange_rate_display_rows"] = mode
        ConfigManager.save_config(self.config)

    def handle_hotkey(self, command):
        if command.startswith("custom_command:"):
            index = int(command.split(":", 1)[1])
            commands = normalized_custom_commands(self.config.get("custom_commands", []))
            if 0 <= index < len(commands) and commands[index]["enabled"]:
                self.execute_chat_command(commands[index]["command"])
            return
        if command == "poetore_capture":
            self.capture_poetore_item()
        elif command == f"{POETORE_CAPTURE_CHAT}_released":
            self.capture_poetore_item(open_chat=True)
        elif command == "poetore_capture_released":
            window = getattr(self, "_poetore_window", None)
            if window is not None:
                window.capture_hotkey_released()
        elif command == "poetore_auto_hide":
            self.capture_poetore_item(auto_hide=True)
        elif command == "poetore_auto_hide_released":
            window = getattr(self, "_poetore_window", None)
            if window is not None:
                window.capture_hotkey_released()
        elif command == "search_string_test":
            self.open_search_string_paste_test()
        elif command == "expedition_reward_ocr":
            self.capture_expedition_rewards()
        elif command == "desecration_tier_ocr":
            self.capture_desecration_tiers()
        elif command == "heist_curio_ocr":
            self.capture_heist_curio()
        elif command == "map_check":
            self.capture_map_check_item()
        elif command == "map_check_released":
            if self._map_check_window is not None:
                self._map_check_window.capture_hotkey_released()
        elif command == "cheat_sheets_toggle":
            self.toggle_cheat_sheets()
        elif command == "cheat_sheets_escape":
            if self._cheat_sheet_overlay is not None and self._cheat_sheet_overlay.isVisible():
                self._cheat_sheet_overlay.hide_and_save()
        elif command == "exit":
            self.execute_chat_command("/exit")
        elif command == "monastery":
            self.execute_chat_command("/monastery")

    def capture_poetore_item(self, auto_hide=False, *, open_chat=False):
        if not is_feature_supported(
            POETORE, self.poe_version,
        ):
            return None
        if open_chat and self.poe_version != POE2:
            return None
        started_at = time.perf_counter()
        from src.poetore.performance import start_search_trace

        trace = start_search_trace(
            "auto_hide_poetore_mode" if auto_hide else "interactive_poetore_mode",
            started_at=started_at,
        )
        trace.mark("hotkey_dispatched")
        from src.poetore.ui import show_poetore_window

        window = show_poetore_window(self, activate=False)
        trace.mark("poetore_window_ready")
        if open_chat:
            hotkey = self.config.get("hotkeys", {}).get(
                POETORE_CAPTURE_CHAT, DEFAULT_POETORE_CAPTURE_CHAT,
            )
            window.capture_from_poe(trace, capture_hotkey=hotkey, open_chat=True)
        elif auto_hide:
            hotkey = self.config.get("hotkeys", {}).get(
                "poetore_auto_hide", "ctrl+d"
            )
            window.capture_from_poe(
                trace, auto_hide=True, capture_hotkey=hotkey,
            )
        else:
            hotkey = self.config.get("hotkeys", {}).get(
                "poetore_capture", "alt+d"
            )
            window.capture_from_poe(trace, capture_hotkey=hotkey)

    def _ensure_expedition_reward_controller(self):
        if self._expedition_reward_controller is None:
            from src.poetore.expedition_rewards import ExpeditionRewardController

            shared = self._ensure_screen_reading_coordinator()
            controller = ExpeditionRewardController(
                self._currency_rate_league,
                self,
                region_getter=lambda: self.config.get("poetore", {}).get(
                    "expedition_reward_overlay", {}
                ).get("region"),
                ocr_server=shared,
                scan_coordinator=shared,
            )
            controller.status.connect(self._show_expedition_status)
            controller.failed.connect(self._show_expedition_error)
            controller.diagnostic.connect(self._show_expedition_diagnostic)
            self._expedition_reward_controller = controller
        return self._expedition_reward_controller

    def capture_expedition_rewards(self):
        if not self._screen_reading_enabled() or not self._expedition_ready():
            return False
        return self._ensure_expedition_reward_controller().request_scan()

    def _ensure_screen_reading_coordinator(self):
        if self._screen_reading_coordinator is None:
            from src.poetore.screen_reading import ScreenReadingCoordinator
            self._screen_reading_coordinator = ScreenReadingCoordinator()
        return self._screen_reading_coordinator

    def _ensure_heist_curio_controller(self):
        if self._heist_curio_controller is None:
            from src.poetore.heist_curio import HeistCurioController

            shared = self._ensure_screen_reading_coordinator()
            controller = HeistCurioController(
                self,
                ocr_server=shared,
                scan_coordinator=shared,
                keep_high_accuracy_ready=(
                    PoetoreModeWindow._heist_keep_high_accuracy_ready(self)
                ),
            )
            controller.status.connect(self._show_heist_curio_status)
            controller.failed.connect(self._show_heist_curio_error)
            controller.resolved.connect(self._show_heist_curio_result)
            self._heist_curio_controller = controller
        return self._heist_curio_controller

    def capture_heist_curio(self):
        if not self._heist_curio_enabled():
            return False
        return self._ensure_heist_curio_controller().request_scan()

    def _show_heist_curio_status(self, message):
        self.rate_status.setText(message)

    def _show_heist_curio_error(self, message):
        self.rate_status.setText(f"ハイスト報酬読取失敗：{message}")
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray_icon.showMessage(
                "ハイスト報酬価格チェック", message, QSystemTrayIcon.Warning, 5000,
            )

    def _show_heist_curio_result(self, match, placement):
        from src.poetore.ui import show_poetore_window

        window = show_poetore_window(self, activate=False)
        window.show_heist_curio_match(match, placement)
        self.rate_status.setText(f"ハイスト報酬：{match.item.name_ja}")

    def _ensure_desecration_tier_controller(self):
        if self._desecration_tier_controller is None:
            from src.poetore.performance import start_search_trace
            from src.poetore.poe2.desecration_overlay import DesecrationTierController
            shared = self._ensure_screen_reading_coordinator()
            controller = DesecrationTierController(
                self,
                regions_getter=lambda: self.config.get("poetore", {}).get("desecration_tier_overlay", {}),
                ocr_server=shared,
                scan_coordinator=shared,
                trace_factory=lambda: start_search_trace("desecration_tier_scan"),
                keep_high_accuracy_ready=self._desecration_keep_high_accuracy_ready(),
            )
            controller.status.connect(self._show_desecration_status)
            controller.failed.connect(self._show_desecration_error)
            self._desecration_tier_controller = controller
        return self._desecration_tier_controller

    def _ensure_ndlocr_pack_controller(self):
        if self._ndlocr_pack_controller is None:
            from src.poetore.poe2.ndlocr_pack import NdlOcrPackController

            self._ndlocr_pack_controller = NdlOcrPackController(self)
            self._ndlocr_pack_controller.status_changed.connect(
                self._handle_ndlocr_pack_status
            )
        return self._ndlocr_pack_controller

    def _handle_ndlocr_pack_status(self, status):
        if (
            getattr(status, "state", "") == "ready"
            and self._heist_curio_enabled()
            and self._heist_keep_high_accuracy_ready()
        ):
            self._ensure_heist_curio_controller().warm_up_high_accuracy()

        if (
            getattr(status, "state", "") == "ready"
            and self.poe_version == POE2
            and self._screen_reading_enabled()
            and self._desecration_ready()
            and self._desecration_keep_high_accuracy_ready()
        ):
            self._ensure_desecration_tier_controller().warm_up_high_accuracy()

    def capture_desecration_tiers(self):
        if not self._screen_reading_enabled() or not self._desecration_ready():
            return False
        return self._ensure_desecration_tier_controller().request_scan()

    def _show_desecration_status(self, message):
        self.rate_status.setText(message)

    def _show_desecration_error(self, message):
        self.rate_status.setText(f"冒涜Mod読取失敗：{message}")
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray_icon.showMessage("アビス冒涜Modティア", message, QSystemTrayIcon.Warning, 5000)

    def _show_expedition_status(self, message):
        self.rate_status.setText(message)

    def _show_expedition_error(self, message):
        self.rate_status.setText(f"報酬読取失敗：{message}")
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray_icon.showMessage("エクスペディション報酬価格", message, QSystemTrayIcon.Warning, 5000)

    def _show_expedition_diagnostic(self, report):
        QMessageBox.information(self, "エクスペディションOCR診断", report)

    def _save_map_check_config(self, map_check_config):
        self.config["map_check"] = dict(map_check_config)
        ConfigManager.save_config(self.config)

    def _ensure_map_check_window(self):
        from src.ui.map_check import MapCheckWindow

        if self._map_check_window is None:
            map_config = dict(self.config.get("map_check", {}))
            map_config["_font_size"] = self.config.get("poetore", {}).get("result_font_size", "medium")
            self._map_check_window = MapCheckWindow(map_config, self)
            self._map_check_window.config_changed.connect(
                self._save_map_check_config
            )
        else:
            map_config = dict(self.config.get("map_check", {}))
            map_config["_font_size"] = self.config.get("poetore", {}).get("result_font_size", "medium")
            self._map_check_window.reload_config(map_config)
        return self._map_check_window

    def capture_map_check_item(self):
        if not is_feature_supported(MAP_CHECK, self.poe_version):
            return None
        self._ensure_map_check_window().capture_from_poe()

    def open_map_mod_manager(self):
        if not is_feature_supported(MAP_CHECK, self.poe_version):
            return None
        from src.ui.map_check import MapModManagerDialog

        dialog = MapModManagerDialog(self.config.get("map_check", {}), self)
        dialog.config_changed.connect(self._save_map_check_config)
        dialog.exec()
        if self._map_check_window is not None:
            self._map_check_window.reload_config(self.config.get("map_check", {}))

    def _prepare_poetore_window(self, *, prewarm=True):
        """Build the search panel after startup without issuing Trade requests."""
        if not is_feature_supported(
            POETORE, self.poe_version,
        ):
            return None
        from src.poetore.ui import prepare_poetore_window

        return prepare_poetore_window(self, prewarm=prewarm)

    def _apply_obs_streaming_mode(self):
        window = getattr(self, "_poetore_window", None)
        if window is None:
            return
        obs_config = self.config.get("poetore", {}).get("obs_streaming", {})
        enabled = bool(obs_config.get("enabled", False)) if isinstance(obs_config, dict) else False
        window.set_obs_streaming_mode(enabled)

    def open_memo(self):
        if self._memo_dialog is not None:
            if self._memo_dialog.isVisible():
                self._memo_dialog._save_and_close()
            else:
                self._memo_dialog.show()
                self._memo_dialog.raise_()
            return
        from src.ui.memo_dialog import MemoDialog

        poe_version = self.poe_version
        filename = "notes_poe2.json" if poe_version == POE2 else "notes_poe1.json"
        notes_path = str(ConfigManager.get_user_data_path(filename))
        self._memo_dialog = MemoDialog(self, notes_path=notes_path, theme=POETORE_THEME)
        self._memo_dialog.apply_opacity(
            self.config.get("window_opacity", 100),
            self.config.get("text_opacity", 100),
        )
        self._memo_dialog.show()

    def _search_presets_path(self) -> str:
        if self.poe_version == POE1:
            return str(
                ConfigManager.get_user_data_path(
                    "vendor_search_presets_poe1.json"
                )
            )
        return str(
            ConfigManager.migrate_renamed_user_file(
                "vendor_search_presets.json",
                "vendor_search_presets_poe2.json",
            )
        )

    def _load_search_presets(self, *, enabled_only: bool = True) -> list[dict]:
        from src.ui.vendor_search_dialog import VendorSearchPresetDialog

        path = Path(self._search_presets_path())
        presets = []
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    stored_presets = data.get("presets", [])
                    if isinstance(stored_presets, list):
                        presets = stored_presets
            except (OSError, json.JSONDecodeError, TypeError) as exc:
                print(f"[SEARCH PRESETS] Failed to load {path}: {exc}")
        if not presets:
            presets = (
                VendorSearchPresetDialog.POE1_DEFAULT_PRESETS
                if self.poe_version == POE1
                else VendorSearchPresetDialog.DEFAULT_PRESETS
            )

        normalized = []
        for preset in presets:
            if not isinstance(preset, dict):
                continue
            name = str(preset.get("name", "")).strip()
            query = str(preset.get("query", "")).strip()
            enabled = bool(preset.get("enabled", True))
            if not query or (enabled_only and not enabled):
                continue
            item = {
                "name": name or query,
                "query": query,
                "enabled": enabled,
            }
            if self.poe_version == POE2:
                item["kind"] = VendorSearchPresetDialog.normalize_preset_kind(
                    preset.get("kind")
                )
            normalized.append(item)
        return normalized

    def open_search_preset_manager(self):
        from src.ui.vendor_search_dialog import VendorSearchPresetDialog

        dialog = self._search_preset_dialog
        if dialog is not None:
            if dialog.isVisible():
                dialog.close()
                return
            dialog.show()
            dialog.raise_()
            return
        self._search_preset_dialog = VendorSearchPresetDialog(
            self,
            presets_path=self._search_presets_path(),
            poe_version=self.poe_version,
        )
        self._search_preset_dialog.show()

    def _own_top_level_hwnds(self) -> set[int]:
        app = QApplication.instance()
        own_hwnds = set()
        if app is not None:
            for widget in app.topLevelWidgets():
                try:
                    own_hwnds.add(int(widget.winId()))
                except RuntimeError:
                    pass
        return own_hwnds

    def _external_foreground_window(self):
        foreground = get_foreground_window()
        if foreground and int(foreground) in self._own_top_level_hwnds():
            return get_next_visible_window_after(
                foreground,
                skip_current_process=True,
            )
        return foreground

    def open_search_string_paste_test(self):
        from src.ui.search_paste_dialog import SearchStringPasteTestDialog

        previous_target_hwnd = None
        existing = self._search_string_test_dialog
        if existing is not None:
            try:
                previous_target_hwnd = getattr(existing, "target_hwnd", None)
                existing.hide()
                existing.close()
            except RuntimeError:
                pass
            self._search_string_test_dialog = None

        choices = self._load_search_presets(enabled_only=True)
        if not choices:
            QMessageBox.information(
                self, "検索プリセット", "有効な検索プリセットがありません。"
            )
            return
        target_hwnd = previous_target_hwnd or self._external_foreground_window()
        self._search_string_test_dialog = SearchStringPasteTestDialog(
            target_hwnd,
            choices,
            self,
        )
        self._search_string_test_dialog.show()
        self._search_string_test_dialog.raise_()
        self._search_string_test_dialog.activateWindow()

    def _restart_hotkeys(self):
        self.hotkey_service.stop()
        if self.suppressed_capture_hotkey is not None:
            self.suppressed_capture_hotkey.stop()
        chat_capture_hotkey = getattr(self, "suppressed_chat_capture_hotkey", None)
        if chat_capture_hotkey is not None:
            chat_capture_hotkey.stop()
        if self.suppressed_expedition_hotkey is not None:
            self.suppressed_expedition_hotkey.stop()
        if self.suppressed_desecration_hotkey is not None:
            self.suppressed_desecration_hotkey.stop()
        self._start_hotkeys()

    def _save_screen_reading_settings(self, feature_key, feature_config, action, hotkey, enabled):
        configured_hotkeys = self.config.get("hotkeys", {})
        configured_hotkeys = configured_hotkeys if isinstance(configured_hotkeys, dict) else {}
        active_hotkeys = {
            name: configured_hotkeys.get(name, default)
            for name, default in PoetoreModeWindow.MODE_ACTION_DEFAULTS.items()
            if is_feature_hotkey_supported(name, self.poe_version)
        }
        active_hotkeys["poetore_close"] = configured_hotkeys.get(
            "poetore_close", "alt+w"
        )
        if is_feature_supported(POETORE_CLOSE_CHAT, self.poe_version):
            active_hotkeys[POETORE_CLOSE_CHAT] = configured_hotkeys.get(POETORE_CLOSE_CHAT, "none")
        active_hotkeys[action] = hotkey
        active_hotkeys.update(custom_command_hotkeys(self.config.get("custom_commands", [])))
        duplicate = next(
            ((key, actions) for key, actions in find_duplicate_hotkeys(active_hotkeys).items() if action in actions),
            None,
        )
        if duplicate is not None:
            key, actions = duplicate
            labels = {
                "exit": "キャラクター選択へ戻る", "monastery": "修道院へ移動",
                "poetore_capture": "ぽえとれ検索（操作モード）",
                POETORE_CAPTURE_CHAT: "ぽえとれ検索（パッド向け）",
                "poetore_auto_hide": "ぽえとれ検索（AUTO-HIDE）",
                "poetore_close": "ぽえとれを閉じる",
                POETORE_CLOSE_CHAT: "ぽえとれを閉じる（チャット経由）",
                "expedition_reward_ocr": "エクスペ報酬チェック",
                "desecration_tier_ocr": "アビス冒涜Modティアチェック",
                "map_check": "Map Modチェック", "cheat_sheets_toggle": "Cheat sheets表示",
            }
            others = "、".join(labels.get(name, name) for name in actions if name != action)
            QMessageBox.warning(self, "ホットキー重複", f"{key}は別の操作（{others}）にも設定されています。")
            return False
        poetore = self.config.get("poetore", {})
        poetore = dict(poetore) if isinstance(poetore, dict) else {}
        poetore[feature_key] = dict(feature_config)
        poetore["screen_reading"] = {"enabled": bool(enabled)}
        hotkeys = dict(configured_hotkeys)
        hotkeys[action] = hotkey
        self.config["poetore"] = poetore
        self.config["hotkeys"] = hotkeys
        ConfigManager.save_config(self.config)
        if not enabled:
            self._shutdown_screen_reading()
        self._restart_hotkeys()
        return True

    def _shutdown_screen_reading(self):
        self._shutdown_heist_curio()
        if self._expedition_reward_controller is not None:
            self._expedition_reward_controller.close()
            self._expedition_reward_controller = None
        if self._desecration_tier_controller is not None:
            self._desecration_tier_controller.close()
            self._desecration_tier_controller = None
        if self._screen_reading_coordinator is not None:
            self._screen_reading_coordinator.close()
            self._screen_reading_coordinator = None

    def _shutdown_heist_curio(self):
        if self._heist_curio_controller is not None:
            self._heist_curio_controller.close()
            self._heist_curio_controller = None
        if self.poe_version == POE1 and self._screen_reading_coordinator is not None:
            self._screen_reading_coordinator.close()
            self._screen_reading_coordinator = None

    def open_heist_settings(self):
        if self.poe_version != POE1:
            return
        from src.ui.heist_settings_dialog import HeistSettingsDialog

        hotkeys = self.config.get("hotkeys", {})
        hotkeys = hotkeys if isinstance(hotkeys, dict) else {}
        pack_controller = self._ensure_ndlocr_pack_controller()
        dialog = HeistSettingsDialog(
            self,
            enabled=self._heist_curio_enabled(),
            hotkey=hotkeys.get("heist_curio_ocr", "alt+e"),
            keep_high_accuracy_ready=PoetoreModeWindow._heist_keep_high_accuracy_ready(
                self
            ),
            ocr_pack_controller=pack_controller,
        )
        pack_controller.ensure_started()
        if not dialog.exec():
            return
        hotkey, enabled, keep_high_accuracy_ready = dialog.settings()
        if not PoetoreModeWindow._save_heist_curio_settings(
            self, hotkey, enabled, keep_high_accuracy_ready
        ):
            return
        if enabled:
            controller = self._ensure_heist_curio_controller()
            controller.set_keep_high_accuracy_ready(keep_high_accuracy_ready)
            controller.warm_up()

    def _save_heist_curio_settings(
        self, hotkey, enabled, keep_high_accuracy_ready=False
    ):
        configured_hotkeys = self.config.get("hotkeys", {})
        configured_hotkeys = (
            configured_hotkeys if isinstance(configured_hotkeys, dict) else {}
        )
        active_hotkeys = {
            name: configured_hotkeys.get(name, default)
            for name, default in self.MODE_ACTION_DEFAULTS.items()
            if is_feature_hotkey_supported(name, self.poe_version)
        }
        active_hotkeys["poetore_close"] = configured_hotkeys.get(
            "poetore_close", "alt+w"
        )
        active_hotkeys["heist_curio_ocr"] = hotkey
        active_hotkeys.update(
            custom_command_hotkeys(self.config.get("custom_commands", []))
        )
        duplicate = next(
            (
                (key, actions)
                for key, actions in find_duplicate_hotkeys(active_hotkeys).items()
                if "heist_curio_ocr" in actions
            ),
            None,
        )
        if duplicate is not None:
            key, actions = duplicate
            labels = {
                "exit": "キャラクター選択へ戻る",
                "monastery": "修道院へ移動",
                "poetore_capture": "ぽえとれ検索（操作モード）",
                POETORE_CAPTURE_CHAT: "ぽえとれ検索（パッド向け）",
                "poetore_auto_hide": "ぽえとれ検索（AUTO-HIDE）",
                "poetore_close": "ぽえとれを閉じる",
                "heist_curio_ocr": "ハイスト報酬OCR",
                "map_check": "Map Modチェック",
                "cheat_sheets_toggle": "Cheat sheets表示",
            }
            others = "、".join(
                labels.get(name, name)
                for name in actions
                if name != "heist_curio_ocr"
            )
            QMessageBox.warning(
                self,
                "ホットキー重複",
                f"{key}は別の操作（{others}）にも設定されています。",
            )
            return False

        poetore = self.config.get("poetore", {})
        poetore = dict(poetore) if isinstance(poetore, dict) else {}
        poetore["heist_curio_ocr"] = {
            "enabled": bool(enabled),
            "keep_high_accuracy_ready": bool(keep_high_accuracy_ready),
        }
        saved_hotkeys = dict(configured_hotkeys)
        saved_hotkeys["heist_curio_ocr"] = hotkey
        saved_hotkeys.pop("heist_curio_manual_ocr", None)
        self.config["poetore"] = poetore
        self.config["hotkeys"] = saved_hotkeys
        ConfigManager.save_config(self.config)
        if not enabled:
            self._shutdown_heist_curio()
        self._restart_hotkeys()
        return True

    def open_expedition_settings(self):
        if self.poe_version != POE2:
            return
        from src.ui.expedition_settings_dialog import ExpeditionSettingsDialog

        poetore = self.config.get("poetore", {})
        poetore = poetore if isinstance(poetore, dict) else {}
        expedition_config = poetore.get("expedition_reward_overlay", {})
        expedition_config = (
            expedition_config if isinstance(expedition_config, dict) else {}
        )
        hotkeys = self.config.get("hotkeys", {})
        hotkeys = hotkeys if isinstance(hotkeys, dict) else {}
        dialog = ExpeditionSettingsDialog(
            self,
            expedition_config=expedition_config,
            hotkey=hotkeys.get("expedition_reward_ocr", "alt+e"),
            screen_reading_enabled=self._screen_reading_enabled(),
        )
        if not dialog.exec():
            return
        expedition_config, expedition_hotkey, enabled = dialog.settings()
        if not PoetoreModeWindow._save_screen_reading_settings(self,
            "expedition_reward_overlay", expedition_config,
            "expedition_reward_ocr", expedition_hotkey, enabled,
        ):
            return
        if enabled and expedition_config.get("region"):
            self._ensure_expedition_reward_controller().warm_up()

    def open_desecration_settings(self):
        if self.poe_version != POE2:
            return
        from src.ui.desecration_settings_dialog import DesecrationSettingsDialog
        poetore = self.config.get("poetore", {})
        poetore = poetore if isinstance(poetore, dict) else {}
        feature_config = poetore.get("desecration_tier_overlay", {})
        feature_config = feature_config if isinstance(feature_config, dict) else {}
        hotkeys = self.config.get("hotkeys", {})
        hotkeys = hotkeys if isinstance(hotkeys, dict) else {}
        pack_controller = self._ensure_ndlocr_pack_controller()
        dialog = DesecrationSettingsDialog(
            self, desecration_config=feature_config,
            hotkey=hotkeys.get("desecration_tier_ocr", "alt+r"),
            screen_reading_enabled=self._screen_reading_enabled(),
            ocr_pack_controller=pack_controller,
        )
        pack_controller.ensure_started()
        if not dialog.exec():
            return
        feature_config, hotkey, enabled = dialog.settings()
        if not PoetoreModeWindow._save_screen_reading_settings(self,
            "desecration_tier_overlay", feature_config,
            "desecration_tier_ocr", hotkey, enabled,
        ):
            return
        ready = bool(enabled and feature_config.get("inventory_open_region"))
        keep_ready = ready and bool(feature_config.get("keep_high_accuracy_ready", False))
        if self._desecration_tier_controller is not None:
            self._desecration_tier_controller.set_keep_high_accuracy_ready(keep_ready)
        if ready:
            self._ensure_desecration_tier_controller().warm_up()

    def open_settings(self):
        from src.ui.poetore_settings_dialog import PoetoreSettingsDialog

        dialog = PoetoreSettingsDialog(
            self,
            self.config,
            update_check_callback=lambda: self._check_for_updates(dialog),
        )
        if not dialog.exec():
            return
        self.config.update(dialog.get_settings())
        ConfigManager.save_config(self.config)
        if self._hideout_notification is not None:
            self._hideout_notification.apply_settings(self.config)
        from src.windows_autostart import (
            sync_windows_poetore_autostart_with_error,
        )

        autostart_error = sync_windows_poetore_autostart_with_error(self.config)
        if autostart_error:
            QMessageBox.warning(
                self,
                "自動起動設定エラー",
                "Windowsの自動起動設定を更新できませんでした。\n"
                "設定は保存済みのため、次回起動時に再試行します。",
            )
        from src.app_restart import confirm_mode_switch_restart

        if confirm_mode_switch_restart(
            self, self.config, current_poe_version=self.poe_version
        ):
            return
        self._apply_window_settings()
        self._apply_startup_position()
        if getattr(self, "_poetore_window", None) is not None:
            self._poetore_window.apply_result_display_size()
            self._apply_obs_streaming_mode()
        self.stash_tab_scroll.set_enabled(
            self.config.get("stash_tab_scroll_enabled", True)
        )
        self._restart_hotkeys()
        self._update_capture_hint()
        self.refresh_currency_rate()

    def _check_for_updates(self, parent=None):
        """アプリ情報タブから、通知済みバージョンも含めて手動確認する。"""
        from src.update.startup_gate import run_manual_update_check

        self._update_check_timer.stop()
        self.config = ConfigManager.load_config()
        if not run_manual_update_check(self.config, parent or self):
            QApplication.instance().quit()
            return
        self._sync_update_button_from_config()
        self._update_check_timer.start()

    def _sync_update_button_from_config(self):
        version = str(self.config.get("notified_update_version", "")).strip()
        try:
            is_newer = parse_version(version) > parse_version(APP_VERSION)
        except ValueError:
            is_newer = False
        if not is_newer:
            self.update_button.hide()
            return
        self.update_button.setText(
            f"↑ v{version} アップデートあり　更新する"
        )
        self.update_button.show()

    def _check_for_updates_in_background(self):
        """常駐中はダイアログを出さずに最新版だけ確認する。"""
        self._background_update_controller.check(False)

    def _handle_background_update_result(self, release, _manual):
        if release is None:
            return
        if self.config.get("notified_update_version") != release.version:
            self.config["notified_update_version"] = release.version
            ConfigManager.save_config(self.config)
        self._sync_update_button_from_config()

    def _handle_background_update_failure(self, _message, _manual):
        """一時的な通信失敗は通知せず、次の定期確認へ委ねる。"""
        return

    def _ensure_cheat_sheet_overlay(self):
        from src.ui.cheat_sheets import CheatSheetOverlay

        if self._cheat_sheet_overlay is None:
            overlay = CheatSheetOverlay(
                self.config.get("cheat_sheets", {}), self, theme=POETORE_THEME
            )
            overlay.config_changed.connect(self._save_cheat_sheet_config)
            overlay.manage_requested.connect(self.open_cheat_sheet_manager)
            self._cheat_sheet_overlay = overlay
        return self._cheat_sheet_overlay

    def _save_cheat_sheet_config(self, cheat_sheet_config):
        self.config["cheat_sheets"] = dict(cheat_sheet_config)
        ConfigManager.save_config(self.config)

    def toggle_cheat_sheets(self):
        self._ensure_cheat_sheet_overlay().toggle()

    def open_cheat_sheet_manager(self):
        from src.ui.cheat_sheets import CheatSheetManagerDialog

        overlay = self._ensure_cheat_sheet_overlay()
        was_visible = overlay.isVisible()
        if was_visible:
            overlay.hide_and_save()
        dialog = CheatSheetManagerDialog(
            self.config.get("cheat_sheets", {}), self, theme=POETORE_THEME
        )
        if dialog.exec():
            self._save_cheat_sheet_config(dialog.result_config())
            overlay.reload(self.config["cheat_sheets"])
            if self.config["cheat_sheets"].get("images"):
                overlay.show()
                overlay.raise_()

    def execute_chat_command(self, command):
        """共通F5操作。PoEチャットへ貼り付けて送信する。"""
        send_chat_command(command)

    def closeEvent(self, event):
        self._closed_for_shutdown = True
        controller = getattr(self, "_topmost_controller", None)
        if controller is not None:
            controller.stop()
        self._update_check_timer.stop()
        self.tray_icon.hide()
        if self._hideout_notification is not None:
            self._hideout_notification.close()
        self.rate_panel.stop()
        self._rate_icon_cache.close(wait=False)
        self.hotkey_service.stop()
        self.stash_tab_scroll.stop()
        if self.suppressed_capture_hotkey is not None:
            self.suppressed_capture_hotkey.stop()
        chat_capture_hotkey = getattr(self, "suppressed_chat_capture_hotkey", None)
        if chat_capture_hotkey is not None:
            chat_capture_hotkey.stop()
        if self.suppressed_expedition_hotkey is not None:
            self.suppressed_expedition_hotkey.stop()
        if self.suppressed_desecration_hotkey is not None:
            self.suppressed_desecration_hotkey.stop()
        self._shutdown_screen_reading()
        if self._ndlocr_pack_controller is not None:
            self._ndlocr_pack_controller.close()
            self._ndlocr_pack_controller = None
        if self._memo_dialog is not None:
            self._memo_dialog.close()
        if self._search_preset_dialog is not None:
            self._search_preset_dialog.close()
            self._search_preset_dialog = None
        if self._search_string_test_dialog is not None:
            try:
                self._search_string_test_dialog.close()
            except RuntimeError:
                pass
            self._search_string_test_dialog = None
        if self._cheat_sheet_overlay is not None:
            self._cheat_sheet_overlay.hide_and_save()
            self._cheat_sheet_overlay.close()
        if self._map_check_window is not None:
            self._map_check_window.close()
            self._map_check_window.deleteLater()
            self._map_check_window = None
        if getattr(self, "_poetore_window", None) is not None:
            self._poetore_window.close()
            self._poetore_window.deleteLater()
            self._poetore_window = None
        super().closeEvent(event)
