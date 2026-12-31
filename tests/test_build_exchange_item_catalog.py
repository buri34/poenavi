from scripts.build_exchange_item_catalog import (
    POE1_REMOVED_EXCHANGE_ITEM_IDS,
    POE2_CONFIRMED_OBSERVED_ITEMS,
    POE2_CONFIRMED_STATIC_ID_TO_ITEM_ID,
    _category,
    build_realm,
)
from src.utils.poe_version_data import POE1, POE2


def _static(group, entry_id, english, japanese, image="/gen/example.png"):
    return (
        {
            "result": [
                {
                    "id": group,
                    "entries": [
                        {"id": entry_id, "text": english, "image": image},
                    ],
                }
            ]
        },
        {
            "result": [
                {
                    "id": group,
                    "entries": [
                        {"id": entry_id, "text": japanese, "image": image},
                    ],
                }
            ]
        },
    )


def test_build_realm_uses_observed_id_to_resolve_duplicate_english_names():
    en, ja = _static("Fragments", "example", "Example Fragment", "フラグメント例")
    active = "Metadata/Items/MapFragments/CurrencyExample"
    result = build_realm(
        POE1,
        {
            active: "Example Fragment",
            "Metadata/Items/QuestItems/Example": "Example Fragment",
        },
        en,
        ja,
        {active},
        {},
    )
    assert [row["id"] for row in result["items"]] == [active]


def test_build_realm_never_falls_back_to_english_when_japanese_is_missing():
    en, ja = _static("Currency", "example", "Example Orb", "")
    item_id = "Metadata/Items/Currency/ExampleOrb"
    result = build_realm(POE1, {item_id: "Example Orb"}, en, ja, {item_id}, {})
    assert result["items"] == []
    assert result["unmapped_observed"] == [{"id": item_id, "en": "Example Orb"}]


def test_confirmed_path_based_subcategories_are_deterministic():
    assert (
        _category(
            POE1,
            "Currency",
            "Metadata/Items/Currency/HarvestSeedRed",
            "Wild Lifeforce",
        )
        == "harvest"
    )
    assert (
        _category(
            POE1,
            "Ancestor",
            "Metadata/Items/Currency/OmenExample",
            "Omen of Testing",
        )
        == "omens"
    )
    assert (
        _category(
            POE2,
            "Vaal",
            "Metadata/Items/SoulCores/Example",
            "Example Soul Core",
        )
        == "soul_cores"
    )
    assert (
        _category(
            POE2,
            "Ritual",
            "Metadata/Items/SoulCores/IdolExample",
            "Example Idol",
        )
        == "idols"
    )


def test_build_realm_excludes_removed_poe1_rows_but_not_poe2_items():
    item_ids = {
        "Metadata/Items/Scarabs/Example",
        "Metadata/Items/Currency/CurrencyStackedScarab",
        "Metadata/Items/Currency/AstrolabeGeneric",
        "Metadata/Items/MapFragments/CurrencyVaalFragment1_1",
        "Metadata/Items/DivinationCards/DivinationCardHerMask",
    }
    names = {item_id: f"Example {index}" for index, item_id in enumerate(item_ids)}
    en = {
        "result": [
            {
                "id": "Fragments",
                "entries": [
                    {"id": str(index), "text": names[item_id]}
                    for index, item_id in enumerate(item_ids)
                ],
            }
        ]
    }
    ja = {
        "result": [
            {
                "id": "Fragments",
                "entries": [
                    {"id": str(index), "text": f"例 {index}"}
                    for index, _item_id in enumerate(item_ids)
                ],
            }
        ]
    }

    poe1 = build_realm(POE1, names, en, ja, item_ids, {})
    poe2 = build_realm(POE2, names, en, ja, item_ids, {})

    assert poe1["items"] == []
    assert poe1["unmapped_observed"] == []
    assert all(category["id"] != "scarabs" for category in poe1["categories"])
    assert {row["id"] for row in poe2["items"]} == item_ids


