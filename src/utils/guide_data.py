"""
攻略ガイドデータ管理
ゾーンIDをキーに、攻略テキスト（HTML対応）を返す。
データは PoEバージョンごとの guide_data*.json から読み込み。ユーザー編集可能。
"""

import html
import json
import os
import re
import shutil
import sys
from datetime import datetime

from src.utils.poe_version_data import POE1, get_guide_filename
from src.utils.config_manager import ConfigManager

# デフォルトガイド（guide_data.json がない場合のフォールバック）
DEFAULT_GUIDE = {
    "act1_area1": {
        "tips": "・左クリックに移動を割り当て、押しやすいボタンに攻撃スキルをセット"
    },
    "act1_area2": {
        "objective": "ウェイポイント（WP）を確保し、先へ進む",
        "layout": "【レイアウト情報】\n・入口の向きが右下なら、上に進む\n・入口の向きが左下を向いてるなら、下か右下（→右）に進む",
        "tips": "・ここの敵は経験値も大して美味しくないので、スルー推奨"
    },
}

_GUIDE_DATA_CACHE: dict[str, tuple[int, dict]] = {}

LEAGUE_BONUS_REWARD_LABEL = "リーグ固定報酬（0.5参考）"
LEAGUE_BONUS_REWARD_PATCH = "0.5.4"
LEAGUE_BONUS_REWARD_STATUS = "reference"
ACT2_ROUTE_GUIDES_KEY = "act2_route_guides"

# Act 4で島の奥から「船に戻る」を使った時だけ表示するガイド枠。
# 訪問回数から都度判定し、進行フラグとしては保存しない。
POE2_ACT4_RETURN_GUIDE_SLOTS = {
    "poe2_act4_area01": {
        "child_zone_id": "poe2_act4_area02",
        "flag_key": "poe2_act4_return_from_volcanic_warrens",
        "label": "火山地帯から船へ戻った時のガイド",
    },
    "poe2_act4_area03": {
        "child_zone_id": "poe2_act4_area04",
        "flag_key": "poe2_act4_return_from_journeys_end",
        "label": "旅の終わりから船へ戻った時のガイド",
    },
    "poe2_act4_area05": {
        "child_zone_id": "poe2_act4_area06",
        "flag_key": "poe2_act4_return_from_solitary_confinement",
        "label": "監禁独房から船へ戻った時のガイド",
    },
    "poe2_act4_area07": {
        "child_zone_id": "poe2_act4_area08",
        "flag_key": "poe2_act4_return_from_singing_caverns",
        "label": "歌う大洞窟から船へ戻った時のガイド",
    },
    "poe2_act4_area10": {
        "child_zone_id": "poe2_act4_area12",
        "flag_key": "poe2_act4_return_from_trial_of_the_ancestors",
        "label": "祖先の試練から船へ戻った時のガイド",
    },
}


def get_poe2_act4_return_guide_flag(
    zone_id: str | None,
    zone_visit_counts: dict | None,
) -> str | None:
    """Act 4の帰船後ガイド条件が成立していれば専用フラグを返す。"""
    slot = POE2_ACT4_RETURN_GUIDE_SLOTS.get(zone_id or "")
    if not slot or not isinstance(zone_visit_counts, dict):
        return None
    parent_visits = zone_visit_counts.get(zone_id, 0)
    child_visits = zone_visit_counts.get(slot["child_zone_id"], 0)
    if parent_visits >= 2 and child_visits >= 1:
        return slot["flag_key"]
    return None


def poe2_act4_return_guide_label(zone_id: str, flag_key: str) -> str | None:
    """Act 4の帰船後ガイド枠に対応する編集UI向け名称を返す。"""
    slot = POE2_ACT4_RETURN_GUIDE_SLOTS.get(zone_id)
    if slot and slot["flag_key"] == flag_key:
        return slot["label"]
    return None


def poe2_act4_return_guide_flag_key(zone_id: str) -> str | None:
    """エリアに割り当てた帰船後ガイドのフラグキーを返す。"""
    slot = POE2_ACT4_RETURN_GUIDE_SLOTS.get(zone_id)
    return slot["flag_key"] if slot else None


# 旅の終わりは初回訪問中の会話フラグで即座に2段階目ガイドへ切り替えず、
# 会話フラグが保存済み、かつ2回目以降の訪問時にのみ有効化する。
POE2_ACT4_JOURNEYS_END_ZONE_ID = "poe2_act4_area04"
POE2_ACT4_HARTLIN_FLAG = "act4_hartlin_dead"

# Act 5の分岐エリアは、単に親エリアへ2回入っただけでは後半ガイドにしない。
# 対応する寄り道エリアへ到達済みであることも必要とする。
POE2_ACT5_SECOND_VISIT_REQUIREMENTS = {
    "poe2_act5_area05": "poe2_act5_area06",  # パトロンプラザ → 大闘技場
    "poe2_act5_area08": "poe2_act5_area09",  # 聖なる墓地 → 感染した納骨堂
    "poe2_act5_area11": "poe2_act5_area12",  # 堕ちたる屋敷 → 快楽の巣窟
}


