"""
Tests for stage provenance records.

These pin the claims the on-chain commit makes on this module's behalf:
that a record names the method honestly, reports resolved runtime versions
rather than requirement specs, and never reports a stochastic run as
reproducible.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from provenance import (  # noqa: E402
    PROVENANCE_SCHEMA_VERSION,
    build_provenance,
    get_software_versions,
    hash_bytes,
    hash_text,
)


# ── Required shape ───────────────────────────────────────────


def test_record_carries_schema_version_and_method():
    record = build_provenance(method="autodock_vina")
    assert record["schema_version"] == PROVENANCE_SCHEMA_VERSION
    assert record["method"] == "autodock_vina"


def test_method_is_required():
    for bad in ("", None):
        with pytest.raises(ValueError):
            build_provenance(method=bad)


def test_record_is_json_serialisable():
    import json

    record = build_provenance(
        method="autodock_vina",
        parameters={"exhaustiveness": 8, "box_size": [20.0, 20.0, 20.0]},
        inputs={"receptor_pdb": "ab" * 32},
        seed=42,
    )
    # The envelope hashes this; a value that will not serialise would be
    # discovered at commit time, far from the cause.
    assert json.loads(json.dumps(record)) == record


def test_timestamp_is_utc_iso8601():
    record = build_provenance(method="x")
    assert record["computed_at"].endswith("Z")


# ── Software versions ────────────────────────────────────────


def test_software_versions_are_resolved_at_runtime():
    versions = get_software_versions()
    # Python is always present; its version must be the running interpreter,
    # not a string from requirements.txt.
    assert versions["python"] == ".".join(str(p) for p in sys.version_info[:3])


def test_absent_libraries_are_omitted_not_null():
    versions = get_software_versions()
    assert all(v is not None and v != "" for v in versions.values())


def test_versions_appear_in_every_record():
    record = build_provenance(method="x")
    assert "python" in record["software"]


# ── Reproducibility honesty ──────────────────────────────────


def test_seed_is_recorded_when_given():
    assert build_provenance(method="x", seed=42)["seed"] == 42


def test_seed_absent_when_not_given():
    assert "seed" not in build_provenance(method="x")


def test_explicit_nondeterminism_is_not_overridden_by_a_seed():
    # Vina is seeded but multi-threaded: seeded does not mean bitwise
    # reproducible, and the record must not claim it does.
    record = build_provenance(method="autodock_vina", seed=42, is_deterministic=False)
    assert record["seed"] == 42
    assert record["is_deterministic"] is False


def test_deterministic_defaults_true_for_unseeded_methods():
    # A method that declares no seed is assumed to have no sampling in it.
    assert build_provenance(method="descriptor_prefilter")["is_deterministic"] is True


def test_notes_are_recorded_when_given():
    record = build_provenance(method="x", notes="fallback path ran")
    assert record["notes"] == "fallback path ran"


def test_notes_absent_when_not_given():
    assert "notes" not in build_provenance(method="x")


# ── Inputs ───────────────────────────────────────────────────


def test_inputs_and_parameters_default_to_empty_not_missing():
    record = build_provenance(method="x")
    assert record["parameters"] == {}
    assert record["inputs"] == {}


def test_hash_text_is_sha256_hex():
    # Known SHA-256 of "abc".
    assert hash_text("abc") == (
        "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    )


def test_hash_text_and_hash_bytes_agree_for_utf8():
    assert hash_text("café") == hash_bytes("café".encode("utf-8"))


def test_hash_text_changes_with_content():
    assert hash_text("ATOM  1") != hash_text("ATOM  2")


# ── Environment identity ─────────────────────────────────────


def test_image_digest_recorded_when_the_deployment_provides_it(monkeypatch):
    monkeypatch.setenv("BIOAPI_IMAGE_DIGEST", "sha256:deadbeef")
    assert build_provenance(method="x")["image_digest"] == "sha256:deadbeef"


def test_image_digest_absent_when_not_set(monkeypatch):
    monkeypatch.delenv("BIOAPI_IMAGE_DIGEST", raising=False)
    assert "image_digest" not in build_provenance(method="x")


def test_git_sha_recorded_when_set(monkeypatch):
    monkeypatch.setenv("BIOAPI_GIT_SHA", "940f378")
    assert build_provenance(method="x")["git_sha"] == "940f378"
