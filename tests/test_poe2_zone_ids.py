import json
import unittest
from collections import Counter
from pathlib import Path

from src.utils.poe_version_data import POE1, POE2, POE2_TOWN_ZONES, get_town_zones
from src.utils.zone_data_poe2 import DEFAULT_ZONE_DATA_POE2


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
        for town_name in ("隠れ場所", "The Hideaway"):
            self.assertIn(town_name, POE2_TOWN_ZONES)
            self.assertIn(town_name, get_town_zones(POE2))
            self.assertNotIn(town_name, get_town_zones(POE1))

        zone_master_path = Path(__file__).resolve().parents[1] / "data" / "zone_data.json"
        zone_master = json.loads(zone_master_path.read_text(encoding="utf-8"))
        for town_name in ("隠れ場所", "The Hideaway"):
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


if __name__ == "__main__":
    unittest.main()
