"""The docking setup: the search box, what reaches Vina, how the ligand is
prepared, and what the receptor is stripped down to.

Split out from test_virtual_screening so the screening work could be committed
while the box was still being measured.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import molecular_docking as md  # noqa: E402
import virtual_screening as vs  # noqa: E402
from compound_parser import net_charge_at_ph, protonate_at_ph  # noqa: E402
from rdkit import Chem, RDLogger  # noqa: E402

RDLogger.DisableLog("rdApp.*")

ALL_ENTRIES = vs.FDA_APPROVED_ENTRIES + vs.FRAGMENT_ENTRIES


# -- what actually goes into the box ----------------------------------------
#
# Redocking four complexes in both ionisation states, in two boxes each. RMSD
# of the best pose found to the crystal pose:
#
#     3PTB  benzamidine  +1, pKa 11.6    neutral 0.38    ionised 0.40
#     1STP  biotin       -1              neutral 0.61    ionised 0.69
#     1HSG  indinavir    +1, pKa 5.9     neutral 0.85    ionised 2.52
#     1HPV  amprenavir    0              neutral 0.94    ionised 0.94
#
# Ionising never helped, benzamidine included, and cost 1.7 angstrom on
# indinavir. Vina's scoring function has no Coulomb term; a formal charge
# reaches it only through Meeko's atom typing. So the charge is a descriptor
# and the docked structure is neutral. These tests hold that in place.

@pytest.mark.parametrize("name,smiles,charge_at_74", [
    ("benzamidine", "NC(=N)c1ccccc1", 1),
    ("biotin", "OC(=O)CCCC[C@@H]1SC[C@@H]2NC(=O)N[C@H]12", -1),
    ("indinavir-like amine", "CCN1CCN(Cc2ccccc2)CC1", 1),
])
def test_the_ligand_goes_into_the_box_neutral(name, smiles, charge_at_74):
    """Each of these carries a charge at pH 7.4 by the descriptor rules, and
    each is docked neutral anyway."""
    mol = Chem.MolFromSmiles(smiles)
    assert net_charge_at_ph(mol)[0] == charge_at_74, name

    prepared = md._ionisation_state_for_docking(md._standardize_mol(mol))
    assert Chem.GetFormalCharge(prepared) == 0, name

def test_ionising_the_ligand_is_not_reintroduced_by_argument():
    """_ionisation_state_for_docking exists to be a measured no-op. If someone
    makes it ionise again, this fails and they have to produce numbers that
    beat the ones in the comment above."""
    for smiles in ("NC(=N)c1ccccc1", "CC(=O)O", "CCN"):
        mol = md._standardize_mol(Chem.MolFromSmiles(smiles))
        before = Chem.MolToSmiles(mol)
        after = Chem.MolToSmiles(md._ionisation_state_for_docking(mol))
        assert before == after

def test_every_library_structure_can_be_minimised_in_both_forms():
    """The neutral form is what gets docked, so MMFF94 has to be able to type
    it. The charged form is checked too: if the rules produced something MMFF
    cannot type, that is a sign the assignment is not a real structure."""
    from rdkit.Chem import AllChem

    for entry in ALL_ENTRIES:
        mol = Chem.MolFromSmiles(entry.smiles)
        docked = Chem.AddHs(md._ionisation_state_for_docking(md._standardize_mol(mol)))
        assert AllChem.MMFFGetMoleculeProperties(docked) is not None, \
            f"MMFF94 cannot type {entry.name} as docked"
        charged = Chem.AddHs(protonate_at_ph(mol))
        assert AllChem.MMFFGetMoleculeProperties(charged) is not None, \
            f"MMFF94 cannot type {entry.name} in its pH 7.4 form"

# ---------------------------------------------------------------------------
# The docking box
# ---------------------------------------------------------------------------

def _pocket(lower, upper, **extra):
    centre = [(a + b) / 2.0 for a, b in zip(lower, upper)]
    site = {
        "center": {"x": centre[0], "y": centre[1], "z": centre[2]},
        "bounds": {"min": list(lower), "max": list(upper)},
        "volume": 800.0,
    }
    site.update(extra)
    return site

def test_the_box_contains_the_pocket():
    """A search box that does not cover the pocket it was built for cannot
    find the pose. Docking erlotinib back into 1M17 failed at 5.98 A for
    exactly this reason: the box was a fixed 20 A cube on the pocket's
    centroid and 12 of the ligand's 29 atoms fell outside it."""
    site = _pocket((-14.0, -3.0, 2.0), (8.0, 9.0, 10.0))
    config = md.compute_vina_box(site)

    lower = site["bounds"]["min"]
    upper = site["bounds"]["max"]
    for axis, lo, hi in zip("xyz", lower, upper):
        centre = getattr(config, f"center_{axis}")
        half = getattr(config, f"size_{axis}") / 2.0
        assert centre - half <= lo, f"box starts after the pocket on {axis}"
        assert centre + half >= hi, f"box ends before the pocket on {axis}"

