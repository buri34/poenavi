import json
from pathlib import Path

import pytest
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication, QGroupBox, QLineEdit, QPushButton, QTextEdit

from src.ui.settings_dialog import (
    Act2RouteGuideEditorDialog,
    GuideEditorDialog,
    LeagueBonusRewardEditorDialog,
    RichTextEdit,
    SettingsDialog,
    _act1_guide_dev_editor_enabled,
    _guide_dev_editor_enabled,
)
from src.utils import guide_data
from src.utils.poe_version_data import POE1, POE2
from src.utils.poe2_act5_fallback import POE2_ACT5_UNKNOWN_START_GUIDE_ID


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def clear_guide_dev_environment(monkeypatch):
    for variable in (
        "POENAVI_POE1_GUIDE_DEV",
        "POENAVI_POE2_GUIDE_DEV",
        "POENAVI_ACT1_GUIDE_DEV",
        "POENAVI_GUIDE_DEV_ZONE_ID",
    ):
        monkeypatch.delenv(variable, raising=False)


def test_act1_guide_editor_is_hidden_without_dev_environment(monkeypatch):
    assert not _act1_guide_dev_editor_enabled(POE1, "act1_area1")


def test_act1_guide_editor_is_limited_to_poe1_act1(monkeypatch):
    monkeypatch.setenv("POENAVI_ACT1_GUIDE_DEV", "1")

    assert _act1_guide_dev_editor_enabled(POE1, "act1_area1")
    assert not _act1_guide_dev_editor_enabled(POE1, "act2_area1")
    assert not _act1_guide_dev_editor_enabled(POE2, "poe2_act1_area1")


def test_poe1_guide_editor_is_enabled_for_all_poe1_acts(monkeypatch):
    monkeypatch.setenv("POENAVI_POE1_GUIDE_DEV", "1")

    assert _guide_dev_editor_enabled(POE1, "act1_area1")
    assert _guide_dev_editor_enabled(POE1, "act10_area12")
    assert not _guide_dev_editor_enabled(POE2, "poe2_act1_area1")


def test_run_dev_enables_both_poe_guide_editors():
    run_dev = Path("run_dev.bat").read_text(encoding="utf-8")

    assert 'set "POENAVI_POE1_GUIDE_DEV=1"' in run_dev
    assert 'set "POENAVI_POE2_GUIDE_DEV=1"' in run_dev


def test_settings_shows_legacy_act1_editor_buttons_in_dev_mode(monkeypatch, qapp):
    monkeypatch.setenv("POENAVI_ACT1_GUIDE_DEV", "1")
    dialog = SettingsDialog(current_config={"poe_version": POE1})

    guide_buttons = [
        button for button in dialog.findChildren(QPushButton)
        if button.objectName().startswith("guideEditButton_")
    ]
    mini_navi_buttons = [
        button for button in dialog.findChildren(QPushButton)
        if button.objectName().startswith("miniNaviEditButton_")
    ]

    assert guide_buttons
    assert mini_navi_buttons
    assert all("_act1_" in f"_{button.objectName()}_" for button in guide_buttons)
    assert all("_act1_" in f"_{button.objectName()}_" for button in mini_navi_buttons)
    dialog.close()


def test_settings_shows_poe1_editors_for_all_acts_in_dev_mode(monkeypatch, qapp):
    monkeypatch.setenv("POENAVI_POE1_GUIDE_DEV", "1")
    dialog = SettingsDialog(current_config={"poe_version": POE1})

    guide_button_names = {
        button.objectName() for button in dialog.findChildren(QPushButton)
        if button.objectName().startswith("guideEditButton_")
    }
    mini_navi_button_names = {
        button.objectName() for button in dialog.findChildren(QPushButton)
        if button.objectName().startswith("miniNaviEditButton_")
    }

    assert "guideEditButton_act1_area1" in guide_button_names
    assert "guideEditButton_act10_area12" in guide_button_names
    assert "miniNaviEditButton_act1_area1" in mini_navi_button_names
    assert "miniNaviEditButton_act10_area12" in mini_navi_button_names
    dialog.close()


def test_poe1_dev_editor_buttons_open_their_zone(monkeypatch, qapp):
    monkeypatch.setenv("POENAVI_POE1_GUIDE_DEV", "1")
    opened = []
    monkeypatch.setattr(
        SettingsDialog,
        "_open_guide_editor",
        lambda _self, editor, zone_id: opened.append(
            ("guide", editor.text(), zone_id),
        ),
    )
    monkeypatch.setattr(
        SettingsDialog,
        "_open_mini_navi_editor",
        lambda _self, editor, zone_id: opened.append(
            ("mini_navi", editor.text(), zone_id),
        ),
    )
    dialog = SettingsDialog(current_config={"poe_version": POE1})

    dialog.findChild(QPushButton, "guideEditButton_act10_area12").click()
    dialog.findChild(QPushButton, "miniNaviEditButton_act10_area12").click()

    assert [entry[0] for entry in opened] == ["guide", "mini_navi"]
    assert all(entry[2] == "act10_area12" for entry in opened)
    dialog.close()


def test_settings_hides_official_editor_buttons_in_normal_mode(monkeypatch, qapp):
    dialog = SettingsDialog(current_config={"poe_version": POE1})

    tooltips = [button.toolTip() for button in dialog.findChildren(QPushButton)]
    assert "公式ガイドを編集" not in tooltips
    assert "みになびを編集" not in tooltips
    dialog.close()


def test_settings_shows_poe2_guide_editor_in_dev_mode(monkeypatch, qapp):
    monkeypatch.setenv("POENAVI_POE2_GUIDE_DEV", "1")
    dialog = SettingsDialog(current_config={"poe_version": POE2})

    tooltips = [button.toolTip() for button in dialog.findChildren(QPushButton)]
    texts = [button.text() for button in dialog.findChildren(QPushButton)]
    assert "公式ガイドを編集" in tooltips
    assert "ガイド編集" in texts
    assert "要約版ガイドを編集" not in tooltips
    assert "みになびを編集" in tooltips
    assert "みになび編集" in texts
    assert "固定報酬" in texts
    route_buttons = [
        button for button in dialog.findChildren(QPushButton)
        if button.objectName().startswith("act2RouteGuideButton_")
    ]
    assert {button.objectName() for button in route_buttons} == {
        "act2RouteGuideButton_poe2_act2_area08",
        "act2RouteGuideButton_poe2_act2_area11",
        "act2RouteGuideButton_poe2_act2_area14",
    }
    dialog.close()


