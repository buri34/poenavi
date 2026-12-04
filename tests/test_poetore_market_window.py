from concurrent.futures import Future
from datetime import datetime, timezone

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialogButtonBox,
    QGroupBox,
    QLabel,
    QPushButton,
    QWidget,
)

from src.poetore.exchange_icon_cache import IconResult
from src.poetore.poe2.market import (
    ENDGAME_RANGE_FILTER_OPTIONS,
    EQUIPMENT_FILTER_OPTIONS,
    MISC_OPTION_FILTER_OPTIONS,
    MISC_RANGE_FILTER_OPTIONS,
    REQUIREMENT_FILTER_OPTIONS,
    MarketOptionFilter,
    MarketRangeFilter,
    MarketSearchCriteria,
    MarketStatDefinition,
    MarketStatFilter,
)
from src.poetore.poe2.market_saved_searches import MarketSavedSearchRepository
from src.ui.poetore_market_window import PoetoreMarketWindow


def test_market_window_is_resizable_non_modal_shell(qapp):
    window = PoetoreMarketWindow()
    try:
        assert window.windowTitle() == "条件を指定して検索"
        assert window.title_label.text() == "条件を指定して検索"
        assert window.subtitle_label.text() == "条件を指定してアイテムを検索"
        assert window.windowModality() == Qt.NonModal
        assert window.minimumWidth() == 1100
        assert window.minimumHeight() == 640
    finally:
        window.close()


def test_market_window_dropdown_popup_uses_readable_dark_theme(qapp):
    window = PoetoreMarketWindow(leagues=("Standard",))
    try:
        stylesheet = window.market_root.styleSheet()
        popup_rule = stylesheet.split("QComboBox QAbstractItemView", 1)[1]

        assert "color: #E6ECEA;" in popup_rule
        assert "background: #202629;" in popup_rule
        assert "selection-color: white;" in popup_rule
    finally:
        window.close()


def test_saved_search_dialog_and_context_menu_use_poetore_theme(qapp, tmp_path):
    repository = MarketSavedSearchRepository(tmp_path / "saved.json")
    window = PoetoreMarketWindow(
        leagues=("Standard",), saved_search_repository=repository,
    )
    try:
        dialog = window._build_saved_search_text_dialog(
            "検索条件を保存", "保存名:", "新しい検索",
        )
        menu = window._new_saved_search_context_menu()
        saved = window.save_current_search("武器検索")
        window._add_search_actions(menu, saved.id)
        dialog.show()
        qapp.processEvents()

        assert dialog.property("dialogTheme") == "poetore"
        assert "background-color: #111416" in dialog.styleSheet()
        assert "border-color: #65FFCA" in dialog.styleSheet()
        assert "現在の条件で上書き" in [
            action.text() for action in menu.actions()
        ]
        button_box = dialog.findChild(QDialogButtonBox)
        assert button_box.button(QDialogButtonBox.Ok).property("buttonRole") == "primary"

        assert menu.property("menuTheme") == "poetore"
        assert "background-color: #1A1F21" in menu.styleSheet()
        assert "background-color: #17332B" in menu.styleSheet()
        assert "color: #65FFCA" in menu.styleSheet()
    finally:
        window.close()


def test_market_window_uses_official_filter_section_order(qapp):
    window = PoetoreMarketWindow(leagues=("Standard",))
    try:
        titles = [
            widget.title()
            for widget in window.filters_panel.findChildren(
                QGroupBox, options=Qt.FindDirectChildrenOnly,
            )
        ]

        assert titles == [
            "種類フィルター",
            "装備フィルター",
            "装備要求",
            "エンドゲームフィルター",
            "その他",
            "トレードフィルター",
            "スタットフィルター",
        ]
    finally:
        window.close()


def test_market_window_pairs_type_ranges_like_official_trade(qapp):
    window = PoetoreMarketWindow(leagues=("Standard",))
    try:
        window.show()
        qapp.processEvents()

        assert window.item_level_min_edit.geometry().y() == (
            window.quality_min_edit.geometry().y()
        )
        assert window.item_level_max_edit.width() == window.quality_min_edit.width()
        assert window.item_type_edit.width() > window.league_combo.width() * 1.8
        assert abs(window.league_combo.width() - window.status_combo.width()) <= 2
        assert window.category_combo.width() < window.category_combo.parent().width() * 0.4
        level_label = window.item_level_min_edit.parent().findChild(QLabel)
        assert level_label.width() > window.item_level_min_edit.width() * 3

        window.resize(window.minimumSize())
        qapp.processEvents()
        assert window.item_type_edit.width() > window.league_combo.width() * 1.8
        assert abs(window.league_combo.width() - window.status_combo.width()) <= 2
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
    window = PoetoreMarketWindow(leagues=("Standard",), search_executor=None)
    emitted = []
    window.search_requested.connect(lambda league, payload: emitted.append((league, payload)))
    try:
        window.search_button.click()
        assert emitted == [("Standard", window.current_search_payload())]
    finally:
        window.close()


def test_market_window_sort_change_researches_with_current_conditions(qapp):
    window = PoetoreMarketWindow(leagues=("Standard",), search_executor=None)
    emitted = []
    window.search_requested.connect(
        lambda league, payload: emitted.append((league, payload))
    )
    try:
        window.category_combo.setCurrentIndex(window.category_combo.findData("weapon"))
        window._render_search_page({
            "query_id": "query-id",
            "total": 1,
            "result_ids": ("listing-1",),
            "rows": ({"item": {"name": "結果"}, "listing": {}},),
        })
        window._last_search_request = ("Standard", window.current_search_payload())

        window.sort_combo.setCurrentIndex(
            window.sort_combo.findData("pdps:desc")
        )

        assert len(emitted) == 1
        assert emitted[0][0] == "Standard"
        assert emitted[0][1]["sort"] == {"pdps": "desc"}
        assert emitted[0][1]["query"]["filters"]["type_filters"]["filters"] == {
            "category": {"option": "weapon"},
        }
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


