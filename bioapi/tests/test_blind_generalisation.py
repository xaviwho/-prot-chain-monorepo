"""What the docking stage does on structures nobody chose.

tests/test_docking_setup.py redocks nine complexes and the top pose lands
within 2 A on six. Those nine are the classic docking validation cases, picked
by people -- including whoever wrote that list -- who knew what they wanted to
show. A success rate measured on them describes them.

tests/data/blind_redocking.json records the same production path run against
60 structures drawn by rule from RCSB: X-ray, 2.0 A or better, carrying a
ligand of formula weight 250-600, sampled from 37,961 matching entities at 40
random offsets under a fixed seed, with the 12 structures this repository
already uses removed. The ligand in each was chosen by rule, not by hand.

These tests read that record. They are offline and fast; they do not re-dock.
Their job is to keep the number in molecular_docking.BLIND_VALIDATION tied to
the measurement it came from, so the claim cannot drift away from the data.
"""
import json
import os
import statistics

import pytest

import molecular_docking as md

DATA = os.path.join(os.path.dirname(__file__), "data", "blind_redocking.json")


@pytest.fixture(scope="module")
def blind():
    with open(DATA) as fh:
        return json.load(fh)


@pytest.fixture(scope="module")
def posed(blind):
    return [r for r in blind["results"] if r["status"] == "ok"]


def test_the_set_was_chosen_by_rule_and_not_by_hand(blind):
    rule = blind["selection_rule"]
    assert rule["total_matching_ligand_entities"] > 30000
    assert "seed" in rule["sampling"]
    assert len(blind["results"]) == 60
    # Nothing from the curated benchmarks may appear, or it is not blind.
    used = {"1HPV", "3PTB", "1STP", "3ERT", "1AQ1", "1HSG", "2CPP", "1M17",
            "1FKF", "1DWD", "4HHB", "6LU7"}
    assert not ({r["pdb_id"] for r in blind["results"]} & used)


def test_the_blind_success_rate_is_what_is_published(posed):
    """The headline, and the reason this file exists.

    Seven of thirty-six, against six of nine on the curated set. The gap is
    the finding: the curated figure is a property of those nine structures.
    """
    under_two = [r for r in posed if r["top_rmsd"] < 2.0]
    assert len(posed) == md.BLIND_VALIDATION["produced_a_pose"] == 36
    assert len(under_two) == md.BLIND_VALIDATION["top_pose_under_2A"] == 7
    best = [r for r in posed if r["best_rmsd"] < 2.0]
    assert len(best) == md.BLIND_VALIDATION["best_pose_under_2A"] == 8
    # Far below the curated rate. If this ever stops being true, the claim in
    # BLIND_VALIDATION needs re-measuring, not editing.
    assert len(under_two) / len(posed) < 0.5


def test_most_failures_are_the_wrong_pocket_not_a_bad_pose(posed):
    """Where the stage actually breaks.

    A pose can only be right if the search box contained the ligand. Splitting
    the failures on that tells you which component to fix, and it is not the
    one I assumed: docking is handed the wrong region more often than it
    fumbles the right one.
    """
    covered = [r for r in posed if r.get("ligand_fraction_in_box", 0) >= 0.9]
    missed = [r for r in posed if r.get("ligand_fraction_in_box", 1) < 0.9]
    assert len(missed) > len(covered) / 2, "box coverage no longer dominates"

    # Every success had the ligand fully inside the box. That is not a
    # tautology -- a pose can be right while part of the ligand sits outside
    # the box -- but it did not happen once.
    for r in posed:
        if r["top_rmsd"] < 2.0:
            assert r.get("ligand_fraction_in_box", 0) >= 0.9, r["pdb_id"]


def test_re_ranking_the_pockets_cannot_rescue_it(posed):
    """Why the fix is not a better sort.

    The detector reaching the right cavity at some rank is the ceiling for any
    re-ranking. It is well short of all of them, so the limit is what cavity
    detection finds, not the order it reports.
    """
    judged = [r for r in posed if "any_pocket_covers_ligand" in r]
    ceiling = [r for r in judged if r["any_pocket_covers_ligand"]]
    at_rank_one = [r for r in judged if r.get("rank1_box_covers_ligand")]
    assert len(at_rank_one) < len(ceiling)          # ranking loses some
    assert len(ceiling) < len(judged)               # detection loses more
    gained_by_perfect_ranking = len(ceiling) - len(at_rank_one)
    never_found = len(judged) - len(ceiling)
    assert never_found > gained_by_perfect_ranking, (
        "re-ranking is now the bigger lever; re-measure before trusting this"
    )


def test_a_correct_box_is_necessary_and_not_sufficient(posed):
    """Docking is the second limit, and a real one."""
    covered = [r for r in posed if r.get("ligand_fraction_in_box", 0) >= 0.9]
    good = [r for r in covered if r["top_rmsd"] < 2.0]
    assert good, "no structure succeeded even with the ligand in the box"
    assert len(good) < len(covered), "docking no longer fails on a correct box"
    assert len(good) / len(covered) < 0.75


def test_the_median_blind_pose_is_nowhere_near_the_ligand(posed):
    median = statistics.median(r["top_rmsd"] for r in posed)
    assert median == pytest.approx(
        md.BLIND_VALIDATION["median_top_pose_rmsd_angstrom"], abs=0.5)
    assert median > 5.0


def test_some_modern_structures_cannot_be_fetched_at_all(blind):
    """A coverage gap the curated nine could never have shown.

    The pipeline fetches the legacy PDB format only. Large and recent entries
    are distributed as mmCIF alone, so they 404 before any science happens.
    All nine curated structures are old enough to have a .pdb file.
    """
    not_found = [r for r in blind["results"]
                 if r["status"] == "error" and "404" in r.get("error", "")]
    assert len(not_found) >= 5, "mmCIF-only entries no longer fail; re-measure"
    assert len(not_found) / len(blind["results"]) > 0.1


def test_a_docking_result_carries_its_blind_accuracy():
    v = md.BLIND_VALIDATION
    assert v["curated_nine_top_pose_under_2A"] == 6
    assert v["top_pose_under_2A"] < v["produced_a_pose"] / 2
    assert "hypothesis to test" in v["read_this_as"]