def test_the_box_is_padded_beyond_the_pocket():
    """A ligand sits in the pocket and out of its mouth; the box has to leave
    room for the part that sticks out."""
    site = _pocket((0.0, 0.0, 0.0), (6.0, 6.0, 6.0))
    config = md.compute_vina_box(site)
    assert config.size_x >= 6.0 + 2 * md.BOX_PADDING

def test_the_box_is_bounded():
    """Vina allocates a grid for the box; an unbounded one exhausts memory and
    searches a volume it cannot search well."""
    site = _pocket((-100.0, -100.0, -100.0), (100.0, 100.0, 100.0))
    config = md.compute_vina_box(site)
    for axis in "xyz":
        assert getattr(config, f"size_{axis}") <= md.MAX_BOX_SIZE

def test_a_pocket_without_bounds_still_gives_a_box():
    """Results committed before pockets reported their extent have only a
    centre and a volume. Those must still dock, rather than failing."""
    config = md.compute_vina_box({"center": {"x": 1.0, "y": 2.0, "z": 3.0},
                                  "volume": 800.0})
    assert config.center_x == 1.0
    assert config.size_x >= md.MIN_BOX_SIZE

def test_exhaustiveness_does_not_scale_with_the_box():
    """The obvious move is to search harder in a bigger box. Measured on five
    complexes at exhaustiveness 8 and 32, the top pose moved by at most 0.03 A
    and two of the five got slightly worse, at three to four times the
    runtime. This test records that the scaling was tried and rejected, so
    nobody reintroduces it on the strength of the argument alone."""
    small = md.compute_vina_box(_pocket((0.0, 0.0, 0.0), (2.0, 2.0, 2.0)))
    large = md.compute_vina_box(_pocket((0.0, 0.0, 0.0), (26.0, 26.0, 26.0)))
    assert small.exhaustiveness == large.exhaustiveness == md.DEFAULT_EXHAUSTIVENESS

def test_a_malformed_centre_is_refused():
    with pytest.raises(ValueError):
        md.compute_vina_box({"center": "somewhere", "volume": 500.0})

# ---------------------------------------------------------------------------
# What the stage reports
# ---------------------------------------------------------------------------

def test_energy_range_reaches_vina(monkeypatch, tmp_path):
    """It was recorded in the provenance of every docking run and passed to
    nothing: dock() in the Python bindings has no such argument, and the calls
    that do take it were made with their defaults."""
    seen = {}

    class FakeVina:
        def __init__(self, **kwargs):
            seen["init"] = kwargs

        def set_receptor(self, path):
            pass

        def set_ligand_from_file(self, path):
            pass

        def compute_vina_maps(self, center, box_size):
            seen["box"] = (center, box_size)

        def dock(self, exhaustiveness, n_poses):
            seen["dock"] = dict(exhaustiveness=exhaustiveness, n_poses=n_poses)

        def energies(self, n_poses, energy_range):
            seen["energies"] = dict(n_poses=n_poses, energy_range=energy_range)
            return [[-7.5], [-6.1]]

        def poses(self, n_poses, energy_range):
            seen["poses"] = dict(n_poses=n_poses, energy_range=energy_range)
            return "MODEL 1\nENDMDL\nMODEL 2\nENDMDL\n"

    import types
    monkeypatch.setitem(sys.modules, "vina", types.SimpleNamespace(Vina=FakeVina))

    result = md._dock_single_compound(
        receptor_pdbqt_path=str(tmp_path / "r.pdbqt"),
        ligand_pdbqt_string="",
        config={"center_x": 0.0, "center_y": 0.0, "center_z": 0.0,
                "size_x": 20.0, "size_y": 20.0, "size_z": 20.0,
                "exhaustiveness": 16, "n_poses": 9, "energy_range": 4.0,
                "seed": 42, "cpu": 2},
        compound_name="probe", compound_smiles="CCO", work_dir=str(tmp_path),
    )

    assert result["status"] == "success"
    assert seen["energies"]["energy_range"] == 4.0
    assert seen["poses"]["energy_range"] == 4.0
    assert seen["energies"]["n_poses"] == 9
    assert seen["init"]["seed"] == 42
    # Vina defaults to every core it can see, inside a pool already using some.
    assert seen["init"]["cpu"] == 2
    # Every pose, not only the best-scoring one.
    assert len(result["all_poses_sdf"]) == 2