def test_market_window_applies_every_saved_condition_without_changing_league(qapp):
    window = PoetoreMarketWindow(leagues=("Current League",))
    criteria = MarketSearchCriteria(
        item_type="Expert Vaal Axe",
        status="onlineleague",
        category="weapon.twoaxe",
        rarity="rare",
        item_level_min=80,
        quality_max=30,
        equipment_filters=(MarketRangeFilter("pdps", 900, 1200),),
        requirement_filters=(MarketRangeFilter("lvl", 70, None),),
        endgame_range_filters=(MarketRangeFilter("map_tier", 10, 15),),
        ultimatum_hint="Cowardly",
        misc_range_filters=(MarketRangeFilter("area_level", None, 82),),
        misc_option_filters=(MarketOptionFilter("corrupted", "false"),),
        seller_account="Seller#1234",
        collapse_listings=True,
        indexed="1day",
        sale_type="priced_with_info",
        gold_fee_min=100,
        buyout_price_max=5,
        buyout_currency="divine",
        stat_filters=(MarketStatFilter(
            "pseudo.pseudo_total_fire_resistance", 30, 45, True,
        ),),
        sort_key="pdps",
        sort_direction="desc",
    )
    try:
        window.apply_search_criteria(criteria)

        restored = window.current_search_criteria()
        assert window.selected_league() == "Current League"
        assert restored.item_type == criteria.item_type
        assert restored.status == criteria.status
        assert restored.category == criteria.category
        assert restored.rarity == criteria.rarity
        assert restored.item_level_min == 80
        assert restored.quality_max == 30
        assert next(row for row in restored.equipment_filters if row.filter_id == "pdps") == (
            MarketRangeFilter("pdps", 900, 1200)
        )
        assert next(row for row in restored.requirement_filters if row.filter_id == "lvl") == (
            MarketRangeFilter("lvl", 70, None)
        )
        assert next(row for row in restored.endgame_range_filters if row.filter_id == "map_tier") == (
            MarketRangeFilter("map_tier", 10, 15)
        )
        assert restored.ultimatum_hint == "Cowardly"
        assert next(row for row in restored.misc_range_filters if row.filter_id == "area_level") == (
            MarketRangeFilter("area_level", None, 82)
        )
        assert next(row for row in restored.misc_option_filters if row.filter_id == "corrupted") == (
            MarketOptionFilter("corrupted", "false")
        )
        assert restored.seller_account == "Seller#1234"
        assert restored.collapse_listings
        assert restored.indexed == "1day"
        assert restored.sale_type == "priced_with_info"
        assert restored.gold_fee_min == 100
        assert restored.buyout_price_max == 5
        assert restored.buyout_currency == "divine"
        assert restored.stat_filters == criteria.stat_filters
        assert restored.sort_key == "pdps"
        assert restored.sort_direction == "desc"
    finally:
        window.close()


def test_saved_search_selection_restores_conditions_and_searches_current_league(
    qapp, tmp_path,
):
    repository = MarketSavedSearchRepository(tmp_path / "saved.json")
    folder = repository.create_folder("武器")
    saved = repository.add_search(
        "高DPS両手斧",
        MarketSearchCriteria(
            category="weapon.twoaxe",
            equipment_filters=(MarketRangeFilter("pdps", 900, None),),
        ),
        folder_id=folder.id,
        favorite=True,
    )
    window = PoetoreMarketWindow(
        leagues=("Current League",), search_executor=None,
        saved_search_repository=repository,
    )
    emitted = []
    window.search_requested.connect(
        lambda league, payload: emitted.append((league, payload))
    )
    try:
        window.activate_saved_search(saved.id)

        assert window.active_saved_search_id == saved.id
        assert window.favorite_button.text() == "★"
        assert emitted[0][0] == "Current League"
        assert emitted[0][1]["query"]["filters"]["type_filters"]["filters"] == {
            "category": {"option": "weapon.twoaxe"},
        }
        assert emitted[0][1]["query"]["filters"]["equipment_filters"]["filters"] == {
            "pdps": {"min": 900},
        }
    finally:
        window.close()


def test_saved_search_sidebar_manages_folders_unfiled_and_star_favorites(
    qapp, tmp_path,
):
    repository = MarketSavedSearchRepository(tmp_path / "saved.json")
    window = PoetoreMarketWindow(
        leagues=("Current League",), search_executor=None,
        saved_search_repository=repository,
    )
    try:
        assert window.saved_search_sidebar.isVisibleTo(window)
        assert window.new_folder_button.text() == "＋ 新しいフォルダ"
        assert window.saved_search_tree.contextMenuPolicy() == Qt.CustomContextMenu

        folder = window.create_saved_search_folder("武器")
        window.category_combo.setCurrentIndex(
            window.category_combo.findData("weapon.twoaxe")
        )
        saved = window.save_current_search("高DPS両手斧", folder_id=folder.id)

        folder_item = window.saved_search_tree.topLevelItem(0)
        assert folder_item.text(0) == "武器"
        assert folder_item.child(0).text(0) == "☆ 高DPS両手斧"
        assert window.active_saved_search_id == saved.id
        assert window.favorite_button.text() == "☆"

        window.favorite_button.click()
        assert repository.get_search(saved.id).favorite
        assert window.favorite_button.text() == "★"
        assert window.favorite_list.count() == 1
        assert window.favorite_list.item(0).text() == "★ 高DPS両手斧"

        window.rename_saved_search(saved.id, "高DPS武器")
        assert window.favorite_list.item(0).text() == "★ 高DPS武器"
        window.delete_saved_search_folder(folder.id, confirm=False)

        assert repository.get_search(saved.id).folder_id is None
        unfiled = next(
            window.saved_search_tree.topLevelItem(index)
            for index in range(window.saved_search_tree.topLevelItemCount())
            if window.saved_search_tree.topLevelItem(index).data(0, Qt.UserRole)
            == "unfiled"
        )
        assert unfiled.child(0).text(0) == "★ 高DPS武器"
    finally:
        window.close()


