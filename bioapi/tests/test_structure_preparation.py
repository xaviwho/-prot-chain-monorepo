"""
Tests for the structure-preparation stage.

These run offline against a synthetic PDB held in this file. Pinning the stage
to a fixture rather than to an RCSB entry matters for two reasons: the tests do
not need the network, and RCSB revises entries, so a test written against a
live download silently changes what it asserts.

The fixture is deliberately small and hand-countable: one chain, five residues,
one water and one ligand, so every number asserted below can be verified by
reading the file.
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from Bio.PDB import PDBParser  # noqa: E402

from structure_analysis import StructurePreparation  # noqa: E402


# Five residues of backbone + CB, one water, one two-atom ligand.
# GLY has no CB, so the atom count is deliberately not a round multiple.
FIXTURE_PDB = """\
HEADER    TEST STRUCTURE                          01-JAN-00   TEST
EXPDTA    X-RAY DIFFRACTION
REMARK   2 RESOLUTION.    1.80 ANGSTROMS.
ATOM      1  N   ALA A   1      11.104  13.207  10.000  1.00 20.00           N
ATOM      2  CA  ALA A   1      12.560  13.207  10.000  1.00 20.00           C
ATOM      3  C   ALA A   1      13.000  14.600  10.400  1.00 20.00           C
ATOM      4  O   ALA A   1      12.200  15.500  10.600  1.00 20.00           O
ATOM      5  CB  ALA A   1      13.100  12.700   8.700  1.00 20.00           C
ATOM      6  N   GLY A   2      14.300  14.800  10.500  1.00 20.00           N
ATOM      7  CA  GLY A   2      14.900  16.100  10.800  1.00 20.00           C
ATOM      8  C   GLY A   2      16.400  16.000  10.900  1.00 20.00           C
ATOM      9  O   GLY A   2      17.000  14.900  10.900  1.00 20.00           O
ATOM     10  N   VAL A   3      17.000  17.200  11.000  1.00 20.00           N
ATOM     11  CA  VAL A   3      18.450  17.300  11.200  1.00 20.00           C
ATOM     12  C   VAL A   3      19.000  18.700  10.900  1.00 20.00           C
ATOM     13  O   VAL A   3      18.300  19.700  11.000  1.00 20.00           O
ATOM     14  CB  VAL A   3      19.100  16.300  10.200  1.00 20.00           C
ATOM     15  N   LEU A   4      20.300  18.700  10.600  1.00 20.00           N
ATOM     16  CA  LEU A   4      21.100  19.900  10.300  1.00 20.00           C
ATOM     17  C   LEU A   4      22.560  19.600  10.000  1.00 20.00           C
ATOM     18  O   LEU A   4      23.000  18.450  10.100  1.00 20.00           O
ATOM     19  CB  LEU A   4      20.900  20.900  11.450  1.00 20.00           C
ATOM     20  N   TRP A   5      23.300  20.620   9.600  1.00 20.00           N
ATOM     21  CA  TRP A   5      24.750  20.500   9.300  1.00 20.00           C
ATOM     22  C   TRP A   5      25.200  21.800   8.650  1.00 20.00           C
ATOM     23  O   TRP A   5      24.500  22.800   8.700  1.00 20.00           O
ATOM     24  CB  TRP A   5      25.100  19.300   8.400  1.00 20.00           C
TER      25      TRP A   5
HETATM   26  O   HOH A 101      30.000  30.000  30.000  1.00 30.00           O
HETATM   27  C1  LIG A 201      40.000  40.000  40.000  1.00 25.00           C
HETATM   28  C2  LIG A 201      41.500  40.000  40.000  1.00 25.00           C
END
"""

N_AMINO_ACIDS = 5
N_PROTEIN_ATOMS = 24
N_WATERS = 1
N_LIGAND_RESIDUES = 1
N_LIGAND_ATOMS = 2


@pytest.fixture(scope="module")
def structure(tmp_path_factory):
    path = tmp_path_factory.mktemp("pdb") / "fixture.pdb"
    path.write_text(FIXTURE_PDB)
    return PDBParser(QUIET=True).get_structure("fixture", str(path))


@pytest.fixture(scope="module")
def results():
    """
    Goes through the public entry point with the structure supplied as text,
    so the tests exercise the path a caller actually uses — including the
    provenance record, which is attached there — and never touch the network.
    """
    return StructurePreparation().prepare_structure("1TST", structure_data=FIXTURE_PDB)


# ── What the stage reports about the contents ─────────────────────────

def test_residue_count_excludes_solvent_and_ligands(results):
    """
    num_residues must mean amino acids.

    The fixture holds five residues, one water and one ligand. Counting every
    entry in the chain gives seven. On a real entry the gap is far larger:
    4HHB reports 801 against 574 actual amino acids, because 221 waters and
    six hetero groups are counted as residues. Everything derived from this
    number — the size classification, the completeness ratio — inherits the
    error.
    """
    assert results["num_residues"] == N_AMINO_ACIDS


def test_atom_count_excludes_solvent_and_ligands(results):
    """Atoms belonging to waters and ligands are not part of the protein."""
    assert results["num_atoms"] == N_PROTEIN_ATOMS


def test_non_protein_contents_are_reported_separately(results):
    """
    A structure's waters and ligands are not noise to be dropped silently.

    Whether an entry carries a co-crystallised ligand decides whether the
    pocket found downstream is empty or already occupied, so the stage has to
    say what else is in the file rather than leave the reader to assume there
    is nothing.
    """
    assert results["num_waters"] == N_WATERS
    assert results["num_ligands"] == N_LIGAND_RESIDUES
    assert [lig["residue_name"] for lig in results["ligands"]] == ["LIG"]
    assert results["ligands"][0]["num_atoms"] == N_LIGAND_ATOMS


def test_amino_acid_composition_counts_only_amino_acids(results):
    composition = results["amino_acid_composition"]
    assert sum(composition.values()) == N_AMINO_ACIDS
    assert "HOH" not in composition
    assert "LIG" not in composition


# ── Derived quantities ────────────────────────────────────────────────

def test_molecular_weight_is_the_polypeptide_mass(results):
    """
    Sum of free amino-acid masses, less one water per peptide bond.

    ALA 89.09 + GLY 75.03 + VAL 117.15 + LEU 131.17 + TRP 204.23 = 616.67,
    less 4 x 18.015 = 544.61.
    """
    assert results["molecular_weight"] == pytest.approx(544.61, abs=0.02)


def test_classification_uses_the_amino_acid_count(results):
    """Five residues is a peptide, whatever else shares the file."""
    assert results["protein_classification"] == "peptide"


def test_centre_of_mass_is_of_the_protein_only(results):
    """
    A water at (30,30,30) and a ligand at (40,40,40) sit far from the protein.

    If they are included the centre is dragged towards them, and the centre is
    what a reader uses to judge where the structure sits. Every protein atom
    here has x between 11.1 and 25.2, so a centre outside that range means
    solvent was counted.
    """
    assert 11.0 < results["center_of_mass"]["x"] < 26.0


def test_completeness_is_measured_against_expected_atoms(results):
    """
    Completeness compares observed heavy atoms to the atoms those residues
    should have, rather than to a flat eight per residue.

    The fixture is deliberately truncated at CB, so side chains really are
    missing and completeness should say so. Expected heavy atoms:
    ALA 5 + GLY 4 + VAL 7 + LEU 8 + TRP 14 = 38. Present: 5 + 4 + 5 + 5 + 5 =
    24. So 24/38 = 0.632.

    The old divisor could not express this. It counted waters, and it compared
    against a constant that is not the atom count of any residue, so an NMR
    model carrying hydrogens (1HIU: 784 atoms over 51 residues) saturated at
    1.0 however much was missing, while a complete crystal structure (1CRN)
    scored 0.889 and looked defective.
    """
    quality = results["quality_metrics"]
    assert quality["expected_heavy_atoms"] == 38
    assert quality["observed_heavy_atoms"] == 24
    assert quality["completeness"] == pytest.approx(24 / 38, abs=0.001)


def test_completeness_is_one_when_nothing_is_missing():
    """A residue with every heavy atom present scores 1.0."""
    complete_glycine = """\
