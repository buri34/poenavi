import json
from pathlib import Path

from src.utils.guide_data import (
    format_guide_html,
    get_mini_navi_content,
    get_zone_guide,
    set_zone_league_bonus_reward,
)
from src.utils.voicevox_tts import guide_to_speech_text


def test_objective_heading_can_be_overridden_without_changing_default():
    guide = {"objective": "<span style='color:#ff6666'>重要</span>な心得"}

    special_html = format_guide_html(
        guide,
        objective_title="Act攻略の心得",
    )
    normal_html = format_guide_html(guide)

    assert "📋 Act攻略の心得" in special_html
    assert "<span style='color:#ff6666'>重要</span>な心得" in special_html
    assert "📋 目標" in normal_html
    assert "Act攻略の心得" not in normal_html


def test_poe2_source_contains_58_reference_rewards():
    data = json.loads(Path("guide_data_poe2.json").read_text(encoding="utf-8"))
    rewards = {
        zone_id: entry["league_bonus_reward"]
        for zone_id, entry in data.items()
        if isinstance(entry, dict) and "league_bonus_reward" in entry
    }

    assert len(rewards) == 58
    assert all(zone_id.startswith("poe2_") for zone_id in rewards)
    assert all(reward["text"].strip() for reward in rewards.values())
    assert all(reward["patch"] == "0.5.4" for reward in rewards.values())
    assert all(reward["status"] == "reference" for reward in rewards.values())
    assert rewards["poe2_act1_area02"]["text"] == "変成のオーブ"


def test_reward_is_inherited_by_default_and_flag_guides():
    data = {
        "poe2_act1_area02": {
            "default": {
                "objective": "通常",
                "mini_navi": {"text": "通常案内", "voice_text": "通常読み上げ"},
            },
            "flags": {
                "done": {
                    "objective": "進行後",
                    "mini_navi": {"text": "進行後案内", "voice_text": "進行後読み上げ"},
                }
            },
            "league_bonus_reward": {
                "text": "増強のオーブ",
                "patch": "0.5.4",
                "status": "reference",
            },
        }
    }

    default = get_zone_guide(data, "poe2_act1_area02")
    flagged = get_zone_guide(data, "poe2_act1_area02", active_flags={"done"})

    assert default["league_bonus_reward"]["text"] == "増強のオーブ"
    assert flagged["league_bonus_reward"]["text"] == "増強のオーブ"
    assert get_mini_navi_content(flagged)["league_bonus_reward"]["text"] == "増強のオーブ"
    assert guide_to_speech_text(flagged) == "進行後読み上げ"


def test_main_guide_places_reward_before_tips_and_escapes_text():
    rendered = format_guide_html({
        "objective": "目標",
        "layout": "地形",
        "league_bonus_reward": {"text": "通貨<script>alert(1)</script>"},
        "tips": "注意",
    })

    assert rendered.index("🗺️ レイアウト情報") < rendered.index("リーグ固定報酬（0.5参考）")
    assert rendered.index("リーグ固定報酬（0.5参考）") < rendered.index("💡 Tips / 注意点")
    assert "<script>" not in rendered
    assert "&lt;script&gt;" in rendered


def test_reward_editor_update_preserves_other_zone_metadata_and_can_clear():
    data = {
        "poe2_act4_area14": {
            "default": {"objective": "発掘現場"},
            "flags": {"done": {"objective": "完了後"}},
            "mini_navi": {"exp_farm": True},
        }
    }

    set_zone_league_bonus_reward(data, "poe2_act4_area14", "  混沌のオーブ  ")
    entry = data["poe2_act4_area14"]
    assert entry["league_bonus_reward"] == {
        "text": "混沌のオーブ",
        "patch": "0.5.4",
        "status": "reference",
    }
    assert entry["mini_navi"] == {"exp_farm": True}
    assert entry["flags"]["done"]["objective"] == "完了後"

    set_zone_league_bonus_reward(data, "poe2_act4_area14", " ")
    assert "league_bonus_reward" not in entry
    assert entry["mini_navi"] == {"exp_farm": True}


def test_absent_reward_does_not_change_mini_navi_or_guide():
    guide = {"objective": "先へ進む", "mini_navi": {"text": "先へ進む"}}

    assert "league_bonus_reward" not in get_mini_navi_content(guide)
    assert "リーグ固定報酬" not in format_guide_html(guide)
