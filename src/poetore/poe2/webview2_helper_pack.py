"""Download and install the optional WebView2 authenticated-search helper."""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tempfile
import threading
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from PySide6.QtCore import QObject, Signal

from src.update.artifacts import (
    DownloadCancelled,
    download_file,
    parse_checksum,
    verify_sha256,
)

PACK_VERSION = "1.0.0-r1"
PACK_RELEASE_TAG = "webview2-helper-v1.0.0-r1"
PACK_RELEASE_ARCHIVE_SHA256 = (
    "4432a58ec038960b89eb6a908de9df965f3a7e11189717087335ae27e134cafb"
)
PACK_ASSET_NAME = "PoENavi-WebView2Helper.zip"
PACK_CHECKSUM_NAME = f"{PACK_ASSET_NAME}.sha256"
PACK_ARCHIVE_ROOT = "PoENavi-WebView2Helper"
PACK_DIR_ENV = "POENAVI_WEBVIEW2_HELPER_PACK_DIR"
PACK_URL_ENV = "POENAVI_WEBVIEW2_HELPER_PACK_BASE_URL"
HELPER_RELATIVE_PATH = (
    Path("PoENaviWebView2LoginPoc") / "PoENaviWebView2LoginPoc.exe"
)
MAX_PACK_ENTRIES = 1_000
MAX_PACK_UNCOMPRESSED_SIZE = 256 * 1024 * 1024
MAX_PACK_SINGLE_FILE_SIZE = 192 * 1024 * 1024
MAX_PACK_COMPRESSION_RATIO = 100
REQUIRED_PATHS = (
    "PoENaviWebView2LoginPoc/PoENaviWebView2LoginPoc.exe",
    "PoENaviWebView2LoginPoc/source.sha256",
    "README.md",
    "THIRD_PARTY_LICENSES/.NET-8-runtime/LICENSE.txt",
    "THIRD_PARTY_LICENSES/Microsoft-WebView2-SDK-1.0.4370.26/LICENSE.txt",
    "THIRD_PARTY_LICENSES/Microsoft-WebView2-SDK-1.0.4370.26/NOTICE.txt",
)


def _default_pack_parent() -> Path:
    configured = os.environ.get(PACK_DIR_ENV)
    if configured:
        return Path(configured).expanduser().resolve()
    if sys.platform == "win32":
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            return Path(local_app_data) / "PoENavi" / "helper-packs"
        return Path.home() / "AppData" / "Local" / "PoENavi" / "helper-packs"
    return Path(tempfile.gettempdir()) / "PoENavi" / "helper-packs"


def pack_install_dir() -> Path:
    return _default_pack_parent() / f"webview2-helper-{PACK_VERSION}"


def installed_helper_path() -> Path | None:
    return _installed_helper_for(PACK_VERSION, PACK_RELEASE_TAG, PACK_RELEASE_ARCHIVE_SHA256)


def legacy_pack_needs_update() -> bool:
    return (
        PACK_VERSION != "1.0.0-r1"
        and installed_helper_path() is None
        and _installed_helper_for(
            "1.0.0-r1", "webview2-helper-v1.0.0-r1",
            "4432a58ec038960b89eb6a908de9df965f3a7e11189717087335ae27e134cafb",
        ) is not None
    )


def _installed_helper_for(version: str, tag: str, archive_hash: str) -> Path | None:
    root = _default_pack_parent() / f"webview2-helper-{version}"
    marker = root / ".installed.json"
    helper = root / HELPER_RELATIVE_PATH
    try:
        payload = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return None
    if (
        not isinstance(payload, dict)
        or payload.get("pack_version") != version
        or payload.get("pack_release_tag") != tag
        or str(payload.get("archive_sha256", "")).lower() != archive_hash
        or not helper.is_file()
    ):
        return None
    return helper


def pack_is_installed() -> bool:
    return installed_helper_path() is not None


