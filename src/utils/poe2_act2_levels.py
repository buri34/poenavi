"""PoE2 Act 2の三分岐ルートに応じたエリアレベル解決。"""

from collections.abc import Mapping

ACT2_ROUTE_COMPLETION_ZONE_IDS = {
    "keth": "poe2_act2_area08",
    "mastodon": "poe2_act2_area11",
    "titan": "poe2_act2_area14",
}

ACT2_ROUTE_LABELS = {
    "keth": "ケス",
    "mastodon": "マストドンの不毛地帯",
    "titan": "タイタンの谷",
    "onward": "裏切り者の通路・デシャール",
}

# 通常ガイドの推奨攻略順。終端エリアでは、この順で未攻略の系統を次の案内先にする。
_ROUTE_PRIORITY = ("mastodon", "keth", "titan")
_ENDPOINT_ROUTE_BY_ZONE_ID = {
    zone_id: route for route, zone_id in ACT2_ROUTE_COMPLETION_ZONE_IDS.items()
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
        for other_route, completion_zone_id in ACT2_ROUTE_COMPLETION_ZONE_IDS.items()
        if other_route != route
    )
    return levels[completed_other_routes]


def act2_route_guide_options(zone_id: str | None) -> tuple[str, ...]:
    """終端エリアで編集可能な3つの次ルートキーを返す。"""
    current_route = _ENDPOINT_ROUTE_BY_ZONE_ID.get(zone_id or "")
    if current_route is None:
        return ()
    return tuple(
        route for route in (*_ROUTE_PRIORITY, "onward")
        if route != current_route
    )


def resolve_poe2_act2_next_route(
    zone_id: str | None,
    visit_counts: Mapping[str, object] | None,
) -> str | None:
    """終端エリアのガイドが次に案内する系統を返す。

    既存のエリアレベル解決と同じく、各系統の終端エリアを1回以上訪問した
    ことを攻略済みの代理状態として使う。未攻略の系統がなければ ``onward``
    を返し、Act 2後半へ進むガイドを選ぶ。
    """
    current_route = _ENDPOINT_ROUTE_BY_ZONE_ID.get(zone_id or "")
    if current_route is None:
        return None

    counts = visit_counts if isinstance(visit_counts, Mapping) else {}
    for route in _ROUTE_PRIORITY:
        if route == current_route:
            continue
        completion_zone_id = ACT2_ROUTE_COMPLETION_ZONE_IDS[route]
        if not _was_visited(counts, completion_zone_id):
            return route
    return "onward"