def test_settings_shows_act5_unknown_start_editors_in_poe2_dev_mode(
    monkeypatch, qapp,
):
    monkeypatch.setenv("POENAVI_POE2_GUIDE_DEV", "1")
    dialog = SettingsDialog(current_config={"poe_version": POE2})

    assert dialog.findChild(
        QPushButton,
        f"guideEditButton_{POE2_ACT5_UNKNOWN_START_GUIDE_ID}",
    ) is not None
    assert dialog.findChild(
        QPushButton,
        f"miniNaviEditButton_{POE2_ACT5_UNKNOWN_START_GUIDE_ID}",
    ) is not None
    dialog.close()


def test_act5_unknown_preview_button_closes_settings_and_calls_main_preview(
    monkeypatch, qapp,
):
    monkeypatch.setenv("POENAVI_POE2_GUIDE_DEV", "1")
    calls = []
    dialog = SettingsDialog(
        current_config={"poe_version": POE2},
        guide_preview_callback=lambda *args: calls.append(args),
    )

    button = dialog.findChild(QPushButton, "act5UnknownGuidePreviewButton")
    assert button is not None
    assert button.isEnabled()
    button.click()

    assert calls == [(
        POE2_ACT5_UNKNOWN_START_GUIDE_ID,
        "Act 5開始（プレビュー）",
    )]
    assert not dialog.isVisible()
    dialog.close()


def test_act5_unknown_start_guide_editor_saves_reserved_guide(
    monkeypatch, qapp,
):
    monkeypatch.setenv("POENAVI_POE2_GUIDE_DEV", "1")
    dialog = SettingsDialog(current_config={"poe_version": POE2})
    dialog.guide_data = {}

    class FakeGuideEditor:
        primary_flag_key = None

        def __init__(self, *_args, **_kwargs):
            pass

        def exec(self):
            return True

        def get_guide(self):
            return {"objective": "Act攻略の基本ポイント"}

        def get_guide_v2(self):
            return {}

        def get_route_guides(self):
            return {}

    monkeypatch.setattr("src.ui.settings_dialog.GuideEditorDialog", FakeGuideEditor)
    monkeypatch.setattr("src.ui.settings_dialog.save_guide_data", lambda *_args: None)

    dialog._open_guide_editor(
        QLineEdit("Act5開始（最初の未登録エリア）"),
        POE2_ACT5_UNKNOWN_START_GUIDE_ID,
    )

    entry = dialog.guide_data[POE2_ACT5_UNKNOWN_START_GUIDE_ID]
    assert entry["default"]["objective"] == "Act攻略の基本ポイント"
    assert dialog.guide_data_changed is True
    dialog.close()


def test_only_act5_unknown_objective_supports_partial_text_colors(qapp):
    special = GuideEditorDialog(
        None,
        "Act5開始",
        {"objective": "重要な心得"},
        zone_id=POE2_ACT5_UNKNOWN_START_GUIDE_ID,
    )
    assert isinstance(special.objective_edit, RichTextEdit)
    cursor = special.objective_edit.textCursor()
    cursor.setPosition(0)
    cursor.setPosition(2, QTextCursor.MoveMode.KeepAnchor)
    special.objective_edit.setTextCursor(cursor)
    special._apply_color_to(special.objective_edit, "#ff6666")

    saved = special.get_guide()["objective"]
    assert "<span style='color:#ff6666'>重要</span>" in saved
    special.close()

    reopened = GuideEditorDialog(
        None,
        "Act5開始",
        {"objective": saved},
        zone_id=POE2_ACT5_UNKNOWN_START_GUIDE_ID,
    )
    assert "<span style='color:#ff6666'>重要</span>" in (
        reopened.get_guide()["objective"]
    )
    reopened.close()

    normal = GuideEditorDialog(
        None,
        "通常エリア",
        {"objective": "通常目標"},
        zone_id="poe2_act1_area01",
    )
    assert type(normal.objective_edit) is QTextEdit
    assert normal.get_guide()["objective"] == "通常目標"
    assert normal.findChild(QPushButton, "act5ObjectiveColorResetButton") is None
    normal.close()


def test_act2_route_guide_editor_exposes_three_patterns_for_each_endpoint(qapp):
    dialog = Act2RouteGuideEditorDialog(
        None,
        "骨の穴",
        "poe2_act2_area11",
        {
            "objective": "通常本文",
            "layout": "通常レイアウト",
            "tips": "通常Tips",
            "summary": "通常要約",
            "mini_navi": {
                "text": "通常みにナビ",
                "voice_text": "通常読み上げ",
            },
        },
        {},
    )

    assert dialog.tabs.count() == 3
    assert set(dialog.pattern_editors) == {"keth", "titan", "onward"}
    dialog.pattern_editors["titan"]["objective"].setPlainText("タイタンへ")
    dialog.pattern_editors["titan"]["voice_text"].setPlainText(
        "タイタンへ向かいます",
    )
    variants = dialog.route_guides()
    assert variants["titan"]["objective"] == "タイタンへ"
    assert variants["titan"]["mini_navi"]["voice_text"] == "タイタンへ向かいます"
    dialog.close()

    reopened = Act2RouteGuideEditorDialog(
        None,
        "骨の穴",
        "poe2_act2_area11",
        {"objective": "通常本文", "mini_navi": {"voice_text": "通常読み上げ"}},
        variants,
    )
    assert (
        reopened.pattern_editors["titan"]["objective"].toPlainText()
        == "タイタンへ"
    )
    assert (
        reopened.pattern_editors["titan"]["voice_text"].toPlainText()
        == "タイタンへ向かいます"
    )
    reopened.close()


