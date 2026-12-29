from src.utils.feature_support import (
    DESECRATION_TIER_OVERLAY,
    EXPEDITION_REWARD_OVERLAY,
    GEM_SHOP_SEARCH,
    HEIST_CURIO_OCR,
    MAP_CHECK,
    MINI_NAVI,
    POETORE,
    is_feature_hotkey_supported,
    is_feature_supported,
    supported_versions,
)
from src.utils.poe_version_data import POE1, POE2


def test_version_specific_features_are_declared_in_one_registry():
    assert supported_versions(MINI_NAVI) == {POE1, POE2}
    assert supported_versions(POETORE) == {POE1, POE2}
    assert supported_versions(MAP_CHECK) == {POE1}
    assert supported_versions(GEM_SHOP_SEARCH) == {POE1}
    assert supported_versions(EXPEDITION_REWARD_OVERLAY) == {POE2}
    assert supported_versions(DESECRATION_TIER_OVERLAY) == {POE2}
    assert supported_versions(HEIST_CURIO_OCR) == {POE1}
    assert is_feature_supported(MINI_NAVI, POE1)
    assert is_feature_supported(MINI_NAVI, POE2)
    assert is_feature_supported(POETORE, POE1)
    assert is_feature_supported(POETORE, POE2)


def test_poetore_hotkeys_follow_feature_support():
    for action in ("poetore_capture", "poetore_auto_hide"):
        assert is_feature_hotkey_supported(action, POE1)
        assert is_feature_hotkey_supported(action, POE2)
    assert is_feature_hotkey_supported("start_stop", POE2)
    assert is_feature_hotkey_supported("map_check", POE1)
    assert not is_feature_hotkey_supported("map_check", POE2)
    assert is_feature_hotkey_supported("monastery", POE1)
    assert not is_feature_hotkey_supported("monastery", POE2)
    assert is_feature_hotkey_supported("gem_shop_search", POE1)
    assert not is_feature_hotkey_supported("gem_shop_search", POE2)
    assert not is_feature_hotkey_supported("expedition_reward_ocr", POE1)
    assert is_feature_hotkey_supported("expedition_reward_ocr", POE2)
    assert not is_feature_hotkey_supported("desecration_tier_ocr", POE1)
    assert is_feature_hotkey_supported("desecration_tier_ocr", POE2)
    assert is_feature_hotkey_supported("heist_curio_ocr", POE1)
    assert not is_feature_hotkey_supported("heist_curio_ocr", POE2)


def test_unknown_features_fail_closed():
    assert not is_feature_supported("unknown", POE1)
    assert supported_versions("unknown") == frozenset()


def test_chat_capture_is_poe2_only():
    assert is_feature_hotkey_supported("poetore_capture_chat", POE2)
    assert not is_feature_hotkey_supported("poetore_capture_chat", POE1)