def derive_guide_visit(
    zone_id: str | None,
    visit: int,
    zone_visit_counts: dict | None,
) -> int:
    """進行条件を加味した表示用の訪問回数を返す。"""
    if not isinstance(visit, int) or isinstance(visit, bool) or visit < 2:
        return visit
    required_zone_id = POE2_ACT5_SECOND_VISIT_REQUIREMENTS.get(zone_id)
    if not required_zone_id:
        return visit
    required_visits = (
        zone_visit_counts.get(required_zone_id, 0)
        if isinstance(zone_visit_counts, dict)
        else 0
    )
    if not (
        isinstance(required_visits, int)
        and not isinstance(required_visits, bool)
        and required_visits >= 1
    ):
        return 1
    return visit


def derive_guide_active_flags(
    progress_flags: set[str] | None,
    zone_id: str | None,
    zone_visit_counts: dict | None,
) -> set[str]:
    """保存済み進行フラグへ、その場で導出するガイド条件を加える。"""
    active_flags = set(progress_flags or ())
    return_guide_flag = get_poe2_act4_return_guide_flag(
        zone_id, zone_visit_counts,
    )
    if return_guide_flag:
        active_flags.add(return_guide_flag)
    if zone_id == POE2_ACT4_JOURNEYS_END_ZONE_ID:
        visits = (
            zone_visit_counts.get(zone_id, 0)
            if isinstance(zone_visit_counts, dict)
            else 0
        )
        if not (
            isinstance(visits, int)
            and not isinstance(visits, bool)
            and visits >= 2
        ):
            active_flags.discard(POE2_ACT4_HARTLIN_FLAG)
    return active_flags


def normalize_league_bonus_reward(value) -> dict | None:
    """固定報酬データを表示用の安全な形へ正規化する。"""
    if isinstance(value, str):
        text = value.strip()
        return {"text": text} if text else None
    if not isinstance(value, dict):
        return None
    text = value.get("text")
    if not isinstance(text, str) or not text.strip():
        return None
    result = {"text": text.strip()}
    for key in ("patch", "status"):
        item = value.get(key)
        if isinstance(item, str) and item.strip():
            result[key] = item.strip()
    return result


def set_zone_league_bonus_reward(
    guide_data: dict,
    zone_id: str,
    text: str,
    *,
    patch: str = LEAGUE_BONUS_REWARD_PATCH,
    status: str = LEAGUE_BONUS_REWARD_STATUS,
) -> None:
    """指定エリアの固定報酬だけを更新し、他のルート属性を保持する。"""
    entry = guide_data.get(zone_id)
    if not isinstance(entry, dict):
        entry = {}
        guide_data[zone_id] = entry
    reward_text = (text or "").strip()
    if not reward_text:
        entry.pop("league_bonus_reward", None)
        return
    entry["league_bonus_reward"] = {
        "text": reward_text,
        "patch": patch,
        "status": status,
    }


def get_act2_route_guides_for_edit(guide_data: dict, zone_id: str) -> dict:
    """Act 2終端エリアの分岐ガイドを編集用に返す。"""
    entry = guide_data.get(zone_id, {})
    if not isinstance(entry, dict):
        return {}
    variants = entry.get(ACT2_ROUTE_GUIDES_KEY, {})
    if not isinstance(variants, dict):
        return {}
    return {
        key: value
        for key, value in variants.items()
        if isinstance(key, str) and isinstance(value, dict)
    }


def set_act2_route_guides_for_edit(
    guide_data: dict,
    zone_id: str,
    variants: dict,
) -> None:
    """Act 2終端エリアの分岐ガイドだけを更新し、他の属性を保持する。"""
    entry = guide_data.get(zone_id)
    if not isinstance(entry, dict):
        entry = {}
        guide_data[zone_id] = entry
    cleaned = {
        key: value
        for key, value in variants.items()
        if isinstance(key, str) and isinstance(value, dict) and value
    }
    if cleaned:
        entry[ACT2_ROUTE_GUIDES_KEY] = cleaned
    else:
        entry.pop(ACT2_ROUTE_GUIDES_KEY, None)


def get_guide_dir():
    """ガイドデータファイルのディレクトリ（exeフォルダ優先 → _MEIPASS）"""
    if getattr(sys, 'frozen', False):
        exe_dir = os.path.dirname(sys.executable)
        return getattr(sys, '_MEIPASS', exe_dir) if not os.path.exists(exe_dir) else exe_dir
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def get_guide_path(poe_version: str = POE1) -> str:
    guide_file = get_guide_filename(poe_version)
    guide_dir = get_guide_dir()

    if getattr(sys, 'frozen', False):
        exe_dir = os.path.dirname(sys.executable)
        exe_path = os.path.join(exe_dir, guide_file)
        if os.path.exists(exe_path):
            return exe_path
        return os.path.join(getattr(sys, '_MEIPASS', exe_dir), guide_file)

    return os.path.join(guide_dir, guide_file)


