from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.verify_approved_updater import source_fingerprint, validate_manifest, verify


ROOT = Path(__file__).resolve().parents[1]


def _manifest(root: Path) -> dict:
    source_files = ["updater_main.py", "src/update/updater_engine.py"]
    return {
        "schema_version": 1,
        "protocol_version": 1,
        "binary_source_tag": "v1.2.3",
        "binary_source_commit": "a" * 40,
        "archive_sha256": "b" * 64,
        "updater_sha256": "c" * 64,
        "file_version": "1.2.3",
        "tracked_source_commit": "d" * 40,
        "tracked_source_files": source_files,
        "tracked_source_fingerprint_sha256": source_fingerprint(root, source_files),
    }


def test_repository_approved_updater_manifest_matches_current_sources():
    manifest = verify()

    assert manifest["binary_source_tag"] == "v5.1.3"
    assert manifest["binary_source_commit"] == "f349dc80e8e8106bd22168709d89d88d1af8631b"
    assert manifest["tracked_source_commit"] == "b72efe18cd1755f98b017f25116e448655f2cf12"
    assert manifest["file_version"] == "5.1.3"


def test_verify_rejects_changed_approved_updater_source(tmp_path: Path):
    (tmp_path / "src" / "update").mkdir(parents=True)
    (tmp_path / "updater_main.py").write_text("original\n", encoding="utf-8")
    engine = tmp_path / "src" / "update" / "updater_engine.py"
    engine.write_text("original\n", encoding="utf-8")
    manifest = _manifest(tmp_path)
    manifest_path = tmp_path / "approved_updater.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    engine.write_text("changed\n", encoding="utf-8")

    with pytest.raises(ValueError, match="Updater source changed"):
        verify(manifest_path, tmp_path)


def test_source_fingerprint_ignores_checkout_line_endings(tmp_path: Path):
    source = tmp_path / "updater_main.py"
    source.write_bytes(b"first\nsecond\n")
    lf_fingerprint = source_fingerprint(tmp_path, ["updater_main.py"])

    source.write_bytes(b"first\r\nsecond\r\n")

    assert source_fingerprint(tmp_path, ["updater_main.py"]) == lf_fingerprint


def test_manifest_rejects_malformed_source_commit(tmp_path: Path):
    (tmp_path / "src" / "update").mkdir(parents=True)
    (tmp_path / "updater_main.py").write_text("original\n", encoding="utf-8")
    (tmp_path / "src" / "update" / "updater_engine.py").write_text(
        "original\n", encoding="utf-8"
    )
    manifest = _manifest(tmp_path)
    manifest["binary_source_commit"] = "not-a-commit"

    with pytest.raises(ValueError, match="invalid binary_source_commit"):
        validate_manifest(manifest)