def test_poe2_route_guide_button_opens_editor_for_its_endpoint(monkeypatch, qapp):
    monkeypatch.setenv("POENAVI_POE2_GUIDE_DEV", "1")
    opened = []
    monkeypatch.setattr(
        SettingsDialog,
        "_open_act2_route_guide_editor",
        lambda _self, editor, zone_id: opened.append((editor.text(), zone_id)),
    )
    dialog = SettingsDialog(current_config={"poe_version": POE2})

    dialog.findChild(
        QPushButton, "act2RouteGuideButton_poe2_act2_area11",
    ).click()

    assert opened and opened[0][1] == "poe2_act2_area11"
    dialog.close()


def test_poe2_guide_editor_preserves_zone_level_metadata(monkeypatch, qapp):
    monkeypatch.setenv("POENAVI_POE2_GUIDE_DEV", "1")
    dialog = SettingsDialog(current_config={"poe_version": POE2})
    dialog.guide_data = {
        "poe2_act4_area14": {
            "default": {"objective": "編集前"},
            "flags": {},
            "act2_route_guides": {"onward": {"objective": "分岐本文"}},
            "mini_navi": {"exp_farm": True},
            "league_bonus_reward": {
                "text": "変成のオーブ", "patch": "0.5.4", "status": "reference",
            },
        }
    }

    class FakeGuideEditor:
        primary_flag_key = None

        def __init__(self, *_args, **_kwargs):
            pass

        def exec(self):
            return True

        def get_guide(self):
            return {"objective": "編集後"}

        def get_guide_v2(self):
            return {}

        def get_route_guides(self):
            return {}

    monkeypatch.setattr("src.ui.settings_dialog.GuideEditorDialog", FakeGuideEditor)
    monkeypatch.setattr("src.ui.settings_dialog.save_guide_data", lambda *_args: None)

    dialog._open_guide_editor(QLineEdit("発掘現場"), "poe2_act4_area14")

    entry = dialog.guide_data["poe2_act4_area14"]
    assert entry["default"]["objective"] == "編集後"
    assert entry["mini_navi"] == {"exp_farm": True}
    assert entry["act2_route_guides"] == {
        "onward": {"objective": "分岐本文"},
    }
    assert entry["league_bonus_reward"]["text"] == "変成のオーブ"
    dialog.close()


def test_act2_route_guide_editor_saves_variants_and_preserves_metadata(
    monkeypatch, qapp,
):
    monkeypatch.setenv("POENAVI_POE2_GUIDE_DEV", "1")
    dialog = SettingsDialog(current_config={"poe_version": POE2})
    dialog.guide_data = {
        "poe2_act2_area11": {
            "default": {"objective": "通常本文"},
            "flags": {},
            "league_bonus_reward": {"text": "高貴のオーブ"},
        }
    }

    class FakeRouteEditor:
        def __init__(self, *_args, **_kwargs):
            pass

        def exec(self):
            return True

        def route_guides(self):
            return {
                "keth": {"objective": "ケスへ"},
                "titan": {"objective": "タイタンへ"},
                "onward": {"objective": "先へ"},
            }

    saved = []
    monkeypatch.setattr(
        "src.ui.settings_dialog.Act2RouteGuideEditorDialog", FakeRouteEditor,
    )
    monkeypatch.setattr(
        "src.ui.settings_dialog.save_guide_data",
        lambda data, version: saved.append((data, version)),
    )

    dialog._open_act2_route_guide_editor(
        QLineEdit("骨の穴"), "poe2_act2_area11",
    )

    entry = dialog.guide_data["poe2_act2_area11"]
    assert set(entry["act2_route_guides"]) == {"keth", "titan", "onward"}
    assert entry["league_bonus_reward"]["text"] == "高貴のオーブ"
    assert saved and saved[0][1] == POE2
    dialog.close()


def test_league_bonus_reward_editor_loads_and_returns_text(qapp):
    dialog = LeagueBonusRewardEditorDialog(
        None,
        "発掘現場",
        {"text": "レアアミュレット", "patch": "0.5.4", "status": "reference"},
    )

    assert dialog.reward_edit.text() == "レアアミュレット"
    dialog.reward_edit.setText("  混沌のオーブ  ")
    assert dialog.reward_text() == "混沌のオーブ"
    dialog.close()


def test_poe2_dev_guide_button_opens_editor_for_its_zone(monkeypatch, qapp):
    monkeypatch.setenv("POENAVI_POE2_GUIDE_DEV", "1")
    opened = []
    monkeypatch.setattr(
        SettingsDialog,
        "_open_guide_editor",
        lambda _self, editor, zone_id: opened.append((editor.text(), zone_id)),
    )
    dialog = SettingsDialog(current_config={"poe_version": POE2})
    buttons = [
        button for button in dialog.findChildren(QPushButton)
        if button.objectName().startswith("guideEditButton_")
    ]

    assert buttons
    buttons[0].click()
    assert opened
    assert opened[0][1].startswith("poe2_")
    dialog.close()


def test_poe2_dev_mini_navi_button_opens_editor_for_its_zone(monkeypatch, qapp):
    monkeypatch.setenv("POENAVI_POE2_GUIDE_DEV", "1")
    opened = []
    monkeypatch.setattr(
        SettingsDialog,
        "_open_mini_navi_editor",
        lambda _self, editor, zone_id: opened.append((editor.text(), zone_id)),
    )
    dialog = SettingsDialog(current_config={"poe_version": POE2})
    buttons = [
        button for button in dialog.findChildren(QPushButton)
        if button.objectName().startswith("miniNaviEditButton_")
    ]

    assert buttons
    buttons[0].click()
    assert opened
    assert opened[0][1].startswith("poe2_")
    dialog.close()


