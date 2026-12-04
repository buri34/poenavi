import json

from src.poetore.poe2.market import (
    MarketOptionFilter,
    MarketRangeFilter,
    MarketSearchCriteria,
    MarketStatFilter,
)
from src.poetore.poe2.market_saved_searches import (
    MarketSavedSearchRepository,
    criteria_from_dict,
    criteria_to_dict,
)


def full_criteria():
    return MarketSearchCriteria(
        item_type="Expert Vaal Axe",
        status="onlineleague",
        category="weapon.twoaxe",
        rarity="rare",
        item_level_min=80,
        item_level_max=90,
        quality_min=20,
        quality_max=30,
        equipment_filters=(MarketRangeFilter("pdps", 900, 1200),),
        requirement_filters=(MarketRangeFilter("lvl", 70, None),),
        endgame_range_filters=(MarketRangeFilter("map_tier", 10, 15),),
        ultimatum_hint="Victorious",
        misc_range_filters=(MarketRangeFilter("area_level", None, 82),),
        misc_option_filters=(MarketOptionFilter("corrupted", "false"),),
        seller_account="Seller#1234",
        collapse_listings=True,
        indexed="1day",
        sale_type="priced_with_info",
        gold_fee_min=100,
        gold_fee_max=2000,
        buyout_price_min=1,
        buyout_price_max=5,
        buyout_currency="divine",
        stat_filters=(
            MarketStatFilter(
                "pseudo.pseudo_total_fire_resistance", 30, 45, enabled=True,
            ),
            MarketStatFilter(
                "explicit.stat_3299347043", 100, None, enabled=False,
            ),
        ),
        sort_key="pdps",
        sort_direction="desc",
    )


def test_market_criteria_round_trips_every_saved_field():
    criteria = full_criteria()

    serialized = criteria_to_dict(criteria)

    assert criteria_from_dict(serialized) == criteria
    assert "league" not in serialized


def test_repository_persists_folders_searches_and_virtual_favorites(tmp_path):
    path = tmp_path / "poetore_market_searches_poe2.json"
    repository = MarketSavedSearchRepository(path)
    weapon = repository.create_folder("武器")
    armour = repository.create_folder("防具")
    first = repository.add_search(
        "高DPS両手斧", full_criteria(), folder_id=weapon.id, favorite=True,
    )
    second = repository.add_search(
        "高ES胴", MarketSearchCriteria(category="armour.chest"),
        folder_id=armour.id,
    )

    reloaded = MarketSavedSearchRepository(path)

    assert [folder.name for folder in reloaded.folders] == ["武器", "防具"]
    assert [saved.name for saved in reloaded.searches_in_folder(weapon.id)] == [
        "高DPS両手斧",
    ]
    assert [saved.id for saved in reloaded.favorite_searches] == [first.id]
    assert reloaded.get_search(first.id).criteria == full_criteria()
    assert reloaded.get_search(second.id).folder_id == armour.id
    assert json.loads(path.read_text(encoding="utf-8"))["schema_version"] == 1


def test_default_repository_uses_poena_vi_user_data_directory(tmp_path, monkeypatch):
    monkeypatch.setenv("POENAVI_USER_DATA_DIR", str(tmp_path))

    repository = MarketSavedSearchRepository()

    assert repository.path == tmp_path / "poetore_market_searches_poe2.json"


def test_folder_delete_moves_children_to_unfiled_without_deleting_them(tmp_path):
    repository = MarketSavedSearchRepository(tmp_path / "saved.json")
    folder = repository.create_folder("金策")
    saved = repository.add_search(
        "安いユニーク", MarketSearchCriteria(rarity="unique"),
        folder_id=folder.id,
    )

    repository.delete_folder(folder.id)

    assert repository.folders == ()
    assert repository.get_search(saved.id).folder_id is None
    assert [row.id for row in repository.searches_in_folder(None)] == [saved.id]


