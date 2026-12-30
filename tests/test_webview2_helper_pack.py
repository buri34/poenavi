import hashlib
import json
import shutil
import zipfile

import pytest

from src.poetore.poe2.webview2_helper_pack import (
    HELPER_RELATIVE_PATH,
    PACK_ARCHIVE_ROOT,
    PACK_ASSET_NAME,
    PACK_RELEASE_ARCHIVE_SHA256,
    PACK_RELEASE_TAG,
    PACK_VERSION,
    REQUIRED_PATHS,
    DownloadCancelled,
    WebView2HelperPackController,
    download_and_install_pack,
    install_pack_archive,
    installed_helper_path,
    pack_asset_urls,
    pack_is_installed,
)


class _ImmediateThread:
    def __init__(self, *, target, **_kwargs):
        self._target = target

    def start(self):
        self._target()


def make_pack(path, *, unsafe_name=None, duplicate_helper=False):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for relative in REQUIRED_PATHS:
            name = unsafe_name if relative.endswith(".exe") and unsafe_name else (
                f"{PACK_ARCHIVE_ROOT}/{relative}"
            )
            archive.writestr(name, b"helper" if relative.endswith(".exe") else b"data")
            if duplicate_helper and relative.endswith(".exe"):
                archive.writestr(name, b"duplicate")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_pack_asset_urls_are_pinned_to_immutable_release_and_sha():
    archive, checksum = pack_asset_urls()

    assert archive.endswith(f"/{PACK_RELEASE_TAG}/{PACK_ASSET_NAME}")
    assert checksum.endswith(f"/{PACK_RELEASE_TAG}/{PACK_ASSET_NAME}.sha256")
    assert len(PACK_RELEASE_ARCHIVE_SHA256) == 64
    assert PACK_RELEASE_TAG == "webview2-helper-v1.0.0-r2"
    assert PACK_RELEASE_ARCHIVE_SHA256 == (
        "d43b6384d7935aa007aa14d6d26dd1f325f57f4de1e82e399a5405b39c52de9b"
    )


def test_pack_install_is_atomic_and_reusable(tmp_path, monkeypatch):
    parent = tmp_path / "packs"
    monkeypatch.setenv("POENAVI_WEBVIEW2_HELPER_PACK_DIR", str(parent))
    archive = tmp_path / PACK_ASSET_NAME
    make_pack(archive)
    monkeypatch.setattr(
        "src.poetore.poe2.webview2_helper_pack.PACK_RELEASE_ARCHIVE_SHA256",
        hashlib.sha256(archive.read_bytes()).hexdigest(),
    )

    installed = install_pack_archive(
        archive, hashlib.sha256(archive.read_bytes()).hexdigest()
    )

    assert installed == parent / f"webview2-helper-{PACK_VERSION}"
    assert pack_is_installed()
    assert installed_helper_path() == installed / HELPER_RELATIVE_PATH
    marker = json.loads((installed / ".installed.json").read_text(encoding="utf-8"))
    assert marker["pack_release_tag"] == PACK_RELEASE_TAG
    assert marker["archive_sha256"] == hashlib.sha256(archive.read_bytes()).hexdigest()


def test_pack_install_rejects_hash_mismatch_without_replacing_existing(tmp_path):
    destination = tmp_path / "installed"
    destination.mkdir()
    sentinel = destination / "keep.txt"
    sentinel.write_text("old", encoding="utf-8")
    archive = tmp_path / PACK_ASSET_NAME
    make_pack(archive)

    with pytest.raises(ValueError, match="固定SHA-256"):
        install_pack_archive(archive, "0" * 64, destination=destination)

    assert sentinel.read_text(encoding="utf-8") == "old"


def test_pack_install_rejects_path_traversal(tmp_path, monkeypatch):
    archive = tmp_path / PACK_ASSET_NAME
    digest = make_pack(archive, unsafe_name="../PoENaviWebView2LoginPoc.exe")
    monkeypatch.setattr(
        "src.poetore.poe2.webview2_helper_pack.PACK_RELEASE_ARCHIVE_SHA256", digest
    )

    with pytest.raises(ValueError, match="危険なパス"):
        install_pack_archive(archive, digest, destination=tmp_path / "installed")


def test_pack_install_rejects_duplicate_paths(tmp_path, monkeypatch):
    archive = tmp_path / PACK_ASSET_NAME
    with pytest.warns(UserWarning, match="Duplicate name"):
        digest = make_pack(archive, duplicate_helper=True)
    monkeypatch.setattr(
        "src.poetore.poe2.webview2_helper_pack.PACK_RELEASE_ARCHIVE_SHA256", digest
    )

    with pytest.raises(ValueError, match="重複したパス"):
        install_pack_archive(archive, digest, destination=tmp_path / "installed")


def test_pack_install_recovers_previous_directory_before_atomic_replace(
    tmp_path, monkeypatch,
):
    destination = tmp_path / "installed"
    backup = tmp_path / "installed.previous"
    backup.mkdir()
    sentinel = backup / "keep.txt"
    sentinel.write_text("old", encoding="utf-8")
    archive = tmp_path / PACK_ASSET_NAME
    digest = make_pack(archive)
    monkeypatch.setattr(
        "src.poetore.poe2.webview2_helper_pack.PACK_RELEASE_ARCHIVE_SHA256", digest
    )

    installed = install_pack_archive(archive, digest, destination=destination)

    assert installed == destination
    assert (destination / HELPER_RELATIVE_PATH).is_file()
    assert not backup.exists()


