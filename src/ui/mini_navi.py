import html
import os
import re
import sys
import time

from PySide6.QtCore import QEvent, QPoint, QRect, Qt, QTimer
from PySide6.QtGui import QCursor, QFontMetrics, QMouseEvent, QTextDocument
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizeGrip,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from src.poetore.performance import record_mini_navi_topmost_event
from src.ui.window_flags import (
    MINI_TOPMOST_ALWAYS,
    MINI_TOPMOST_NEVER,
    MINI_TOPMOST_POE_ONLY,
    _mini_topmost_mode,
    _with_optional_mini_always_on_top,
    native_window_z_order_state,
    set_native_window_topmost,
)
from src.ui.window_geometry import fit_saved_window_geometry
from src.utils.config_manager import ConfigManager
from src.utils.guide_data import LEAGUE_BONUS_REWARD_LABEL
from src.utils.window_focus import (
    get_foreground_window,
    get_next_visible_window_after,
    is_path_of_exile_window,
)


class MiniNaviLockButtonWindow(QWidget):
    """クリック透過中でも押せる、みになび専用の別ウィンドウ鍵ボタン。"""

    def __init__(self, overlay):
        super().__init__(None)
        self.overlay = overlay
        self.setWindowFlags(_with_optional_mini_always_on_top(Qt.Tool | Qt.FramelessWindowHint, overlay.main_window))
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setFixedHeight(28)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self.restore_button = QPushButton("本体")
        self.restore_button.setFixedSize(44, 28)
        self.restore_button.setCursor(QCursor(Qt.PointingHandCursor))
        self.restore_button.setToolTip("ぽえなび本体の表示／非表示を切り替えます")
        self.restore_button.setStyleSheet("""
            QPushButton {
                background: rgba(10, 10, 10, 220);
                color: #ffffff;
                border: 1px solid rgba(176, 255, 123, 140);
                border-radius: 6px;
                font-size: 12px;
                font-weight: bold;
            }
            QPushButton:hover {
                background: rgba(73, 110, 50, 230);
                border-color: rgba(176, 255, 123, 220);
            }
        """)
        self.restore_button.clicked.connect(self.overlay.toggle_main_window)
        layout.addWidget(self.restore_button)

        self.act4_button = QPushButton("Act4")
        self.act4_button.setCheckable(True)
        self.act4_button.setFocusPolicy(Qt.NoFocus)
        self.act4_button.setFixedSize(52, 28)
        self.act4_button.setCursor(QCursor(Qt.PointingHandCursor))
        self.act4_button.setToolTip("Act4攻略チェックの表示／非表示を切り替えます")
        self.act4_button.setStyleSheet("""
            QPushButton {
                background: rgba(10, 10, 10, 220);
                color: #ffffff;
                border: 1px solid rgba(176, 255, 123, 140);
                border-radius: 6px;
                font-size: 12px;
                font-weight: bold;
            }
            QPushButton:hover {
                background: rgba(73, 110, 50, 230);
                border-color: rgba(176, 255, 123, 220);
            }
            QPushButton:checked {
                background: rgba(73, 110, 50, 245);
                border: 2px solid rgba(176, 255, 123, 240);
            }
        """)
        self.act4_button.clicked.connect(self._toggle_act4_checklist)
        layout.addWidget(self.act4_button)

        self.button = QPushButton("🔒")
        self.button.setFixedSize(30, 28)
        self.button.setCursor(QCursor(Qt.PointingHandCursor))
        self.button.setStyleSheet("""
            QPushButton {
                background: rgba(10, 10, 10, 220);
                color: #ffffff;
                border: 1px solid rgba(176, 255, 123, 140);
                border-radius: 6px;
                font-size: 15px;
            }
            QPushButton:hover {
                background: rgba(73, 110, 50, 230);
                border-color: rgba(176, 255, 123, 220);
            }
        """)
        self.button.clicked.connect(self.overlay.toggle_locked)
        layout.addWidget(self.button)

    def sync_from_overlay(self):
        cfg = self.overlay.config()
        show_lock_button = bool(cfg.get("show_lock_button", True))
        if self.overlay._interaction_active():
            if self.isVisible():
                self._align_to_overlay()
            return
        if (
            not self.overlay.isVisible()
            or not cfg.get("enabled", False)
            or self.overlay._obs_waiting
            or not self.overlay.outer.isVisible()
        ):
            self.hide()
            return
        self.restore_button.setVisible(True)
        main_window = self.overlay.main_window
        act4_available = bool(
            main_window
            and hasattr(main_window, "is_act4_checklist_available_context")
            and main_window.is_act4_checklist_available_context()
        )
        self.act4_button.setVisible(act4_available)
        checklist = getattr(main_window, "act4_checklist_window", None) if main_window else None
        self.act4_button.blockSignals(True)
        self.act4_button.setChecked(bool(checklist and checklist.isVisible()))
        self.act4_button.blockSignals(False)
        self.button.setVisible(show_lock_button)
        buttons = [self.restore_button]
        if act4_available:
            buttons.append(self.act4_button)
        if show_lock_button:
            buttons.append(self.button)
        compact = self.overlay.is_compact_mode()
        self.setFixedHeight(24 if compact else 28)
        self.layout().setSpacing(2 if compact else 4)
        for button, width, compact_width in ((self.restore_button, 44, 29),
                                              (self.act4_button, 52, 30), (self.button, 30, 24)):
            button.setFixedSize(compact_width if compact else width, self.height())
        width = sum(button.width() for button in buttons) + self.layout().spacing() * (len(buttons) - 1)
        self.setFixedWidth(width)
        self.button.setText("🔒" if cfg.get("locked", True) else "🔓")
        self._align_to_overlay()
        self.show()
        if self.overlay._last_topmost_state:
            self.raise_()

    def _align_to_overlay(self):
        y_offset = ((self.overlay.height() - self.height()) // 2 if self.overlay.is_compact_mode() else 4)
        self.move(self.overlay.x() + self.overlay.width() - self.width() - 4, self.overlay.y() + y_offset)

    def _toggle_act4_checklist(self):
        main_window = self.overlay.main_window
        if main_window and hasattr(main_window, "toggle_act4_checklist"):
            main_window.toggle_act4_checklist()
        self.sync_from_overlay()

    def enterEvent(self, event):
        self.overlay._show_strong_opacity()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.overlay._maybe_start_fade_timer()
        super().leaveEvent(event)


class MiniNaviOverlay(QWidget):
    """みになび表示ウィンドウ。"""

    WAITING_FOR_AREA_TEXT = "エリアに入場すると攻略ガイドが表示されます"
    COMPACT_WAITING_TEXT = "エリア入場待ち"
    OBS_WINDOW_TITLE = "みになび - OBSキャプチャ"
    OBS_WAITING_SIZE = 8
    OBS_WAITING_OPACITY = 0.01
    COMPACT_DEFAULT_WIDTH = 600
    COMPACT_DEFAULT_HEIGHT = 110
    STANDARD_METADATA_ROW_HEIGHT = 22
    LEAGUE_REWARD_ROW_HEIGHT = 28

    DIRECTION_ARROWS = {
        "n": "⬆", "s": "⬇", "e": "➡", "w": "⬅",
        "ne": "⬈", "nw": "⬉", "se": "⬊", "sw": "⬋",
    }
    ICONS = {
        "quest": "❗",
        "boss": "⚔️",
        "town": "🏠",
        "move": "🚪",
        "logout": "⏻",
        "note": "ℹ️",
        "star": "⭐",
        "trial": "🏛️",
        "craft": "🔨",
    }
    IMAGE_ICONS = {
        "wp": "wp.png",
        "portal": "portal.png",
    }
    DEFAULT_CONFIG = {
        "enabled": False,
        "display_mode": "standard",
        "locked": True,
        "click_through_when_locked": True,
        "opacity": 0.72,
        "faded_opacity": 0.38,
        "fade_enabled": True,
        "fade_delay_ms": 5000,
        "window_opacity": 100,
        "text_opacity": 100,
        "font_size": 18,
        "max_lines": 3,
        "position": {"x": 80, "y": 160},
        "width": 800,
        "height": 130,
        "show_lock_button": True,
        "topmost_mode": MINI_TOPMOST_POE_ONLY,
    }

    def __init__(self, parent=None):
        # Windowsでは親を持つツールウィンドウは、親の最小化・非表示に追従して
        # 一緒に隠れる。設定や終了処理の所有者は参照として保持しつつ、Qt上は
        # 独立したトップレベルウィンドウにする。
        super().__init__(None)
        self.main_window = parent
        # OBSが通常のウィンドウキャプチャ候補として安定して列挙できるよう、
        # Qt.Toolではなく通常のトップレベルウィンドウを常設する。
        self.setWindowFlags(_with_optional_mini_always_on_top(Qt.Window | Qt.FramelessWindowHint, self.main_window))
        self.setWindowTitle(self.OBS_WINDOW_TITLE)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)

        self._drag_pos = None
        self._resize_edges = ""
        self._resize_start_pos = None
        self._resize_start_geom = None
        self._resize_margin = 8
        self._current_content = None
        self._current_exp_guide = None
        self._current_zone_id = None
        self._current_has_area_note = False
        self._muted_content = False
        self._obs_waiting = False
        self._rendered_compact = None
        self._fade_timer = QTimer(self)
        self._fade_timer.setSingleShot(True)
        self._fade_timer.timeout.connect(self._fade_to_idle_opacity)
        self._topmost_timer = QTimer(self)
        self._topmost_timer.setInterval(350)
        self._topmost_timer.timeout.connect(self._refresh_topmost_state)
        self._last_topmost_state = None
        self._last_topmost_tick_at = None
        self._last_topmost_foreground = None
        self._last_topmost_foreground_kind = "unknown"
        self._topmost_diagnostic_generation = 0
        self.setMouseTracking(True)
        self.setMinimumSize(220, 70)

        self.outer = QFrame(self)
        self.outer.setObjectName("miniNaviOuter")
        layout = QHBoxLayout(self.outer)
        layout.setContentsMargins(10, 8, 12, 8)
        layout.setSpacing(8)

        left_column = QVBoxLayout()
        left_column.setContentsMargins(0, 0, 0, 0)
        left_column.setSpacing(2)

        self.arrow_label = QLabel("")
        self.arrow_label.setAlignment(Qt.AlignCenter)
        self.arrow_label.setFixedSize(118, 30)
        self.arrow_label.installEventFilter(self)
        left_column.addStretch(1)
        left_column.addWidget(self.arrow_label, stretch=0)

        self.exp_label = QLabel("")
        self.exp_label.setTextFormat(Qt.RichText)
        self.exp_label.setAlignment(Qt.AlignTop | Qt.AlignCenter)
        self.exp_label.setFixedWidth(118)
        self.exp_label.setWordWrap(False)
        self.exp_label.installEventFilter(self)
        left_column.addWidget(self.exp_label, stretch=0)

        self.exp_farm_badge = QLabel("★ EXP稼ぎ")
        self.exp_farm_badge.setAlignment(Qt.AlignCenter)
        self.exp_farm_badge.setFixedWidth(112)
        self.exp_farm_badge.installEventFilter(self)
        self.exp_farm_badge.hide()
        left_column.addWidget(self.exp_farm_badge, stretch=0, alignment=Qt.AlignHCenter)
        left_column.addStretch(1)
        layout.addLayout(left_column)

        right_column = QVBoxLayout()
        right_column.setContentsMargins(0, 0, 0, 0)
        right_column.setSpacing(5)

        self.metadata_row_widget = QWidget()
        self.metadata_row_widget.setFixedHeight(self.STANDARD_METADATA_ROW_HEIGHT)
        self.metadata_row_widget.setStyleSheet("background: transparent;")
        metadata_row = QHBoxLayout(self.metadata_row_widget)
        metadata_row.setContentsMargins(0, 0, 0, 0)
        metadata_row.setSpacing(6)

        self.league_reward_badge = QLabel("")
        self.league_reward_badge.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.league_reward_badge.setFixedHeight(self.LEAGUE_REWARD_ROW_HEIGHT)
        self.league_reward_badge.setStyleSheet(
            "color: #d9ffe8; background: rgba(18, 61, 43, 220); "
            "border: 1px solid #57c98b; border-radius: 4px; "
            "font-size: 12px; font-weight: bold; padding: 1px 6px;"
        )
        self.league_reward_badge.installEventFilter(self)
        self.league_reward_badge.hide()
        metadata_row.addWidget(
            self.league_reward_badge, stretch=1, alignment=Qt.AlignLeft,
        )

        self.area_note_badge = QLabel("エリアメモあり")
        self.area_note_badge.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.area_note_badge.setStyleSheet(
            "color: #f0c674; font-size: 12px; font-weight: bold; "
            "padding-right: 54px; background: transparent;"
        )
        self.area_note_badge.installEventFilter(self)
        self.area_note_badge.hide()
        metadata_row.addWidget(self.area_note_badge, stretch=0, alignment=Qt.AlignRight)
        self.metadata_row_widget.installEventFilter(self)
        self.metadata_row_widget.hide()
        right_column.addWidget(self.metadata_row_widget, stretch=0)

        self.text_label = QLabel("")
        self.text_label.setTextFormat(Qt.RichText)
        self.text_label.setWordWrap(True)
        self.text_label.setAlignment(Qt.AlignVCenter | Qt.AlignLeft)
        self.text_label.setMinimumWidth(150)
        self.text_label.installEventFilter(self)
        self.text_scroll = QScrollArea()
        self.text_scroll.setFrameShape(QFrame.NoFrame)
        self.text_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.text_scroll.setWidgetResizable(True)
        self.text_scroll.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.text_scroll.setStyleSheet("background: transparent;")
        self.text_scroll.viewport().installEventFilter(self)
        right_column.addWidget(self.text_scroll, stretch=1)
        self._text_column = right_column
        right_column.addWidget(self.text_label, stretch=1)

        layout.addLayout(right_column, stretch=1)

        self.size_grip = QSizeGrip(self.outer)
        self.size_grip.setStyleSheet("background: transparent;")
        layout.addWidget(self.size_grip, 0, Qt.AlignRight | Qt.AlignBottom)
        self.outer.installEventFilter(self)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.addWidget(self.outer)
        self.lock_button_window = MiniNaviLockButtonWindow(self)
        self.apply_settings(refresh_window_flags=False)
        self.collapse_for_obs()

    def config(self) -> dict:
        parent_config = getattr(self.main_window, "config", {}) if self.main_window else {}
        overlay_config = parent_config.setdefault("mini_guide_overlay", {}) if isinstance(parent_config, dict) else {}
        merged = dict(self.DEFAULT_CONFIG)
        if isinstance(overlay_config, dict):
            merged.update(overlay_config)
        return merged

    def apply_settings(self, refresh_window_flags: bool = False):
        cfg = self.config()
        if refresh_window_flags:
            self._apply_window_flags()
        geometry = self._geometry_config()
        if self.is_compact_mode() and not self._obs_waiting:
            self.setMinimumSize(0, 0)
        if not self.is_compact_mode() and not self._interaction_active() and not self._obs_waiting:
            self.setMinimumSize(220, 70)
            self.setGeometry(self._visible_geometry(geometry, cfg))
        if not self._obs_waiting:
            self._show_strong_opacity(restart_fade=False)
        font_size = int(cfg.get("font_size", 18))
        window_opacity_pct = max(5, min(int(cfg.get("window_opacity", 100)), 100))
        bg_alpha = int(window_opacity_pct / 100.0 * 255)
        border_alpha = int(window_opacity_pct / 100.0 * 140)
        self.outer.setStyleSheet(f"""
            #miniNaviOuter {{
                background-color: rgba(10, 10, 10, {bg_alpha});
                border: 1px solid rgba(176, 255, 123, {border_alpha});
                border-radius: 8px;
            }}
        """)
        if self.is_compact_mode():
            self.metadata_row_widget.setFixedHeight(17)
            if self.text_scroll.widget() is None:
                self._text_column.removeWidget(self.text_label)
                self.text_label.setMinimumSize(0, 0)
                self.text_label.setMaximumSize(16777215, 16777215)
                self.text_scroll.setWidget(self.text_label)
            self.text_scroll.show()
            self.outer.layout().setContentsMargins(6, 4, self._compact_control_width() + 8, 4)
            self.outer.layout().setSpacing(4)
            self.arrow_label.setFixedSize(40, 24)
            self.exp_label.setFixedWidth(40)
            self.arrow_label.setStyleSheet("color: #FF69B4; font-size: 24px; font-weight: bold; line-height: 100%; background: transparent;")
            self.exp_label.setStyleSheet("color: #ffffff; font-size: 10px; line-height: 110%; background: transparent;")
            self.exp_farm_badge.hide()
        else:
            metadata_height = (
                self.LEAGUE_REWARD_ROW_HEIGHT
                if not self.league_reward_badge.isHidden()
                else self.STANDARD_METADATA_ROW_HEIGHT
            )
            self.metadata_row_widget.setFixedHeight(metadata_height)
            if self.text_scroll.widget() is not None:
                self.text_label.hide()
                self.text_scroll.takeWidget()
                self.text_label.setMinimumHeight(0)
                self.text_label.setMaximumHeight(16777215)
                self._text_column.addWidget(self.text_label, stretch=1)
                self.text_label.show()
            self.text_scroll.hide()
            vertical_margin = 3 if not self.metadata_row_widget.isHidden() else 8
            self.outer.layout().setContentsMargins(
                10, vertical_margin, 12, vertical_margin,
            )
            self.outer.layout().setSpacing(8)
            self.arrow_label.setFixedSize(118, 30)
            self.exp_label.setFixedWidth(118)
            self.arrow_label.setStyleSheet("color: #FF69B4; font-size: 36px; font-weight: bold; line-height: 100%; background: transparent;")
            self.exp_label.setStyleSheet("color: #ffffff; font-size: 15px; line-height: 110%; background: transparent;")
            self._style_exp_farm_badge()
        text_color = "#999999" if self._muted_content else "#ffffff"
        self.text_label.setStyleSheet(f"color: {text_color}; font-size: {font_size}px; line-height: 120%; background: transparent;")
        self._apply_text_opacity(int(cfg.get("text_opacity", 100)))
        self.size_grip.setVisible(not self.is_compact_mode() and not bool(cfg.get("locked", True)))
        self._apply_click_through()
        self._sync_lock_button()
        self._configure_topmost_monitor()
        if not self._obs_waiting and self._rendered_compact != self.is_compact_mode() and self._current_content is not None:
            self._rendered_compact = self.is_compact_mode()
            self.show_last_content_or_waiting()
        elif not self._obs_waiting and self._current_content is not None:
            self._fit_height_to_content()

    def _apply_text_opacity(self, opacity_pct: int):
        """みになび本文・矢印・経験値表示の文字透過率を適用。"""
        from PySide6.QtWidgets import QGraphicsOpacityEffect
        opacity = max(0.0, min(int(opacity_pct) / 100.0, 1.0))
        for widget in (
            self.arrow_label,
            self.exp_label,
            self.exp_farm_badge,
            self.text_label,
            self.league_reward_badge,
            self.area_note_badge,
        ):
            effect = QGraphicsOpacityEffect(widget)
            effect.setOpacity(opacity)
            widget.setGraphicsEffect(effect)

    def _style_exp_farm_badge(self):
        """PoE1は省スペース、PoE2は強調枠付きで経験値ファームを示す。"""
        if str(self._current_zone_id or "").startswith("poe2_"):
            self.exp_farm_badge.setFixedHeight(22)
            self.exp_farm_badge.setStyleSheet(
                "color: #fff3b0; background: rgba(98, 67, 0, 220); "
                "border: 1px solid #ffd54f; border-radius: 4px; "
                "font-size: 12px; font-weight: bold; padding: 1px 4px;"
            )
            return
        self.exp_farm_badge.setFixedHeight(17)
        self.exp_farm_badge.setStyleSheet(
            "color: #ffd54f; background: transparent; border: none; "
            "font-size: 12px; font-weight: bold; padding: 0;"
        )

    def _update_league_reward_badge(self, mini_navi: dict, muted: bool) -> None:
        reward = mini_navi.get("league_bonus_reward")
        text = reward.get("text", "").strip() if isinstance(reward, dict) else ""
        show = bool(text) and not muted and not self.is_compact_mode()
        self.league_reward_badge.setVisible(show)
        if show:
            full_text = f"◆ {LEAGUE_BONUS_REWARD_LABEL}: {text}"
            note_width = (
                self.area_note_badge.sizeHint().width()
                if not self.area_note_badge.isHidden()
                else 0
            )
            available = max(120, self.width() - 118 - 72 - note_width)
            rendered = QFontMetrics(self.league_reward_badge.font()).elidedText(
                full_text, Qt.ElideRight, available - 14,
            )
            self.league_reward_badge.setMaximumWidth(available)
            self.league_reward_badge.setText(rendered)
            self.league_reward_badge.setToolTip(full_text)
        else:
            self.league_reward_badge.clear()
            self.league_reward_badge.setToolTip("")

    def update_content(
        self,
        mini_navi: dict | None,
        exp_guide: dict | None = None,
        muted: bool = False,
        zone_id: str | None = None,
        has_area_note: bool = False,
    ):
        previous_text = self._current_content.get("text") if isinstance(self._current_content, dict) else None
        incoming_text = mini_navi.get("text") if isinstance(mini_navi, dict) else None
        new_text = previous_text != incoming_text or self._current_zone_id != zone_id
        self._rendered_compact = self.is_compact_mode()
        self._current_content = mini_navi
        self._current_exp_guide = exp_guide
        self._muted_content = muted
        self._current_zone_id = zone_id
        self._current_has_area_note = bool(has_area_note)
        cfg = self.config()
        if not cfg.get("enabled", False):
            self.collapse_for_obs()
            return
        if not isinstance(mini_navi, dict):
            self.collapse_for_obs()
            return
        text = mini_navi.get("text", "") or ""
        if muted and text == self.WAITING_FOR_AREA_TEXT and self.is_compact_mode():
            text = self.COMPACT_WAITING_TEXT
        direction = mini_navi.get("direction", "none") or "none"
        # 既存configに max_lines=3 が保存されていても、みになび本文が欠けないよう最低4行は表示する。
        lines = [line for line in text.splitlines() if line.strip()]
        if not self.is_compact_mode():
            max_lines = max(4, min(int(cfg.get("max_lines", 4)), 6))
            lines = lines[:max_lines]
        if not lines and direction not in self.DIRECTION_ARROWS:
            self.collapse_for_obs()
            return

        arrow = self.DIRECTION_ARROWS.get(direction, "")
        self.arrow_label.setText(arrow)
        self.arrow_label.setVisible(bool(arrow))
        self.exp_label.setText(self._render_exp_guide(exp_guide))
        self.exp_label.setVisible(bool(exp_guide) and not self.is_compact_mode())
        show_exp_farm = mini_navi.get("exp_farm") is True and not muted and not self.is_compact_mode()
        self.exp_farm_badge.setVisible(show_exp_farm)
        self._style_exp_farm_badge()
        self.text_label.setAlignment(Qt.AlignCenter if muted else Qt.AlignVCenter | Qt.AlignLeft)
        self.text_label.setText("<br>".join(self._render_line(line) for line in lines))
        self.area_note_badge.setVisible(bool(has_area_note) and not muted)
        self._update_league_reward_badge(mini_navi, muted)
        self.metadata_row_widget.setVisible(
            not self.area_note_badge.isHidden() or not self.league_reward_badge.isHidden()
        )
        self.expand_from_obs()
        self.apply_settings(refresh_window_flags=False)
        # apply_settingsで保存済み幅へ戻した後の実幅を使って省略位置を確定する。
        self._update_league_reward_badge(mini_navi, muted)
        if new_text:
            self.text_scroll.verticalScrollBar().setValue(0)
        # 8px待機状態の上限を解除した直後に、Qtの大きなsizeHintが一瞬
        # 描画されないよう、完成geometryになってから本文を表示する。
        self.outer.show()
        self.show()
        self._refresh_topmost_state()
        self._apply_click_through()
        self._sync_lock_button()
        self._show_strong_opacity(restart_fade=True)

    def collapse_for_obs(self):
        """同じネイティブウィンドウを維持したまま、画面端へ極小透明で収納する。"""
        self._end_interaction(sync=False)
        self._fade_timer.stop()
        self._obs_waiting = True
        self.lock_button_window.hide()
        self.outer.hide()
        self.setMinimumSize(0, 0)
        self.setMaximumSize(self.OBS_WAITING_SIZE, self.OBS_WAITING_SIZE)
        available = self._available_screen_geometry()
        self.resize(self.OBS_WAITING_SIZE, self.OBS_WAITING_SIZE)
        self.move(available.right() - self.OBS_WAITING_SIZE + 1, available.bottom() - self.OBS_WAITING_SIZE + 1)
        self.setWindowOpacity(self.OBS_WAITING_OPACITY)
        self.show()

    def expand_from_obs(self):
        """OBS待機状態を解除し、保存済みのみになび表示へ戻す。"""
        if not self._obs_waiting:
            return
        self._obs_waiting = False
        self.setMaximumSize(16777215, 16777215)
        minimum = (0, 0) if self.is_compact_mode() else (220, 70)
        self.setMinimumSize(*minimum)

    def show_waiting_for_area(self):
        """街エリアでは、起動済みと分かる待機メッセージを表示する。"""
        self.update_content(
            {"text": self.WAITING_FOR_AREA_TEXT, "direction": "none"},
            muted=True,
        )

    def show_last_content_or_waiting(self):
        """街では前エリアの表示を維持し、履歴がない時だけ待機表示する。"""
        if isinstance(self._current_content, dict):
            self.update_content(
                self._current_content,
                self._current_exp_guide,
                muted=self._muted_content,
                zone_id=getattr(self, "_current_zone_id", None),
                has_area_note=getattr(self, "_current_has_area_note", False),
            )
            return
        self.show_waiting_for_area()

    def toggle_enabled(self):
        cfg = self._mutable_config()
        cfg["enabled"] = not bool(cfg.get("enabled", self.DEFAULT_CONFIG["enabled"]))
        self._save_parent_config()
        self.update_content(
            self._current_content,
            self._current_exp_guide,
            zone_id=getattr(self, "_current_zone_id", None),
            has_area_note=getattr(self, "_current_has_area_note", False),
        )

    def toggle_locked(self):
        # ロック切替で apply_settings() が保存済みサイズへ戻してしまわないよう、
        # いま画面に出ているジオメトリを先に保存する。
        self._remember_current_geometry_to_config()
        cfg = self._mutable_config()
        cfg["locked"] = not bool(cfg.get("locked", self.DEFAULT_CONFIG["locked"]))
        self._save_parent_config()
        self.apply_settings(refresh_window_flags=False)
        self._show_strong_opacity(restart_fade=bool(cfg.get("locked", True)))

    def _mutable_config(self) -> dict:
        parent_config = getattr(self.main_window, "config", {}) if self.main_window else {}
        return parent_config.setdefault("mini_guide_overlay", {})

    def is_compact_mode(self) -> bool:
        return self.config().get("display_mode", "standard") == "compact"

    def _geometry_config(self) -> dict:
        config = self._mutable_config()
        if self.is_compact_mode():
            return config.setdefault("compact_geometry", {})
        return config

    def _available_screen_geometry(self) -> QRect:
        screen = self.screen() or QApplication.primaryScreen()
        if screen is not None:
            return screen.availableGeometry()
        return QRect(0, 0, self.COMPACT_DEFAULT_WIDTH, self.COMPACT_DEFAULT_HEIGHT)

    def _visible_geometry(self, geometry: dict, cfg: dict) -> QRect:
        """保存位置を有効な画面内へ収め、完全に画面外なら既定位置へ戻す。"""
        position = geometry.get("position")
        if not isinstance(position, dict):
            position = cfg.get("position")
        if not isinstance(position, dict):
            position = self.DEFAULT_CONFIG["position"]

        def integer(value, default):
            try:
                return int(value)
            except (TypeError, ValueError, OverflowError):
                return default

        width = integer(
            geometry.get("width", cfg.get("width")), self.DEFAULT_CONFIG["width"],
        )
        height = integer(
            geometry.get("height", cfg.get("height")), self.DEFAULT_CONFIG["height"],
        )
        if width <= 0:
            width = self.DEFAULT_CONFIG["width"]
        if height <= 0:
            height = self.DEFAULT_CONFIG["height"]
        saved = {
            "x": integer(position.get("x"), self.DEFAULT_CONFIG["position"]["x"]),
            "y": integer(position.get("y"), self.DEFAULT_CONFIG["position"]["y"]),
            "width": width,
            "height": height,
        }
        screens = [screen.availableGeometry() for screen in QApplication.screens()]
        fitted = fit_saved_window_geometry(
            saved, screens, minimum_width=220, minimum_height=70,
        )
        if fitted is not None:
            return fitted

        available = QApplication.primaryScreen().availableGeometry()
        fallback = {
            **saved,
            "x": available.x() + self.DEFAULT_CONFIG["position"]["x"],
            "y": available.y() + self.DEFAULT_CONFIG["position"]["y"],
        }
        return fit_saved_window_geometry(
            fallback, (available,), minimum_width=220, minimum_height=70,
        ) or QRect(available.topLeft(), available.size())

    def _save_parent_config(self):
        if self.main_window and hasattr(self.main_window, "config"):
            ConfigManager.save_config(self.main_window.config)
            if hasattr(self.main_window, "_refresh_mini_navi_toggle"):
                self.main_window._refresh_mini_navi_toggle()

    def is_main_window_hidden(self) -> bool:
        return bool(self.main_window and getattr(self.main_window, "_hidden_for_mini_navi", False))

    def toggle_main_window(self):
        if not self.main_window:
            return
        if self.is_main_window_hidden():
            if hasattr(self.main_window, "restore_from_mini_navi"):
                self.main_window.restore_from_mini_navi()
        elif hasattr(self.main_window, "hide_for_mini_navi"):
            self.main_window.hide_for_mini_navi()

    def _remember_current_geometry_to_config(self):
        cfg = self._geometry_config()
        cfg["position"] = {"x": self.x(), "y": self.y()}
        cfg["width"] = self.width()
        cfg["height"] = self.height()

    def _save_geometry_to_config(self):
        self._remember_current_geometry_to_config()
        self._save_parent_config()

    def eventFilter(self, watched, event):
        drag_widgets = tuple(
            widget for widget in (
                getattr(self, "outer", None),
                getattr(self, "arrow_label", None),
                getattr(self, "exp_label", None),
                getattr(self, "exp_farm_badge", None),
                getattr(self, "text_label", None),
                getattr(self, "metadata_row_widget", None),
                getattr(self, "league_reward_badge", None),
                getattr(self, "area_note_badge", None),
                self.text_scroll.viewport() if hasattr(self, "text_scroll") else None,
            ) if widget is not None
        )
        if watched in drag_widgets:
            if event.type() == QEvent.UngrabMouse:
                self._end_interaction()
            event_type = event.type()
            if event_type == QEvent.MouseButtonPress:
                pos = watched.mapTo(self, event.position().toPoint())
                if self._handle_overlay_press(event, pos):
                    return True
            if event_type == QEvent.MouseMove:
                pos = watched.mapTo(self, event.position().toPoint())
                if self._handle_overlay_move(event, pos):
                    return True
            if event_type == QEvent.MouseButtonRelease:
                pos = watched.mapTo(self, event.position().toPoint())
                if self._handle_overlay_release(event, pos):
                    return True
        return super().eventFilter(watched, event)

    def mousePressEvent(self, event: QMouseEvent):
        if self._handle_overlay_press(event, event.position().toPoint()):
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent):
        if self._handle_overlay_move(event, event.position().toPoint()):
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent):
        if self._handle_overlay_release(event, event.position().toPoint()):
            return
        super().mouseReleaseEvent(event)

    def _handle_overlay_press(self, event: QMouseEvent, pos: QPoint) -> bool:
        if self.config().get("locked", True):
            return False
        if event.button() != Qt.LeftButton:
            return False
        edges = "" if self.is_compact_mode() else self._hit_test_edges(pos)
        if edges:
            self._resize_edges = edges
            self._resize_start_pos = event.globalPosition().toPoint()
            self._resize_start_geom = self.geometry()
        else:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
        self._show_strong_opacity(restart_fade=False)
        event.accept()
        return True

    def _handle_overlay_move(self, event: QMouseEvent, pos: QPoint) -> bool:
        if self._interaction_active() and not event.buttons() & Qt.LeftButton:
            self._end_interaction()
        if self.config().get("locked", True):
            self.unsetCursor()
            return False
        if self._resize_edges and self._resize_start_geom is not None and event.buttons() & Qt.LeftButton:
            self._resize_window(event.globalPosition().toPoint())
            event.accept()
            return True
        if self._drag_pos is not None and event.buttons() & Qt.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()
            return True
        self._update_resize_cursor(pos)
        return False

    def _interaction_active(self):
        return self._drag_pos is not None or bool(self._resize_edges)

    def _end_interaction(self, *, sync=True):
        if not self._interaction_active():
            return False
        self._drag_pos = None
        self._resize_edges = ""
        self._resize_start_pos = None
        self._resize_start_geom = None
        self._save_geometry_to_config()
        if sync:
            self._fit_height_to_content()
            self._sync_lock_button()
            self._refresh_topmost_state()
            self._maybe_start_fade_timer()
        return True

    def _handle_overlay_release(self, event: QMouseEvent, pos: QPoint) -> bool:
        if event.button() == Qt.LeftButton and self._end_interaction():
            self._update_resize_cursor(pos)
            event.accept()
            return True
        return False

    def enterEvent(self, event):
        self._show_strong_opacity(restart_fade=False)
        super().enterEvent(event)

    def leaveEvent(self, event):
        if not self._resize_edges:
            self.unsetCursor()
        self._maybe_start_fade_timer()
        super().leaveEvent(event)

    def moveEvent(self, event):
        self._sync_lock_button()
        super().moveEvent(event)

    def resizeEvent(self, event):
        self._update_text_width_for_current_size()
        self._sync_lock_button()
        super().resizeEvent(event)

    def event(self, event):
        if event.type() == QEvent.UngrabMouse and hasattr(self, "_drag_pos"):
            self._end_interaction()
        return super().event(event)

    def hideEvent(self, event):
        self._end_interaction(sync=False)
        self.lock_button_window.hide()
        super().hideEvent(event)

    def closeEvent(self, event):
        if not self._obs_waiting:
            self._save_geometry_to_config()
        self.lock_button_window.close()
        super().closeEvent(event)

    def _apply_window_flags(self):
        was_visible = self.isVisible()
        lock_was_visible = self.lock_button_window.isVisible()
        self.setWindowFlags(_with_optional_mini_always_on_top(Qt.Window | Qt.FramelessWindowHint, self.main_window))
        self.setWindowTitle(self.OBS_WINDOW_TITLE)
        self.lock_button_window.setWindowFlags(_with_optional_mini_always_on_top(Qt.Tool | Qt.FramelessWindowHint, self.main_window))
        if was_visible:
            self.show()
        if lock_was_visible:
            self.lock_button_window.show()
        self._last_topmost_state = None
        self._refresh_topmost_state()

    def _configure_topmost_monitor(self):
        mode = _mini_topmost_mode(self.main_window)
        should_poll = (
            mode == MINI_TOPMOST_POE_ONLY
            and bool(self.config().get("enabled", False))
        )
        if should_poll:
            self._topmost_timer.start()
        else:
            self._topmost_timer.stop()
        self._refresh_topmost_state()

    def _poe_is_active_context(self) -> bool:
        foreground = get_foreground_window()
        self._last_topmost_foreground = foreground
        if not foreground:
            self._last_topmost_foreground_kind = "none"
            return False
        own_windows = {int(self.winId()), int(self.lock_button_window.winId())}
        checklist = getattr(self.main_window, "act4_checklist_window", None)
        if checklist is not None:
            own_windows.add(int(checklist.winId()))
        if int(foreground) in own_windows:
            self._last_topmost_foreground_kind = "mini_navi"
            foreground = get_next_visible_window_after(
                foreground,
                skip_current_process=True,
            )
            if foreground and is_path_of_exile_window(foreground):
                self._last_topmost_foreground_kind = "mini_navi_over_poe"
                return True
            return False
        is_poe = bool(is_path_of_exile_window(foreground))
        self._last_topmost_foreground_kind = "poe" if is_poe else "other"
        return is_poe

    def _refresh_topmost_state(self):
        now = time.perf_counter()
        tick_gap_ms = None
        if self._last_topmost_tick_at is not None:
            tick_gap_ms = round((now - self._last_topmost_tick_at) * 1000, 3)
        self._last_topmost_tick_at = now
        mode = _mini_topmost_mode(self.main_window)
        if mode == MINI_TOPMOST_ALWAYS:
            desired = True
        elif mode == MINI_TOPMOST_NEVER:
            desired = False
        else:
            desired = self._poe_is_active_context()
            if not desired and self._interaction_active() and self._last_topmost_state is True:
                return  # Keep the held window above until the local gesture ends.
        if desired == self._last_topmost_state:
            return
        previous = self._last_topmost_state
        foreground = self._last_topmost_foreground
        overlay_before = native_window_z_order_state(self, foreground)
        lock_before = native_window_z_order_state(self.lock_button_window, foreground)
        overlay_updated = set_native_window_topmost(self, desired)
        lock_updated = set_native_window_topmost(self.lock_button_window, desired)
        checklist = getattr(self.main_window, "act4_checklist_window", None)
        checklist_updated = True
        if checklist is not None:
            checklist_updated = set_native_window_topmost(checklist, desired)
        overlay_after = native_window_z_order_state(self, foreground)
        lock_after = native_window_z_order_state(self.lock_button_window, foreground)
        if sys.platform == "win32":
            record_mini_navi_topmost_event(
                "transition",
                mode=mode,
                previous=previous,
                desired=desired,
                tick_gap_ms=tick_gap_ms,
                foreground_kind=self._last_topmost_foreground_kind,
                overlay_updated=overlay_updated,
                lock_updated=lock_updated,
                overlay_topmost_before=overlay_before["topmost"],
                overlay_topmost_after=overlay_after["topmost"],
                lock_topmost_before=lock_before["topmost"],
                lock_topmost_after=lock_after["topmost"],
                foreground_above_overlay=overlay_after["foreground_above"],
                foreground_above_lock=lock_after["foreground_above"],
            )
        native_state_matches = (
            overlay_after["topmost"] is desired
            and lock_after["topmost"] is desired
        )
        if sys.platform != "win32" or (
            overlay_updated and lock_updated and checklist_updated and native_state_matches
        ):
            self._last_topmost_state = desired
        self._topmost_diagnostic_generation += 1
        generation = self._topmost_diagnostic_generation
        if (
            sys.platform == "win32"
            and previous is True
            and desired is False
            and overlay_updated
            and lock_updated
        ):
            for delay_ms in (100, 500, 1500, 3000):
                QTimer.singleShot(
                    delay_ms,
                    lambda delay_ms=delay_ms: self._record_topmost_z_order_sample(
                        generation,
                        now,
                        delay_ms,
                    ),
                )

    def _record_topmost_z_order_sample(self, generation, started_at, requested_delay_ms):
        if generation != self._topmost_diagnostic_generation:
            return
        foreground = get_foreground_window()
        overlay = native_window_z_order_state(self, foreground)
        lock = native_window_z_order_state(self.lock_button_window, foreground)
        foreground_kind = "none"
        if foreground:
            foreground_kind = (
                "mini_navi"
                if int(foreground) in {int(self.winId()), int(self.lock_button_window.winId())}
                else "poe" if is_path_of_exile_window(foreground) else "other"
            )
        record_mini_navi_topmost_event(
            "z_order_sample",
            requested_delay_ms=requested_delay_ms,
            actual_delay_ms=round((time.perf_counter() - started_at) * 1000, 3),
            foreground_kind=foreground_kind,
            overlay_topmost=overlay["topmost"],
            lock_topmost=lock["topmost"],
            foreground_above_overlay=overlay["foreground_above"],
            foreground_above_lock=lock["foreground_above"],
        )

    def _hit_test_edges(self, pos: QPoint) -> str:
        margin = self._resize_margin
        edges = ""
        if pos.x() <= margin:
            edges += "l"
        elif pos.x() >= self.width() - margin:
            edges += "r"
        if pos.y() <= margin:
            edges += "t"
        elif pos.y() >= self.height() - margin:
            edges += "b"
        return edges

    def _update_resize_cursor(self, pos: QPoint):
        if self.config().get("locked", True) or self.is_compact_mode():
            self.unsetCursor()
            return
        edges = self._hit_test_edges(pos)
        if edges in ("lt", "rb"):
            self.setCursor(Qt.SizeFDiagCursor)
        elif edges in ("rt", "lb"):
            self.setCursor(Qt.SizeBDiagCursor)
        elif edges in ("l", "r"):
            self.setCursor(Qt.SizeHorCursor)
        elif edges in ("t", "b"):
            self.setCursor(Qt.SizeVerCursor)
        else:
            self.unsetCursor()

    def _resize_window(self, global_pos: QPoint):
        delta = global_pos - self._resize_start_pos
        geom = QRect(self._resize_start_geom)
        min_w = self.minimumWidth()
        min_h = self.minimumHeight()

        if "l" in self._resize_edges:
            new_left = geom.left() + delta.x()
            if geom.right() - new_left + 1 >= min_w:
                geom.setLeft(new_left)
        if "r" in self._resize_edges:
            geom.setRight(max(geom.left() + min_w - 1, geom.right() + delta.x()))
        if "t" in self._resize_edges:
            new_top = geom.top() + delta.y()
            if geom.bottom() - new_top + 1 >= min_h:
                geom.setTop(new_top)
        if "b" in self._resize_edges:
            geom.setBottom(max(geom.top() + min_h - 1, geom.bottom() + delta.y()))
        self.setGeometry(geom)
        self._update_text_width_for_current_size()
        self._fit_height_to_content()
        self._sync_lock_button()

    def _update_text_width_for_current_size(self):
        """ウィンドウ幅に合わせて本文ラベル幅を更新する。"""
        if not hasattr(self, "text_label") or not hasattr(self, "arrow_label"):
            return
        if not self.is_compact_mode():
            self.text_label.setFixedWidth(max(150, self.width() - self.arrow_label.width() - 72))
            return

        # The compact scroll area owns the label width.

    def _fit_height_to_content(self):
        """フォントサイズ変更時に本文が切れない高さまで自動拡張する。"""
        if self.is_compact_mode():
            if not self._interaction_active() and not self._obs_waiting:
                self._fit_compact_content()
            return
        self._update_text_width_for_current_size()
        self.text_label.adjustSize()
        margins = self.outer.layout().contentsMargins()
        left_column_height = self.arrow_label.sizeHint().height()
        if self.exp_label.isVisible():
            left_column_height += self.exp_label.sizeHint().height()
        metadata_height_delta = (
            max(
                0,
                self.metadata_row_widget.height()
                - self.STANDARD_METADATA_ROW_HEIGHT,
            )
            if not self.metadata_row_widget.isHidden()
            else 0
        )
        base_needed_height = max(
            self.minimumHeight(),
            self.text_label.sizeHint().height()
            + margins.top()
            + margins.bottom()
            + 14,
            left_column_height
            + margins.top()
            + margins.bottom()
            + 4,
        )
        if metadata_height_delta:
            base_needed_height = max(
                base_needed_height,
                self.DEFAULT_CONFIG["height"],
            )
        needed_height = base_needed_height + metadata_height_delta
        if needed_height > self.height():
            self.resize(self.width(), needed_height)
            self._sync_lock_button()

    def _compact_control_width(self):
        main = self.main_window
        act4 = bool(main and getattr(main, "is_act4_checklist_available_context", lambda: False)())
        return 29 + (32 if act4 else 0) + (26 if self.config().get("show_lock_button", True) else 0)

    def _fit_compact_content(self):
        position = self._geometry_config().get("position")
        if isinstance(position, dict) and "x" in position and "y" in position:
            anchor = QPoint(int(position["x"]), int(position["y"]))
        else:
            anchor = None
        screen = QApplication.screenAt(anchor) if anchor is not None else None
        available = screen.availableGeometry() if screen is not None else self._available_screen_geometry()
        self.outer.layout().setContentsMargins(6, 4, self._compact_control_width() + 8, 4)
        margins = self.outer.layout().contentsMargins()
        horizontal = margins.left() + margins.right()
        vertical = margins.top() + margins.bottom() + 2 * self.outer.frameWidth()
        arrow_width = 44 if not self.arrow_label.isHidden() else 0
        cfg = self.config()
        doc = QTextDocument()
        doc.setDocumentMargin(0)
        doc.setDefaultFont(self.text_label.font())
        doc.setHtml(self.text_label.text())
        # Allow for QLabel versus QTextDocument rounding and frame insets.
        preferred = int(doc.idealWidth() + 1) + horizontal + arrow_width + 22
        width_cap = min(available.width(), max(250, min(650, int(available.width() * .8))))
        badge = self.area_note_badge.sizeHint().height() + 5 if not self.area_note_badge.isHidden() else 0
        width = min(width_cap, max(horizontal + arrow_width + 24, preferred, self.area_note_badge.sizeHint().width() + horizontal if badge else 0))
        content_width = max(1, width - horizontal - arrow_width)
        doc.setTextWidth(content_width)
        self.text_label.setMinimumHeight(0)
        body = max(int(doc.size().height() + 2), self.text_label.heightForWidth(max(1, content_width - 2)) + 2)
        max_body = max(24, available.height() - vertical - badge)
        overflowing = body > max_body
        self.text_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded if overflowing else Qt.ScrollBarAlwaysOff)
        self.lock_button_window.button.setToolTip("解除してスクロールできます" if overflowing and cfg.get("locked", True) else "みになびのロックを切り替えます")
        if overflowing:
            doc.setTextWidth(max(1, content_width - self.text_scroll.verticalScrollBar().sizeHint().width()))
            body = max(int(doc.size().height() + 2), self.text_label.heightForWidth(max(1, int(doc.textWidth()) - 2)) + 2)
        self.text_label.setMinimumHeight(body)
        height = min(available.height(), vertical + badge + max(24, body) + 2)
        self.setMinimumSize(0, 0)
        self.resize(width, height)
        if anchor is None:
            anchor = QPoint(available.x() + (available.width() - width) // 2, available.bottom() - height + 1)
        x = max(available.left(), min(anchor.x(), available.right() - self.width() + 1))
        y = max(available.top(), min(anchor.y(), available.bottom() - self.height() + 1))
        self.move(x, y)

    def _render_exp_guide(self, exp_guide: dict | None) -> str:
        if not isinstance(exp_guide, dict):
            return ""
        player_level = exp_guide.get("player_level")
        enemy_level = exp_guide.get("enemy_level")
        status = html.escape(str(exp_guide.get("status", "")))
        if not player_level or not enemy_level or not status:
            return ""
        return (
            f"<span style='color:#dddddd;'>自Lv.{int(player_level)} / 敵Lv.{int(enemy_level)}</span><br>"
            f"<b>{status}</b>"
        )

    def _render_line(self, line: str) -> str:
        rendered = html.escape(str(line))
        rendered = re.sub(
            r"&lt;span style=(?:&#x27;|&quot;)\s*color:\s*(#[0-9a-fA-F]{3,8})\s*;?\s*(?:&#x27;|&quot;)\s*&gt;",
            r"<span style='color:\1'>",
            rendered,
            flags=re.IGNORECASE,
        )
        rendered = rendered.replace("&lt;/span&gt;", "</span>")
        for key in self.IMAGE_ICONS:
            rendered = rendered.replace(f"[{key}]", self._image_icon_html(key))
        for key, icon in self.ICONS.items():
            rendered = rendered.replace(f"[{key}]", f"<span style='color:#7db7ff;'>{icon}</span>")
        return self._preserve_html_spaces(rendered)

    def _assets_dir(self) -> str:
        """assetsフォルダのパス（exeフォルダ優先 → _MEIPASS）。"""
        if getattr(sys, 'frozen', False):
            exe_dir = os.path.dirname(sys.executable)
            exe_assets = os.path.join(exe_dir, "assets")
            if os.path.exists(exe_assets):
                return exe_assets
            return os.path.join(getattr(sys, '_MEIPASS', exe_dir), "assets")
        return os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "assets")

    def _image_icon_html(self, key: str) -> str:
        filename = self.IMAGE_ICONS.get(key)
        if not filename:
            return ""
        path = os.path.join(self._assets_dir(), "icons", filename)
        if not os.path.exists(path):
            return ""
        src = path.replace("\\", "/")
        # QLabelのRichText内で本文と高さを揃えやすいよう、16px固定でインライン表示する。
        return f"<img src='{html.escape(src, quote=True)}' width='16' height='16'>"

    def _preserve_html_spaces(self, rendered: str) -> str:
        """HTMLタグ内は触らず、本文側の半角スペースを表示上も保持する。"""
        parts = re.split(r"(<[^>]+>)", rendered)
        preserved = []
        for part in parts:
            if part.startswith("<") and part.endswith(">"):
                preserved.append(part)
            else:
                preserved.append(
                    part
                    .replace("\t", "&nbsp;&nbsp;&nbsp;&nbsp;")
                    .replace("\u00a0", "&nbsp;")
                    .replace(" ", "&nbsp;")
                )
        return "".join(preserved)

    def _strong_opacity(self) -> float:
        # 通常表示時はウィンドウ全体を透過しない。
        # 透明度は背景alpha/text opacityで制御し、100%設定時に完全不透明になるようにする。
        return 1.0

    def _idle_opacity(self) -> float:
        cfg = self.config()
        return max(0.15, min(float(cfg.get("faded_opacity", 0.38)), self._strong_opacity()))

    def _show_strong_opacity(self, restart_fade: bool = False):
        self._fade_timer.stop()
        self.setWindowOpacity(self._strong_opacity())
        self.lock_button_window.setWindowOpacity(self._strong_opacity())
        if restart_fade:
            self._maybe_start_fade_timer()

    def _fade_to_idle_opacity(self):
        cfg = self.config()
        if not cfg.get("fade_enabled", True) or not cfg.get("locked", True):
            return
        self.setWindowOpacity(self._idle_opacity())
        # 鍵は見失わないよう本体より少し濃くする。
        self.lock_button_window.setWindowOpacity(max(self._idle_opacity(), 0.65))

    def _maybe_start_fade_timer(self):
        cfg = self.config()
        if not self.isVisible() or not cfg.get("fade_enabled", True) or not cfg.get("locked", True):
            return
        self._fade_timer.start(max(500, int(cfg.get("fade_delay_ms", 3500))))

    def _sync_lock_button(self):
        if hasattr(self, "lock_button_window"):
            self.lock_button_window.sync_from_overlay()

    def _apply_click_through(self):
        cfg = self.config()
        enabled = bool(cfg.get("locked", True) and cfg.get("click_through_when_locked", True))
        if sys.platform == 'win32':
            import ctypes
            hwnd = int(self.winId())
            GWL_EXSTYLE = -20
            WS_EX_TRANSPARENT = 0x00000020
            WS_EX_LAYERED = 0x00080000
            SWP_NOMOVE = 0x0002
            SWP_NOSIZE = 0x0001
            SWP_NOZORDER = 0x0004
            SWP_FRAMECHANGED = 0x0020
            user32 = ctypes.windll.user32
            style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            if enabled:
                style |= WS_EX_TRANSPARENT | WS_EX_LAYERED
            else:
                style &= ~WS_EX_TRANSPARENT
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)
            user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_FRAMECHANGED)
        else:
            self.setWindowFlag(Qt.WindowTransparentForInput, enabled)
