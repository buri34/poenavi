"""DPIやOSテーマに依存しないホットキー重複警告。"""

from __future__ import annotations

from collections.abc import Mapping

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

_CONFLICT_STYLE = """
    QPushButton {
        background-color: #3b2024;
        color: #ffffff;
        border: 2px solid #ff6b6b;
        border-radius: 4px;
        padding: 5px 10px;
        font-weight: bold;
    }
"""


class HotkeyDuplicateDialog(QDialog):
    """重複キーと競合する操作を、明示レイアウトで表示する。"""

    def __init__(
        self,
        parent: QWidget | None,
        duplicates: Mapping[str, list[str]],
        labels: Mapping[str, str],
    ) -> None:
        super().__init__(parent)
        self.setObjectName("hotkeyDuplicateDialog")
        keys = list(duplicates)
        title_suffix = " / ".join(str(key).upper() for key in keys[:3])
        if len(keys) > 3:
            title_suffix += f" / 他{len(keys) - 3}件"
        self.setWindowTitle(f"ホットキー重複: {title_suffix}")
        self.setMinimumSize(520, 280)
        self.resize(560, min(520, 230 + 76 * len(keys)))
        self.setModal(True)
        self.setStyleSheet(
            """
            QDialog#hotkeyDuplicateDialog {
                background-color: #171b1d;
                color: #e6ecea;
            }
            QLabel {
                background-color: transparent;
                color: #e6ecea;
            }
            QLabel#hotkeyDuplicateTitle {
                color: #ff8a8a;
                font-size: 18px;
                font-weight: bold;
            }
            QLabel#hotkeyDuplicateKey {
                color: #ffd36a;
                font-size: 16px;
                font-weight: bold;
            }
            QLabel[uiRole="muted"] { color: #b7c0bd; }
            QFrame#hotkeyDuplicateItem {
                background-color: #22282b;
                border: 1px solid #596265;
                border-radius: 6px;
            }
            QScrollArea {
                background-color: #171b1d;
                border: none;
            }
            QScrollArea > QWidget > QWidget { background-color: #171b1d; }
            QPushButton {
                min-width: 120px;
                min-height: 32px;
                background-color: #283034;
                color: #e6ecea;
                border: 1px solid #80dca7;
                border-radius: 5px;
                padding: 5px 14px;
                font-weight: bold;
            }
            QPushButton:hover { background-color: #344044; }
            """
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(12)

        heading = QLabel("同じホットキーが複数の操作に設定されています")
        heading.setObjectName("hotkeyDuplicateTitle")
        heading.setWordWrap(True)
        root.addWidget(heading)

        note = QLabel("次のいずれかの設定を変更してください。")
        note.setProperty("uiRole", "muted")
        root.addWidget(note)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(8)
        for key, actions in duplicates.items():
            item = QFrame()
            item.setObjectName("hotkeyDuplicateItem")
            item_layout = QVBoxLayout(item)
            item_layout.setContentsMargins(14, 10, 14, 10)
            key_label = QLabel(str(key).upper())
            key_label.setObjectName("hotkeyDuplicateKey")
            item_layout.addWidget(key_label)
            for action in actions:
                operation = QLabel(f"・{labels.get(action, action)}")
                operation.setObjectName("hotkeyDuplicateOperation")
                operation.setWordWrap(True)
                item_layout.addWidget(operation)
            content_layout.addWidget(item)
        content_layout.addStretch()
        scroll.setWidget(content)
        root.addWidget(scroll, 1)

        footer = QHBoxLayout()
        footer.addStretch()
        close_button = QPushButton("設定へ戻る")
        close_button.setObjectName("hotkeyDuplicateCloseButton")
        close_button.setDefault(True)
        close_button.clicked.connect(self.accept)
        footer.addWidget(close_button)
        root.addLayout(footer)


def _input_button(widget: QWidget) -> QWidget:
    return getattr(widget, "key_button", widget)


def clear_hotkey_conflict_highlights(widgets: Mapping[str, QWidget]) -> None:
    for widget in widgets.values():
        button = _input_button(widget)
        original = getattr(button, "_hotkey_conflict_original_style", None)
        if original is None:
            continue
        button.setStyleSheet(original)
        delattr(button, "_hotkey_conflict_original_style")


def _highlight_hotkey_conflicts(
    widgets: Mapping[str, QWidget], duplicates: Mapping[str, list[str]]
) -> QWidget | None:
    clear_hotkey_conflict_highlights(widgets)
    first: QWidget | None = None
    conflicting_actions = {
        action for actions in duplicates.values() for action in actions
    }
    for action, widget in widgets.items():
        if action not in conflicting_actions:
            continue
        button = _input_button(widget)
        if getattr(button, "_hotkey_conflict_original_style", None) is None:
            button._hotkey_conflict_original_style = button.styleSheet()
        button.setStyleSheet(button._hotkey_conflict_original_style + _CONFLICT_STYLE)
        first = first or button
    return first


def _reveal_widget(parent: QWidget, target: QWidget) -> None:
    # 外側から順に対象ページへ切り替える。ネストしたタブにも対応する。
    tabs = parent.findChildren(QTabWidget)
    tabs.sort(key=lambda tab: len(tab.findChildren(QTabWidget)), reverse=True)
    for tab in tabs:
        for index in range(tab.count()):
            page = tab.widget(index)
            if page is target or page.isAncestorOf(target):
                tab.setCurrentIndex(index)
                break
    for scroll in parent.findChildren(QScrollArea):
        viewport_widget = scroll.widget()
        if viewport_widget and (
            viewport_widget is target or viewport_widget.isAncestorOf(target)
        ):
            scroll.ensureWidgetVisible(target, 20, 40)
    target.setFocus(Qt.FocusReason.OtherFocusReason)


def show_hotkey_duplicate_dialog(
    parent: QWidget,
    duplicates: Mapping[str, list[str]],
    labels: Mapping[str, str],
    widgets: Mapping[str, QWidget],
) -> int:
    """重複を表示し、閉じた後に最初の競合入力へ移動する。"""
    first = _highlight_hotkey_conflicts(widgets, duplicates)
    result = HotkeyDuplicateDialog(parent, duplicates, labels).exec()
    if first is not None:
        _reveal_widget(parent, first)
    return result
