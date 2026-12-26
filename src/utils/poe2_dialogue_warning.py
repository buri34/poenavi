"""Detect missing boss dialogue without modifying campaign progress."""

from collections.abc import Collection, Mapping

WARNING_SHOWN_KEY = "poe2_dialogue_warning_shown"
WARNING_TEXT = (
    "ボスの会話ログを確認できませんでした。会話ログ設定をONにするとより適切なガイド案内が可能になります。\n"
    "（設定変更方法：オプション⇒「UI」タブ⇒「チャット」カテゴリ⇒「会話内容をチャットに表示」にチェック）"
)

# Flag, boss area, first downstream area used for the warning.
CHECKPOINTS = (
    ("act1_rustking_dead", "poe2_act1_area05", "poe2_act1_area07"),
    ("act1_draven_dead", "poe2_act1_area09", "poe2_act1_area10"),
    ("act1_asinia_dead", "poe2_act1_area08", "poe2_act1_area10"),
    ("act3_queenfilth_dead", "poe2_act3_area12", "poe2_act3_area13"),
    ("act4_hartlin_dead", "poe2_act4_area04", "poe2_act4_area16"),
    ("act4_tavakai_dead", "poe2_act4_area16", "poe2_act5_area01"),
)


class Poe2DialogueWarning:
    def __init__(self):
        self.reset()

    def reset(self) -> None:
        self._pending: set[str] = set()
        self._seen: set[str] = set()
        self._heard: set[str] = set()

    def heard(self, flag: str) -> None:
        self._heard.add(flag)
        self._pending.discard(flag)

    def enter(
        self, zone_id: str, visits: Mapping[str, int], flags: Collection[str],
    ) -> bool:
        if zone_id in self._seen:
            return False
        self._seen.add(zone_id)
        missing = False
        for flag, start, end in CHECKPOINTS:
            if zone_id == end:
                if flag in self._pending and flag not in flags and not visits.get(end):
                    missing = True
                self._pending.discard(flag)
            if zone_id == start and (
                flag not in flags and flag not in self._heard
                and not visits.get(start) and not visits.get(end) and end not in self._seen
            ):
                self._pending.add(flag)
        return missing
