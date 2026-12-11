"""
Tests for the screening stage: the compound library, the descriptors computed
from it, the charge each structure carries at pH 7.4, and the terms the
prefilter scores a compound against a pocket with.

The library tests are the important ones. Nineteen of the fifty-six entries
used to carry a SMILES that was not the molecule the entry was named after —
dasatinib's string had neither the chlorine nor the sulfur dasatinib has, and
nirmatrelvir's was 178 Da lighter than nirmatrelvir. Vina docks the SMILES and
the report prints the name, so those runs scored one molecule and reported
another, and nothing in the code could notice. Every entry now carries the
PubChem CID it came from, its InChIKey and its formula, and the first test
below recomputes all three from the structure.

The box and everything downstream of it live in test_docking_setup.
"""

import math
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import virtual_screening as vs  # noqa: E402
from compound_parser import (  # noqa: E402
    compute_descriptors,
    net_charge_at_ph,
    protonate_at_ph,
)

rdkit = pytest.importorskip("rdkit")
from rdkit import Chem, RDLogger  # noqa: E402
from rdkit.Chem import Descriptors, rdMolDescriptors, inchi  # noqa: E402

RDLogger.DisableLog("rdApp.*")

ALL_ENTRIES = vs.FDA_APPROVED_ENTRIES + vs.FRAGMENT_ENTRIES


# ---------------------------------------------------------------------------
# The library is what it says it is
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("entry", ALL_ENTRIES, ids=lambda e: e.name)
def test_structure_matches_its_pinned_identity(entry):
    """The SMILES must reproduce the formula, weight and InChIKey recorded
    beside it. Those three came from PubChem for the named compound, so if
    somebody edits a SMILES to a different molecule this fails, which is
    exactly what did not happen for nineteen entries before."""
    mol = Chem.MolFromSmiles(entry.smiles)
    assert mol is not None, f"{entry.name}: SMILES does not parse"

    assert rdMolDescriptors.CalcMolFormula(mol) == entry.formula
    assert Descriptors.MolWt(mol) == pytest.approx(entry.reference_mw, abs=0.5)
    assert inchi.MolToInchiKey(mol) == entry.inchikey

def test_library_entries_are_unique():
    """Two entries with the same structure would be docked twice and then
    collapsed by the deduplication step, quietly shortening the library."""
    keys = [e.inchikey for e in ALL_ENTRIES]
    assert len(set(keys)) == len(keys)

    names = [e.name for e in ALL_ENTRIES]
    assert len(set(names)) == len(names)

def test_every_descriptor_comes_from_the_structure():
    """No hand-typed numbers. Building a compound twice, once through the
    library and once by computing from its SMILES, must give the same thing."""
    for entry in ALL_ENTRIES:
        built = vs._compound_from_entry(entry)
        computed = compute_descriptors(entry.smiles)
        assert built.molecular_weight == computed["molecular_weight"]
        assert built.logp == computed["logp"]
        assert built.hbd == computed["hbd"]
        assert built.hba == computed["hba"]
        assert built.tpsa == computed["tpsa"]
        assert built.charge == computed["charge"]
        assert built.hydrophobic_fraction == computed["hydrophobic_fraction"]
        assert built.aromatic_rings == computed["aromatic_rings"]
        assert built.heavy_atoms == computed["heavy_atoms"]

