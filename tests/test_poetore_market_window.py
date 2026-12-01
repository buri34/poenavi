from PySide6.QtCore import Qt

from src.ui.poetore_market_window import PoetoreMarketWindow


def test_market_window_is_resizable_non_modal_shell(qapp):
    window = PoetoreMarketWindow()
    try:
        assert window.windowTitle() == "条件を指定して検索"
        assert window.title_label.text() == "条件を指定して検索"
        assert window.subtitle_label.text() == "条件を指定してアイテムを検索"
        assert window.windowModality() == Qt.NonModal
        assert window.minimumWidth() == 900
        assert window.minimumHeight() == 640
    finally:
        window.close()