def test_repository_renames_moves_reorders_and_toggles_same_search(tmp_path):
    repository = MarketSavedSearchRepository(tmp_path / "saved.json")
    first_folder = repository.create_folder("武器")
    second_folder = repository.create_folder("防具")
    repository.move_folder(second_folder.id, -1)
    first = repository.add_search(
        "検索1", MarketSearchCriteria(), folder_id=first_folder.id,
    )
    second = repository.add_search(
        "検索2", MarketSearchCriteria(), folder_id=first_folder.id,
    )

    repository.rename_folder(first_folder.id, "武器更新")
    repository.rename_search(first.id, "検索1更新")
    repository.move_search(second.id, first_folder.id, -1)
    repository.set_search_folder(first.id, second_folder.id)
    repository.toggle_favorite(first.id)

    assert [folder.name for folder in repository.folders] == ["防具", "武器更新"]
    assert [row.id for row in repository.searches_in_folder(first_folder.id)] == [
        second.id,
    ]
    assert repository.get_search(first.id).name == "検索1更新"
    assert repository.get_search(first.id).folder_id == second_folder.id
    assert repository.favorite_searches[0].id == first.id


def test_repository_places_folders_and_searches_at_dragged_positions(tmp_path):
    path = tmp_path / "saved.json"
    repository = MarketSavedSearchRepository(path)
    weapons = repository.create_folder("武器")
    armour = repository.create_folder("防具")
    jewels = repository.create_folder("ジュエル")
    first = repository.add_search(
        "検索1", MarketSearchCriteria(), folder_id=weapons.id,
    )
    second = repository.add_search(
        "検索2", MarketSearchCriteria(), folder_id=weapons.id,
    )
    third = repository.add_search(
        "検索3", MarketSearchCriteria(), folder_id=armour.id,
    )

    repository.place_folder(jewels.id, 0)
    repository.place_search(second.id, armour.id, 0)
    repository.place_search(first.id, None, 0)

    reloaded = MarketSavedSearchRepository(path)
    assert [row.id for row in reloaded.folders] == [
        jewels.id, weapons.id, armour.id,
    ]
    assert [row.id for row in reloaded.searches_in_folder(armour.id)] == [
        second.id, third.id,
    ]
    assert [row.id for row in reloaded.searches_in_folder(None)] == [first.id]


def test_repository_persists_independent_favorite_drag_order(tmp_path):
    path = tmp_path / "saved.json"
    repository = MarketSavedSearchRepository(path)
    first = repository.add_search(
        "検索1", MarketSearchCriteria(), favorite=True,
    )
    second = repository.add_search(
        "検索2", MarketSearchCriteria(), favorite=True,
    )
    third = repository.add_search(
        "検索3", MarketSearchCriteria(), favorite=True,
    )

    repository.place_favorite(third.id, 0)
    repository.place_favorite(first.id, 1)

    reloaded = MarketSavedSearchRepository(path)
    assert [row.id for row in reloaded.favorite_searches] == [
        third.id, first.id, second.id,
    ]
    assert [row.id for row in reloaded.searches] == [
        first.id, second.id, third.id,
    ]

    reloaded.toggle_favorite(third.id)
    reloaded.toggle_favorite(third.id)
    assert [row.id for row in reloaded.favorite_searches] == [
        first.id, second.id, third.id,
    ]


def test_repository_loads_legacy_favorites_without_explicit_order(tmp_path):
    path = tmp_path / "saved.json"
    path.write_text(json.dumps({
        "schema_version": 1,
        "folders": [],
        "searches": [
            {"id": "first", "name": "検索1", "favorite": True, "criteria": {}},
            {"id": "second", "name": "検索2", "favorite": True, "criteria": {}},
        ],
    }, ensure_ascii=False), encoding="utf-8")

    repository = MarketSavedSearchRepository(path)

    assert [row.id for row in repository.favorite_searches] == [
        "first", "second",
    ]
    assert not tuple(tmp_path.glob("saved.backup-broken-*.json"))


def test_repository_recovers_from_invalid_json_without_overwriting_backup(tmp_path):
    path = tmp_path / "saved.json"
    path.write_text("{broken", encoding="utf-8")

    repository = MarketSavedSearchRepository(path)

    assert repository.folders == ()
    assert repository.searches == ()
    assert not path.exists()
    backups = tuple(tmp_path.glob("saved.backup-broken-*.json"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "{broken"
