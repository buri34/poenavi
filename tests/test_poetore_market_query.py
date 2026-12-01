from src.poetore.poe2.market import (
    CATEGORY_OPTIONS,
    EQUIPMENT_FILTER_OPTIONS,
    MarketRangeFilter,
    MarketSearchCriteria,
    build_market_search_payload,
)


def test_market_payload_matches_confirmed_weapon_pdps_search():
    payload = build_market_search_payload(MarketSearchCriteria(
        category="weapon",
        rarity="rare",
        equipment_filters=(MarketRangeFilter("pdps", 900, None),),
    ))

    assert payload == {
        "query": {
            "status": {"option": "securable"},
            "stats": [{"type": "and", "filters": []}],
            "filters": {
                "type_filters": {"filters": {
                    "category": {"option": "weapon"},
                    "rarity": {"option": "rare"},
                }},
                "equipment_filters": {"filters": {
                    "pdps": {"min": 900},
                }},
            },
        },
        "sort": {"price": "asc"},
    }


def test_market_payload_omits_blank_filter_groups_and_keeps_instant_default():
    payload = build_market_search_payload(MarketSearchCriteria())

    assert payload == {
        "query": {
            "status": {"option": "securable"},
            "stats": [{"type": "and", "filters": []}],
            "filters": {},
        },
        "sort": {"price": "asc"},
    }


def test_market_payload_keeps_min_max_ranges_and_item_type():
    payload = build_market_search_payload(MarketSearchCriteria(
        item_type="クォータースタッフ",
        item_level_min=78,
        item_level_max=82,
        quality_min=10,
        quality_max=20,
        equipment_filters=(MarketRangeFilter("pdps", 900.5, 1200),),
    ))

    query = payload["query"]
    assert query["type"] == "クォータースタッフ"
    assert query["filters"]["type_filters"]["filters"] == {
        "ilvl": {"min": 78, "max": 82},
        "quality": {"min": 10, "max": 20},
    }
    assert query["filters"]["equipment_filters"]["filters"]["pdps"] == {
        "min": 900.5,
        "max": 1200,
    }


def test_category_options_are_sourced_in_official_order():
    assert CATEGORY_OPTIONS[:4] == (
        ("指定なし", None),
        ("いずれかの武器", "weapon"),
        ("いずれかの片手近接武器", "weapon.onemelee"),
        ("素手", "weapon.unarmed"),
    )
    assert ("いずれかの防具", "armour") in CATEGORY_OPTIONS
    assert ("いずれかの宝飾品", "accessory") in CATEGORY_OPTIONS
    assert ("いずれかのジュエル", "jewel") in CATEGORY_OPTIONS


def test_all_current_equipment_filters_reach_the_official_group():
    ranges = tuple(
        MarketRangeFilter(filter_id, index, index + 0.5)
        for index, (filter_id, _label, _tip) in enumerate(
            EQUIPMENT_FILTER_OPTIONS, start=1,
        )
    )
    payload = build_market_search_payload(MarketSearchCriteria(
        equipment_filters=ranges,
    ))

    sent = payload["query"]["filters"]["equipment_filters"]["filters"]
    assert tuple(sent) == tuple(row[0] for row in EQUIPMENT_FILTER_OPTIONS)
    assert sent["damage"] == {"min": 1, "max": 1.5}
    assert sent["total_augment_sockets"] == {"min": 15, "max": 15.5}
