"""
Regression tests for the scoring stages.

These guard the properties that were violated before: a heuristic score must
never be presented as a binding free energy, a hand-tuned formula must never
describe itself as a trained model, and cavity volume must follow the grid
spacing actually used.

Run:  python -m pytest bioapi/tests/test_scoring.py
Deps: numpy, scipy, biopython (see bioapi/requirements.txt)
"""
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import druggability_model as dm  # noqa: E402
from binding_analysis import RealBindingSiteDetection  # noqa: E402
from virtual_screening import VirtualScreener  # noqa: E402

DRUGGABLE_POCKET = {
    "volume": 700, "hydrophobicity": 0.75, "charged_ratio": 0.05,
    "polar_ratio": 0.2, "surface_accessibility": 0.2, "depth_score": 9.0,
    "cavity_points": 250, "nearby_residue_count": 32,
}
POOR_POCKET = {
    "volume": 90, "hydrophobicity": 0.15, "charged_ratio": 0.5,
    "polar_ratio": 0.35, "surface_accessibility": 0.95, "depth_score": 1.5,
    "cavity_points": 20, "nearby_residue_count": 6,
}
BINDING_SITE = {
    "center": {"x": 0, "y": 0, "z": 0}, "volume": 600,
    "druggability_score": 0.7, "hydrophobicity": 0.6,
    "nearby_residues": [
        {"residue_name": n}
        for n in ["LEU", "VAL", "PHE", "ALA", "SER", "ASP", "ARG", "TRP"]
    ],
}


# --- druggability heuristic -------------------------------------------------

def test_ranks_druggable_above_poor_pocket():
    good, poor = dm.get_predictor().predict([DRUGGABLE_POCKET, POOR_POCKET])
    assert good["druggability_score"] > poor["druggability_score"]


def test_scores_are_bounded():
    for r in dm.get_predictor().predict([DRUGGABLE_POCKET, POOR_POCKET]):
        assert 0.0 <= r["druggability_score"] <= 1.0


def test_does_not_claim_to_be_a_trained_model():
    """The old version reported itself as a GradientBoostingRegressor while
    being a formula fitted to its own output."""
    result = dm.get_predictor().predict([DRUGGABLE_POCKET])[0]
    assert result["method"] == "weighted_descriptor_heuristic"
    assert "sklearn" not in sys.modules


def test_reports_no_fabricated_confidence():
    """A deterministic formula has no error estimate to report."""
    assert dm.get_predictor().predict([DRUGGABLE_POCKET])[0]["confidence"] is None


def test_score_is_explained_by_its_terms():
    r = dm.get_predictor().predict([DRUGGABLE_POCKET])[0]
    assert sum(r["term_contributions"].values()) == pytest.approx(
        r["druggability_score"], abs=1e-6
    )


def test_is_deterministic():
    a = dm.get_predictor().predict([DRUGGABLE_POCKET])[0]["druggability_score"]
    b = dm.get_predictor().predict([DRUGGABLE_POCKET])[0]["druggability_score"]
    assert a == b


# --- virtual screening pre-filter -------------------------------------------

@pytest.fixture(scope="module")
def screening_result():
    return VirtualScreener().screen(
        binding_site=BINDING_SITE, pdb_content=None,
        compound_library="fda_approved", max_compounds=5,
    )


def test_emits_no_binding_affinity(screening_result):
    """The pre-filter used to report -score*12 as kcal/mol."""
    assert screening_result["computes_binding_affinity"] is False
    for c in screening_result["top_compounds"]:
        assert "predicted_binding_affinity_kcal" not in c


def test_declares_its_method_and_units(screening_result):
    assert screening_result["method"] == "descriptor_complementarity_prefilter"
    assert screening_result["top_compounds"][0]["score_units"].startswith("dimensionless")


def test_scores_bounded_and_ranked(screening_result):
    scores = [c["score"] for c in screening_result["top_compounds"]]
    assert all(0.0 <= s <= 1.0 for s in scores)
    assert scores == sorted(scores, reverse=True)


def test_receptor_structure_is_genuinely_unused(screening_result):
    """pdb_content is accepted for API compatibility only. If this ever fails,
    the docstring saying the structure is ignored has become wrong."""
    with_pdb = VirtualScreener().screen(
        binding_site=BINDING_SITE, pdb_content="ATOM      1  N   ALA A   1",
        compound_library="fda_approved", max_compounds=5,
    )
    assert [c["score"] for c in with_pdb["top_compounds"]] == [
        c["score"] for c in screening_result["top_compounds"]
    ]


# --- cavity volume ----------------------------------------------------------

def test_volume_equals_points_times_cell():
    """
    Volume must be the pocket points actually retained times the cell volume
    of the lattice actually used.

    The earlier code hardcoded 1.5**3 while sometimes sampling at 2.0 A, and
    later scaled a per-point share through Monte-Carlo sampling and
    subsampling. The lattice is now regular and nothing is subsampled, so the
    relation is exact and there is one spacing to check it against.
    """
    from binding_analysis import GRID_SPACING, RealBindingSiteDetection
    from test_binding_sites import hollow_shell_pdb

    detector = RealBindingSiteDetection()
    sites = detector.detect_binding_sites("1TST", structure_data=hollow_shell_pdb())
    spacing = detector._last_grid_params["grid_spacing_angstrom"]

    assert sites
    for site in sites:
        assert site["volume"] == pytest.approx(
            site["cavity_points"] * spacing ** 3, abs=0.5
        )


def test_grid_spacing_is_reported_with_the_volume():
    """
    Volume scales with the cube of the spacing, so a volume without the
    spacing that produced it cannot be compared with anything.
    """
    from binding_analysis import RealBindingSiteDetection
    from test_binding_sites import hollow_shell_pdb

    detector = RealBindingSiteDetection()
    detector.detect_binding_sites("1TST", structure_data=hollow_shell_pdb())
    assert detector._last_grid_params["grid_spacing_angstrom"] > 0
    assert detector._last_grid_params["point_volume_angstrom3"] == pytest.approx(
        detector._last_grid_params["grid_spacing_angstrom"] ** 3
    )
