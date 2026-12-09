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

@pytest.mark.parametrize("spacing", [1.5, 2.0])
def test_volume_follows_grid_spacing(spacing):
    """Volume must use the spacing actually used. The old code hardcoded
    1.5**3, under-reporting by ~2.4x whenever 2.0 A spacing was selected."""
    detector = RealBindingSiteDetection()
    detector._calculate_druggability_score = lambda *a, **k: 1.0
    axis = np.arange(0.0, 12.0, spacing)
    xx, yy, zz = np.meshgrid(axis, axis, axis)
    points = np.column_stack([xx.ravel(), yy.ravel(), zz.ravel()])
    far_protein = np.array([[100.0, 100.0, 100.0], [101.0, 100.0, 100.0]])

    sites = detector._cluster_cavity_points(points, far_protein, [], spacing ** 3)

    # Reported volume must equal the points retained times the cell volume.
    clustered = sum(s["cavity_points"] for s in sites)
    assert sum(s["volume"] for s in sites) == pytest.approx(
        clustered * spacing ** 3, abs=0.5
    )


def test_monte_carlo_sampling_uses_box_share_not_grid_cell():
    """When the grid is replaced by uniform sampling there is no cell, so each
    point represents an equal share of the bounding box."""
    detector = RealBindingSiteDetection()
    detector._calculate_druggability_score = lambda *a, **k: 1.0
    rng = np.random.default_rng(0)
    n = 4000
    point_volume = 12.0 ** 3 / n
    points = rng.uniform(0, 12.0, size=(n, 3))
    far_protein = np.array([[100.0, 100.0, 100.0], [101.0, 100.0, 100.0]])

    sites = detector._cluster_cavity_points(points, far_protein, [], point_volume)

    clustered = sum(s["cavity_points"] for s in sites)
    assert sum(s["volume"] for s in sites) == pytest.approx(
        clustered * point_volume, abs=0.5
    )


def test_merged_sites_sum_their_volumes():
    """The old merge loop added volume to a dict it then discarded, so merged
    pockets reported an arbitrary volume."""
    detector = RealBindingSiteDetection()
    sites = [
        {"site_id": 1, "center": {"x": 0.0, "y": 0.0, "z": 0.0},
         "volume": 300.0, "cavity_points": 100, "druggability_score": 0.60},
        {"site_id": 2, "center": {"x": 4.0, "y": 0.0, "z": 0.0},
         "volume": 500.0, "cavity_points": 150, "druggability_score": 0.90},
    ]
    merged = detector._merge_and_filter_sites(sites)

    assert len(merged) == 1
    assert merged[0]["volume"] == pytest.approx(800.0)
    assert merged[0]["cavity_points"] == 250
    # The higher-scoring pocket is the representative.
    assert merged[0]["druggability_score"] == pytest.approx(0.90)
