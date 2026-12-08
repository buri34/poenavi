"""PoE2 Act 2の三分岐ルートに応じたエリアレベル解決。"""

from collections.abc import Mapping

_ROUTE_COMPLETION_ZONE_IDS = {
    "keth": "poe2_act2_area08",
    "mastodon": "poe2_act2_area11",
    "titan": "poe2_act2_area14",
}

# 各タプルは、他ルートの終端を0/1/2個訪問済みの場合のエリアレベル。
_ZONE_LEVELS_BY_COMPLETED_OTHER_ROUTES = {
    "poe2_act2_area06": (21, 22, 25),  # ケス
    "poe2_act2_area07": (22, 23, 26),  # 失われし都市
    "poe2_act2_area08": (23, 24, 27),  # 埋葬された神殿
    "poe2_act2_area10": (21, 25, 26),  # マストドンの不毛地帯
    "poe2_act2_area11": (22, 26, 27),  # 骨の穴
    "poe2_act2_area13": (21, 24, 26),  # タイタンの谷
    "poe2_act2_area14": (22, 25, 27),  # タイタンの洞窟
}

_ZONE_ROUTE = {
    "poe2_act2_area06": "keth",
    "poe2_act2_area07": "keth",
    "poe2_act2_area08": "keth",
    "poe2_act2_area10": "mastodon",
    "poe2_act2_area11": "mastodon",
    "poe2_act2_area13": "titan",
    "poe2_act2_area14": "titan",
}


def _was_visited(visit_counts: Mapping[str, object], zone_id: str) -> bool:
    value = visit_counts.get(zone_id, 0)
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 1


def resolve_poe2_act2_area_level(
    zone_id: str | None,
    visit_counts: Mapping[str, object] | None,
) -> int | None:
    """終端エリアの訪問状況からAct 2分岐エリアの現在レベルを返す。

    Client.txtでは終端ボス撃破を直接取得できないため、各ルートの終端エリアを
    1回以上訪問したことを、そのルートの攻略済み状態として扱う。対象外の
    エリアでは ``None`` を返し、呼び出し側の通常レベル解決へ委ねる。
    """
    levels = _ZONE_LEVELS_BY_COMPLETED_OTHER_ROUTES.get(zone_id or "")
    route = _ZONE_ROUTE.get(zone_id or "")
    if levels is None or route is None:
        return None

    counts = visit_counts if isinstance(visit_counts, Mapping) else {}
    completed_other_routes = sum(
        _was_visited(counts, completion_zone_id)
        for other_route, completion_zone_id in _ROUTE_COMPLETION_ZONE_IDS.items()
        if other_route != route
    )
    return levels[completed_other_routes]