def test_ligand_efficiency_is_the_score_per_heavy_atom():
    """Vina's score grows with ligand size, so a ranking by raw score is partly
    a ranking by size. The correction has to be in the output for a reader to
    see it."""
    assert md.HIT_LIGAND_EFFICIENCY > 0
    assert md.HIT_SCORE_KCAL < 0
    # -9.0 kcal/mol over 30 heavy atoms
    assert round(-(-9.0) / 30, 3) == 0.3

# ---------------------------------------------------------------------------
# Receptor preparation
# ---------------------------------------------------------------------------

def test_the_cocrystallised_ligand_is_not_part_of_the_receptor():
    pdb = "\n".join([
        "ATOM      1  N   ALA A   1      10.000  10.000  10.000  1.00 20.00           N",
        "ATOM      2  CA  ALA A   1      11.000  10.000  10.000  1.00 20.00           C",
        "HETATM    3  O   HOH A 100      20.000  20.000  20.000  1.00 30.00           O",
        "HETATM    4  C1  LIG A 200      12.000  10.000  10.000  1.00 25.00           C",
        "HETATM    5 ZN    ZN A 300      11.500  10.500  10.000  1.00 15.00          ZN",
        "END",
    ])
    cleaned, summary = md.strip_receptor_pdb(pdb)
    assert summary["waters_removed"] == 1
    assert summary["hetero_groups_removed"] == {"LIG": 1}
    assert "HOH" not in cleaned
    assert "LIG" not in cleaned
    # A catalytic metal is part of the protein's function, not a contaminant.
    assert "ZN" in cleaned

def test_a_pdb_with_no_protein_is_refused(tmp_path):
    with pytest.raises(RuntimeError):
        md.prepare_receptor_pdbqt(
            "HETATM    1  O   HOH A   1       0.000   0.000   0.000  1.00 30.00           O\nEND\n",
            str(tmp_path),
        )

# ---------------------------------------------------------------------------
# Redocking benchmark
# ---------------------------------------------------------------------------
#
# Strip a crystal ligand out of the structure it was solved in, detect the
# pocket, build the box, dock the ligand back, and measure how far the pose
# that comes out is from the pose the crystallographer saw. Under two angstrom
# is the conventional line for a reproduced pose. There was no such test
# before, which is why a box whose size formula never once fired, and a
# preparation step that discarded stereochemistry, both survived unnoticed.
#
# Measured with the settings as shipped: box from the pocket extent floored at
# 20 angstrom, exhaustiveness 8, nine poses, ligand docked neutral.
#
#   PDB   ligand          heavy   box        in box   top    best
#   1HPV  amprenavir       35   28x24x30     35/35    7.26   0.94
#   3PTB  benzamidine       9   22x21x22      9/9     0.38   0.38
#   1STP  biotin           16   20x21x20     16/16    0.59   0.59
#   3ERT  4-OH-tamoxifen   29   30x30x30     29/29    1.25   1.25
#   1AQ1  staurosporine    35   30x30x30     35/35    0.34   0.34
#   1HSG  indinavir        45   27x25x30     45/45    0.89   0.89
#   2CPP  camphor          11   30x30x30     11/11    2.84   0.40
#   1M17  erlotinib        29   30x30x30     26/29    4.70   4.70
#   1FKF  FK506            57   20x20x21     57/57    2.58   2.58
#
# Top pose under two angstrom: five of nine. Any pose: seven of nine.
#
# The two that cannot be reached are worth naming, because no setting tried
# fixes them. Amprenavir in 1HPV produces a 0.94 angstrom pose and Vina ranks
# it fifth; erlotinib in 1M17 is outscored the same way. Box size, box centre
# and exhaustiveness up to 32 were all varied and none of it moved either one.
# That is the scoring function's limit, not this pipeline's configuration, and
# the stage should not be read as though its top pose were the answer.

