from concurrent.futures import Future
from copy import deepcopy
from unittest.mock import Mock, patch

import pytest
from PySide6.QtCore import QMimeData, QPoint, QPointF, QSize, Qt, QTimer
from PySide6.QtGui import QDropEvent
from PySide6.QtWidgets import (
    QApplication,
    QInputDialog,
    QLabel,
    QPushButton,
    QStyle,
    QStyleOptionViewItem,
    QToolButton,
)

from src.poetore.exchange_catalog import exchange_catalog_by_id, exchange_catalog_items
from src.poetore.exchange_icon_cache import IconResult
from src.poetore.exchange_rate_settings import (
    CHAOS_ORB_ID,
    DIVINE_ORB_ID,
    EXALTED_ORB_ID,
    ExchangeRatePairStore,
    default_rate_pairs_config,
)
from src.ui.dialog_theme import POETORE_DIALOG_THEME
from src.ui.exchange_rate_management_dialog import (
    CANDIDATE_ICON_SIZE,
    CANDIDATE_ROW_HEIGHT,
    CATEGORY_ROW_HEIGHT,
    CATEGORY_VISIBLE_ROWS,
    DIALOG_DEFAULT_HEIGHT,
    DIALOG_MINIMUM_HEIGHT,
    RATE_PAIR_DRAG_MIME,
    REGISTERED_COMPACT_HEIGHT,
    REGISTERED_ROW_MIN_HEIGHT,
    ExchangeRateManagementDialog,
)
from src.utils.poe_version_data import POE1, POE2


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


class FakeIconCache:
    def __init__(self, path):
        self.path = path
        self.requests = []

    def request(self, kind, url=None, filename=None):
        self.requests.append((kind, url, filename))
        future = Future()
        future.set_result(IconResult(self.path, "placeholder", "svg"))
        return future


def make_dialog(
    qapp,
    tmp_path,
    *,
    available_ids=None,
    available_item_ids_getter=None,
    config=None,
    poe_version=POE1,
):
    catalog = exchange_catalog_by_id(poe_version)
    ids = list(catalog)
    if available_ids is None:
        available_ids = ids[:40]
    if available_ids:
        for required in (DIVINE_ORB_ID, CHAOS_ORB_ID, EXALTED_ORB_ID):
            if required not in available_ids:
                available_ids.append(required)
    config = config or {"poetore": {"exchange_rate_pairs": default_rate_pairs_config()}}
    saved = []
    store = ExchangeRatePairStore(
        config,
        lambda value: saved.append(deepcopy(value)),
    )
    icon_path = tmp_path / "placeholder.svg"
    icon_path.write_text('<svg xmlns="http://www.w3.org/2000/svg"/>', encoding="utf-8")
    changed = Mock()
    dialog = ExchangeRateManagementDialog(
        None,
        poe_version=poe_version,
        store=store,
        available_item_ids=available_ids,
        icon_cache=FakeIconCache(icon_path),
        available_item_ids_getter=available_item_ids_getter,
        on_changed=changed,
    )
    dialog.show()
    qapp.processEvents()
    return dialog, store, saved, changed


def candidate_ids(dialog):
    return {
        dialog.candidate_list.item(row).data(Qt.UserRole)
        for row in range(dialog.candidate_list.count())
        if dialog.candidate_list.item(row).data(Qt.UserRole) is not None
    }


def select_candidate(dialog, item_id):
    for row in range(dialog.candidate_list.count()):
        item = dialog.candidate_list.item(row)
        if item.data(Qt.UserRole) == item_id:
            dialog.candidate_list.setCurrentRow(row)
            return
    raise AssertionError(f"candidate not found: {item_id}")


def test_search_is_japanese_only_and_crosses_selected_category(qapp, tmp_path):
    items = exchange_catalog_items(POE1)
    target = next(item for item in items if item.category_order > 0)
    dialog, *_ = make_dialog(qapp, tmp_path, available_ids=[target.item_id])
    try:
        dialog.category_list.setCurrentRow(1)
        dialog.search_edit.setText(target.japanese_name)
        assert dialog.candidate_list.count() == 1
        assert target.japanese_name in dialog.candidate_list.item(0).text()
        assert "·" in dialog.candidate_list.item(0).text()
        dialog.search_edit.setText(target.english_name)
        assert dialog.candidate_list.count() == 0
    finally:
        dialog.close()


