from src.poetore.poe2.market import (
    CATEGORY_OPTIONS,
    ENDGAME_RANGE_FILTER_OPTIONS,
    EQUIPMENT_FILTER_OPTIONS,
    MISC_OPTION_FILTER_OPTIONS,
    MISC_RANGE_FILTER_OPTIONS,
    REQUIREMENT_FILTER_OPTIONS,
    MarketOptionFilter,
    MarketRangeFilter,
    MarketSearchCriteria,
    MarketStatFilter,
    build_market_search_payload,
    search_market_stat_definitions,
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


def test_market_payload_uses_confirmed_result_sort():
    payload = build_market_search_payload(MarketSearchCriteria(
        sort_key="pdps",
        sort_direction="desc",
    ))

    assert payload["sort"] == {"pdps": "desc"}


def test_market_payload_rejects_unknown_result_sort():
    import pytest

    with pytest.raises(ValueError, match="並べ替え"):
        build_market_search_payload(MarketSearchCriteria(sort_key="unknown"))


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


def test_remaining_basic_filters_reach_their_official_groups():
    requirements = tuple(
        MarketRangeFilter(filter_id, index, index + 1)
        for index, (filter_id, _label, _tip) in enumerate(
            REQUIREMENT_FILTER_OPTIONS, start=1,
        )
    )
    misc_ranges = tuple(
        MarketRangeFilter(filter_id, index, index + 1)
        for index, (filter_id, _label, _tip) in enumerate(
            MISC_RANGE_FILTER_OPTIONS, start=10,
        )
    )
    misc_options = tuple(
        MarketOptionFilter(filter_id, "true" if index % 2 else "false")
        for index, (filter_id, _label) in enumerate(
            MISC_OPTION_FILTER_OPTIONS, start=1,
        )
    )
    payload = build_market_search_payload(MarketSearchCriteria(
        requirement_filters=requirements,
        misc_range_filters=misc_ranges,
        misc_option_filters=misc_options,
        seller_account="  Seller#1234  ",
        collapse_listings=True,
        indexed="3hours",
        sale_type="priced_with_info",
        gold_fee_min=100,
        gold_fee_max=200,
        buyout_price_min=2.5,
        buyout_price_max=8,
        buyout_currency="divine",
    ))

    filters = payload["query"]["filters"]
    assert tuple(filters["req_filters"]["filters"]) == tuple(
        row[0] for row in REQUIREMENT_FILTER_OPTIONS
    )
    assert filters["req_filters"]["filters"]["lvl"] == {"min": 1, "max": 2}
    assert filters["misc_filters"]["filters"]["gem_level"] == {
        "min": 10,
        "max": 11,
    }
    assert filters["misc_filters"]["filters"]["identified"] == {
        "option": "true",
    }
    assert filters["misc_filters"]["filters"]["fractured_item"] == {
        "option": "false",
    }
    assert filters["trade_filters"]["filters"] == {
        "account": {"input": "Seller#1234"},
        "collapse": {"option": "true"},
        "indexed": {"option": "3hours"},
        "sale_type": {"option": "priced_with_info"},
        "fee": {"min": 100, "max": 200},
        "price": {"min": 2.5, "max": 8, "option": "divine"},
    }


def test_endgame_filters_reach_their_official_group():
    ranges = tuple(
        MarketRangeFilter(filter_id, index, index + 1)
        for index, (filter_id, _label, _tip) in enumerate(
            ENDGAME_RANGE_FILTER_OPTIONS, start=1,
        )
    )
    payload = build_market_search_payload(MarketSearchCriteria(
        endgame_range_filters=ranges,
        ultimatum_hint="Victorious",
    ))

    sent = payload["query"]["filters"]["map_filters"]["filters"]
    assert tuple(sent) == (
        *(row[0] for row in ENDGAME_RANGE_FILTER_OPTIONS),
        "ultimatum_hint",
    )
    assert sent["map_tier"] == {"min": 1, "max": 2}
    assert sent["ultimatum_hint"] == {"option": "Victorious"}


def test_blank_remaining_basic_filters_are_omitted():
    payload = build_market_search_payload(MarketSearchCriteria(
        requirement_filters=(MarketRangeFilter("lvl"),),
        misc_range_filters=(MarketRangeFilter("gem_level"),),
        misc_option_filters=(MarketOptionFilter("identified"),),
        seller_account="   ",
    ))

    filters = payload["query"]["filters"]
    assert "req_filters" not in filters
    assert "misc_filters" not in filters
    assert "trade_filters" not in filters


def test_market_stat_filters_build_one_and_group_and_skip_disabled_rows():
    payload = build_market_search_payload(MarketSearchCriteria(stat_filters=(
        MarketStatFilter("pseudo.pseudo_total_fire_resistance", 30, 45),
        MarketStatFilter("explicit.stat_3299347043", 100, None),
        MarketStatFilter("explicit.disabled", enabled=False),
    )))

    assert payload["query"]["stats"] == [{
        "type": "and",
        "filters": [
            {
                "id": "pseudo.pseudo_total_fire_resistance",
                "value": {"min": 30, "max": 45},
            },
            {
                "id": "explicit.stat_3299347043",
                "value": {"min": 100},
            },
        ],
    }]


def test_market_stat_search_uses_bundled_poe2_japanese_catalog():
    matches = search_market_stat_definitions("火 耐性", limit=20)

    assert matches
    assert all("火" in row.text and "耐性" in row.text for row in matches)
    assert matches[0].stat_id == "pseudo.pseudo_total_fire_resistance"
    assert matches[0].stat_type == "pseudo"
    assert matches[0].text == "火耐性合計 +#%"
    assert search_market_stat_definitions("") == ()