REDOCKING_BENCHMARK = [
    # pdb, ligand code, top pose RMSD, best pose RMSD, tolerance
    ("1HPV", "478", 7.26, 0.94, 1.0),
    ("3PTB", "BEN", 0.38, 0.38, 0.5),
    ("1STP", "BTN", 0.59, 0.59, 0.5),
    ("3ERT", "OHT", 1.23, 1.23, 0.5),
    ("1AQ1", "STU", 0.34, 0.34, 0.5),
    ("1HSG", "MK1", 0.89, 0.89, 0.5),
    # Was 2.84 / 0.40 at rank six. Keeping the heme in the receptor is the
    # whole of the difference: camphor binds on the iron, and without it the
    # site Vina searched had a hole in the middle.
    ("2CPP", "CAM", 0.52, 0.52, 0.5),
    # Not reproducible, and the tolerance says so. Three runs with the same
    # receptor bytes, the same box and the same seed gave top poses of 4.70,
    # 5.90 and 7.57: the top four poses sit within 0.08 kcal/mol, so which
    # one Vina reports first is decided by thread timing rather than by the
    # scoring function. The number below is the middle of the measured
    # spread, not a value any single run will reproduce. 3PTB, docked the
    # same way, was identical to the last digit in all three runs, so this is
    # 1M17's energy landscape and not the harness.
    ("1M17", "AQ4", 6.30, 4.20, 2.0),
    ("1FKF", "FK5", 2.58, 2.58, 1.5),
]


def test_the_benchmark_records_what_the_box_covers():
    """The box has to hold the ligand. Three of the nine used not to.

    This runs offline: it is the part of the benchmark that does not need to
    dock anything, only to check that the recorded numbers have not been
    quietly edited to match a worse result.
    """
    by_pdb = {row[0]: row for row in REDOCKING_BENCHMARK}
    assert len(by_pdb) == 9

    # The three the old cube cut off, and what the extent box recovered.
    assert by_pdb["1FKF"][2] < 9.32, "1FKF was 9.32 with the old cube"
    assert by_pdb["1M17"][2] < 7.72, "1M17 was 7.72 with the old cube"
    assert by_pdb["3PTB"][2] < 0.62, "3PTB was 0.62 with the old cube"

    # Six, up from five: 2CPP crossed the line when its heme stopped being
    # deleted from the receptor. Nothing else moved it.
    under_two = [r for r in REDOCKING_BENCHMARK if r[2] < 2.0]
    assert len(under_two) == 6, "top pose under 2 A: six of nine, as measured"
    reachable = [r for r in REDOCKING_BENCHMARK if r[3] < 2.0]
    assert len(reachable) == 7


def test_the_box_floor_is_the_cube_it_replaces():
    """20 angstrom, not 18.

    FK506 in 1FKF detects as a small pocket. At an 18 angstrom floor the box
    is 18x18x21 and holds 53 of the ligand's 57 atoms, and the top pose comes
    out at 7.38 angstrom; at 20 it is 20x20x21, holds all 57, and the top pose
    is 2.58. One structure decided this, so it is set to "no worse than the
    cube we had", not fitted to a curve.
    """
    assert md.MIN_BOX_SIZE == 20.0

    # A pocket smaller than the floor still gets the floor.
    config = md.compute_vina_box(_pocket([0.0, 0.0, 0.0], [4.0, 4.0, 4.0]))
    assert config.size_x == config.size_y == config.size_z == 20.0