def test_changing_category_clears_search_text(qapp, tmp_path):
    items = exchange_catalog_items(POE1)
    target = next(item for item in items if item.category_order > 0)
    dialog, *_ = make_dialog(qapp, tmp_path, available_ids=[target.item_id])
    try:
        dialog.search_edit.setText(target.japanese_name)
        assert dialog.search_edit.text() == target.japanese_name
        assert dialog.candidate_list.count() == 1

        dialog.category_list.setCurrentRow(1)

        assert dialog.search_edit.text() == ""
        assert all(
            "·" not in dialog.candidate_list.item(row).text()
            for row in range(dialog.candidate_list.count())
        )
    finally:
        dialog.close()


def test_poe2_corrected_categories_and_triskelions_are_visible(qapp, tmp_path):
    expected_by_label = {
        "アビス": {
            "Metadata/Items/Currency/Abyss/AbyssPinnacleKey",
            "Metadata/Items/Currency/OmenOnAbyssRerollOptions",
            "Metadata/Items/Currency/OmenOnAbyssAddSuffixes",
        },
        "ブリーチ": {"Metadata/Items/Currency/Breach/BreachPinnacleKey"},
        "フラグメント": {"Metadata/Items/Pinnacle/RitualPinnacleEffigyPiece"},
        "アイドル": {
            "Metadata/Items/SoulCores/CarvedCunning",
            "Metadata/Items/SoulCores/CarvedTenacity",
        },
        "エクスペディション": {
            "Metadata/Items/Currency/Expedition/ExpeditionPinnacleKeyShard",
            "Metadata/Items/Currency/Expedition/ExpeditionPinnacleKey",
        },
    }
    available_ids = set().union(*expected_by_label.values())
    dialog, *_ = make_dialog(
        qapp,
        tmp_path,
        available_ids=list(available_ids),
        poe_version=POE2,
    )
    try:
        for label, expected_ids in expected_by_label.items():
            matches = dialog.category_list.findItems(label, Qt.MatchExactly)
            assert len(matches) == 1
            dialog.category_list.setCurrentItem(matches[0])
            assert expected_ids <= candidate_ids(dialog)
    finally:
        dialog.close()


def test_poe2_conqueror_category_shows_all_22_current_items(qapp, tmp_path):
    expected_ids = {
        item.item_id for item in exchange_catalog_items(POE2)
        if item.category == "conquerors"
    }
    dialog, *_ = make_dialog(
        qapp,
        tmp_path,
        available_ids=list(expected_ids),
        poe_version=POE2,
    )
    try:
        matches = dialog.category_list.findItems("征服者", Qt.MatchExactly)
        assert len(matches) == 1
        dialog.category_list.setCurrentItem(matches[0])
        assert len(expected_ids) == 22
        assert candidate_ids(dialog) == expected_ids
        assert dialog.category_list.count() > CATEGORY_VISIBLE_ROWS
        assert dialog.category_list.verticalScrollBar().maximum() > 0
    finally:
        dialog.close()


def test_poe1_corrected_categories_are_visible(qapp, tmp_path):
    expected_by_label = {
        "カレンシー": {
            "Metadata/Items/MapFragments/CurrencyFragmentPantheonFlask",
            "Metadata/Items/MapFragments/VoidbornVaultKey",
            "Metadata/Items/Currency/StackedAstrolabe",
            "Metadata/Items/Currency/AstrolabeLegion",
            "Metadata/Items/Currency/AstrolabeBestiary",
            "Metadata/Items/Currency/CurrencyWishSupportGemBlue",
            "Metadata/Items/Currency/CurrencyStackedExalt",
            "Metadata/Items/Currency/CurrencyAddModToRareOriginator",
        },
        "エッセンス": {"Metadata/Items/Currency/CurrencyEssenceUber1"},
        "デリリウムオーブ": {
            "Metadata/Items/MapFragments/CurrencyAfflictionFragment",
            "Metadata/Items/Currency/CurrencyAfflictionShard",
        },
        "リージョン": {"Metadata/Items/Currency/LegionCocoonQuiver"},
        "フラグメント": {
            "Metadata/Items/MapFragments/CurrencyAuguryBossKey",
            "Metadata/Items/MapFragments/CurrencyIncursionUberFragment",
        },
        "オールフレイム": {
            "Metadata/Items/Currency/CurrencyDeepwater",
            "Metadata/Items/Deepwater/DeepwaterBottledItem",
            "Metadata/Items/MapFragments/AtlasAllflamePack",
        },
    }
    available_ids = set().union(*expected_by_label.values())
    dialog, *_ = make_dialog(
        qapp,
        tmp_path,
        available_ids=list(available_ids),
        poe_version=POE1,
    )
    try:
        for label, expected_ids in expected_by_label.items():
            matches = dialog.category_list.findItems(label, Qt.MatchExactly)
            assert len(matches) == 1
            dialog.category_list.setCurrentItem(matches[0])
            assert expected_ids <= candidate_ids(dialog)
    finally:
        dialog.close()