def test_settings_hides_poe2_guide_editors_outside_dev_mode(monkeypatch, qapp):
    monkeypatch.delenv("POENAVI_POE2_GUIDE_DEV", raising=False)
    dialog = SettingsDialog(current_config={"poe_version": POE2})

    tooltips = [button.toolTip() for button in dialog.findChildren(QPushButton)]
    texts = [button.text() for button in dialog.findChildren(QPushButton)]
    assert "公式ガイドを編集" not in tooltips
    assert "ガイド編集" not in texts
    assert "詳細版ガイドを編集" not in tooltips
    assert "要約版ガイドを編集" not in tooltips
    assert "みになびを編集" not in tooltips
    assert "固定報酬" not in texts
    dialog.close()


def test_poe2_mini_navi_editor_updates_default_and_flag_sections(monkeypatch, qapp):
    monkeypatch.setenv("POENAVI_POE2_GUIDE_DEV", "1")
    dialog = SettingsDialog(current_config={"poe_version": POE2})
    dialog.guide_data = {
        "poe2_act1_area02": {
            "default": {"objective": "通常"},
            "flags": {"boss_done": {"objective": "ボス後"}},
        }
    }
    captured = {}

    class FakeMiniEditor:
        def __init__(
            self, _parent, _title, sections, *,
            show_direction=True, show_voice_text=False,
        ):
            captured["sections"] = sections
            captured["show_direction"] = show_direction
            captured["show_voice_text"] = show_voice_text

        def exec(self):
            return True

        def apply_to_sections(self):
            for section in captured["sections"]:
                section["guide"]["mini_navi"] = {
                    "text": section["title"],
                }

    monkeypatch.setattr(
        "src.ui.settings_dialog.MiniNaviEditorDialog", FakeMiniEditor,
    )
    monkeypatch.setattr(
        "src.ui.settings_dialog.save_guide_data", lambda *_args: None,
    )

    name_edit = QLineEdit("クリアフェル")
    dialog._open_mini_navi_editor(name_edit, "poe2_act1_area02")

    entry = dialog.guide_data["poe2_act1_area02"]
    assert entry["default"]["mini_navi"]["text"] == "通常時"
    assert entry["flags"]["boss_done"]["mini_navi"]["text"] == "フラグ進行後: boss_done"
    assert len(captured["sections"]) == 2
    assert captured["show_direction"] is False
    assert captured["show_voice_text"] is True
    dialog.close()


def test_settings_shows_only_requested_act10_guide_editor(monkeypatch, qapp):
    monkeypatch.setenv("POENAVI_GUIDE_DEV_ZONE_ID", "act10_area12")

    assert _guide_dev_editor_enabled(POE1, "act10_area12")
    assert not _guide_dev_editor_enabled(POE1, "act10_area5")
    assert not _guide_dev_editor_enabled(POE2, "act10_area12")

    dialog = SettingsDialog(current_config={"poe_version": POE1})
    guide_buttons = [
        button.objectName() for button in dialog.findChildren(QPushButton)
        if button.objectName().startswith("guideEditButton_")
    ]
    mini_navi_buttons = [
        button.objectName() for button in dialog.findChildren(QPushButton)
        if button.objectName().startswith("miniNaviEditButton_")
    ]

    assert guide_buttons == ["guideEditButton_act10_area12"]
    assert mini_navi_buttons == ["miniNaviEditButton_act10_area12"]
    dialog.close()


def test_dev_save_creates_backup_before_overwriting(monkeypatch, tmp_path):
    path = tmp_path / "guide_data.json"
    original = {"act1_area1": {"objective": "before"}}
    updated = {"act1_area1": {"objective": "after"}}
    path.write_text(json.dumps(original), encoding="utf-8")

    monkeypatch.setenv("POENAVI_POE1_GUIDE_DEV", "1")
    monkeypatch.setattr(guide_data, "get_guide_path", lambda version=POE1: str(path))

    guide_data.save_guide_data(updated, POE1)

    backups = list(tmp_path.glob("guide_data.backup-before-guide-edit-*.json"))
    assert len(backups) == 1
    assert json.loads(backups[0].read_text(encoding="utf-8")) == original
    assert json.loads(path.read_text(encoding="utf-8")) == updated


def test_normal_save_does_not_create_dev_backup(monkeypatch, tmp_path):
    path = tmp_path / "guide_data.json"
    path.write_text("{}", encoding="utf-8")
    monkeypatch.delenv("POENAVI_ACT1_GUIDE_DEV", raising=False)
    monkeypatch.setattr(guide_data, "get_guide_path", lambda version=POE1: str(path))

    guide_data.save_guide_data({"saved": True}, POE1)

    assert not list(tmp_path.glob("guide_data.backup-before-guide-edit-*.json"))


def test_poe2_dev_save_creates_backup_before_overwriting(monkeypatch, tmp_path):
    path = tmp_path / "guide_data_poe2.json"
    original = {"poe2_act1_area02": {"default": {"objective": "before"}}}
    updated = {"poe2_act1_area02": {"default": {"objective": "after"}}}
    path.write_text(json.dumps(original), encoding="utf-8")

    monkeypatch.setenv("POENAVI_POE2_GUIDE_DEV", "1")
    monkeypatch.setattr(guide_data, "get_guide_path", lambda version=POE2: str(path))

    guide_data.save_guide_data(updated, POE2)

    backups = list(tmp_path.glob("guide_data_poe2.backup-before-guide-edit-*.json"))
    assert len(backups) == 1
    assert json.loads(backups[0].read_text(encoding="utf-8")) == original


def test_requested_zone_dev_save_creates_backup(monkeypatch, tmp_path):
    path = tmp_path / "guide_data.json"
    original = {"act10_area12": {"objective": "before"}}
    updated = {"act10_area12": {"objective": "after"}}
    path.write_text(json.dumps(original), encoding="utf-8")

    monkeypatch.delenv("POENAVI_ACT1_GUIDE_DEV", raising=False)
    monkeypatch.setenv("POENAVI_GUIDE_DEV_ZONE_ID", "act10_area12")
    monkeypatch.setattr(guide_data, "get_guide_path", lambda version=POE1: str(path))

    guide_data.save_guide_data(updated, POE1)

    backups = list(tmp_path.glob("guide_data.backup-before-guide-edit-*.json"))
    assert len(backups) == 1
    assert json.loads(backups[0].read_text(encoding="utf-8")) == original