def test_removed_card_cannot_return_through_active_card_fallback():
    item_id = "Metadata/Items/DivinationCards/DivinationCardHerMask"
    result = build_realm(
        POE1,
        {item_id: "Her Mask"},
        {"result": []},
        {"result": []},
        {item_id},
        {"her mask": "彼女の仮面"},
    )

    assert item_id in POE1_REMOVED_EXCHANGE_ITEM_IDS
    assert result["items"] == []
    assert result["unmapped_observed"] == []


def test_confirmed_poe2_in_game_category_overrides_are_deterministic():
    assert (
        _category(
            POE2,
            "Forgemarks",
            "Metadata/Items/Currency/ConquerorsReforgeWeaponLow",
            "Crimson Iron",
        )
        == "conquerors"
    )
    assert (
        _category(
            POE2,
            "Fragments",
            "Metadata/Items/Currency/Conquerors/EzomyteKey",
            "Sevira's First Signet",
        )
        == "conquerors"
    )
    assert (
        _category(
            POE2,
            "Fragments",
            "Metadata/Items/Currency/Abyss/AbyssPinnacleKey",
            "Kulemak's Invitation",
        )
        == "abyss"
    )
    assert (
        _category(
            POE2,
            "Fragments",
            "Metadata/Items/Currency/Breach/BreachPinnacleKey",
            "Breachlord Sac",
        )
        == "breach"
    )
    assert (
        _category(
            POE2,
            "Ritual",
            "Metadata/Items/Pinnacle/RitualPinnacleEffigyPiece",
            "Call of the Shadows",
        )
        == "fragments"
    )
    assert (
        _category(
            POE2,
            "Ritual",
            "Metadata/Items/Currency/OmenOnAnnulRemoveAbyssMod",
            "Omen of Light",
        )
        == "abyss"
    )
    assert (
        _category(
            POE2,
            "Expedition",
            "Metadata/Items/SoulCores/CarvedCunning",
            "Carved Cunning",
        )
        == "idols"
    )


def test_current_conqueror_exchange_category_contains_all_22_official_items():
    forge_slugs = [
        slug for slug in POE2_CONFIRMED_STATIC_ID_TO_ITEM_ID
        if not slug.startswith("seviras-")
    ]
    signet_slugs = [
        slug for slug in POE2_CONFIRMED_STATIC_ID_TO_ITEM_ID
        if slug.startswith("seviras-")
    ]
    en = {"result": [
        {"id": "Forgemarks", "entries": [
            {"id": slug, "text": f"Forge {index}"}
            for index, slug in enumerate(forge_slugs)
        ]},
        {"id": "Fragments", "entries": [
            {"id": slug, "text": f"Signet {index}"}
            for index, slug in enumerate(signet_slugs)
        ]},
    ]}
    ja = {"result": [
        {"id": "Forgemarks", "entries": [
            {"id": slug, "text": f"鍛造 {index}"}
            for index, slug in enumerate(forge_slugs)
        ]},
        {"id": "Fragments", "entries": [
            {"id": slug, "text": f"印章 {index}"}
            for index, slug in enumerate(signet_slugs)
        ]},
    ]}
    mark_id = "Metadata/Items/Currency/ConquerorsBloodmoon"
    result = build_realm(POE2, {}, en, ja, {mark_id}, {})
    conquerors = [
        row for row in result["items"] if row["category"] == "conquerors"
    ]

    assert len(POE2_CONFIRMED_STATIC_ID_TO_ITEM_ID) == 21
    assert {row["id"] for row in conquerors} == {
        *POE2_CONFIRMED_STATIC_ID_TO_ITEM_ID.values(), mark_id,
    }
    assert next(
        row for row in conquerors if row["id"] == mark_id
    ) == {
        "id": mark_id,
        **POE2_CONFIRMED_OBSERVED_ITEMS[mark_id],
        "category_order": 14,
    }
    assert result["categories"][-1] == {
        "id": "conquerors", "label": "征服者", "order": 14,
    }