def test_new_folder_button_prompts_for_name_before_creating(
    qapp, tmp_path, monkeypatch,
):
    repository = MarketSavedSearchRepository(tmp_path / "saved.json")
    window = PoetoreMarketWindow(
        leagues=("Current League",), search_executor=None,
        saved_search_repository=repository,
    )
    prompts = []
    responses = iter((("シャドウ用", True), ("無視", False), ("   ", True)))

    def prompt(*args):
        prompts.append(args)
        return next(responses)

    monkeypatch.setattr(window, "_prompt_saved_search_text", prompt)
    try:
        window.new_folder_button.click()
        assert prompts == [("フォルダ名を編集", "フォルダ名:", "新しいフォルダ")]
        assert [folder.name for folder in repository.folders] == ["シャドウ用"]

        window.new_folder_button.click()
        window.new_folder_button.click()
        assert [folder.name for folder in repository.folders] == ["シャドウ用"]
    finally:
        window.close()


def test_saved_search_sidebar_rich_navigation_filters_counts_and_selects(
    qapp, tmp_path,
):
    repository = MarketSavedSearchRepository(tmp_path / "saved.json")
    weapons = repository.create_folder("武器")
    armour = repository.create_folder("防具")
    favorite = repository.add_search(
        "高DPS両手斧", MarketSearchCriteria(),
        folder_id=weapons.id, favorite=True,
    )
    repository.add_search(
        "高回避レア靴", MarketSearchCriteria(), folder_id=armour.id,
    )
    window = PoetoreMarketWindow(
        leagues=("Current League",), search_executor=None,
        saved_search_repository=repository,
    )
    try:
        window.show()
        qapp.processEvents()

        assert window.sidebar_title_label.text() == "保存した検索"
        assert window.sidebar_subtitle_label.text() == "よく使う条件へすぐアクセス"
        assert window.saved_search_filter_edit.placeholderText() == (
            "保存済み検索を絞り込み…"
        )
        assert window.folder_count_badge.text() == "2"
        assert window.favorite_count_badge.text() == "1"
        assert not window.saved_search_tree.header().stretchLastSection()
        assert window.saved_search_tree.columnWidth(1) == 30
        assert window.saved_search_tree.columnWidth(0) >= 200
        assert not window.saved_search_tree.topLevelItem(0).icon(0).isNull()
        assert not window.saved_search_tree.topLevelItem(0).child(0).icon(0).isNull()

        window.saved_search_filter_edit.setText("靴")
        qapp.processEvents()
        assert window.saved_search_tree.topLevelItem(0).isHidden()
        assert not window.saved_search_tree.topLevelItem(1).isHidden()
        assert window.favorite_list.item(0).isHidden()

        window.saved_search_filter_edit.clear()
        window.activate_saved_search(favorite.id)
        qapp.processEvents()
        selected = window.saved_search_tree.selectedItems()
        assert len(selected) == 1
        assert selected[0].data(0, Qt.UserRole + 1) == favorite.id

        stylesheet = window.market_root.styleSheet()
        assert "QWidget#poetoreMarketSavedSearchCard" in stylesheet
        assert "QTreeWidget#poetoreMarketSavedSearchTree::item:hover" in stylesheet
        assert "border-left: 3px solid #65FFCA" in stylesheet
    finally:
        window.close()


def test_modified_saved_search_detaches_before_search_and_saves_as_new(
    qapp, tmp_path, monkeypatch,
):
    repository = MarketSavedSearchRepository(tmp_path / "saved.json")
    window = PoetoreMarketWindow(
        leagues=("Current League",), search_executor=None,
        saved_search_repository=repository,
    )
    try:
        window.create_saved_search_folder()
        assert [folder.name for folder in repository.folders] == ["新しいフォルダ"]

        saved = window.save_current_search(
            "武器検索", folder_id=repository.folders[0].id,
        )
        window.category_combo.setCurrentIndex(
            window.category_combo.findData("weapon.twoaxe")
        )
        window._emit_search_request()

        assert window.active_saved_search_id is None
        assert window.favorite_button.text() == "☆"

        monkeypatch.setattr(
            window,
            "_prompt_saved_search_text",
            lambda *_args: ("両手斧検索", True),
        )
        window.save_search_button.click()

        assert len(repository.searches) == 2
        assert repository.get_search(saved.id).criteria.category is None
        assert repository.searches[-1].name == "両手斧検索"
        assert repository.searches[-1].criteria.category == "weapon.twoaxe"
        assert window.result_status_label.text() == "検索条件「両手斧検索」を保存しました"
    finally:
        window.close()


def test_typing_a_condition_immediately_detaches_active_saved_search(
    qapp, tmp_path,
):
    repository = MarketSavedSearchRepository(tmp_path / "saved.json")
    saved = repository.add_search(
        "お気に入り検索", MarketSearchCriteria(), favorite=True,
    )
    window = PoetoreMarketWindow(
        leagues=("Current League",), search_executor=None,
        saved_search_repository=repository,
    )
    try:
        window.show()
        window.activate_saved_search(saved.id)
        window.item_type_edit.setFocus()
        QTest.keyClicks(window.item_type_edit, "staff")
        qapp.processEvents()

        assert window.active_saved_search_id is None
        assert window.favorite_button.text() == "☆"
        assert not window.saved_search_tree.selectedItems()
        assert not window.favorite_list.selectedItems()
    finally:
        window.close()


def test_modified_saved_search_star_creates_new_favorite(
    qapp, tmp_path, monkeypatch,
):
    repository = MarketSavedSearchRepository(tmp_path / "saved.json")
    original = repository.add_search(
        "元の検索", MarketSearchCriteria(), favorite=True,
    )
    window = PoetoreMarketWindow(
        leagues=("Current League",), search_executor=None,
        saved_search_repository=repository,
    )
    try:
        window.activate_saved_search(original.id)
        window.category_combo.setCurrentIndex(
            window.category_combo.findData("weapon.twoaxe")
        )
        monkeypatch.setattr(
            window,
            "_prompt_saved_search_text",
            lambda *_args: ("新しいお気に入り", True),
        )

        window.favorite_button.click()

        assert repository.get_search(original.id).favorite
        assert len(repository.searches) == 2
        assert repository.searches[-1].name == "新しいお気に入り"
        assert repository.searches[-1].favorite
        assert repository.searches[-1].criteria.category == "weapon.twoaxe"
    finally:
        window.close()


