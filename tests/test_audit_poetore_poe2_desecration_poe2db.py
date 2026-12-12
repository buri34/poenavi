import importlib.util
import json
from pathlib import Path

import pytest

MODULE_PATH = (
    Path(__file__).parents[1] / "scripts" / "audit_poetore_poe2_desecration_poe2db.py"
)
SPEC = importlib.util.spec_from_file_location("audit_desecration_poe2db", MODULE_PATH)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC.loader
SPEC.loader.exec_module(MODULE)


def mod(
    name,
    level,
    text,
    *,
    family="ImpaleEffect",
    generation=1,
    spawn_no=None,
):
    return {
        "Name": name,
        "Level": str(level),
        "ModGenerationTypeID": str(generation),
        "ModFamilyList": [family],
        "DropChance": 1,
        "str": text,
        "spawn_no": spawn_no or ["dagger", "default", "amanamu_mod"],
    }


def page(normal, desecrated):
    payload = {"normal": normal, "desecrated": desecrated, "config": {}}
    return (
        "<!doctype html><script>const view = new ModsView("
        + json.dumps(payload, ensure_ascii=False)
        + ");</script>"
    ).encode()


def aligned_pages():
    common = [
        mod("Amanamu's", 65, "(15—25)% increased Impale Magnitude"),
        mod("Amanamu's", 40, "(10—14)% increased Impale Magnitude"),
    ]
    japanese = [
        mod("アマナムによる", 65, "串刺しの強度が(15—25)%増加する"),
        mod("アマナムによる", 40, "串刺しの強度が(10—14)%増加する"),
    ]
    return page([], common), page([], japanese)


def test_extract_mods_view_ignores_surrounding_javascript():
    english, _ = aligned_pages()
    payload = MODULE.extract_mods_view(english)
    assert len(payload["desecrated"]) == 2
    assert payload["desecrated"][0]["Level"] == "65"


def test_build_candidate_aligns_locales_and_derives_tiers():
    english, japanese = aligned_pages()
    candidate, report = MODULE.build_candidate(
        {"Daggers": {"us": english, "jp": japanese}},
        fetched_at="2026-12-11T12:00:00Z",
        urls={
            "Daggers": {
                "us": "https://poe2db.tw/us/Daggers",
                "jp": "https://poe2db.tw/jp/Daggers",
            }
        },
    )
    assert candidate["schema"] == "poe2db_provisional_candidate_v1"
    assert candidate["provisional"] is True
    assert candidate["runtime_compatible"] is False
    rows = candidate["categories"][0]["pools"]["desecrated"]
    assert [row["derived_tier"] for row in rows] == [1, 2]
    assert rows[0]["localized"]["en"]["name"] == "Amanamu's"
    assert rows[0]["localized"]["ja"]["name"] == "アマナムによる"
    assert rows[0]["provisional_key"].startswith("poe2db-")
    assert report["status"] == "REVIEW_REQUIRED"
    assert report["summary"] == {
        "categories": 1,
        "normal_rows": 0,
        "desecrated_rows": 2,
    }
    page_sources = candidate["source"]["pages"]
    assert len(page_sources) == 2
    assert all(len(source["sha256"]) == 64 for source in page_sources)


def test_structural_locale_mismatch_blocks_candidate():
    english, japanese = aligned_pages()
    jp_payload = MODULE.extract_mods_view(japanese)
    jp_payload["desecrated"][1]["Level"] = "41"
    broken_japanese = page(jp_payload["normal"], jp_payload["desecrated"])
    with pytest.raises(MODULE.AlignmentError, match="structural mismatch"):
        MODULE.build_candidate(
            {"Daggers": {"us": english, "jp": broken_japanese}},
            fetched_at="2026-12-11T12:00:00Z",
            urls={"Daggers": {"us": "us", "jp": "jp"}},
        )


def test_run_audit_writes_snapshots_and_blocked_report_without_candidate(tmp_path):
    english, japanese = aligned_pages()
    jp_payload = MODULE.extract_mods_view(japanese)
    jp_payload["desecrated"].pop()
    broken_japanese = page(jp_payload["normal"], jp_payload["desecrated"])

    candidate_path = tmp_path / "candidate.json"
    report_path = tmp_path / "report.json"
    snapshot_dir = tmp_path / "snapshots"
    result = MODULE.run_audit(
        categories=["Daggers"],
        candidate_path=candidate_path,
        report_path=report_path,
        snapshot_dir=snapshot_dir,
        fetcher=lambda url: english if "/us/" in url else broken_japanese,
        fetched_at="2026-12-11T12:00:00Z",
    )

    assert result["status"] == "BLOCKED"
    assert not candidate_path.exists()
    assert json.loads(report_path.read_text(encoding="utf-8"))["status"] == "BLOCKED"
    assert (snapshot_dir / "Daggers.us.html").read_bytes() == english
    assert (snapshot_dir / "Daggers.jp.html").read_bytes() == broken_japanese


@pytest.mark.parametrize("kind", ["candidate", "report", "snapshot"])
def test_run_audit_refuses_any_output_in_runtime_data_tree(tmp_path, kind):
    runtime_tree = tmp_path / "data" / "poetore" / "poe2"
    runtime_tree.mkdir(parents=True)
    paths = {
        "candidate": tmp_path / "candidate.json",
        "report": tmp_path / "report.json",
        "snapshot": tmp_path / "snapshots",
    }
    paths[kind] = runtime_tree / ("snapshots" if kind == "snapshot" else f"{kind}.json")
    with pytest.raises(ValueError, match="runtime data tree"):
        MODULE.validate_output_paths(
            paths["candidate"], paths["report"], paths["snapshot"], runtime_tree
        )


def test_run_audit_refuses_candidate_report_collision(tmp_path):
    same = tmp_path / "same.json"
    with pytest.raises(ValueError, match="must be different"):
        MODULE.validate_output_paths(
            same, same, tmp_path / "snapshots", tmp_path / "runtime"
        )