def pack_asset_urls() -> tuple[str, str]:
    override = os.environ.get(PACK_URL_ENV, "").strip().rstrip("/")
    base = override or (
        "https://github.com/buri34/poenavi/releases/download/"
        f"{PACK_RELEASE_TAG}"
    )
    return f"{base}/{PACK_ASSET_NAME}", f"{base}/{PACK_CHECKSUM_NAME}"


def _cleanup_stale_work_dirs(parent: Path) -> None:
    for pattern in ("webview2-download-*", "webview2-install-*"):
        for candidate in parent.glob(pattern):
            if candidate.is_dir():
                shutil.rmtree(candidate, ignore_errors=True)


def _validate_pack_archive(path: Path) -> None:
    required = {f"{PACK_ARCHIVE_ROOT}/{name}" for name in REQUIRED_PATHS}
    with zipfile.ZipFile(path) as archive:
        entries = archive.infolist()
        if len(entries) > MAX_PACK_ENTRIES:
            raise ValueError("WebView2ヘルパーのファイル数が上限を超えています")
        names: set[str] = set()
        total_size = 0
        for info in entries:
            name = info.filename.replace("\\", "/")
            pure_path = PurePosixPath(name)
            if (
                not pure_path.parts
                or pure_path.is_absolute()
                or ".." in pure_path.parts
                or re.match(r"^[A-Za-z]:", name)
            ):
                raise ValueError(f"WebView2ヘルパーに危険なパスがあります: {name}")
            if pure_path.parts[0] != PACK_ARCHIVE_ROOT:
                raise ValueError(
                    f"WebView2ヘルパーの配置が不正です: {name}"
                )
            unix_mode = info.external_attr >> 16
            if unix_mode and (unix_mode & 0o170000) == 0o120000:
                raise ValueError("WebView2ヘルパーにリンクが含まれています")
            if info.file_size > MAX_PACK_SINGLE_FILE_SIZE:
                raise ValueError("WebView2ヘルパー内のファイルが大きすぎます")
            total_size += info.file_size
            if total_size > MAX_PACK_UNCOMPRESSED_SIZE:
                raise ValueError("WebView2ヘルパーの展開後サイズが上限を超えています")
            if info.file_size >= 1024 * 1024:
                ratio = info.file_size / max(info.compress_size, 1)
                if ratio > MAX_PACK_COMPRESSION_RATIO:
                    raise ValueError("WebView2ヘルパーに異常な圧縮率のファイルがあります")
            normalized_name = name.rstrip("/")
            if normalized_name in names:
                raise ValueError(
                    f"WebView2ヘルパーに重複したパスがあります: {name}"
                )
            names.add(normalized_name)
        missing = sorted(required - names)
        if missing:
            raise ValueError("WebView2ヘルパーの必須ファイルが不足しています")