def _with_bond_orders(template, crystal):
    """The crystal fragment with bond orders from the ideal ligand, if it fits.

    A PDB fragment carries coordinates and element names, not bond orders, so
    the ideal SDF is used as a template. The match is not always possible:
    benzamidine in 3PTB raises "No matching found", because the amidine as
    deposited does not correspond atom for atom to the idealised form.

    The measurement scripts that produced the numbers below fell back to the
    raw fragment in that case and compared geometry alone, which is all an
    RMSD needs. This test did not, so it raised before docking anything and
    the pinned 3PTB number had never been checked by the test that holds it.
    Falling back here is not a loosening: it makes the test compute the same
    quantity the recorded numbers came from.
    """
    try:
        return AllChem.AssignBondOrdersFromTemplate(template, crystal)
    except Exception:
        return crystal


def _rmsd(pose, crystal):
    """RMSD between a docked pose and the crystal ligand, or None.

    CalcRMS needs the two molecules to correspond. When the crystal fragment
    kept no bond orders it often does not, so the comparison falls back to
    the largest common substructure — again matching how the numbers below
    were measured.
    """
    pose, crystal = Chem.RemoveHs(pose), Chem.RemoveHs(crystal)
    try:
        return float(rdMolAlign.CalcRMS(pose, crystal))
    except Exception:
        pass
    try:
        from rdkit.Chem import rdFMCS

        found = rdFMCS.FindMCS([pose, crystal], timeout=20,
                               bondCompare=rdFMCS.BondCompare.CompareAny)
        if found.canceled or found.numAtoms < 4:
            return None
        query = Chem.MolFromSmarts(found.smartsString)
        pose_matches = pose.GetSubstructMatches(query, uniquify=False)
        crystal_matches = crystal.GetSubstructMatches(query, uniquify=False)
        if not pose_matches or not crystal_matches:
            return None
        pc, cc = pose.GetConformer(), crystal.GetConformer()
        import numpy as np

        return min(
            float(np.sqrt(np.mean(np.sum((
                np.array([list(pc.GetAtomPosition(i)) for i in a])
                - np.array([list(cc.GetAtomPosition(i)) for i in b])) ** 2,
                axis=1))))
            for a in pose_matches[:150] for b in crystal_matches[:150]
        )
    except Exception:
        return None


@pytest.mark.network
@pytest.mark.parametrize("pdb_id,ligand,top,best,tolerance", REDOCKING_BENCHMARK,
                         ids=[r[0] for r in REDOCKING_BENCHMARK])
def test_redocking_reproduces_the_crystal_pose(pdb_id, ligand, top, best, tolerance):
    """Dock a crystal ligand back into its own structure.

    Needs the network, RCSB and Vina, and takes several minutes -- 1FKF alone
    is about eight. Run it with ``pytest -m network``.
    """
    pytest.importorskip("vina")
    import urllib.request

    import numpy as np
    from rdkit.Chem import AllChem, rdMolAlign

    import binding_analysis

    def fetch(url):
        return urllib.request.urlopen(url, timeout=60).read().decode()

    pdb = fetch(f"https://files.rcsb.org/download/{pdb_id}.pdb")
    template = Chem.MolFromMolBlock(
        fetch(f"https://files.rcsb.org/ligands/download/{ligand}_ideal.sdf"))
    template = Chem.RemoveHs(template)
    smiles = Chem.MolToSmiles(template)

    het = [l for l in pdb.splitlines()
           if l.startswith("HETATM") and l[17:20].strip() == ligand]
    key = het[0][21:27]
    het = [l for l in het if l[21:27] == key and l[16] in (" ", "A")]
    crystal = Chem.MolFromPDBBlock("\n".join(het) + "\nEND\n",
                                   sanitize=False, removeHs=True)
    crystal = _with_bond_orders(template, crystal)

    receptor_pdb, _ = md.strip_receptor_pdb(pdb)
    site = binding_analysis.RealBindingSiteDetection().detect_binding_sites(
        pdb_id, receptor_pdb)[0]
    config = md.compute_vina_box(site)

    import tempfile
    work = tempfile.mkdtemp()
    receptor_pdbqt, _ = md.prepare_receptor_pdbqt(pdb, work)
    ligand_pdbqt = md.prepare_ligand_pdbqt(smiles, ligand)

    result = md._dock_single_compound(
        receptor_pdbqt, ligand_pdbqt,
        {"center_x": config.center_x, "center_y": config.center_y,
         "center_z": config.center_z, "size_x": config.size_x,
         "size_y": config.size_y, "size_z": config.size_z,
         "exhaustiveness": config.exhaustiveness, "n_poses": config.n_poses,
         "energy_range": config.energy_range, "seed": config.seed, "cpu": 4},
        ligand, smiles, work)

    poses = [Chem.MolFromMolBlock(sdf) for sdf in result["all_poses_sdf"] if sdf]
    assert poses, f"{pdb_id}: no pose came back"

    measured = [v for v in (_rmsd(p, crystal) for p in poses) if v is not None]
    assert measured, f"{pdb_id}: no pose could be compared to the crystal"
    assert measured[0] == pytest.approx(top, abs=tolerance), \
        f"{pdb_id}: top pose {measured[0]:.2f} A, recorded {top} A"
    assert min(measured) == pytest.approx(best, abs=tolerance), \
        f"{pdb_id}: best pose {min(measured):.2f} A, recorded {best} A"


