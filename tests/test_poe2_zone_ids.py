import json
import unittest
from collections import Counter
from pathlib import Path

from src.utils.poe_version_data import (
    POE1,
    POE2,
    POE2_TOWN_ZONES,
    get_act_list,
    get_lap_labels,
    get_town_zones,
)
from src.utils.zone_data_poe2 import DEFAULT_ZONE_DATA_POE2


EXPECTED_ACT5_ZONES = [
    ("poe2_act5_area01", "オリアスの港", 54, "Oriath Harbour"),
    ("poe2_act5_area02", "隠れ場所", 0, "The Hideaway"),
    ("poe2_act5_area03", "セオポリスのスラム", 54, "Slums of Theopolis"),
    ("poe2_act5_area04", "貯水槽", 55, "The Cisterns"),
    ("poe2_act5_area05", "パトロンプラザ", 55, "Plaza of Patrons"),
    ("poe2_act5_area06", "大闘技場", 56, "The Grand Arena"),
    ("poe2_act5_area07", "永遠なる万神殿", 56, "Eternal Pantheon"),
    ("poe2_act5_area08", "聖なる墓地", 56, "The Hallowed Tombs"),
    ("poe2_act5_area09", "感染した納骨堂", 58, "Blighted Crypt"),
    ("poe2_act5_area10", "セシリアの庭園", 57, "Gardens of Cecilia"),
    ("poe2_act5_area11", "堕ちたる屋敷", 57, "Fallen Estates"),
    ("poe2_act5_area12", "快楽の巣窟", 59, "Den of Pleasure"),
    ("poe2_act5_area13", "ハイテンプラーの屋敷", 58, "Estate of the High Templar"),
    ("poe2_act5_area14", "地下聖堂", 58, "The Undercroft"),
    ("poe2_act5_area15", "九人の揺りかご", 59, "Cradle of the Nine"),
    ("poe2_act5_area16", "行列の広間", 59, "The Procession Hall"),
    ("poe2_act5_area17", "貴族のテラス", 60, "Noble Terraces"),
    ("poe2_act5_area18", "救世主の広場", 60, "Square of the Saviour"),
]

EXPECTED_ACT6_ZONES = [
    ("poe2_act6_area01", "残骸", 0, "All That Remains"),
    ("poe2_act6_area02", "穢れた大地", 61, "Corrupted Expanse"),
    ("poe2_act6_area03", "アサラの夢", 63, "Asala's Dream"),
    ("poe2_act6_area04", "ドリヤニの夢", 63, "Doryani's Dream"),
    ("poe2_act6_area05", "タヴァカイの夢", 63, "Tavakai's Dream"),
    ("poe2_act6_area06", "オリアナの夢", 63, "Oriana's Dream"),
    ("poe2_act6_area07", "魔獣の領域", 64, "Domain of the Beast"),
    ("poe2_act6_area08", "悪夢の中枢", 64, "Nexus of Nightmare"),
    ("poe2_act6_area09", "ジッグラトの避難所", 0, "The Ziggurat Refuge"),
]


def flatten_zone_data(zone_data):
    for act_name, zones in zone_data.items():
        for zone in zones:
            yield act_name, zone


