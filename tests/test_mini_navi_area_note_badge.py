import unittest

try:
    from PySide6.QtWidgets import QApplication
    from src.ui.main_window import MiniNaviOverlay
except ModuleNotFoundError as exc:  # pragma: no cover - local dev without GUI deps
    QApplication = None
    MiniNaviOverlay = None
    IMPORT_ERROR = exc
else:
    IMPORT_ERROR = None


@unittest.skipIf(MiniNaviOverlay is None, f"GUI dependencies unavailable: {IMPORT_ERROR}")
class MiniNaviAreaNoteBadgeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make_overlay(self):
        overlay = MiniNaviOverlay(None)
        overlay.config = lambda: {
            **MiniNaviOverlay.DEFAULT_CONFIG,
            "enabled": True,
            "fade_enabled": False,
        }
        return overlay

    def test_badge_is_visible_when_current_area_has_note(self):
        overlay = self.make_overlay()
        overlay.update_content(
            {"text": "みになび本文", "direction": "none"},
            zone_id="act1_area1",
            has_area_note=True,
        )

        self.assertTrue(overlay.area_note_badge.isVisible())
        self.assertEqual(overlay.area_note_badge.text(), "エリアメモあり")
        self.assertEqual(overlay.metadata_row_widget.height(), 22)
        self.assertIn("padding-right: 54px", overlay.area_note_badge.styleSheet())
        overlay.close()

    def test_badge_is_hidden_when_current_area_has_no_note(self):
        overlay = self.make_overlay()
        overlay.update_content(
            {"text": "みになび本文", "direction": "none"},
            zone_id="act1_area1",
            has_area_note=False,
        )

        self.assertFalse(overlay.area_note_badge.isVisible())
        overlay.close()

    def test_poe1_exp_farm_uses_compact_plain_label(self):
        overlay = self.make_overlay()
        overlay.update_content(
            {"text": "みになび本文", "direction": "nw", "exp_farm": True},
            exp_guide={"text": "info"},
            zone_id="act2_area1",
        )

        self.assertTrue(overlay.exp_farm_badge.isVisible())
        self.assertEqual(overlay.exp_farm_badge.text(), "★ EXP稼ぎ")
        self.assertEqual(overlay.exp_farm_badge.height(), 17)
        self.assertIn("border: none", overlay.exp_farm_badge.styleSheet())
        overlay.close()

    def test_poe2_exp_farm_uses_framed_badge(self):
        overlay = self.make_overlay()
        overlay.update_content(
            {"text": "みになび本文", "direction": "none", "exp_farm": True},
            exp_guide={"text": "info"},
            zone_id="poe2_act2_area13",
        )

        self.assertTrue(overlay.exp_farm_badge.isVisible())
        self.assertEqual(overlay.exp_farm_badge.height(), 22)
        self.assertIn("border: 1px solid #ffd54f", overlay.exp_farm_badge.styleSheet())
        self.assertIn("background: rgba(98, 67, 0, 220)", overlay.exp_farm_badge.styleSheet())
        overlay.close()

    def test_exp_farm_badge_is_hidden_without_flag_and_in_compact_mode(self):
        overlay = self.make_overlay()
        overlay.update_content(
            {"text": "みになび本文", "direction": "none"},
            zone_id="poe2_act2_area13",
        )
        self.assertFalse(overlay.exp_farm_badge.isVisible())
        overlay.close()

        compact = self.make_overlay()
        compact.config = lambda: {
            **MiniNaviOverlay.DEFAULT_CONFIG,
            "enabled": True,
            "fade_enabled": False,
            "display_mode": "compact",
        }
        compact.update_content(
            {"text": "みになび本文", "direction": "none", "exp_farm": True},
            zone_id="poe2_act2_area13",
        )
        self.assertFalse(compact.exp_farm_badge.isVisible())
        compact.close()

    def test_league_reward_matches_control_height_without_shrinking_body(self):
        overlay = self.make_overlay()
        overlay.update_content(
            {
                "text": "1行目\n2行目\n3行目\n4行目",
                "direction": "none",
                "exp_farm": True,
                "league_bonus_reward": {
                    "text": "とても長い固定報酬名を表示幅に合わせて省略するためのテスト",
                },
            },
            exp_guide={"player_level": 40, "enemy_level": 41, "status": "適正"},
            zone_id="poe2_act4_area14",
            has_area_note=True,
        )

        self.assertTrue(overlay.league_reward_badge.isVisible())
        self.assertTrue(overlay.area_note_badge.isVisible())
        self.assertTrue(overlay.metadata_row_widget.isVisible())
        self.assertEqual(overlay.league_reward_badge.height(), 28)
        self.assertEqual(overlay.metadata_row_widget.height(), 28)
        self.assertEqual(overlay.height(), 136)
        self.assertEqual(overlay.text_label.height(), 95)
        self.assertIn("border: 1px solid #57c98b", overlay.league_reward_badge.styleSheet())
        self.assertIn("リーグ固定報酬（0.5参考）", overlay.league_reward_badge.toolTip())
        overlay.close()

    def test_league_reward_is_hidden_when_absent_muted_or_compact(self):
        overlay = self.make_overlay()
        overlay.update_content(
            {"text": "本文", "direction": "none"},
            zone_id="poe2_act1_area02",
        )
        self.assertFalse(overlay.league_reward_badge.isVisible())
        overlay.close()

        compact = self.make_overlay()
        compact.config = lambda: {
            **MiniNaviOverlay.DEFAULT_CONFIG,
            "enabled": True,
            "fade_enabled": False,
            "display_mode": "compact",
        }
        compact.update_content(
            {
                "text": "本文",
                "direction": "none",
                "league_bonus_reward": {"text": "変成のオーブ"},
            },
            zone_id="poe2_act1_area02",
        )
        self.assertFalse(compact.league_reward_badge.isVisible())
        compact.close()


if __name__ == "__main__":
    unittest.main()