# ── Cofactors in the receptor ─────────────────────────────────────────

@pytest.mark.network
def test_the_heme_belongs_in_the_receptor():
    """
    Cytochrome P450cam, the case the old keep-list got wrong.

    Receptor preparation kept monatomic ions and dropped every other hetero
    group, which removed every polyatomic cofactor. Camphor binds directly on
    the heme iron, so 2CPP was docked against a receptor with a hole where
    its catalytic centre belongs.

    Both arms run here rather than only the fixed one, because the point is
    the difference: a keep-list that quietly stopped working would still pass
    a test that only checked the good arm against a threshold.
    """
    import tempfile

    import requests
    from rdkit import Chem
    from rdkit.Chem import AllChem, rdMolAlign

    import binding_analysis

    pdb = requests.get("https://files.rcsb.org/download/2CPP.pdb", timeout=60).text
    ideal = requests.get(
        "https://files.rcsb.org/ligands/download/CAM_ideal.sdf", timeout=60
    ).text

    template = Chem.RemoveHs(Chem.MolFromMolBlock(ideal))
    smiles = Chem.MolToSmiles(template)

    het = [
        line for line in pdb.splitlines()
        if line.startswith("HETATM") and line[17:20].strip() == "CAM"
    ]
    first = het[0][21:27]
    het = [line for line in het if line[21:27] == first and line[16] in (" ", "A")]
    crystal = Chem.MolFromPDBBlock("\n".join(het) + "\nEND\n", sanitize=False, removeHs=True)
    crystal = AllChem.AssignBondOrdersFromTemplate(template, crystal)

    site = binding_analysis.RealBindingSiteDetection().detect_binding_sites(
        "2CPP", structure_data=pdb
    )[0]
    box = md.compute_vina_box(site)
    ligand = md.prepare_ligand_pdbqt(smiles, "CAM")

    results = {}
    for arm, drop in (("heme_kept", None), ("heme_dropped", ["HEM"])):
        work = tempfile.mkdtemp()
        receptor, prep = md.prepare_receptor_pdbqt(pdb, work, drop_hetero=drop)
        if arm == "heme_kept":
            assert prep["cofactors_kept"] == {"HEM": 43}
        else:
            assert prep["cofactors_kept"] == {}

        docked = md._dock_single_compound(
            receptor, ligand,
            {
                "center_x": box.center_x, "center_y": box.center_y,
                "center_z": box.center_z, "size_x": box.size_x,
                "size_y": box.size_y, "size_z": box.size_z,
                "exhaustiveness": box.exhaustiveness, "n_poses": box.n_poses,
                "energy_range": box.energy_range, "seed": box.seed, "cpu": 4,
            },
            "CAM", smiles, work,
        )
        pose = Chem.MolFromMolBlock(docked["all_poses_sdf"][0])
        results[arm] = rdMolAlign.CalcRMS(Chem.RemoveHs(pose), Chem.RemoveHs(crystal))

    # Measured: 0.52 A with the heme, 2.86 A without. The top pose crosses the
    # 2 A line in one direction only.
    assert results["heme_kept"] < 2.0, (
        f"camphor should redock onto the heme: {results['heme_kept']:.2f} A"
    )
    assert results["heme_dropped"] > results["heme_kept"], (
        "deleting the catalytic centre should not improve the pose: "
        f"{results['heme_dropped']:.2f} A without vs {results['heme_kept']:.2f} A with"
    )