def load_guide_data(poe_version: str = POE1) -> dict:
    """ガイドデータを読み込み"""
    path = get_guide_path(poe_version)
    try:
        modified_ns = os.stat(path).st_mtime_ns
    except OSError:
        return DEFAULT_GUIDE if poe_version == POE1 else {}

    cached = _GUIDE_DATA_CACHE.get(path)
    if cached and cached[0] == modified_ns:
        return cached[1]

    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        _GUIDE_DATA_CACHE[path] = (modified_ns, data)
        return data
    except Exception as e:
        print(f"[GuideData] Failed to load ({poe_version}): {e}")
    return DEFAULT_GUIDE if poe_version == POE1 else {}


def save_guide_data(data: dict, poe_version: str = POE1):
    """ガイドデータを保存"""
    path = get_guide_path(poe_version)
    try:
        if (
            (
                poe_version == POE1
                and (
                    os.environ.get("POENAVI_POE1_GUIDE_DEV") == "1"
                    or os.environ.get("POENAVI_ACT1_GUIDE_DEV") == "1"
                    or bool(os.environ.get("POENAVI_GUIDE_DEV_ZONE_ID", "").strip())
                )
            )
            or (
                poe_version != POE1
                and os.environ.get("POENAVI_POE2_GUIDE_DEV") == "1"
            )
        ) and os.path.exists(path):
            timestamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
            guide_stem = os.path.splitext(os.path.basename(path))[0]
            backup_path = os.path.join(
                os.path.dirname(path),
                f"{guide_stem}.backup-before-guide-edit-{timestamp}.json",
            )
            shutil.copy2(path, backup_path)
            print(f"[GuideData] Backup: {backup_path}")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        _GUIDE_DATA_CACHE.pop(path, None)
        print(f"[GuideData] Saved ({poe_version}): {path}")
    except Exception as e:
        print(f"[GuideData] Failed to save ({poe_version}): {e}")


def _get_route_for_zone(zone_id: str, config: dict | None) -> str:
    """zone_idからAct判定してルート設定を取得。"standard"なら空文字を返す"""
    if not config or not zone_id:
        return ""
    if zone_id.startswith("act3_"):
        route = ConfigManager.effective_poe1_route_act3(config)
    elif zone_id.startswith("act8_"):
        route = ConfigManager.effective_poe1_route_act8(config)
    else:
        return ""
    return "" if route == "standard" else route


def _resolve_structured_flag_guide(entry: dict, active_flags: set[str] | None, flag_only: bool = False) -> dict | None:
    if not isinstance(entry, dict):
        return None
    default_guide = entry.get("default")
    flags = entry.get("flags", {})
    if not isinstance(default_guide, dict) and _entry_has_guide_payload(entry):
        default_guide = {k: v for k, v in entry.items() if k != "flags"}
    if active_flags and isinstance(flags, dict):
        # 複数フラグ条件（例: act1_draven_dead+act1_asinia_dead）を優先
        composite_keys = [k for k in flags.keys() if "+" in k]
        composite_keys.sort(key=lambda k: len(k.split("+")), reverse=True)
        for flag_key in composite_keys:
            required = [part.strip() for part in flag_key.split("+") if part.strip()]
            if required and all(r in active_flags for r in required):
                flagged = flags.get(flag_key)
                if isinstance(flagged, dict):
                    if isinstance(default_guide, dict):
                        merged = dict(default_guide)
                        merged.update(flagged)
                        return merged
                    return flagged
        # 単独フラグ
        for flag_name in active_flags:
            flagged = flags.get(flag_name)
            if isinstance(flagged, dict):
                if isinstance(default_guide, dict):
                    merged = dict(default_guide)
                    merged.update(flagged)
                    return merged
                return flagged
    if flag_only:
        return None
    return default_guide if isinstance(default_guide, dict) else None


def _is_structured_flag_entry(entry: dict) -> bool:
    return isinstance(entry, dict) and ("default" in entry or "flags" in entry)


def _is_visits_entry(entry: dict) -> bool:
    return isinstance(entry, dict) and ("visits" in entry or "routes" in entry)


def _visit_keys(visit: int) -> list[str]:
    keys = []
    if visit >= 2:
        keys.append(str(visit))
        if visit != 2:
            keys.append("2")
    keys.append("1")
    result = []
    for key in keys:
        if key not in result:
            result.append(key)
    return result


def _entry_has_guide_payload(entry: dict) -> bool:
    if not isinstance(entry, dict):
        return False
    guide_keys = {"objective", "layout", "tips", "direction", "summary", "level", "mini_navi"}
    return any(k in entry for k in guide_keys)