def test_saved_search_can_only_be_overwritten_by_explicit_action(qapp, tmp_path):
    repository = MarketSavedSearchRepository(tmp_path / "saved.json")
    saved = repository.add_search("武器検索", MarketSearchCriteria())
    window = PoetoreMarketWindow(
        leagues=("Current League",), search_executor=None,
        saved_search_repository=repository,
    )
    try:
        window.category_combo.setCurrentIndex(
            window.category_combo.findData("weapon.twoaxe")
        )

        window.overwrite_saved_search_with_current(saved.id)

        assert repository.get_search(saved.id).criteria.category == "weapon.twoaxe"
        assert window.active_saved_search_id == saved.id
        assert window.result_status_label.text() == "検索条件「武器検索」を更新しました"
    finally:
        window.close()


def test_saved_search_sidebar_reorders_and_moves_searches(qapp, tmp_path):
    repository = MarketSavedSearchRepository(tmp_path / "saved.json")
    weapons = repository.create_folder("武器")
    armour = repository.create_folder("防具")
    first = repository.add_search(
        "検索1", MarketSearchCriteria(), folder_id=weapons.id,
    )
    second = repository.add_search(
        "検索2", MarketSearchCriteria(), folder_id=weapons.id,
    )
    window = PoetoreMarketWindow(
        leagues=("Current League",), search_executor=None,
        saved_search_repository=repository,
    )
    try:
        window.move_saved_search(second.id, -1)
        assert [row.id for row in repository.searches_in_folder(weapons.id)] == [
            second.id, first.id,
        ]

        window.set_saved_search_folder(first.id, armour.id)
        assert repository.get_search(first.id).folder_id == armour.id

        window.move_saved_search_folder(armour.id, -1)
        assert [folder.id for folder in repository.folders] == [
            armour.id, weapons.id,
        ]
    finally:
        window.close()


def test_saved_search_sidebar_drag_drop_reorders_every_collection(qapp, tmp_path):
    repository = MarketSavedSearchRepository(tmp_path / "saved.json")
    weapons = repository.create_folder("武器")
    armour = repository.create_folder("防具")
    first = repository.add_search(
        "検索1", MarketSearchCriteria(), folder_id=weapons.id, favorite=True,
    )
    second = repository.add_search(
        "検索2", MarketSearchCriteria(), folder_id=weapons.id, favorite=True,
    )
    window = PoetoreMarketWindow(
        leagues=("Current League",), search_executor=None,
        saved_search_repository=repository,
    )
    try:
        assert window.saved_search_tree.dragDropMode() == (
            QAbstractItemView.DragDropMode.InternalMove
        )
        assert window.saved_search_tree.dragEnabled()
        assert window.saved_search_tree.acceptDrops()
        assert window.saved_search_tree.showDropIndicator()
        assert window.favorite_list.dragDropMode() == (
            QAbstractItemView.DragDropMode.InternalMove
        )
        assert window.favorite_list.dragEnabled()
        assert window.favorite_list.acceptDrops()
        assert window.favorite_list.showDropIndicator()

        window.move_saved_search_folder_to(armour.id, 0)
        window.move_saved_search_to(second.id, armour.id, 0)
        window.move_favorite_to(second.id, 0)

        assert [row.id for row in repository.folders] == [
            armour.id, weapons.id,
        ]
        assert [row.id for row in repository.searches_in_folder(armour.id)] == [
            second.id,
        ]
        assert [row.id for row in repository.favorite_searches] == [
            second.id, first.id,
        ]
        assert window.saved_search_tree.topLevelItem(2).data(
            0, Qt.UserRole,
        ) == "unfiled"
    finally:
        window.close()


def test_saved_search_sidebar_drop_handlers_apply_visual_target(qapp, tmp_path):
    repository = MarketSavedSearchRepository(tmp_path / "saved.json")
    weapons = repository.create_folder("武器")
    armour = repository.create_folder("防具")
    first = repository.add_search(
        "検索1", MarketSearchCriteria(), folder_id=weapons.id, favorite=True,
    )
    second = repository.add_search(
        "検索2", MarketSearchCriteria(), folder_id=weapons.id, favorite=True,
    )
    window = PoetoreMarketWindow(
        leagues=("Current League",), search_executor=None,
        saved_search_repository=repository,
    )

    def folder_item(folder_id):
        for index in range(window.saved_search_tree.topLevelItemCount()):
            item = window.saved_search_tree.topLevelItem(index)
            if item.data(0, Qt.UserRole + 1) == folder_id:
                return item
        raise AssertionError(folder_id)

    try:
        assert window.saved_search_tree._handle_drop(
            folder_item(armour.id),
            folder_item(weapons.id),
            QAbstractItemView.DropIndicatorPosition.AboveItem,
        )
        assert [row.id for row in repository.folders] == [
            armour.id, weapons.id,
        ]

        weapons_item = folder_item(weapons.id)
        armour_item = folder_item(armour.id)
        second_item = next(
            weapons_item.child(index)
            for index in range(weapons_item.childCount())
            if weapons_item.child(index).data(0, Qt.UserRole + 1) == second.id
        )
        assert window.saved_search_tree._handle_drop(
            second_item,
            armour_item,
            QAbstractItemView.DropIndicatorPosition.OnItem,
        )
        assert repository.get_search(second.id).folder_id == armour.id

        favorite_by_id = {
            window.favorite_list.item(index).data(Qt.UserRole):
            window.favorite_list.item(index)
            for index in range(window.favorite_list.count())
        }
        assert window.favorite_list._handle_drop(
            favorite_by_id[second.id],
            favorite_by_id[first.id],
            QAbstractItemView.DropIndicatorPosition.AboveItem,
        )
        assert [row.id for row in repository.favorite_searches] == [
            second.id, first.id,
        ]
        unfiled = window.saved_search_tree.topLevelItem(
            window.saved_search_tree.topLevelItemCount() - 1,
        )
        assert unfiled.data(0, Qt.UserRole) == "unfiled"
        assert not (unfiled.flags() & Qt.ItemFlag.ItemIsDragEnabled)
        assert unfiled.flags() & Qt.ItemFlag.ItemIsDropEnabled
    finally:
        window.close()


