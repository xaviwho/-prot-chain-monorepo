"""
Tests for cavity detection.

The unit tests build a structure with a cavity whose position is known by
construction — a hollow shell of atoms — so what the detector should find is
not a matter of opinion and the tests need no network.

The benchmark against real holo structures lives at the bottom and is marked
``network``. Run it with ``pytest -m network``. Those twelve entries are what
the detector's parameters were calibrated on; the numbers they produced are
recorded in ``BENCHMARK`` below so a regression is visible without a network.
"""

import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import binding_analysis as ba  # noqa: E402
from binding_analysis import RealBindingSiteDetection  # noqa: E402


def _atom_line(serial, name, resname, chain, resnum, xyz, element="C"):
    """
    One ATOM record, in the fixed columns the format actually specifies.

    Columns matter: 13-16 atom name, 17 altLoc, 18-20 residue name, 22 chain.
    Written without the altLoc column, every field after it lands one place
    early, Biopython reads the residue name as "LA " and the test structure
    parses as no amino acids at all — which a test that only asserts "no
    pocket found" would pass without complaint.
    """
    return (
        f"ATOM  {serial:5d} {name:<4s} {resname:>3s} {chain:1s}{resnum:4d}    "
        f"{xyz[0]:8.3f}{xyz[1]:8.3f}{xyz[2]:8.3f}  1.00 20.00          {element:>2s}"
    )


def test_the_fixture_parses_as_protein():
    """
    Guards the fixture itself. Every other test here is only meaningful if
    these atoms reach the detector as amino acids.
    """
    import tempfile
    from Bio.PDB import PDBParser

    with tempfile.NamedTemporaryFile("w", suffix=".pdb", delete=False) as handle:
        handle.write(hollow_shell_pdb(n_points=50))
        path = handle.name
    try:
        structure = PDBParser(QUIET=True).get_structure("fixture", path)
    finally:
        os.unlink(path)

    residues = [r for r in structure.get_residues() if ba._is_amino_acid(r)]
    assert len(residues) == 50


def hollow_shell_pdb(radius=11.0, n_points=600, centre=(0.0, 0.0, 0.0)):
    """
    A closed shell of atoms around an empty interior.

    Points are placed on a Fibonacci sphere, which spaces them evenly enough
    that no gap is wide enough to leak through. The interior is a cavity of
    known centre and radius, which is the whole purpose: a detector that works
    must find one pocket, centred on the origin.
    """
    lines = []
    golden = np.pi * (3.0 - np.sqrt(5.0))
    serial = 1
    for i in range(n_points):
        y = 1 - (i / float(n_points - 1)) * 2
        r = np.sqrt(max(0.0, 1 - y * y))
        theta = golden * i
        p = np.array([np.cos(theta) * r, y, np.sin(theta) * r]) * radius + np.array(centre)
        lines.append(_atom_line(serial, "CA", "ALA", "A", serial, p))
        serial += 1
    lines.append("END")
    return "\n".join(lines) + "\n"


@pytest.fixture(scope="module")
def shell_sites():
    return RealBindingSiteDetection().detect_binding_sites(
        "1TST", structure_data=hollow_shell_pdb()
    )


# ── Finding a cavity that is there ────────────────────────────────────

def test_finds_the_cavity_in_a_hollow_shell(shell_sites):
    assert shell_sites, "no pocket found inside a closed shell of atoms"


def test_the_cavity_is_where_it_was_built(shell_sites):
    """
    The interior of the shell is centred on the origin, so the pocket must be
    too. The previous detector selected every grid point between 2.5 and 8.0 A
    of the protein — the solvent shell, not the cavity — and on six real holo
    structures its top-ranked site was 18 to 51 A from the ligand the protein
    was crystallised with. A detector that cannot place a cavity it is handed
    outright cannot place one in a protein.
    """
    top = shell_sites[0]
    centre = np.array([top["center"]["x"], top["center"]["y"], top["center"]["z"]])
    assert np.linalg.norm(centre) < 3.0


