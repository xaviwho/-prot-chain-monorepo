"""Ligand preparation: what the molecule looks like by the time Vina sees it.

The molecule in the box has to be the molecule the report names. These tests
exist because it was not.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import molecular_docking as md  # noqa: E402
from rdkit import Chem, RDLogger  # noqa: E402

RDLogger.DisableLog("rdApp.*")

STEREO_CASES = [
    # 4-hydroxytamoxifen: the double bond geometry is the difference between
    # the drug and an inactive isomer.
    ("4-hydroxytamoxifen",
     r"CC/C(=C(\c1ccc(O)cc1)c1ccc(OCCN(C)C)cc1)c1ccccc1"),
    # Indinavir: five stereocentres, two of which the canonicaliser used to
    # discard.
    ("indinavir",
     "CC(C)(C)NC(=O)[C@@H]1CN(Cc2cccnc2)CCN1C[C@@H](O)C[C@@H](Cc1ccccc1)"
     "C(=O)N[C@H]1c2ccccc2C[C@H]1O"),
    ("benzamidine", r"[H]/N=C(/N)c1ccccc1"),
    ("staurosporine",
     "CN[C@@H]1C[C@H]2O[C@@](C)([C@@H]1OC)n1c3ccccc3c3c4c(c5c6ccccc6n2c5c31)"
     "C(=O)NC4"),
    ("biotin", "O=C(O)CCCC[C@@H]1SC[C@@H]2NC(=O)N[C@@H]21"),
]


@pytest.mark.parametrize("name,smiles", STEREO_CASES, ids=[c[0] for c in STEREO_CASES])
def test_preparation_does_not_discard_stereochemistry(name, smiles):
    """What goes into the box has to be the molecule the report names.

    RDKit's tautomer canonicaliser erases stereochemistry by default at any
    centre it thinks a tautomeric system touches, and it is generous about
    what counts: it took the double bond geometry off 4-hydroxytamoxifen and
    two of indinavir's five stereocentres. Every ligand this pipeline docked
    before this test existed went in partly unspecified.
    """
    source = Chem.MolFromSmiles(smiles)
    prepared = md._canonical_tautomer(md._standardize_mol(source))

    assert Chem.MolToSmiles(prepared) == Chem.MolToSmiles(source), name

    Chem.AssignStereochemistry(prepared, cleanIt=True, force=True)
    centres = Chem.FindMolChiralCenters(prepared, includeUnassigned=True,
                                        useLegacyImplementation=False)
    assert not [i for i, tag in centres if tag == "?"], \
        f"{name}: stereocentre(s) left unassigned"
    assert not [b for b in prepared.GetBonds()
                if b.GetStereo() == Chem.BondStereo.STEREOANY], \
        f"{name}: double bond geometry left undefined"


def test_both_stereo_flags_are_needed():
    """One flag covers sp3 centres and the other double bonds; dropping either
    loses one of the two cases above."""
    from rdkit.Chem.MolStandardize import rdMolStandardize

    for sp3, bond, loser in ((True, False, "indinavir"), (False, True, "tamoxifen")):
        params = rdMolStandardize.CleanupParameters()
        params.tautomerRemoveSp3Stereo = sp3
        params.tautomerRemoveBondStereo = bond
        enumerator = rdMolStandardize.TautomerEnumerator(params)
        source = Chem.MolFromSmiles(
            STEREO_CASES[1][1] if loser == "indinavir" else STEREO_CASES[0][1])
        assert Chem.MolToSmiles(enumerator.Canonicalize(source)) \
            != Chem.MolToSmiles(source), f"{loser} survived with {sp3=} {bond=}"