def test_unfiled_drop_defers_refresh_until_qt_finishes_the_move(qapp, tmp_path):
    repository = MarketSavedSearchRepository(tmp_path / "saved.json")
    first = repository.add_search("検索1", MarketSearchCriteria())
    second = repository.add_search("検索2", MarketSearchCriteria())
    third = repository.add_search("検索3", MarketSearchCriteria())
    window = PoetoreMarketWindow(
        leagues=("Current League",), search_executor=None,
        saved_search_repository=repository,
    )
    try:
        unfiled = window.saved_search_tree.topLevelItem(
            window.saved_search_tree.topLevelItemCount() - 1,
        )
        source = unfiled.child(1)
        target = unfiled.child(2)

        assert window.saved_search_tree._handle_drop(
            source,
            target,
            QAbstractItemView.DropIndicatorPosition.BelowItem,
        )
        assert [row.id for row in repository.searches_in_folder(None)] == [
            first.id, third.id, second.id,
        ]
        assert [
            unfiled.child(index).data(0, Qt.UserRole + 1)
            for index in range(unfiled.childCount())
        ] == [first.id, second.id, third.id]

        qapp.processEvents()
        unfiled = window.saved_search_tree.topLevelItem(
            window.saved_search_tree.topLevelItemCount() - 1,
        )
        assert unfiled.childCount() == 3
        assert unfiled.text(1) == "3"
        assert [
            unfiled.child(index).data(0, Qt.UserRole + 1)
            for index in range(unfiled.childCount())
        ] == [first.id, third.id, second.id]
    finally:
        window.close()


def test_market_window_renders_every_official_equipment_filter(qapp):
    window = PoetoreMarketWindow(leagues=("Standard",))
    try:
        assert tuple(window.equipment_range_edits) == tuple(
            row[0] for row in EQUIPMENT_FILTER_OPTIONS
        )
        assert len(window.equipment_range_edits) == 15
        minimum, maximum = window.equipment_range_edits["total_augment_sockets"]
        minimum.setText("2")
        maximum.setText("4")
        sent = window.current_search_payload()["query"]["filters"]
        assert sent["equipment_filters"]["filters"] == {
            "total_augment_sockets": {"min": 2, "max": 4},
        }
    finally:
        window.close()


def test_market_window_renders_and_sends_remaining_basic_filters(qapp):
    window = PoetoreMarketWindow(leagues=("Standard",))
    try:
        assert tuple(window.requirement_range_edits) == tuple(
            row[0] for row in REQUIREMENT_FILTER_OPTIONS
        )
        assert tuple(window.misc_range_edits) == tuple(
            row[0] for row in MISC_RANGE_FILTER_OPTIONS
        )
        assert tuple(window.misc_option_combos) == tuple(
            row[0] for row in MISC_OPTION_FILTER_OPTIONS
        )
        assert tuple(window.endgame_range_edits) == tuple(
            row[0] for row in ENDGAME_RANGE_FILTER_OPTIONS
        )

        window.requirement_range_edits["lvl"][0].setText("70")
        window.endgame_range_edits["map_tier"][0].setText("12")
        window.ultimatum_hint_combo.setCurrentIndex(
            window.ultimatum_hint_combo.findData("Deadly")
        )
        window.misc_range_edits["gem_level"][1].setText("20")
        identified = window.misc_option_combos["identified"]
        identified.setCurrentIndex(identified.findData("false"))
        window.seller_account_edit.setText("Seller#1234")
        window.collapse_listings_combo.setCurrentIndex(
            window.collapse_listings_combo.findData("true")
        )
        window.indexed_combo.setCurrentIndex(window.indexed_combo.findData("1day"))
        window.sale_type_combo.setCurrentIndex(
            window.sale_type_combo.findData("priced_with_info")
        )
        window.gold_fee_min_edit.setText("1000")
        window.buyout_currency_combo.setCurrentIndex(
            window.buyout_currency_combo.findData("divine")
        )
        window.buyout_price_max_edit.setText("5")

        filters = window.current_search_payload()["query"]["filters"]
        assert filters["req_filters"]["filters"] == {"lvl": {"min": 70}}
        assert filters["map_filters"]["filters"] == {
            "map_tier": {"min": 12},
            "ultimatum_hint": {"option": "Deadly"},
        }
        assert filters["misc_filters"]["filters"] == {
            "gem_level": {"max": 20},
            "identified": {"option": "false"},
        }
        assert filters["trade_filters"]["filters"] == {
            "account": {"input": "Seller#1234"},
            "collapse": {"option": "true"},
            "indexed": {"option": "1day"},
            "sale_type": {"option": "priced_with_info"},
            "fee": {"min": 1000},
            "price": {"max": 5, "option": "divine"},
        }
    finally:
        window.close()