def test_download_rejects_remote_checksum_that_differs_from_pinned_sha(
    tmp_path, monkeypatch,
):
    monkeypatch.setenv("POENAVI_WEBVIEW2_HELPER_PACK_DIR", str(tmp_path / "packs"))

    def downloader(url, destination, _progress, _cancelled):
        assert url.endswith(".sha256")
        destination.write_text(f"{'0' * 64}  {PACK_ASSET_NAME}\n", encoding="utf-8")
        return destination

    with pytest.raises(ValueError, match="公開SHA-256"):
        download_and_install_pack(downloader=downloader)


def test_download_stops_after_checksum_when_cancelled(tmp_path, monkeypatch):
    monkeypatch.setenv("POENAVI_WEBVIEW2_HELPER_PACK_DIR", str(tmp_path / "packs"))
    downloads = []

    def downloader(url, destination, _progress, _cancelled):
        downloads.append(url)
        destination.write_text(
            f"{PACK_RELEASE_ARCHIVE_SHA256}  {PACK_ASSET_NAME}\n",
            encoding="utf-8",
        )
        return destination

    with pytest.raises(DownloadCancelled):
        download_and_install_pack(
            cancelled=lambda: len(downloads) == 1,
            downloader=downloader,
        )

    assert len(downloads) == 1


def test_download_checks_pinned_checksum_and_installs_into_user_data(
    tmp_path, monkeypatch,
):
    parent = tmp_path / "packs"
    monkeypatch.setenv("POENAVI_WEBVIEW2_HELPER_PACK_DIR", str(parent))
    stale = parent / "webview2-download-interrupted"
    stale.mkdir(parents=True)
    source = tmp_path / "source.zip"
    digest = make_pack(source)
    monkeypatch.setattr(
        "src.poetore.poe2.webview2_helper_pack.PACK_RELEASE_ARCHIVE_SHA256", digest
    )
    phases = []

    def downloader(url, destination, progress, cancelled):
        assert not cancelled()
        if url.endswith(".sha256"):
            destination.write_text(f"{digest}  {PACK_ASSET_NAME}\n", encoding="utf-8")
        else:
            shutil.copy2(source, destination)
            progress(source.stat().st_size, source.stat().st_size)
        return destination

    installed = download_and_install_pack(phase=phases.append, downloader=downloader)

    assert installed == parent / f"webview2-helper-{PACK_VERSION}"
    assert phases == ["checking", "downloading", "installing"]
    assert pack_is_installed()
    assert not stale.exists()


def test_controller_reports_ready_after_success(qapp, monkeypatch):
    calls = []
    states = []

    def worker(*, progress, phase, cancelled):
        calls.append("worker")
        assert not cancelled()
        phase("checking")
        phase("downloading")
        progress(5, 10)
        phase("installing")

    monkeypatch.setattr(
        "src.poetore.poe2.webview2_helper_pack.pack_is_installed", lambda: False
    )
    monkeypatch.setattr(
        "src.poetore.poe2.webview2_helper_pack.threading.Thread", _ImmediateThread
    )
    controller = WebView2HelperPackController(worker=worker)
    controller.status_changed.connect(lambda status: states.append(status.state))

    controller.ensure_started()

    assert calls == ["worker"]
    assert states == ["checking", "downloading", "downloading", "installing", "ready"]
    assert controller.status.state == "ready"


def test_controller_error_can_retry(qapp, monkeypatch):
    attempts = []

    def worker(**_kwargs):
        attempts.append(len(attempts) + 1)
        if len(attempts) == 1:
            raise OSError("network disconnected")

    monkeypatch.setattr(
        "src.poetore.poe2.webview2_helper_pack.pack_is_installed", lambda: False
    )
    monkeypatch.setattr(
        "src.poetore.poe2.webview2_helper_pack.threading.Thread", _ImmediateThread
    )
    controller = WebView2HelperPackController(worker=worker)

    controller.ensure_started()
    assert controller.status.state == "error"
    assert controller.status.detail == "network disconnected"

    controller.ensure_started()
    assert attempts == [1, 2]
    assert controller.status.state == "ready"


def test_closed_controller_does_not_start_worker(qapp, monkeypatch):
    calls = []
    monkeypatch.setattr(
        "src.poetore.poe2.webview2_helper_pack.pack_is_installed", lambda: False
    )
    controller = WebView2HelperPackController(worker=lambda **_kwargs: calls.append(1))

    controller.close()
    controller.ensure_started()

    assert calls == []
    assert controller.status.state == "idle"


def test_legacy_update_detects_only_valid_r1_without_current_pack(tmp_path, monkeypatch):
    from src.poetore.poe2 import webview2_helper_pack as pack

    monkeypatch.setenv(pack.PACK_DIR_ENV, str(tmp_path))
    monkeypatch.setattr(pack, "PACK_VERSION", "1.0.0-r2")
    monkeypatch.setattr(pack, "PACK_RELEASE_TAG", "webview2-helper-v1.0.0-r2")
    assert not pack.legacy_pack_needs_update()

    def install_stub(version, sha):
        root = tmp_path / f"webview2-helper-{version}"
        helper = root / pack.HELPER_RELATIVE_PATH
        helper.parent.mkdir(parents=True)
        helper.touch()
        (root / ".installed.json").write_text(json.dumps({
            "pack_version": version,
            "pack_release_tag": f"webview2-helper-v{version}",
            "archive_sha256": sha,
        }), encoding="utf-8")

    install_stub("1.0.0-r1", "4432a58ec038960b89eb6a908de9df965f3a7e11189717087335ae27e134cafb")
    assert pack.legacy_pack_needs_update()
    install_stub("1.0.0-r2", pack.PACK_RELEASE_ARCHIVE_SHA256)
    assert not pack.legacy_pack_needs_update()