def test_a_molecule_ranks_the_same_whether_it_is_built_in_or_uploaded():
    """The library's descriptors and an upload's descriptors used to be
    different quantities — the built-in hydrophobic fractions disagreed with
    the computed ones for all 56 entries, and charge was 'at pH 7' in one
    place and the formal charge of the neutral structure in the other. The
    same 41 molecules then shared only 4 of their top 10."""
    pocket = {
        "center": {"x": 0.0, "y": 0.0, "z": 0.0},
        "volume": 750.0,
        "enclosure_score": 0.89,
        "nearby_residues": [
            {"residue_name": name}
            for name in ["ASP", "ILE", "GLY", "ARG", "LEU", "VAL", "PHE", "THR"] * 8
        ],
    }
    screener = vs.get_screener()

    built_in = screener.screen(binding_site=pocket, pdb_content=None, max_compounds=100)

    uploaded_dicts = []
    for compound in vs.fda_approved_library():
        d = compute_descriptors(compound.smiles)
        d.update(name=compound.name, smiles=compound.smiles, category=compound.category)
        uploaded_dicts.append(d)
    uploaded = screener.screen(
        binding_site=pocket, pdb_content=None, max_compounds=100,
        custom_compounds=uploaded_dicts,
    )

    assert [c["name"] for c in built_in["top_compounds"]] == \
           [c["name"] for c in uploaded["top_compounds"]]

# ---------------------------------------------------------------------------
# Charge at pH 7.4
# ---------------------------------------------------------------------------

# Molecules whose ionisation at pH 7.4 is not in dispute. The rules in
# compound_parser are not a pKa predictor; this table is the whole of what
# they are claimed to get right.
CHARGE_CASES = [
    ("aspirin", "CC(=O)OC1=CC=CC=C1C(=O)O", -1),
    ("benzoic acid", "OC(=O)C1=CC=CC=C1", -1),
    ("phenol", "OC1=CC=CC=C1", 0),
    ("imidazole", "C1=CN=CN1", 0),
    ("metformin", "CN(C)C(=N)NC(=N)N", 1),
    ("methotrexate",
     "CN(CC1=CN=C2N=C(N=C(N)C2=N1)N)C3=CC=C(C(=O)NC(CCC(=O)O)C(=O)O)C=C3", -2),
    ("piperazine", "C1CNCCN1", 1),
    ("morpholine", "C1COCCN1", 1),
    ("imatinib",
     "CC1=C(C=C(C=C1)NC(=O)C2=CC=C(C=C2)CN3CCN(CC3)C)NC4=NC=CC(=N4)C5=CN=CC=C5", 1),
    ("tamoxifen",
     "CC/C(=C(\\C1=CC=CC=C1)/C2=CC=C(C=C2)OCCN(C)C)/C3=CC=CC=C3", 1),
    ("lisinopril",
     "NCCC[C@H](N[C@@H](CCC1=CC=CC=C1)C(=O)O)C(=O)N2CCC[C@H]2C(=O)O", -1),
    ("atorvastatin",
     "CC(C)C1=C(C(=C(N1CC[C@H](C[C@H](CC(=O)O)O)O)C2=CC=C(C=C2)F)C3=CC=CC=C3)"
     "C(=O)NC4=CC=CC=C4", -1),
    ("warfarin", "CC(=O)CC(C1=CC=CC=C1)C2=C(C3=CC=CC=C3OC2=O)O", 0),
    ("ciprofloxacin (zwitterion, net zero)",
     "C1CC1N2C=C(C(=O)C3=CC(=C(C=C32)N4CCNCC4)F)C(=O)O", 0),
    ("amlodipine", "CCOC(=O)C1=C(NC(=C(C1C2=CC=CC=C2Cl)C(=O)OC)C)COCCN", 1),
    ("sildenafil",
     "CCCC1=NN(C2=C1N=C(NC2=O)C3=C(C=CC(=C3)S(=O)(=O)N4CCN(CC4)C)OCC)C", 1),
    ("celecoxib (sulfonamide stays neutral)",
     "CC1=CC=C(C=C1)C2=CC(=NN2C3=CC=C(C=C3)S(=O)(=O)N)C(F)(F)F", 0),
    ("levetiracetam (amide, not an amine)", "CCC(C(=O)N)N1CCCC1=O", 0),
    ("quinoline (aromatic N is not basic enough)", "C1=CC=C2N=CC=CC2=C1", 0),
]

@pytest.mark.parametrize("name,smiles,expected", CHARGE_CASES,
                         ids=[c[0] for c in CHARGE_CASES])
