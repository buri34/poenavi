from src.utils.guide_data import (
    get_act2_route_guides_for_edit,
    get_zone_guide,
    set_act2_route_guides_for_edit,
)


def test_route_guide_partially_overrides_base_and_preserves_zone_metadata():
    data = {
        "poe2_act2_area11": {
            "default": {
                "objective": "通常本文",
                "layout": "共通レイアウト",
                "tips": "共通Tips",
                "summary": "通常要約",
                "mini_navi": {
                    "text": "通常みにナビ",
                    "voice_text": "通常読み上げ",
                    "exp_farm": True,
                },
            },
            "flags": {},
            "act2_route_guides": {
                "titan": {
                    "objective": "タイタンへ向かう本文",
                    "mini_navi": {
                        "text": "タイタンへ向かうみにナビ",
                        "voice_text": "タイタンへ向かう読み上げ",
                    },
                }
            },
            "league_bonus_reward": {
                "text": "高貴のオーブ",
                "patch": "0.5.4",
                "status": "reference",
            },
        }
    }

    guide = get_zone_guide(
        data,
        "poe2_act2_area11",
        act2_next_route="titan",
    )

    assert guide["objective"] == "タイタンへ向かう本文"
    assert guide["layout"] == "共通レイアウト"
    assert guide["tips"] == "共通Tips"
    assert guide["summary"] == "通常要約"
    assert guide["mini_navi"] == {
        "text": "タイタンへ向かうみにナビ",
        "voice_text": "タイタンへ向かう読み上げ",
        "exp_farm": True,
    }
    assert guide["league_bonus_reward"]["text"] == "高貴のオーブ"


def test_missing_route_pattern_falls_back_to_base_guide():
    data = {
        "poe2_act2_area08": {
            "default": {
                "objective": "通常本文",
                "mini_navi": {"text": "通常みにナビ"},
            },
            "flags": {},
            "act2_route_guides": {},
        }
    }

    guide = get_zone_guide(
        data,
        "poe2_act2_area08",
        act2_next_route="mastodon",
    )

    assert guide["objective"] == "通常本文"
    assert guide["mini_navi"]["text"] == "通常みにナビ"


def test_route_guide_edit_helpers_preserve_unrelated_zone_metadata():
    data = {
        "poe2_act2_area14": {
            "default": {"objective": "通常本文"},
            "flags": {},
            "league_bonus_reward": {"text": "可能性のシャード"},
        }
    }
    variants = {
        "mastodon": {
            "objective": "マストドンへ",
            "mini_navi": {"text": "マストドンへ", "voice_text": "読む"},
        },
        "keth": {"objective": "ケスへ"},
        "onward": {"objective": "先へ"},
    }

    set_act2_route_guides_for_edit(data, "poe2_act2_area14", variants)

    assert get_act2_route_guides_for_edit(data, "poe2_act2_area14") == variants
    assert data["poe2_act2_area14"]["default"]["objective"] == "通常本文"
    assert data["poe2_act2_area14"]["league_bonus_reward"]["text"] == "可能性のシャード"