def install_pack_archive(
    archive_path: Path,
    expected_sha256: str | None = None,
    *,
    destination: Path | None = None,
) -> Path:
    destination = destination or pack_install_dir()
    expected = (expected_sha256 or PACK_RELEASE_ARCHIVE_SHA256).lower()
    if expected != PACK_RELEASE_ARCHIVE_SHA256:
        raise ValueError("WebView2ヘルパーの固定SHA-256が一致しません")
    if not verify_sha256(archive_path, expected):
        raise ValueError("WebView2ヘルパーのSHA-256が一致しません")
    _validate_pack_archive(archive_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary_root = Path(
        tempfile.mkdtemp(prefix="webview2-install-", dir=destination.parent)
    )
    backup = destination.with_name(f"{destination.name}.previous")
    try:
        with zipfile.ZipFile(archive_path) as archive:
            archive.extractall(temporary_root)
        payload_root = temporary_root / PACK_ARCHIVE_ROOT
        if not (payload_root / HELPER_RELATIVE_PATH).is_file():
            raise ValueError("WebView2ヘルパーを展開できませんでした")
        marker = {
            "pack_version": PACK_VERSION,
            "pack_release_tag": PACK_RELEASE_TAG,
            "archive_sha256": PACK_RELEASE_ARCHIVE_SHA256,
        }
        (payload_root / ".installed.json").write_text(
            json.dumps(marker, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        if not destination.exists() and backup.exists():
            backup.replace(destination)
        elif backup.exists():
            shutil.rmtree(backup)
        if destination.exists():
            destination.replace(backup)
        payload_root.replace(destination)
        shutil.rmtree(backup, ignore_errors=True)
        return destination
    except Exception:
        if not destination.exists() and backup.exists():
            backup.replace(destination)
        raise
    finally:
        shutil.rmtree(temporary_root, ignore_errors=True)


def download_and_install_pack(
    *,
    progress: Callable[[int, int], None] = lambda _done, _total: None,
    phase: Callable[[str], None] = lambda _phase: None,
    cancelled: Callable[[], bool] = lambda: False,
    downloader=download_file,
) -> Path:
    archive_url, checksum_url = pack_asset_urls()
    parent = _default_pack_parent()
    parent.mkdir(parents=True, exist_ok=True)
    _cleanup_stale_work_dirs(parent)
    with tempfile.TemporaryDirectory(prefix="webview2-download-", dir=parent) as work:
        work_dir = Path(work)
        phase("checking")
        checksum_path = downloader(
            checksum_url,
            work_dir / PACK_CHECKSUM_NAME,
            lambda _done, _total: None,
            cancelled,
        )
        published = parse_checksum(
            checksum_path.read_text(encoding="utf-8"),
            filename=PACK_ASSET_NAME,
        )
        if published.lower() != PACK_RELEASE_ARCHIVE_SHA256:
            raise ValueError("WebView2ヘルパーの公開SHA-256が固定値と一致しません")
        if cancelled():
            raise DownloadCancelled()
        phase("downloading")
        archive_path = downloader(
            archive_url,
            work_dir / PACK_ASSET_NAME,
            progress,
            cancelled,
        )
        if cancelled():
            raise DownloadCancelled()
        phase("installing")
        return install_pack_archive(archive_path)


@dataclass(frozen=True)
class HelperPackStatus:
    state: str
    detail: str = ""
    done: int = 0
    total: int = 0


class WebView2HelperPackController(QObject):
    """Background installer started only after the user opts in."""

    status_changed = Signal(object)

    def __init__(self, parent=None, *, worker=download_and_install_pack):
        super().__init__(parent)
        self._worker = worker
        self._cancel = threading.Event()
        self._running = False
        self._closed = False
        self._lock = threading.Lock()
        self.status = HelperPackStatus("ready" if pack_is_installed() else "idle")

    def _publish(self, state: str, detail: str = "", done: int = 0, total: int = 0):
        if self._closed:
            return
        self.status = HelperPackStatus(state, detail, done, total)
        self.status_changed.emit(self.status)

    def ensure_started(self) -> None:
        if self._closed:
            return
        if pack_is_installed():
            self._publish("ready")
            return
        with self._lock:
            if self._running:
                return
            self._running = True
        self._cancel.clear()

        def run():
            outcome = HelperPackStatus("ready")
            try:
                self._worker(
                    progress=lambda done, total: self._publish(
                        "downloading", done=done, total=total
                    ),
                    phase=lambda value: self._publish(value),
                    cancelled=self._cancel.is_set,
                )
            except DownloadCancelled:
                outcome = HelperPackStatus("idle")
            except Exception as exc:  # noqa: BLE001 - worker boundary
                outcome = HelperPackStatus("error", str(exc))
            finally:
                with self._lock:
                    self._running = False
                self._publish(outcome.state, outcome.detail)

        threading.Thread(
            target=run,
            name="webview2-helper-pack-download",
            daemon=True,
        ).start()

    def close(self) -> None:
        self._closed = True
        self._cancel.set()