def _entry_has_display_content(entry: dict) -> bool:
    """実際に表示できる本文を持つガイドかどうか。

    directionだけの2回目ガイドや、objective/layout/tipsが空文字だけのガイドは
    「ガイド未設定」と扱い、1回目/defaultへフォールバックさせる。
    """
    if not isinstance(entry, dict):
        return False
    for key in ("objective", "layout", "tips", "summary"):
        value = entry.get(key)
        if isinstance(value, str) and value.strip():
            return True
        if value and not isinstance(value, str):
            return True
    if entry.get("level"):
        return True
    mini_navi = entry.get("mini_navi")
    if isinstance(mini_navi, dict):
        text = mini_navi.get("text")
        if isinstance(text, str) and text.strip():
            return True
        voice_text = mini_navi.get("voice_text")
        if isinstance(voice_text, str) and voice_text.strip():
            return True
        pages = mini_navi.get("pages")
        if isinstance(pages, list) and pages:
            return True
    elif mini_navi:
        return True
    flags = entry.get("flags")
    if isinstance(flags, dict) and flags:
        return True
    return False


def get_mini_navi_content(guide: dict | None, max_lines: int | None = 4) -> dict | None:
    """みになび表示用の短文を取得する。

    優先順:
    1. guide["mini_navi"]["text"]
    2. guide["mini_navi"]["pages"] の先頭ページ
    3. guide["summary"] の先頭行
    4. guide["objective"] の先頭行
    """
    if not isinstance(guide, dict):
        return None

    mini_navi = guide.get("mini_navi")
    direction = guide.get("direction", "none") or "none"
    exp_farm = False
    league_bonus_reward = normalize_league_bonus_reward(
        guide.get("league_bonus_reward")
    )
    raw_lines: list[str] = []

    if isinstance(mini_navi, dict):
        direction = mini_navi.get("direction", direction) or "none"
        exp_farm = mini_navi.get("exp_farm") is True
        text = mini_navi.get("text")
        if isinstance(text, str) and text.strip():
            raw_lines = text.splitlines()
        elif isinstance(mini_navi.get("pages"), list) and mini_navi["pages"]:
            first_page = mini_navi["pages"][0]
            if isinstance(first_page, list):
                raw_lines = [str(line) for line in first_page]
            elif isinstance(first_page, str):
                raw_lines = first_page.splitlines()

    if not raw_lines:
        for key in ("summary", "objective"):
            value = guide.get(key)
            if isinstance(value, str) and value.strip():
                raw_lines = value.splitlines()
                break

    # 表示上のインデントや区切り用スペースを保持するため、行頭/行末の空白は削らない。
    lines = [str(line) for line in raw_lines if str(line).strip()]
    if not lines:
        return None

    if max_lines is None:
        result = {"text": "\n".join(lines), "direction": direction}
        if exp_farm:
            result["exp_farm"] = True
        if league_bonus_reward:
            result["league_bonus_reward"] = league_bonus_reward
        return result

    max_lines = max(4, min(int(max_lines or 4), 6))
    clipped = lines[:max_lines]
    if len(lines) > max_lines and clipped:
        clipped[-1] = clipped[-1].rstrip("…") + "…"
    result = {"text": "\n".join(clipped), "direction": direction}
    if exp_farm:
        result["exp_farm"] = True
    if league_bonus_reward:
        result["league_bonus_reward"] = league_bonus_reward
    return result


def _collect_visit_entries(entry: dict, visit: int) -> list[dict]:
    """visits構造のコンテナから、訪問回数に応じた候補を返す。"""
    if not isinstance(entry, dict):
        return []
    visits = entry.get("visits")
    if isinstance(visits, dict):
        return [visits[k] for k in _visit_keys(visit) if isinstance(visits.get(k), dict)]
    if _entry_has_guide_payload(entry) or _is_structured_flag_entry(entry):
        return [entry]
    return []


def _collect_guide_candidates(guide_data: dict, zone_id: str, visit: int, config: dict | None) -> list[dict]:
    """新visits構造を優先し、旧フラットキーも互換で候補に含める。"""
    base_entry = guide_data.get(zone_id)
    route = _get_route_for_zone(zone_id, config)
    candidates: list[dict] = []

    # 新構造: route → base の順。各コンテナ内は visit → fallback の順。
    if isinstance(base_entry, dict) and _is_visits_entry(base_entry):
        routes = base_entry.get("routes", {})
        if route and isinstance(routes, dict) and isinstance(routes.get(route), dict):
            candidates.extend(_collect_visit_entries(routes[route], visit))
        candidates.extend(_collect_visit_entries(base_entry, visit))

    # 旧構造互換: {zone_id}@2 / {zone_id}~route@2 など。
    legacy_keys = []
    if route and visit >= 2:
        legacy_keys.append(f"{zone_id}~{route}@{visit}")
        legacy_keys.append(f"{zone_id}~{route}@2")
    if route:
        legacy_keys.append(f"{zone_id}~{route}")
    if visit >= 2:
        for v in [visit, 2]:
            legacy_keys.append(f"{zone_id}@{v}")
    legacy_keys.append(zone_id)
    seen_ids = {id(c) for c in candidates}
    for key in legacy_keys:
        guide = guide_data.get(key)
        if isinstance(guide, dict) and id(guide) not in seen_ids:
            candidates.append(guide)
            seen_ids.add(id(guide))
    return candidates


