from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QVBoxLayout, QWidget

from src.ui.hotkey_duplicate_dialog import (
    HotkeyDuplicateDialog,
    clear_hotkey_conflict_highlights,
    show_hotkey_duplicate_dialog,
)


def _app():
    return QApplication.instance() or QApplication([])


def test_duplicate_dialog_lists_key_and_all_conflicting_operations():
    _app()
    dialog = HotkeyDuplicateDialog(
        None,
        {"f12": ["search", "capture"]},
        {"search": "検索文字列の貼り付け", "capture": "ぽえとれ検索"},
    )
    try:
        assert dialog.windowTitle() == "ホットキー重複: F12"
        assert dialog.minimumWidth() >= 520
        assert "#e6ecea" in dialog.styleSheet().casefold()
        key_labels = dialog.findChildren(QLabel, "hotkeyDuplicateKey")
        operations = dialog.findChildren(QLabel, "hotkeyDuplicateOperation")
        assert [label.text() for label in key_labels] == ["F12"]
        assert [label.text() for label in operations] == [
            "・検索文字列の貼り付け",
            "・ぽえとれ検索",
        ]
    finally:
        dialog.close()


def test_show_duplicate_dialog_highlights_conflicts_and_focuses_first_input():
    app = _app()
    parent = QWidget()
    layout = QVBoxLayout(parent)
    first = QPushButton("F12")
    second = QPushButton("F12")
    untouched = QPushButton("F5")
    first.setStyleSheet("QPushButton { color: #123456; }")
    layout.addWidget(first)
    layout.addWidget(second)
    layout.addWidget(untouched)
    parent.show()
    app.processEvents()

    widgets = {"search": first, "capture": second, "exit": untouched}
    with patch.object(HotkeyDuplicateDialog, "exec", return_value=1):
        show_hotkey_duplicate_dialog(
            parent,
            {"f12": ["search", "capture"]},
            {"search": "検索", "capture": "検索2"},
            widgets,
        )

    assert "#ff6b6b" in first.styleSheet().casefold()
    assert "#ff6b6b" in second.styleSheet().casefold()
    assert "#ff6b6b" not in untouched.styleSheet().casefold()
    assert parent.focusWidget() is first

    clear_hotkey_conflict_highlights(widgets)
    assert first.styleSheet() == "QPushButton { color: #123456; }"
    assert second.styleSheet() == ""
    parent.close()