class Poe2ZoneIdTest(unittest.TestCase):
    def test_default_poe2_zone_ids_are_unique(self):
        ids = [zone["id"] for _, zone in flatten_zone_data(DEFAULT_ZONE_DATA_POE2)]
        duplicates = sorted(zone_id for zone_id, count in Counter(ids).items() if count > 1)
        self.assertEqual(duplicates, [])

    def test_runtime_poe2_zone_ids_are_unique(self):
        zone_master_path = Path(__file__).resolve().parents[1] / "data" / "zone_data.json"
        zone_master = json.loads(zone_master_path.read_text(encoding="utf-8"))
        poe2_zones = zone_master["zone_data_by_version"]["poe2"]
        ids = [zone["id"] for _, zone in flatten_zone_data(poe2_zones)]
        duplicates = sorted(zone_id for zone_id, count in Counter(ids).items() if count > 1)
        self.assertEqual(duplicates, [])

    def test_trial_of_the_sekhemas_has_separate_id_from_dreadnought_vanguard(self):
        act2 = DEFAULT_ZONE_DATA_POE2["Act 2"]
        by_name = {zone["zone_en"]: zone["id"] for zone in act2}

        self.assertEqual(by_name["Dreadnought Vanguard"], "poe2_act2_area19")
        self.assertEqual(by_name["Trial of the Sekhemas"], "poe2_act2_area20")

    def test_azak_bog_is_level_40_in_default_and_runtime_data(self):
        default_by_name = {
            zone["zone_en"]: zone for zone in DEFAULT_ZONE_DATA_POE2["Act 3"]
        }

        zone_master_path = Path(__file__).resolve().parents[1] / "data" / "zone_data.json"
        zone_master = json.loads(zone_master_path.read_text(encoding="utf-8"))
        runtime_by_name = {
            zone["zone_en"]: zone
            for zone in zone_master["zone_data_by_version"]["poe2"]["Act 3"]
        }

        self.assertEqual(default_by_name["The Azak Bog"]["level"], 40)
        self.assertEqual(runtime_by_name["The Azak Bog"]["level"], 40)

    def test_plunders_point_is_registered_as_poe2_act4_zone(self):
        default_by_name = {
            zone["zone_en"]: zone for zone in DEFAULT_ZONE_DATA_POE2["Act 4"]
        }

        zone_master_path = Path(__file__).resolve().parents[1] / "data" / "zone_data.json"
        zone_master = json.loads(zone_master_path.read_text(encoding="utf-8"))
        runtime_by_name = {
            zone["zone_en"]: zone
            for zone in zone_master["zone_data_by_version"]["poe2"]["Act 4"]
        }

        expected = {
            "id": "poe2_act4_area17",
            "zone": "略奪の岬",
            "level": 0,
            "zone_en": "Plunder's Point",
        }
        self.assertEqual(default_by_name["Plunder's Point"], expected)
        self.assertEqual(runtime_by_name["Plunder's Point"], expected)

    def test_kakurega_is_in_poe2_town_zones_without_draft_runtime_zone_ids(self):
        expected_towns = (
            "隠れ場所",
            "The Hideaway",
            "残骸",
            "All That Remains",
            "ジッグラトの避難所",
            "The Ziggurat Refuge",
        )
        for town_name in expected_towns:
            self.assertIn(town_name, POE2_TOWN_ZONES)
            self.assertIn(town_name, get_town_zones(POE2))
            self.assertNotIn(town_name, get_town_zones(POE1))

        zone_master_path = Path(__file__).resolve().parents[1] / "data" / "zone_data.json"
        zone_master = json.loads(zone_master_path.read_text(encoding="utf-8"))
        for town_name in expected_towns:
            self.assertIn(town_name, zone_master["town_zones_by_version"][POE2])
            self.assertNotIn(town_name, zone_master["town_zones_by_version"][POE1])

        default_ids = [
            zone["id"] for _, zone in flatten_zone_data(DEFAULT_ZONE_DATA_POE2)
        ]
        runtime_ids = [
            zone["id"]
            for _, zone in flatten_zone_data(zone_master["zone_data_by_version"][POE2])
        ]
        self.assertFalse(any(zid.startswith("poe2_draft_") for zid in default_ids))
        self.assertFalse(any(zid.startswith("poe2_draft_") for zid in runtime_ids))

    def test_act5_and_act6_formal_zones_match_between_defaults_and_runtime_json(self):
        zone_master_path = Path(__file__).resolve().parents[1] / "data" / "zone_data.json"
        zone_master = json.loads(zone_master_path.read_text(encoding="utf-8"))
        runtime_poe2 = zone_master["zone_data_by_version"][POE2]

        expected_by_act = {
            "Act 5": [
                {"id": zid, "zone": ja, "level": level, "zone_en": en}
                for zid, ja, level, en in EXPECTED_ACT5_ZONES
            ],
            "Act 6": [
                {"id": zid, "zone": ja, "level": level, "zone_en": en}
                for zid, ja, level, en in EXPECTED_ACT6_ZONES
            ],
        }
        for act_name, expected_zones in expected_by_act.items():
            self.assertEqual(DEFAULT_ZONE_DATA_POE2[act_name], expected_zones)
            self.assertEqual(runtime_poe2[act_name], expected_zones)

    def test_poe2_zone_names_are_unique_in_defaults_and_runtime_json(self):
        zone_master_path = Path(__file__).resolve().parents[1] / "data" / "zone_data.json"
        zone_master = json.loads(zone_master_path.read_text(encoding="utf-8"))
        runtime_poe2 = zone_master["zone_data_by_version"][POE2]

        for label, source in (("default", DEFAULT_ZONE_DATA_POE2), ("runtime", runtime_poe2)):
            ja_names = [zone["zone"] for _, zone in flatten_zone_data(source)]
            en_names = [
                zone["zone_en"]
                for _, zone in flatten_zone_data(source)
                if zone.get("zone_en")
            ]
            dup_ja = sorted(n for n, c in Counter(ja_names).items() if c > 1)
            dup_en = sorted(n for n, c in Counter(en_names).items() if c > 1)
            self.assertEqual(dup_ja, [], f"Duplicate Japanese names in {label}")
            self.assertEqual(dup_en, [], f"Duplicate English names in {label}")

    def test_poe2_act_and_lap_lists_include_act5_and_act6(self):
        self.assertEqual(
            get_act_list(POE2),
            [
                "Act 1", "Act 2", "Act 3", "Act 4", "Act 5", "Act 6",
                "幕間 1", "幕間 2", "幕間 3", "クリア",
            ],
        )
        self.assertEqual(
            get_lap_labels(POE2),
            [
                "Act 1", "Act 2", "Act 3", "Act 4", "Act 5", "Act 6",
                "幕間 1", "幕間 2", "幕間 3", "クリア",
            ],
        )


if __name__ == "__main__":
    unittest.main()