def test_confirmed_poe1_in_game_category_overrides_are_deterministic():
    expected = {
        "Metadata/Items/MapFragments/CurrencyFragmentPantheonFlask": "currency",
        "Metadata/Items/MapFragments/VoidbornVaultKey": "currency",
        "Metadata/Items/Currency/FearMemoryThread": "currency",
        "Metadata/Items/Currency/BenevolenceMemoryThread": "currency",
        "Metadata/Items/Currency/IgnoranceMemoryThread": "currency",
        "Metadata/Items/Currency/StackedAstrolabe": "currency",
        "Metadata/Items/Currency/AstrolabeAbyss": "currency",
        "Metadata/Items/Currency/AstrolabeBreach": "currency",
        "Metadata/Items/Currency/AstrolabeRitual": "currency",
        "Metadata/Items/Currency/AstrolabeBlight": "currency",
        "Metadata/Items/Currency/AstrolabeUltimatum": "currency",
        "Metadata/Items/Currency/AstrolabeLegion": "currency",
        "Metadata/Items/Currency/AstrolabeExpedition": "currency",
        "Metadata/Items/Currency/AstrolabeBestiary": "currency",
        "Metadata/Items/Currency/AstrolabeBetrayal": "currency",
        "Metadata/Items/Currency/AstrolabeIncursion": "currency",
        "Metadata/Items/Threads/ThreadExpedition": "threads",
        "Metadata/Items/Threads/ThreadAbyss": "threads",
        "Metadata/Items/Threads/ThreadBreach": "threads",
        "Metadata/Items/Threads/ThreadRitual": "threads",
        "Metadata/Items/Threads/ThreadUltimatum": "threads",
        "Metadata/Items/Threads/ThreadLegion": "threads",
        "Metadata/Items/Threads/ThreadBlight": "threads",
        "Metadata/Items/Threads/ThreadBestiary": "threads",
        "Metadata/Items/Threads/ThreadBetrayal": "threads",
        "Metadata/Items/Threads/ThreadIncursion": "threads",
        "Metadata/Items/MapFragments/CurrencyAfflictionFragment": "delirium",
        "Metadata/Items/Currency/CurrencyAfflictionShard": "delirium",
        "Metadata/Items/Currency/CurrencyDeepwater": "allflame",
        "Metadata/Items/MapFragments/AtlasAllflamePack": "allflame",
        "Metadata/Items/MapFragments/CloisterAllflamePack": "allflame",
        "Metadata/Items/MapFragments/PantheonAllflamePack": "allflame",
    }
    assert {
        item_id: _category(POE1, "Fragments", item_id, "Example")
        for item_id in expected
    } == expected


