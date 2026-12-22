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


def test_authored_return_slot_overrides_normal_guide(guide_data):
    authored = copy.deepcopy(guide_data)
    zone_id = "poe2_act4_area01"
    flag_key = POE2_ACT4_RETURN_GUIDE_SLOTS[zone_id]["flag_key"]
    authored[zone_id]["flags"][flag_key] = {
        "objective": "次の島へ向かう",
    }

    selected = get_zone_guide(
        authored, zone_id, active_flags={flag_key},
    )

    assert selected["objective"] == "次の島へ向かう"
    assert selected["layout"] == authored[zone_id]["default"]["layout"]


def test_derived_return_flag_is_not_written_into_progress_flags():
    progress_flags = {"existing_progress_flag"}
    counts = {"poe2_act4_area01": 2, "poe2_act4_area02": 1}
    return_flag = POE2_ACT4_RETURN_GUIDE_SLOTS[
        "poe2_act4_area01"
    ]["flag_key"]

    active = derive_guide_active_flags(
        progress_flags, "poe2_act4_area01", counts,
    )

    assert active == {"existing_progress_flag", return_flag}
    assert progress_flags == {"existing_progress_flag"}


def test_editors_show_friendly_return_guide_label(qapp, guide_data):
    zone_id = "poe2_act4_area01"
    entry = copy.deepcopy(guide_data[zone_id])
    slot = POE2_ACT4_RETURN_GUIDE_SLOTS[zone_id]

    detail = GuideEditorDialog(
        None,
        "キンの島",
        entry["default"],
        entry["flags"][slot["flag_key"]],
        zone_id=zone_id,
        flag_guides=entry["flags"],
    )
    summary = GuideSummaryEditorDialog(
        None, "キンの島", entry, zone_id=zone_id,
    )

    assert detail.primary_flag_key == slot["flag_key"]
    assert detail._v2_label_closed == f"▶ {slot['label']}"
    assert slot["label"] in {
        label.text() for label in summary.findChildren(QLabel)
    }

    detail.close()
    summary.close()


def test_mini_navi_editor_uses_friendly_return_guide_label(
    monkeypatch, qapp, guide_data,
):
    zone_id = "poe2_act4_area01"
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
    dialog._open_mini_navi_editor(QLineEdit("キンの島"), zone_id)

    assert [section["title"] for section in captured["sections"]] == [
        "通常時",
        slot["label"],
    ]
    dialog.close()


def test_blank_return_slot_is_preserved_when_detail_guide_is_saved(
    monkeypatch, qapp, guide_data,
):
    zone_id = "poe2_act4_area01"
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

    dialog._open_guide_editor(QLineEdit("キンの島"), zone_id)

    assert dialog.guide_data[zone_id]["flags"][slot["flag_key"]] == {}
    dialog.close()


def test_authored_return_guides_have_voice_texts_and_area05_objective(guide_data):
    for zone_id, slot in POE2_ACT4_RETURN_GUIDE_SLOTS.items():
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
    for zone_id in (
        "poe2_act4_area01",
        "poe2_act4_area07",
        "poe2_act4_area09",
    ):
        mini_navi = guide_data[zone_id]["default"]["mini_navi"]
        assert "破れた地図の切れ端" in mini_navi["text"]
        assert "破れた地図の切れ端" in mini_navi["voice_text"]

    area03_default = guide_data["poe2_act4_area03"]["default"]
    assert "引き裂かれた地図の切れ端" in area03_default["layout"]
    assert "引き裂かれた地図の切れ端" in area03_default["mini_navi"]["text"]
    assert "引き裂かれた地図の切れ端" in area03_default["mini_navi"]["voice_text"]
    assert "破れた地図の切れ端" not in area03_default["layout"]
    assert "破れた地図の切れ端" not in area03_default["mini_navi"]["text"]
    assert "破れた地図の切れ端" not in area03_default["mini_navi"]["voice_text"]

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
