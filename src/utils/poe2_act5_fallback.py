"""PoE2 Act 5の未登録開始エリアへ暫定ガイドを割り当てる条件。"""

from src.utils.poe_version_data import POE2


POE2_ACT5_UNKNOWN_START_GUIDE_ID = "poe2_special_act5_unknown_start"
POE2_ACT5_UNKNOWN_START_OBJECTIVE_TITLE = "Act攻略の心得"
# PoE2 1.0実機でAct 4直後の遷移先として確認済み。
# 未確認の翻訳名は、実ログで確認できるまで追加しない。
POE2_ACT5_CONFIRMED_START_ZONE_NAMES = frozenset({"オリアスの港"})


def is_hideout_zone_name(zone_name: str) -> bool:
    """日本語・英語クライアントの隠れ家名を判定する。"""
    normalized = (zone_name or "").strip()
    return "隠れ家" in normalized or "hideout" in normalized.casefold()


def should_capture_act5_unknown_start(
    *,
    poe_version: str,
    zone_name: str,
    zone_id: str | None,
    is_town: bool,
    act4_cleared: bool,
    last_known_zone_id: str | None,
    captured_zone_name: str | None,
) -> bool:
    """Act 4直後の最初の対象未登録エリアだけを確定する。"""
    has_act4_completion_evidence = bool(
        act4_cleared or zone_name.strip() in POE2_ACT5_CONFIRMED_START_ZONE_NAMES
    )
    return bool(
        poe_version == POE2
        and zone_name.strip()
        and zone_id is None
        and not is_town
        and not is_hideout_zone_name(zone_name)
        and has_act4_completion_evidence
        and isinstance(last_known_zone_id, str)
        and last_known_zone_id.startswith("poe2_act4_")
        and not captured_zone_name
    )


def should_use_act5_unknown_guide(
    *,
    poe_version: str,
    zone_name: str,
    zone_id: str | None,
    is_town: bool,
    captured_zone_name: str | None,
) -> bool:
    """開始候補確定後の未登録Act 5/6エリアへ心得を表示する。"""
    return bool(
        poe_version == POE2
        and captured_zone_name
        and zone_name.strip()
        and zone_id is None
        and not is_town
        and not is_hideout_zone_name(zone_name)
    )