def test_market_window_clear_resets_remaining_basic_filters(qapp):
    window = PoetoreMarketWindow(leagues=("Standard",))
    try:
        window.requirement_range_edits["lvl"][0].setText("70")
        window.endgame_range_edits["map_tier"][0].setText("10")
        window.ultimatum_hint_combo.setCurrentIndex(1)
        window.misc_range_edits["gem_level"][0].setText("15")
        window.misc_option_combos["identified"].setCurrentIndex(1)
        window.seller_account_edit.setText("Seller")
        window.collapse_listings_combo.setCurrentIndex(1)
        window.indexed_combo.setCurrentIndex(1)
        window.sale_type_combo.setCurrentIndex(2)
        window.gold_fee_min_edit.setText("100")
        window.buyout_currency_combo.setCurrentIndex(1)
        window.buyout_price_max_edit.setText("5")

        window.clear_button.click()

        assert window.requirement_range_edits["lvl"][0].text() == ""
        assert window.endgame_range_edits["map_tier"][0].text() == ""
        assert window.ultimatum_hint_combo.currentData() is None
        assert window.misc_range_edits["gem_level"][0].text() == ""
        assert window.misc_option_combos["identified"].currentData() is None
        assert window.seller_account_edit.text() == ""
        assert window.collapse_listings_combo.currentData() is None
        assert window.indexed_combo.currentData() is None
        assert window.sale_type_combo.currentData() is None
        assert window.gold_fee_min_edit.text() == ""
        assert window.buyout_currency_combo.currentData() is None
        assert window.buyout_price_max_edit.text() == ""
        assert window.current_search_payload()["query"]["filters"] == {}
    finally:
        window.close()


def test_market_window_searches_adds_and_sends_stat_filters(qapp):
    window = PoetoreMarketWindow(leagues=("Standard",))
    try:
        window.add_stat_button.click()
        window.stat_search_edit.setText("火 耐性")
        assert window.stat_match_list.count() > 0
        assert "火耐性合計" in window.stat_match_list.item(0).text()

        window.confirm_stat_button.click()
        stat_id = "pseudo.pseudo_total_fire_resistance"
        assert tuple(window.stat_filter_rows) == (stat_id,)
        _row, enabled, minimum, maximum, _definition = window.stat_filter_rows[stat_id]
        minimum.setText("30")
        maximum.setText("45")

        filters = window.current_search_payload()["query"]["stats"][0]["filters"]
        assert filters == [{
            "id": stat_id,
            "value": {"min": 30, "max": 45},
        }]

        enabled.setChecked(False)
        assert window.current_search_payload()["query"]["stats"][0]["filters"] == []
    finally:
        window.close()


def test_market_window_stat_filter_delete_duplicate_and_clear(qapp):
    window = PoetoreMarketWindow(leagues=("Standard",))
    definition = MarketStatDefinition(
        "explicit.stat_3299347043", "explicit", "最大ライフ #",
    )
    try:
        first = window.add_stat_filter(definition)
        second = window.add_stat_filter(definition)
        assert first is second
        assert len(window.stat_filter_rows) == 1

        window._remove_stat_filter(definition.stat_id)
        assert window.stat_filter_rows == {}

        window.add_stat_filter(definition)
        window.clear_button.click()
        assert window.stat_filter_rows == {}
        assert window.current_search_payload()["query"]["stats"] == [{
            "type": "and",
            "filters": [],
        }]
    finally:
        window.close()


def test_market_window_renders_search_result_cards(qapp):
    window = PoetoreMarketWindow(leagues=("Standard",))
    page = {
        "query_id": "query-id",
        "total": 1885,
        "fetched_count": 1,
        "rows": ({
            "id": "listing-id",
            "listing": {
                "indexed": "2026-12-01T10:00:00Z",
                "fee": 94539,
                "price": {"amount": 10, "currency": "divine"},
                "account": {"name": "Seller"},
            },
            "item": {
                "name": "従昔の激励",
                "typeLine": "夢見るクォータースタッフ",
                "ilvl": 78,
                "stackSize": 20,
                "maxStackSize": 40,
                "properties": [{
                    "name": "物理ダメージ",
                    "values": [["123-456", 1]],
                }],
                "extended": {"dps": 321.4, "pdps": 300.1, "edps": 21.3},
                "explicitMods": [{
                    "description": "物理ダメージが36%増加する",
                    "domain": "explicit",
                    "mods": [{"name": "残酷な", "tier": "P3"}],
                }],
            },
        },),
        "result_ids": tuple(f"listing-{index}" for index in range(20)),
        "offset": 0,
    }
    try:
        window._render_search_page(page)
        assert window.results_scroll.isVisibleTo(window)
        assert window.result_status_label.text() == (
            "1〜1件を表示中（1885件が条件一致／上位20件を取得）"
        )
        assert window.page_label.text() == "1 / 2ページ"
        assert not window.previous_page_button.isEnabled()
        assert window.next_page_button.isEnabled()
        card = window.result_cards_widget.findChild(QWidget, "poetoreMarketResultCard")
        assert card is not None
        text = "\n".join(label.text() for label in card.findChildren(QLabel))
        assert "従昔の激励" in text
        assert "DPS: 321.4" in text
        assert "物理DPS: 300.1" in text
        assert "元素DPS: 21.3" in text
        assert "スタック: 20 / 40" in text
        assert "物理ダメージが36%増加する" in text
        assert "P3" in text
        assert card.findChild(QLabel, "poetoreMarketPriceAmount").text() == "10"
        assert (
            card.findChild(QLabel, "poetoreMarketPriceCurrencyIcon").toolTip()
            == "神のオーブ"
        )
        assert "ゴールド手数料: 94,539" in text
        assert "Seller" in text
        assert "掲載:" in text
        assert "2026-12-01T10:00:00Z" not in text
    finally:
        window.close()


def test_market_price_display_uses_familiar_icons_for_common_currencies(qapp):
    parent = QWidget()
    expected_tooltips = {
        "divine": "神のオーブ",
        "exalted": "高貴なオーブ",
        "chaos": "カオスオーブ",
    }

    try:
        for currency, tooltip in expected_tooltips.items():
            panel = PoetoreMarketWindow._build_price_display(
                {"price": {"amount": 20, "currency": currency}},
                parent,
            )
            icon = panel.findChild(QLabel, "poetoreMarketPriceCurrencyIcon")
            assert icon is not None
            assert icon.pixmap() is not None
            assert not icon.pixmap().isNull()
            assert icon.toolTip() == tooltip
    finally:
        parent.close()