def _resolve_guide_candidate(entry: dict, active_flags: set[str] | None, flag_only: bool = False) -> dict | None:
    if not isinstance(entry, dict):
        return None
    if _is_structured_flag_entry(entry):
        guide = _resolve_structured_flag_guide(entry, active_flags, flag_only=flag_only)
        return guide if _entry_has_display_content(guide) else None
    if flag_only or not _entry_has_display_content(entry):
        return None
    return entry


def _base_direction_from_entry(entry: dict) -> str | None:
    """方向継承用に、1回目/defaultのdirectionを取り出す。"""
    if not isinstance(entry, dict):
        return None
    if _is_visits_entry(entry):
        visits = entry.get("visits", {})
        if isinstance(visits, dict) and isinstance(visits.get("1"), dict):
            return _base_direction_from_entry(visits["1"])
    if _is_structured_flag_entry(entry):
        default = entry.get("default", {})
        return default.get("direction") if isinstance(default, dict) else None
    return entry.get("direction")


def _inherit_zone_metadata(guide: dict, base_entry: dict | None) -> dict:
    """訪問回数・ルート・フラグに依存しないエリア単位設定を継承する。"""
    if not isinstance(base_entry, dict):
        return guide
    zone_mini_navi = base_entry.get("mini_navi")
    guide_mini_navi = guide.get("mini_navi")
    result = guide
    if isinstance(zone_mini_navi, dict) and isinstance(guide_mini_navi, dict):
        inherited = {
            key: value
            for key, value in zone_mini_navi.items()
            if key not in guide_mini_navi
        }
        if inherited:
            result = {**result, "mini_navi": {**inherited, **guide_mini_navi}}
    if "league_bonus_reward" not in result:
        reward = normalize_league_bonus_reward(
            base_entry.get("league_bonus_reward")
        )
        if reward:
            result = {**result, "league_bonus_reward": reward}
    return result


def _apply_act2_route_guide(
    guide: dict,
    base_entry: dict | None,
    act2_next_route: str | None,
) -> dict:
    """エリア共通ガイドへ、次ルート固有の差分だけを重ねる。"""
    if not act2_next_route or not isinstance(base_entry, dict):
        return guide
    variants = base_entry.get(ACT2_ROUTE_GUIDES_KEY, {})
    if not isinstance(variants, dict):
        return guide
    override = variants.get(act2_next_route)
    if not isinstance(override, dict):
        return guide

    result = {**guide, **override}
    guide_mini_navi = guide.get("mini_navi")
    override_mini_navi = override.get("mini_navi")
    if isinstance(guide_mini_navi, dict) and isinstance(override_mini_navi, dict):
        result["mini_navi"] = {**guide_mini_navi, **override_mini_navi}
    return result


def _finalize_zone_guide(
    guide: dict,
    base_entry: dict | None,
    act2_next_route: str | None,
) -> dict:
    guide = _inherit_zone_metadata(guide, base_entry)
    return _apply_act2_route_guide(guide, base_entry, act2_next_route)


def get_zone_guide(
    guide_data: dict,
    zone_id: str,
    visit: int = 1,
    config: dict | None = None,
    active_flags: set[str] | None = None,
    act2_next_route: str | None = None,
) -> dict | None:
    """
    ゾーンIDからガイドを検索（ルート対応版 + visits構造 + 構造化フラグ対応）

    新形式:
    {
      "zone_id": {
        "visits": {"1": {...}, "2": {...}},
        "routes": {"library_detour": {"visits": {"1": {...}, "2": {...}}}}
      }
    }

    旧形式の zone_id@2 / zone_id~route@2 も互換で読む。
    フラグが立っている場合は、訪問回数defaultよりフラグガイドを優先する。
    """
    base_entry = guide_data.get(zone_id)
    candidates = _collect_guide_candidates(guide_data, zone_id, visit, config)
    base_direction = _base_direction_from_entry(base_entry) if isinstance(base_entry, dict) else None

    # 非標準ルート選択中は、そのルート内でフラグ分岐→通常ガイドの順に確定する。
    # ベース側（標準ルート）のフラグガイドが別ルートに漏れるのを防ぐ。
    route = _get_route_for_zone(zone_id, config)
    if route and isinstance(base_entry, dict):
        routes = base_entry.get("routes", {})
        route_entry = routes.get(route) if isinstance(routes, dict) else None
        route_candidates = _collect_visit_entries(route_entry, visit) if isinstance(route_entry, dict) else []
        for flag_only in (True, False):
            if flag_only and not active_flags:
                continue
            for entry in route_candidates:
                guide = _resolve_guide_candidate(entry, active_flags, flag_only=flag_only)
                if guide:
                    if "direction" not in guide and base_direction:
                        guide = {**guide, "direction": base_direction}
                    return _finalize_zone_guide(
                        guide, base_entry, act2_next_route,
                    )

        # ルート側が空な場合は標準ガイドへフォールバックするが、
        # 標準ルート専用のフラグ分岐は適用しない。
        active_flags = None

    # 1st pass: フラグが立っている場合は、訪問回数defaultよりフラグガイドを優先する。
    for flag_only in (True, False):
        if flag_only and not active_flags:
            continue
        for entry in candidates:
            guide = _resolve_guide_candidate(entry, active_flags, flag_only=flag_only)
            if not guide:
                continue
            # directionが未設定なら1回目/defaultから継承
            if "direction" not in guide and base_direction:
                guide = {**guide, "direction": base_direction}
            return _finalize_zone_guide(
                guide, base_entry, act2_next_route,
            )

    return None