def test_poe1_threads_match_the_in_game_category_and_item_order(qapp, tmp_path):
    expected_ids = [
        "Metadata/Items/Threads/ThreadExpedition",
        "Metadata/Items/Threads/ThreadAbyss",
        "Metadata/Items/Threads/ThreadBreach",
        "Metadata/Items/Threads/ThreadRitual",
        "Metadata/Items/Threads/ThreadUltimatum",
        "Metadata/Items/Threads/ThreadLegion",
        "Metadata/Items/Threads/ThreadBlight",
        "Metadata/Items/Threads/ThreadBestiary",
        "Metadata/Items/Threads/ThreadBetrayal",
        "Metadata/Items/Threads/ThreadIncursion",
    ]
    expected_names = [
        "エクスペディションスレッド",
        "アビススレッド",
        "ブリーチスレッド",
        "リチュアルスレッド",
        "アルティメイタムスレッド",
        "リージョンスレッド",
        "ブライトスレッド",
        "ベスティアリースレッド",
        "ビトレイアルスレッド",
        "インカージョンスレッド",
    ]
    dialog, *_ = make_dialog(qapp, tmp_path, available_ids=expected_ids.copy())
    try:
        labels = [
            dialog.category_list.item(row).text()
            for row in range(dialog.category_list.count())
        ]
        assert labels[labels.index("デルブ") + 1] == "スレッド"
        assert labels[labels.index("スレッド") + 1] == "占いカード"

        matches = dialog.category_list.findItems("スレッド", Qt.MatchExactly)
        assert len(matches) == 1
        dialog.category_list.setCurrentItem(matches[0])
        assert [
            dialog.candidate_list.item(row).data(Qt.UserRole)
            for row in range(dialog.candidate_list.count())
        ] == expected_ids
        assert [
            dialog.candidate_list.item(row).text()
            for row in range(dialog.candidate_list.count())
        ] == expected_names
    finally:
        dialog.close()


def test_poe1_330_items_follow_market_visibility_and_scarabs_stay_hidden(
    qapp, tmp_path
):
    expected_by_label = {
        "カレンシー": {
            "Metadata/Items/Currency/CurrencyAfflictionRerollClusterEnchant"
        },
        "エッセンス": {"Metadata/Items/Currency/CurrencyEssenceFaridun1"},
        "フラグメント": {"Metadata/Items/MapFragments/CurrencyFaridunBossKey"},
        "カタリスト": {
            "Metadata/Items/Currency/CurrencyJewelleryQualityPrefix",
            "Metadata/Items/Currency/CurrencyJewelleryQualitySuffix",
        },
    }
    available_ids = set().union(*expected_by_label.values())
    available_ids.add("Metadata/Items/Scarabs/Example")
    dialog, *_ = make_dialog(qapp, tmp_path, available_ids=list(available_ids))
    try:
        assert not dialog.category_list.findItems("スカラベ", Qt.MatchExactly)
        for label, expected_ids in expected_by_label.items():
            matches = dialog.category_list.findItems(label, Qt.MatchExactly)
            assert len(matches) == 1
            dialog.category_list.setCurrentItem(matches[0])
            assert expected_ids <= candidate_ids(dialog)
        assert "Metadata/Items/Scarabs/Example" not in candidate_ids(dialog)
    finally:
        dialog.close()


