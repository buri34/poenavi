"""Blocking bridge to the persistent WebView2 authenticated Trade2 session."""

from __future__ import annotations

import json
import math
import threading
import time
from collections.abc import Callable

from src.poetore.performance import record_trade_api_event
from src.poetore.trade import TradeApiError, TradeSearchCancelled

from .webview2_login_poc import run_resident_browser_request

AUTH_SETTING_KEY = "authenticated_price_search"
_RATE_LIMITED_OPERATIONS = frozenset({"search", "fetch"})
_rate_limit_lock = threading.Lock()
_rate_limit_until = 0.0


def _retry_after_seconds(value) -> int:
    try:
        seconds = float(str(value).strip())
    except (TypeError, ValueError):
        return 0
    if not math.isfinite(seconds) or seconds <= 0:
        return 0
    return max(1, math.ceil(seconds))


def _remember_rate_limit(result: dict) -> int:
    global _rate_limit_until
    seconds = _retry_after_seconds(result.get("retryAfter", ""))
    if seconds:
        with _rate_limit_lock:
            _rate_limit_until = max(_rate_limit_until, time.monotonic() + seconds)
    return _remaining_rate_limit_seconds()


def _remaining_rate_limit_seconds() -> int:
    global _rate_limit_until
    with _rate_limit_lock:
        remaining = _rate_limit_until - time.monotonic()
        if remaining <= 0:
            _rate_limit_until = 0.0
            return 0
        return max(1, math.ceil(remaining))


def _clear_rate_limit_for_tests() -> None:
    global _rate_limit_until
    with _rate_limit_lock:
        _rate_limit_until = 0.0


def _rate_limit_message(remaining_seconds: int) -> str:
    if remaining_seconds:
        return (
            "認証済み価格検索が利用制限に達しました。"
            f"{remaining_seconds}秒後に再実行してください。"
        )
    return (
        "認証済み価格検索が利用制限に達しました。"
        "しばらく待ってから再実行してください。"
    )


def authenticated_search_enabled(config: dict | None) -> bool:
    poetore = config.get("poetore") if isinstance(config, dict) else None
    settings = poetore.get(AUTH_SETTING_KEY) if isinstance(poetore, dict) else None
    return bool(isinstance(settings, dict) and settings.get("enabled", False))


def normalized_authenticated_search_settings(value) -> dict:
    return {"enabled": bool(value.get("enabled", False))} if isinstance(value, dict) else {
        "enabled": False,
    }


def _cleanup_launch(launch) -> None:
    for path in (launch.request_path, launch.result_path):
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass


def run_browser_request(
    operation: str,
    *,
    cancelled: Callable[[], bool] | None = None,
    timeout_seconds: float = 600,
    launcher=None,
    **values,
) -> dict:
    """Run one request while keeping session-cookie values inside C#."""
    if operation in _RATE_LIMITED_OPERATIONS:
        remaining_seconds = _remaining_rate_limit_seconds()
        if remaining_seconds:
            record_trade_api_event(
                "authenticated_rate_limit_blocked",
                retry_after_seconds=remaining_seconds,
            )
            raise TradeApiError(_rate_limit_message(remaining_seconds))
    if launcher is None:
        try:
            return run_resident_browser_request(
                operation,
                cancelled=cancelled,
                timeout_seconds=timeout_seconds,
                **values,
            )
        except (OSError, RuntimeError, TimeoutError) as error:
            raise TradeApiError(str(error)) from error
    launch = launcher(operation, **values)
    deadline = time.monotonic() + max(1.0, float(timeout_seconds))
    try:
        while time.monotonic() < deadline:
            if cancelled is not None and cancelled():
                if launch.process.poll() is None:
                    launch.process.terminate()
                raise TradeSearchCancelled
            if launch.result_path.is_file():
                try:
                    result = json.loads(
                        launch.result_path.read_text(encoding="utf-8-sig")
                    )
                except (OSError, json.JSONDecodeError):
                    time.sleep(0.05)
                    continue
                if isinstance(result, dict) and result.get("status"):
                    return result
            if launch.process.poll() is not None:
                raise TradeApiError("認証用ブラウザが結果を返さず終了しました。")
            time.sleep(0.05)
        if launch.process.poll() is None:
            launch.process.terminate()
        raise TradeApiError("認証用ブラウザの処理がタイムアウトしました。")
    finally:
        _cleanup_launch(launch)


def require_successful_trade_result(result: dict) -> dict:
    status = str(result.get("status", ""))
    if status == "success":
        return result
    safe_status = status if status in {
        "login_required", "closed_before_request", "rate_limited",
        "search_error", "fetch_error", "network_error", "launcher_error",
    } else "unknown"
    stage = str(result.get("stage", ""))
    safe_stage = stage if stage in {
        "browser", "cookie", "search", "fetch", "request", "protocol",
    } else "unknown"
    error_type = str(result.get("errorType", ""))
    safe_error_type = (
        error_type if len(error_type) <= 80
        and error_type.replace(".", "").replace("_", "").isalnum()
        else "unknown"
    )
    diagnostics = {}
    http_status = result.get("httpStatus")
    if type(http_status) is int and 100 <= http_status <= 599:
        diagnostics["http_status"] = http_status
    api_error_code = result.get("apiErrorCode")
    if type(api_error_code) is int and 0 <= api_error_code <= 65535:
        diagnostics["api_error_code"] = api_error_code
    reason = result.get("apiErrorReason")
    if reason in ("query_too_complex", "unclassified_api_error", "missing_query_id"):
        diagnostics["api_error_reason"] = reason
    message = result.get("apiErrorMessage")
    if status == "search_error" and isinstance(message, str) and len(message) <= 2048:
        # The helper has already masked all non-allowlisted upstream tokens.
        if message and all(c.isascii() and (c.isalpha() or c in " _[]!?,.:;") for c in message):
            diagnostics["api_error_message"] = message
    record_trade_api_event(
        "authenticated_browser_failure",
        status=safe_status,
        stage=safe_stage,
        error_type=safe_error_type,
        **diagnostics,
    )
    if status == "rate_limited":
        raise TradeApiError(_rate_limit_message(_remember_rate_limit(result)))
    messages = {
        "login_required": "公式サイトへログインしてください。",
        "closed_before_request": "ログインまたは認証検索が完了する前に画面が閉じられました。",
        "search_error": "認証済み価格検索を実行できませんでした。",
        "fetch_error": "認証済み価格検索の出品情報を取得できませんでした。",
        "network_error": "認証用ブラウザで通信に失敗しました。",
    }
    raise TradeApiError(messages.get(status, "認証済み価格検索に失敗しました。"))
