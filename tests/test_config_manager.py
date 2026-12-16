import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.utils.config_manager import ConfigManager


def write_default_config(app_dir: Path, overrides=None):
    config = {
        "schemaVersion": ConfigManager.CURRENT_SCHEMA_VERSION,
        "hotkeys": {
            "start_stop": "F1",
            "reset": "F2",
            "lap": "F3",
            "undo_lap": "none",
            "exit": "F4",
            "logout": "F5",
            "click_through": "F6",
            "hideout": "F11",
            "monastery": "F12",
            "search_string_test": "none",
        },
        "poe_version": "poe1",
        "poe_version_mode": "ask",
        "text_color": "#e9ffbd",
        "topmost_mode": "always",
        "notified_update_version": "",
    }
    if overrides:
        for key, value in overrides.items():
            if isinstance(config.get(key), dict) and isinstance(value, dict):
                config[key].update(value)
            else:
                config[key] = value
    (app_dir / ConfigManager.DEFAULT_CONFIG_FILE).write_text(
        json.dumps(config), encoding="utf-8"
    )
    return config


class ConfigManagerTest(unittest.TestCase):
    def test_default_config_uses_auto_exchange_rate_display_rows(self):
        default = json.loads(
            (Path(__file__).parents[1] / "default_config.json").read_text(
                encoding="utf-8"
            )
        )

        self.assertEqual(
            default["poetore"]["exchange_rate_display_rows"], "auto"
        )

    def test_schema_v23_preserves_legacy_topmost_on_as_always(self):
        migrated = ConfigManager._migrate_config({
            "schemaVersion": 22,
            "always_on_top": True,
        })

        self.assertEqual(migrated["topmost_mode"], "always")
        self.assertNotIn("always_on_top", migrated)

    def test_schema_v23_preserves_legacy_topmost_off_as_never(self):
        migrated = ConfigManager._migrate_config({
            "schemaVersion": 22,
            "always_on_top": False,
        })

        self.assertEqual(migrated["topmost_mode"], "never")
        self.assertNotIn("always_on_top", migrated)

    def test_schema_v19_adds_distinct_exchange_rate_defaults(self):
        migrated = ConfigManager._migrate_config({"schemaVersion": 18})

        assert migrated["schemaVersion"] == ConfigManager.CURRENT_SCHEMA_VERSION
        assert migrated["poetore"]["exchange_rate_pairs"] == {
            "poe1": [{
                "left_item_id": "Metadata/Items/Currency/CurrencyModValues",
                "right_item_id": "Metadata/Items/Currency/CurrencyRerollRare",
            }],
            "poe2": [{
                "left_item_id": "Metadata/Items/Currency/CurrencyModValues",
                "right_item_id": "Metadata/Items/Currency/CurrencyAddModToRare",
            }],
        }

    def test_schema_v19_preserves_explicit_empty_exchange_rate_lists(self):
        migrated = ConfigManager._migrate_config({
            "schemaVersion": 19,
            "poetore": {"exchange_rate_pairs": {"poe1": [], "poe2": []}},
        })

        assert migrated["poetore"]["exchange_rate_pairs"] == {
            "poe1": [],
            "poe2": [],
        }

    def test_schema_v15_makes_legacy_topmost_default_poe_only(self):
        migrated = ConfigManager._migrate_config({
            "schemaVersion": 14,
            "mini_guide_overlay": {"always_on_top": True},
        })

        self.assertEqual(migrated["mini_guide_overlay"]["topmost_mode"], "poe_only")
        self.assertNotIn("always_on_top", migrated["mini_guide_overlay"])

    def test_schema_v15_preserves_legacy_topmost_off_as_never(self):
        migrated = ConfigManager._migrate_config({
            "schemaVersion": 14,
            "mini_guide_overlay": {"always_on_top": False},
        })

        self.assertEqual(migrated["mini_guide_overlay"]["topmost_mode"], "never")

    def test_schema_v14_resets_cheat_sheet_transparency_to_new_defaults(self):
        migrated = ConfigManager._migrate_config({
            "schemaVersion": 13,
            "cheat_sheets": {
                "images": [{"id": "saved", "filename": "saved.png"}],
                "image_transparency": 25,
                "background_transparency": 60,
            },
        })

        self.assertEqual(migrated["cheat_sheets"]["image_transparency"], 100)
        self.assertEqual(migrated["cheat_sheets"]["background_transparency"], 0)

    def test_schema_v11_removes_retired_guide_detail_selection(self):
        migrated = ConfigManager._migrate_config({
            "schemaVersion": 10,
            "guide_detail_level": "intermediate",
            "guide_detail_level_selected": True,
        })

        self.assertNotIn("guide_detail_level", migrated)
        self.assertNotIn("guide_detail_level_selected", migrated)
        self.assertEqual(migrated["schemaVersion"], ConfigManager.CURRENT_SCHEMA_VERSION)

    def test_schema_v13_preserves_legacy_cheat_sheet_opacity_appearance(self):
        migrated = ConfigManager._migrate_config({
            "schemaVersion": 11,
            "cheat_sheets": {
                "opacity": 75,
                "background_opacity": 40,
                "image_transparency": 0,
                "background_transparency": 100,
            },
        })

        self.assertEqual(migrated["cheat_sheets"]["image_transparency"], 75)
        self.assertEqual(migrated["cheat_sheets"]["background_transparency"], 40)
        self.assertNotIn("opacity", migrated["cheat_sheets"])
        self.assertNotIn("background_opacity", migrated["cheat_sheets"])

    def test_schema_v13_uses_transparent_background_for_pre_feature_config(self):
        migrated = ConfigManager._migrate_config({
            "schemaVersion": 11,
            "cheat_sheets": {
                "opacity": 100,
                "background_transparency": 100,
            },
        })

        self.assertEqual(migrated["cheat_sheets"]["image_transparency"], 100)
        self.assertEqual(migrated["cheat_sheets"]["background_transparency"], 0)

    def test_schema_v13_reverses_schema_v12_values_without_changing_appearance(self):
        migrated = ConfigManager._migrate_config({
            "schemaVersion": 12,
            "cheat_sheets": {
                "image_transparency": 25,
                "background_transparency": 60,
            },
        })

        self.assertEqual(migrated["cheat_sheets"]["image_transparency"], 75)
        self.assertEqual(migrated["cheat_sheets"]["background_transparency"], 40)

    def test_schema_v10_removes_retired_hideout_hotkey(self):
        migrated = ConfigManager._migrate_config({
            "schemaVersion": 9,
            "hotkeys": {"hideout": "F11", "monastery": "F12"},
        })

        self.assertNotIn("hideout", migrated["hotkeys"])
        self.assertEqual(migrated["hotkeys"]["monastery"], "F12")

    def test_schema_v8_adds_startup_mode_defaults(self):
        migrated = ConfigManager._migrate_config({"schemaVersion": 7})

        self.assertEqual(
            migrated["startup"],
            {
                "preferred_mode": "poenavi",
                "show_mode_selector": True,
                "windows_autostart_poetore": False,
            },
        )

    def test_schema_v16_adds_disabled_windows_poetore_autostart(self):
        migrated = ConfigManager._migrate_config({
            "schemaVersion": 15,
            "startup": {
                "preferred_mode": "poetore",
                "show_mode_selector": False,
            },
        })

        self.assertEqual(
            migrated["schemaVersion"], ConfigManager.CURRENT_SCHEMA_VERSION
        )
        self.assertEqual(
            migrated["startup"],
            {
                "preferred_mode": "poetore",
                "show_mode_selector": False,
                "windows_autostart_poetore": False,
            },
        )

    def test_schema_v17_migrates_expedition_enabled_to_shared_screen_reading(self):
        migrated = ConfigManager._migrate_config({
            "schemaVersion": 16,
            "hotkeys": {"expedition_reward_ocr": "alt+e"},
            "poetore": {
                "expedition_reward_overlay": {
                    "enabled": True,
                    "region": {"left": .1, "top": .2, "right": .5, "bottom": .8},
                },
            },
        })
        assert migrated["schemaVersion"] == ConfigManager.CURRENT_SCHEMA_VERSION
        assert migrated["poetore"]["screen_reading"] == {"enabled": True}
        assert "enabled" not in migrated["poetore"]["expedition_reward_overlay"]
        assert migrated["poetore"]["desecration_tier_overlay"] == {}
        assert migrated["hotkeys"]["desecration_tier_ocr"] == "alt+r"

    def test_withdrawn_shared_ocr_hotkey_is_left_untouched_without_reverse_migration(self):
        migrated = ConfigManager._migrate_config({
            "schemaVersion": 18,
            "hotkeys": {"screen_reading_ocr": "ctrl+shift+r"},
        })

        assert migrated["schemaVersion"] == ConfigManager.CURRENT_SCHEMA_VERSION
        assert migrated["hotkeys"] == {
            "screen_reading_ocr": "ctrl+shift+r",
            "heist_curio_ocr": "alt+e",
        }

    def test_v432_config_gets_separate_default_hotkeys_without_reverse_migration(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp) / "app"
            user_dir = Path(tmp) / "user-data"
            app_dir.mkdir()
            user_dir.mkdir()
            write_default_config(app_dir, {
                "hotkeys": {
                    "expedition_reward_ocr": "alt+e",
                    "desecration_tier_ocr": "alt+r",
                },
            })
            config_path = user_dir / ConfigManager.CONFIG_FILE
            config_path.write_text(json.dumps({
                "schemaVersion": 18,
                "hotkeys": {"screen_reading_ocr": "ctrl+shift+r"},
            }), encoding="utf-8")

            with patch.dict(os.environ, {ConfigManager.ENV_USER_DATA_DIR: str(user_dir)}), \
                 patch.object(ConfigManager, "get_app_dir", return_value=app_dir):
                loaded = ConfigManager.load_config()

            assert loaded["schemaVersion"] == ConfigManager.CURRENT_SCHEMA_VERSION
            assert loaded["hotkeys"]["screen_reading_ocr"] == "ctrl+shift+r"
            assert loaded["hotkeys"]["expedition_reward_ocr"] == "alt+e"
            assert loaded["hotkeys"]["desecration_tier_ocr"] == "alt+r"

    def test_schema_v16_preserves_enabled_windows_poetore_autostart(self):
        migrated = ConfigManager._migrate_config({
            "schemaVersion": 15,
            "startup": {"windows_autostart_poetore": True},
        })

        self.assertTrue(migrated["startup"]["windows_autostart_poetore"])

    def test_schema_v21_migrates_heist_to_manual_only_opt_in(self):
        migrated = ConfigManager._migrate_config({
            "schemaVersion": 20,
            "hotkeys": {
                "heist_curio_ocr": "alt+h",
                "heist_curio_manual_ocr": "ctrl+shift+h",
            },
            "poetore": {},
        })

        assert migrated["schemaVersion"] == ConfigManager.CURRENT_SCHEMA_VERSION
        assert migrated["hotkeys"]["heist_curio_ocr"] == "ctrl+shift+h"
        assert "heist_curio_manual_ocr" not in migrated["hotkeys"]
        assert migrated["poetore"]["heist_curio_ocr"] == {"enabled": False}

    def test_schema_v22_replaces_only_unreleased_heist_default_hotkey(self):
        migrated = ConfigManager._migrate_config({
            "schemaVersion": 21,
            "hotkeys": {"heist_curio_ocr": "alt+shift+h"},
        })

        assert migrated["schemaVersion"] == ConfigManager.CURRENT_SCHEMA_VERSION
        assert migrated["hotkeys"]["heist_curio_ocr"] == "alt+e"

    def test_schema_v22_preserves_custom_heist_hotkey(self):
        migrated = ConfigManager._migrate_config({
            "schemaVersion": 21,
            "hotkeys": {"heist_curio_ocr": "ctrl+h"},
        })

        assert migrated["schemaVersion"] == ConfigManager.CURRENT_SCHEMA_VERSION
        assert migrated["hotkeys"]["heist_curio_ocr"] == "ctrl+h"

    def test_schema_v8_preserves_existing_startup_choice(self):
        migrated = ConfigManager._migrate_config({
            "schemaVersion": 7,
            "startup": {
                "preferred_mode": "poetore",
                "show_mode_selector": False,
            },
        })

        self.assertEqual(migrated["startup"]["preferred_mode"], "poetore")
        self.assertFalse(migrated["startup"]["show_mode_selector"])

    def test_schema_v9_removes_obsolete_setup_completed_flag(self):
        migrated = ConfigManager._migrate_config({
            "schemaVersion": 8,
            "setup_completed": True,
        })

        self.assertNotIn("setup_completed", migrated)
        self.assertEqual(
            migrated["schemaVersion"],
            ConfigManager.CURRENT_SCHEMA_VERSION,
        )

    def test_schema_v3_adds_standard_mode_without_changing_existing_geometry(self):
        migrated = ConfigManager._migrate_config({
            "schemaVersion": 2,
            "mini_guide_overlay": {
                "position": {"x": 30, "y": 40},
                "width": 795,
                "height": 126,
            },
        })

        self.assertEqual(migrated["schemaVersion"], ConfigManager.CURRENT_SCHEMA_VERSION)
        self.assertEqual(migrated["mini_guide_overlay"]["display_mode"], "standard")
        self.assertEqual(migrated["mini_guide_overlay"]["position"], {"x": 30, "y": 40})
        self.assertEqual(migrated["mini_guide_overlay"]["width"], 795)
        self.assertEqual(migrated["mini_guide_overlay"]["height"], 126)

    def test_old_default_hotkeys_are_migrated_to_current_defaults(self):
        migrated = ConfigManager._migrate_config({
            "schemaVersion": 3,
            "hotkeys": {
                "undo_lap": "F10",
                "search_string_test": "F4",
                "hideout": "Ctrl+H",
            },
        })

        self.assertEqual(migrated["hotkeys"]["undo_lap"], "none")
        self.assertEqual(migrated["hotkeys"]["search_string_test"], "F4")
        self.assertEqual(migrated["hotkeys"]["exit"], "F5")
        self.assertNotIn("hideout", migrated["hotkeys"])

    def test_schema_v5_reassigns_only_v262_default_hotkeys(self):
        migrated = ConfigManager._migrate_config({
            "schemaVersion": 4,
            "hotkeys": {
                "lap": "F9",
                "undo_lap": "none",
                "logout": "F5",
                "exit": "F4",
                "search_string_test": "none",
                "hideout": "Ctrl+H",
            },
        })

        self.assertEqual(migrated["hotkeys"]["lap"], "none")
        self.assertEqual(migrated["hotkeys"]["undo_lap"], "none")
        self.assertEqual(migrated["hotkeys"]["logout"], "none")
        self.assertEqual(migrated["hotkeys"]["exit"], "F5")
        self.assertEqual(migrated["hotkeys"]["search_string_test"], "F4")
        self.assertNotIn("hideout", migrated["hotkeys"])

    def test_schema_v5_preserves_custom_hotkeys(self):
        migrated = ConfigManager._migrate_config({
            "schemaVersion": 4,
            "hotkeys": {
                "lap": "Ctrl+L",
                "undo_lap": "Ctrl+U",
                "logout": "Ctrl+Q",
                "exit": "Ctrl+E",
                "search_string_test": "Ctrl+S",
            },
        })

        self.assertEqual(migrated["hotkeys"]["lap"], "Ctrl+L")
        self.assertEqual(migrated["hotkeys"]["undo_lap"], "Ctrl+U")
        self.assertEqual(migrated["hotkeys"]["logout"], "Ctrl+Q")
        self.assertEqual(migrated["hotkeys"]["exit"], "Ctrl+E")
        self.assertEqual(migrated["hotkeys"]["search_string_test"], "Ctrl+S")

    def test_old_capslock_gem_shop_default_reaches_current_f2_default(self):
        migrated = ConfigManager._migrate_config({
            "schemaVersion": 5,
            "hotkeys": {"gem_shop_search": "CapsLock"},
        })

        self.assertEqual(migrated["hotkeys"]["gem_shop_search"], "F2")

    def test_schema_v6_preserves_custom_gem_shop_hotkey(self):
        migrated = ConfigManager._migrate_config({
            "schemaVersion": 5,
            "hotkeys": {"gem_shop_search": "F2"},
        })

        self.assertEqual(migrated["hotkeys"]["gem_shop_search"], "F2")

    def test_schema_v7_moves_left_alt_to_f2_and_clears_conflicting_hideout(self):
        migrated = ConfigManager._migrate_config({
            "schemaVersion": 6,
            "hotkeys": {
                "gem_shop_search": "Left Alt",
                "hideout": "F2",
            },
        })

        self.assertEqual(migrated["hotkeys"]["gem_shop_search"], "F2")
        self.assertNotIn("hideout", migrated["hotkeys"])

    def test_schema_v7_preserves_custom_gem_shop_and_hideout_hotkeys(self):
        migrated = ConfigManager._migrate_config({
            "schemaVersion": 6,
            "hotkeys": {
                "gem_shop_search": "F3",
                "hideout": "F2",
            },
        })

        self.assertEqual(migrated["hotkeys"]["gem_shop_search"], "F3")
        self.assertNotIn("hideout", migrated["hotkeys"])

    def test_schema_v2_migrates_only_old_mini_navi_defaults(self):
        migrated = ConfigManager._migrate_config({
            "schemaVersion": 1,
            "mini_guide_overlay": {
                "width": 360,
                "height": 100,
                "font_size": 16,
            },
        })

        self.assertEqual(migrated["schemaVersion"], ConfigManager.CURRENT_SCHEMA_VERSION)
        self.assertEqual(migrated["mini_guide_overlay"]["width"], 800)
        self.assertEqual(migrated["mini_guide_overlay"]["height"], 130)
        self.assertEqual(migrated["mini_guide_overlay"]["font_size"], 18)

    def test_schema_v2_preserves_custom_mini_navi_values(self):
        migrated = ConfigManager._migrate_config({
            "schemaVersion": 1,
            "mini_guide_overlay": {
                "width": 795,
                "height": 126,
                "font_size": 17,
            },
        })

        self.assertEqual(migrated["mini_guide_overlay"]["width"], 795)
        self.assertEqual(migrated["mini_guide_overlay"]["height"], 126)
        self.assertEqual(migrated["mini_guide_overlay"]["font_size"], 17)

    def test_schema_v2_size_and_font_migrations_are_independent(self):
        migrated = ConfigManager._migrate_config({
            "schemaVersion": 1,
            "mini_guide_overlay": {
                "width": 600,
                "height": 150,
                "font_size": 16,
            },
        })

        self.assertEqual(migrated["mini_guide_overlay"]["width"], 600)
        self.assertEqual(migrated["mini_guide_overlay"]["height"], 150)
        self.assertEqual(migrated["mini_guide_overlay"]["font_size"], 18)

    def test_schema_v2_migration_runs_only_once(self):
        migrated = ConfigManager._migrate_config({
            "schemaVersion": 2,
            "mini_guide_overlay": {
                "width": 360,
                "height": 100,
                "font_size": 16,
            },
        })

        self.assertEqual(migrated["mini_guide_overlay"]["width"], 360)
        self.assertEqual(migrated["mini_guide_overlay"]["height"], 100)
        self.assertEqual(migrated["mini_guide_overlay"]["font_size"], 16)

    def test_load_config_persists_migrated_mini_navi_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp) / "app"
            user_dir = Path(tmp) / "user-data"
            app_dir.mkdir()
            user_dir.mkdir()
            write_default_config(app_dir, {
                "mini_guide_overlay": {
                    "width": 800,
                    "height": 130,
                    "font_size": 18,
                },
            })
            config_path = user_dir / ConfigManager.CONFIG_FILE
            config_path.write_text(json.dumps({
                "schemaVersion": 1,
                "mini_guide_overlay": {
                    "width": 360,
                    "height": 100,
                    "font_size": 16,
                },
            }), encoding="utf-8")

            with patch.dict(os.environ, {ConfigManager.ENV_USER_DATA_DIR: str(user_dir)}), \
                 patch.object(ConfigManager, "get_app_dir", return_value=app_dir):
                loaded = ConfigManager.load_config()
                persisted = json.loads(config_path.read_text(encoding="utf-8"))

            self.assertEqual(loaded["mini_guide_overlay"]["width"], 800)
            self.assertEqual(loaded["mini_guide_overlay"]["height"], 130)
            self.assertEqual(loaded["mini_guide_overlay"]["font_size"], 18)
            self.assertEqual(persisted["mini_guide_overlay"], loaded["mini_guide_overlay"])
            self.assertEqual(persisted["schemaVersion"], ConfigManager.CURRENT_SCHEMA_VERSION)

    def test_load_config_preserves_explicit_empty_exchange_rate_lists(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp) / "app"
            user_dir = Path(tmp) / "user-data"
            app_dir.mkdir()
            user_dir.mkdir()
            write_default_config(app_dir)
            config_path = user_dir / ConfigManager.CONFIG_FILE
            config_path.write_text(json.dumps({
                "schemaVersion": 19,
                "poetore": {"exchange_rate_pairs": {"poe1": [], "poe2": []}},
            }), encoding="utf-8")

            with patch.dict(os.environ, {ConfigManager.ENV_USER_DATA_DIR: str(user_dir)}), \
                 patch.object(ConfigManager, "get_app_dir", return_value=app_dir):
                loaded = ConfigManager.load_config()

            assert loaded["poetore"]["exchange_rate_pairs"] == {
                "poe1": [],
                "poe2": [],
            }

    def test_save_and_load_uses_user_data_dir_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp) / "app"
            user_dir = Path(tmp) / "user-data"
            app_dir.mkdir()
            write_default_config(app_dir)
            with patch.dict(os.environ, {ConfigManager.ENV_USER_DATA_DIR: str(user_dir)}), \
                 patch.object(ConfigManager, "get_app_dir", return_value=app_dir):
                config = {"text_color": "#ffffff"}
                ConfigManager.save_config(config)

                config_path = user_dir / ConfigManager.CONFIG_FILE
                self.assertTrue(config_path.exists())
                self.assertEqual(ConfigManager.load_config()["text_color"], "#ffffff")
                self.assertEqual(ConfigManager.load_config()["schemaVersion"], ConfigManager.CURRENT_SCHEMA_VERSION)
                self.assertEqual(ConfigManager.load_config()["hotkeys"]["reset"], "F2")

    def test_legacy_config_is_migrated_to_user_data_dir_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp) / "app"
            user_dir = Path(tmp) / "user-data"
            app_dir.mkdir()
            write_default_config(app_dir)
            legacy_config = {
                "hotkeys": {"start_stop": "F7"},
                "text_color": "#abcdef",
            }
            (app_dir / ConfigManager.CONFIG_FILE).write_text(
                json.dumps(legacy_config), encoding="utf-8"
            )

            with patch.dict(os.environ, {ConfigManager.ENV_USER_DATA_DIR: str(user_dir)}), \
                 patch.object(ConfigManager, "get_app_dir", return_value=app_dir):
                loaded = ConfigManager.load_config()

                self.assertEqual(loaded["hotkeys"]["start_stop"], "F7")
                self.assertEqual(loaded["hotkeys"]["reset"], "F2")
                self.assertEqual(loaded["text_color"], "#abcdef")
                self.assertEqual(loaded["topmost_mode"], "always")
                self.assertEqual(loaded["notified_update_version"], "")
                self.assertEqual(loaded["schemaVersion"], ConfigManager.CURRENT_SCHEMA_VERSION)
                self.assertTrue((user_dir / ConfigManager.CONFIG_FILE).exists())
                self.assertFalse((app_dir / ConfigManager.CONFIG_FILE).exists())
                self.assertEqual(len(list(user_dir.glob("config.backup-legacy-*.json"))), 1)

    def test_existing_user_config_wins_over_legacy_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp) / "app"
            user_dir = Path(tmp) / "user-data"
            app_dir.mkdir()
            user_dir.mkdir()
            write_default_config(app_dir)
            (app_dir / ConfigManager.CONFIG_FILE).write_text(
                json.dumps({"text_color": "#legacy"}), encoding="utf-8"
            )
            (user_dir / ConfigManager.CONFIG_FILE).write_text(
                json.dumps({"text_color": "#user"}), encoding="utf-8"
            )

            with patch.dict(os.environ, {ConfigManager.ENV_USER_DATA_DIR: str(user_dir)}), \
                 patch.object(ConfigManager, "get_app_dir", return_value=app_dir):
                loaded = ConfigManager.load_config()

                self.assertEqual(loaded["text_color"], "#user")
                self.assertEqual(loaded["hotkeys"]["reset"], "F2")
                self.assertFalse((app_dir / ConfigManager.CONFIG_FILE).exists())
                self.assertEqual(len(list(user_dir.glob("config.backup-legacy-*.json"))), 0)
                self.assertEqual(len(list(user_dir.glob("config.backup-ignored-legacy-*.json"))), 1)

    def test_default_config_template_is_used_when_no_user_or_legacy_config_exists(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp) / "app"
            user_dir = Path(tmp) / "user-data"
            app_dir.mkdir()
            write_default_config(app_dir, {
                "hotkeys": {"start_stop": "F12"},
                "text_color": "#123456",
            })

            with patch.dict(os.environ, {ConfigManager.ENV_USER_DATA_DIR: str(user_dir)}), \
                 patch.object(ConfigManager, "get_app_dir", return_value=app_dir):
                loaded = ConfigManager.load_config()

                self.assertEqual(loaded["hotkeys"]["start_stop"], "F12")
                self.assertEqual(loaded["hotkeys"]["reset"], "F2")
                self.assertEqual(loaded["text_color"], "#123456")
                self.assertEqual(loaded["schemaVersion"], ConfigManager.CURRENT_SCHEMA_VERSION)
                self.assertTrue((user_dir / ConfigManager.CONFIG_FILE).exists())

    def test_broken_config_recovery_notice_is_consumed_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp) / "app"
            user_dir = Path(tmp) / "user-data"
            app_dir.mkdir()
            user_dir.mkdir()
            write_default_config(app_dir, {"text_color": "#default"})
            config_path = user_dir / ConfigManager.CONFIG_FILE
            config_path.write_text("{broken", encoding="utf-8")

            with patch.dict(os.environ, {ConfigManager.ENV_USER_DATA_DIR: str(user_dir)}), \
                 patch.object(ConfigManager, "get_app_dir", return_value=app_dir), \
                 patch.object(ConfigManager, "_recovery_notice", None):
                loaded = ConfigManager.load_config()
                notice = ConfigManager.consume_recovery_notice()

                self.assertEqual(loaded["text_color"], "#default")
                self.assertIsNotNone(notice)
                backup_path = Path(notice["backup_path"])
                self.assertTrue(backup_path.exists())
                self.assertEqual(backup_path.read_text(encoding="utf-8"), "{broken")
                self.assertIsNone(ConfigManager.consume_recovery_notice())

    def test_failed_broken_config_recovery_does_not_report_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp) / "app"
            user_dir = Path(tmp) / "user-data"
            app_dir.mkdir()
            user_dir.mkdir()
            write_default_config(app_dir)
            (user_dir / ConfigManager.CONFIG_FILE).write_text("{broken", encoding="utf-8")

            with patch.dict(os.environ, {ConfigManager.ENV_USER_DATA_DIR: str(user_dir)}), \
                 patch.object(ConfigManager, "get_app_dir", return_value=app_dir), \
                 patch.object(ConfigManager, "_recovery_notice", None), \
                 patch.object(ConfigManager, "_backup_config", side_effect=OSError("backup failed")):
                with self.assertRaises(OSError):
                    ConfigManager.load_config()
                self.assertIsNone(ConfigManager.consume_recovery_notice())

    def test_failed_default_write_does_not_report_recovery_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp) / "app"
            user_dir = Path(tmp) / "user-data"
            app_dir.mkdir()
            user_dir.mkdir()
            write_default_config(app_dir)
            (user_dir / ConfigManager.CONFIG_FILE).write_text("{broken", encoding="utf-8")

            with patch.dict(os.environ, {ConfigManager.ENV_USER_DATA_DIR: str(user_dir)}), \
                 patch.object(ConfigManager, "get_app_dir", return_value=app_dir), \
                 patch.object(ConfigManager, "_recovery_notice", None), \
                 patch.object(ConfigManager, "_write_json", side_effect=OSError("write failed")):
                with self.assertRaises(OSError):
                    ConfigManager.load_config()
                self.assertIsNone(ConfigManager.consume_recovery_notice())

    def test_legacy_config_wins_over_default_config_template(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp) / "app"
            user_dir = Path(tmp) / "user-data"
            app_dir.mkdir()
            write_default_config(app_dir, {"text_color": "#default"})
            (app_dir / ConfigManager.CONFIG_FILE).write_text(
                json.dumps({"text_color": "#legacy"}), encoding="utf-8"
            )

            with patch.dict(os.environ, {ConfigManager.ENV_USER_DATA_DIR: str(user_dir)}), \
                 patch.object(ConfigManager, "get_app_dir", return_value=app_dir):
                loaded = ConfigManager.load_config()

                self.assertEqual(loaded["text_color"], "#legacy")
                self.assertFalse((app_dir / ConfigManager.CONFIG_FILE).exists())
                self.assertEqual(len(list(user_dir.glob("config.backup-legacy-*.json"))), 1)

    def test_load_config_migrates_startup_user_files_at_startup(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp) / "app"
            user_dir = Path(tmp) / "user-data"
            app_dir.mkdir()
            write_default_config(app_dir)
            legacy_files = {
                "notes_poe1.json": "[]",
                "notes_extra.json": "[\"extra\"]",
                "vendor_search_presets.json": "{\"presets\": [{\"name\": \"legacy-poe2\", \"query\": \"abc\"}]}",
                "progress_flags_poe2.json": "{\"active_flags\": []}",
                "timer_poe1.json": "{\"elapsed_ms\": 123}",
            }
            for filename, content in legacy_files.items():
                (app_dir / filename).write_text(content, encoding="utf-8")

            with patch.dict(os.environ, {ConfigManager.ENV_USER_DATA_DIR: str(user_dir)}), \
                 patch.object(ConfigManager, "get_app_dir", return_value=app_dir):
                ConfigManager.load_config()

                for filename, content in legacy_files.items():
                    if filename == "vendor_search_presets.json":
                        migrated = user_dir / "vendor_search_presets_poe2.json"
                        self.assertEqual(migrated.read_text(encoding="utf-8"), content)
                        self.assertFalse((user_dir / filename).exists())
                    else:
                        self.assertEqual((user_dir / filename).read_text(encoding="utf-8"), content)
                    self.assertFalse((app_dir / filename).exists())


    def test_renamed_vendor_presets_migration_does_not_overwrite_existing_poe2_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            user_dir = Path(tmp) / "user-data"
            user_dir.mkdir()
            old_path = user_dir / "vendor_search_presets.json"
            new_path = user_dir / "vendor_search_presets_poe2.json"
            old_path.write_text("old", encoding="utf-8")
            new_path.write_text("new", encoding="utf-8")

            with patch.dict(os.environ, {ConfigManager.ENV_USER_DATA_DIR: str(user_dir)}):
                migrated_path = ConfigManager.migrate_renamed_user_file(
                    "vendor_search_presets.json",
                    "vendor_search_presets_poe2.json",
                )

                self.assertEqual(migrated_path, new_path.resolve())
                self.assertEqual(new_path.read_text(encoding="utf-8"), "new")
                self.assertFalse(old_path.exists())
                self.assertEqual(len(list(user_dir.glob("vendor_search_presets.backup-renamed-to-vendor_search_presets_poe2-*.json"))), 1)

    def test_legacy_user_file_is_copied_to_user_data_dir_and_removed(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp) / "app"
            user_dir = Path(tmp) / "user-data"
            app_dir.mkdir()
            (app_dir / "notes_poe1.json").write_text("[]", encoding="utf-8")

            with patch.dict(os.environ, {ConfigManager.ENV_USER_DATA_DIR: str(user_dir)}), \
                 patch.object(ConfigManager, "get_app_dir", return_value=app_dir):
                migrated_path = ConfigManager.migrate_legacy_user_file("notes_poe1.json")

                self.assertEqual(migrated_path, (user_dir / "notes_poe1.json").resolve())
                self.assertEqual((user_dir / "notes_poe1.json").read_text(encoding="utf-8"), "[]")
                self.assertFalse((app_dir / "notes_poe1.json").exists())

    def test_existing_user_file_wins_and_legacy_user_file_is_backed_up_then_removed(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp) / "app"
            user_dir = Path(tmp) / "user-data"
            app_dir.mkdir()
            user_dir.mkdir()
            (app_dir / "notes_poe1.json").write_text("[\"legacy\"]", encoding="utf-8")
            (user_dir / "notes_poe1.json").write_text("[\"user\"]", encoding="utf-8")

            with patch.dict(os.environ, {ConfigManager.ENV_USER_DATA_DIR: str(user_dir)}), \
                 patch.object(ConfigManager, "get_app_dir", return_value=app_dir):
                migrated_path = ConfigManager.migrate_legacy_user_file("notes_poe1.json")

                self.assertEqual(migrated_path, (user_dir / "notes_poe1.json").resolve())
                self.assertEqual((user_dir / "notes_poe1.json").read_text(encoding="utf-8"), "[\"user\"]")
                self.assertFalse((app_dir / "notes_poe1.json").exists())
                backups = list(user_dir.glob("notes_poe1.backup-ignored-legacy-*.json"))
                self.assertEqual(len(backups), 1)
                self.assertEqual(backups[0].read_text(encoding="utf-8"), "[\"legacy\"]")

    def test_missing_default_config_template_raises_clear_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp) / "app"
            user_dir = Path(tmp) / "user-data"
            app_dir.mkdir()

            with patch.dict(os.environ, {ConfigManager.ENV_USER_DATA_DIR: str(user_dir)}), \
                 patch.object(ConfigManager, "get_app_dir", return_value=app_dir):
                with self.assertRaises(FileNotFoundError):
                    ConfigManager.load_config()
    def test_pob_import_data_is_migrated_out_of_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp) / "app"
            user_dir = Path(tmp) / "user-data"
            app_dir.mkdir()
            write_default_config(app_dir)
            legacy_config = {
                "pob_data": {"class": "witch", "gem_groups": [{"gems": []}]},
                "pob_code": "abc123",
                "gem_tracker_checked": ["raise zombie"],
                "text_color": "#abcdef",
            }
            user_dir.mkdir()
            (user_dir / ConfigManager.CONFIG_FILE).write_text(
                json.dumps(legacy_config), encoding="utf-8"
            )

            with patch.dict(os.environ, {ConfigManager.ENV_USER_DATA_DIR: str(user_dir)}), \
                 patch.object(ConfigManager, "get_app_dir", return_value=app_dir):
                loaded = ConfigManager.load_config()

                self.assertNotIn("pob_data", loaded)
                self.assertNotIn("pob_code", loaded)
                self.assertNotIn("gem_tracker_checked", loaded)
                saved_config = json.loads((user_dir / ConfigManager.CONFIG_FILE).read_text(encoding="utf-8"))
                self.assertNotIn("pob_data", saved_config)
                self.assertNotIn("pob_code", saved_config)
                self.assertNotIn("gem_tracker_checked", saved_config)
                pob_file = user_dir / "pob_import_data.json"
                self.assertTrue(pob_file.exists())
                pob_state = json.loads(pob_file.read_text(encoding="utf-8"))
                self.assertEqual(pob_state["pob_data"]["class"], "witch")
                self.assertEqual(pob_state["pob_code"], "abc123")
                self.assertEqual(pob_state["gem_tracker_checked"], ["raise zombie"])


    def test_poe1_route_selected_migration_keeps_poe2_only_users_unselected(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp) / "app"
            user_dir = Path(tmp) / "user-data"
            app_dir.mkdir()
            write_default_config(app_dir, {
                "poe1_route_act3": "",
                "poe1_route_act8": "",
                "poe1_route_selected": False,
                "client_log_paths": {"poe1": "", "poe2": ""},
            })
            user_dir.mkdir()
            # 旧default由来のルート値だけが入っていて、PoE1ログは未設定のPoE2-only想定。
            (user_dir / ConfigManager.CONFIG_FILE).write_text(json.dumps({
                "setup_completed": True,
                "poe_version": "poe2",
                "poe1_route_act3": "library_detour",
                "poe1_route_act8": "underbelly",
                "client_log_paths": {"poe1": "", "poe2": "C:/poe2/Client.txt"},
            }), encoding="utf-8")

            with patch.dict(os.environ, {ConfigManager.ENV_USER_DATA_DIR: str(user_dir)}), \
                 patch.object(ConfigManager, "get_app_dir", return_value=app_dir):
                loaded = ConfigManager.load_config()

                self.assertFalse(loaded["poe1_route_selected"])

    def test_poe1_route_selected_migration_marks_existing_poe1_log_users_selected(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp) / "app"
            user_dir = Path(tmp) / "user-data"
            app_dir.mkdir()
            write_default_config(app_dir, {
                "poe1_route_act3": "",
                "poe1_route_act8": "",
                "poe1_route_selected": False,
                "client_log_paths": {"poe1": "", "poe2": ""},
            })
            user_dir.mkdir()
            (user_dir / ConfigManager.CONFIG_FILE).write_text(json.dumps({
                "setup_completed": True,
                "poe_version": "poe1",
                "poe1_route_act3": "library_detour",
                "poe1_route_act8": "underbelly",
                "client_log_paths": {"poe1": "C:/poe1/Client.txt", "poe2": ""},
            }), encoding="utf-8")

            with patch.dict(os.environ, {ConfigManager.ENV_USER_DATA_DIR: str(user_dir)}), \
                 patch.object(ConfigManager, "get_app_dir", return_value=app_dir):
                loaded = ConfigManager.load_config()

                self.assertTrue(loaded["poe1_route_selected"])

    def test_poe1_route_selected_migration_marks_changed_routes_selected(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp) / "app"
            user_dir = Path(tmp) / "user-data"
            app_dir.mkdir()
            write_default_config(app_dir, {
                "poe1_route_act3": "",
                "poe1_route_act8": "",
                "poe1_route_selected": False,
                "client_log_paths": {"poe1": "", "poe2": ""},
            })
            user_dir.mkdir()
            (user_dir / ConfigManager.CONFIG_FILE).write_text(json.dumps({
                "poe1_route_act3": "standard",
                "poe1_route_act8": "standard",
                "client_log_paths": {"poe1": "", "poe2": ""},
            }), encoding="utf-8")

            with patch.dict(os.environ, {ConfigManager.ENV_USER_DATA_DIR: str(user_dir)}), \
                 patch.object(ConfigManager, "get_app_dir", return_value=app_dir):
                loaded = ConfigManager.load_config()

                self.assertTrue(loaded["poe1_route_selected"])
                self.assertEqual(ConfigManager.effective_poe1_route_act3(loaded), "standard")
                self.assertEqual(ConfigManager.effective_poe1_route_act8(loaded), "standard")

    def test_save_config_skips_unchanged_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp) / "app"
            user_dir = Path(tmp) / "user-data"
            app_dir.mkdir()
            user_dir.mkdir()
            write_default_config(app_dir)

            with patch.dict(os.environ, {ConfigManager.ENV_USER_DATA_DIR: str(user_dir)}), \
                 patch.object(ConfigManager, "get_app_dir", return_value=app_dir):
                config = ConfigManager.load_config()
                with patch.object(ConfigManager, "_write_json", wraps=ConfigManager._write_json) as write_json:
                    ConfigManager.save_config(config)

            write_json.assert_not_called()

    def test_interrupted_json_write_preserves_last_complete_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = Path(tmp) / ConfigManager.CONFIG_FILE
            previous = {"schemaVersion": 22, "marker": "previous"}
            config_path.write_text(json.dumps(previous), encoding="utf-8")

            def interrupted_dump(_value, file_obj, *_args, **_kwargs):
                file_obj.write('{"schemaVersion": 22, "marker": ')
                file_obj.flush()
                raise RuntimeError("simulated process interruption")

            with patch("src.utils.config_manager.json.dump", interrupted_dump):
                with self.assertRaisesRegex(
                    RuntimeError, "simulated process interruption"
                ):
                    ConfigManager._write_json(
                        config_path,
                        {"schemaVersion": 22, "marker": "new"},
                    )

            self.assertEqual(
                json.loads(config_path.read_text(encoding="utf-8")), previous
            )
            self.assertEqual(list(config_path.parent.glob(".config.json.*.tmp")), [])


if __name__ == "__main__":
    unittest.main()