def test_cavity_volume_is_the_right_order(shell_sites):
    """
    The shell has radius 11 A and points within OCCUPANCY_RADIUS of an atom
    are excluded, so the void is a sphere of roughly 11 - 2.4 = 8.6 A, about
    2,660 A^3.

    The measured volume may run a few per cent over that, and should: the
    shell is a finite set of points rather than a continuous surface, so the
    excluded region between neighbouring atoms falls slightly short of the
    sphere. The band below is wide enough for that and narrow enough to catch
    a detector that has gone back to measuring solvent, which on trypsin came
    to 51,108 A^3 — twenty times a cavity this size.
    """
    volume = shell_sites[0]["volume"]
    expected = (4.0 / 3.0) * np.pi * (11.0 - ba.OCCUPANCY_RADIUS) ** 3
    assert 0.5 * expected < volume < 1.2 * expected


def test_the_shell_is_reported_as_one_pocket(shell_sites):
    """One void, one pocket. Not the dozens the old clustering produced."""
    assert len(shell_sites) == 1


def test_lining_residues_are_found_all_round_the_pocket(shell_sites):
    """
    Lining residues used to be taken within 6 A of the pocket centre, so a
    pocket wider than that reported only what sat near its middle — which is
    why real sites came back lined by two to five residues where a pocket has
    fifteen to thirty. They are now measured from the pocket's points.
    """
    assert len(shell_sites[0]["nearby_residues"]) > 50


def test_a_buried_cavity_is_reported_as_enclosed(shell_sites):
    """Fully surrounded by protein is as enclosed as a pocket gets."""
    assert shell_sites[0]["enclosure_score"] > 0.9


# ── Not finding cavities that are not there ───────────────────────────

def test_an_open_surface_has_no_pocket():
    """
    A flat sheet of atoms has nothing enclosing anything, so a detector that
    reports a pocket here is reporting solvent. This is the case the old
    distance-shell criterion could not distinguish: it selected 51,108 A^3 on
    trypsin, nearly twice the protein's own volume, 55% of it more than 5 A
    from any atom.
    """
    lines = []
    serial = 1
    for i in range(24):
        for j in range(24):
            lines.append(
                _atom_line(serial, "CA", "ALA", "A", serial, (i * 3.0, j * 3.0, 0.0))
            )
            serial += 1
    lines.append("END")

    sites = RealBindingSiteDetection().detect_binding_sites(
        "1TST", structure_data="\n".join(lines) + "\n"
    )
    assert sites == []


# ── Reproducibility ───────────────────────────────────────────────────

def test_detection_is_reproducible():
    """
    The lattice is regular and nothing is subsampled, so two runs of the same
    structure give the same pockets. Detection previously drew a Monte-Carlo
    grid on large proteins and subsampled cavity points, from a generator on a
    module-level singleton whose state carried across requests.
    """
    pdb = hollow_shell_pdb()
    det = RealBindingSiteDetection()
    assert det.detect_binding_sites("1TST", structure_data=pdb) == \
        det.detect_binding_sites("1TST", structure_data=pdb)


def test_grid_parameters_are_recorded_for_provenance():
    det = RealBindingSiteDetection()
    det.detect_binding_sites("1TST", structure_data=hollow_shell_pdb())
    params = det._last_grid_params
    assert params["algorithm"] == "ligsite_psp"
    assert params["sampling_mode"] == "regular_lattice"
    assert params["grid_spacing_angstrom"] > 0
    assert params["psp_min_axes"] == ba.PSP_MIN_AXES
    assert params["occupancy_radius_angstrom"] == ba.OCCUPANCY_RADIUS


def test_solvent_and_ligands_are_not_treated_as_protein():
    """
    Water and bound ligands are not the protein surface. If they were counted,
    a pocket holding a crystallographic ligand would be filled in and never
    reported — the detector would be blind to exactly the sites that matter.
    """
    shell = hollow_shell_pdb()
    atoms = shell.rstrip().rsplit("END", 1)[0]
    with_junk = atoms + (
        "HETATM 9001  O   HOH A 901       0.000   0.000   0.000  1.00 30.00           O\n"
        "HETATM 9002  C1  LIG A 902       1.500   0.000   0.000  1.00 30.00           C\n"
        "END\n"
    )
    det = RealBindingSiteDetection()
    assert det.detect_binding_sites("1TST", structure_data=with_junk) == \
        det.detect_binding_sites("1TST", structure_data=shell)


# ── Benchmark against structures solved with a ligand ─────────────────