def get_zone_guide_level(guide_data: dict, zone_id: str, visit: int = 1, config: dict | None = None) -> int | None:
    """訪問回数・ルートに応じたガイド側のレベル上書きを返す。"""
    for entry in _collect_guide_candidates(guide_data, zone_id, visit, config):
        guide = _resolve_guide_candidate(entry, active_flags=None, flag_only=False)
        if isinstance(guide, dict) and guide.get("level"):
            return guide["level"]
    return None


def get_visit_guide_for_edit(guide_data: dict, zone_id: str, visit: int = 1, route: str = "") -> dict:
    """編集UI用: 新visits構造/旧フラットキーの両方から指定visitのガイドを取得。"""
    entry = guide_data.get(zone_id, {})
    if isinstance(entry, dict) and _is_visits_entry(entry):
        container = entry
        if route:
            routes = entry.get("routes", {})
            container = routes.get(route, {}) if isinstance(routes, dict) else {}
        visits = container.get("visits", {}) if isinstance(container, dict) else {}
        guide = visits.get(str(visit), {}) if isinstance(visits, dict) else {}
        return guide if isinstance(guide, dict) else {}
    if not route and visit == 1 and isinstance(entry, dict):
        if _is_structured_flag_entry(entry):
            default_guide = entry.get("default", {})
            return default_guide if isinstance(default_guide, dict) else {}
        if not _entry_has_guide_payload(entry):
            return {}
    key = zone_id if not route and visit == 1 else f"{zone_id}{'~' + route if route else ''}{'@' + str(visit) if visit != 1 else ''}"
    guide = guide_data.get(key, {})
    return guide if isinstance(guide, dict) else {}


def set_visit_guide_for_edit(guide_data: dict, zone_id: str, guide: dict, visit: int = 1, route: str = ""):
    """編集UI用: 指定visitのガイドを新visits構造に保存。"""
    entry = guide_data.get(zone_id)
    if not isinstance(entry, dict) or not _is_visits_entry(entry):
        preserved_meta = {}
        old_base = {}
        if isinstance(entry, dict):
            if _is_structured_flag_entry(entry):
                default_guide = entry.get("default")
                if isinstance(default_guide, dict) and _dict_has_meaningful_content(default_guide):
                    old_base = default_guide
                preserved_meta = {
                    k: v for k, v in entry.items()
                    if k not in {"default", "flags"}
                }
            elif _entry_has_guide_payload(entry):
                guide_keys = {"objective", "layout", "tips", "direction", "summary", "level", "mini_navi", "flags"}
                old_base = {k: v for k, v in entry.items() if k in guide_keys}
                preserved_meta = {k: v for k, v in entry.items() if k not in guide_keys}
            else:
                preserved_meta = dict(entry)
        entry = {**preserved_meta, "visits": {}}
        if old_base:
            entry["visits"]["1"] = old_base
        guide_data[zone_id] = entry

    if route:
        routes = entry.setdefault("routes", {})
        container = routes.setdefault(route, {"visits": {}})
    else:
        container = entry
    visits = container.setdefault("visits", {})
    key = str(visit)
    if guide and any(v for v in guide.values()):
        visits[key] = guide
    else:
        visits.pop(key, None)



DIRECTION_ARROWS = {
    "n": "⬆", "s": "⬇", "e": "➡", "w": "⬅",
    "ne": "⬈", "nw": "⬉", "se": "⬊", "sw": "⬋",
    "none": None,
}


def _safe_html(text: str) -> str:
    """HTMLエスケープしつつ、<span style='color:...'> と </span> だけ許可"""
    escaped = html.escape(text)
    # エスケープされた color span タグを復元
    escaped = re.sub(
        r"&lt;span style=(?:&#x27;|&quot;)\s*color:\s*(#[0-9a-fA-F]{3,8})\s*;?\s*(?:&#x27;|&quot;)\s*&gt;",
        r"<span style='color:\1'>",
        escaped,
        flags=re.IGNORECASE,
    )
    escaped = escaped.replace("&lt;/span&gt;", "</span>")
    # ダブルクォートはHTMLコンテンツ内では無害なので戻す
    escaped = escaped.replace("&quot;", '"')
    escaped = escaped.replace("&#x27;", "'")
    return escaped


