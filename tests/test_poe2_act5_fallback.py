import json
from pathlib import Path
from unittest.mock import Mock

from src.ui.act4_checklist import Act4ChecklistState
from src.ui.main_window import MainWindow
from src.utils.guide_data import format_guide_html
from src.utils.poe2_act5_fallback import (
    POE2_ACT5_UNKNOWN_START_OBJECTIVE_TITLE,
    is_hideout_zone_name,
    should_capture_act5_unknown_start,
    should_use_act5_unknown_guide,
)
from src.utils.poe_version_data import POE1, POE2, get_town_zones


def _should_capture(**overrides):
    values = {
        "poe_version": POE2,
        "zone_name": "Act 5の最初のエリア",
        "zone_id": None,
        "is_town": False,
        "act4_cleared": True,
        "last_known_zone_id": "poe2_act4_area16",
        "captured_zone_name": None,
    }
    values.update(overrides)
    return should_capture_act5_unknown_start(**values)


def test_captures_first_unknown_non_town_after_act4():
    assert _should_capture()


def test_rejects_town_hideout_and_registered_zones():
    assert not _should_capture(is_town=True)
    assert not _should_capture(zone_name="隠れ家")
    assert not _should_capture(zone_name="鰤の隠れ家")
    assert not _should_capture(zone_name="Buri's Hideout")
    assert not _should_capture(zone_id="poe2_act5_area01")


def test_requires_act4_completion_and_act4_anchor():
    assert not _should_capture(act4_cleared=False)
    assert not _should_capture(last_known_zone_id="poe2_act3_area16")
    assert not _should_capture(last_known_zone_id=None)
    assert not _should_capture(poe_version=POE1)


def test_confirmed_oriath_harbour_recovers_missed_act4_completion_event():
    assert _should_capture(
        zone_name="オリアスの港",
        act4_cleared=False,
    )
    assert not _should_capture(
        zone_name="未確認の未知エリア",
        act4_cleared=False,
    )
    assert not _should_capture(
        zone_name="オリアスの港",
        act4_cleared=False,
        last_known_zone_id="poe2_act3_area16",
    )


def test_does_not_replace_a_captured_zone():
    assert not _should_capture(captured_zone_name="最初に確定したエリア")


def test_hideout_name_detection_is_case_insensitive_for_english():
    assert is_hideout_zone_name("隠れ家")
    assert is_hideout_zone_name("翡翠の隠れ家")
    assert is_hideout_zone_name("Forgotten HIDEOUT")
    assert not is_hideout_zone_name("隠れ場所")
    assert not is_hideout_zone_name("The Hideaway")
    assert not is_hideout_zone_name("Unknown Campaign Area")


def test_uses_guide_for_later_unknown_campaign_areas_after_capture():
    common = {
        "poe_version": POE2,
        "zone_id": None,
        "is_town": False,
        "captured_zone_name": "Act 5の最初のエリア",
    }

    assert should_use_act5_unknown_guide(
        zone_name="Act 5の最初のエリア", **common
    )
    assert should_use_act5_unknown_guide(
        zone_name="Act 6の後続未登録エリア", **common
    )


def test_later_unknown_guide_keeps_registered_town_hideout_and_version_guards():
    common = {
        "poe_version": POE2,
        "zone_name": "Act 6の後続未登録エリア",
        "zone_id": None,
        "is_town": False,
        "captured_zone_name": "Act 5の最初のエリア",
    }

    assert not should_use_act5_unknown_guide(
        **{**common, "captured_zone_name": None}
    )
    assert not should_use_act5_unknown_guide(
        **{**common, "zone_id": "poe2_act6_area01"}
    )
    assert not should_use_act5_unknown_guide(**{**common, "is_town": True})
    assert not should_use_act5_unknown_guide(
        **{**common, "zone_name": "隠れ家"}
    )
    assert not should_use_act5_unknown_guide(
        **{**common, "zone_name": "鰤の隠れ家"}
    )
    assert not should_use_act5_unknown_guide(
        **{**common, "poe_version": POE1}
    )


def test_main_window_captures_once_and_persists(tmp_path):
    progress_path = tmp_path / "progress_flags_poe2.json"
    window = MainWindow.__new__(MainWindow)
    window.poe_version = POE2
    window.progress_flags = {"act4_tavakai_dead"}
    window.zone_visit_counts = {}
    window._last_visit_key = None
    window._visited_town = False
    window._last_log_zone = "部族の中心"
    window._poe2_act5_unknown_start_zone = None
    window.act4_checklist_state = Act4ChecklistState()
    window._progress_flags_path = Mock(return_value=str(progress_path))
    window._is_town_zone = Mock(return_value=False)
    window._get_zone_id = Mock(return_value="poe2_act4_area16")

    assert window._capture_poe2_act5_unknown_start("未知の入口", None)
    assert not window._capture_poe2_act5_unknown_start("次の未知エリア", None)
    assert window._poe2_act5_unknown_start_zone == "未知の入口"
    saved = json.loads(progress_path.read_text(encoding="utf-8"))
    assert saved["act5_unknown_start_zone"] == "未知の入口"


