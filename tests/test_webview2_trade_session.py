import json
from types import SimpleNamespace

from src.poetore.poe2.webview2_trade_session import WebView2TradeSession


class _ExitedProcess:
    def poll(self):
        return 0


def test_webview2_trade_session_reports_success_and_cleans_request(qapp, tmp_path):
    request_path = tmp_path / "request.json"
    result_path = tmp_path / "result.json"
    request_path.write_text("{}", encoding="utf-8")

    def launcher(_listing_id, _league, _payload):
        return SimpleNamespace(
            process=_ExitedProcess(),
            request_path=request_path,
            result_path=result_path,
        )

    session = WebView2TradeSession(launcher=launcher)
    statuses = []
    successes = []
    session.status_changed.connect(statuses.append)
    session.action_succeeded.connect(lambda: successes.append(True))

    session.request_hideout("listing-id", "Standard", {"query": {}}, "")
    result_path.write_text(json.dumps({
        "status": "success",
        "stage": "action",
        "hasPoeSession": True,
        "currentHost": "www.pathofexile.com",
    }), encoding="utf-8")
    session._poll_result()

    assert statuses[-1] == "隠れ家への移動をリクエストしました"
    assert successes == [True]
    assert "状態: success" in session.diagnostic_text()
    assert "POESESSID: 検出あり" in session.diagnostic_text()
    assert not request_path.exists()
    assert not result_path.exists()