def format_guide_html(
    guide: dict,
    font_size: int = 12,
    show_direction: bool = True,
    objective_title: str = "目標",
) -> str:
    """ガイドデータをHTML形式にフォーマット"""
    if not guide:
        return ""
    
    parts = []
    
    # 方向矢印HTMLを先に作っておく（objectiveの後に挿入）
    direction = guide.get("direction", "")
    direction_html = ""
    if show_direction and direction and direction != "none":
        arrow = DIRECTION_ARROWS.get(direction, "")
        if arrow:
            arrow_size = max(font_size * 3, 36)
            direction_html = (
                f"<div style='margin: 4px 0;'>"
                f"<b style='color:#b0ff7b; font-size:{font_size}px;'>🧭 基本方向</b><br>"
                f"<span style='font-size:{arrow_size}px; color:#FF69B4;'>{arrow}</span>"
                f"</div>"
            )
    elif show_direction and direction == "none":
        direction_html = (
            f"<div style='margin: 4px 0;'>"
            f"<b style='color:#b0ff7b; font-size:{font_size}px;'>🧭 基本方向</b><br>"
            f"<span style='font-size:{font_size + 2}px; color:#888888;'>📖 ガイド参照</span>"
            f"</div>"
        )
    
    league_bonus_reward = normalize_league_bonus_reward(
        guide.get("league_bonus_reward")
    )
    if league_bonus_reward:
        reward_html = _safe_html(league_bonus_reward["text"])
        parts.append(
            "<p style='margin:0; padding:4px 8px; "
            "background-color:#123d2b; border:1px solid #57c98b; "
            "border-radius:4px;'>"
            f"<b style='color:#8ff0b4;'>◆ {LEAGUE_BONUS_REWARD_LABEL}</b><br>"
            f"<span style='color:#ffffff;'>{reward_html}</span></p>"
        )

    objective = guide.get("objective", "")
    if objective:
        obj_html = _safe_html(objective.strip()).replace("\n", "<br>")
        obj_html = obj_html.replace("　", "&nbsp;&nbsp;")
        obj_html = obj_html.replace("  ", "&nbsp;&nbsp;")
        parts.append(
            f"<p style='margin:0;'>"
            f"<b style='color:#b0ff7b; font-size:{font_size}px;'>"
            f"📋 {html.escape(objective_title)}</b><br>"
            f"<span style='color:#ffffff;'>{obj_html}</span>"
            f"</p>"
        )
    
    # 目標の後に基本方向を挿入
    if direction_html:
        parts.append(direction_html)
    
    layout = guide.get("layout", "")
    if layout:
        # 改行をbrに変換、全角スペースのインデントを保持
        layout_html = _safe_html(layout.strip()).replace("\n", "<br>")
        layout_html = layout_html.replace("　", "&nbsp;&nbsp;")  # 全角スペース→2つのnbsp
        layout_html = layout_html.replace("  ", "&nbsp;&nbsp;")  # 半角2連続スペースも保持
        parts.append(f"<p style='margin:0;'><b style='color:#b0ff7b;'>🗺️ レイアウト情報</b><br>{layout_html}</p>")

    tips = guide.get("tips", "")
    if tips:
        tips_html = _safe_html(tips.strip()).replace("\n", "<br>")
        tips_html = tips_html.replace("　", "&nbsp;&nbsp;")
        tips_html = tips_html.replace("  ", "&nbsp;&nbsp;")
        parts.append(f"<p style='margin:0;'><b style='color:#b0ff7b;'>💡 Tips / 注意点</b><br><span style='color:#ffffff;'>{tips_html}</span></p>")
    
    return "<span style='font-size:6px; line-height:50%;'><br></span>".join(parts)


POE2_DRAFT_ACTS = (5, 6)
POE2_DRAFT_SLOTS_BY_ACT = {
    5: 19,
    6: 15,
}
POE2_DRAFT_METADATA_KEY = "draft"
POE2_SECOND_VISIT_ZONE_IDS = frozenset({
    "poe2_act5_area05",  # パトロンプラザ
    "poe2_act5_area08",  # 聖なる墓地
    "poe2_act5_area11",  # 堕ちたる屋敷
})
POE2_DRAFT_SECOND_VISIT_SLOT_IDS = frozenset({
    "poe2_draft_act5_slot08",  # 聖なる墓地
    "poe2_draft_act5_slot11",  # 堕ちたる屋敷
})


def poe2_draft_slot_count(act: int) -> int:
    """指定ActのPoE2ドラフトガイドスロット数を返す。"""
    if act not in POE2_DRAFT_SLOTS_BY_ACT:
        raise ValueError(f"unsupported PoE2 draft act: {act}")
    return POE2_DRAFT_SLOTS_BY_ACT[act]