def test_unobserved_poe1_330_item_is_not_a_candidate(qapp, tmp_path):
    observed = "Metadata/Items/Currency/CurrencyJewelleryQualityPrefix"
    unobserved = "Metadata/Items/Currency/CurrencyJewelleryQualitySuffix"
    dialog, *_ = make_dialog(qapp, tmp_path, available_ids=[observed])
    try:
        assert observed in candidate_ids(dialog)
        assert unobserved not in candidate_ids(dialog)
    finally:
        dialog.close()


def test_search_clear_button_clears_input(qapp, tmp_path):
    dialog, *_ = make_dialog(qapp, tmp_path)
    try:
        dialog.search_edit.setText("神のオーブ")
        qapp.processEvents()
        clear_button = dialog.findChild(QToolButton, "ratePairSearchClear")
        assert clear_button is not None
        assert clear_button.isVisible()
        clear_button.click()
        assert dialog.search_edit.text() == ""
    finally:
        dialog.close()


def test_pair_editor_uses_two_labeled_cards_and_footer(qapp, tmp_path):
    dialog, *_ = make_dialog(qapp, tmp_path)
    try:
        assert dialog.item_card_title.text() == "価格を確認するアイテム"
        assert dialog.currency_card_title.text() == "通貨"
        assert dialog.exchange_symbol.text() == "⇔"
        assert dialog.item_card.isAncestorOf(dialog.search_edit)
        assert all(
            dialog.currency_card.isAncestorOf(button)
            for button in dialog.currency_buttons.values()
        )
        assert dialog.preview_label.objectName() == "ratePairPreview"
        preview_top = dialog.preview_label.mapTo(dialog, QPoint()).y()
        item_bottom = (
            dialog.item_card.mapTo(dialog, QPoint()).y() + dialog.item_card.height()
        )
        assert preview_top > item_bottom
        assert dialog.preview_label.text() == "アイテムと通貨を選択してください"
    finally:
        dialog.close()


def test_registered_pair_name_uses_bidirectional_symbol(qapp, tmp_path):
    dialog, *_ = make_dialog(qapp, tmp_path)
    try:
        pair_name = dialog.findChild(QLabel, "ratePairName0")
        assert pair_name is not None
        assert " ⇔ " in pair_name.text()
        assert " → " not in pair_name.text()
    finally:
        dialog.close()


def test_registered_rows_show_position_drag_handle_and_reorder_guidance(
    qapp, tmp_path
):
    dialog, *_ = make_dialog(qapp, tmp_path)
    try:
        handle = dialog.findChild(QLabel, "ratePairDragHandle0")
        position = dialog.findChild(QLabel, "ratePairPosition0")

        assert handle is not None
        assert handle.text() == "≡"
        assert "ドラッグ" in handle.toolTip()
        assert position is not None
        assert position.text() == "1"
        assert "ドラッグ" in dialog.registered_hint.text()
        assert dialog.reorder_mode_button.text() == "並び替え"
    finally:
        dialog.close()


def test_reorder_mode_hides_add_editor_and_expands_registered_list(qapp, tmp_path):
    dialog, *_ = make_dialog(qapp, tmp_path)
    try:
        assert dialog.registered_scroll.height() == REGISTERED_COMPACT_HEIGHT
        assert dialog.add_section.isVisible()
        assert dialog.footer_copy_widget.isVisible()
        assert dialog.add_button.isVisible()
        assert dialog.close_button.isVisible()

        dialog.reorder_mode_button.click()
        qapp.processEvents()

        assert dialog.reorder_mode_button.isChecked()
        assert dialog.reorder_mode_button.text() == "並び替えを終了"
        assert not dialog.add_section.isVisible()
        assert not dialog.footer_copy_widget.isVisible()
        assert not dialog.add_button.isVisible()
        assert dialog.close_button.isVisible()
        assert dialog.close_button.width() < dialog.width() // 2
        assert dialog.registered_scroll.height() > REGISTERED_COMPACT_HEIGHT

        dialog.reorder_mode_button.click()
        qapp.processEvents()

        assert not dialog.reorder_mode_button.isChecked()
        assert dialog.add_section.isVisible()
        assert dialog.footer_copy_widget.isVisible()
        assert dialog.add_button.isVisible()
        assert dialog.registered_scroll.height() == REGISTERED_COMPACT_HEIGHT
    finally:
        dialog.close()