def test_market_window_renders_official_style_item_image_and_semantic_colors(
    qapp, tmp_path,
):
    class FakeIconCache:
        def __init__(self):
            self.requests = []
            self.future = Future()

        def request(self, kind, url):
            self.requests.append((kind, url))
            return self.future

        def close(self, *, wait=True):
            pass

    icon_cache = FakeIconCache()
    window = PoetoreMarketWindow(
        leagues=("Standard",), icon_cache=icon_cache,
    )
    page = {
        "query_id": "query-id",
        "total": 1,
        "rows": ({
            "id": "listing-id",
            "listing": {"price": {"amount": 20, "currency": "divine"}},
            "item": {
                "name": "催眠の破滅",
                "typeLine": "夢見るクォータースタッフ",
                "rarity": "Rare",
                "frameType": 2,
                "icon": "https://web.poecdn.com/example.png",
                "w": 2,
                "h": 4,
                "corrupted": True,
                "implicitMods": [{
                    "description": "クリティカルダメージボーナス +8%",
                    "mods": [{"tier": "P2", "name": "暗黙名"}],
                }],
                "explicitMods": [{
                    "description": "物理ダメージが207%増加する",
                    "mods": [{"tier": "P2"}, {"tier": "P4"}],
                }, {
                    "description": "アタックスピードが14%増加する",
                    "mods": [{"tier": "S5"}],
                }],
            },
        },),
        "result_ids": ("listing-id",),
        "offset": 0,
    }
    try:
        window._render_search_page(page)

        card = window.findChild(QWidget, "poetoreMarketResultCard")
        image = window.findChild(QLabel, "poetoreMarketItemImage")
        title = window.findChild(QLabel, "poetoreMarketItemName")
        implicit = window.findChild(QLabel, "poetoreMarketModImplicit")
        explicit = window.findChild(QLabel, "poetoreMarketModExplicit")
        corrupted = window.findChild(QLabel, "poetoreMarketCorrupted")
        tiers = window.findChildren(QLabel, "poetoreMarketModTier")
        price_panel = window.findChild(QWidget, "poetoreMarketPriceDisplay")
        price_amount = window.findChild(QLabel, "poetoreMarketPriceAmount")
        price_icon = window.findChild(QLabel, "poetoreMarketPriceCurrencyIcon")
        assert image is not None
        assert image.property("iconUrl") == "https://web.poecdn.com/example.png"
        assert icon_cache.requests == [
            ("remote", "https://web.poecdn.com/example.png"),
        ]
        assert title.text() == "催眠の破滅"
        assert "#FFFF77" in title.styleSheet().upper()
        assert implicit.text() == "クリティカルダメージボーナス +8%"
        assert "#8888FF" in implicit.styleSheet().upper()
        assert explicit.text() == "物理ダメージが207%増加する"
        assert corrupted.text() == "コラプト状態"
        assert "#D20000" in corrupted.styleSheet().upper()
        assert [label.text() for label in tiers] == ["P2", "P2 + P4", "S5"]
        assert "#EC7676" in tiers[0].styleSheet().upper()
        assert "#EC7676" in tiers[1].styleSheet().upper()
        assert "#7AAFF1" in tiers[2].styleSheet().upper()
        assert price_panel is not None
        price_panel_style = price_panel.styleSheet().lower()
        assert "background: transparent" in price_panel_style
        assert "border: none" in price_panel_style
        assert price_amount.text() == "20"
        assert "font-size: 20px" in price_amount.styleSheet()
        assert price_icon.pixmap() is not None
        assert not price_icon.pixmap().isNull()
        assert price_icon.toolTip() == "神のオーブ"
        window.show()
        qapp.processEvents()
        assert price_panel.mapTo(card, price_panel.rect().topLeft()).y() > (
            image.mapTo(card, image.rect().bottomLeft()).y()
        )

        icon_path = tmp_path / "item.img"
        pixmap = QPixmap(20, 40)
        pixmap.fill(QColor("#abcdef"))
        assert pixmap.save(str(icon_path), "PNG")
        icon_cache.future.set_result(IconResult(icon_path, "network", "png"))
        qapp.processEvents()
        assert image.pixmap() is not None
        assert not image.pixmap().isNull()
    finally:
        window.close()


def test_market_window_discards_late_item_image_from_previous_page(qapp, tmp_path):
    class FakeIconCache:
        def __init__(self):
            self.futures = {}

        def request(self, _kind, url):
            future = Future()
            self.futures[url] = future
            return future

        def close(self, *, wait=True):
            pass

    cache = FakeIconCache()
    window = PoetoreMarketWindow(leagues=("Standard",), icon_cache=cache)

    def page(listing_id, icon_url):
        return {
            "query_id": "query-id", "total": 1, "offset": 0,
            "result_ids": (listing_id,),
            "rows": ({
                "id": listing_id,
                "listing": {},
                "item": {"typeLine": listing_id, "icon": icon_url},
            },),
        }

    try:
        old_url = "https://web.poecdn.com/old.png"
        new_url = "https://web.poecdn.com/new.png"
        window._render_search_page(page("old", old_url))
        window._render_search_page(page("new", new_url))
        current_image = window.findChild(QLabel, "poetoreMarketItemImage")
        assert current_image.property("iconUrl") == new_url

        icon_path = tmp_path / "old.img"
        pixmap = QPixmap(12, 12)
        pixmap.fill(QColor("red"))
        assert pixmap.save(str(icon_path), "PNG")
        cache.futures[old_url].set_result(IconResult(icon_path, "network", "png"))
        qapp.processEvents()

        assert current_image.pixmap() is None or current_image.pixmap().isNull()
    finally:
        window.close()


