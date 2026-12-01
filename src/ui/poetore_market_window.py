"""PoE2 Market検索の専用ウィンドウ。"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QMainWindow, QVBoxLayout, QWidget

from src.ui.app_theme import POETORE_THEME


class PoetoreMarketWindow(QMainWindow):
    """条件指定検索を収容する、リサイズ可能な非モーダル画面。"""

    def __init__(self, parent=None):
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
        layout.setSpacing(6)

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
        layout.addStretch()
        self.setCentralWidget(root)