ATOM      1  N   GLY A   1      11.104  13.207  10.000  1.00 20.00           N
ATOM      2  CA  GLY A   1      12.560  13.207  10.000  1.00 20.00           C
ATOM      3  C   GLY A   1      13.000  14.600  10.400  1.00 20.00           C
ATOM      4  O   GLY A   1      12.200  15.500  10.600  1.00 20.00           O
END
"""
    res = StructurePreparation().prepare_structure("1TST", structure_data=complete_glycine)
    assert res["quality_metrics"]["completeness"] == pytest.approx(1.0)


def test_resolution_comes_from_the_header(results):
    assert results["quality_metrics"]["resolution"] == pytest.approx(1.80)


# ── Secondary structure ───────────────────────────────────────────────

def test_secondary_structure_counts_are_residues_not_segments(results):
    """
    `helices` and `sheets` must always mean the same thing.

    The phi/psi path returns a count of residues; the header fallback returns
    a count of HELIX and SHEET records, which are segments. Same key names,
    different units, and nothing in the payload says which you are reading —
    so "helices: 12" is either twelve residues or twelve helices depending on
    a branch the caller cannot see. The unit is now explicit.
    """
    ss = results["secondary_structure"]
    assert ss["unit"] in {"residues", "segments"}
    assert ss["helices"] + ss["sheets"] + ss["coils"] == ss["total_assigned"]


def test_secondary_structure_percentages_agree_with_counts(results):
    ss = results["secondary_structure"]
    if ss["total_assigned"] == 0:
        pytest.skip("nothing assigned for this fixture")
    expected = round(ss["helices"] / ss["total_assigned"] * 100, 1)
    assert ss["helix_percentage"] == pytest.approx(expected, abs=0.05)


# ── Reproducibility and provenance ────────────────────────────────────

def test_analysis_is_deterministic():
    prep = StructurePreparation()
    first = prep.prepare_structure("1TST", structure_data=FIXTURE_PDB)
    second = prep.prepare_structure("1TST", structure_data=FIXTURE_PDB)
    # The timestamp in the provenance record is the one thing that must differ.
    first["provenance"].pop("computed_at", None)
    second["provenance"].pop("computed_at", None)
    assert first == second


def test_results_carry_a_provenance_record(results):
    """
    Every other stage attaches one. Structure preparation is the stage whose
    output every later stage is built on, and it was the only one committing
    to the ledger with no record of how it was produced.
    """
    prov = results.get("provenance")
    assert prov is not None, "structure preparation must attach a provenance record"
    assert prov["method"]
    assert prov["software"]
    assert prov["is_deterministic"] is True


# ── Input handling ────────────────────────────────────────────────────

@pytest.mark.parametrize(
    "bad_id",
    ["", "NOPE!", "../../etc/passwd", "1AB", "12345", "1ab c"],
)
def test_malformed_pdb_ids_are_rejected_before_any_fetch(bad_id):
    """
    A PDB ID is four alphanumerics. Anything else is a mistake, and should be
    named as one rather than interpolated into a download URL and reported as
    a failed analysis.
    """
    prep = StructurePreparation()
    with pytest.raises(ValueError):
        prep.prepare_structure(bad_id)