def test_poe2_settings_shows_formal_act5_act6_and_hides_empty_draft_groups(monkeypatch, qapp):
    monkeypatch.setenv("POENAVI_POE2_GUIDE_DEV", "1")
    dialog = SettingsDialog(current_config={"poe_version": POE2})

    expected_act5_ids = [f"poe2_act5_area{idx:02d}" for idx in range(1, 19)]
    expected_act6_ids = [f"poe2_act6_area{idx:02d}" for idx in range(1, 10)]
    expected_formal_ids = expected_act5_ids + expected_act6_ids

    assert "Act 5" in dialog.zone_spinboxes
    assert "Act 6" in dialog.zone_spinboxes
    assert [zid for _edit, zid in dialog.zone_spinboxes["Act 5"]] == expected_act5_ids
    assert [zid for _edit, zid in dialog.zone_spinboxes["Act 6"]] == expected_act6_ids

    guide_buttons = {
        w.objectName(): w for w in dialog.findChildren(QPushButton)
        if w.objectName().startswith("guideEditButton_poe2_act")
    }
    mini_buttons = {
        w.objectName(): w for w in dialog.findChildren(QPushButton)
        if w.objectName().startswith("miniNaviEditButton_poe2_act")
    }
    reward_buttons = {
        w.objectName(): w for w in dialog.findChildren(QPushButton)
        if w.objectName().startswith("leagueBonusRewardButton_poe2_act")
    }
    for zid in expected_formal_ids:
        assert f"guideEditButton_{zid}" in guide_buttons
        assert f"miniNaviEditButton_{zid}" in mini_buttons
        assert f"leagueBonusRewardButton_{zid}" in reward_buttons

    # Now-empty draft-slot groups are hidden
    assert dialog.findChild(QGroupBox, "poe2DraftAct5Group") is None
    assert dialog.findChild(QGroupBox, "poe2DraftAct6Group") is None
    assert not [
        w for w in dialog.findChildren(QLineEdit)
        if w.objectName().startswith("draftNameEdit_poe2_draft_")
    ]
    assert not [
        w for w in dialog.findChildren(QPushButton)
        if w.objectName().startswith("guideEditButton_poe2_draft_")
        or w.objectName().startswith("miniNaviEditButton_poe2_draft_")
        or w.objectName().startswith("draftPreviewButton_poe2_draft_")
    ]
    dialog.close()