def is_poe2_second_visit_zone(zone_id: str | None) -> bool:
    """PoE2で訪問回数ベース（1回目/2回目）の編集枠を持つゾーンかどうか。"""
    return isinstance(zone_id, str) and (
        zone_id in POE2_SECOND_VISIT_ZONE_IDS
        or zone_id in POE2_DRAFT_SECOND_VISIT_SLOT_IDS
    )


def poe2_draft_slot_id(act: int, slot: int) -> str:
    """PoE2ドラフトガイドスロットの安定IDを返す。"""
    max_slot = poe2_draft_slot_count(act)
    if not 1 <= slot <= max_slot:
        raise ValueError(f"unsupported PoE2 draft slot: {slot}")
    return f"poe2_draft_act{act}_slot{slot:02d}"


def poe2_draft_slot_label(guide_id: str) -> str:
    """下書き枠の人間向け表示名を返す。"""
    parsed = parse_poe2_draft_slot_id(guide_id)
    if parsed is None:
        return guide_id
    act, slot = parsed
    return f"Act {act} 下書き {slot:02d}"


def parse_poe2_draft_slot_id(guide_id: str) -> tuple[int, int] | None:
    """poe2_draft_act{5|6}_slot{NN} を (act, slot) に分解する。"""
    if not isinstance(guide_id, str) or not guide_id.startswith("poe2_draft_act"):
        return None
    parts = guide_id.split("_")
    if len(parts) != 4 or parts[0] != "poe2" or parts[1] != "draft":
        return None
    act_part, slot_part = parts[2], parts[3]
    if not act_part.startswith("act") or not slot_part.startswith("slot"):
        return None
    try:
        act = int(act_part[3:])
        slot = int(slot_part[4:])
    except ValueError:
        return None
    max_slot = POE2_DRAFT_SLOTS_BY_ACT.get(act)
    if max_slot is None or not (1 <= slot <= max_slot):
        return None
    return act, slot


def _dict_has_meaningful_content(data: dict) -> bool:
    if not isinstance(data, dict):
        return False
    for value in data.values():
        if isinstance(value, str):
            if value.strip():
                return True
        elif isinstance(value, dict):
            if _dict_has_meaningful_content(value):
                return True
        elif isinstance(value, list):
            if any(
                (isinstance(item, str) and item.strip())
                or (isinstance(item, dict) and _dict_has_meaningful_content(item))
                or (not isinstance(item, (str, dict)) and bool(item))
                for item in value
            ):
                return True
        elif value:
            return True
    return False


def _has_meaningful_guide_content(entry: dict) -> bool:
    if not isinstance(entry, dict):
        return False
    if _dict_has_meaningful_content(entry.get("default", {})):
        return True
    flags = entry.get("flags")
    if isinstance(flags, dict):
        for flag_entry in flags.values():
            if _dict_has_meaningful_content(flag_entry):
                return True
    visits = entry.get("visits")
    if isinstance(visits, dict):
        for visit_entry in visits.values():
            if _dict_has_meaningful_content(visit_entry):
                return True
    routes = entry.get("routes")
    if isinstance(routes, dict):
        for route_entry in routes.values():
            if _dict_has_meaningful_content(route_entry):
                return True
    return False


def get_poe2_draft_provisional_name(guide_data: dict, guide_id: str) -> str:
    """ドラフトスロットの仮名を返す。"""
    if not isinstance(guide_data, dict):
        return ""
    entry = guide_data.get(guide_id)
    if not isinstance(entry, dict):
        return ""
    metadata = entry.get(POE2_DRAFT_METADATA_KEY, {})
    if not isinstance(metadata, dict):
        return ""
    name = metadata.get("provisional_name", "")
    return name if isinstance(name, str) else ""


def upsert_poe2_draft_entry(
    guide_data: dict,
    guide_id: str,
    provisional_name: str | None = None,
) -> bool:
    """PoE2ドラフトスロットをスパースに更新・整理する。変更があればTrueを返す。"""
    parsed = parse_poe2_draft_slot_id(guide_id)
    if parsed is None or not isinstance(guide_data, dict):
        return False
    act, slot = parsed
    existing = guide_data.get(guide_id)
    entry = dict(existing) if isinstance(existing, dict) else {}

    if provisional_name is not None:
        name = provisional_name.strip()
    else:
        metadata = entry.get(POE2_DRAFT_METADATA_KEY, {})
        raw_name = (
            metadata.get("provisional_name", "")
            if isinstance(metadata, dict)
            else ""
        )
        name = raw_name.strip() if isinstance(raw_name, str) else ""

    if isinstance(entry.get("visits"), dict) and not entry["visits"]:
        entry.pop("visits", None)

    has_guide = _has_meaningful_guide_content(entry)
    if not name and not has_guide:
        if guide_id in guide_data:
            del guide_data[guide_id]
            return True
        return False

    entry[POE2_DRAFT_METADATA_KEY] = {
        "is_draft": True,
        "act": act,
        "slot": slot,
        "provisional_name": name,
    }

    if existing == entry:
        return False
    guide_data[guide_id] = entry
    return True