def test_confirmed_poe1_330_static_ids_bridge_market_ids_to_localized_rows():
    rows = [
        (
            "Currency",
            "frayed-thread",
            "Frayed Thread",
            "謎のスレッド",
            "Metadata/Items/Currency/CurrencyStackedThread",
            "currency",
        ),
        (
            "Currency",
            "mavens-chisel-of-threads",
            "Maven's Chisel of Threads",
            "メイヴェンのスレッドのチゼル",
            "Metadata/Items/Currency/CurrencyMapQualityScarabs",
            "currency",
        ),
        (
            "Fragments",
            "cryptic-astrolabe",
            "Cryptic Astrolabe",
            "謎のアストロラーベ",
            "Metadata/Items/Currency/StackedAstrolabe",
            "currency",
        ),
        (
            "DeliriumOrbs",
            "threaded-delirium-orb",
            "Threaded Delirium Orb",
            "スレッドのデリリウムオーブ",
            "Metadata/Items/Currency/CurrencyAfflictionOrbScarabs",
            "delirium",
        ),
        (
            "Fragments",
            "immortal-astrolabe",
            "Immortal Astrolabe",
            "不死のアストロラーベ",
            "Metadata/Items/Currency/AstrolabeBetrayal",
            "currency",
        ),
        (
            "Currency",
            "soul-core-of-intellect",
            "Soul Core of Intellect",
            "知識のソウルコア",
            "Metadata/Items/Currency/CurrencyWishSupportGemBlue",
            "currency",
        ),
        (
            "Fragments",
            "allflame-ember-of-the-divine",
            "Allflame Ember of the Divine",
            "神性のオールフレイムの残り火",
            "Metadata/Items/MapFragments/PantheonAllflamePack",
            "allflame",
        ),
    ]
    en_groups = {}
    ja_groups = {}
    for group, trade_id, english, japanese, _item_id, _expected_category in rows:
        en_groups.setdefault(group, []).append(
            {"id": trade_id, "text": english, "image": "/gen/example.png"}
        )
        ja_groups.setdefault(group, []).append(
            {"id": trade_id, "text": japanese}
        )
    en = {"result": [
        {"id": group, "entries": entries} for group, entries in en_groups.items()
    ]}
    ja = {"result": [
        {"id": group, "entries": entries} for group, entries in ja_groups.items()
    ]}

    result = build_realm(
        POE1,
        {},
        en,
        ja,
        {row[4] for row in rows},
        {},
    )

    by_id = {row["id"]: row for row in result["items"]}
    assert {
        item_id: (by_id[item_id]["en"], by_id[item_id]["ja"], by_id[item_id]["category"])
        for _group, _trade_id, english, japanese, item_id, category in rows
    } == {
        item_id: (english, japanese, category)
        for _group, _trade_id, english, japanese, item_id, category in rows
    }
    assert result["unmapped_observed"] == []


def test_new_exalted_orbs_use_market_ids_and_confirmed_japanese_names():
    rows = (
        (
            "primordial-exalted-orb",
            "Primordial Exalted Orb",
            "Metadata/Items/Currency/CurrencyStackedExalt",
            "原初の高貴なオーブ",
        ),
        (
            "originators-exalted-orb",
            "Originator's Exalted Orb",
            "Metadata/Items/Currency/CurrencyAddModToRareOriginator",
            "オリジネーターの高貴なオーブ",
        ),
    )
    en = {"result": [{"id": "Currency", "entries": [
        {"id": trade_id, "text": english, "image": f"/gen/{trade_id}.png"}
        for trade_id, english, _item_id, _japanese in rows
    ]}]}
    ja = {"result": [{"id": "Currency", "entries": [
        {"id": trade_id, "text": english}
        for trade_id, english, _item_id, _japanese in rows
    ]}]}

    result = build_realm(
        POE1, {}, en, ja, {item_id for _, _, item_id, _ in rows}, {},
    )
    by_id = {row["id"]: row for row in result["items"]}

    assert {
        item_id: (by_id[item_id]["en"], by_id[item_id]["ja"], by_id[item_id]["category"])
        for _trade_id, _english, item_id, _japanese in rows
    } == {
        item_id: (english, japanese, "currency")
        for _trade_id, english, item_id, japanese in rows
    }
    assert all(row["icon"]["kind"] == "remote" for row in by_id.values())
    assert result["unmapped_observed"] == []


def test_confirmed_observed_message_in_a_bottle_is_added_without_static_row():
    item_id = "Metadata/Items/Deepwater/DeepwaterBottledItem"
    result = build_realm(
        POE1,
        {item_id: "Message in a Bottle"},
        {"result": []},
        {"result": []},
        {item_id},
        {},
    )

    assert [
        (row["id"], row["en"], row["ja"], row["category"]) for row in result["items"]
    ] == [(item_id, "Message in a Bottle", "瓶の中の手紙", "allflame")]
    assert result["items"][0]["icon"] == {
        "kind": "bundled",
        "filename": "MessageInABottle.png",
    }
    assert result["unmapped_observed"] == []