def test_main_window_recovers_oriath_harbour_without_act4_dialogue_flag(
    tmp_path,
):
    progress_path = tmp_path / "progress_flags_poe2.json"
    window = MainWindow.__new__(MainWindow)
    window.poe_version = POE2
    window.progress_flags = set()
    window.zone_visit_counts = {}
    window._last_visit_key = None
    window._visited_town = False
    window._last_log_zone = "部族の中心"
    window._poe2_act5_unknown_start_zone = None
    window.act4_checklist_state = Act4ChecklistState()
    window._progress_flags_path = Mock(return_value=str(progress_path))
    window._is_town_zone = Mock(return_value=False)
    window._get_zone_id = Mock(return_value="poe2_act4_area16")

    assert window._capture_poe2_act5_unknown_start("オリアスの港", None)
    saved = json.loads(progress_path.read_text(encoding="utf-8"))
    assert saved["act5_unknown_start_zone"] == "オリアスの港"


def test_main_window_restores_captured_zone(tmp_path):
    progress_path = tmp_path / "progress_flags_poe2.json"
    progress_path.write_text(
        json.dumps(
            {
                "active_flags": ["act4_tavakai_dead"],
                "act5_unknown_start_zone": "未知の入口",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    window = MainWindow.__new__(MainWindow)
    window.poe_version = POE2
    window._progress_flags_path = Mock(return_value=str(progress_path))

    window._restore_progress_flags()

    assert window._poe2_act5_unknown_start_zone == "未知の入口"


def test_authored_act5_unknown_start_guide_is_bundled():
    guide_path = Path(__file__).resolve().parents[1] / "guide_data_poe2.json"
    guide_data = json.loads(guide_path.read_text(encoding="utf-8"))

    guide = guide_data["poe2_special_act5_unknown_start"]["default"]
    assert "Act攻略の心得" in guide["objective"]
    assert "<span style='color:#dddd44'>道に迷ったときは" in guide["objective"]
    rendered = format_guide_html(
        guide,
        objective_title=POE2_ACT5_UNKNOWN_START_OBJECTIVE_TITLE,
    )
    assert "📋 Act攻略の心得" in rendered
    assert "<span style='color:#dddd44'>道に迷ったときは" in rendered
    assert guide["mini_navi"]["voice_text"].startswith(
        "ここからは今期実装の新エリアです。"
    )


def test_authored_act4_completion_guide_points_to_act5():
    guide_path = Path(__file__).resolve().parents[1] / "guide_data_poe2.json"
    guide_data = json.loads(guide_path.read_text(encoding="utf-8"))

    guide = guide_data["poe2_act4_area16"]["flags"]["act4_tavakai_dead"]
    assert guide["objective"].endswith(
        "フードをかぶった者⇒セケマのアサラ⇒マコルに話して、Act5へ行く"
    )
    assert "ヴァスティリ" not in guide["objective"]
    assert (
        "フードをかぶった者⇒セケマのアサラ⇒マコルに話して"
        in guide["mini_navi"]["text"]
    )
    assert "Act5" in guide["mini_navi"]["text"]
    assert guide["mini_navi"]["voice_text"].endswith("Act5へ行きます。")
    assert guide["tips"] == ""
    assert all(
        "幕間" not in text
        for text in (
            guide["objective"],
            guide["tips"],
            guide["summary"],
            guide["mini_navi"]["text"],
            guide["mini_navi"]["voice_text"],
        )
    )


def test_poe2_campaign_town_kakurega_and_bundled_act5_6_drafts():
    repo_root = Path(__file__).resolve().parents[1]
    for town_name in ("隠れ場所", "The Hideaway"):
        assert town_name in get_town_zones(POE2)
        assert town_name not in get_town_zones(POE1)

    zone_master = json.loads(
        (repo_root / "data" / "zone_data.json").read_text(encoding="utf-8")
    )
    for town_name in ("隠れ場所", "The Hideaway"):
        assert town_name in zone_master["town_zones_by_version"][POE2]
        assert town_name not in zone_master["town_zones_by_version"][POE1]

    guide_data = json.loads(
        (repo_root / "guide_data_poe2.json").read_text(encoding="utf-8")
    )
    for slot in range(1, 20):
        assert f"poe2_draft_act5_slot{slot:02d}" in guide_data
    assert guide_data["poe2_draft_act5_slot16"] == {
        "draft": {
            "is_draft": True,
            "act": 5,
            "slot": 16,
            "provisional_name": "隠れ場所",
        },
    }
    expected_act5_tail = {
        17: ("行列の広間", "貴族のテラス"),
        18: ("貴族のテラス", "救世主の広場"),
        19: ("救世主の広場", "Act6へ"),
    }
    for slot, (zone_name, objective_fragment) in expected_act5_tail.items():
        entry = guide_data[f"poe2_draft_act5_slot{slot:02d}"]
        assert entry["draft"]["provisional_name"] == zone_name
        assert objective_fragment in entry["default"]["objective"]
    for slot in range(1, 9):
        assert f"poe2_draft_act6_slot{slot:02d}" in guide_data
    for slot in range(9, 16):
        assert f"poe2_draft_act6_slot{slot:02d}" not in guide_data

    for slot_id, expected_name in (
        ("poe2_draft_act5_slot08", "聖なる墓地"),
        ("poe2_draft_act5_slot11", "堕ちたる屋敷"),
    ):
        entry = guide_data[slot_id]
        assert entry["draft"]["provisional_name"] == expected_name
        assert set(entry["visits"]) == {"1", "2"}
        assert entry["visits"]["2"]["objective"]
        assert entry["visits"]["2"]["mini_navi"]["text"]
        assert "flags" not in entry
        assert "default" not in entry
