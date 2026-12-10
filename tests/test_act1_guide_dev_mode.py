import json
from pathlib import Path

import pytest
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication, QLineEdit, QPushButton, QTextEdit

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