def test_management_dialog_uses_shared_poetore_theme_and_button_roles(qapp, tmp_path):
    dialog, *_ = make_dialog(qapp, tmp_path)
    try:
        assert dialog.property("dialogTheme") == "poetore"
        assert dialog.property("density") == "compact"
        assert dialog.title_label.property("uiRole") == "title"
        assert dialog.registered_title.property("uiRole") == "section"
        assert dialog.add_title.property("uiRole") == "section"
        assert dialog.item_card.property("uiRole") == "surface"
        assert dialog.currency_card.property("uiRole") == "surface"
        assert dialog.item_card_title.property("uiRole") == "section"
        assert dialog.currency_card_title.property("uiRole") == "section"
        assert dialog.validation_label.property("state") == "error"
        assert dialog.add_button.property("buttonRole") == "primary"
        assert dialog.close_button.property("buttonRole") == "secondary"
        stylesheet = dialog.styleSheet()
        assert POETORE_DIALOG_THEME.accent in stylesheet
        assert POETORE_DIALOG_THEME.text in stylesheet
        assert "ui-checkbox-checked.svg" in stylesheet
        assert "QDialog,QWidget{background" not in stylesheet
    finally:
        dialog.close()


def test_currency_choices_have_icons_and_preview_uses_bidirectional_symbol(
    qapp, tmp_path
):
    catalog = exchange_catalog_by_id(POE1)
    target = next(
        item_id
        for item_id in catalog
        if item_id not in {DIVINE_ORB_ID, CHAOS_ORB_ID, EXALTED_ORB_ID}
    )
    dialog, *_ = make_dialog(qapp, tmp_path, available_ids=[target])
    try:
        assert all(
            not button.icon().isNull() for button in dialog.currency_buttons.values()
        )
        select_candidate(dialog, target)
        dialog.currency_buttons[DIVINE_ORB_ID].setChecked(True)
        assert dialog.preview_label.text() == (
            f"{catalog[target].japanese_name} ⇔ {catalog[DIVINE_ORB_ID].japanese_name}"
        )
        assert dialog.validation_label.text() == ""
        assert dialog.add_button.isEnabled()
    finally:
        dialog.close()


def test_add_clears_left_selection_keeps_currency_and_saves_once(qapp, tmp_path):
    catalog = exchange_catalog_by_id(POE1)
    target = next(
        item_id
        for item_id in catalog
        if item_id not in {DIVINE_ORB_ID, CHAOS_ORB_ID, EXALTED_ORB_ID}
    )
    dialog, store, saved, changed = make_dialog(qapp, tmp_path, available_ids=[target])
    try:
        select_candidate(dialog, target)
        dialog.currency_buttons[DIVINE_ORB_ID].setChecked(True)
        assert dialog.add_button.isEnabled()
        dialog.add_button.click()
        assert dialog.isVisible()
        assert len(store.pairs(POE1)) == 2
        assert len(saved) == 1
        changed.assert_called_once_with()
        assert dialog.candidate_list.currentRow() == -1
        assert dialog._selected_currency_id() == DIVINE_ORB_ID
    finally:
        dialog.close()


def test_same_pair_same_currency_and_twenty_pair_limit_have_nearby_reasons(
    qapp, tmp_path,
):
    catalog = exchange_catalog_by_id(POE1)
    extras = [
        item_id
        for item_id in catalog
        if item_id not in {DIVINE_ORB_ID, CHAOS_ORB_ID, EXALTED_ORB_ID}
    ][:19]
    dialog, store, *_ = make_dialog(qapp, tmp_path, available_ids=list(extras))
    try:
        select_candidate(dialog, DIVINE_ORB_ID)
        dialog.currency_buttons[CHAOS_ORB_ID].setChecked(True)
        assert "すでに登録" in dialog.validation_label.text()
        dialog.currency_buttons[DIVINE_ORB_ID].setChecked(True)
        assert "同じ通貨" in dialog.validation_label.text()
        for item_id in extras:
            store.add(POE1, item_id, DIVINE_ORB_ID)
        dialog._render_registered_pairs()
        assert "上限" in dialog.validation_label.text()
        assert "20件" in dialog.validation_label.text()
        assert dialog.title_label.text() == "レート表示の管理（20 / 20）"
        assert not dialog.add_button.isEnabled()
    finally:
        dialog.close()