def test_poe2_non_empty_draft_slots_still_render_and_stay_isolated_from_zone_master(
    monkeypatch, qapp, tmp_path,
):
    guide_path = tmp_path / "guide_data_poe2.json"
    guide_path.write_text(
        json.dumps(
            {
                "poe2_draft_act5_slot01": {
                    "draft": {
                        "is_draft": True,
                        "act": 5,
                        "slot": 1,
                        "provisional_name": "仮残存スロット",
                    },
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("POENAVI_POE2_GUIDE_DEV", "1")
    monkeypatch.setattr(guide_data, "get_guide_path", lambda version=POE2: str(guide_path))
    dialog = SettingsDialog(current_config={"poe_version": POE2})

    assert dialog.findChild(QGroupBox, "poe2DraftAct5Group") is not None
    assert dialog.findChild(QGroupBox, "poe2DraftAct6Group") is None
    assert dialog.poe2_draft_name_edits["poe2_draft_act5_slot01"].text() == "仮残存スロット"

    zone_ids_in_spinboxes = {
        zid
        for widgets in dialog.zone_spinboxes.values()
        for _edit, zid in widgets
    }
    assert not any(zid.startswith("poe2_draft_") for zid in zone_ids_in_spinboxes)
    dialog.close()


@pytest.mark.parametrize(
    "poe_version,env_val",
    [
        (POE2, None),
        (POE1, "1"),
    ],
)
def test_poe2_draft_slots_hidden_when_disabled_or_poe1(monkeypatch, qapp, poe_version, env_val):
    if env_val is not None:
        monkeypatch.setenv("POENAVI_POE2_GUIDE_DEV", env_val)
    dialog = SettingsDialog(current_config={"poe_version": poe_version})

    assert not [
        w for w in dialog.findChildren(QLineEdit)
        if w.objectName().startswith("draftNameEdit_poe2_draft_")
    ]
    assert not [
        w for w in dialog.findChildren(QPushButton)
        if w.objectName().startswith("draftPreviewButton_poe2_draft_")
    ]
    dialog.close()


def test_poe2_draft_persistence_pruning_and_schema_preservation():
    data = {}
    slot_id = "poe2_draft_act5_slot03"

    # Untouched blank does not persist
    assert not guide_data.upsert_poe2_draft_entry(data, slot_id, "")
    assert slot_id not in data

    # Setting provisional name creates sparse entry with metadata
    assert guide_data.upsert_poe2_draft_entry(data, slot_id, "  仮エリアA  ")
    assert data[slot_id] == {
        "draft": {
            "is_draft": True,
            "act": 5,
            "slot": 3,
            "provisional_name": "仮エリアA",
        },
    }

    # Unchanged update returns False
    assert not guide_data.upsert_poe2_draft_entry(data, slot_id, "仮エリアA")

    # Preserve guide when name clears
    data[slot_id]["default"] = {"objective": "ボスを倒す"}
    data[slot_id]["flags"] = {"flag_a": {"objective": "フラグ目標"}}
    assert guide_data.upsert_poe2_draft_entry(data, slot_id, "")
    assert data[slot_id]["draft"]["provisional_name"] == ""
    assert data[slot_id]["draft"]["is_draft"] is True
    assert data[slot_id]["draft"]["act"] == 5
    assert data[slot_id]["draft"]["slot"] == 3
    assert data[slot_id]["default"] == {"objective": "ボスを倒す"}
    assert data[slot_id]["flags"] == {"flag_a": {"objective": "フラグ目標"}}

    # Preserve name when guide clears
    assert guide_data.upsert_poe2_draft_entry(data, slot_id, "仮エリアB")
    data[slot_id]["default"] = {"objective": ""}
    data[slot_id]["flags"] = {}
    assert not guide_data.upsert_poe2_draft_entry(data, slot_id, "仮エリアB")
    assert data[slot_id]["draft"]["provisional_name"] == "仮エリアB"

    # Clearing blank-only removes entry
    assert guide_data.upsert_poe2_draft_entry(data, slot_id, "")
    assert slot_id not in data


def test_poe2_draft_slot_id_rejects_out_of_range_values():
    assert guide_data.poe2_draft_slot_count(5) == 19
    assert guide_data.poe2_draft_slot_count(6) == 15
    assert guide_data.poe2_draft_slot_id(5, 19) == "poe2_draft_act5_slot19"
    assert guide_data.poe2_draft_slot_id(6, 15) == "poe2_draft_act6_slot15"
    assert guide_data.parse_poe2_draft_slot_id("poe2_draft_act5_slot19") == (5, 19)
    assert guide_data.parse_poe2_draft_slot_id("poe2_draft_act6_slot15") == (6, 15)
    assert guide_data.parse_poe2_draft_slot_id("poe2_draft_act5_slot20") is None
    assert guide_data.parse_poe2_draft_slot_id("poe2_draft_act6_slot16") is None

    with pytest.raises(ValueError):
        guide_data.poe2_draft_slot_id(4, 1)
    with pytest.raises(ValueError):
        guide_data.poe2_draft_slot_id(5, 0)
    with pytest.raises(ValueError):
        guide_data.poe2_draft_slot_id(5, 20)
    with pytest.raises(ValueError):
        guide_data.poe2_draft_slot_id(6, 0)
    with pytest.raises(ValueError):
        guide_data.poe2_draft_slot_id(6, 16)


def test_poe2_draft_visits_only_content_is_not_pruned_and_preserves_metadata():
    slot_id = "poe2_draft_act5_slot08"
    data = {
        slot_id: {
            "draft": {
                "is_draft": True,
                "act": 5,
                "slot": 8,
                "provisional_name": "聖なる墓地",
            },
            "visits": {
                "2": {
                    "mini_navi": {
                        "voice_text": "2回目の読み上げ",
                    },
                },
            },
        },
    }

    assert guide_data.upsert_poe2_draft_entry(data, slot_id, "")
    assert slot_id in data
    assert data[slot_id]["draft"] == {
        "is_draft": True,
        "act": 5,
        "slot": 8,
        "provisional_name": "",
    }
    assert data[slot_id]["visits"]["2"]["mini_navi"]["voice_text"] == "2回目の読み上げ"
    assert guide_data.get_zone_guide(data, slot_id, visit=2)["mini_navi"]["voice_text"] == "2回目の読み上げ"

    # Clearing both provisional name and all visit content prunes the entry
    data[slot_id]["visits"] = {}
    assert guide_data.upsert_poe2_draft_entry(data, slot_id, "")
    assert slot_id not in data


@pytest.mark.parametrize(
    "slot_id,slot_num,zone_name",
    [
        ("poe2_draft_act5_slot08", 8, "聖なる墓地"),
        ("poe2_draft_act5_slot11", 11, "堕ちたる屋敷"),
    ],
)
def test_poe2_draft_second_visit_guide_editor_labels_and_save_path(
    monkeypatch, qapp, slot_id, slot_num, zone_name,
):
    monkeypatch.setenv("POENAVI_POE2_GUIDE_DEV", "1")

    editor_dialog = GuideEditorDialog(
        None,
        zone_name,
        {"objective": "1回目目標", "mini_navi": {"text": "1回目みに", "voice_text": "1回目音声"}},
        guide_v2={"objective": "", "mini_navi": {"text": "2回目みに", "voice_text": "2回目音声"}},
        zone_id=slot_id,
    )
    assert editor_dialog.is_poe2_second_visit is True
    assert editor_dialog.primary_flag_key == ""
    assert "2回目" in editor_dialog.v2_toggle_btn.text()
    assert "フラグ" not in editor_dialog.v2_toggle_btn.text()
    editor_dialog.v2_objective_edit.setPlainText("2回目目標")
    assert editor_dialog.get_guide()["mini_navi"] == {"text": "1回目みに", "voice_text": "1回目音声"}
    assert editor_dialog.get_guide_v2()["objective"] == "2回目目標"
    assert editor_dialog.get_guide_v2()["mini_navi"] == {"text": "2回目みに", "voice_text": "2回目音声"}
    editor_dialog.close()

    dialog = SettingsDialog(current_config={"poe_version": POE2})
    dialog.guide_data = {
        slot_id: {
            "draft": {
                "is_draft": True,
                "act": 5,
                "slot": slot_num,
                "provisional_name": zone_name,
            },
            "visits": {
                "1": {
                    "objective": "1回目旧目標",
                    "mini_navi": {"text": "1回目みに", "voice_text": "1回目音声"},
                },
            },
        },
    }

    class FakeSecondVisitGuideEditor:
        primary_flag_key = ""

        def __init__(self, _parent, _display_name, base_guide, v2_guide, **kwargs):
            self._base_guide = base_guide
            self._v2_guide = v2_guide
            self._zone_id = kwargs.get("zone_id")

        def exec(self):
            return True

        def get_guide(self):
            return {
                "objective": "1回目新目標",
                "layout": "",
                "tips": "",
                "mini_navi": self._base_guide.get("mini_navi"),
            }

        def get_guide_v2(self):
            return {
                "objective": "2回目新目標",
                "layout": "2回目レイアウト",
                "tips": "2回目Tips",
            }

        def get_route_guides(self):
            return {}

    monkeypatch.setattr(
        "src.ui.settings_dialog.GuideEditorDialog", FakeSecondVisitGuideEditor,
    )
    monkeypatch.setattr(
        "src.ui.settings_dialog.save_guide_data", lambda *_args: None,
    )

    dialog._open_guide_editor(QLineEdit(zone_name), slot_id)

    entry = dialog.guide_data[slot_id]
    assert entry["draft"] == {
        "is_draft": True,
        "act": 5,
        "slot": slot_num,
        "provisional_name": zone_name,
    }
    assert "flags" not in entry
    assert "default" not in entry
    assert entry["visits"]["1"]["objective"] == "1回目新目標"
    assert entry["visits"]["1"]["mini_navi"] == {"text": "1回目みに", "voice_text": "1回目音声"}
    assert entry["visits"]["2"] == {
        "objective": "2回目新目標",
        "layout": "2回目レイアウト",
        "tips": "2回目Tips",
    }
    assert guide_data.get_zone_guide(dialog.guide_data, slot_id, visit=1)["objective"] == "1回目新目標"
    assert guide_data.get_zone_guide(dialog.guide_data, slot_id, visit=2)["objective"] == "2回目新目標"
    dialog.close()


@pytest.mark.parametrize(
    "slot_id,slot_num,zone_name",
    [
        ("poe2_draft_act5_slot08", 8, "聖なる墓地"),
        ("poe2_draft_act5_slot11", 11, "堕ちたる屋敷"),
    ],
)
def test_poe2_draft_second_visit_mini_navi_editor_labels_and_save_path(
    monkeypatch, qapp, slot_id, slot_num, zone_name,
):
    monkeypatch.setenv("POENAVI_POE2_GUIDE_DEV", "1")
    dialog = SettingsDialog(current_config={"poe_version": POE2})
    dialog.guide_data = {
        slot_id: {
            "draft": {
                "is_draft": True,
                "act": 5,
                "slot": slot_num,
                "provisional_name": zone_name,
            },
            "visits": {
                "1": {
                    "objective": "1回目目標",
                    "mini_navi": {"text": "1回目旧みに"},
                },
            },
        },
    }
    captured = {}

    class FakeSecondVisitMiniEditor:
        def __init__(
            self, _parent, title, sections, *,
            show_direction=True, show_voice_text=False,
        ):
            captured["title"] = title
            captured["sections"] = sections
            captured["show_direction"] = show_direction
            captured["show_voice_text"] = show_voice_text

        def exec(self):
            return True

        def apply_to_sections(self):
            captured["sections"][0]["guide"]["mini_navi"] = {
                "text": "1回目新みに",
                "voice_text": "1回目読み上げ",
            }
            captured["sections"][1]["guide"]["mini_navi"] = {
                "text": "2回目新みに",
                "voice_text": "2回目読み上げ",
            }

    monkeypatch.setattr(
        "src.ui.settings_dialog.MiniNaviEditorDialog", FakeSecondVisitMiniEditor,
    )
    monkeypatch.setattr(
        "src.ui.settings_dialog.save_guide_data", lambda *_args: None,
    )

    dialog._open_mini_navi_editor(QLineEdit(zone_name), slot_id)

    assert [section["title"] for section in captured["sections"]] == ["1回目", "2回目"]
    assert captured["show_direction"] is False
    assert captured["show_voice_text"] is True

    entry = dialog.guide_data[slot_id]
    assert entry["draft"] == {
        "is_draft": True,
        "act": 5,
        "slot": slot_num,
        "provisional_name": zone_name,
    }
    assert "flags" not in entry
    assert "default" not in entry
    assert entry["visits"]["1"] == {
        "objective": "1回目目標",
        "mini_navi": {
            "text": "1回目新みに",
            "voice_text": "1回目読み上げ",
        },
    }
    assert entry["visits"]["2"] == {
        "mini_navi": {
            "text": "2回目新みに",
            "voice_text": "2回目読み上げ",
        },
    }
    dialog.close()


def test_blank_poe2_draft_mini_navi_uses_structured_schema(monkeypatch, qapp):
    monkeypatch.setenv("POENAVI_POE2_GUIDE_DEV", "1")
    dialog = SettingsDialog(current_config={"poe_version": POE2})
    dialog.guide_data = {}
    captured = {}

    class FakeMiniEditor:
        def __init__(
            self, _parent, title, sections, *,
            show_direction=True, show_voice_text=False,
        ):
            captured["title"] = title
            captured["sections"] = sections
            captured["show_direction"] = show_direction
            captured["show_voice_text"] = show_voice_text

        def exec(self):
            return True

        def apply_to_sections(self):
            captured["sections"][0]["guide"]["mini_navi"] = {
                "text": "下書きみになび",
            }

    monkeypatch.setattr(
        "src.ui.settings_dialog.MiniNaviEditorDialog", FakeMiniEditor,
    )
    monkeypatch.setattr(
        "src.ui.settings_dialog.save_guide_data", lambda *_args: None,
    )

    slot_id = "poe2_draft_act5_slot01"
    dialog._open_mini_navi_editor(QLineEdit(""), slot_id)

    assert captured["title"] == f"Act 5 下書き 01 ({slot_id})"
    assert captured["show_direction"] is False
    assert captured["show_voice_text"] is True
    assert dialog.guide_data[slot_id] == {
        "draft": {
            "is_draft": True,
            "act": 5,
            "slot": 1,
            "provisional_name": "",
        },
        "default": {
            "mini_navi": {"text": "下書きみになび"},
        },
        "flags": {},
    }
    dialog.close()


@pytest.mark.parametrize(
    "zone_id,zone_name",
    [
        ("poe2_act5_area05", "パトロンプラザ"),
        ("poe2_act5_area08", "聖なる墓地"),
        ("poe2_act5_area11", "堕ちたる屋敷"),
    ],
)
def test_poe2_formal_second_visit_editors_save_without_draft_metadata(
    monkeypatch, qapp, zone_id, zone_name,
):
    monkeypatch.setenv("POENAVI_POE2_GUIDE_DEV", "1")
    assert guide_data.is_poe2_second_visit_zone(zone_id) is True

    editor_dialog = GuideEditorDialog(
        None,
        zone_name,
        {"objective": "1回目目標", "mini_navi": {"text": "1回目みに"}},
        guide_v2={"objective": "2回目目標", "mini_navi": {"text": "2回目みに"}},
        zone_id=zone_id,
    )
    assert editor_dialog.is_poe2_second_visit is True
    assert editor_dialog.primary_flag_key == ""
    assert "2回目" in editor_dialog.v2_toggle_btn.text()
    assert "フラグ" not in editor_dialog.v2_toggle_btn.text()
    editor_dialog.close()

    dialog = SettingsDialog(current_config={"poe_version": POE2})
    dialog.guide_data = {
        zone_id: {
            "visits": {
                "1": {"objective": "1回目旧", "mini_navi": {"text": "1回目旧みに"}},
                "2": {"objective": "2回目旧", "mini_navi": {"text": "2回目旧みに"}},
            },
        },
    }

    class FakeFormalGuideEditor:
        primary_flag_key = ""

        def __init__(self, _parent, _display_name, base_guide, v2_guide, **kwargs):
            self._base_guide = base_guide
            self._v2_guide = v2_guide

        def exec(self):
            return True

        def get_guide(self):
            return {
                "objective": "1回目新",
                "layout": "",
                "tips": "",
                "mini_navi": self._base_guide.get("mini_navi"),
            }

        def get_guide_v2(self):
            return {
                "objective": "2回目新",
                "layout": "",
                "tips": "",
                "mini_navi": self._v2_guide.get("mini_navi"),
            }

        def get_route_guides(self):
            return {}

    monkeypatch.setattr("src.ui.settings_dialog.GuideEditorDialog", FakeFormalGuideEditor)
    monkeypatch.setattr("src.ui.settings_dialog.save_guide_data", lambda *_args: None)
    dialog._open_guide_editor(QLineEdit(zone_name), zone_id)

    entry = dialog.guide_data[zone_id]
    assert "draft" not in entry
    assert "default" not in entry
    assert "flags" not in entry
    assert entry["visits"]["1"]["objective"] == "1回目新"
    assert entry["visits"]["2"]["objective"] == "2回目新"

    captured = {}

    class FakeFormalMiniEditor:
        def __init__(
            self, _parent, title, sections, *,
            show_direction=True, show_voice_text=False,
        ):
            captured["sections"] = sections
            captured["show_direction"] = show_direction
            captured["show_voice_text"] = show_voice_text

        def exec(self):
            return True

        def apply_to_sections(self):
            captured["sections"][0]["guide"]["mini_navi"] = {"text": "1回目新みに"}
            captured["sections"][1]["guide"]["mini_navi"] = {"text": "2回目新みに"}

    monkeypatch.setattr("src.ui.settings_dialog.MiniNaviEditorDialog", FakeFormalMiniEditor)
    dialog._open_mini_navi_editor(QLineEdit(zone_name), zone_id)

    assert [s["title"] for s in captured["sections"]] == ["1回目", "2回目"]
    assert captured["show_direction"] is False
    assert captured["show_voice_text"] is True
    assert "draft" not in dialog.guide_data[zone_id]
    assert dialog.guide_data[zone_id]["visits"]["1"]["mini_navi"] == {"text": "1回目新みに"}
    assert dialog.guide_data[zone_id]["visits"]["2"]["mini_navi"] == {"text": "2回目新みに"}
    dialog.close()


def test_poe2_draft_unchanged_focus_out_does_not_save_and_flushes(monkeypatch, qapp, tmp_path):
    guide_path = tmp_path / "guide_data_poe2.json"
    guide_path.write_text(
        json.dumps(
            {
                "poe2_draft_act5_slot01": {
                    "draft": {
                        "is_draft": True,
                        "act": 5,
                        "slot": 1,
                        "provisional_name": "初期Act5",
                    },
                },
                "poe2_draft_act6_slot02": {
                    "draft": {
                        "is_draft": True,
                        "act": 6,
                        "slot": 2,
                        "provisional_name": "初期Act6",
                    },
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("POENAVI_POE2_GUIDE_DEV", "1")
    monkeypatch.setattr(guide_data, "get_guide_path", lambda version=POE2: str(guide_path))

    save_calls = []
    orig_save = guide_data.save_guide_data

    def tracking_save(data, poe_version=POE1):
        save_calls.append(poe_version)
        return orig_save(data, poe_version)

    monkeypatch.setattr("src.ui.settings_dialog.save_guide_data", tracking_save)

    preview_calls = []
    dialog = SettingsDialog(
        current_config={"poe_version": POE2},
        guide_preview_callback=lambda gid, label: preview_calls.append((gid, label)),
    )

    slot5 = "poe2_draft_act5_slot01"
    slot6 = "poe2_draft_act6_slot02"
    edit5 = dialog.poe2_draft_name_edits[slot5]
    edit6 = dialog.poe2_draft_name_edits[slot6]

    # Unchanged focus-out does not save
    dialog._on_draft_name_editing_finished(slot5, edit5)
    assert save_calls == []

    # Pending name flushed on preview
    edit5.setText("仮Act5")
    preview_btn = dialog.findChild(QPushButton, f"draftPreviewButton_{slot5}")
    preview_btn.click()
    assert len(save_calls) == 1
    assert preview_calls == [(slot5, "仮Act5（下書きプレビュー）")]

    # Pending name flushed on version switch
    edit6.setText("仮Act6")
    dialog._on_poe_version_changed(POE1, True)
    assert len(save_calls) == 2
    saved = json.loads(guide_path.read_text(encoding="utf-8"))
    assert saved[slot5]["draft"]["provisional_name"] == "仮Act5"
    assert saved[slot6]["draft"]["provisional_name"] == "仮Act6"
    dialog.close()

    reopened = SettingsDialog(current_config={"poe_version": POE2})
    assert reopened.poe2_draft_name_edits[slot5].text() == "仮Act5"
    assert reopened.poe2_draft_name_edits[slot6].text() == "仮Act6"
    reopened.close()
