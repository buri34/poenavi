from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MANIFEST = ROOT / "scripts" / "approved_updater.json"


def source_fingerprint(root: Path, source_files: list[str]) -> str:
    digest = hashlib.sha256()
    for relative in source_files:
        path = root / relative
        if not path.is_file():
            raise ValueError(f"approved updater source file is missing: {relative}")
        # Git may materialize the same text as LF or CRLF depending on the
        # checkout platform.  The approval gate protects source content, so
        # canonicalize that transport-only difference before hashing.
        content = path.read_bytes().replace(b"\r\n", b"\n")
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(content)
        digest.update(b"\0")
    return digest.hexdigest()


def validate_manifest(manifest: dict) -> None:
    required_strings = (
        "binary_source_tag",
        "binary_source_commit",
        "archive_sha256",
        "updater_sha256",
        "file_version",
        "tracked_source_commit",
        "tracked_source_fingerprint_sha256",
    )
    if manifest.get("schema_version") != 1:
        raise ValueError("unsupported approved updater manifest schema")
    if manifest.get("protocol_version") != 1:
        raise ValueError("unsupported approved updater protocol version")
    for key in required_strings:
        if not isinstance(manifest.get(key), str) or not manifest[key].strip():
            raise ValueError(f"approved updater manifest requires {key}")
    for key in (
        "archive_sha256",
        "updater_sha256",
        "tracked_source_fingerprint_sha256",
    ):
        value = manifest[key].lower()
        if len(value) != 64 or any(char not in "0123456789abcdef" for char in value):
            raise ValueError(f"approved updater manifest has invalid {key}")
    for key in ("binary_source_commit", "tracked_source_commit"):
        commit = manifest[key].lower()
        if len(commit) != 40 or any(
            char not in "0123456789abcdef" for char in commit
        ):
            raise ValueError(f"approved updater manifest has invalid {key}")
    files = manifest.get("tracked_source_files")
    if not isinstance(files, list) or not files or not all(
        isinstance(item, str) and item for item in files
    ):
        raise ValueError("approved updater manifest requires tracked_source_files")
    if len(files) != len(set(files)):
        raise ValueError("approved updater manifest has duplicate tracked_source_files")


def verify(manifest_path: Path = DEFAULT_MANIFEST, root: Path = ROOT) -> dict:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    validate_manifest(manifest)
    actual = source_fingerprint(root, manifest["tracked_source_files"])
    expected = manifest["tracked_source_fingerprint_sha256"].lower()
    if actual != expected:
        raise ValueError(
            "Updater source changed. Build and review a new updater, then update "
            f"scripts/approved_updater.json: expected={expected} actual={actual}"
        )
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--print", dest="field", choices=("sha256", "file-version"))
    args = parser.parse_args()
    manifest = verify(args.manifest)
    if args.field == "sha256":
        print(manifest["updater_sha256"])
    elif args.field == "file-version":
        print(manifest["file_version"])
    else:
        print("Approved updater source fingerprint verified")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
