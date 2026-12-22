import copy
import json
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit

from src.ui.settings_dialog import (
    GuideEditorDialog,
    GuideSummaryEditorDialog,
    SettingsDialog,
)
from src.utils.guide_data import (
    POE2_ACT4_RETURN_GUIDE_SLOTS,
    derive_guide_active_flags,
    get_poe2_act4_return_guide_flag,
    get_zone_guide,
)
from src.utils.poe_version_data import POE2


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(scope="module")
def guide_data():
    return json.loads(Path("guide_data_poe2.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    ("parent_zone_id", "child_zone_id"),
    [
        ("poe2_act4_area01", "poe2_act4_area02"),
        ("poe2_act4_area03", "poe2_act4_area04"),
        ("poe2_act4_area05", "poe2_act4_area06"),
        ("poe2_act4_area07", "poe2_act4_area08"),
    ],
)
def test_return_guide_condition_requires_parent_revisit_and_child_visit(
    parent_zone_id, child_zone_id,
):
    expected = POE2_ACT4_RETURN_GUIDE_SLOTS[parent_zone_id]["flag_key"]

    assert get_poe2_act4_return_guide_flag(
        parent_zone_id, {parent_zone_id: 1, child_zone_id: 1},
    ) is None
    assert get_poe2_act4_return_guide_flag(
        parent_zone_id, {parent_zone_id: 2, child_zone_id: 0},
    ) is None
    assert get_poe2_act4_return_guide_flag(
        parent_zone_id, {parent_zone_id: 2, child_zone_id: 1},
    ) == expected
    assert get_poe2_act4_return_guide_flag(
        parent_zone_id, {parent_zone_id: 4, child_zone_id: 3},
    ) == expected


def test_eye_of_hinekora_return_guide_condition_matches_first_parent_visit():
    expected = POE2_ACT4_RETURN_GUIDE_SLOTS["poe2_act4_area10"]["flag_key"]

    assert get_poe2_act4_return_guide_flag(
        "poe2_act4_area10",
        {"poe2_act4_area10": 1, "poe2_act4_area12": 1},
    ) == expected
    assert get_poe2_act4_return_guide_flag(
        "poe2_act4_area10",
        {"poe2_act4_area10": 2, "poe2_act4_area12": 1},
    ) == expected
    assert get_poe2_act4_return_guide_flag(
        "poe2_act4_area10",
        {"poe2_act4_area10": 1, "poe2_act4_area12": 0},
    ) is None
    assert get_poe2_act4_return_guide_flag(
        "poe2_act4_area10",
        {"poe2_act4_area10": 1, "poe2_act4_area11": 1},
    ) is None
    assert get_poe2_act4_return_guide_flag(
        "poe2_act4_area10",
        {"poe2_act4_area10": 2, "poe2_act4_area11": 1},
    ) is None


def test_eye_of_hinekora_return_slot_metadata_and_json_blank_fallback(
    guide_data,
):
    slot = POE2_ACT4_RETURN_GUIDE_SLOTS["poe2_act4_area10"]
    assert slot == {
        "child_zone_id": "poe2_act4_area12",
        "flag_key": "poe2_act4_return_from_trial_of_the_ancestors",
        "label": "祖先の試練から船へ戻った時のガイド",
        "parent_min_visits": 1,
    }
    assert get_poe2_act4_return_guide_flag(
        "poe2_act4_area10",
        {"poe2_act4_area10": 1, "poe2_act4_area11": 1},
    ) is None

    entry = guide_data["poe2_act4_area10"]
    assert entry["flags"][slot["flag_key"]] == {}
    selected = get_zone_guide(
        guide_data,
        "poe2_act4_area10",
        active_flags={slot["flag_key"]},
    )
    for key in ("objective", "layout", "tips", "summary"):
        assert selected.get(key) == entry["default"].get(key)
    assert selected["mini_navi"] == entry["default"]["mini_navi"]


def test_empty_return_slots_fall_back_to_normal_guide(guide_data):
    empty_data = copy.deepcopy(guide_data)
    for zone_id, slot in POE2_ACT4_RETURN_GUIDE_SLOTS.items():
        empty_data[zone_id]["flags"][slot["flag_key"]] = {}
        entry = empty_data[zone_id]
        selected = get_zone_guide(
            empty_data, zone_id, active_flags={slot["flag_key"]},
        )
        for key in ("objective", "layout", "tips", "summary"):
            assert selected.get(key) == entry["default"].get(key)
        assert selected["mini_navi"]["text"] == (
            entry["default"]["mini_navi"]["text"]
        )


@pytest.mark.parametrize("zone_id", ["poe2_act4_area01", "poe2_act4_area10"])
def test_authored_return_slot_overrides_normal_guide(guide_data, zone_id):
    authored = copy.deepcopy(guide_data)
    flag_key = POE2_ACT4_RETURN_GUIDE_SLOTS[zone_id]["flag_key"]
    authored[zone_id]["flags"][flag_key] = {
        "objective": "次の島へ向かう",
    }

    selected = get_zone_guide(
        authored, zone_id, active_flags={flag_key},
    )

    assert selected["objective"] == "次の島へ向かう"
    assert selected["layout"] == authored[zone_id]["default"]["layout"]


@pytest.mark.parametrize(
    ("parent_zone_id", "child_zone_id", "parent_visits"),
    [
        ("poe2_act4_area01", "poe2_act4_area02", 2),
        ("poe2_act4_area10", "poe2_act4_area12", 1),
    ],
)
def test_derived_return_flag_is_not_written_into_progress_flags(
    parent_zone_id, child_zone_id, parent_visits,
):
    progress_flags = {"existing_progress_flag"}
    counts = {parent_zone_id: parent_visits, child_zone_id: 1}
    return_flag = POE2_ACT4_RETURN_GUIDE_SLOTS[parent_zone_id]["flag_key"]

    active = derive_guide_active_flags(
        progress_flags, parent_zone_id, counts,
    )

    assert active == {"existing_progress_flag", return_flag}
    assert progress_flags == {"existing_progress_flag"}


@pytest.mark.parametrize(
    ("zone_id", "zone_name"),
    [
        ("poe2_act4_area01", "キンの島"),
        ("poe2_act4_area10", "ヒネコラの目"),
    ],
)
def test_editors_show_friendly_return_guide_label(
    qapp, guide_data, zone_id, zone_name,
):
    entry = copy.deepcopy(guide_data[zone_id])
    slot = POE2_ACT4_RETURN_GUIDE_SLOTS[zone_id]

    detail = GuideEditorDialog(
        None,
        zone_name,
        entry["default"],
        entry["flags"][slot["flag_key"]],
        zone_id=zone_id,
        flag_guides=entry["flags"],
    )
    summary = GuideSummaryEditorDialog(
        None, zone_name, entry, zone_id=zone_id,
    )

    assert detail.primary_flag_key == slot["flag_key"]
    assert detail._v2_label_closed == f"▶ {slot['label']}"
    assert slot["label"] in {
        label.text() for label in summary.findChildren(QLabel)
    }

    detail.close()
    summary.close()


@pytest.mark.parametrize(
    ("zone_id", "zone_name"),
    [
        ("poe2_act4_area01", "キンの島"),
        ("poe2_act4_area10", "ヒネコラの目"),
    ],
)
def test_mini_navi_editor_uses_friendly_return_guide_label(
    monkeypatch, qapp, guide_data, zone_id, zone_name,
):
    slot = POE2_ACT4_RETURN_GUIDE_SLOTS[zone_id]
    dialog = SettingsDialog(current_config={"poe_version": POE2})
    dialog.guide_data = copy.deepcopy(guide_data)
    dialog.guide_data[zone_id]["flags"][slot["flag_key"]] = {}
    captured = {}

    class FakeMiniEditor:
        def __init__(
            self, _parent, _title, sections, *,
            show_direction=True, show_voice_text=False,
        ):
            captured["sections"] = sections

        def exec(self):
            return False

    monkeypatch.setattr(
        "src.ui.settings_dialog.MiniNaviEditorDialog", FakeMiniEditor,
    )
    dialog._open_mini_navi_editor(QLineEdit(zone_name), zone_id)

    assert [section["title"] for section in captured["sections"]] == [
        "通常時",
        slot["label"],
    ]
    dialog.close()


@pytest.mark.parametrize(
    ("zone_id", "zone_name"),
    [
        ("poe2_act4_area01", "キンの島"),
        ("poe2_act4_area10", "ヒネコラの目"),
    ],
)
def test_blank_return_slot_is_preserved_when_detail_guide_is_saved(
    monkeypatch, qapp, guide_data, zone_id, zone_name,
):
    slot = POE2_ACT4_RETURN_GUIDE_SLOTS[zone_id]
    dialog = SettingsDialog(current_config={"poe_version": POE2})
    dialog.guide_data = copy.deepcopy(guide_data)
    dialog.guide_data[zone_id]["flags"][slot["flag_key"]] = {}

    class FakeGuideEditor:
        def __init__(
            self, _parent, _title, guide, guide_v2=None, *,
            zone_id="", route_guides=None, flag_guides=None,
        ):
            self.primary_flag_key = slot["flag_key"]
            self._guide = guide

        def exec(self):
            return True

        def get_guide(self):
            return self._guide

        def get_guide_v2(self):
            return {}

        def get_route_guides(self):
            return {}

    monkeypatch.setattr(
        "src.ui.settings_dialog.GuideEditorDialog", FakeGuideEditor,
    )
    monkeypatch.setattr(
        "src.ui.settings_dialog.save_guide_data", lambda *_args: None,
    )

    dialog._open_guide_editor(QLineEdit(zone_name), zone_id)

    assert dialog.guide_data[zone_id]["flags"][slot["flag_key"]] == {}
    dialog.close()


def test_authored_return_guides_have_voice_texts_and_area05_objective(guide_data):
    for zone_id in (
        "poe2_act4_area01",
        "poe2_act4_area03",
        "poe2_act4_area05",
        "poe2_act4_area07",
    ):
        slot = POE2_ACT4_RETURN_GUIDE_SLOTS[zone_id]
        flag_body = guide_data[zone_id]["flags"][slot["flag_key"]]
        voice_text = flag_body["mini_navi"]["voice_text"].strip()
        assert voice_text
        assert "クリア済み" in voice_text
        assert "まだなら" in voice_text

    area05_flag = guide_data["poe2_act4_area05"]["flags"][
        POE2_ACT4_RETURN_GUIDE_SLOTS["poe2_act4_area05"]["flag_key"]
    ]
    assert "監禁独房クリア後" in area05_flag["objective"]
    assert "ワーカパヌ島" in area05_flag["objective"]
    assert "監禁独房未クリアなら" in area05_flag["objective"]
    assert "礼拝堂" in area05_flag["objective"]
    assert "永続バフ" in area05_flag["objective"]
    assert "監禁独房" in area05_flag["objective"]

    for zone_id, destination in (
        ("poe2_act4_area02", "ケッジ湾"),
        ("poe2_act4_area06", "ワーカパヌ島"),
        ("poe2_act4_area08", "モズの島"),
    ):
        child_voice = guide_data[zone_id]["default"]["mini_navi"][
            "voice_text"
        ]
        assert "ポータルで街へ戻るか、船に戻ります" in child_voice
        assert f"戻ったら、マコルに話して、船で{destination}へ行きます" in (
            child_voice
        )


def test_act4_torn_map_mentions_and_refined_return_voice_texts(guide_data):
    area01_mini = guide_data["poe2_act4_area01"]["default"]["mini_navi"]
    assert "破れた地図の切れ端" in area01_mini["text"]
    assert "破れた地図の切れ端" in area01_mini["voice_text"]

    area03_default = guide_data["poe2_act4_area03"]["default"]
    assert "引き裂かれた地図の切れ端" in area03_default["layout"]
    assert "引き裂かれた地図の切れ端" in area03_default["mini_navi"]["text"]
    assert "引き裂かれた地図の切れ端" in area03_default["mini_navi"]["voice_text"]
    assert "破れた地図の切れ端" not in area03_default["layout"]
    assert "破れた地図の切れ端" not in area03_default["mini_navi"]["text"]
    assert "破れた地図の切れ端" not in area03_default["mini_navi"]["voice_text"]

    area07_default = guide_data["poe2_act4_area07"]["default"]
    assert "擦り切れた地図の切れ端" in area07_default["layout"]
    assert "擦り切れた地図の切れ端" in area07_default["mini_navi"]["text"]
    assert "擦り切れた地図の切れ端" in area07_default["mini_navi"]["voice_text"]

    area09_default = guide_data["poe2_act4_area09"]["default"]
    assert "ボロボロの地図の切れ端" in area09_default["layout"]
    assert "ボロボロの地図の切れ端" in area09_default["mini_navi"]["text"]

    expected_return_voice_tails = {
        "poe2_act4_area01": "まだなら、ボスを倒して、火山地帯へ向かいましょう。",
        "poe2_act4_area03": "旅の終わりがまだなら、向かいましょう。",
        "poe2_act4_area07": "まだなら、ボスを倒して、歌う大洞窟へ向かいましょう。",
    }
    for zone_id, expected_tail in expected_return_voice_tails.items():
        flag_key = POE2_ACT4_RETURN_GUIDE_SLOTS[zone_id]["flag_key"]
        voice_text = (
            guide_data[zone_id]["flags"][flag_key]["mini_navi"]["voice_text"]
        )
        assert expected_tail in voice_text
