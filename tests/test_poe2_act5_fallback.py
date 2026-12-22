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


def test_poe2_campaign_towns_and_migrated_formal_act5_6_guides():
    repo_root = Path(__file__).resolve().parents[1]
    expected_towns = (
        "隠れ場所",
        "The Hideaway",
        "残骸",
        "All That Remains",
        "ジッグラトの避難所",
        "The Ziggurat Refuge",
    )
    for town_name in expected_towns:
        assert town_name in get_town_zones(POE2)
        assert town_name not in get_town_zones(POE1)

    zone_master = json.loads(
        (repo_root / "data" / "zone_data.json").read_text(encoding="utf-8")
    )
    for town_name in expected_towns:
        assert town_name in zone_master["town_zones_by_version"][POE2]
        assert town_name not in zone_master["town_zones_by_version"][POE1]

    guide_data = json.loads(
        (repo_root / "guide_data_poe2.json").read_text(encoding="utf-8")
    )
    assert not any(key.startswith("poe2_draft_") for key in guide_data)
    assert not any(
        isinstance(entry, dict) and "draft" in entry
        for entry in guide_data.values()
    )

    # Formal Act 5 guides exist for all non-town areas; Hideaway has no empty entry
    assert "poe2_act5_area01" in guide_data
    assert "poe2_act5_area02" not in guide_data
    for area_num in range(3, 19):
        assert f"poe2_act5_area{area_num:02d}" in guide_data

    # Formal Act 6 guides exist for area01..08; Ziggurat Refuge has no empty entry
    for area_num in range(1, 9):
        assert f"poe2_act6_area{area_num:02d}" in guide_data
    assert "poe2_act6_area09" not in guide_data

    expected_act5_tail = {
        "poe2_act5_area16": "貴族のテラス",
        "poe2_act5_area17": "救世主の広場",
        "poe2_act5_area18": "Act6へ",
    }
    for zone_id, objective_fragment in expected_act5_tail.items():
        entry = guide_data[zone_id]
        assert objective_fragment in entry["default"]["objective"]

    # Plaza of Patrons merged visits 1 and 2
    plaza = guide_data["poe2_act5_area05"]
    assert set(plaza["visits"]) == {"1", "2"}
    assert "大闘技場" in plaza["visits"]["1"]["objective"]
    assert "大闘技場" in plaza["visits"]["1"]["mini_navi"]["text"]
    assert "永遠なる万神殿" in plaza["visits"]["2"]["objective"]
    assert "flags" not in plaza
    assert "default" not in plaza

    # Hallowed Tombs and Fallen Estates preserve visits 1 and 2
    for zone_id in ("poe2_act5_area08", "poe2_act5_area11"):
        entry = guide_data[zone_id]
        assert set(entry["visits"]) == {"1", "2"}
        assert entry["visits"]["1"]["objective"]
        assert entry["visits"]["1"]["mini_navi"]["text"]
        assert entry["visits"]["2"]["objective"]
        assert entry["visits"]["2"]["mini_navi"]["text"]
        assert "flags" not in entry
        assert "default" not in entry

    # All That Remains preserves its authored guide despite being a town
    assert "穢れた大地" in guide_data["poe2_act6_area01"]["default"]["objective"]