def test_move_and_delete_save_once_and_refresh_main_once(qapp, tmp_path):
    catalog = exchange_catalog_by_id(POE1)
    target = next(
        item_id
        for item_id in catalog
        if item_id not in {DIVINE_ORB_ID, CHAOS_ORB_ID, EXALTED_ORB_ID}
    )
    dialog, store, saved, changed = make_dialog(qapp, tmp_path, available_ids=[target])
    try:
        store.add(POE1, target, DIVINE_ORB_ID)
        saved.clear()
        dialog._render_registered_pairs()
        first_up = dialog.registered_widget.findChildren(
            QPushButton, "ratePairMoveUp0"
        )[-1]
        first_down = dialog.registered_widget.findChildren(
            QPushButton, "ratePairMoveDown0"
        )[-1]
        last_up = dialog.registered_widget.findChildren(QPushButton, "ratePairMoveUp1")[
            -1
        ]
        last_down = dialog.registered_widget.findChildren(
            QPushButton, "ratePairMoveDown1"
        )[-1]
        assert first_up.text() == "↑"
        assert first_down.text() == "↓"
        assert not first_up.isEnabled()
        assert first_down.isEnabled()
        assert last_up.isEnabled()
        assert not last_down.isEnabled()
        for enabled in (first_down, last_up):
            assert "color: #FFFFFF" in enabled.styleSheet()
        for disabled in (first_up, last_down):
            assert "QPushButton:disabled { color: #000000; }" in disabled.styleSheet()
        last_up.click()
        assert len(saved) == 1
        changed.assert_called_once_with()
        dialog.findChild(type(dialog.add_button), "ratePairDelete0").click()
        assert len(saved) == 2
        assert changed.call_count == 2
        assert len(store.pairs(POE1)) == 1
    finally:
        dialog.close()


def test_dragging_registered_pair_to_bottom_reorders_and_saves_once(qapp, tmp_path):
    catalog = exchange_catalog_by_id(POE1)
    extras = tuple(
        item_id
        for item_id in catalog
        if item_id not in {DIVINE_ORB_ID, CHAOS_ORB_ID, EXALTED_ORB_ID}
    )[:2]
    dialog, store, saved, changed = make_dialog(
        qapp, tmp_path, available_ids=list(extras)
    )
    try:
        for item_id in extras:
            store.add(POE1, item_id, DIVINE_ORB_ID)
        saved.clear()
        dialog._render_registered_pairs()
        before = store.pairs(POE1)
        rows = dialog.registered_widget._rows
        assert len(rows) == 3
        assert all("ドラッグ" in row.toolTip() for row in rows)

        mime = QMimeData()
        mime.setData(RATE_PAIR_DRAG_MIME, b"0")
        drop = QDropEvent(
            QPointF(5, rows[-1].geometry().bottom() + 5),
            Qt.MoveAction,
            mime,
            Qt.LeftButton,
            Qt.NoModifier,
        )
        dialog.registered_widget.dropEvent(drop)

        assert store.pairs(POE1) == (before[1], before[2], before[0])
        assert len(saved) == 1
        changed.assert_called_once_with()
    finally:
        dialog.close()


def test_dragging_near_registered_list_edge_auto_scrolls(qapp, tmp_path):
    catalog = exchange_catalog_by_id(POE1)
    extras = [
        item_id
        for item_id in catalog
        if item_id not in {DIVINE_ORB_ID, CHAOS_ORB_ID, EXALTED_ORB_ID}
    ][:19]
    dialog, store, *_ = make_dialog(qapp, tmp_path, available_ids=list(extras))
    try:
        for item_id in extras:
            store.add(POE1, item_id, DIVINE_ORB_ID)
        dialog._render_registered_pairs()
        qapp.processEvents()
        scroll_bar = dialog.registered_scroll.verticalScrollBar()
        assert scroll_bar.maximum() > 0
        scroll_bar.setValue(0)
        content_position = dialog.registered_scroll.viewport().mapTo(
            dialog.registered_widget,
            QPoint(5, dialog.registered_scroll.viewport().height() - 2),
        )

        dialog.registered_widget._auto_scroll(content_position)

        assert scroll_bar.value() > 0
    finally:
        dialog.close()