def test_market_window_copies_official_face_to_face_whisper(qapp):
    window = PoetoreMarketWindow(leagues=("Standard",))
    clipboard = qapp.clipboard()
    previous = clipboard.text()
    whisper = "@Seller Hi, I would like to buy your item"
    try:
        window._render_search_page({
            "query_id": "query-id",
            "total": 1,
            "rows": ({
                "id": "listing-id",
                "listing": {
                    "whisper": whisper,
                    "price": {"amount": 1, "currency": "divine"},
                },
                "item": {"name": "対面トレード品"},
            },),
            "web_url": "https://www.pathofexile.com/trade2/search/poe2/Standard/query-id",
        })
        card = window.result_cards_widget.findChild(QWidget, "poetoreMarketResultCard")
        buttons = {button.text(): button for button in card.findChildren(QPushButton)}

        assert "Whisperをコピー" in buttons
        buttons["Whisperをコピー"].click()

        assert clipboard.text() == whisper
        assert window.result_status_label.text() == (
            "取引メッセージをコピーしました。ゲーム内チャットへ貼り付けて送信してください"
        )
    finally:
        clipboard.setText(previous)
        window.close()


def test_market_window_delegates_instant_buyout_to_official_site(qapp, monkeypatch):
    opened = []
    monkeypatch.setattr(
        "src.ui.poetore_market_window.QDesktopServices.openUrl",
        lambda url: opened.append(url.toString()),
    )
    web_url = "https://www.pathofexile.com/trade2/search/poe2/Standard/query-id"
    window = PoetoreMarketWindow(leagues=("Standard",))
    try:
        payload = window.current_search_payload()
        window._last_search_request = ("Standard", payload)
        window._render_search_page({
            "query_id": "query-id",
            "total": 1,
            "rows": ({
                "id": "listing-id",
                "listing": {
                    "fee": 1234,
                    "price": {"amount": 1, "currency": "divine"},
                },
                "item": {"name": "インスタントバイアウト品"},
            },),
            "web_url": web_url,
        })
        card = window.result_cards_widget.findChild(QWidget, "poetoreMarketResultCard")
        buttons = {button.text(): button for button in card.findChildren(QPushButton)}

        assert "公式サイトで取引" in buttons
        assert "Whisperをコピー" not in buttons
        assert "公式画面" in buttons["公式サイトで取引"].toolTip()
        buttons["公式サイトで取引"].click()
        assert opened == [web_url]
    finally:
        window.close()


def test_market_window_formats_listing_age_for_people():
    now = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)

    assert PoetoreMarketWindow._indexed_text(
        "2026-12-01T11:42:00Z", now=now,
    ) == "18分前"
    assert PoetoreMarketWindow._indexed_text(
        "2026-11-29T12:00:00Z", now=now,
    ) == "2日前"
    assert PoetoreMarketWindow._indexed_text("invalid", now=now) == "invalid"


def test_market_window_shows_empty_result_and_retryable_errors(qapp):
    window = PoetoreMarketWindow(leagues=("Standard",), search_executor=None)
    emitted = []
    window.search_requested.connect(
        lambda league, payload: emitted.append((league, payload))
    )
    try:
        window._render_search_page({
            "query_id": "empty-query",
            "total": 0,
            "result_ids": (),
            "rows": (),
        })
        assert window.result_status_label.text() == "条件に一致するアイテムはありません"
        assert not window.retry_button.isVisibleTo(window)

        payload = window.current_search_payload()
        window._last_search_request = ("Standard", payload)
        window._show_search_error(0, "通信間隔を調整中です。約10秒後に再試行")
        assert window.result_status_label.text().startswith("API制限中:")
        assert window.retry_button.isVisibleTo(window)

        window.retry_button.click()
        assert emitted == [("Standard", payload)]
    finally:
        window.close()


def test_market_window_loads_next_and_previous_result_pages(qapp):
    calls = []
    result_ids = tuple(f"listing-{index}" for index in range(25))

    def fetch_page(query_id, ids, *, offset, limit, cancelled):
        calls.append((query_id, ids, offset, limit, cancelled()))
        return {
            "query_id": query_id,
            "result_ids": ids,
            "offset": offset,
            "limit": limit,
            "rows": tuple(
                {"item": {"name": f"結果{index}"}, "listing": {}}
                for index in range(offset, min(offset + limit, len(ids)))
            ),
            "fetched_count": min(limit, len(ids) - offset),
            "cached": False,
        }

    class SynchronousMarketWindow(PoetoreMarketWindow):
        def _load_result_page(self, offset):
            page = dict(self._page_executor(
                self._market_query_id, self._market_result_ids,
                offset=offset, limit=self._page_size, cancelled=lambda: False,
            ))
            page["total"] = self._market_total
            page["web_url"] = self._market_web_url
            self._render_search_page(page)

    window = SynchronousMarketWindow(
        leagues=("Standard",), search_executor=None, page_executor=fetch_page,
    )
    try:
        window._render_search_page({
            "query_id": "query-id",
            "total": 25,
            "result_ids": result_ids,
            "offset": 0,
            "rows": tuple(
                {"item": {"name": f"結果{index}"}, "listing": {}}
                for index in range(10)
            ),
            "web_url": "https://example.test/result",
        })

        window.next_page_button.click()
        assert window.page_label.text() == "2 / 3ページ"
        assert calls[-1][:4] == ("query-id", result_ids, 10, 10)
        assert "11〜20件を表示中（25件が条件一致）" == window.result_status_label.text()
        assert window.previous_page_button.isEnabled()
        assert window.next_page_button.isEnabled()

        window.next_page_button.click()
        assert window.page_label.text() == "3 / 3ページ"
        assert "21〜25件を表示中（25件が条件一致）" == window.result_status_label.text()
        assert window.previous_page_button.isEnabled()
        assert not window.next_page_button.isEnabled()

        window.previous_page_button.click()
        assert window.page_label.text() == "2 / 3ページ"
        assert calls[-1][2] == 10
    finally:
        window.close()


def test_market_window_discards_stale_search_result(qapp):
    window = PoetoreMarketWindow(leagues=("Standard",), search_executor=None)
    try:
        window._search_generation = 2
        window._show_search_success(1, {
            "total": 1,
            "rows": ({"item": {"name": "古い結果"}, "listing": {}},),
        })
        assert not window.results_scroll.isVisible()
        assert window.result_status_label.text() == "検索条件を指定してください"
    finally:
        window.close()