def test_charge_at_physiological_ph(name, smiles, expected):
    mol = Chem.MolFromSmiles(smiles)
    charge, _groups = net_charge_at_ph(mol)
    assert charge == expected

def test_only_one_basic_centre_is_protonated():
    """Piperazine's second pKa is 5.6, so at 7.4 it carries one proton, not
    two. The cap that produces this is the rule most likely to be wrong for a
    molecule this library does not contain, so it is tested explicitly."""
    mol = Chem.MolFromSmiles("C1CNCCN1")
    charge, groups = net_charge_at_ph(mol)
    assert groups["aliphatic_amine"] == 2   # both nitrogens are seen
    assert charge == 1                      # one is protonated

def test_a_structure_drawn_as_an_ion_keeps_its_charge():
    mol = Chem.MolFromSmiles("CC(=O)[O-]")
    charge, _ = net_charge_at_ph(mol)
    assert charge == -1

@pytest.mark.parametrize("neutral,ionised", [
    ("CC(=O)O", "CC(=O)[O-]"),
    ("CCN", "CC[NH3+]"),
    ("c1nnn[nH]1", "c1nnn[n-]1"),
])
def test_the_same_molecule_drawn_either_way_gives_the_same_answer(neutral, ionised):
    """A CSV may hold either form. If the rules took the charge off a group
    that had already lost its proton, the two would differ by one."""
    a = net_charge_at_ph(Chem.MolFromSmiles(neutral))[0]
    b = net_charge_at_ph(Chem.MolFromSmiles(ionised))[0]
    assert a == b
    assert Chem.MolToSmiles(protonate_at_ph(Chem.MolFromSmiles(neutral))) == \
           Chem.MolToSmiles(protonate_at_ph(Chem.MolFromSmiles(ionised)))

# ---------------------------------------------------------------------------
# The molecule that actually gets docked
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("entry", ALL_ENTRIES, ids=lambda e: e.name)
def test_the_charge_rules_can_be_realised_on_the_structure(entry):
    """Counting charges on matched groups only means something if the count
    can be put on atoms. For every library compound, applying the rules to the
    structure gives the formal charge that counting them gave."""
    mol = Chem.MolFromSmiles(entry.smiles)
    expected, _ = net_charge_at_ph(mol)
    assert Chem.GetFormalCharge(protonate_at_ph(mol)) == expected

def test_an_acid_is_deprotonated_and_an_amine_is_protonated():
    acid = protonate_at_ph(Chem.MolFromSmiles("CC(=O)O"))
    assert Chem.MolToSmiles(acid) == Chem.MolToSmiles(Chem.MolFromSmiles("CC(=O)[O-]"))

    amine = protonate_at_ph(Chem.MolFromSmiles("CCN"))
    assert Chem.GetFormalCharge(amine) == 1

def test_a_zwitterion_comes_out_as_a_zwitterion():
    """Lisinopril carries two carboxylates and a protonated primary amine; its
    net charge is -1 and both facts have to survive."""
    mol = protonate_at_ph(Chem.MolFromSmiles(
        "NCCC[C@H](N[C@@H](CCC1=CC=CC=C1)C(=O)O)C(=O)N2CCC[C@H]2C(=O)O"))
    assert Chem.GetFormalCharge(mol) == -1
    charges = sorted(a.GetFormalCharge() for a in mol.GetAtoms()
                     if a.GetFormalCharge() != 0)
    assert charges == [-1, -1, 1]

def test_the_prefilter_does_not_claim_to_find_hits():
    """A fixed cut-off on a relative score counts the pocket, not the
    compounds: at 0.50 it called 0 of 41 compounds hits in a small hydrophobic
    pocket and 39 of 41 in a polar one, from the same library."""
    pocket = {
        "center": {"x": 0.0, "y": 0.0, "z": 0.0},
        "volume": 400.0,
        "nearby_residues": [{"residue_name": "LEU"}] * 20,
    }
    result = vs.get_screener().screen(binding_site=pocket, pdb_content=None)
    assert result["hits_found"] is None
    assert result["hits_definition"]
    assert result["computes_binding_affinity"] is False