def test_official_static_message_in_a_bottle_icon_replaces_bundled_fallback():
    item_id = "Metadata/Items/Deepwater/DeepwaterBottledItem"
    names = {item_id: "Message in a Bottle"}
    static_row = {
        "id": "Currency",
        "entries": [
            {
                "id": item_id,
                "text": "Message in a Bottle",
                "image": "/gen/image/message-in-a-bottle.png",
            }
        ],
    }
    japanese_row = {
        "id": "Currency",
        "entries": [{"id": item_id, "text": "瓶の中の手紙"}],
    }

    result = build_realm(
        POE1,
        names,
        {"result": [static_row]},
        {"result": [japanese_row]},
        {item_id},
        {},
    )

    assert result["items"][0]["icon"] == {
        "kind": "remote",
        "url": "https://web.poecdn.com/gen/image/message-in-a-bottle.png",
    }


def test_confirmed_observed_triskelions_are_added_without_static_rows():
    item_ids = {
        "Metadata/Items/Currency/Expedition/ExpeditionPinnacleKeyShard",
        "Metadata/Items/Currency/Expedition/ExpeditionPinnacleKey",
    }
    names = {
        "Metadata/Items/Currency/Expedition/ExpeditionPinnacleKeyShard": "Shattered Triskelion",
        "Metadata/Items/Currency/Expedition/ExpeditionPinnacleKey": "The Triskelion Reforged",
    }
    result = build_realm(POE2, names, {"result": []}, {"result": []}, item_ids, {})
    assert [(row["en"], row["ja"], row["category"]) for row in result["items"]] == [
        ("Shattered Triskelion", "砕けたトリスケリオン", "expedition"),
        ("The Triskelion Reforged", "再鍛造されたトリスケリオン", "expedition"),
    ]
    assert [row["icon"] for row in result["items"]] == [
        {"kind": "bundled", "filename": "TriskelionShattered.png"},
        {"kind": "bundled", "filename": "TriskelionReforged.png"},
    ]
    assert result["unmapped_observed"] == []


def test_official_static_triskelion_icon_replaces_bundled_fallback():
    item_id = "Metadata/Items/Currency/Expedition/ExpeditionPinnacleKey"
    names = {item_id: "The Triskelion Reforged"}
    static_row = {
        "id": "Expedition",
        "entries": [
            {
                "id": item_id,
                "text": "The Triskelion Reforged",
                "image": "/gen/image/triskelion.png",
            }
        ],
    }
    japanese_row = {
        "id": "Expedition",
        "entries": [
            {
                "id": item_id,
                "text": "再鍛造されたトリスケリオン",
            }
        ],
    }

    result = build_realm(
        POE2,
        names,
        {"result": [static_row]},
        {"result": [japanese_row]},
        {item_id},
        {},
    )

    assert result["items"][0]["icon"] == {
        "kind": "remote",
        "url": "https://web.poecdn.com/gen/image/triskelion.png",
    }


def test_poe2_ravens_reflection_uses_tradeable_id_and_survives_missing_static_row():
    item_id = "Metadata/Items/Currency/Delirium/DeliriumPinnacleKey"
    quest_id = "Metadata/Items/QuestItems/Gallows/Endgame/DeliriumPinnacleKeyQuest"
    english = "Raven's Reflection"
    en, ja = _static("Fragments", "ravens-reflection", english, "鴉の鏡像")
    names = {item_id: english, quest_id: english}

    for en_data, ja_data, observed in ((en, ja, set()), ({}, {}, {item_id})):
        realm = build_realm(POE2, names, en_data, ja_data, observed, {})
        assert [(r["id"], r["ja"], r["category"]) for r in realm["items"]] == [
            (item_id, "鴉の鏡像", "delirium")
        ]
        assert realm["unmapped_observed"] == []
