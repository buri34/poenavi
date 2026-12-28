import json
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_powershell_interpolated_variables_do_not_absorb_literal_colons():
    invalid = re.compile(
        r"\$(?!(?:env|global|script|local|private|using):)[A-Za-z_][A-Za-z0-9_]*:"
    )
    violations = []
    for script in (ROOT / "scripts").glob("*.ps1"):
        for line_number, line in enumerate(script.read_text(encoding="utf-8").splitlines(), 1):
            if invalid.search(line):
                violations.append(f"{script.name}:{line_number}: {line.strip()}")
    assert not violations, "PowerShell variable before ':' must use ${name}:\n" + "\n".join(
        violations
    )


def test_poetore_distribution_contains_only_minimal_derived_data():
    data_dir = ROOT / "data" / "poetore"
    names = {path.name for path in data_dir.iterdir() if path.is_file()}
    expected = {
        "mod_metadata.json", "pseudo_relations.json", "pseudo_definitions.json",
        "map_mods.json", "divination_cards_ja.json", "multi_value_rules.json",
    }
    if os.environ.get("POETORE_CANDIDATE_BUILD") == "1":
        expected.add(".mod_metadata.json.candidate")
    assert names == expected
    index_path = Path(os.environ.get("POETORE_METADATA_PATH", data_dir / "mod_metadata.json"))
    assert index_path.stat().st_size < 8 * 1024 * 1024
    payload = json.loads(index_path.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 3
    assert payload["scope"] == "PoE1 trade stat matching for equipment and gems"
    assert 8000 <= len(payload["mods"]) <= 12000
    assert 500 <= len(payload["gems"]) <= 1000
    required = {
        "ref", "stat_id", "kind", "japanese", "better", "inverted", "negated",
        "exact", "local", "decimal", "tiers", "options",
    }
    assert all(
        required <= set(row) <= required | {"category_select"}
        for row in payload["mods"]
    )
    assert all(isinstance(row["negated"], bool) for row in payload["mods"])
    assert sum(row["negated"] for row in payload["mods"]) == 145
    relations = json.loads((data_dir / "pseudo_relations.json").read_text(encoding="utf-8"))
    assert relations["source_revision"] and len(relations["source_sha256"]) == 64
    assert 10 <= len(relations["relations"]) <= 30


def test_release_build_includes_legal_notices_but_not_development_fixtures():
    script = (ROOT / "scripts" / "build_release.ps1").read_text(encoding="utf-8")
    ocr_script = (ROOT / "scripts" / "build_ndlocr_pack.ps1").read_text(
        encoding="utf-8"
    )
    for filename in ("LICENSE", "README.md", "THIRD_PARTY_NOTICES.md"):
        assert f'"--add-data", "{filename};."' in script
    assert '"--add-data", "build\\third-party-licenses;THIRD_PARTY_LICENSES"' in script
    assert "collect_third_party_licenses.py" in script
    assert "THIRD_PARTY_LICENSES/Python-LICENSE.txt" in script
    assert '"--add-data", "data;data"' in script
    assert '"--add-data", "assets;assets"' in script
    for required_ui_asset in (
        "NotoSansJP[wght].ttf",
        "ui-checkbox-checked.svg",
        "ui-radio-checked.svg",
        "TriskelionShattered.png",
        "TriskelionReforged.png",
        "MessageInABottle.png",
        "heist_curio_settings.png",
        "heist_curio_manual_selection_example.png",
    ):
        assert required_ui_asset in script
    assert "dotnet publish tools\\ExpeditionWindowsOcr\\ExpeditionWindowsOcr.csproj" in script
    assert '"--add-data", "build\\expedition-windows-ocr;tools\\ExpeditionWindowsOcr"' in script
    assert "build_webview2_trade_helper.ps1" not in script
    assert '"--add-data", "build\\webview2-trade-helper;tools\\PoENaviWebView2LoginPoc"' not in script
    assert '"--hidden-import", "PySide6.QtWebEngineCore"' not in script
    assert '"--hidden-import", "PySide6.QtWebEngineWidgets"' not in script
    assert '"--add-data", "build\\ndlocr-dist\\PoENaviNdlOcr;tools\\NDLOcrLite"' not in script
    assert "PoENavi-HighAccuracyOCR" not in script
    assert "requirements-ndlocr.txt" not in script
    assert '$ocrPackName = "PoENavi-HighAccuracyOCR"' in ocr_script
    assert '$ocrPackArgs = @("-c", $ocrPackCode)' in ocr_script
    assert "Invoke-Python @ocrPackArgs" in ocr_script
    assert "Invoke-Python -c $ocrPackCode" not in ocr_script
    assert "$maxTotalUncompressed = 768MB" in script
    assert "$maxSingleFileSize = 192MB" in script
    assert "$legacyMaxTotalUncompressed = 512MB" in script
    assert "$legacyMaxSingleFileSize = 128MB" in script
    assert "Release archive uncompressed size: $totalUncompressed bytes" in script
    assert "updater-compatible archive exceeds 768 MiB" in script
    assert "updater-compatible archive contains a file exceeding 192 MiB" in script
    assert "high-accuracy OCR runtime leaked into PoENavi.zip" in script
    assert "ExpeditionWindowsOcr.exe" in script
    assert "WebView2 helper leaked into PoENavi.zip" in script
    assert '[string]$UpdaterOverride = ""' in script
    assert "Updater override SHA-256 mismatch" in script
    assert "PoENaviNdlOcr\\.exe" in script
    assert "PoENaviNdlOcr.exe" in ocr_script
    assert '"scripts\\ndlocr_lite_entry.py"' in ocr_script
    assert "requirements-ndlocr.txt" in ocr_script
    assert "verify_ndlocr_helper.py" in ocr_script
    assert "reported-spear-physical-read-failed.png" in ocr_script
    assert "e510d3a7b878395ea9de0bdd365711b699e5fd430b5c7e23a40e918e913fd1f2" in ocr_script
    assert "LICENCE_DEPENDENCIES.txt" in ocr_script
    assert "expedition_region_example.png" in script
    assert "desecration_region_example.png" in script
    assert "heist_curio_manual_selection_example.png" in script
    assert "heist_curio_settings.png" in script
    assert "expedition_ocr_items.json" in script
    assert "desecration_tiers.json" in script
    assert ".NET 8 runtime" in (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    assert "Microsoft WebView2 SDK 1.0.4370.26" in (
        ROOT / "THIRD_PARTY_NOTICES.md"
    ).read_text(encoding="utf-8")
    license_collector = (
        ROOT / "scripts" / "collect_third_party_licenses.py"
    ).read_text(encoding="utf-8")
    requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    assert "certifi==" in requirements
    assert '"certifi"' in license_collector
    assert "**certifi**" in (
        ROOT / "THIRD_PARTY_NOTICES.md"
    ).read_text(encoding="utf-8")
    assert "dotnet-runtime-LICENSE.txt" in (
        license_collector
    )
    assert "webview2-LICENSE.txt" in license_collector
    assert "webview2-NOTICE.txt" in license_collector
    assert '"--add-data", "tests;' not in script
    assert '"--add-data", "build;' not in script
    assert "poetore-sources\\.lock\\.json" in script
    assert "stats\\.min\\.json" in script and "mods\\.min\\.json" in script
    assert "exceeds 8 MiB" in script
    assert '"--version-file", "build\\version\\PoENavi-version.txt"' in script
    assert '"--version-file", "build\\version\\PoENaviUpdater-version.txt"' in script
    assert '"--hidden-import", "keyboard"' not in script


def test_recent_poetore_releases_use_poetore_scoped_tests():
    workflow = (ROOT / ".github" / "workflows" / "release.yml").read_text(
        encoding="utf-8"
    )
    script = (ROOT / "scripts" / "run_poetore_release_tests.ps1").read_text(
        encoding="utf-8"
    )

    assert workflow.count('"v4.2.0"') == 2
    assert workflow.count('"v4.2.1"') == 2
    for test_file in (
        "tests/test_app_mode.py",
        "tests/test_expedition_settings_dialog.py",
        "tests/test_heist_settings_dialog.py",
        "tests/test_global_hotkeys.py",
        "tests/test_hideout_notification.py",
        "tests/test_hideout_notification_controller.py",
        "tests/test_notification_audio.py",
        "tests/test_poe_process.py",
        "tests/test_win32_suppressed_hotkey.py",
    ):
        assert test_file in script
    assert "PoENavi-HighAccuracyOCR.zip" not in workflow
    assert "gh release upload $env:GITHUB_REF_NAME PoENavi.zip PoENavi.zip.sha256 --clobber" in workflow
    assert "gh release edit $env:GITHUB_REF_NAME --notes-file $notesFile" in workflow
    assert "Run Desecration high-accuracy OCR pack release tests" in workflow
    assert 'github.ref_name == \'v4.4.1\'' in workflow
    assert "tests/test_ndlocr_pack.py" in workflow


def test_approved_updater_is_pinned_and_used_by_all_windows_workflows():
    prepare = (ROOT / "scripts" / "prepare_approved_updater.ps1").read_text(
        encoding="utf-8"
    )
    manifest = json.loads(
        (ROOT / "scripts" / "approved_updater.json").read_text(encoding="utf-8")
    )
    build_workflow = (ROOT / ".github" / "workflows" / "windows-build.yml").read_text(
        encoding="utf-8"
    )
    release_workflow = (ROOT / ".github" / "workflows" / "release.yml").read_text(
        encoding="utf-8"
    )
    updater_sha = "bb36610c284994c8fff43031c6aea96b459d841a7915584bc16c1315401c0515"
    archive_sha = "82a9158a9a1ead1ef4f6d6099679501b142b202abd12bf12f017347d78d75e3d"

    assert manifest["binary_source_tag"] == "v5.1.3"
    assert manifest["updater_sha256"] == updater_sha
    assert manifest["archive_sha256"] == archive_sha
    assert "Approved release archive SHA-256 mismatch" in prepare
    assert "Approved updater SHA-256 mismatch" in prepare
    assert "PoENavi/PoENaviUpdater.exe" in prepare
    for workflow in (build_workflow, release_workflow):
        assert "prepare_approved_updater.ps1" in workflow
        assert "approved_updater.json" in workflow
        assert "UpdaterOverrideSha256" in workflow
    assert "POENAVI_UPDATER_FILE_VERSION" in build_workflow
    assert "github.ref_name == 'v5.2.1'" not in release_workflow


def test_approved_updater_source_fingerprint_matches_current_sources():
    from scripts.verify_approved_updater import verify

    manifest = verify()
    assert manifest["protocol_version"] == 1
    assert manifest["file_version"] == "5.1.3"


def test_app_release_tags_must_be_reachable_from_main():
    workflow = (ROOT / ".github" / "workflows" / "release.yml").read_text(
        encoding="utf-8"
    )

    assert "fetch-depth: 0" in workflow
    assert "Verify release tag is reachable from main" in workflow
    assert (
        'git fetch --no-tags origin "+refs/heads/main:refs/remotes/origin/main"'
        in workflow
    )
    assert 'git rev-parse "$env:GITHUB_REF_NAME^{commit}"' in workflow
    assert "git merge-base --is-ancestor $tagCommit origin/main" in workflow
    assert "must be merged into main before release" in workflow


def test_ocr_pack_has_a_separate_immutable_prerelease_workflow():
    workflow = (ROOT / ".github" / "workflows" / "release-ndlocr-pack.yml").read_text(
        encoding="utf-8"
    )
    assert "workflow_dispatch:" in workflow
    assert "PACK_RELEASE_TAG" in workflow
    assert "RELEASE_TAG: ${{ inputs.release_tag }}" in workflow
    assert "gh release view '${{ inputs.release_tag }}'" not in workflow
    assert "release already exists and must not be overwritten" in workflow
    assert ".\\scripts\\build_ndlocr_pack.ps1" in workflow
    assert "PoENavi-HighAccuracyOCR.zip" in workflow
    assert "PoENavi-HighAccuracyOCR.zip.sha256" in workflow
    assert "--prerelease" in workflow


def test_webview2_helper_has_a_separate_immutable_prerelease_workflow():
    workflow = (
        ROOT / ".github" / "workflows" / "release-webview2-helper-pack.yml"
    ).read_text(encoding="utf-8")
    script = (ROOT / "scripts" / "build_webview2_helper_pack.ps1").read_text(
        encoding="utf-8"
    )

    assert "workflow_dispatch:" in workflow
    assert "^webview2-helper-v\\d+\\.\\d+\\.\\d+-r\\d+$" in workflow
    assert "release already exists and must not be overwritten" in workflow
    assert ".\\scripts\\build_webview2_helper_pack.ps1" in workflow
    assert "PoENavi-WebView2Helper.zip" in workflow
    assert "PoENavi-WebView2Helper.zip.sha256" in workflow
    assert "--prerelease" in workflow
    assert "build_webview2_trade_helper.ps1" in script
    assert "PoENaviWebView2LoginPoc.exe" in script
    assert "dotnet-runtime-LICENSE.txt" in script
    assert "webview2-LICENSE.txt" in script
    assert "webview2-NOTICE.txt" in script
    assert "unsafe paths" in script
    assert "exceeds 192 MiB" in script


def test_friend_diagnostic_build_is_separate_from_normal_release():
    script = (ROOT / "scripts" / "build_release.ps1").read_text(encoding="utf-8")
    batch = (ROOT / "build_diagnostic_exe.bat").read_text(encoding="utf-8")

    assert "[switch]$Diagnostic" in script
    assert '"PoENavi-diagnostic"' in script
    assert "expedition-diagnostics.flag" in script
    assert "diagnostic marker leaked into normal release" in script
    assert "build_release.ps1\" -Diagnostic" in batch
    assert "PoENavi-diagnostic.zip" in batch


def test_readme_notices_and_app_wording_cover_required_attribution():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    notices = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    poetore_ui = (ROOT / "src" / "poetore" / "ui.py").read_text(encoding="utf-8")
    app_info_ui = (ROOT / "src" / "ui" / "app_info_widget.py").read_text(encoding="utf-8")
    assert "Patreon" in readme
    assert "公認・承認を受けたものではありません" in readme
    assert "Awakened PoE Trade" in notices and "MIT License" in notices
    assert "RePoE" in notices and "全データはアプリへ同梱しません" in notices
    assert "Noto Sans JP" in notices and "SIL Open Font License 1.1" in notices
    assert "NDLOCR-Lite 1.3.1" in notices
    assert "国立国会図書館" in notices and "CC BY 4.0" in notices
    assert "公認・提携製品ではありません" in notices
    assert (ROOT / "assets" / "fonts" / "NotoSansJP-OFL.txt").is_file()
    assert "無料の非公式ツール" not in poetore_ui
    assert "ぽえなびは無料の非公式ツール" in app_info_ui
    assert "提携・承認関係はありません" in app_info_ui
    assert "NDLOCR-Lite 1.3.1" in app_info_ui
    assert "CC BY 4.0" in app_info_ui
    assert "ぽえとれについて" not in app_info_ui


def test_signpath_policy_and_privacy_documents_are_linked_and_complete():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    policy = (ROOT / "docs" / "CODE_SIGNING_POLICY.md").read_text(encoding="utf-8")
    privacy = (ROOT / "PRIVACY.md").read_text(encoding="utf-8")
    assert "Code signing policy" in readme
    assert "Privacy policy" in readme
    assert "Free code signing provided by" in policy
    assert "SignPath.io" in policy and "SignPath Foundation" in policy
    assert "PoENavi.exe" in policy and "PoENaviUpdater.exe" in policy
    assert "manually reviews and approves each signing request" in policy
    assert "does not include telemetry" in privacy
    assert "%APPDATA%\\PoENavi\\" in privacy


def test_windows_build_verifies_executable_product_and_version_metadata():
    workflow = (ROOT / ".github" / "workflows" / "windows-build.yml").read_text(encoding="utf-8")
    assert "workflow_dispatch:" in workflow
    assert 'python-version: "3.12.10"' in workflow
    assert "ProductName" in workflow and '"PoENavi"' in workflow
    assert "ProductVersion" in workflow and "FileVersion" in workflow
    assert "PoENavi.exe" in workflow and "PoENaviUpdater.exe" in workflow


def test_windows_build_has_isolated_signpath_test_signing():
    workflow = (ROOT / ".github" / "workflows" / "windows-build.yml").read_text(encoding="utf-8")

    assert "actions: read" in workflow
    assert "SIGNPATH_API_TOKEN" in workflow
    assert "SIGNPATH_ORGANIZATION_ID" in workflow
    assert "signing-policy-slug: test-signing" in workflow
    assert "signing-policy-slug: release-signing" not in workflow
    assert "archive: false" in workflow
    assert "skip-decompress: true" in workflow
    assert "Get-AuthenticodeSignature" in workflow
    assert "github.head_ref == 'chore/signpath-test'" in workflow


def test_root_windows_entry_points_are_limited_to_current_build_workflows():
    expected = {
        "build_diagnostic_exe.bat",
        "build_exe.bat",
        "run_dev.bat",
        "test_local_update.bat",
    }
    actual = {
        path.name
        for path in ROOT.iterdir()
        if path.is_file() and path.suffix.lower() in {".bat", ".cmd"}
    }

    assert actual == expected
    attributes = (ROOT / ".gitattributes").read_text(encoding="utf-8")
    assert "*.bat text eol=crlf" in attributes
    assert "*.cmd text eol=crlf" in attributes
    assert not (ROOT / "scripts" / "run_desecration_ocr_fusion_test.ps1").exists()
    assert not (ROOT / "spikes" / "001-ndlocr-resident-memory").exists()
    local_only_paths = (
        ROOT / "BUILD_RELEASE_FROM_SNAPSHOT.cmd",
        ROOT / "CLEANUP_OLD_POENAVI_FOLDERS.cmd",
        ROOT / "scripts" / "build_release_from_local_copy.ps1",
        ROOT / "scripts" / "cleanup_old_poenavi_folders.ps1",
        ROOT / "scripts" / "ensure_windows_build_tools.ps1",
    )
    assert all(not path.exists() for path in local_only_paths)


def test_run_dev_uses_an_isolated_runtime_and_installs_current_requirements():
    script = (ROOT / "run_dev.bat").read_text(encoding="utf-8")

    assert "%LOCALAPPDATA%\\PoENavi\\DevRuntime" in script
    assert 'python -m venv "%POENAVI_DEV_RUNTIME%"' in script
    assert '-m pip install --disable-pip-version-check -r "%~dp0requirements.txt"' in script
    assert 'import PySide6, miniaudio, pynput, urllib3' in script
    assert '"%POENAVI_DEV_PYTHON%" -B main.py' in script


def test_internal_work_records_are_not_part_of_public_source_tree():
    internal_docs = {
        "note-poenavi-release-note-audit.csv",
        "note-poenavi-usage-draft.md",
        "note-poenavi-v4.0.0-revised.md",
        "note-poetore-release-note-audit.csv",
        "note-poetore-usage-draft.md",
        "signpath-application-draft.md",
        "signpath-readiness-checklist.md",
        "signpath-change-retention-review.md",
        "poetore-resume.md",
        "poetore-pending-tasks.md",
        "poetore-spike.md",
        "poetore-obs-streaming-mode-plan.md",
        "poetore-ndlocr-pack-release-migration-plan.md",
        "stashsage-adoption-analysis-2026-09-01.md",
        "expedition-windows-ocr-audit-2026-09-08.md",
        "poetore-awakened-ui-and-poeninja-audit.md",
        "poetore-poe2-gap-analysis-2026-08-10.md",
        "poetore-poe2-auxiliary-features-audit-2026-08-11.md",
        "poetore-poe2-upstream-delta-audit-2026-08-11.md",
        "poetore-release-audit.md",
        "poetore-pseudo-mod-tasks.md",
        "poetore-step10-validation.md",
    }
    assert all(not (ROOT / "docs" / name).exists() for name in internal_docs)
    assert all(not (ROOT / "docs" / f"screenshot{index}.png").exists() for index in range(1, 13))
    assert not (ROOT / "docs" / "poetore-poe2-testing").exists()
    assert (ROOT / "tests" / "fixtures" / "poetore" / "parser-sample-collection.csv").is_file()
    assert (ROOT / "tests" / "manual" / "poetore-windows-acceptance-tests.csv").is_file()
    assert (ROOT / "tests" / "manual" / "poetore-poe2" / "windows-test-cases.csv").is_file()


def test_source_lock_is_development_only_and_pins_revision_and_hashes():
    lock = json.loads((ROOT / "scripts" / "poetore-sources.lock.json").read_text(encoding="utf-8"))
    sources = lock["sources"]
    assert sources["awakened_poe_trade"]["revision"]
    assert "/master/" not in sources["awakened_poe_trade"]["url"]
    assert all(len(row["sha256"]) == 64 for row in sources.values())
    assert not (ROOT / "data" / "poetore" / "poetore-sources.lock.json").exists()
