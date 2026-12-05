"""Compact navigation shell for the existing PoENavi panels."""
import os

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea,
    QSizePolicy, QStackedWidget, QToolButton, QVBoxLayout, QWidget,
)


class DashboardNavigation(QWidget):
    page_changed = Signal(str)
    PAGES = {
        "home": "ホーム",
        "guide": "攻略",
        "timer": "タイマー",
        "map": "マップ",
        "gem": "ジェム",
        "settings": "設定",
    }

    def __init__(self, open_settings, show_home, accent, parent=None):
        super().__init__(parent)
        self.current_page = "home"
        self.buttons = {}
        self.hosts = {}
        self.scroll_areas = {}
        self.notices = {}
        self.embedded_cards = {}
        self.setStyleSheet(f"""
            QFrame#dashboardRail {{ background: rgba(28,34,28,166); border-right: 1px solid #485346; }}
            QPushButton#dashboardSetup {{ background: #c5eaa3; color: #1b2818; font-weight: bold; }}
            QPushButton#dashboardSetup:hover {{ background: #e0f5cb; }}
            QToolButton[dashboardNav="true"], QPushButton[dashboardAction="true"] {{
                color: #e6ebe3; background: transparent; border: 2px solid transparent;
                border-radius: 4px; padding: 2px; font-size: 11px;
            }}
            QPushButton[dashboardAction="true"] {{ border-color: #708169; font-size: 13px; padding: 4px 10px; }}
            QToolButton[dashboardNav="true"]:hover, QPushButton[dashboardAction="true"]:hover {{ background: #303a2e; }}
            QToolButton[dashboardNav="true"]:checked {{ color: {accent}; background: #2c392a; border-color: #728c66; }}
            QToolButton[dashboardNav="true"]:focus, QPushButton[dashboardAction="true"]:focus {{ border-color: #e4f1da; }}
            QLabel[dashboardLabel="true"] {{ color: #e6ebe3; background: transparent; }}
        """)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 14, 8)
        outer.setSpacing(10)
        self.rail = QFrame()
        self.rail.setObjectName("dashboardRail")
        self.rail.setFixedWidth(66)
        rail_layout = QVBoxLayout(self.rail)
        rail_layout.setContentsMargins(5, 5, 5, 5)
        rail_layout.setSpacing(3)
        rail_view = QScrollArea()
        rail_view.setFrameShape(QFrame.NoFrame)
        rail_view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        rail_view.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        rail_view.setFixedWidth(66)
        rail_view.setWidget(self.rail)
        rail_view.setWidgetResizable(True)
        rail_view.setFocusPolicy(Qt.NoFocus)
        rail_view.viewport().setStyleSheet("background: transparent;")
        outer.addWidget(rail_view)
        self.stack = QStackedWidget()
        self.stack.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        outer.addWidget(self.stack, 1)
        for key, title in self.PAGES.items():
            button = QToolButton()
            button.setProperty("dashboardNav", True)
            button.setText(title)
            button.setIcon(self._icon(key, accent))
            button.setIconSize(QSize(15, 15))
            button.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            button.setAccessibleName(title)
            button.setToolTip("ジェム取得" if key == "gem" else title)
            button.setMinimumSize(QSize(44, 44))
            button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            button.setFocusPolicy(Qt.StrongFocus)
            rail_layout.addWidget(button)
            self.buttons[key] = button
            button.setCheckable(True)
            button.clicked.connect(lambda _checked=False, page=key: self.select(page))
            scroll = QScrollArea()
            scroll.setFrameShape(QFrame.NoFrame)
            scroll.setWidgetResizable(True)
            if key == "settings":
                scroll.setFocusPolicy(Qt.NoFocus)
            scroll.setStyleSheet("QScrollArea { background: transparent; }")
            scroll.viewport().setStyleSheet("background: transparent;")
            host = QWidget()
            host.setStyleSheet("background: transparent;")
            layout = QVBoxLayout(host)
            if key == "settings":
                layout.setContentsMargins(0, 0, 0, 0)
                layout.setSpacing(0)
            else:
                layout.setContentsMargins(2, 4, 3, 4)
                layout.setSpacing(6)
            scroll.setWidget(host)
            self.hosts[key] = host
            self.scroll_areas[key] = scroll
            self.stack.addWidget(scroll)
            if key not in ("home", "settings"):
                notice = self._label()
                notice.hide()
                self.notices[key] = notice
        divider = QFrame()
        divider.setFixedHeight(1)
        divider.setStyleSheet("background: #485346;")
        rail_layout.addSpacing(5)
        rail_layout.addWidget(divider)
        rail_layout.addSpacing(5)
        self.utility_group = QWidget()
        self.utility_layout = QVBoxLayout(self.utility_group)
        self.utility_layout.setContentsMargins(0, 0, 0, 0)
        self.utility_layout.setSpacing(3)
        rail_layout.addWidget(self.utility_group)
        divider.hide()
        self.utility_divider = divider
        self.utility_group.hide()
        rail_layout.addStretch()
        self.buttons["home"].setChecked(True)

        # Apply the focus chain again once this shell belongs to MainWindow.
        self._set_navigation_tab_order()
        layout = self.hosts["home"].layout()
        layout.setContentsMargins(12, 15, 12, 12)
        self.home_heading = self._label("ホーム", 16, bold=True)
        layout.addWidget(self.home_heading)
        layout.addSpacing(5)
        self.home_primary_card = self.feature_card("dashboardHomePrimary")
        primary = QVBoxLayout(self.home_primary_card)
        primary.setContentsMargins(14, 12, 14, 12)
        primary.setSpacing(8)
        layout.addWidget(self.home_primary_card)
        self.home_title = self._label(size=21, bold=True)
        primary.addWidget(self.home_title)
        self.home_detail = self._label()
        primary.addWidget(self.home_detail)
        self.settings_cta = self._action("設定を開く", open_settings)
        self.settings_cta.setObjectName("dashboardSetup")
        self.settings_cta.setStyleSheet("""
            QPushButton { background-color: #c5eaa3; color: #1b2818; font-weight: bold; border: 2px solid #c5eaa3; }
            QPushButton:hover { background-color: #e0f5cb; }
            QPushButton:focus { border-color: #ffffff; }
        """)
        primary.addWidget(self.settings_cta, 0, Qt.AlignLeft)
        self.guide_cta = self._action("攻略を開く", lambda: self.select("guide", focus=True))
        primary.addWidget(self.guide_cta, 0, Qt.AlignLeft)
        layout.addSpacing(3)
        self.home_timer_card = self.feature_card("dashboardHomeTimer")
        clock = QHBoxLayout(self.home_timer_card)
        clock.setContentsMargins(14, 6, 10, 6)
        self.home_timer = self._label(size=14)
        self._home_timer_original_style = self.home_timer.styleSheet()
        clock.addWidget(self.home_timer, 1)
        self.home_timer_action = self._action("タイマーを開く", lambda: self.select("timer", focus=True))
        clock.addWidget(self.home_timer_action)
        layout.addWidget(self.home_timer_card)
        self.classic_appearance = os.environ.get("POENAVI_DASHBOARD_CLASSIC") == "1"
        if not self.classic_appearance:
            for control, primary in ((self.settings_cta, True), (self.guide_cta, True), (self.home_timer_action, False)):
                self.style_action_role(control, primary=primary)
        layout.addStretch()
        self.apply_card_opacity(100)
        self.compact_home = self._action("ホーム", show_home)
        self.compact_home.hide()

    @staticmethod
    def style_action_role(control, *, primary=False):
        surface, text, border = ("#b0ff7b", "#182013", "#83ad61") if primary else ("#252825", "#eceeeb", "#646b63")
        hover = "#d0ffaf" if primary else "#343b33"
        control.setStyleSheet(f"""
            QPushButton {{ background: {surface}; color: {text}; border: 1px solid {border};
                border-radius: 4px; padding: 4px 8px; font-weight: 600; }}
            QPushButton:hover {{ background: {hover}; }}
            QPushButton:pressed {{ background: #475143; color: #ffffff; }}
            QPushButton:checked {{ background: #2c392a; color: #b0ff7b; border-color: #8cad78; }}
            QPushButton:focus {{ border: 2px solid #ffffff; padding: 3px 7px; }}
            QPushButton:disabled {{ background: #242724; color: #aab1a8; border-color: #555b54; }}
        """)

    @staticmethod
    def feature_card(name):
        card = QFrame()
        card.setObjectName(name)
        DashboardNavigation.style_feature_card(card)
        return card

    @staticmethod
    def style_feature_card(card, opacity=100, *, classic=True):
        # Keep the same low-contrast surface as Guide without brightening the overlay.
        alpha = int(max(0, min(100, opacity)) / 100 * 170)
        edge = int(max(0, min(100, opacity)) / 100 * 100)
        surface = f"22,32,23,{alpha}" if classic else f"0,0,0,{int(opacity / 100 * 96)}"
        outline = f"122,155,107,{edge}" if classic else f"176,255,123,{edge}"
        card.setStyleSheet(f"#{card.objectName()} {{ background-color: rgba({surface}); "
                           f"border: 1px solid rgba({outline}); border-radius: 7px; }}")

    def apply_card_opacity(self, opacity):
        opacity = max(0, min(100, opacity))
        for card in (self.home_primary_card, self.home_timer_card, getattr(self, "timer_card", None), *self.embedded_cards.values()):
            if card is not None:
                self.style_feature_card(card, opacity, classic=self.classic_appearance)
        clock_style = self._home_timer_original_style
        if not self.classic_appearance:
            clock_style += " color: #b0ff7b;"
        self.home_timer.setStyleSheet(clock_style)

    def _set_navigation_tab_order(self):
        buttons = list(self.buttons.values())
        for first, second in zip(buttons, buttons[1:]):
            QWidget.setTabOrder(first, second)

    @staticmethod
    def _icon(key, accent):
        # Draw at 2x so the six symbols don't depend on the system's glyph fallback.
        icon = QIcon()
        paths = {
            "home": (((2, 7), (7.5, 2), (13, 7), (13, 13), (2, 13), (2, 7)), ((6, 13), (6, 9), (9, 9), (9, 13))),
            "guide": (((3, 2), (12, 2), (12, 13), (3, 13), (3, 2)), ((5, 5), (10, 5)), ((5, 8), (10, 8))),
            "timer": (((7.5, 4), (7.5, 7.5), (10, 9)),),
            "map": (((2, 3), (6, 2), (9, 4), (13, 3), (13, 12), (9, 13), (6, 11), (2, 12), (2, 3)), ((6, 2), (6, 11)), ((9, 4), (9, 13))),
            "gem": (((2, 5), (4, 2), (11, 2), (13, 5), (7.5, 13), (2, 5), (13, 5)),),
            "settings": (((2, 4), (13, 4)), ((2, 8), (13, 8)), ((2, 12), (13, 12)), ((5, 2), (5, 6)), ((10, 6), (10, 10)), ((6, 10), (6, 14))),
            "memo": (((3, 2), (9, 2), (12, 5), (12, 13), (3, 13), (3, 2)), ((9, 2), (9, 5), (12, 5)), ((5, 8), (10, 8)), ((5, 10), (9, 10))),
            "search": (((9, 9), (13, 13)),),
            "sheets": (((2, 2), (13, 2), (13, 13), (2, 13), (2, 2)), ((3, 11), (6, 7), (8, 10), (10, 8), (12, 11))),
        }
        for state, color in ((QIcon.Off, "#e6ebe3"), (QIcon.On, accent)):
            image = QPixmap(30, 30)
            image.setDevicePixelRatio(2)
            image.fill(Qt.transparent)
            painter = QPainter(image)
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(QPen(QColor(color), 1.15, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            if key == "timer":
                painter.drawEllipse(QRectF(2, 2, 11, 11))
            elif key == "search":
                painter.drawEllipse(QRectF(2, 2, 8, 8))
            elif key == "sheets":
                painter.drawEllipse(QRectF(9, 4, 1.6, 1.6))
            for path in paths[key]:
                painter.drawPolyline(QPolygonF([QPointF(x, y) for x, y in path]))
            painter.end()
            icon.addPixmap(image, QIcon.Normal, state)
        return icon

    @staticmethod
    def _label(text="", size=13, *, bold=False):
        label = QLabel(text)
        label.setProperty("dashboardLabel", True)
        label.setTextFormat(Qt.PlainText)
        label.setWordWrap(True)
        label.setStyleSheet(f"font-size: {size}px; font-weight: {700 if bold else 400};")
        return label

    @staticmethod
    def _action(text, callback):
        button = QPushButton(text)
        button.setProperty("dashboardAction", True)
        button.setMinimumHeight(44)
        button.clicked.connect(callback)
        return button

    def select(self, key, *, focus=False):
        self.current_page = key
        button = self.buttons[key]
        for page in self.hosts:
            self.buttons[page].setChecked(page == key)
        self.stack.setCurrentWidget(self.scroll_areas[key])
        if focus:
            button.setFocus(Qt.OtherFocusReason)
        self.page_changed.emit(key)

    def set_gem_available(self, available):
        if not available and self.current_page == "gem":
            self.select("home", focus=True)
        self.buttons["gem"].setVisible(available)

    def update_home(self, configured, path_valid, poe_label, zone, objective):
        if not configured:
            title = f"{poe_label} のログを設定する"
            detail = f"基本設定で {poe_label} 用の Client.txt を選ぶと、現在地と攻略を表示できます。"
            cta_text = f"{poe_label} のログを設定"
        elif not path_valid:
            title = f"{poe_label} のログファイルが見つかりません"
            detail = f"設定済みの {poe_label} 用 Client.txt が見つかりません。基本設定で場所を確認してください。"
            cta_text = f"{poe_label} のログを確認"
        else:
            title = zone or "エリア未検知"
            detail = objective or (
                "このエリアの攻略要点はありません。"
                if zone
                else f"{poe_label} の Client.txt は設定済みです。ゲームでエリアに入ると、ここに現在地を表示します。"
            )
            cta_text = f"{poe_label} のログを設定"
        self.home_title.setText(title)
        self.home_detail.setText(detail)
        self.settings_cta.setText(cta_text)
        self.settings_cta.setVisible(not path_valid)
        self.guide_cta.setVisible(path_valid and bool(zone))
        self.home_timer_card.setVisible(path_valid)

    def update_timer(self, reading):
        text = f"タイマー  {reading}"
        if self.home_timer.text() != text:
            self.home_timer.setText(text)

    def update_panel(self, key, *, detached, minimized, empty=False):
        notice = self.notices[key]
        message = ("このパネルは最小化中です。左の「復元」で再表示できます。" if minimized
                   else "このパネルは別ウィンドウで表示しています。" if detached
                   else "現在のエリアに表示できるマップはありません。" if empty else "")
        notice.setText(message)
        notice.setVisible(bool(message))
