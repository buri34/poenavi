from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src.ui.main_window import MainWindow
from src.utils.log_watcher import LogWatcher
from src.utils.poe2_dialogue_warning import (
    CHECKPOINTS, Poe2DialogueWarning, WARNING_SHOWN_KEY, WARNING_TEXT,
)
from src.utils.poe_version_data import POE2


@pytest.mark.parametrize("flag,start,end", CHECKPOINTS)
def test_fresh_observation_warns_once_only_if_dialogue_was_not_seen(flag, start, end):
    monitor = Poe2DialogueWarning()
    assert not monitor.enter(end, {}, set())  # Started after the boss.
    assert not monitor.enter(start, {}, set())
    assert not monitor.enter(end, {}, set())

    monitor.reset()
    assert not monitor.enter(start, {}, set())
    assert monitor.enter(end, {}, set())
    assert not monitor.enter(end, {}, set())

    monitor.reset()
    assert not monitor.enter(start, {}, set())
    monitor.heard(flag)
    assert not monitor.enter(end, {}, set())


@pytest.mark.parametrize("visited", [1, 2])
def test_saved_visits_prevent_revisit_warning(visited):
    _, start, end = CHECKPOINTS[0]
    for zone in (start, end):
        monitor = Poe2DialogueWarning()
        assert not monitor.enter(start, {zone: visited}, set())
        assert not monitor.enter(end, {zone: visited}, set())


def test_live_login_discards_pending_evidence():
    watcher = LogWatcher()
    monitor = Poe2DialogueWarning()
    watcher.observation_reset.connect(monitor.reset)
    _, start, end = CHECKPOINTS[0]
    monitor.enter(start, {}, set())
    watcher._parse_line("2026/12/27 [INFO Client 42] Connecting to login server at 127.0.0.1:20481")
    assert not monitor.enter(end, {}, set())


def test_live_warning_is_shared_across_bosses_and_restarts(monkeypatch):
    popup = Mock()
    save = Mock()
    monkeypatch.setattr("src.ui.main_window.QMessageBox", popup)
    monkeypatch.setattr("src.ui.main_window.ConfigManager.save_config", save)
    saved_config = {}

    _, hartlin_start, hartlin_end = CHECKPOINTS[-2]
    _, tavakai_start, tavakai_end = CHECKPOINTS[-1]
    assert hartlin_end == tavakai_start

    def window(config):
        return SimpleNamespace(
            poe_version=POE2, config=config, _restoring=False,
            log_watcher=SimpleNamespace(replaying_after_reset=False),
            _dialogue_warning=Poe2DialogueWarning(), _get_zone_id=lambda name: name,
            zone_visit_counts={}, progress_flags=set(),
        )

    w = window(saved_config)
    MainWindow._observe_dialogue_checkpoint(w, hartlin_start)
    w.log_watcher.replaying_after_reset = True
    MainWindow._observe_dialogue_checkpoint(w, hartlin_end)
    popup.assert_not_called()
    w.log_watcher.replaying_after_reset = False
    MainWindow._observe_dialogue_checkpoint(w, hartlin_end)
    assert popup.call_args.args[2] == WARNING_TEXT
    popup.return_value.open.assert_called_once()
    save.assert_called_once_with({WARNING_SHOWN_KEY: True})
    assert w.progress_flags == set()

    for candidate in (w, window(dict(saved_config))):
        MainWindow._observe_dialogue_checkpoint(candidate, tavakai_start)
        MainWindow._observe_dialogue_checkpoint(candidate, tavakai_end)
    assert popup.call_count == 1
