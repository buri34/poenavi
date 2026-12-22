"""PoEバージョン別の進行・ラップ・クリアメッセージ定義"""

from src.utils.poe_version_data import POE1, POE2

AUTO_LAP_TRIGGERS = {
    POE1: {
        "南の森": 1, "The Southern Forest": 1,
        "サーン市街": 2, "The City of Sarn": 2,
        "水道橋": 3, "The Aqueduct": 3,
        "奴隷収容所": 4, "The Slave Pens": 4,
        "橋の野営地": 6, "The Bridge Encampment": 6,
        "サーンの城壁": 7, "The Sarn Ramparts": 7,
        "血の水道橋": 8, "The Blood Aqueduct": 8,
        "オリアスの船着場": 9, "Oriath Docks": 9,
    },
    POE2: {
        "ヴァスティリ郊外": 1,
        "Vastiri Outskirts": 1,
        "砂原の沼地": 2,
        "Sandswept Marsh": 2,
        "キングスマーチ": 3,
        "Kingsmarch": 3,
        "残骸": 5,
        "All That Remains": 5,
        "ジッグラトの避難所": 10,
        "The Ziggurat Refuge": 10,
    },
}

CLEAR_MESSAGES = {
    POE1: {
        "final": (
            '<div style="text-align: center; padding: 20px;">'
            '<span style="font-size: 24px; color: #ffd700;">🎉</span><br>'
            '<span style="font-size: 18px; color: #ffd700; font-weight: bold;">'
            'Act10クリア！おつかれさまでした</span><br><br>'
            '<span style="font-size: 13px; color: #b0ffb0;">'
            'チャットコマンドに「/passives」を入力して、パッシブポイントの取り忘れがないかチェックしましょう。<br>'
            'Act2のバンディットクエストで全員倒していれば24pt、それ以外は23ptになっていればOK</span>'
            '</div>'
        )
    },
    POE2: {
        "final": (
            '<div style="text-align: center; padding: 20px;">'
            '<span style="font-size: 18px; color: #ffd700; font-weight: bold;">'
            '🎉キャンペーンクリア！</span><br><br>'
            '<span style="font-size: 18px; color: #e0e0e0;">'
            'パッシブツリーを確認し、パッシブポイントの取り忘れがないかチェックしましょう。<br>'
            '右上の武器セットポイントが24になっていればOK</span>'
            '</div>'
        )
    },
}

SPECIAL_LAP_EVENTS = {
    POE1: {
        "kitava_act5": 5,
        "final_clear": 10,
    },
    POE2: {
        "act4_clear": 4,
        "act6_clear": 6,
        "final_clear": 10,
    },
}

POE2_PRE_1_0_LAP_COUNT = 8
POE2_1_0_INSERTED_LAPS = 2


def migrate_poe2_pre_1_0_timer_state(saved: dict) -> dict:
    """Act5・6追加前の8枠タイマーを1.0の10枠配置へ移行する。"""
    lap_times = saved.get("lap_times")
    if not isinstance(lap_times, list) or len(lap_times) != POE2_PRE_1_0_LAP_COUNT:
        return saved

    migrated = dict(saved)
    migrated["lap_times"] = [
        *lap_times[:4],
        None,
        None,
        *lap_times[4:],
    ]
    record_order = saved.get("lap_record_order", [])
    if isinstance(record_order, list):
        migrated["lap_record_order"] = [
            lap if lap <= 4 else lap + POE2_1_0_INSERTED_LAPS
            for lap in record_order
            if isinstance(lap, int)
        ]
    current_act = saved.get("current_act", 1)
    if isinstance(current_act, int) and current_act > 4:
        migrated["current_act"] = current_act + POE2_1_0_INSERTED_LAPS
    return migrated


def get_auto_lap_triggers(poe_version: str) -> dict:
    return AUTO_LAP_TRIGGERS.get(poe_version, {})


def get_clear_message(poe_version: str, key: str = "final") -> str:
    return CLEAR_MESSAGES.get(poe_version, {}).get(key, "")


def get_special_lap_event(poe_version: str, key: str):
    return SPECIAL_LAP_EVENTS.get(poe_version, {}).get(key)