def test_the_prefilter_responds_to_the_pocket():
    """It is a prefilter for a target, not a sort of the library: two pockets
    with opposite chemistry must not give the same ranking."""
    def pocket(volume, residues):
        return {"center": {"x": 0.0, "y": 0.0, "z": 0.0}, "volume": volume,
                "nearby_residues": [{"residue_name": r} for r in residues * 8]}

    screener = vs.get_screener()
    greasy = screener.screen(
        binding_site=pocket(300.0, ["LEU", "VAL", "PHE", "ILE", "ALA"]),
        pdb_content=None, max_compounds=10)
    charged = screener.screen(
        binding_site=pocket(1500.0, ["ARG", "LYS", "ASP", "GLU", "SER"]),
        pdb_content=None, max_compounds=10)

    a = {c["name"] for c in greasy["top_compounds"]}
    b = {c["name"] for c in charged["top_compounds"]}
    assert len(a & b) <= 5

# ---------------------------------------------------------------------------
# The charge term
# ---------------------------------------------------------------------------

def _features(residue_names):
    return vs.get_screener()._extract_pocket_features(
        {"volume": 500.0,
         "nearby_residues": [{"residue_name": r} for r in residue_names]}
    )

def _ligand(charge):
    return vs.Compound(name="x", smiles="", molecular_weight=300.0, logp=1.0,
                       hbd=1, hba=2, rotatable_bonds=3, tpsa=50.0,
                       charge=charge, category="test")

def test_histidine_is_not_a_full_positive_charge():
    """Its side chain pKa is about 6.0, so roughly one histidine in ten is
    protonated at 7.4. Counting it as +1 beside arginine overstated the charge
    of every histidine-lined pocket."""
    assert _features(["HIS", "HIS", "HIS"])["net_charge"] == 0.0
    assert _features(["ARG", "LYS"])["net_charge"] == 2.0
    assert _features(["ASP", "GLU", "ARG"])["net_charge"] == -1.0

def test_an_acidic_pocket_prefers_a_cation():
    """Trypsin's S1 pocket has Asp189 at the bottom and binds benzamidine, a
    cation. The old term could not express this: its salt-bridge branch was
    unreachable unless the pocket's charge was non-zero, and measured over the
    whole library in three pockets it only ever returned 0.55 or 0.60."""
    screener = vs.get_screener()
    pocket = _features(["ASP", "GLY", "SER", "VAL", "TRP", "GLN", "TYR", "LEU"])
    assert pocket["net_charge"] == -1.0

    cation = screener._electrostatic_score(_ligand(1.0), pocket)
    anion = screener._electrostatic_score(_ligand(-1.0), pocket)
    neutral = screener._electrostatic_score(_ligand(0.0), pocket)

    assert cation > neutral > anion
    assert cation - anion > 0.3

def test_a_neutral_compound_gets_no_charge_evidence_either_way():
    screener = vs.get_screener()
    acidic = _features(["ASP", "ASP", "GLU"])
    basic = _features(["ARG", "LYS", "LYS"])
    assert screener._electrostatic_score(_ligand(0.0), acidic) \
        == screener._electrostatic_score(_ligand(0.0), basic) \
        == vs.NO_INFORMATION_SCORE

def test_a_balanced_pocket_says_nothing_about_charge():
    """Most real sites have as many acidic residues as basic ones. The term
    must return the same value for every compound there, rather than a
    confident-looking number that happens to be constant."""
    screener = vs.get_screener()
    pocket = _features(["ASP", "GLU", "ARG", "LYS"])
    assert pocket["net_charge"] == 0.0
    for charge in (-2.0, -1.0, 0.0, 1.0, 2.0):
        assert screener._electrostatic_score(_ligand(charge), pocket) \
            == vs.NO_INFORMATION_SCORE