def test_move_preserves_registered_scroll_and_highlights_target_row(qapp, tmp_path):
    catalog = exchange_catalog_by_id(POE1)
    extras = [
        item_id
        for item_id in catalog
        if item_id not in {DIVINE_ORB_ID, CHAOS_ORB_ID, EXALTED_ORB_ID}
    ][:19]
    dialog, store, *_ = make_dialog(qapp, tmp_path, available_ids=list(extras))
    try:
        for item_id in extras:
            store.add(POE1, item_id, DIVINE_ORB_ID)
        dialog._render_registered_pairs()
        dialog.reorder_mode_button.click()
        qapp.processEvents()

        scroll_bar = dialog.registered_scroll.verticalScrollBar()
        assert scroll_bar.maximum() > 0
        scroll_bar.setValue(scroll_bar.maximum() // 2)
        before_scroll = scroll_bar.value()

        dialog._move_down(10)
        qapp.processEvents()

        assert abs(scroll_bar.value() - before_scroll) <= REGISTERED_ROW_MIN_HEIGHT + 5
        target_row = dialog.registered_widget._rows[11]
        assert target_row.property("reorderTarget") is True
    finally:
        dialog.close()


def test_twenty_registered_rows_do_not_depend_on_unsettled_size_hints(
    qapp, tmp_path,
):
    catalog = exchange_catalog_by_id(POE1)
    extras = [
        item_id
        for item_id in catalog
        if item_id not in {DIVINE_ORB_ID, CHAOS_ORB_ID, EXALTED_ORB_ID}
    ][:19]
    dialog, store, *_ = make_dialog(qapp, tmp_path, available_ids=list(extras))
    try:
        for item_id in extras:
            store.add(POE1, item_id, DIVINE_ORB_ID)
        with patch(
            "src.ui.exchange_rate_management_dialog._RegisteredPairRow.sizeHint",
            return_value=QSize(),
        ):
            dialog._render_registered_pairs()
        qapp.processEvents()

        rows = dialog.registered_widget._rows
        assert len(rows) == 20
        assert all(row.minimumHeight() >= REGISTERED_ROW_MIN_HEIGHT for row in rows)
        assert dialog.registered_scroll.verticalScrollBar().maximum() > 0
    finally:
        dialog.close()


def test_candidate_refresh_does_not_remove_registered_pair(qapp, tmp_path):
    dialog, store, *_ = make_dialog(qapp, tmp_path)
    before = store.pairs(POE1)
    try:
        dialog.update_available_item_ids([])
        assert dialog.candidate_list.count() == 1
        assert dialog.candidate_list.item(0).text() == (
            "交換データを取得できていません（メイン画面下部の理由を確認）"
        )
        assert not dialog.candidate_list.item(0).flags() & Qt.ItemIsEnabled
        assert store.pairs(POE1) == before
    finally:
        dialog.close()


def test_candidates_appear_when_background_market_table_becomes_ready(qapp, tmp_path):
    target = exchange_catalog_items(POE1)[0]
    live_ids = set()
    dialog, *_ = make_dialog(
        qapp,
        tmp_path,
        available_ids=[],
        available_item_ids_getter=lambda: live_ids,
    )
    try:
        assert dialog._availability_timer.isActive()
        assert dialog.candidate_list.item(0).text() == (
            "交換データを取得できていません（メイン画面下部の理由を確認）"
        )

        live_ids.add(target.item_id)
        dialog._refresh_available_item_ids()

        assert not dialog._availability_timer.isActive()
        assert dialog.candidate_list.count() == 1
        assert dialog.candidate_list.item(0).data(Qt.UserRole) == target.item_id
        assert dialog.candidate_list.item(0).text() == target.japanese_name
    finally:
        dialog.close()


def test_only_visible_candidates_request_icons(qapp, tmp_path):
    available = [item.item_id for item in exchange_catalog_items(POE1)[:200]]
    dialog, *_ = make_dialog(qapp, tmp_path, available_ids=available)
    try:
        requested = len(dialog.icon_cache.requests)
        assert 0 < requested < dialog.candidate_list.count()
    finally:
        dialog.close()


def test_candidate_rows_use_compact_uniform_height_and_icons(qapp, tmp_path):
    dialog, *_ = make_dialog(qapp, tmp_path)
    try:
        qapp.processEvents()
        assert dialog.candidate_list.uniformItemSizes()
        assert dialog.candidate_list.iconSize() == QSize(
            CANDIDATE_ICON_SIZE, CANDIDATE_ICON_SIZE
        )
        assert dialog.candidate_list.count() > 1
        heights = {
            dialog.candidate_list.visualItemRect(
                dialog.candidate_list.item(row)
            ).height()
            for row in range(min(10, dialog.candidate_list.count()))
        }
        assert heights == {CANDIDATE_ROW_HEIGHT}
        assert CANDIDATE_ROW_HEIGHT >= dialog.candidate_list.fontMetrics().height()
    finally:
        dialog.close()


def test_category_rows_are_compact_and_add_section_is_taller(qapp, tmp_path):
    dialog, *_ = make_dialog(qapp, tmp_path)
    try:
        qapp.processEvents()
        assert dialog.height() == DIALOG_DEFAULT_HEIGHT
        assert dialog.minimumHeight() == DIALOG_MINIMUM_HEIGHT
        assert dialog.category_list.uniformItemSizes()
        heights = {
            dialog.category_list.visualItemRect(dialog.category_list.item(row)).height()
            for row in range(dialog.category_list.count())
        }
        assert heights == {CATEGORY_ROW_HEIGHT}
        assert CATEGORY_ROW_HEIGHT >= dialog.category_list.fontMetrics().height()
        assert dialog.item_card.height() >= 400
        assert "QListWidget#ratePairCategoryList::item" in dialog.styleSheet()
        assert "min-height: 20px; padding: 1px 7px;" in dialog.styleSheet()
        option = QStyleOptionViewItem()
        option.state |= QStyle.State_HasFocus
        clean = dialog.category_list.itemDelegate().option_without_focus(option)
        assert not clean.state & QStyle.State_HasFocus
    finally:
        dialog.close()


def test_registered_area_and_pair_names_use_dark_theme(qapp, tmp_path):
    dialog, *_ = make_dialog(qapp, tmp_path)
    try:
        assert POETORE_DIALOG_THEME.surface in (
            dialog.registered_scroll.viewport().styleSheet()
        )
        assert POETORE_DIALOG_THEME.surface in dialog.registered_widget.styleSheet()
        name = dialog.findChild(QLabel, "ratePairName0")
        assert name is not None
        assert POETORE_DIALOG_THEME.text in name.styleSheet()
    finally:
        dialog.close()


def test_manage_rate_lists_and_reset_currency_on_reopen(qapp, tmp_path):
    dialog, store, saved, changed = make_dialog(qapp, tmp_path)
    try:
        assert not dialog.delete_list_button.isEnabled()
        dialog.currency_buttons[DIVINE_ORB_ID].setChecked(True)
        with patch.object(dialog, "_prompt_rate_list_name",
                   return_value=("ファーム", True)):
            dialog._edit_rate_list("new")
        assert dialog.rate_list_combo.currentText() == "ファーム"
        assert not store.pairs(POE1)
        assert dialog._selected_currency_id() == DIVINE_ORB_ID
        assert dialog.delete_list_button.isEnabled()
        changed.assert_called_once_with()
    finally:
        dialog.close()
    reopened, *_ = make_dialog(qapp, tmp_path, config=saved[-1])
    try:
        assert reopened.rate_list_combo.currentText() == "ファーム"
        assert reopened._selected_currency_id() is None
    finally:
        reopened.close()

def test_rate_list_name_prompt_renders_with_poetore_theme(qapp, tmp_path):
    dialog, *_ = make_dialog(qapp, tmp_path)
    observed = []

    def inspect_prompt():
        prompt = dialog.findChild(QInputDialog)
        if prompt is not None:
            image = prompt.grab().toImage()
            observed.append((
                prompt.property("dialogTheme"),
                image.pixelColor(4, 4).name(),
                prompt.okButtonText(),
                prompt.cancelButtonText(),
            ))
            prompt.accept()

    try:
        QTimer.singleShot(0, inspect_prompt)
        assert dialog._prompt_rate_list_name("リスト2") == ("リスト2", True)
        assert observed == [("poetore", POETORE_DIALOG_THEME.background, "決定", "キャンセル")]
    finally:
        dialog.close()
