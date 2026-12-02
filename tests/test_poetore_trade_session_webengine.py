"""Opt-in real Qt WebEngine smoke test for the Trade2 action bridge."""

import json
import os

import pytest
from PySide6.QtCore import QUrl

from src.poetore.poe2.trade_session import Poe2TradeSession

pytestmark = pytest.mark.skipif(
    os.environ.get("POENAVI_WEBENGINE_SMOKE") != "1",
    reason="set POENAVI_WEBENGINE_SMOKE=1 to run the real WebEngine smoke test",
)


def test_trade_session_real_webengine_researches_then_posts_action_once(qapp, qtbot):
    session = Poe2TradeSession()
    view = session.browser_view
    html = """
    <html><body><script>
    window.__calls = [];
    window.fetch = async (url, options = {}) => {
      window.__calls.push({
        url,
        method: options.method || 'GET',
        xrw: (options.headers || {})['X-Requested-With'] || null
      });
      if (url.startsWith('/api/trade2/search/')) {
        return {status: 200, ok: true, json: async () => ({id: 'auth-query'})};
      }
      if (url === '/api/trade2/whisper') {
        return {status: 200, ok: true, json: async () => ({success: true})};
      }
      return {
        status: 200,
        ok: true,
        json: async () => ({result: [{listing: {whisper_token: 'secret-token-value'}}]})
      };
    };
    </script></body></html>
    """
    with qtbot.waitSignal(view.loadFinished, timeout=10_000):
        view.setHtml(html, QUrl("https://www.pathofexile.com/"))

    statuses = []
    session.status_changed.connect(statuses.append)
    payload = {
        "query": {"status": {"option": "securable"}},
        "sort": {"price": "asc"},
    }
    with qtbot.waitSignal(session.action_succeeded, timeout=10_000):
        session.request_hideout(
            "listing-id", "Standard", payload, "https://example.invalid"
        )

    result = []
    view.page().runJavaScript("JSON.stringify(window.__calls)", result.append)
    qtbot.waitUntil(lambda: bool(result), timeout=5_000)
    assert json.loads(result[0]) == [
        {
            "url": "/api/trade2/search/poe2/Standard",
            "method": "POST",
            "xrw": "XMLHttpRequest",
        },
        {
            "url": (
                "/api/trade2/fetch/listing-id?query=auth-query&realm=poe2"
            ),
            "method": "GET",
            "xrw": "XMLHttpRequest",
        },
        {
            "url": "/api/trade2/whisper",
            "method": "POST",
            "xrw": "XMLHttpRequest",
        },
    ]
    assert statuses[-1] == "隠れ家への移動をリクエストしました"
    assert "状態: success" in session.diagnostic_text()
    assert "処理段階: action" in session.diagnostic_text()
    assert "移動token種別: whisper_token" in session.diagnostic_text()
    assert "secret-token-value" not in session.diagnostic_text()
    session.close()
    session.deleteLater()
    qtbot.wait(50)
