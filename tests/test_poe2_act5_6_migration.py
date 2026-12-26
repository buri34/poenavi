import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from src.ui.main_window import MainWindow
from src.utils.guide_data import (
    POE2_ACT5_SECOND_VISIT_REQUIREMENTS,
    derive_guide_visit,
    get_zone_guide,
    is_poe2_second_visit_zone,
)
from src.utils.poe_version_data import POE2, get_town_zones
from src.utils.zone_data_poe2 import DEFAULT_ZONE_DATA_POE2


@pytest.fixture(scope="module")
def runtime_zone_master():
    return json.loads(Path("data/zone_data.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def poe2_guide_data():
    return json.loads(Path("guide_data_poe2.json").read_text(encoding="utf-8"))


def _make_poe2_window(
    zone_data: dict,
    town_zones: list[str],
    guide_data: dict,
) -> MainWindow:
    window = MainWindow.__new__(MainWindow)
    window.poe_version = POE2
    window.zone_data = zone_data
    window.town_zones_by_version = {POE2: list(town_zones)}
    window.guide_data = guide_data
    window.config = {
        "mini_guide_overlay": {"enabled": True, "display_mode": "standard"},
    }
    window.progress_flags = set()
    window.zone_visit_counts = {}
    window._last_visit_key = None
    window._visited_town = False
    window._last_log_zone = None
    window._last_voicevox_guide_key = None
    window._poe2_act5_unknown_start_zone = None
    window._active_guide_preview_id = None
    window._restoring = False
    window.is_running = False
    window.part2_mode = False
    window.part2_only_zones = set()
    window._in_lab = False
    window._lab_zone_id = None
    window.visit_override = None
    window.current_zone = None
    window.guide_font_size = 18
    window.player_level = 60
    window.monster_levels = {}
    window._current_area_note = ""
    window.zone_label = Mock()
    window.advice_label = Mock()
    window.level_label = Mock()
    window.guide_text_label = Mock()
    window.mini_navi_overlay = Mock()
    window.map_thumbnail = Mock()
    window.map_thumbnail.auto_open = False
    window.map_thumbnail.current_paths = []
    window._update_act4_checklist_for_zone = Mock()
    window._track_live_new_character_candidate = Mock()
    window._record_last_non_town_zone = Mock()
    window._try_auto_lap = Mock()
    window._capture_poe2_act5_unknown_start = Mock()
    window._sync_gem_tracker_act_from_zone_act = Mock()
    window._save_progress_flags = Mock()
    window._update_area_note = Mock()
    window._update_poelab_link_visibility = Mock()
    window._speak_poe2_guide = Mock()
    return window


def test_japanese_and_english_runtime_lookup_resolve_same_id_and_guide(
    runtime_zone_master, poe2_guide_data,
):
    runtime_zones = runtime_zone_master["zone_data_by_version"][POE2]
    runtime_towns = runtime_zone_master["town_zones_by_version"][POE2]
    window = _make_poe2_window(runtime_zones, runtime_towns, poe2_guide_data)

    for act_name in ("Act 5", "Act 6"):
        assert runtime_zones[act_name] == DEFAULT_ZONE_DATA_POE2[act_name]
        for zone in runtime_zones[act_name]:
            expected_id = zone["id"]
            ja_id = window._get_zone_id(zone["zone"])
            en_id = window._get_zone_id(zone["zone_en"])
            assert ja_id == expected_id
            assert en_id == expected_id

            for visit in (1, 2):
                ja_guide = get_zone_guide(poe2_guide_data, ja_id, visit=visit)
                en_guide = get_zone_guide(poe2_guide_data, en_id, visit=visit)
                assert ja_guide == en_guide
                if expected_id in ("poe2_act5_area02", "poe2_act6_area09"):
                    assert ja_guide is None
                else:
                    assert ja_guide is not None


def test_operational_guide_edits_are_preserved(poe2_guide_data):
    area01 = poe2_guide_data["poe2_act5_area01"]["default"]
    assert "セドラスに話す" in area01["objective"]
    assert "[boss]ボス「見張り軍曹、オディグ」" in area01["mini_navi"]["text"]

    area03_mini = poe2_guide_data["poe2_act5_area03"]["default"]["mini_navi"]["text"]
    assert "[boss]ボス「スラム生まれの女親分、ウルシア」" in area03_mini

    area04_mini = poe2_guide_data["poe2_act5_area04"]["default"]["mini_navi"]["text"]
    assert "入口から左手側の壁沿い" in area04_mini
    assert "[boss]ボス「害獣の王」" in area04_mini
    area04_voice = poe2_guide_data["poe2_act5_area04"]["default"]["mini_navi"]["voice_text"]
    assert "街でクエストを提出すると最大ライフが増加します" in area04_voice

    area17_mini = poe2_guide_data["poe2_act5_area17"]["default"]["mini_navi"]["text"]
    assert "[move]</span><span style='color:#dddd44'>救世主の広場" in area17_mini

    remains_mini = poe2_guide_data["poe2_act6_area01"]["default"]["mini_navi"]["text"]
    assert "[move]</span><span style='color:#dddd44'>穢れた大地" in remains_mini


def test_act5_and_act6_authored_mini_navi_have_voice_text(poe2_guide_data):
    missing = []

    def collect_missing(value, path):
        if not isinstance(value, dict):
            return
        mini_navi = value.get("mini_navi")
        if isinstance(mini_navi, dict) and mini_navi.get("text"):
            voice_text = mini_navi.get("voice_text")
            if not isinstance(voice_text, str) or not voice_text.strip():
                missing.append("/".join(path))
        for key, child in value.items():
            if key != "mini_navi":
                collect_missing(child, (*path, str(key)))

    for zone_id, entry in poe2_guide_data.items():
        if zone_id.startswith(("poe2_act5_", "poe2_act6_")):
            collect_missing(entry, (zone_id,))

    assert missing == []

    second_visit = poe2_guide_data["poe2_act5_area05"]["visits"]["2"]["mini_navi"]
    assert "永遠なる万神殿" in second_visit["text"]
    assert "永遠なる万神殿" in second_visit["voice_text"]


@pytest.mark.parametrize(
    "zone_id,first_ja,first_en,mid_ja,mid_en,v1_fragment,v2_fragment",
    [
        (
            "poe2_act5_area05",
            "パトロンプラザ",
            "Plaza of Patrons",
            "大闘技場",
            "The Grand Arena",
            "大闘技場",
            "永遠なる万神殿",
        ),
        (
            "poe2_act5_area08",
            "聖なる墓地",
            "The Hallowed Tombs",
            "感染した納骨堂",
            "Blighted Crypt",
            "感染した納骨堂",
            "セシリアの庭園",
        ),
        (
            "poe2_act5_area11",
            "堕ちたる屋敷",
            "Fallen Estates",
            "快楽の巣窟",
            "Den of Pleasure",
            "快楽の巣窟",
            "ハイテンプラーの屋敷",
        ),
    ],
)
def test_second_visit_zones_switch_guide_in_japanese_and_english(
    runtime_zone_master,
    poe2_guide_data,
    zone_id,
    first_ja,
    first_en,
    mid_ja,
    mid_en,
    v1_fragment,
    v2_fragment,
):
    assert is_poe2_second_visit_zone(zone_id)
    runtime_zones = runtime_zone_master["zone_data_by_version"][POE2]
    runtime_towns = runtime_zone_master["town_zones_by_version"][POE2]

    for first_name, mid_name in ((first_ja, mid_ja), (first_en, mid_en)):
        window = _make_poe2_window(runtime_zones, runtime_towns, poe2_guide_data)
        window.on_zone_entered(first_name)
        assert window.zone_visit_counts[zone_id] == 1
        v1_html = window.guide_text_label.setText.call_args.args[0]
        assert v1_fragment in v1_html

        window.on_zone_entered(mid_name)
        window.on_zone_entered(first_name)
        assert window.zone_visit_counts[zone_id] == 2
        v2_html = window.guide_text_label.setText.call_args.args[0]
        assert v2_fragment in v2_html


@pytest.mark.parametrize(
    "zone_id,required_zone_id,first_name,required_name,v1_fragment,v2_fragment",
    [
        (
            "poe2_act5_area05",
            "poe2_act5_area06",
            "パトロンプラザ",
            "大闘技場",
            "大闘技場",
            "永遠なる万神殿",
        ),
        (
            "poe2_act5_area08",
            "poe2_act5_area09",
            "聖なる墓地",
            "感染した納骨堂",
            "感染した納骨堂",
            "セシリアの庭園",
        ),
        (
            "poe2_act5_area11",
            "poe2_act5_area12",
            "堕ちたる屋敷",
            "快楽の巣窟",
            "快楽の巣窟",
            "ハイテンプラーの屋敷",
        ),
    ],
)
def test_second_visit_guide_requires_the_matching_side_area(
    runtime_zone_master,
    poe2_guide_data,
    zone_id,
    required_zone_id,
    first_name,
    required_name,
    v1_fragment,
    v2_fragment,
):
    assert POE2_ACT5_SECOND_VISIT_REQUIREMENTS[zone_id] == required_zone_id
    runtime_zones = runtime_zone_master["zone_data_by_version"][POE2]
    runtime_towns = runtime_zone_master["town_zones_by_version"][POE2]
    window = _make_poe2_window(runtime_zones, runtime_towns, poe2_guide_data)

    window.on_zone_entered(first_name)
    window.on_zone_entered("セオポリスのスラム")
    window.on_zone_entered(first_name)

    assert window.zone_visit_counts[zone_id] == 2
    assert window.zone_visit_counts.get(required_zone_id, 0) == 0
    assert derive_guide_visit(zone_id, 2, window.zone_visit_counts) == 1
    before_required_html = window.guide_text_label.setText.call_args.args[0]
    assert v1_fragment in before_required_html
    assert v2_fragment not in before_required_html

    window.on_zone_entered(required_name)
    window.on_zone_entered(first_name)

    assert window.zone_visit_counts[zone_id] == 3
    assert window.zone_visit_counts[required_zone_id] == 1
    assert derive_guide_visit(zone_id, 3, window.zone_visit_counts) == 3
    after_required_html = window.guide_text_label.setText.call_args.args[0]
    assert v2_fragment in after_required_html


@pytest.mark.parametrize("zone_name", ["残骸", "All That Remains"])
def test_all_that_remains_displays_authored_guide_despite_being_town(
    runtime_zone_master, poe2_guide_data, zone_name,
):
    runtime_zones = runtime_zone_master["zone_data_by_version"][POE2]
    runtime_towns = runtime_zone_master["town_zones_by_version"][POE2]
    window = _make_poe2_window(runtime_zones, runtime_towns, poe2_guide_data)

    assert window._is_town_zone(zone_name) is True
    assert zone_name in get_town_zones(POE2)

    window.on_zone_entered("救世主の広場")
    window.guide_text_label.reset_mock()
    window.mini_navi_overlay.reset_mock()

    window.on_zone_entered(zone_name)

    assert window._visited_town is True
    window.zone_label.setText.assert_called_with(f"🏠 {zone_name}")
    window.advice_label.setText.assert_called_with("")
    rendered_html = window.guide_text_label.setText.call_args.args[0]
    assert "穢れた大地" in rendered_html
    assert "ガイドデータはありません" not in rendered_html
    window.mini_navi_overlay.update_content.assert_called_once()
    mini_payload = window.mini_navi_overlay.update_content.call_args.args[0]
    assert "穢れた大地" in mini_payload["text"]
    window.mini_navi_overlay.show_last_content_or_waiting.assert_not_called()


@pytest.mark.parametrize(
    "town_name,next_zone",
    [("残骸", "穢れた大地"), ("All That Remains", "Corrupted Expanse")],
)
def test_all_that_remains_preserves_previous_guide_from_second_visit(
    runtime_zone_master, poe2_guide_data, town_name, next_zone,
):
    runtime_zones = runtime_zone_master["zone_data_by_version"][POE2]
    runtime_towns = runtime_zone_master["town_zones_by_version"][POE2]
    window = _make_poe2_window(runtime_zones, runtime_towns, poe2_guide_data)

    window.on_zone_entered(town_name)
    assert window.zone_visit_counts["poe2_act6_area01"] == 1

    window.on_zone_entered(next_zone)
    window.guide_text_label.reset_mock()
    window.mini_navi_overlay.reset_mock()
    window.advice_label.reset_mock()

    window.on_zone_entered(town_name)

    assert window.zone_visit_counts["poe2_act6_area01"] == 2
    window.guide_text_label.setText.assert_not_called()
    window.mini_navi_overlay.show_last_content_or_waiting.assert_called_once()
    window.advice_label.setText.assert_called_with(
        "（街エリア — ガイドは前のエリアを表示中）"
    )


@pytest.mark.parametrize("zone_name", ["残骸", "All That Remains"])
def test_duplicate_all_that_remains_entry_does_not_consume_second_visit(
    runtime_zone_master, poe2_guide_data, zone_name,
):
    runtime_zones = runtime_zone_master["zone_data_by_version"][POE2]
    runtime_towns = runtime_zone_master["town_zones_by_version"][POE2]
    window = _make_poe2_window(runtime_zones, runtime_towns, poe2_guide_data)

    window.on_zone_entered(zone_name)
    window.on_zone_entered(zone_name)

    assert window.zone_visit_counts["poe2_act6_area01"] == 1
    assert window._get_town_authored_guide_zone_id(zone_name) == "poe2_act6_area01"


@pytest.mark.parametrize("zone_name", ["残骸", "All That Remains"])
def test_enabling_mini_navi_in_all_that_remains_shows_authored_guide(
    monkeypatch, runtime_zone_master, poe2_guide_data, zone_name,
):
    runtime_zones = runtime_zone_master["zone_data_by_version"][POE2]
    runtime_towns = runtime_zone_master["town_zones_by_version"][POE2]
    window = _make_poe2_window(runtime_zones, runtime_towns, poe2_guide_data)
    window.config = {"mini_guide_overlay": {"enabled": False, "locked": True}}
    window.current_zone = zone_name
    window._is_mini_navi_available = Mock(return_value=True)
    window._refresh_mini_navi_toggle = Mock()
    window._sync_act4_checklist_visibility = Mock()
    monkeypatch.setattr(
        "src.ui.main_window.ConfigManager.save_config",
        lambda *_a: None,
    )

    window.toggle_mini_navi_overlay()

    window.mini_navi_overlay.update_content.assert_called_once()
    mini_payload = window.mini_navi_overlay.update_content.call_args.args[0]
    assert "穢れた大地" in mini_payload["text"]
    window.mini_navi_overlay.show_last_content_or_waiting.assert_not_called()


@pytest.mark.parametrize("zone_name", ["残骸", "All That Remains"])
def test_enabling_mini_navi_on_later_all_that_remains_visit_keeps_previous_content(
    monkeypatch, runtime_zone_master, poe2_guide_data, zone_name,
):
    runtime_zones = runtime_zone_master["zone_data_by_version"][POE2]
    runtime_towns = runtime_zone_master["town_zones_by_version"][POE2]
    window = _make_poe2_window(runtime_zones, runtime_towns, poe2_guide_data)
    window.config = {"mini_guide_overlay": {"enabled": False, "locked": True}}
    window.current_zone = zone_name
    window.zone_visit_counts["poe2_act6_area01"] = 2
    window._is_mini_navi_available = Mock(return_value=True)
    window._refresh_mini_navi_toggle = Mock()
    window._sync_act4_checklist_visibility = Mock()
    monkeypatch.setattr(
        "src.ui.main_window.ConfigManager.save_config",
        lambda *_a: None,
    )

    window.toggle_mini_navi_overlay()

    window.mini_navi_overlay.update_content.assert_not_called()
    window.mini_navi_overlay.show_last_content_or_waiting.assert_called_once()


@pytest.mark.parametrize(
    "town_name",
    ["隠れ場所", "The Hideaway", "ジッグラトの避難所", "The Ziggurat Refuge"],
)
def test_hideaway_and_ziggurat_do_not_show_missing_guide_content(
    runtime_zone_master, poe2_guide_data, town_name,
):
    runtime_zones = runtime_zone_master["zone_data_by_version"][POE2]
    runtime_towns = runtime_zone_master["town_zones_by_version"][POE2]
    window = _make_poe2_window(runtime_zones, runtime_towns, poe2_guide_data)

    assert window._is_town_zone(town_name) is True

    window.on_zone_entered("オリアスの港")
    window.guide_text_label.reset_mock()
    window.mini_navi_overlay.reset_mock()

    window.on_zone_entered(town_name)

    assert window._visited_town is True
    window.zone_label.setText.assert_called_with(f"🏠 {town_name}")
    window.guide_text_label.setText.assert_not_called()
    window.mini_navi_overlay.update_content.assert_not_called()
    if town_name in ("隠れ場所", "The Hideaway"):
        window.mini_navi_overlay.show_last_content_or_waiting.assert_called_once_with()
