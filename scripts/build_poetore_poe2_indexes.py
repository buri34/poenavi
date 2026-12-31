#!/usr/bin/env python3
"""Build compact bilingual PoE2 identity/stat indexes from locked snapshots."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE_LOCK = ROOT / "scripts" / "poetore-poe2-sources.lock.json"
OUTPUT = ROOT / "data" / "poetore" / "poe2"
IDENTITY_JAPANESE_OVERRIDES = ROOT / "scripts" / "poetore-poe2-identity-japanese-overrides.json"
RELATED_JAPANESE_OVERRIDES = ROOT / "scripts" / "poetore-poe2-related-japanese-overrides.json"
V0165_REVIEWED_OVERRIDES = ROOT / "scripts" / "poetore-poe2-v0165-reviewed-overrides.json"
DAGGER_REVIEWED_OVERRIDES = ROOT / "scripts" / "poetore-poe2-dagger-reviewed-overrides.json"
GEM_REVIEWED_OVERRIDES = ROOT / "scripts" / "poetore-poe2-gem-reviewed-overrides.json"
UNIQUE_REVIEWED_OVERRIDES = ROOT / "scripts" / "poetore-poe2-unique-reviewed-overrides.json"
ALL_CATEGORY_REVIEWED_OVERRIDES = (
    ROOT / "scripts" / "poetore-poe2-all-category-reviewed-overrides.json"
)
DESECRATION_REVIEWED_STATS = (
    ROOT / "scripts" / "poetore-poe2-desecration-reviewed-stats.json"
)
V0165_REVIEWED_STAT_TEXTS = (
    ROOT / "scripts" / "poetore-poe2-v0165-reviewed-stat-texts.json"
)
V101_REVIEWED_OVERRIDES = (
    ROOT / "scripts" / "poetore-poe2-v101-reviewed-overrides.json"
)
V103_REVIEWED_OVERRIDES = (
    ROOT / "scripts" / "poetore-poe2-v103-reviewed-overrides.json"
)
AFFINITY_REVIEWED_STATS = (
    ROOT / "scripts" / "poetore-poe2-affinity-reviewed-stats.json"
)
EE2_SOUL_CORE_REVISION = "cf58adf17a06fe453da47f3672803a33594abcf6"
EE2_UNIQUE_ICON_REVISION = "a025aebee21c7cda8076186806df482bba791204"
EE2_REPOSITORY = "Kvan7/Exiled-Exchange-2"
POE_CDN_ICON_PREFIX = "https://web.poecdn.com/"
OFFICIAL_TRADE2_ITEMS_EN_URL = "https://www.pathofexile.com/api/trade2/data/items"
OFFICIAL_TRADE2_ITEMS_JA_URL = "https://jp.pathofexile.com/api/trade2/data/items"
IDENTITY_REVIEW_REPORT = ROOT / "build" / "poe2-identity-review.json"
OFFICIAL_TRAP_SOURCE = {
    "component": "PoE2 1.0 Trap identities, category, and Stats",
    "verified_at": "2026-12-12T07:25:00+00:00",
    "endpoints": {
        "items_en": {
            "url": "https://www.pathofexile.com/api/trade2/data/items",
            "sha256": "270bb7b7d8cb5e8cd8af4ab697457e88f8f6b27d23be51153e73707b75fcf6ab",
        },
        "items_ja": {
            "url": "https://jp.pathofexile.com/api/trade2/data/items",
            "sha256": "938241eaa539b51d49cd5224c0d6fa502559692dd90f84428793a6338e8a4c0a",
        },
        "stats_en": {
            "url": "https://www.pathofexile.com/api/trade2/data/stats",
            "sha256": "83bb419f575306d9090582842b5d97428b3286ca5c7687e9dfa188ead7b439ce",
        },
        "stats_ja": {
            "url": "https://jp.pathofexile.com/api/trade2/data/stats",
            "sha256": "b843b0a3219b353c3512461672508a8cdd899c9af5695a6340af1c68aeb69a7e",
        },
        "filters_en": {
            "url": "https://www.pathofexile.com/api/trade2/data/filters",
            "sha256": "6730432c3bc88eea1b9269bc4a1580ffc1ddd8069d450fe5948b5e21b4feddb2",
        },
        "filters_ja": {
            "url": "https://jp.pathofexile.com/api/trade2/data/filters",
            "sha256": "e6938a99eaf29d5361e5f71c5bfea67ab38fe1266b16c8518f06129b543bac22",
        },
    },
}
EE2_SOUL_CORE_IDENTITIES = {
    "Atziri's Soul Core of Alacrity", "Atziri's Soul Core of Devotion",
    "Atziri's Soul Core of Inoculation", "Atziri's Soul Core of Vitality",
    "Jiquani's Soul Core of Abundance", "Jiquani's Soul Core of Automation",
    "Jiquani's Soul Core of Malediction", "Jiquani's Soul Core of Munitions",
    "Jiquani's Soul Core of Quaking", "Jiquani's Soul Core of Radiance",
    "Jiquani's Soul Core of Rallying", "Jiquani's Soul Core of Rippling",
    "Jiquani's Soul Core of Severing", "Jiquani's Soul Core of Snares",
    "Jiquani's Soul Core of Squalls", "Jiquani's Soul Core of Targeting",
    "Jiquani's Soul Core of Thundering",
}
EE2_SOUL_CORE_CHANGED_AUGMENTS = {
    "Atmohua's Soul Core of Retreat", "Cholotl's Soul Core of War",
    "Citaqualotl's Thesis", "Emergent Possibility",
    "Estazunti's Soul Core of Convalescence", "Jiquani's Thesis",
    "Katla's Gloom", "Legacy of Chernobog's Pillar", "Soul Core of Atmohua",
    "Soul Core of Cholotl", "Soul Core of Citaqualotl", "Soul Core of Jiquani",
    "Soul Core of Opiloti", "Soul Core of Puhuarte", "Soul Core of Tacati",
    "Soul Core of Ticaba", "Soul Core of Topotante", "Soul Core of Tzamoto",
    "Soul Core of Xopec", "Soul Core of Zalatl", "Soul Core of Zantipi",
    "Uhtred's Sidereus", "Uromoti's Soul Core of Attenuation",
}
EE2_REVIEWED_V0161_AUGMENTS = {
    "Idol of Alira", "Idol of Egrin", "Idol of Kraityn", "Idol of Oak",
    "Legacy of Horns of Bynden", "Legacy of The Sentry",
}
EE2_REVIEWED_V0161_LEGACY_AUGMENTS = {
    "Legacy of Alkem Eira", "Legacy of Amor Mandragora",
    "Legacy of Bramblejack", "Legacy of Bristleboar", "Legacy of Bushwhack",
    "Legacy of Deidbell", "Legacy of Dionadair", "Legacy of Dunkelhalt",
    "Legacy of Elevore", "Legacy of Kingsguard", "Legacy of Legionstride",
    "Legacy of Oaksworn", "Legacy of Obern's Bastion", "Legacy of Serle's Grit",
    "Legacy of The Blood Thorn", "Legacy of The Knight-errant",
    "Legacy of The Smiling Knight", "Legacy of The Vile Knight",
    "Legacy of Tyranny's Grip",
}
EE2_REVIEWED_V0161_IDENTITIES = {
    ("ITEM", "Liquid Verisium", ""),
    ("ITEM", "Tethering Bands", ""),
    ("UNIQUE", "The Master's Reach", "Tethering Bands"),
}
EE2_REVIEWED_V0161_STAT_IDS = {
    "rune.stat_1228682002", "rune.stat_1573130764",
    "rune.stat_1881314095", "rune.stat_1984310483",
    "rune.stat_2174462855", "rune.stat_2511217560",
    "rune.stat_2211478554", "rune.stat_2709367754",
    "rune.stat_2861770798",
    "rune.stat_2916861134", "rune.stat_2968503605",
    "rune.stat_2995914769", "rune.stat_3537994888",
    "rune.stat_3686997387",
    "rune.stat_3824372849", "rune.stat_4226127445",
}
EE2_REVIEWED_RUNEFORGED_IDENTITIES = {
    ("ITEM", "Runeforged Warden Bow", ""),
    ("UNIQUE", "Ironbound", "Warden Bow"),
    ("UNIQUE", "Ironbound", "Runeforged Warden Bow"),
}
EE2_SOUL_CORE_STAT_IDS = {
    "rune.stat_1195319608", "rune.stat_138373935", "rune.stat_1519474779",
    "rune.stat_1839315243", "rune.stat_2139847597", "rune.stat_2203195791",
    "rune.stat_2305301734", "rune.stat_2336703514", "rune.stat_2487305362",
    "rune.stat_2527686725", "rune.stat_2621116283", "rune.stat_3148103963",
    "rune.stat_3174700878", "rune.stat_3268281424", "rune.stat_3791899485",
    "rune.stat_3985867204", "rune.stat_4081947835", "rune.stat_4169430079",
    "rune.stat_653358410", "rune.stat_995044379",
}
EE2_SOUL_CORE_OFFICIAL_STATS = {
    "rune.stat_1992191903": {
        "en": "# to Level of all Mark Skills",
        "ja": "全ての呪印スキルのレベル #",
    },
    "rune.stat_2148999925": {
        "en": "# to Level of all Warcry Skill Gems",
        "ja": "全てのウォークライスキルジェムのレベル #",
    },
    "rune.stat_2296009672": {
        "en": "# to Level of all Plant Skill Gems",
        "ja": "全てのプラントスキルジェムのレベル #",
    },
    "rune.stat_1062190843": {
        "en": "# to Level of all Storm Skill Gems",
        "ja": "全てのストームスキルジェムのレベル #",
    },
}
# Official Trade2 item metadata, verified in English and Japanese on 2026-12-31 JST.
STUDDED_BOOTS_NAME_UPDATES = [
    {"namespace": "ITEM", "ref_name": "Studded Boots", "names": {"ja": "スタッドブーツ"}},
    {
        "namespace": "ITEM", "ref_name": "Runeforged Studded Boots",
        "names": {"ja": "ルーンフォージのスタッドブーツ"},
    },
]

REVIEWED_OFFICIAL_STAT_OVERRIDES = {
    # From Nothing additions reviewed against official Trade2 /data/stats (2026-12-30 JST).
    # en snapshot SHA-256: 7529c07f741202e9e8be60b93173018c929b0067887a6c44efd0132ee693dbf8
    # ja snapshot SHA-256: cebba5e1ce010dd45cac9a0ce4bc52768a167a94d1042654aae3e245b244b59a
    "explicit.stat_2422708892|14793": {
        "type": "explicit",
        "text": {
            "en": "Passives in Radius of Embrace the Night can be Allocated\nwithout being connected to your tree",
            "ja": "エンブレイスナイトを中心とする範囲内のパッシブはツリーと繋げることなく割り当てることができる",
        },
    },
    "explicit.stat_2422708892|16498": {
        "type": "explicit",
        "text": {
            "en": "Passives in Radius of Indomitable Will can be Allocated\nwithout being connected to your tree",
            "ja": "インドミタブルウィルを中心とする範囲内のパッシブはツリーと繋げることなく割り当てることができる",
        },
    },
    "explicit.stat_2422708892|33255": {
        "type": "explicit",
        "text": {
            "en": "Passives in Radius of Emergency Aid can be Allocated\nwithout being connected to your tree",
            "ja": "エマージェンシーエイドを中心とする範囲内のパッシブはツリーと繋げることなく割り当てることができる",
        },
    },
    "explicit.stat_2422708892|33420": {
        "type": "explicit",
        "text": {
            "en": "Passives in Radius of Trarthan Ingenuity can be Allocated\nwithout being connected to your tree",
            "ja": "トラーサン・インジェニュイティを中心とする範囲内のパッシブはツリーと繋げることなく割り当てることができる",
        },
    },
    "explicit.stat_2422708892|55208": {
        "type": "explicit",
        "text": {
            "en": "Passives in Radius of Arcane Archery can be Allocated\nwithout being connected to your tree",
            "ja": "アーケインアーチェリーを中心とする範囲内のパッシブはツリーと繋げることなく割り当てることができる",
        },
    },
    "explicit.stat_2422708892|59451": {
        "type": "explicit",
        "text": {
            "en": "Passives in Radius of Withering Disintegration can be Allocated\nwithout being connected to your tree",
            "ja": "ウィザリングディスインテグレーションを中心とする範囲内のパッシブはツリーと繋げることなく割り当てることができる",
        },
    },
    # Official Trade2 JA text confirmed 2026-12-28 for the Open Weakness gloves.
    "explicit.stat_1393838912": {
        "type": "explicit",
        "text": {
            "en": "Eat a Soul when you Hit an enemy with an Open Weakness",
            "ja": "オープンウィークネス状態の敵に対するヒット時に魂を喰らう",
        },
    },
    "explicit.stat_2285766967": {
        "type": "explicit",
        "text": {
            "en": "#% of damage taken from enemies with an Open Weakness Recouped as Life",
            "ja": "オープンウィークネス状態の敵から受けたダメージの#%をライフとして回収する",
        },
    },
    # Trade2 appends `(金貨の山)` to this Stat; the two verified Japanese
    # tablet copy variants omit it. Keep the official text canonical.
    "explicit.stat_1276056105": {
        "type": "explicit", "text": {
            "en": "#% increased Gold found in Map (Gold Piles)",
            "ja": "マップで見つかるゴールドが#%増加する (金貨の山)",
        },
        "text_aliases": {
            "ja": [
                "マップで見つかるゴールドが#%追加する",
                "マップで見つかるゴールドが#%増加する",
            ],
        },
    },
    "fractured.stat_1276056105": {
        "type": "fractured", "text": {
            "en": "#% increased Gold found in Map (Gold Piles)",
            "ja": "マップで見つかるゴールドが#%増加する (金貨の山)",
        },
        "text_aliases": {
            "ja": [
                "マップで見つかるゴールドが#%追加する",
                "マップで見つかるゴールドが#%増加する",
            ],
        },
    },
    # Trade2 publishes the weapon-local and global Critical Hit Chance Stats
    # with identical visible text.  Keep the verified weapon Stat annotated as
    # Local internally so the parser can select it from the item category.
    "explicit.stat_2375316951": {
        "type": "explicit", "text": {
            "en": "#% increased Critical Hit Chance (Local)",
            "ja": "クリティカルヒット率が#%増加する (ローカル)",
        },
    },
    "fractured.stat_2375316951": {
        "type": "fractured", "text": {
            "en": "#% increased Critical Hit Chance (Local)",
            "ja": "クリティカルヒット率が#%増加する (ローカル)",
        },
    },
    "crafted.stat_2375316951": {
        "type": "crafted", "text": {
            "en": "#% increased Critical Hit Chance (Local)",
            "ja": "クリティカルヒット率が#%増加する (ローカル)",
        },
    },
    "explicit.stat_3348123876": {
        "type": "explicit", "text": {
            "en": "#% of Elemental Damage taken Recouped as Life",
            "ja": "受けた元素ダメージの#%をライフとして回収する",
        },
    },
    "fractured.stat_3348123876": {
        "type": "fractured", "text": {
            "en": "#% of Elemental Damage taken Recouped as Life",
            "ja": "受けた元素ダメージの#%をライフとして回収する",
        },
    },
    "explicit.stat_2081918629": {
        "type": "explicit", "text": {
            "en": "#% increased effect of Socketed Augment Items",
            "ja": "ソケットされているオーグメントの効果が#%増加する",
        },
    },
    "fractured.stat_2081918629": {
        "type": "fractured", "text": {
            "en": "#% increased effect of Socketed Augment Items",
            "ja": "ソケットされているオーグメントの効果が#%増加する",
        },
    },
    "crafted.stat_2081918629": {
        "type": "crafted", "text": {
            "en": "#% increased effect of Socketed Augment Items",
            "ja": "ソケットされているオーグメントの効果が#%増加する",
        },
    },
    "explicit.stat_2941585404": {
        "type": "explicit", "text": {
            "en": "#% increased Trap Damage",
            "ja": "トラップダメージが#%増加する",
        },
    },
    "explicit.stat_3417757416": {
        "type": "explicit", "text": {
            "en": "#% increased Cooldown Recovery Rate for throwing Traps",
            "ja": "トラップ投擲のクールダウン解消レートが#%増加する",
        },
    },
    "explicit.stat_836472423": {
        "type": "explicit", "text": {
            "en": "Small Passive Skills in Radius also grant #% increased Trap Damage",
            "ja": "範囲内のスモールパッシブスキルはトラップダメージが#%増加するも付与する",
        },
    },
    "explicit.stat_1010044143": {
        "type": "explicit", "text": {
            "en": "# to Trap Limit", "ja": "トラップの上限 #",
        },
    },
    "explicit.stat_93265040": {
        "type": "explicit", "text": {
            "en": "Notable Passive Skills in Radius also grant #% increased Cooldown Recovery Rate for throwing Traps",
            "ja": "範囲内のノータブルパッシブスキルはトラップ投擲のクールダウン解消レートが#%増加するも付与する",
        },
    },
    "explicit.stat_239953100": {
        "type": "explicit", "text": {
            "en": "# to Level of all Trap Skills",
            "ja": "全てのトラップスキルのレベル #",
        },
    },
    "implicit.stat_4001105802": {
        "type": "implicit", "text": {
            "en": "Skills which Throw Traps have +# Cooldown Use",
            "ja": "トラップを投げるスキルのクールダウン使用回数 +#回",
        },
    },
    "implicit.stat_1010044143": {
        "type": "implicit", "text": {
            "en": "# to Trap Limit", "ja": "トラップの上限 #",
        },
    },
    "implicit.stat_3394747091": {
        "type": "implicit", "text": {
            "en": "Trap Rearm time is # second",
            "ja": "トラップの再武装時間は#秒",
        },
    },
    "implicit.stat_138409382": {
        "type": "implicit", "text": {
            "en": "Traps have #% Surpassing Chance to Rearm",
            "ja": "トラップは#%の超過可能確率で再武装する",
        },
    },
    "fractured.stat_1010044143": {
        "type": "fractured", "text": {
            "en": "# to Trap Limit", "ja": "トラップの上限 #",
        },
    },
    "fractured.stat_3417757416": {
        "type": "fractured", "text": {
            "en": "#% increased Cooldown Recovery Rate for throwing Traps",
            "ja": "トラップ投擲のクールダウン解消レートが#%増加する",
        },
    },
    "fractured.stat_239953100": {
        "type": "fractured", "text": {
            "en": "# to Level of all Trap Skills",
            "ja": "全てのトラップスキルのレベル #",
        },
    },
    "desecrated.stat_3417757416": {
        "type": "desecrated", "text": {
            "en": "#% increased Cooldown Recovery Rate for throwing Traps",
            "ja": "トラップ投擲のクールダウン解消レートが#%増加する",
        },
    },
    "desecrated.stat_239953100": {
        "type": "desecrated", "text": {
            "en": "# to Level of all Trap Skills",
            "ja": "全てのトラップスキルのレベル #",
        },
    },
    "desecrated.stat_1010044143": {
        "type": "desecrated", "text": {
            "en": "# to Trap Limit", "ja": "トラップの上限 #",
        },
    },
    "explicit.stat_3520418269": {
        "type": "explicit", "text": {
            "en": "Monsters from Verisium Remnants drop #% increased Verisium",
            "ja": "ヴェリシウムレムナントのモンスターがドロップするヴェリシウムが#%増加する",
        },
    },
    "explicit.stat_1183698646": {
        "type": "explicit", "text": {
            "en": "Expeditions contain 1 Additional Boss encased in ice in Map",
            "ja": "マップのエクスペディションに氷に包まれたボスが追加で1体出現する",
        },
    },
    "explicit.stat_1109460697": {
        "type": "explicit", "text": {
            "en": "Expeditions contain 1 Additional Verisium Sentry in Map",
            "ja": "マップのエクスペディションにヴェリシウムセントリーが追加で1体出現する",
        },
    },
    "explicit.stat_2905096233": {
        "type": "explicit", "text": {
            "en": "#% increased Expedition Monster Rarity in Map",
            "ja": "マップでエクスペディションのモンスターレアリティが#%増加する",
        },
    },
    "explicit.stat_2852112245": {
        "type": "explicit", "text": {
            "en": "Expeditions contain 1 Vaal Relic in Map",
            "ja": "Expeditions contain 1 Vaal Relic in Map",
        },
    },
    "explicit.stat_181823691": {
        "type": "explicit", "text": {
            "en": "Expeditions contain 1 buried Strongbox in Map",
            "ja": "マップのエクスペディションに埋められたストロングボックスが1個出現する",
        },
    },
    "explicit.stat_3653794255": {
        "type": "explicit", "text": {
            "en": "Expeditions have +#% Surpassing chance to contain an additional Verisium Remnant",
            "ja": "エクスペディションに+#%の超過可能確率でヴェリシウムレムナントが追加で1個出現する",
        },
    },
    "explicit.stat_3871299443": {
        "type": "explicit", "text": {
            "en": "Verisium Remnants have +#% chance to add an additional Runic Modifier in Map",
            "ja": "マップのヴェリシウムレムナントは+#%の確率でルーンモッドを追加で1個持つ",
        },
    },
    "explicit.stat_3039133122": {
        "type": "explicit", "text": {
            "en": "#% increased Expedition Explosive Area of Effect in Map",
            "ja": "#% increased Expedition Explosive Area of Effect in Map",
        },
    },
    "explicit.stat_3963944561": {
        "type": "explicit", "text": {
            "en": "The first unearthed Runic Monster will be a Rare Monster in Map",
            "ja": "マップで最初に発掘される1体のルーニックモンスターはレアモンスターになる",
        },
    },
    "explicit.stat_779964546": {
        "type": "explicit",
        "text": {
            "en": "Expeditions have +#% Surpassing chance to Duplicate Runic Monsters in Map",
            "ja": "マップのエクスペディションは+#%の超過可能確率でルーニックモンスターを複製する",
        },
    },
    # Trade2 still publishes this Ritual Tablet Stat as the fixed singular
    # `an additional time` / `追加で1回`, while current detailed item copy
    # exposes its 1-3 roll. Keep the same official Stat id, but restore the
    # numeric placeholder used by the live item text.
    "explicit.stat_120737942": {
        "type": "explicit",
        "text": {
            "en": "Ritual Altars in Map allow rerolling Favours # additional times",
            "ja": "マップのリチュアルの祭壇は恩寵を追加で#回リロールできる",
        },
    },
}
EE2_WEAPON_CATEGORIES = [
    "Bow", "Claw", "Crossbow", "Dagger", "Flail", "One Hand Axe",
    "One Hand Mace", "One Hand Sword", "Spear", "Talisman", "Two Hand Axe",
    "Two Hand Mace", "Two Hand Sword", "Warstaff", "Wand", "Staff", "Sceptre",
    "Trap",
]
EE2_SOUL_CORE_EXTRA_AUGMENTS = {
    "Jiquani's Soul Core of Targeting": {
        "ref_name": "Jiquani's Soul Core of Targeting",
        "names": {
            "en": "Jiquani's Soul Core of Targeting",
            "ja": "ジクアニの照準のソウルコア",
        },
        "effects": [{
            "categories": ["Wand", "Staff", "Sceptre"],
            "text": {
                "en": "# to Level of all Mark Skills",
                "ja": "全ての呪印スキルのレベル #",
            },
            "values": [1], "trade_ids": ["rune.stat_1992191903"],
            "socket_bound": False,
        }],
    },
    "Jiquani's Soul Core of Rallying": {
        "ref_name": "Jiquani's Soul Core of Rallying",
        "names": {
            "en": "Jiquani's Soul Core of Rallying",
            "ja": "ジクアニの決起のソウルコア",
        },
        "effects": [{
            "categories": EE2_WEAPON_CATEGORIES,
            "text": {
                "en": "# to Level of all Warcry Skill Gems",
                "ja": "全てのウォークライスキルジェムのレベル #",
            },
            "values": [1], "trade_ids": ["rune.stat_2148999925"],
            "socket_bound": False,
        }],
    },
    "Jiquani's Soul Core of Abundance": {
        "ref_name": "Jiquani's Soul Core of Abundance",
        "names": {
            "en": "Jiquani's Soul Core of Abundance",
            "ja": "ジクアニの豊富さのソウルコア",
        },
        "effects": [{
            "categories": EE2_WEAPON_CATEGORIES,
            "text": {
                "en": "# to Level of all Plant Skill Gems",
                "ja": "全てのプラントスキルジェムのレベル #",
            },
            "values": [1], "trade_ids": ["rune.stat_2296009672"],
            "socket_bound": False,
        }],
    },
    "Jiquani's Soul Core of Thundering": {
        "ref_name": "Jiquani's Soul Core of Thundering",
        "names": {
            "en": "Jiquani's Soul Core of Thundering",
            "ja": "ジクアニの雷鳴のソウルコア",
        },
        "effects": [{
            "categories": EE2_WEAPON_CATEGORIES,
            "text": {
                "en": "# to Level of all Storm Skill Gems",
                "ja": "全てのストームスキルジェムのレベル #",
            },
            "values": [1], "trade_ids": ["rune.stat_1062190843"],
            "socket_bound": False,
        }],
    },
}


def _related_japanese_overrides() -> tuple[dict, ...]:
    payload = json.loads(RELATED_JAPANESE_OVERRIDES.read_text(encoding="utf-8"))
    return tuple(payload.get("overrides", ()))


def _related_identity_aliases() -> dict[str, str]:
    payload = json.loads(RELATED_JAPANESE_OVERRIDES.read_text(encoding="utf-8"))
    return {row["from"]: row["to"] for row in payload.get("aliases", ())}


def _identity_japanese_overrides() -> tuple[dict, ...]:
    payload = json.loads(IDENTITY_JAPANESE_OVERRIDES.read_text(encoding="utf-8"))
    return tuple(payload.get("overrides", ()))


def _v0165_reviewed_overrides() -> dict:
    payload = json.loads(V0165_REVIEWED_OVERRIDES.read_text(encoding="utf-8"))
    if payload.get("schema_version") != 1:
        raise ValueError("unsupported v0.16.5 reviewed override schema")
    return payload


def _v0165_source(payload: dict) -> dict:
    source = payload["source"]
    return {
        "component": "PoE2 1.0 reviewed identities and Stats",
        "verified_at": source["verified_at"],
        "ee2": {
            "repository": source["ee2_repository"],
            "from": source["ee2_from"],
            "to": source["ee2_to"],
        },
        "endpoints": source["official"],
    }


def _dagger_reviewed_overrides() -> dict:
    payload = json.loads(DAGGER_REVIEWED_OVERRIDES.read_text(encoding="utf-8"))
    if payload.get("schema_version") != 1:
        raise ValueError("unsupported dagger reviewed override schema")
    return payload


def _dagger_source(payload: dict) -> dict:
    source = payload["source"]
    return {
        "component": "PoE2 1.0 reviewed Dagger identities and Stats",
        "verified_at": source["verified_at"],
        "endpoints": source["official"],
        "classification_cross_check": source["classification_cross_check"],
    }


def _gem_reviewed_overrides() -> dict:
    payload = json.loads(GEM_REVIEWED_OVERRIDES.read_text(encoding="utf-8"))
    if payload.get("schema_version") != 1:
        raise ValueError("unsupported gem reviewed override schema")
    return payload


def _gem_source(payload: dict) -> dict:
    source = payload["source"]
    return {
        "component": "PoE2 1.0 reviewed Gem identities",
        "verified_at": source["verified_at"],
        "endpoints": source["official"],
        "baseline": source["baseline"],
        "alignment": source["alignment"],
        "classification_cross_check": source["classification_cross_check"],
    }


def _unique_reviewed_overrides() -> dict:
    payload = json.loads(UNIQUE_REVIEWED_OVERRIDES.read_text(encoding="utf-8"))
    if payload.get("schema_version") != 1:
        raise ValueError("unsupported unique reviewed override schema")
    return payload


def _unique_source(payload: dict) -> dict:
    source = payload["source"]
    return {
        "component": "PoE2 1.0 reviewed Unique identities and Stats",
        "verified_at": source["verified_at"],
        "endpoints": source["official"],
        "alignment": source["alignment"],
        "classification_cross_check": source["classification_cross_check"],
    }


def _all_category_reviewed_overrides() -> dict:
    payload = json.loads(ALL_CATEGORY_REVIEWED_OVERRIDES.read_text(encoding="utf-8"))
    if payload.get("schema_version") != 1:
        raise ValueError("unsupported all-category reviewed override schema")
    return payload


def _all_category_source(payload: dict) -> dict:
    source = payload["source"]
    return {
        "component": "PoE2 1.0 reviewed all-category identities",
        "verified_at": source["verified_at"],
        "endpoints": source["official"],
        "alignment": source["alignment"],
        "classification_cross_check": source["poe2db"],
    }


def _desecration_reviewed_stats() -> dict:
    payload = json.loads(DESECRATION_REVIEWED_STATS.read_text(encoding="utf-8"))
    if payload.get("schema_version") != 1:
        raise ValueError("unsupported desecration reviewed Stat schema")
    entries = payload.get("stat_entries")
    if not isinstance(entries, list) or not entries:
        raise ValueError("desecration reviewed Stats must not be empty")
    ids = [row.get("id") for row in entries]
    if not all(ids) or len(ids) != len(set(ids)):
        raise ValueError("desecration reviewed Stat ids must be present and unique")
    for row in entries:
        text = row.get("text") or {}
        if not all(isinstance(text.get(language), str) and text[language]
                   for language in ("en", "ja")):
            raise ValueError("desecration reviewed Stats require bilingual text")
        aliases = row.get("text_aliases") or {}
        if any(
            language not in {"en", "ja"}
            or not isinstance(values, list)
            or not values
            or not all(isinstance(value, str) and value for value in values)
            or any(value.count("#") != text[language].count("#") for value in values)
            for language, values in aliases.items()
        ):
            raise ValueError(
                "desecration reviewed Stat aliases must preserve numeric placeholders"
            )
    return payload


def _v0165_reviewed_stat_texts() -> dict:
    payload = json.loads(V0165_REVIEWED_STAT_TEXTS.read_text(encoding="utf-8"))
    if payload.get("schema_version") != 1:
        raise ValueError("unsupported v0.16.5 reviewed Stat text schema")
    entries = payload.get("stat_entries")
    if not isinstance(entries, list) or not entries:
        raise ValueError("v0.16.5 reviewed Stat texts must not be empty")
    ids = [row.get("id") for row in entries]
    if not all(ids) or len(ids) != len(set(ids)):
        raise ValueError("v0.16.5 reviewed Stat text ids must be present and unique")
    for row in entries:
        text = row.get("text") or {}
        if not all(isinstance(text.get(language), str) and text[language]
                   for language in ("en", "ja")):
            raise ValueError("v0.16.5 reviewed Stats require bilingual text")
        aliases = row.get("text_aliases") or {}
        if any(
            language not in {"en", "ja"}
            or not isinstance(values, list)
            or not values
            or not all(isinstance(value, str) and value for value in values)
            or any(value.count("#") != text[language].count("#") for value in values)
            for language, values in aliases.items()
        ):
            raise ValueError(
                "v0.16.5 reviewed Stat aliases must preserve numeric placeholders"
            )
    return payload


def _affinity_reviewed_stats() -> dict:
    payload = json.loads(AFFINITY_REVIEWED_STATS.read_text(encoding="utf-8"))
    if payload.get("schema_version") != 1:
        raise ValueError("unsupported Affinity reviewed Stat schema")
    translations = payload.get("translations")
    if not isinstance(translations, dict):
        raise ValueError("Affinity reviewed translations are missing")
    translated_levels = translations.get("levels")
    translated_names = translations.get("names")
    if not isinstance(translated_levels, dict) or not isinstance(translated_names, dict):
        raise ValueError("Affinity reviewed translations are incomplete")
    families = payload.get("families")
    if not isinstance(families, list) or len(families) != 3:
        raise ValueError("Affinity reviewed Stats must contain three families")
    entries = []
    option_names = set()
    for family in families:
        stat_id = str(family.get("stat_id", ""))
        level = str(family.get("level", ""))
        options = family.get("options")
        if not stat_id or not level or not isinstance(options, list) or not options:
            raise ValueError("Affinity reviewed Stat family is incomplete")
        translated_level = str(translated_levels.get(level, ""))
        if not translated_level:
            raise ValueError(f"Affinity reviewed level translation is missing: {level}")
        option_ids = [row.get("id") for row in options]
        if len(option_ids) != len(set(option_ids)):
            raise ValueError("Affinity reviewed option IDs must be unique per family")
        for option in options:
            name = str(option.get("name", ""))
            option_id = option.get("id")
            if not isinstance(option_id, int) or option_id <= 0 or not name:
                raise ValueError("Affinity reviewed option is incomplete")
            translated_name = str(translated_names.get(name, ""))
            if not translated_name:
                raise ValueError(f"Affinity reviewed name translation is missing: {name}")
            option_names.add(name)
            legacy_ja = f"{level} {name} Affinityを付与する"
            entries.append({
                "id": f"{stat_id}|{option_id}",
                "type": "explicit",
                "text": {
                    "en": f"Grants {level} {name} Affinity",
                    "ja": (
                        f"{translated_name}アフィニティー "
                        f"({translated_level})を付与する"
                    ),
                },
                "text_aliases": {"ja": [legacy_ja]},
            })
    if len(entries) != 97 or len({row["id"] for row in entries}) != 97:
        raise ValueError("Affinity reviewed Stats must expand to 97 unique IDs")
    if option_names != set(translated_names):
        raise ValueError("Affinity reviewed name translations must match option names")
    return {**payload, "stat_entries": entries}


def _affinity_source(payload: dict) -> dict:
    source = payload["source"]
    return {
        "component": source["component"],
        "verified_at": source["verified_at"],
        "official": source["official"],
        "selection": source["selection"],
    }


def _v0165_stat_text_source(payload: dict) -> dict:
    source = payload["source"]
    return {
        "component": source["component"],
        "verified_at": source["verified_at"],
        "ee2": source["ee2"],
        "official": source["official"],
        "selection": source["selection"],
        "audit_detail_sha256": source["audit_detail_sha256"],
    }


def _v101_reviewed_overrides() -> dict:
    payload = json.loads(V101_REVIEWED_OVERRIDES.read_text(encoding="utf-8"))
    if payload.get("schema_version") != 1:
        raise ValueError("unsupported v1.0.101 reviewed override schema")
    identities = payload.get("identity_entries")
    stats = payload.get("stat_entries")
    augments = payload.get("augment_entries")
    if not isinstance(identities, list) or len(identities) != 34:
        raise ValueError("v1.0.101 reviewed identities must contain 34 rows")
    identity_keys = {
        (row.get("namespace"), row.get("ref_name"), row.get("base_ref", ""))
        for row in identities
    }
    if len(identity_keys) != 33:
        raise ValueError("v1.0.101 reviewed identities must contain 33 keys")
    if not isinstance(stats, list) or len(stats) != 710:
        raise ValueError("v1.0.101 reviewed Stats must contain 710 IDs")
    if len({row.get("id") for row in stats}) != len(stats):
        raise ValueError("v1.0.101 reviewed Stat IDs must be unique")
    if not isinstance(augments, list) or len(augments) != 13:
        raise ValueError("v1.0.101 reviewed Augments must contain 13 definitions")
    if len({row.get("ref_name") for row in augments}) != len(augments):
        raise ValueError("v1.0.101 reviewed Augment refNames must be unique")
    for row in stats:
        text = row.get("text") or {}
        if not row.get("id") or not all(text.get(language) for language in ("en", "ja")):
            raise ValueError("v1.0.101 reviewed Stats require IDs and bilingual text")
    for row in augments:
        if not row.get("ref_name") or not row.get("effects"):
            raise ValueError("v1.0.101 reviewed Augments require effects")
        for effect in row["effects"]:
            text = effect.get("text") or {}
            if (
                not effect.get("categories")
                or not effect.get("trade_ids")
                or not all(text.get(language) for language in ("en", "ja"))
                or "values" not in effect
                or "socket_bound" not in effect
            ):
                raise ValueError("v1.0.101 reviewed Augment effects are incomplete")
    return payload


def _v101_source(payload: dict) -> dict:
    source = payload["source"]
    return {
        "component": "EE2 v1.0.101 reviewed identities, Stats, and Augments",
        "verified_at": source["verified_at"],
        "ee2": {
            "repository": source["ee2_repository"],
            "from": source["ee2_from"],
            "to": source["ee2_to"],
            "release": source["release"],
        },
        "official_sha256": source["official_sha256"],
        "selection": source["selection"],
    }


def _v103_reviewed_overrides() -> dict:
    payload = json.loads(V103_REVIEWED_OVERRIDES.read_text(encoding="utf-8"))
    if payload.get("schema_version") != 1:
        raise ValueError("unsupported v1.0.103 reviewed override schema")
    expected_lengths = {
        "identity_entries": 40,
        "identity_name_updates": 12,
        "identity_ref_replacements": 3,
        "identity_category_updates": 45,
        "stat_entries": 71,
        "stat_new_ids": 66,
        "stat_updated_ids": 5,
        "augment_entries": 7,
        "augment_new_ref_names": 6,
        "augment_updated_ref_names": 1,
    }
    for key, expected in expected_lengths.items():
        value = payload.get(key)
        if not isinstance(value, list) or len(value) != expected:
            raise ValueError(f"v1.0.103 reviewed {key} must contain {expected} rows")
    identities = payload["identity_entries"]
    identity_keys = {
        (row.get("namespace"), row.get("ref_name"), row.get("base_ref", ""))
        for row in identities
    }
    if len(identity_keys) != 40:
        raise ValueError("v1.0.103 reviewed identity keys must be unique")
    stat_ids = [row.get("id") for row in payload["stat_entries"]]
    if not all(stat_ids) or len(stat_ids) != len(set(stat_ids)):
        raise ValueError("v1.0.103 reviewed Stat IDs must be present and unique")
    if set(stat_ids) != set(payload["stat_new_ids"]) | set(payload["stat_updated_ids"]):
        raise ValueError("v1.0.103 reviewed Stat selection does not match entries")
    excluded = (payload.get("source") or {}).get("excluded") or {}
    if "fractured.stat_264262054" not in excluded.get("unverified_stat_ids", []):
        raise ValueError("v1.0.103 unverified Stat must remain explicitly excluded")
    if set(stat_ids) & set(excluded.get("unverified_stat_ids", [])):
        raise ValueError("v1.0.103 reviewed Stats include an excluded ID")
    for row in payload["stat_entries"]:
        text = row.get("text") or {}
        if not all(isinstance(text.get(language), str) and text[language]
                   for language in ("en", "ja")):
            raise ValueError("v1.0.103 reviewed Stats require bilingual text")
        aliases = row.get("text_aliases") or {}
        if any(
            language not in {"en", "ja"}
            or not isinstance(values, list)
            or not values
            or not all(isinstance(value, str) and value for value in values)
            or any(value.count("#") != text[language].count("#") for value in values)
            for language, values in aliases.items()
        ):
            raise ValueError(
                "v1.0.103 reviewed Stat aliases must preserve numeric placeholders"
            )
    augments = payload["augment_entries"]
    if len({row.get("ref_name") for row in augments}) != 7:
        raise ValueError("v1.0.103 reviewed Augment refNames must be unique")
    for row in augments:
        if not row.get("ref_name") or row.get("max_count") != 1 or not row.get("effects"):
            raise ValueError("v1.0.103 reviewed Augments are incomplete")
        for effect in row["effects"]:
            text = effect.get("text") or {}
            if (
                not effect.get("categories")
                or not effect.get("trade_ids")
                or not all(text.get(language) for language in ("en", "ja"))
                or "values" not in effect
                or effect.get("socket_bound") is not True
            ):
                raise ValueError("v1.0.103 reviewed Augment effects are incomplete")
    bristleboar = next(
        row for row in augments if row["ref_name"] == "Legacy of Bristleboar"
    )
    if [effect["values"] for effect in bristleboar["effects"]] != [[5], [60]]:
        raise ValueError("v1.0.103 Bristleboar effects must preserve 5/60 separation")
    return payload


def _v103_source(payload: dict) -> dict:
    source = payload["source"]
    return {
        "component": "EE2 v1.0.103 reviewed identities, Stats, and Augments",
        "verified_at": source["verified_at"],
        "ee2": {
            "repository": source["ee2_repository"],
            "from": source["ee2_from"],
            "to": source["ee2_to"],
            "release": source["release"],
        },
        "official_sha256": source["official_sha256"],
        "selection": source["selection"],
        "excluded": source["excluded"],
    }


def _desecration_source(payload: dict) -> dict:
    source = payload["source"]
    return {
        "component": "PoE2 1.0 reviewed Desecration Tier Stats",
        "verified_at": source["verified_at"],
        "endpoints": source["official"],
        "selection": source["selection"],
    }


def resolve_ee2_revision(
    ee2_root: Path, *, expected_revision: str | None = None,
) -> str:
    """Return the real EE2 checkout HEAD and reject untrusted source roots."""
    try:
        top_level = subprocess.check_output(
            ["git", "-C", str(ee2_root), "rev-parse", "--show-toplevel"],
            text=True, stderr=subprocess.DEVNULL,
        ).strip()
        revision = subprocess.check_output(
            ["git", "-C", str(ee2_root), "rev-parse", "HEAD"],
            text=True, stderr=subprocess.DEVNULL,
        ).strip()
    except (OSError, subprocess.CalledProcessError) as exc:
        raise ValueError("EE2 source must be a Git checkout") from exc
    if Path(top_level).resolve() != ee2_root.resolve():
        raise ValueError("EE2 source must be the Git checkout root")
    if expected_revision is not None and revision != expected_revision:
        raise ValueError(
            f"EE2 checkout {revision} does not match expected revision "
            f"{expected_revision}"
        )
    return revision


def _ee2_source(component: str, revision: str, *, reason: str = "direct build") -> dict:
    return {
        "repository": EE2_REPOSITORY,
        "revision": revision,
        "component": component,
        "reason": reason,
    }


class IdentityReviewRequired(ValueError):
    def __init__(self, anomalies: list[dict]):
        self.anomalies = anomalies
        kinds = sorted({str(row.get("kind", "unknown")) for row in anomalies})
        super().__init__(
            "EE2 bilingual identity review required: " + ", ".join(kinds)
        )


def _audited_poe2_icon_url(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    url = value.strip()
    if not url or url == "%NOT_FOUND%" or not url.startswith(POE_CDN_ICON_PREFIX):
        return None
    return url


def _ee2_identity_key(row: dict) -> tuple[str, str, str]:
    namespace = str(row.get("namespace", ""))
    ref_name = str(row.get("refName", ""))
    base_ref = str((row.get("unique") or {}).get("base", ""))
    return namespace, ref_name, base_ref


def _indexed_ee2_rows(rows: list[dict], language: str) -> dict[tuple[str, str, str], dict]:
    indexed: dict[tuple[str, str, str], dict] = {}
    anomalies = []
    for row in rows:
        key = _ee2_identity_key(row)
        if not key[1]:
            continue
        if not key[0]:
            anomalies.append({
                "kind": "missing_namespace", "language": language,
                "ref_name": key[1],
            })
            continue
        if key in indexed:
            anomalies.append({
                "kind": "duplicate_key", "language": language,
                "key": list(key),
            })
            continue
        indexed[key] = row
    if anomalies:
        raise IdentityReviewRequired(anomalies)
    return indexed


def _paired_ee2_rows(
    localized: dict[str, list[dict]], *, require_augment: bool = False,
    ref_names: set[str] | None = None,
) -> list[tuple[dict, dict]]:
    augment_keys = {
        _ee2_identity_key(row)
        for row in localized["en"]
        if bool(row.get("augment"))
    }
    selected = {
        language: [
            row for row in rows
            if (not require_augment or _ee2_identity_key(row) in augment_keys)
            and (ref_names is None or row.get("refName") in ref_names)
        ]
        for language, rows in localized.items()
    }
    english = _indexed_ee2_rows(selected["en"], "English")
    japanese = _indexed_ee2_rows(selected["ja"], "Japanese")
    if english.keys() != japanese.keys():
        missing_ja = sorted(english.keys() - japanese.keys())
        missing_en = sorted(japanese.keys() - english.keys())
        raise IdentityReviewRequired([
            *({"kind": "missing_japanese_key", "key": list(key)} for key in missing_ja),
            *({"kind": "missing_english_key", "key": list(key)} for key in missing_en),
        ])
    return [(english[key], japanese[key]) for key in english]


def _verified_identity_names(entries: list[dict] | None) -> dict[tuple[str, str, str], str]:
    if entries is None:
        path = OUTPUT / "identity_index.json"
        entries = json.loads(path.read_text(encoding="utf-8"))["entries"] if path.exists() else []
    return {
        (
            str(row.get("namespace", "")), str(row.get("ref_name", "")),
            str(row.get("base_ref", "")),
        ): str((row.get("names") or {}).get("ja", ""))
        for row in entries
    }


def _reject_unreviewed_japanese_changes(
    entries: list[dict], verified_entries: list[dict] | None,
) -> None:
    verified = _verified_identity_names(verified_entries)
    approved = {
        (
            str(row.get("namespace", "")), str(row.get("ref_name", "")),
            str(row.get("base_ref", "")),
        ): str(row.get("japanese", ""))
        for row in (*_identity_japanese_overrides(), *_related_japanese_overrides())
    }
    anomalies = []
    for row in entries:
        key = (
            str(row.get("namespace", "")), str(row.get("ref_name", "")),
            str(row.get("base_ref", "")),
        )
        candidate = str((row.get("names") or {}).get("ja", ""))
        previous = verified.get(key)
        if previous and candidate != previous and approved.get(key) != candidate:
            anomalies.append({
                "kind": "unreviewed_japanese_name_change", "key": list(key),
                "previous": previous, "candidate": candidate,
            })
    if anomalies:
        raise IdentityReviewRequired(anomalies)


def _write_identity_review_report(
    path: Path, *, revision: str | None, anomalies: list[dict],
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": 1,
        "status": "blocked",
        "source": {
            "repository": EE2_REPOSITORY,
            "revision": revision,
        },
        "anomalies": anomalies,
    }
    handle, temporary = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent,
    )
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise


def _append_source_revision(
    payload: dict, *, component: str, revision: str, reason: str,
) -> None:
    rows = payload.setdefault("source_revisions", [])
    source = _ee2_source(component, revision, reason=reason)
    if source not in rows:
        rows.append(source)


def _apply_japanese_identity_overrides(
    entries: list[dict], overrides: tuple[dict, ...],
) -> None:
    # Unique names can legitimately exist on multiple current/legacy bases.
    # Key them by base as well so adding a new variant never rewrites an
    # already reviewed variant with the same display name.
    by_key = {
        (
            row.get("namespace"), row.get("ref_name"),
            row.get("base_ref", ""),
        ): row
        for row in entries
    }
    for override in overrides:
        key = (
            override["namespace"], override["ref_name"],
            override.get("base_ref", ""),
        )
        row = by_key.get(key)
        if row is None:
            row = {
                "namespace": override["namespace"],
                "ref_name": override["ref_name"],
                "names": {"en": override["ref_name"]},
            }
            if override.get("base_ref"):
                row["base_ref"] = override["base_ref"]
            if override.get("category"):
                row["category"] = override["category"]
            entries.append(row)
            by_key[key] = row
        row.setdefault("names", {})["ja"] = override["japanese"]
        if override.get("base_ref"):
            row["base_ref"] = override["base_ref"]
        if override.get("category"):
            row["category"] = override["category"]


def _apply_reviewed_identity_overrides(entries: list[dict]) -> None:
    deprecated = {
        (row["namespace"], row["name"])
        for value in _related_identity_aliases()
        for row in (_related_identity(value),)
    }
    entries[:] = [
        row for row in entries
        if (row.get("namespace"), row.get("ref_name")) not in deprecated
    ]
    _apply_japanese_identity_overrides(entries, _related_japanese_overrides())
    _apply_japanese_identity_overrides(entries, _identity_japanese_overrides())
    discriminator_rows = []
    for path in (V0165_REVIEWED_OVERRIDES, ALL_CATEGORY_REVIEWED_OVERRIDES):
        payload = json.loads(path.read_text(encoding="utf-8"))
        discriminator_rows.extend(
            row for row in payload.get("identity_entries", ())
            if row.get("identity_stat_ids")
        )
    by_key = {
        (row.get("namespace"), row.get("ref_name"), row.get("base_ref", "")): row
        for row in entries
    }
    for reviewed in discriminator_rows:
        key = (
            reviewed.get("namespace"), reviewed.get("ref_name"),
            reviewed.get("base_ref", ""),
        )
        row = by_key.get(key)
        if row is None:
            # Focused fixture builds may intentionally include only a subset
            # of identities. Full runtime generation is covered by the
            # discriminator-presence regression below.
            continue
        row["identity_stat_ids"] = list(reviewed["identity_stat_ids"])
        if reviewed.get("tags"):
            row["tags"] = list(reviewed["tags"])


def resolve_locked_source(
    source_id: str,
    lock_path: Path = SOURCE_LOCK,
    root: Path = ROOT,
) -> Path:
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    source = (lock.get("sources") or {}).get(source_id)
    if source is None:
        raise KeyError(f"source lock does not contain {source_id}")
    path = root / source["path"]
    if not path.is_file():
        raise FileNotFoundError(f"locked source does not exist: {path}")
    return path


def _load(name: str) -> dict:
    return json.loads(resolve_locked_source(Path(name).stem).read_text(encoding="utf-8"))


def _signature(entry: dict) -> tuple:
    flags = entry.get("flags") or {}
    return (
        str(entry.get("disc", "")), bool(entry.get("name")),
        bool(flags.get("unique")), tuple(sorted(flags)),
    )


def _aligned(english: list[dict], japanese: list[dict]):
    ei = ji = 0
    while ei < len(english) and ji < len(japanese):
        en, ja = english[ei], japanese[ji]
        if _signature(en) == _signature(ja):
            yield en, ja
            ei += 1
            ji += 1
            continue
        lookahead = 8
        en_skip = next((n for n in range(1, lookahead + 1)
                        if ei + n < len(english) and _signature(english[ei + n]) == _signature(ja)), None)
        ja_skip = next((n for n in range(1, lookahead + 1)
                        if ji + n < len(japanese) and _signature(japanese[ji + n]) == _signature(en)), None)
        if en_skip is not None and (ja_skip is None or en_skip < ja_skip):
            ei += en_skip
        elif ja_skip is not None and (en_skip is None or ja_skip < en_skip):
            ji += ja_skip
        else:
            ei += 1
            ji += 1


def build_identity_index(
    ee2_root: Path | None = None, *, expected_revision: str | None = None,
    verified_entries: list[dict] | None = None,
    ref_names: set[str] | None = None,
) -> dict:
    if ee2_root is not None:
        revision = resolve_ee2_revision(
            ee2_root, expected_revision=expected_revision,
        )
        localized = {}
        for language in ("en", "ja"):
            path = ee2_root / "renderer" / "public" / "data" / language / "items.ndjson"
            localized[language] = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
        entries = []
        for en, ja in _paired_ee2_rows(localized, ref_names=ref_names):
            row = {
                "namespace": en["namespace"], "ref_name": en["refName"],
                "names": {"en": en["name"], "ja": ja["name"]},
            }
            # Keep the EE2 base variant fingerprint.  Several PoE2 bases share
            # the same localized name (and occasionally even the same refName),
            # so flattening these fields makes exact Trade2 identity resolution
            # impossible for copied rare/magic equipment.
            if en.get("tags"):
                row["tags"] = list(en["tags"])
            if en.get("armour"):
                row["armour"] = {
                    key: list(value) for key, value in en["armour"].items()
                }
            if en.get("craftable", {}).get("category"):
                row["category"] = en["craftable"]["category"]
            if en.get("unique"):
                row["base_ref"] = en["unique"].get("base", "")
            if en.get("namespace") == "UNIQUE" and str(en.get("refName", "")).strip().upper() != "INCOMPLETE":
                icon = _audited_poe2_icon_url(en.get("icon"))
                if icon:
                    row["icon"] = icon
            entries.append(row)
        _apply_reviewed_identity_overrides(entries)
        _reject_unreviewed_japanese_changes(entries, verified_entries)
        return {
            "schema_version": 2,
            "source": _ee2_source("identity", revision),
            "entries": entries,
        }

    en_groups = {row["id"]: row["entries"] for row in _load("items_en.json")["result"]}
    ja_groups = {row["id"]: row["entries"] for row in _load("items_ja.json")["result"]}
    entries = []
    seen = set()
    for group_id, english in en_groups.items():
        for en, ja in _aligned(english, ja_groups.get(group_id, [])):
            base = str(en.get("type", "")).strip()
            ja_base = str(ja.get("type", "")).strip()
            name = str(en.get("name", "")).strip()
            ja_name = str(ja.get("name", "")).strip()
            if base and ("ITEM", base) not in seen:
                entries.append({
                    "namespace": "ITEM", "ref_name": base, "group": group_id,
                    "names": {"en": base, "ja": ja_base or base},
                })
                seen.add(("ITEM", base))
            if name and ("UNIQUE", name) not in seen:
                entries.append({
                    "namespace": "UNIQUE", "ref_name": name, "base_ref": base,
                    "group": group_id, "names": {"en": name, "ja": ja_name or name},
                })
                seen.add(("UNIQUE", name))
    _apply_reviewed_identity_overrides(entries)
    return {"schema_version": 2, "source": "scripts/poetore-poe2-sources.lock.json", "entries": entries}


def apply_reviewed_identity_overrides() -> None:
    identity = json.loads((OUTPUT / "identity_index.json").read_text(encoding="utf-8"))
    _apply_reviewed_identity_overrides(identity["entries"])
    (OUTPUT / "identity_index.json").write_text(
        json.dumps(identity, ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )


def _replace_reviewed_identity_entries(
    entries: list[dict], reviewed_entries: list[dict], *, label: str,
) -> None:
    reviewed_by_key = {
        (row["namespace"], row["ref_name"], row.get("base_ref", "")): row
        for row in reviewed_entries
    }
    if len(reviewed_by_key) != len(reviewed_entries):
        raise ValueError(f"{label} reviewed identity keys must be unique")
    existing_icons = {
        (
            row.get("namespace", ""), row.get("ref_name", ""),
            row.get("base_ref", ""),
        ): icon
        for row in entries
        if row.get("namespace") == "UNIQUE"
        for icon in (_audited_poe2_icon_url(row.get("icon")),)
        if icon
    }
    merged = []
    for key, row in reviewed_by_key.items():
        if row.get("namespace") == "UNIQUE" and not _audited_poe2_icon_url(row.get("icon")):
            existing_icon = existing_icons.get(key)
            if existing_icon:
                row = {**row, "icon": existing_icon}
        merged.append(row)
    entries[:] = [
        row for row in entries
        if (
            row.get("namespace", ""), row.get("ref_name", ""),
            row.get("base_ref", ""),
        ) not in reviewed_by_key
    ] + merged


def _reviewed_identity_variant_key(row: dict) -> tuple:
    return (
        row.get("namespace", ""), row.get("ref_name", ""),
        row.get("base_ref", ""), tuple(row.get("tags") or ()),
        tuple(row.get("identity_stat_ids") or ()),
        json.dumps(row.get("armour") or {}, sort_keys=True, separators=(",", ":")),
        row.get("category", ""),
    )


def _replace_reviewed_identity_variants(
    entries: list[dict], reviewed_entries: list[dict], *, label: str,
) -> None:
    reviewed_keys = {_reviewed_identity_variant_key(row) for row in reviewed_entries}
    if len(reviewed_keys) != len(reviewed_entries):
        raise ValueError(f"{label} reviewed identity variants must be unique")
    existing_icons = {
        _reviewed_identity_variant_key(row): icon
        for row in entries
        if row.get("namespace") == "UNIQUE"
        for icon in (_audited_poe2_icon_url(row.get("icon")),)
        if icon
    }
    merged = []
    for row in reviewed_entries:
        if row.get("namespace") == "UNIQUE" and not _audited_poe2_icon_url(row.get("icon")):
            existing_icon = existing_icons.get(_reviewed_identity_variant_key(row))
            if existing_icon:
                row = {**row, "icon": existing_icon}
        merged.append(row)
    entries[:] = [
        row for row in entries
        if _reviewed_identity_variant_key(row) not in reviewed_keys
    ] + merged


def _apply_reviewed_identity_alias_updates(
    entries: list[dict], updates: list[dict], *, label: str,
) -> None:
    for update in updates:
        namespace = update["namespace"]
        ref_name = update["ref_name"]
        base_ref = update.get("base_ref")
        matches = [
            row for row in entries
            if row.get("namespace") == namespace
            and row.get("ref_name") == ref_name
            and (base_ref is None or row.get("base_ref", "") == base_ref)
        ]
        if not matches:
            raise ValueError(
                f"{label} identity alias target is missing: "
                f"{namespace}/{ref_name}/{base_ref or '*'}"
            )
        for row in matches:
            for language, current_name in update.get("names", {}).items():
                aliases = row.setdefault("aliases", {}).setdefault(language, [])
                previous_name = row.setdefault("names", {}).get(language)
                for alias in (
                    [previous_name] if previous_name else []
                ) + list(update.get("preserve_as_aliases", {}).get(language, [])):
                    if alias and alias != current_name and alias not in aliases:
                        aliases.append(alias)
                row["names"][language] = current_name


def _apply_lorrata_trade_name(entries: list[dict]) -> None:
    # Official Trade2 items (EN/JA), verified 2027-01-01 JST.
    old, current = "Splinter of Loratta", "Splinter of Lorrata"
    bases = {"Hardwood Spear", "Runeforged Hardwood Spear"}
    for row in entries:
        if (row.get("namespace") == "UNIQUE" and row.get("ref_name") == old
                and row.get("base_ref") in bases):
            row["ref_name"] = current
            aliases = row.setdefault("aliases", {}).setdefault("en", [])
            if old not in aliases:
                aliases.append(old)


def _apply_reviewed_identity_ref_replacements(
    entries: list[dict], replacements: list[dict], *, label: str,
) -> None:
    for replacement in replacements:
        namespace = replacement["namespace"]
        old_ref_name = replacement["old_ref_name"]
        new_ref_name = replacement["new_ref_name"]
        targets = [
            row for row in entries
            if row.get("namespace") == namespace
            and row.get("ref_name") == new_ref_name
        ]
        if not targets:
            raise ValueError(
                f"{label} identity replacement target is missing: "
                f"{namespace}/{new_ref_name}"
            )
        removed = [
            row for row in entries
            if row.get("namespace") == namespace
            and row.get("ref_name") == old_ref_name
        ]
        if not removed:
            raise ValueError(
                f"{label} identity replacement source is missing: "
                f"{namespace}/{old_ref_name}"
            )
        for target in targets:
            for language, aliases in replacement.get("preserve_as_aliases", {}).items():
                destination = target.setdefault("aliases", {}).setdefault(language, [])
                for alias in aliases:
                    if alias and alias != (target.get("names") or {}).get(language) and alias not in destination:
                        destination.append(alias)
        entries[:] = [row for row in entries if row not in removed]


def _apply_reviewed_identity_category_updates(
    entries: list[dict], updates: list[dict], *, label: str,
) -> None:
    for update in updates:
        matches = [
            row for row in entries
            if row.get("namespace") == update["namespace"]
            and row.get("ref_name") == update["ref_name"]
            and row.get("base_ref", "") == update.get("base_ref", "")
        ]
        if not matches:
            raise ValueError(
                f"{label} identity category target is missing: "
                f"{update['namespace']}/{update['ref_name']}"
            )
        for row in matches:
            current = row.get("category")
            if current not in {update["from"], update["to"]}:
                raise ValueError(
                    f"{label} identity category changed unexpectedly for "
                    f"{update['namespace']}/{update['ref_name']}: {current!r}"
                )
            row["category"] = update["to"]


def apply_reviewed_official_overrides() -> None:
    """Apply reviewed live-Trade2 identity and Stat subsets without a full refresh."""
    identity = json.loads((OUTPUT / "identity_index.json").read_text(encoding="utf-8"))
    _apply_reviewed_identity_overrides(identity["entries"])
    identity["source_revisions"] = [
        row for row in identity.get("source_revisions", [])
        if row.get("component") != OFFICIAL_TRAP_SOURCE["component"]
    ] + [OFFICIAL_TRAP_SOURCE]

    reviewed = _v0165_reviewed_overrides()
    reviewed_source = _v0165_source(reviewed)
    # Existing indexes intentionally keep multiple base fingerprints under the
    # same namespace/refName (for example identical localized armour names with
    # different defence values).  Do not flatten them through a dictionary.
    # Replace only keys explicitly present in this reviewed selection.
    _replace_reviewed_identity_entries(
        identity["entries"], reviewed["identity_entries"], label="v0.16.5",
    )
    identity["source_revisions"] = [
        row for row in identity.get("source_revisions", [])
        if row.get("component") != reviewed_source["component"]
    ] + [reviewed_source]

    dagger_reviewed = _dagger_reviewed_overrides()
    dagger_source = _dagger_source(dagger_reviewed)
    _replace_reviewed_identity_entries(
        identity["entries"], dagger_reviewed["identity_entries"], label="dagger",
    )
    identity["source_revisions"] = [
        row for row in identity.get("source_revisions", [])
        if row.get("component") != dagger_source["component"]
    ] + [dagger_source]

    gem_reviewed = _gem_reviewed_overrides()
    gem_source = _gem_source(gem_reviewed)
    _replace_reviewed_identity_entries(
        identity["entries"], gem_reviewed["identity_entries"], label="gem",
    )
    identity["source_revisions"] = [
        row for row in identity.get("source_revisions", [])
        if row.get("component") != gem_source["component"]
    ] + [gem_source]

    unique_reviewed = _unique_reviewed_overrides()
    unique_source = _unique_source(unique_reviewed)
    _replace_reviewed_identity_entries(
        identity["entries"], unique_reviewed["identity_entries"], label="unique",
    )
    _apply_reviewed_identity_alias_updates(
        identity["entries"], unique_reviewed["identity_alias_updates"],
        label="unique",
    )
    identity["source_revisions"] = [
        row for row in identity.get("source_revisions", [])
        if row.get("component") != unique_source["component"]
    ] + [unique_source]

    all_category_reviewed = _all_category_reviewed_overrides()
    all_category_source = _all_category_source(all_category_reviewed)
    _replace_reviewed_identity_entries(
        identity["entries"],
        all_category_reviewed["identity_entries"],
        label="all-category",
    )
    _apply_reviewed_identity_alias_updates(
        identity["entries"],
        all_category_reviewed["identity_alias_updates"],
        label="all-category",
    )
    identity["source_revisions"] = [
        row for row in identity.get("source_revisions", [])
        if row.get("component") != all_category_source["component"]
    ] + [all_category_source]

    stats = json.loads((OUTPUT / "stat_index.json").read_text(encoding="utf-8"))
    by_id = {row["id"]: row for row in stats["entries"]}
    for stat_id, override in REVIEWED_OFFICIAL_STAT_OVERRIDES.items():
        by_id[stat_id] = {"id": stat_id, **override}
    for row in reviewed["stat_entries"]:
        by_id[row["id"]] = row
    for row in dagger_reviewed["stat_entries"]:
        by_id[row["id"]] = row
    for row in unique_reviewed["stat_entries"]:
        by_id[row["id"]] = row
    affinity_reviewed = _affinity_reviewed_stats()
    affinity_source = _affinity_source(affinity_reviewed)
    for row in affinity_reviewed["stat_entries"]:
        by_id[row["id"]] = row
    v0165_stat_texts = _v0165_reviewed_stat_texts()
    v0165_stat_text_source = _v0165_stat_text_source(v0165_stat_texts)
    for row in v0165_stat_texts["stat_entries"]:
        by_id[row["id"]] = row
    desecration_reviewed = _desecration_reviewed_stats()
    desecration_source = _desecration_source(desecration_reviewed)
    for row in desecration_reviewed["stat_entries"]:
        by_id[row["id"]] = row
    stats["entries"] = list(by_id.values())
    stats["source_revisions"] = [
        row for row in stats.get("source_revisions", [])
        if row.get("component") != OFFICIAL_TRAP_SOURCE["component"]
    ] + [OFFICIAL_TRAP_SOURCE]
    stats["source_revisions"] = [
        row for row in stats.get("source_revisions", [])
        if row.get("component") != reviewed_source["component"]
    ] + [reviewed_source]
    stats["source_revisions"] = [
        row for row in stats.get("source_revisions", [])
        if row.get("component") != dagger_source["component"]
    ] + [dagger_source]
    stats["source_revisions"] = [
        row for row in stats.get("source_revisions", [])
        if row.get("component") != unique_source["component"]
    ] + [unique_source]
    stats["source_revisions"] = [
        row for row in stats.get("source_revisions", [])
        if row.get("component") != affinity_source["component"]
    ] + [affinity_source]
    stats["source_revisions"] = [
        row for row in stats.get("source_revisions", [])
        if row.get("component") != v0165_stat_text_source["component"]
    ] + [v0165_stat_text_source]
    stats["source_revisions"] = [
        row for row in stats.get("source_revisions", [])
        if row.get("component") != desecration_source["component"]
    ] + [desecration_source]

    v101_reviewed = _v101_reviewed_overrides()
    v101_source = _v101_source(v101_reviewed)
    _replace_reviewed_identity_variants(
        identity["entries"], v101_reviewed["identity_entries"],
        label="v1.0.101",
    )
    identity["source_revisions"] = [
        row for row in identity.get("source_revisions", [])
        if row.get("component") != v101_source["component"]
    ] + [v101_source]
    for row in v101_reviewed["stat_entries"]:
        by_id[row["id"]] = row
    stats["entries"] = list(by_id.values())
    stats["source_revisions"] = [
        row for row in stats.get("source_revisions", [])
        if row.get("component") != v101_source["component"]
    ] + [v101_source]

    augment = json.loads((OUTPUT / "augment_index.json").read_text(encoding="utf-8"))
    by_augment = {row["ref_name"]: row for row in augment["entries"]}
    for row in v101_reviewed["augment_entries"]:
        by_augment[row["ref_name"]] = row
    augment["entries"] = list(by_augment.values())
    augment["source_revisions"] = [
        row for row in augment.get("source_revisions", [])
        if row.get("component") != v101_source["component"]
    ] + [v101_source]

    v103_reviewed = _v103_reviewed_overrides()
    v103_source = _v103_source(v103_reviewed)
    _replace_reviewed_identity_variants(
        identity["entries"], v103_reviewed["identity_entries"],
        label="v1.0.103",
    )
    _apply_reviewed_identity_alias_updates(
        identity["entries"], v103_reviewed["identity_name_updates"],
        label="v1.0.103",
    )
    _apply_reviewed_identity_category_updates(
        identity["entries"], v103_reviewed["identity_category_updates"],
        label="v1.0.103",
    )
    _apply_reviewed_identity_ref_replacements(
        identity["entries"], v103_reviewed["identity_ref_replacements"],
        label="v1.0.103",
    )
    _apply_reviewed_identity_alias_updates(
        identity["entries"], STUDDED_BOOTS_NAME_UPDATES, label="official Studded Boots",
    )
    _apply_lorrata_trade_name(identity["entries"])
    identity["source_revisions"] = [
        row for row in identity.get("source_revisions", [])
        if row.get("component") != v103_source["component"]
    ] + [v103_source]
    for row in v103_reviewed["stat_entries"]:
        by_id[row["id"]] = row
    stats["entries"] = list(by_id.values())
    stats["source_revisions"] = [
        row for row in stats.get("source_revisions", [])
        if row.get("component") != v103_source["component"]
    ] + [v103_source]
    for row in v103_reviewed["augment_entries"]:
        by_augment[row["ref_name"]] = row
    augment["entries"] = list(by_augment.values())
    augment["source_revisions"] = [
        row for row in augment.get("source_revisions", [])
        if row.get("component") != v103_source["component"]
    ] + [v103_source]

    for name, payload in (
        ("identity_index.json", identity), ("stat_index.json", stats),
        ("augment_index.json", augment),
    ):
        (OUTPUT / name).write_text(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n",
            encoding="utf-8",
        )


def build_stat_index() -> dict:
    en = {entry["id"]: entry for group in _load("stats_en.json")["result"] for entry in group["entries"]}
    ja = {entry["id"]: entry for group in _load("stats_ja.json")["result"] for entry in group["entries"]}
    entries = []
    for stat_id, english in en.items():
        japanese = ja.get(stat_id)
        if japanese is None:
            continue
        entries.append({
            "id": stat_id,
            "type": str(english.get("type", "")),
            "text": {"en": str(english.get("text", "")), "ja": str(japanese.get("text", ""))},
        })
    by_id = {entry["id"]: entry for entry in entries}
    for stat_id, override in REVIEWED_OFFICIAL_STAT_OVERRIDES.items():
        by_id[stat_id] = {"id": stat_id, **override}
    entries = list(by_id.values())
    return {"schema_version": 1, "source": "scripts/poetore-poe2-sources.lock.json", "entries": entries}


def build_augment_index(
    ee2_root: Path, *, expected_revision: str | None = None,
) -> dict:
    """Build the compact bilingual Rune/Soul Core editor index from fixed EE2 data."""
    revision = resolve_ee2_revision(
        ee2_root, expected_revision=expected_revision,
    )
    localized = {}
    for language in ("en", "ja"):
        path = ee2_root / "renderer" / "public" / "data" / language / "items.ndjson"
        localized[language] = [
            json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line
        ]
    entries = []
    for en, ja in _paired_ee2_rows(localized, require_augment=True):
        effects = en.get("augment") or ()
        if not effects:
            continue
        ja_effects = ja.get("augment") or ()
        built_effects = []
        for index, effect in enumerate(effects):
            trade_ids = tuple(str(value) for value in effect.get("tradeId") or () if value)
            if not trade_ids:
                continue
            localized_effect = ja_effects[index] if index < len(ja_effects) else {}
            built_effects.append({
                "categories": list(effect.get("categories") or ()),
                "text": {
                    "en": str(effect.get("string", "")),
                    "ja": str(localized_effect.get("string") or effect.get("string", "")),
                },
                "values": list(effect.get("values") or ()),
                "trade_ids": list(trade_ids),
                "socket_bound": bool(effect.get("socketBound")),
            })
        if built_effects:
            repeated_values = [tuple(effect["values"]) for effect in built_effects]
            if len(built_effects) > 1 and len(set(repeated_values)) == 1:
                shared = repeated_values[0]
                widths = [max(1, effect["text"]["en"].count("#")) for effect in built_effects]
                if sum(widths) == len(shared):
                    offset = 0
                    for effect, width in zip(built_effects, widths):
                        effect["values"] = list(shared[offset:offset + width])
                        offset += width
            entry = {
                "ref_name": str(en.get("refName", "")),
                "names": {"en": str(en.get("name", "")), "ja": str(ja.get("name", ""))},
                "effects": built_effects,
            }
            if entry["ref_name"].startswith("Legacy of "):
                entry["max_count"] = 1
            if entry["ref_name"] == "Legacy of Serle's Grit":
                entry["effects"][0]["text"]["ja"] = "品質の最大値 #%"
            entries.append(entry)
    return {
        "schema_version": 1,
        "source": _ee2_source("augment", revision),
        "entries": entries,
    }


def apply_reviewed_ee2_updates(ee2_root: Path) -> None:
    """Merge reviewed EE2 v0.16.1/v0.16.2 selections into runtime indexes."""
    resolve_ee2_revision(ee2_root, expected_revision=EE2_SOUL_CORE_REVISION)

    identity = json.loads((OUTPUT / "identity_index.json").read_text(encoding="utf-8"))
    candidate_identity = build_identity_index(
        ee2_root, expected_revision=EE2_SOUL_CORE_REVISION,
        ref_names=(
            EE2_SOUL_CORE_IDENTITIES
            | {row[1] for row in EE2_REVIEWED_RUNEFORGED_IDENTITIES}
            | {row[1] for row in EE2_REVIEWED_V0161_IDENTITIES}
            | {"Legacy of Bramblejack"}
        ),
    )
    selected_identity = {
        row["ref_name"]: row for row in candidate_identity["entries"]
        if row["ref_name"] in EE2_SOUL_CORE_IDENTITIES
    }
    if selected_identity.keys() != EE2_SOUL_CORE_IDENTITIES:
        raise ValueError("reviewed Soul Core identity set is incomplete")
    identity["entries"] = [
        row for row in identity["entries"]
        if row["ref_name"] not in EE2_SOUL_CORE_IDENTITIES
    ] + [selected_identity[name] for name in sorted(selected_identity)]
    runeforged_rows = [
        row for row in candidate_identity["entries"]
        if (
            row.get("namespace"), row.get("ref_name"), row.get("base_ref", "")
        ) in EE2_REVIEWED_RUNEFORGED_IDENTITIES
    ]
    if {
        (row.get("namespace"), row.get("ref_name"), row.get("base_ref", ""))
        for row in runeforged_rows
    } != EE2_REVIEWED_RUNEFORGED_IDENTITIES:
        raise ValueError("reviewed Runeforged Warden Bow identity set is incomplete")
    identity["entries"] = [
        row for row in identity["entries"]
        if (
            row.get("namespace"), row.get("ref_name"), row.get("base_ref", "")
        ) not in EE2_REVIEWED_RUNEFORGED_IDENTITIES
    ] + runeforged_rows
    reviewed_identity_rows = [
        row for row in candidate_identity["entries"]
        if (
            row.get("namespace"), row.get("ref_name"), row.get("base_ref", "")
        ) in EE2_REVIEWED_V0161_IDENTITIES
    ]
    if {
        (row.get("namespace"), row.get("ref_name"), row.get("base_ref", ""))
        for row in reviewed_identity_rows
    } != EE2_REVIEWED_V0161_IDENTITIES:
        raise ValueError("reviewed v0.16.1 identity remainder is incomplete")
    identity["entries"] = [
        row for row in identity["entries"]
        if (
            row.get("namespace"), row.get("ref_name"), row.get("base_ref", "")
        ) not in EE2_REVIEWED_V0161_IDENTITIES
    ] + reviewed_identity_rows
    bramblejack = next(
        row for row in candidate_identity["entries"]
        if row.get("namespace") == "ITEM"
        and row.get("ref_name") == "Legacy of Bramblejack"
    )
    bramblejack["aliases"] = {"ja": ["ブランブルジャック"]}
    identity["entries"] = [
        row for row in identity["entries"]
        if not (
            row.get("namespace") == "ITEM"
            and row.get("ref_name") == "Legacy of Bramblejack"
        )
    ] + [bramblejack]
    selection_source = f"selected EE2 {EE2_SOUL_CORE_REVISION} reviewed updates"
    if isinstance(identity.get("source"), str):
        if EE2_SOUL_CORE_REVISION not in identity["source"]:
            identity["source"] += f" + {selection_source}"
        else:
            identity["source"] = identity["source"].replace(
                f"selected EE2 {EE2_SOUL_CORE_REVISION} Soul Cores", selection_source,
            )
    _append_source_revision(
        identity, component="reviewed identity selection",
        revision=EE2_SOUL_CORE_REVISION,
        reason="Buri-reviewed v0.16.1/v0.16.2 identity subset",
    )

    augment = json.loads((OUTPUT / "augment_index.json").read_text(encoding="utf-8"))
    candidate_augment = {
        row["ref_name"]: row for row in build_augment_index(
            ee2_root, expected_revision=EE2_SOUL_CORE_REVISION,
        )["entries"]
    }
    candidate_augment.update(EE2_SOUL_CORE_EXTRA_AUGMENTS)
    selected_augments = (
        (EE2_SOUL_CORE_IDENTITIES & candidate_augment.keys())
        | EE2_SOUL_CORE_CHANGED_AUGMENTS
        | EE2_REVIEWED_V0161_AUGMENTS
        | EE2_REVIEWED_V0161_LEGACY_AUGMENTS
    )
    if not selected_augments <= candidate_augment.keys():
        raise ValueError("reviewed Soul Core augment set is incomplete")
    by_augment = {row["ref_name"]: row for row in augment["entries"]}
    by_augment.update({name: candidate_augment[name] for name in selected_augments})
    for ref_name, row in by_augment.items():
        if ref_name.startswith("Legacy of "):
            row["max_count"] = 1
    augment["entries"] = list(by_augment.values())
    if isinstance(augment.get("source"), str):
        if EE2_SOUL_CORE_REVISION not in augment["source"]:
            augment["source"] += f" + {selection_source}"
        else:
            augment["source"] = augment["source"].replace(
                f"selected EE2 {EE2_SOUL_CORE_REVISION} Soul Cores", selection_source,
            )
    _append_source_revision(
        augment, component="reviewed augment selection",
        revision=EE2_SOUL_CORE_REVISION,
        reason="Buri-reviewed v0.16.1/v0.16.2 augment subset",
    )

    localized_stats = {}
    for language in ("en", "ja"):
        path = ee2_root / "renderer" / "public" / "data" / language / "stats.ndjson"
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
        localized_stats[language] = {}
        for row in rows:
            for stat_id in ((row.get("trade") or {}).get("ids") or {}).get("rune", ()):
                if stat_id in EE2_SOUL_CORE_STAT_IDS | EE2_REVIEWED_V0161_STAT_IDS:
                    localized_stats[language][stat_id] = row["matchers"][0]["string"]
    reviewed_stat_ids = EE2_SOUL_CORE_STAT_IDS | EE2_REVIEWED_V0161_STAT_IDS
    if any(set(rows) != reviewed_stat_ids for rows in localized_stats.values()):
        raise ValueError("reviewed EE2 Stat ID set is incomplete")
    stats = json.loads((OUTPUT / "stat_index.json").read_text(encoding="utf-8"))
    by_stat = {row["id"]: row for row in stats["entries"]}
    by_stat.pop("rune.stat_3170380905", None)
    for stat_id in sorted(reviewed_stat_ids):
        by_stat[stat_id] = {
            "id": stat_id, "type": "augment",
            "text": {lang: localized_stats[lang][stat_id] for lang in ("en", "ja")},
        }
    for stat_id, text in EE2_SOUL_CORE_OFFICIAL_STATS.items():
        by_stat[stat_id] = {"id": stat_id, "type": "augment", "text": text}
    stats["entries"] = list(by_stat.values())
    if isinstance(stats.get("source"), str) and EE2_SOUL_CORE_REVISION not in stats["source"]:
        stats["source"] += f" + {selection_source} Rune stats"
    _append_source_revision(
        stats, component="reviewed Rune Stat selection",
        revision=EE2_SOUL_CORE_REVISION,
        reason="Buri-reviewed v0.16.1/v0.16.2 Stat subset",
    )

    related = json.loads((OUTPUT / "related_item_groups.json").read_text(encoding="utf-8"))
    reviewed_related_names = {
        ("ITEM", "Legacy of Bramblejack"): "ブランブルジャックの遺産",
    }
    for group in related.get("groups", ()):
        for row in (*group.get("query", ()), *group.get("items", ())):
            key = (str(row.get("namespace", "")), str(row.get("name", "")))
            if key in reviewed_related_names:
                row["display_name"] = reviewed_related_names[key]
    _append_source_revision(
        related, component="reviewed related-item localization",
        revision=EE2_SOUL_CORE_REVISION,
        reason="Buri-reviewed v0.16.1 official Japanese name",
    )

    for name, payload in (
        ("identity_index.json", identity), ("augment_index.json", augment),
        ("stat_index.json", stats), ("related_item_groups.json", related),
    ):
        (OUTPUT / name).write_text(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n",
            encoding="utf-8",
        )


def _related_identity(value: str) -> dict:
    namespace, identity = value.split("::", 1)
    name, separator, variant = identity.partition(" // ")
    row = {"id": value, "namespace": namespace, "name": name}
    if separator:
        row["variant"] = variant
    return row


def _poe2_ninja_type(row: dict, identities: dict[tuple[str, str], list[dict]]) -> str | None:
    namespace, name = row["namespace"], row["name"]
    matches = identities.get((namespace, name), ())
    if namespace == "GEM":
        return "LineageSupportGems"
    if namespace == "UNIQUE":
        base = row.get("variant") or next(
            (match.get("unique", {}).get("base") for match in matches if match.get("unique")), ""
        )
        bases = identities.get(("ITEM", base), ())
        category = next(
            ((match.get("craftable") or {}).get("category") for match in bases
             if (match.get("craftable") or {}).get("category")), ""
        )
        if category in {"Ring", "Amulet", "Belt", "Talisman"}:
            return "UniqueAccessories"
        if category in {"Flask"}:
            return "UniqueFlasks"
        if category in {"Jewel"}:
            return "UniqueJewels"
        if category in {"Tablet"}:
            return "UniqueTablets"
        if category in {"SanctumRelic", "Relic"}:
            return "UniqueSanctumRelics"
        if category in {
            "Bow", "Crossbow", "Spear", "Flail", "Staff", "Quarterstaff", "Warstaff",
            "Wand", "Sceptre", "OneHandMace", "TwoHandMace", "One Hand Mace",
            "Two Hand Mace", "OneHandSword", "TwoHandSword", "One Hand Sword",
            "Two Hand Sword", "OneHandAxe", "TwoHandAxe", "One Hand Axe",
            "Two Hand Axe", "Dagger",
        }:
            return "UniqueWeapons"
        return "UniqueArmours" if category else None
    if namespace != "ITEM":
        return None
    category = next(
        ((match.get("craftable") or {}).get("category") for match in matches
         if (match.get("craftable") or {}).get("category")), ""
    )
    tags = {tag for match in matches for tag in match.get("tags", ())}
    if category == "SoulCore":
        return "SoulCores"
    if category == "Omen":
        return "Ritual"
    if category in {"VaultKey", "MapFragment", "PinnacleKey", "MiscMapItem"}:
        return "Fragments"
    if "catalyst" in tags or "breachstone_splinter" in tags:
        return "Breach"
    if "mushrune" in tags or "affliction_orb" in tags:
        return "Delirium"
    if any(tag.startswith("expedition_currency") for tag in tags):
        return "Expedition"
    if not tags and any(token in name for token in ("Collarbone", "Jawbone", "Rib", "Cranium", "Vertebrae")):
        return "Abyss"
    return "Currency" if category == "Currency" else None


def build_related_item_groups(
    ee2_root: Path, *, expected_revision: str | None = None,
) -> dict:
    revision = resolve_ee2_revision(
        ee2_root, expected_revision=expected_revision,
    )
    data_root = ee2_root / "renderer" / "public" / "data"
    localized = {}
    identity_rows: dict[tuple[str, str], list[dict]] = {}
    for language in ("en", "ja"):
        localized[language] = [
            json.loads(line) for line in (data_root / language / "items.ndjson").read_text(
                encoding="utf-8"
            ).splitlines() if line
        ]
    for row in localized["en"]:
        identity_rows.setdefault((row.get("namespace", ""), row.get("refName", "")), []).append(row)
    for override in _related_japanese_overrides():
        if override.get("category"):
            identity_rows.setdefault(
                (override["namespace"], override["ref_name"]), []
            ).append({"craftable": {"category": override["category"]}})
    aliases = _related_identity_aliases()
    for old_value, new_value in aliases.items():
        old = _related_identity(old_value)
        new = _related_identity(new_value)
        old_key = (old["namespace"], old["name"])
        new_key = (new["namespace"], new["name"])
        if old_key in identity_rows and new_key not in identity_rows:
            identity_rows[new_key] = identity_rows[old_key]
    japanese = {
        (row.get("namespace", ""), row.get("refName", "")): row.get("name", "")
        for row in localized["ja"]
    }
    japanese.update({
        (row["namespace"], row["ref_name"]): row["japanese"]
        for row in _related_japanese_overrides()
    })

    def enrich(value: str) -> dict:
        value = aliases.get(value, value)
        row = _related_identity(value)
        display = japanese.get((row["namespace"], row["name"]))
        if display:
            row["display_name"] = display
        ninja_type = _poe2_ninja_type(row, identity_rows)
        if ninja_type:
            row["ninja_type"] = ninja_type
        return row

    raw_groups = json.loads((data_root / "item-drop.json").read_text(encoding="utf-8"))
    groups = [{
        "query": [enrich(value) for value in group.get("query", ())],
        "items": [enrich(value) for value in group.get("items", ())],
    } for group in raw_groups]
    return {
        "schema_version": 1,
        "source": _ee2_source("related items", revision),
        "source_revisions": [
            _ee2_source(
                "reviewed related identity selection", EE2_SOUL_CORE_REVISION,
                reason="Buri-reviewed related-identity overrides",
            ),
        ],
        "groups": groups,
    }


def apply_reviewed_ee2_unique_icons(
    ee2_root: Path,
    *,
    expected_revision: str = EE2_UNIQUE_ICON_REVISION,
    identity_path: Path | None = None,
) -> dict:
    """Attach audited PoE2 CDN icon URLs from EE2 items data to UNIQUE identities."""
    revision = resolve_ee2_revision(ee2_root, expected_revision=expected_revision)
    items_path = ee2_root / "renderer" / "public" / "data" / "en" / "items.ndjson"
    ee2_rows = [
        json.loads(line)
        for line in items_path.read_text(encoding="utf-8").splitlines()
        if line
    ]
    exact_icons: dict[tuple[str, str], str] = {}
    icons_by_ref: dict[str, set[str]] = {}
    for row in ee2_rows:
        if row.get("namespace") != "UNIQUE":
            continue
        ref_name = str(row.get("refName", "")).strip()
        if not ref_name or ref_name.upper() == "INCOMPLETE":
            continue
        icon = _audited_poe2_icon_url(row.get("icon"))
        if not icon:
            continue
        base_ref = str((row.get("unique") or {}).get("base", "")).strip()
        if base_ref:
            exact_icons[(ref_name, base_ref)] = icon
        icons_by_ref.setdefault(ref_name, set()).add(icon)
    fallback_icons = {
        ref_name: next(iter(urls))
        for ref_name, urls in icons_by_ref.items()
        if len(urls) == 1
    }

    target_path = identity_path or (OUTPUT / "identity_index.json")
    identity = json.loads(target_path.read_text(encoding="utf-8"))
    for entry in identity.get("entries", ()):
        if entry.get("namespace") != "UNIQUE":
            continue
        ref_name = str(entry.get("ref_name", "")).strip()
        base_ref = str(entry.get("base_ref", "")).strip()
        if not ref_name or ref_name.upper() == "INCOMPLETE":
            entry.pop("icon", None)
            continue
        icon = exact_icons.get((ref_name, base_ref)) or fallback_icons.get(ref_name)
        if icon:
            entry["icon"] = icon
        else:
            entry.pop("icon", None)

    _append_source_revision(
        identity,
        component="reviewed Unique CDN icons",
        revision=revision,
        reason="EE2 v1.0.104 audited PoE2 Unique CDN icon URLs",
    )
    target_path.write_text(
        json.dumps(identity, ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    return identity


def build_unique_candidates_index(
    items_en_path: Path,
    items_ja_path: Path,
    *,
    identity_path: Path | None = None,
    verified_at: str = "2026-12-18",
) -> dict:
    """Build compact runtime Unique candidates from current official Trade2 items."""
    en_bytes = items_en_path.read_bytes()
    ja_bytes = items_ja_path.read_bytes()
    en_payload = json.loads(en_bytes.decode("utf-8"))
    ja_payload = json.loads(ja_bytes.decode("utf-8"))

    identity_file = identity_path or (OUTPUT / "identity_index.json")
    identity_payload = (
        json.loads(identity_file.read_text(encoding="utf-8"))
        if identity_file.is_file()
        else {"entries": [], "source_revisions": []}
    )
    identity_exact: dict[tuple[str, str], dict] = {}
    identity_icons_by_name: dict[str, set[str]] = {}
    identity_ja_by_name: dict[str, set[str]] = {}
    for row in identity_payload.get("entries", ()):
        if row.get("namespace") != "UNIQUE":
            continue
        base_ref = str(row.get("base_ref") or "").strip()
        names = row.get("names") or {}
        ja_name = str(names.get("ja") or "").strip()
        icon = _audited_poe2_icon_url(row.get("icon"))
        candidate_names = {
            str(row.get("ref_name") or "").strip(),
            str(names.get("en") or "").strip(),
        }
        for name in candidate_names:
            if not name or "incomplete" in name.casefold():
                continue
            if base_ref:
                existing = identity_exact.get((name, base_ref))
                if existing is None or (icon and not _audited_poe2_icon_url(existing.get("icon"))):
                    identity_exact[(name, base_ref)] = row
            if icon:
                identity_icons_by_name.setdefault(name, set()).add(icon)
            if ja_name:
                identity_ja_by_name.setdefault(name, set()).add(ja_name)
    fallback_icons = {
        name: next(iter(urls))
        for name, urls in identity_icons_by_name.items()
        if len(urls) == 1
    }
    fallback_ja = {
        name: next(iter(labels))
        for name, labels in identity_ja_by_name.items()
        if len(labels) == 1
    }

    en_groups = {
        str(group["id"]): [
            row for row in group.get("entries", ())
            if (row.get("flags") or {}).get("unique")
        ]
        for group in en_payload.get("result", ())
    }
    ja_groups = {
        str(group["id"]): [
            row for row in group.get("entries", ())
            if (row.get("flags") or {}).get("unique")
        ]
        for group in ja_payload.get("result", ())
    }

    by_base: dict[str, dict[str, dict]] = {}
    for group_id, en_rows in en_groups.items():
        ja_rows = ja_groups.get(group_id, [])
        if (
            len(en_rows) == len(ja_rows)
            and all(
                str(e.get("disc") or "") == str(j.get("disc") or "")
                for e, j in zip(en_rows, ja_rows)
            )
        ):
            paired = zip(en_rows, ja_rows)
        else:
            paired = _aligned(en_rows, ja_rows)
        for en_row, ja_row in paired:
            name = str(en_row.get("name") or "").strip()
            base_ref = str(en_row.get("type") or "").strip()
            if not name or not base_ref or "incomplete" in name.casefold():
                continue
            identity_row = identity_exact.get((name, base_ref))
            ja_label = (
                str(ja_row.get("name") or "").strip()
                or str(((identity_row or {}).get("names") or {}).get("ja") or "").strip()
                or fallback_ja.get(name)
                or name
            )
            icon = (
                _audited_poe2_icon_url((identity_row or {}).get("icon"))
                or fallback_icons.get(name)
            )
            bucket = by_base.setdefault(base_ref, {})
            existing = bucket.get(name)
            if existing is None:
                entry = {"name": name, "ja": ja_label}
                if icon:
                    entry["icon"] = icon
                bucket[name] = entry
            else:
                if ja_label and existing["ja"] == name:
                    existing["ja"] = ja_label
                if icon and "icon" not in existing:
                    existing["icon"] = icon

    entries = [
        {
            "base_ref": base_ref,
            "candidates": [by_base[base_ref][name] for name in sorted(by_base[base_ref])],
        }
        for base_ref in sorted(by_base)
    ]
    icon_source = next(
        (
            {
                "repository": row["repository"],
                "revision": row["revision"],
                "component": row["component"],
            }
            for row in identity_payload.get("source_revisions", ())
            if row.get("component") == "reviewed Unique CDN icons"
        ),
        None,
    )
    source = {
        "component": "PoE2 current official Trade2 Unique candidates",
        "verified_at": verified_at,
        "endpoints": {
            "items_en": {
                "url": OFFICIAL_TRADE2_ITEMS_EN_URL,
                "sha256": hashlib.sha256(en_bytes).hexdigest(),
            },
            "items_ja": {
                "url": OFFICIAL_TRADE2_ITEMS_JA_URL,
                "sha256": hashlib.sha256(ja_bytes).hexdigest(),
            },
        },
    }
    if icon_source is not None:
        source["icon_source"] = icon_source
    return {
        "schema_version": 1,
        "source": source,
        "entries": entries,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ee2-root", type=Path)
    parser.add_argument("--expected-ee2-revision")
    parser.add_argument("--identity-review-report", type=Path, default=IDENTITY_REVIEW_REPORT)
    parser.add_argument("--augment-only", action="store_true")
    parser.add_argument("--related-only", action="store_true")
    parser.add_argument("--unique-candidates-only", action="store_true")
    parser.add_argument("--items-en", type=Path)
    parser.add_argument("--items-ja", type=Path)
    parser.add_argument("--verified-at", default="2026-12-18")
    parser.add_argument("--reviewed-ee2-updates", action="store_true")
    parser.add_argument("--reviewed-ee2-unique-icons", action="store_true")
    parser.add_argument("--v0162-soul-cores", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--reviewed-identity-overrides", action="store_true")
    parser.add_argument("--reviewed-official-overrides", action="store_true")
    args = parser.parse_args()
    OUTPUT.mkdir(parents=True, exist_ok=True)
    if (
        args.ee2_root is not None
        and not (
            args.reviewed_ee2_updates
            or args.reviewed_ee2_unique_icons
            or args.v0162_soul_cores
        )
        and not args.expected_ee2_revision
    ):
        parser.error("--ee2-root requires --expected-ee2-revision")
    try:
        if args.reviewed_ee2_updates or args.v0162_soul_cores:
            if args.ee2_root is None:
                parser.error("--reviewed-ee2-updates requires --ee2-root")
            apply_reviewed_ee2_updates(args.ee2_root)
            return
        if args.reviewed_ee2_unique_icons:
            if args.ee2_root is None:
                parser.error("--reviewed-ee2-unique-icons requires --ee2-root")
            apply_reviewed_ee2_unique_icons(
                args.ee2_root,
                expected_revision=args.expected_ee2_revision or EE2_UNIQUE_ICON_REVISION,
            )
            return
        if args.reviewed_identity_overrides:
            apply_reviewed_identity_overrides()
            return
        if args.reviewed_official_overrides:
            apply_reviewed_official_overrides()
            return
        if args.unique_candidates_only:
            if args.items_en is None or args.items_ja is None:
                parser.error("--unique-candidates-only requires --items-en and --items-ja")
            payloads = ((
                "unique_candidates.json",
                build_unique_candidates_index(
                    args.items_en, args.items_ja, verified_at=args.verified_at,
                ),
            ),)
        elif args.augment_only or args.related_only:
            if args.ee2_root is None:
                parser.error("--augment-only/--related-only requires --ee2-root")
            if args.augment_only:
                payloads = (("augment_index.json", build_augment_index(
                    args.ee2_root, expected_revision=args.expected_ee2_revision,
                )),)
            else:
                payloads = (("related_item_groups.json", build_related_item_groups(
                    args.ee2_root, expected_revision=args.expected_ee2_revision,
                )),)
        else:
            payloads = (
                ("identity_index.json", build_identity_index(
                    args.ee2_root, expected_revision=args.expected_ee2_revision,
                )),
                ("stat_index.json", build_stat_index()),
            )
    except IdentityReviewRequired as exc:
        _write_identity_review_report(
            args.identity_review_report,
            revision=args.expected_ee2_revision,
            anomalies=exc.anomalies,
        )
        parser.exit(2, f"{exc}; report={args.identity_review_report}\n")
    for name, payload in payloads:
        (OUTPUT / name).write_text(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n",
            encoding="utf-8",
        )


if __name__ == "__main__":
    main()