def test_the_response_says_what_each_term_did():
    """A term with zero spread moved nothing, and its weight was spent on
    nothing. The reader should not have to infer that."""
    result = vs.get_screener().screen(
        binding_site={"center": {"x": 0.0, "y": 0.0, "z": 0.0}, "volume": 500.0,
                      "nearby_residues": [{"residue_name": "ASP"},
                                          {"residue_name": "LEU"},
                                          {"residue_name": "PHE"}]},
        pdb_content=None, max_compounds=5,
    )
    stats = result["term_statistics"]
    assert set(stats) == set(result["top_compounds"][0]["score_breakdown"])
    assert sum(result["scoring_weights"].values()) == pytest.approx(1.0)
    for term, values in stats.items():
        assert values["spread"] == pytest.approx(values["max"] - values["min"], abs=1e-4)
        assert values["weight"] is not None, f"{term} has no weight recorded"

# ---------------------------------------------------------------------------
# The shape term
# ---------------------------------------------------------------------------

# Fill fraction — ligand daltons over detected pocket volume — measured for
# nine complexes solved with their ligand bound. Every one of these is a real
# ligand in a real site, so the term must not rank any of them near zero.
MEASURED_FILL = [
    ("2CPP camphor / P450cam", 152.1, 1561.0),
    ("1M17 erlotinib / EGFR", 393.2, 1583.0),
    ("3ERT 4-hydroxytamoxifen / ER-alpha", 387.2, 1458.0),
    ("1AQ1 staurosporine / CDK2", 466.2, 1609.0),
    ("3PTB benzamidine / trypsin", 120.1, 216.0),
    ("1HPV amprenavir / HIV-1 protease", 505.2, 750.0),
    ("1HSG indinavir / HIV-1 protease", 613.4, 827.0),
    ("1STP biotin / streptavidin", 244.1, 196.0),
    ("1FKF FK506 / FKBP12", 803.5, 154.0),
]

@pytest.mark.parametrize("label,mw,pocket_volume", MEASURED_FILL,
                         ids=[c[0] for c in MEASURED_FILL])
def test_a_real_ligand_is_not_ranked_out_on_size(label, mw, pocket_volume):
    """The old bell curve, centred on a fill fraction of 0.5, scored biotin in
    streptavidin at 0.0009 and FK506 in FKBP12 at zero — on the term carrying
    the largest weight in the sum."""
    compound = vs.Compound(
        name=label, smiles="", molecular_weight=mw, logp=2.0, hbd=1, hba=2,
        rotatable_bonds=3, tpsa=50.0, charge=0.0, category="test",
    )
    pocket = {"volume": pocket_volume, "aromatic_ratio": 0.0}
    score = vs.get_screener()._shape_complementarity(compound, pocket)
    assert score >= vs.OVERSIZE_FLOOR

def test_size_is_not_rewarded_for_hitting_a_particular_fraction():
    """A pocket volume from a grid scan is an upper bound at best. Nothing
    should be scored down for being small: fragment screening is the whole
    point of the fragment library."""
    screener = vs.get_screener()
    pocket = {"volume": 1000.0, "aromatic_ratio": 0.0}

    def score(mw):
        return screener._shape_complementarity(
            vs.Compound(name="x", smiles="", molecular_weight=mw, logp=0.0,
                        hbd=0, hba=0, rotatable_bonds=0, tpsa=0.0, charge=0.0,
                        category="test"),
            pocket,
        )

    assert score(80.0) == score(500.0) == score(1000.0) == 1.0
    assert score(3000.0) < 1.0

def test_a_pocket_with_no_volume_is_not_evidence_against_a_compound():
    screener = vs.get_screener()
    compound = vs.Compound(name="x", smiles="", molecular_weight=300.0,
                           logp=0.0, hbd=0, hba=0, rotatable_bonds=0,
                           tpsa=0.0, charge=0.0, category="test")
    assert screener._shape_complementarity(compound, {"volume": 0.0, "aromatic_ratio": 0.0}) \
        == vs.NO_INFORMATION_SCORE
