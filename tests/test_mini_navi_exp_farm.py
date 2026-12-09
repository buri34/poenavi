import json
from pathlib import Path

import pytest

from src.utils.guide_data import get_mini_navi_content, get_zone_guide

ROOT = Path(__file__).resolve().parents[1]
POE1_EXP_FARM_ZONES = {
    "act2_area1",
    "act2_area16",
    "act3_area8",
    "act4_area10",
    "act5_area5",
    "act6_area12",
    "act8_area3",
    "act8_area13",
    "act8_area17",
}
POE2_EXP_FARM_ZONES = {
    "poe2_act2_area13",
    "poe2_act2_area15",
    "poe2_act2_area17",
    "poe2_act3_area05",
    "poe2_act3_area15",
    "poe2_act4_area01",
    "poe2_act4_area14",
}


def load_guide(filename):
    return json.loads((ROOT / filename).read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    ("filename", "zone_ids"),
    (
        ("guide_data.json", POE1_EXP_FARM_ZONES),
        ("guide_data_poe2.json", POE2_EXP_FARM_ZONES),
    ),
)
def test_only_selected_zones_have_exp_farm_metadata(filename, zone_ids):
    guide_data = load_guide(filename)
    actual = {
        zone_id
        for zone_id, entry in guide_data.items()
        if isinstance(entry, dict)
        and isinstance(entry.get("mini_navi"), dict)
        and entry["mini_navi"].get("exp_farm") is True
    }

    assert actual == zone_ids


@pytest.mark.parametrize("zone_id", sorted(POE1_EXP_FARM_ZONES))
def test_poe1_exp_farm_metadata_reaches_rendered_mini_navi(zone_id):
    guide_data = load_guide("guide_data.json")
    guide = get_zone_guide(guide_data, zone_id)

    assert get_mini_navi_content(guide)["exp_farm"] is True


@pytest.mark.parametrize("zone_id", sorted(POE2_EXP_FARM_ZONES))
def test_poe2_exp_farm_metadata_reaches_rendered_mini_navi(zone_id):
    guide_data = load_guide("guide_data_poe2.json")
    guide = get_zone_guide(guide_data, zone_id)

    assert get_mini_navi_content(guide)["exp_farm"] is True


def test_area_metadata_survives_visit_and_route_selection():
    guide_data = load_guide("guide_data.json")

    second_visit = get_zone_guide(guide_data, "act5_area5", visit=2)
    routed = get_zone_guide(
        guide_data,
        "act8_area17",
        config={"poe1_route_act8": "underbelly"},
    )

    assert get_mini_navi_content(second_visit)["exp_farm"] is True
    assert get_mini_navi_content(routed)["exp_farm"] is True


def test_non_selected_zone_does_not_show_exp_farm_badge():
    guide_data = load_guide("guide_data_poe2.json")
    guide = get_zone_guide(guide_data, "poe2_act2_area14")

    assert "exp_farm" not in get_mini_navi_content(guide)