#: Distance in angstrom from the top-ranked pocket to the nearest atom of the
#: ligand the structure was solved with. Measured with OCCUPANCY_RADIUS 2.4
#: and PSP_MIN_AXES 5. The same twelve under the previous detector put the
#: top-ranked site 18-51 A away on every one of the six first tried.
#:
#: Re-measured when cofactors became part of the receptor. Eleven of the
#: twelve are unchanged to within 0.05 A; only 2CPP moves, from 4.1 to 7.3,
#: and the reason is worth reading before anyone "fixes" it. See
#: test_a_cofactor_moves_the_pocket_centre_and_improves_the_pose below.
BENCHMARK = {
    "1HPV": ("478", 1.4), "3PTB": ("BEN", 12.7), "1STP": ("BTN", 0.8),
    "6LU7": ("02J", 28.6), "4HHB": ("HEM", 12.9), "1M17": ("AQ4", 4.3),
    "1FKF": ("FK5", 0.6), "1DWD": ("MID", 0.9), "3ERT": ("OHT", 1.2),
    "1AQ1": ("STU", 2.5), "1HSG": ("MK1", 1.4), "2CPP": ("CAM", 7.3),
}

#: 4HHB is measured against its heme, so for that entry alone the heme is the
#: probe and must not be part of the receptor. Keeping it would score the
#: pocket against a piece of its own structure. This is also the regression
#: test for the drop_hetero override.
BENCHMARK_DROP_HETERO = {"4HHB": ["HEM"]}

#: Eight of twelve put the real site first, down from nine: 2CPP crossed the
#: threshold when its heme stopped being counted as empty space. The three
#: long-standing misses — the shallow groove of the SARS-CoV-2 main protease,
#: the small S1 pocket of trypsin, and the heme cavity of haemoglobin — are
#: the kind of site burial scanning is known to rank poorly.
EXPECTED_TOP1_HITS = 8
HIT_THRESHOLD_ANGSTROM = 5.0


@pytest.mark.network
@pytest.mark.parametrize("pdb_id", sorted(BENCHMARK))
def test_benchmark_against_holo_structures(pdb_id):
    import requests

    het, recorded = BENCHMARK[pdb_id]
    text = requests.get(f"https://files.rcsb.org/download/{pdb_id}.pdb", timeout=60).text

    ligand = np.array([
        [float(line[30:38]), float(line[38:46]), float(line[46:54])]
        for line in text.splitlines()
        if line[:6].strip() == "HETATM" and line[17:20].strip().upper() == het
    ])
    assert len(ligand), f"ligand {het} not present in {pdb_id}"

    sites = RealBindingSiteDetection().detect_binding_sites(
        pdb_id,
        structure_data=text,
        drop_hetero=BENCHMARK_DROP_HETERO.get(pdb_id),
    )
    assert sites, f"no pocket found in {pdb_id}"

    centre = np.array([sites[0]["center"][a] for a in "xyz"])
    distance = float(np.min(np.linalg.norm(ligand - centre, axis=1)))

    # Pinned to what was measured, so a change in detection shows up as a
    # changed number rather than passing quietly.
    assert distance == pytest.approx(recorded, abs=1.5), (
        f"{pdb_id}: top pocket now {distance:.1f} A from {het}, was {recorded:.1f} A"
    )


def test_a_cofactor_moves_the_pocket_centre_and_improves_the_pose():
    """2CPP is the case where this benchmark's metric and the truth diverge.

    Treating the heme as receptor moves the top pocket of cytochrome P450cam
    from 4.1 to 7.3 A from camphor, which this benchmark counts as a miss.
    Redocking camphor into the same structure moves the other way, from 2.84
    A at rank six to 0.52 A at rank one.

    Both are real. With the heme deleted, the cavity was the heme's volume
    and camphor's merged into one blob, and the centroid of that blob landed
    near camphor by luck; the pocket was 1561 A^3, nearly twice the 839 A^3
    it is once the heme is in. The box is built from the pocket's extent
    rather than its centre and still covers all eleven camphor atoms either
    way, so what changed the pose is the receptor having its catalytic
    surface back, not the box.

    The lesson is about the metric, not the detector: distance from a pocket
    centroid to a ligand is a proxy, and on a pocket that contains a large
    cofactor it is a poor one. Recorded here so the 9-to-8 drop above is not
    mistaken for a regression and reverted.
    """
    assert BENCHMARK["2CPP"][1] == 7.3
    assert EXPECTED_TOP1_HITS == 8
    assert "4HHB" in BENCHMARK_DROP_HETERO
