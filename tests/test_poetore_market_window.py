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


def test_market_window_builds_confirmed_search_payload(qapp):
    window = PoetoreMarketWindow(leagues=("Runes of Aldur", "Standard"))
    try:
        window.category_combo.setCurrentIndex(window.category_combo.findData("weapon"))
        window.rarity_combo.setCurrentIndex(window.rarity_combo.findData("rare"))
        window.pdps_min_edit.setText("900")

        payload = window.current_search_payload()
        assert window.selected_league() == "Runes of Aldur"
        assert payload["query"]["status"] == {"option": "securable"}
        assert payload["query"]["filters"]["type_filters"]["filters"] == {
            "category": {"option": "weapon"},
            "rarity": {"option": "rare"},
        }
        assert payload["query"]["filters"]["equipment_filters"]["filters"] == {
            "pdps": {"min": 900},
        }
    finally:
        window.close()


def test_market_window_clear_and_filter_toggle(qapp):
    window = PoetoreMarketWindow(leagues=("Standard",))
    try:
        window.category_combo.setCurrentIndex(window.category_combo.findData("weapon"))
        window.pdps_min_edit.setText("900")
        window.clear_button.click()

        assert window.category_combo.currentData() is None
        assert window.pdps_min_edit.text() == ""
        assert window.status_combo.currentData() == "securable"

        assert window.filters_panel.isVisibleTo(window)
        window.filter_toggle_button.click()
        assert not window.filters_panel.isVisible()
        assert window.filter_toggle_button.text() == "フィルターを表示"
    finally:
        window.close()


def test_market_window_emits_search_request_with_league_and_payload(qapp):
    window = PoetoreMarketWindow(leagues=("Standard",))
    emitted = []
    window.search_requested.connect(lambda league, payload: emitted.append((league, payload)))
    try:
        window.search_button.click()
        assert emitted == [("Standard", window.current_search_payload())]
    finally:
        window.close()


def test_market_window_prefers_selected_current_league(qapp):
    window = PoetoreMarketWindow(
        leagues=("Standard",), selected_league="Runes of Aldur",
    )
    try:
        assert window.selected_league() == "Runes of Aldur"
    finally:
        window.close()
