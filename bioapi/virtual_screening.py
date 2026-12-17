"""
Descriptor complementarity prefilter.

What this stage does: it takes the summary descriptors of one pocket — its
volume, the composition of the residues lining it, how buried it is — and the
physicochemical descriptors of each compound in a library, and ranks the
compounds by how well the two sets of numbers suit each other.

What it does not do: it does not read the receptor's coordinates, does not
generate a pose, and does not compute a binding free energy. Its output is a
dimensionless number that orders one library against one pocket and means
nothing outside that comparison. Structure-based scoring is the Vina stage,
in molecular_docking.py.

Two things about it are worth knowing before reading a result:

  - It enriches weakly, and the figure is measured rather than asserted.
    Against 1050 ChEMBL actives and 3000 decoys over seven targets, mean ROC
    AUC is 0.711 and the top 1% is 2.4 times richer in actives than random.
    That is triage, not evidence of binding.

  - Only one of its five terms works. Measured alone, the hydrogen-bond term
    scores 0.711; shape, electrostatic, hydrophobic and Lipinski score 0.404,
    0.462, 0.516 and 0.410, where 0.5 is no information and below 0.5 is
    backwards. The weights now reflect that: hbond carries the ranking and the
    other four carry zero. They are still computed and reported, because a
    term visibly doing nothing is more useful than a term quietly doing
    nothing.

  - The weights before this were a guess, and the guess was worse than random:
    mean AUC 0.433, and an enrichment factor of 0.19 in the top 1%, meaning the
    compounds it promoted were five times poorer in actives than picking at
    random. Anything built on top of that ranking was built on noise.

  - What remains is partly confounded. The hbond term counts donors and
    acceptors, and this benchmark's actives are larger and more polyfunctional
    than its decoys, so some of the separation is size. See SCORE_WEIGHTS and
    VALIDATION.

Every compound here is pinned to a PubChem CID and an InChIKey, and every
descriptor is computed from the structure by the same function that handles
uploaded files. Neither was true before: nineteen of the fifty-six structures
were not the molecule they were named after, and the built-in descriptors were
on a different scale from the computed ones, so the same molecules ranked
differently depending on whether they arrived from this file or from a CSV.
"""

import logging
import math
import hashlib
from typing import Dict, Any, List, Optional
from dataclasses import dataclass, field

import numpy as np

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Compound library — curated FDA-approved drugs and well-known fragments
# ---------------------------------------------------------------------------

@dataclass
class Compound:
    """A library compound with every descriptor computed from its structure.

    Nothing here is typed in by hand. The previous version of this file
    carried the molecular weight, logP, donor and acceptor counts, TPSA,
    charge, hydrophobic fraction and ring count of each drug as literal
    numbers beside its SMILES, and for 19 of the 56 entries the SMILES was
    not the molecule named: dasatinib's string had no chlorine and no sulfur,
    nirmatrelvir's was 178 Da lighter than nirmatrelvir. Vina docks the
    SMILES and the report prints the name, so those runs scored one molecule
    and labelled it another.
    """

    name: str
    smiles: str
    molecular_weight: float
    logp: float
    hbd: int  # hydrogen bond donors
    hba: int  # hydrogen bond acceptors
    rotatable_bonds: int
    tpsa: float  # topological polar surface area
    charge: float  # net charge at pH 7.4, from compound_parser's group rules
    category: str
    hydrophobic_fraction: float = 0.0
    aromatic_rings: int = 0
    heavy_atoms: int = 0
    pubchem_cid: Optional[int] = None
    inchikey: Optional[str] = None


@dataclass(frozen=True)
class LibraryEntry:
    """One pinned structure.

    Each was taken from PubChem by name and is recorded with the CID it came
    from, its InChIKey, and PubChem's own formula and molecular weight. The
    formula and weight are not used in any calculation: they are there so a
    test can recompute them from the SMILES and fail if the two ever diverge
    again. The InChIKey identifies the structure independently of how the
    SMILES is written, so a reviewer can check an entry without running
    anything.
    """

    name: str
    pubchem_cid: int
    inchikey: str
    smiles: str
    formula: str
    reference_mw: float
    category: str


# Representative FDA-approved drugs spanning diverse pharmacological classes
FDA_APPROVED_ENTRIES: List[LibraryEntry] = [
    LibraryEntry("Imatinib", 5291, "KTUFNOKKBVMGRW-UHFFFAOYSA-N", "CC1=C(C=C(C=C1)NC(=O)C2=CC=C(C=C2)CN3CCN(CC3)C)NC4=NC=CC(=N4)C5=CN=CC=C5", "C29H31N7O", 493.6, "kinase_inhibitor"),
    LibraryEntry("Erlotinib", 176870, "AAKJLRGGTJKAMG-UHFFFAOYSA-N", "COCCOC1=C(C=C2C(=C1)C(=NC=N2)NC3=CC=CC(=C3)C#C)OCCOC", "C22H23N3O4", 393.4, "kinase_inhibitor"),
    LibraryEntry("Sorafenib", 216239, "MLDQJTXFUGDVEO-UHFFFAOYSA-N", "CNC(=O)C1=NC=CC(=C1)OC2=CC=C(C=C2)NC(=O)NC3=CC(=C(C=C3)Cl)C(F)(F)F", "C21H16ClF3N4O3", 464.8, "kinase_inhibitor"),
    LibraryEntry("Aspirin", 2244, "BSYNRYMUTXBXSQ-UHFFFAOYSA-N", "CC(=O)OC1=CC=CC=C1C(=O)O", "C9H8O4", 180.16, "anti_inflammatory"),
    LibraryEntry("Metformin", 4091, "XZWYZXLIPXDOLR-UHFFFAOYSA-N", "CN(C)C(=N)N=C(N)N", "C4H11N5", 129.16, "antidiabetic"),
    LibraryEntry("Atorvastatin", 60823, "XUKUURHRXDUEBC-KAYWLYCHSA-N", "CC(C)C1=C(C(=C(N1CC[C@H](C[C@H](CC(=O)O)O)O)C2=CC=C(C=C2)F)C3=CC=CC=C3)C(=O)NC4=CC=CC=C4", "C33H35FN2O5", 558.6, "statin"),
    LibraryEntry("Celecoxib", 2662, "RZEKVGVHFLEQIL-UHFFFAOYSA-N", "CC1=CC=C(C=C1)C2=CC(=NN2C3=CC=C(C=C3)S(=O)(=O)N)C(F)(F)F", "C17H14F3N3O2S", 381.4, "anti_inflammatory"),
    LibraryEntry("Omeprazole", 4594, "SUBDBMMJDZJVOS-UHFFFAOYSA-N", "CC1=CN=C(C(=C1OC)C)CS(=O)C2=NC3=C(N2)C=C(C=C3)OC", "C17H19N3O3S", 345.4, "proton_pump_inhibitor"),
    LibraryEntry("Fluconazole", 3365, "RFHAOTPXVQNOHP-UHFFFAOYSA-N", "C1=CC(=C(C=C1F)F)C(CN2C=NC=N2)(CN3C=NC=N3)O", "C13H12F2N6O", 306.27, "antifungal"),
    LibraryEntry("Ciprofloxacin", 2764, "MYSWGUAQZAJSOK-UHFFFAOYSA-N", "C1CC1N2C=C(C(=O)C3=CC(=C(C=C32)N4CCNCC4)F)C(=O)O", "C17H18FN3O3", 331.34, "antibiotic"),
    LibraryEntry("Tamoxifen", 2733526, "NKANXQFJJICGDU-QPLCGJKRSA-N", "CC/C(=C(\\C1=CC=CC=C1)/C2=CC=C(C=C2)OCCN(C)C)/C3=CC=CC=C3", "C26H29NO", 371.5, "anticancer"),
    LibraryEntry("Methotrexate", 126941, "FBOZXECLQNJBKD-ZDUSSCGKSA-N", "CN(CC1=CN=C2C(=N1)C(=NC(=N2)N)N)C3=CC=C(C=C3)C(=O)N[C@@H](CCC(=O)O)C(=O)O", "C20H22N8O5", 454.4, "anticancer"),
    LibraryEntry("Losartan", 3961, "PSIFNNKUMBGKDQ-UHFFFAOYSA-N", "CCCCC1=NC(=C(N1CC2=CC=C(C=C2)C3=CC=CC=C3C4=NNN=N4)CO)Cl", "C22H23ClN6O", 422.9, "antihypertensive"),
    LibraryEntry("Amlodipine", 2162, "HTIQEAQVCYTUBX-UHFFFAOYSA-N", "CCOC(=O)C1=C(NC(=C(C1C2=CC=CC=C2Cl)C(=O)OC)C)COCCN", "C20H25ClN2O5", 408.9, "antihypertensive"),
    LibraryEntry("Sildenafil", 135398744, "BNRNXUUZRGQAQC-UHFFFAOYSA-N", "CCCC1=NN(C2=C1N=C(NC2=O)C3=C(C=CC(=C3)S(=O)(=O)N4CCN(CC4)C)OCC)C", "C22H30N6O4S", 474.6, "pde5_inhibitor"),
    LibraryEntry("Ritonavir", 392622, "NCDNCNXCDXHOMX-XGKFQTDJSA-N", "CC(C)C1=NC(=CS1)CN(C)C(=O)N[C@@H](C(C)C)C(=O)N[C@@H](CC2=CC=CC=C2)C[C@@H]([C@H](CC3=CC=CC=C3)NC(=O)OCC4=CN=CS4)O", "C37H48N6O5S2", 720.9, "antiviral"),
    LibraryEntry("Oseltamivir", 65028, "VSZGPKBBMSAYNT-RRFJBIMHSA-N", "CCC(CC)O[C@@H]1C=C(C[C@@H]([C@H]1NC(=O)C)N)C(=O)OCC", "C16H28N2O4", 312.4, "antiviral"),
    LibraryEntry("Dexamethasone", 5743, "UREBDLICKHMUKA-CXSFZGCWSA-N", "C[C@@H]1C[C@H]2[C@@H]3CCC4=CC(=O)C=C[C@@]4([C@]3([C@H](C[C@@]2([C@]1(C(=O)CO)O)C)O)F)C", "C22H29FO5", 392.5, "corticosteroid"),
    LibraryEntry("Warfarin", 54678486, "PJVWKTKQMONHTI-UHFFFAOYSA-N", "CC(=O)CC(C1=CC=CC=C1)C2=C(C3=CC=CC=C3OC2=O)O", "C19H16O4", 308.3, "anticoagulant"),
    LibraryEntry("Clopidogrel", 60606, "GKTWGGQPFAXNFI-HNNXBMFYSA-N", "COC(=O)[C@H](C1=CC=CC=C1Cl)N2CCC3=C(C2)C=CS3", "C16H16ClNO2S", 321.8, "antiplatelet"),
    LibraryEntry("Lisinopril", 5362119, "RLAWWYSOJDYHDC-BZSNNMDCSA-N", "C1C[C@H](N(C1)C(=O)[C@H](CCCCN)N[C@@H](CCC2=CC=CC=C2)C(=O)O)C(=O)O", "C21H31N3O5", 405.5, "ace_inhibitor"),
    LibraryEntry("Simvastatin", 54454, "RYMZZMVNJRMUDD-HGQWONQESA-N", "CCC(C)(C)C(=O)O[C@H]1C[C@H](C=C2[C@H]1[C@H]([C@H](C=C2)C)CC[C@@H]3C[C@H](CC(=O)O3)O)C", "C25H38O5", 418.6, "statin"),
    LibraryEntry("Donepezil", 3152, "ADEBPBSSDYVVLD-UHFFFAOYSA-N", "COC1=C(C=C2C(=C1)CC(C2=O)CC3CCN(CC3)CC4=CC=CC=C4)OC", "C24H29NO3", 379.5, "acetylcholinesterase_inhibitor"),
    LibraryEntry("Levetiracetam", 5284583, "HPHUVLMMVZITSG-LURJTMIESA-N", "CC[C@@H](C(=O)N)N1CCCC1=O", "C8H14N2O2", 170.21, "antiepileptic"),
    LibraryEntry("Ondansetron", 4595, "FELGMEQIXOGIFQ-UHFFFAOYSA-N", "CC1=NC=CN1CC2CCC3=C(C2=O)C4=CC=CC=C4N3C", "C18H19N3O", 293.4, "antiemetic"),
    LibraryEntry("Dasatinib", 3062316, "ZBNZXTGUTAYRHI-UHFFFAOYSA-N", "CC1=C(C(=CC=C1)Cl)NC(=O)C2=CN=C(S2)NC3=CC(=NC(=N3)C)N4CCN(CC4)CCO", "C22H26ClN7O2S", 488.0, "kinase_inhibitor"),
    LibraryEntry("Gefitinib", 123631, "XGALLCVXEZPNRQ-UHFFFAOYSA-N", "COC1=C(C=C2C(=C1)N=CN=C2NC3=CC(=C(C=C3)F)Cl)OCCCN4CCOCC4", "C22H24ClFN4O3", 446.9, "kinase_inhibitor"),
    LibraryEntry("Lapatinib", 208908, "BCFGMOOMADDAQU-UHFFFAOYSA-N", "CS(=O)(=O)CCNCC1=CC=C(O1)C2=CC3=C(C=C2)N=CN=C3NC4=CC(=C(C=C4)OCC5=CC(=CC=C5)F)Cl", "C29H26ClFN4O4S", 581.1, "kinase_inhibitor"),
    LibraryEntry("Sunitinib", 5329102, "WINHZLLDWRZWRT-ATVHPVEESA-N", "CCN(CC)CCNC(=O)C1=C(NC(=C1C)/C=C\\2/C3=C(C=CC(=C3)F)NC2=O)C", "C22H27FN4O2", 398.5, "kinase_inhibitor"),
    LibraryEntry("Lenalidomide", 216326, "GOTYRUGSSMKFNF-UHFFFAOYSA-N", "C1CC(=O)NC(=O)C1N2CC3=C(C2=O)C=CC=C3N", "C13H13N3O3", 259.26, "immunomodulator"),
    LibraryEntry("Ibrutinib", 24821094, "XYFPWWZEPKGCCK-GOSISDBHSA-N", "C=CC(=O)N1CCC[C@H](C1)N2C3=NC=NC(=C3C(=N2)C4=CC=C(C=C4)OC5=CC=CC=C5)N", "C25H24N6O2", 440.5, "kinase_inhibitor"),
    LibraryEntry("Venetoclax", 49846579, "LQBVNQSMGBZMKD-UHFFFAOYSA-N", "CC1(CCC(=C(C1)C2=CC=C(C=C2)Cl)CN3CCN(CC3)C4=CC(=C(C=C4)C(=O)NS(=O)(=O)C5=CC(=C(C=C5)NCC6CCOCC6)[N+](=O)[O-])OC7=CN=C8C(=C7)C=CN8)C", "C45H50ClN7O7S", 868.4, "bcl2_inhibitor"),
    LibraryEntry("Palbociclib", 5330286, "AHJRHEGDXFFMBM-UHFFFAOYSA-N", "CC1=C(C(=O)N(C2=NC(=NC=C12)NC3=NC=C(C=C3)N4CCNCC4)C5CCCC5)C(=O)C", "C24H29N7O2", 447.5, "cdk_inhibitor"),
    LibraryEntry("Olaparib", 23725625, "FDLYAMZZIXQODN-UHFFFAOYSA-N", "C1CC1C(=O)N2CCN(CC2)C(=O)C3=C(C=CC(=C3)CC4=NNC(=O)C5=CC=CC=C54)F", "C24H23FN4O3", 434.5, "parp_inhibitor"),
    LibraryEntry("Entrectinib", 25141092, "HAYYBYPASCDWEQ-UHFFFAOYSA-N", "CN1CCN(CC1)C2=CC(=C(C=C2)C(=O)NC3=NNC4=C3C=C(C=C4)CC5=CC(=CC(=C5)F)F)NC6CCOCC6", "C31H34F2N6O2", 560.6, "kinase_inhibitor"),
    LibraryEntry("Baricitinib", 44205240, "XUZMWHLSFXCVMG-UHFFFAOYSA-N", "CCS(=O)(=O)N1CC(C1)(CC#N)N2C=C(C=N2)C3=C4C=CNC4=NC=N3", "C16H17N7O2S", 371.4, "jak_inhibitor"),
    LibraryEntry("Remdesivir", 121304016, "RWWYLEGWBNMMLJ-YSOARWBDSA-N", "CCC(CC)COC(=O)[C@H](C)N[P@](=O)(OC[C@@H]1[C@H]([C@H]([C@](O1)(C#N)C2=CC=C3N2N=CN=C3N)O)O)OC4=CC=CC=C4", "C27H35N6O8P", 602.6, "antiviral"),
    LibraryEntry("Nirmatrelvir", 155903259, "LIENCHBZNNMNKG-OJFNHCPVSA-N", "CC1([C@@H]2[C@H]1[C@H](N(C2)C(=O)[C@H](C(C)(C)C)NC(=O)C(F)(F)F)C(=O)N[C@@H](C[C@@H]3CCNC3=O)C#N)C", "C23H32F3N5O4", 499.5, "protease_inhibitor"),
    LibraryEntry("Ruxolitinib", 25126798, "HFNKQEVNSGCOJV-OAHLLOKOSA-N", "C1CCC(C1)[C@@H](CC#N)N2C=C(C=N2)C3=C4C=CNC4=NC=N3", "C17H18N6", 306.4, "jak_inhibitor"),
    LibraryEntry("Tofacitinib", 9926791, "UJLAWZDWDVHWOW-YPMHNXCESA-N", "C[C@@H]1CCN(C[C@@H]1N(C)C2=NC=NC3=C2C=CN3)C(=O)CC#N", "C16H20N6O", 312.37, "jak_inhibitor"),
    LibraryEntry("Bosutinib", 5328940, "UBPYILGKFZZVDX-UHFFFAOYSA-N", "CN1CCN(CC1)CCCOC2=C(C=C3C(=C2)N=CC(=C3NC4=CC(=C(C=C4Cl)Cl)OC)C#N)OC", "C26H29Cl2N5O3", 530.4, "kinase_inhibitor"),
]

# Fragment-like compounds for fragment-based drug discovery
FRAGMENT_ENTRIES: List[LibraryEntry] = [
    LibraryEntry("Benzimidazole", 5798, "HYZJCKYKOHLVJF-UHFFFAOYSA-N", "C1=CC=C2C(=C1)NC=N2", "C7H6N2", 118.14, "fragment"),
    LibraryEntry("Indole", 798, "SIKJAQJRHWYJAI-UHFFFAOYSA-N", "C1=CC=C2C(=C1)C=CN2", "C8H7N", 117.15, "fragment"),
    LibraryEntry("Pyrimidine-2-amine", 7978, "LJXQPZWIHJMPQQ-UHFFFAOYSA-N", "C1=CN=C(N=C1)N", "C4H5N3", 95.1, "fragment"),
    LibraryEntry("4-Aminopyridine", 1727, "NUKYPUAOHBNCPY-UHFFFAOYSA-N", "C1=CN=CC=C1N", "C5H6N2", 94.11, "fragment"),
    LibraryEntry("Phenol", 996, "ISWSIDIOOBJBQZ-UHFFFAOYSA-N", "C1=CC=C(C=C1)O", "C6H6O", 94.11, "fragment"),
    LibraryEntry("Benzoic acid", 243, "WPYMKLBDIGXBTP-UHFFFAOYSA-N", "C1=CC=C(C=C1)C(=O)O", "C7H6O2", 122.12, "fragment"),
    LibraryEntry("Nicotinamide", 936, "DFPAKSUCGFBDDF-UHFFFAOYSA-N", "C1=CC(=CN=C1)C(=O)N", "C6H6N2O", 122.12, "fragment"),
    LibraryEntry("Imidazole", 795, "RAXXELZNTBOGNW-UHFFFAOYSA-N", "C1=CN=CN1", "C3H4N2", 68.08, "fragment"),
    LibraryEntry("Piperazine", 4837, "GLUUGHFHXGJENI-UHFFFAOYSA-N", "C1CNCCN1", "C4H10N2", 86.14, "fragment"),
    LibraryEntry("Morpholine", 8083, "YNAVUWVOSKDBBP-UHFFFAOYSA-N", "C1COCCN1", "C4H9NO", 87.12, "fragment"),
    LibraryEntry("Coumarin", 323, "ZYGHJZDHTFUPRJ-UHFFFAOYSA-N", "C1=CC=C2C(=C1)C=CC(=O)O2", "C9H6O2", 146.14, "fragment"),
    LibraryEntry("Quinoline", 7047, "SMWDFEZZVXVKRB-UHFFFAOYSA-N", "C1=CC=C2C(=C1)C=CC=N2", "C9H7N", 129.16, "fragment"),
    LibraryEntry("Thiophene-2-carboxamide", 22063, "DENPQNAWGQXKCU-UHFFFAOYSA-N", "C1=CSC(=C1)C(=O)N", "C5H5NOS", 127.17, "fragment"),
    LibraryEntry("Aminothiazole", 2155, "RAIPHJJURHTUIC-UHFFFAOYSA-N", "C1=CSC(=N1)N", "C3H4N2S", 100.14, "fragment"),
    LibraryEntry("Isoquinoline", 8405, "AWJUIBRHMBBTKR-UHFFFAOYSA-N", "C1=CC=C2C=NC=CC2=C1", "C9H7N", 129.16, "fragment"),
]


def _compound_from_entry(entry: LibraryEntry) -> Compound:
    """Build a Compound by computing descriptors from the pinned structure.

    This calls the same function the upload path calls, so a molecule scores
    the same whether it comes from this file or from a user's CSV. It did
    not before: the built-in hydrophobic fractions were on a different scale
    from the computed ones for all 56 entries, and the same 41 molecules
    uploaded as a file shared only 4 of their top 10 with the built-in run.
    """
    from compound_parser import compute_descriptors

    d = compute_descriptors(entry.smiles)
    return Compound(
        name=entry.name,
        smiles=entry.smiles,
        molecular_weight=d["molecular_weight"],
        logp=d["logp"],
        hbd=d["hbd"],
        hba=d["hba"],
        rotatable_bonds=d["rotatable_bonds"],
        tpsa=d["tpsa"],
        charge=d["charge"],
        category=entry.category,
        hydrophobic_fraction=d["hydrophobic_fraction"],
        aromatic_rings=d["aromatic_rings"],
        heavy_atoms=d["heavy_atoms"],
        pubchem_cid=entry.pubchem_cid,
        inchikey=entry.inchikey,
    )


_LIBRARY_CACHE: Dict[str, List[Compound]] = {}


def _built(key: str, entries: List[LibraryEntry]) -> List[Compound]:
    if key not in _LIBRARY_CACHE:
        _LIBRARY_CACHE[key] = [_compound_from_entry(e) for e in entries]
    return _LIBRARY_CACHE[key]


def fda_approved_library() -> List[Compound]:
    return _built("fda", FDA_APPROVED_ENTRIES)


def fragment_library() -> List[Compound]:
    return _built("fragments", FRAGMENT_ENTRIES)


# Shape term constants. A dalton of organic molecule occupies roughly one
# cubic angstrom; the tolerance and floor are set from the spread of fill
# fractions measured on real complexes, documented in _shape_complementarity.
VOLUME_PER_DALTON = 1.0
OVERSIZE_TOLERANCE = 2.0
OVERSIZE_FLOOR = 0.3
# What a term returns when the pocket says nothing about it. Not zero: an
# absent measurement is not evidence against a compound.
NO_INFORMATION_SCORE = 0.5
# Elementary charges at which the charge term is most of the way to its
# extreme. One salt bridge is worth something; four are not worth four times
# as much, which is what an unbounded product would say.
CHARGE_SCALE = 2.0

# How the terms are combined. These are now set from a measurement rather than
# declared, and the measurement is in tests/test_screening_enrichment.py
# against tests/data/screening_benchmark.json.gz: 1050 actives from ChEMBL at
# pChEMBL >= 7 across seven targets, 3000 random ChEMBL decoys, and the pocket
# of each target found by this pipeline's own detector.
#
# The previous weights -- shape 0.30, electrostatic 0.20, hydrophobic 0.20,
# hbond 0.15, lipinski 0.15 -- were a guess, and the guess was worse than
# random. Mean ROC AUC over the seven targets was 0.433, and the enrichment
# factor in the top 1% was 0.19: the compounds this stage promoted were five
# times POORER in actives than picking at random. Two targets were inverted
# outright, FKBP12 at AUC 0.129 and the estrogen receptor at 0.223.
#
# What each term is worth, measured alone, averaged over the seven targets
# (0.5 means the term carries no information, below 0.5 means it is backwards):
#
#     shape           0.404     constant on 3 of the 7 pockets
#     electrostatic   0.462     constant whenever the pocket's net charge is 0
#     hydrophobic     0.516     range 0.14 to 0.74, no consistent direction
#     hbond           0.711     above 0.52 on every target
#     lipinski        0.410     potent compounds break Rule-of-5 more often
#
# shape carried the largest weight and had zero spread on three of the seven
# pockets: a compound smaller than the cavity scores 1.0, and most cavities
# are larger than most compounds, so the term returned 1.0 for everything and
# 30% of the weight was spent on a constant. Where it did vary it was
# backwards, because a grid-scanned cavity does not bound the size of the
# ligand that binds it.
#
# Fitting all five weights by leave-one-target-out logistic regression, with
# the weights constrained to be non-negative, puts 0.988 on hbond and
# essentially zero on everything else, and scores no better than hbond alone.
# So the honest combination is hbond alone. The other four terms are still
# computed and still reported in term_statistics, because seeing that a term
# did nothing is worth more than not computing it.
SCORE_WEIGHTS = {
    "shape": 0.0,
    "electrostatic": 0.0,
    "hydrophobic": 0.0,
    "hbond": 1.0,
    "lipinski": 0.0,
}

#: What the weights above were measured to be worth. Reported with every
#: result, so a reader can see how much to trust the ranking without having to
#: find this file. Held-out means the target was not used to choose the
#: weights.
VALIDATION = {
    "benchmark": "ChEMBL actives (pChEMBL >= 7) vs random ChEMBL decoys",
    "targets": 7,
    "actives": 1050,
    "decoys": 3000,
    "mean_roc_auc": 0.711,
    "mean_enrichment_factor_1pct": 2.39,
    "previous_weights_mean_roc_auc": 0.433,
    "previous_weights_enrichment_factor_1pct": 0.19,
    "caveat": (
        "Modest and partly confounded. The one informative term counts "
        "hydrogen-bond donors and acceptors, and the actives in this "
        "benchmark are larger and more polyfunctional than the decoys "
        "(8.0-11.6 donors+acceptors against 5.3-8.0), so some of the "
        "separation is molecular size rather than complementarity to this "
        "pocket. Treat the ranking as weak triage, not as evidence of "
        "binding, and dock before believing anything."
    ),
}

_BREAKDOWN_TO_TERM = {
    "shape_complementarity": "shape",
    "electrostatic": "electrostatic",
    "hydrophobic_match": "hydrophobic",
    "hbond_potential": "hbond",
    "lipinski_compliance": "lipinski",
}


def _get_library(name: str) -> List[Compound]:
    """Get compound library by name."""
    name = (name or "fda_approved").lower().strip()
    if name in ("fda_approved", "fda", "approved"):
        return fda_approved_library()
    elif name in ("fragments", "fragment", "fragment_library"):
        return fragment_library()
    elif name in ("combined", "all"):
        return fda_approved_library() + fragment_library()
    return fda_approved_library()


# ---------------------------------------------------------------------------
# Scoring functions
# ---------------------------------------------------------------------------

class VirtualScreener:
    """Physics-based virtual screening engine."""

    def __init__(self):
        self._rng = np.random.default_rng(seed=42)

    @staticmethod
    def _compounds_from_dicts(dicts: List[Dict[str, Any]]) -> List[Compound]:
        """Convert a list of dicts (from parsed upload) into Compound objects."""
        compounds = []
        for d in dicts:
            try:
                compounds.append(Compound(
                    name=d.get("name", "unknown"),
                    smiles=d.get("smiles", ""),
                    molecular_weight=float(d.get("molecular_weight", 0)),
                    logp=float(d.get("logp", 0)),
                    hbd=int(d.get("hbd", 0)),
                    hba=int(d.get("hba", 0)),
                    rotatable_bonds=int(d.get("rotatable_bonds", 0)),
                    tpsa=float(d.get("tpsa", 0)),
                    charge=float(d.get("charge", 0)),
                    category=d.get("category", "custom"),
                    hydrophobic_fraction=float(d.get("hydrophobic_fraction", 0)),
                    aromatic_rings=int(d.get("aromatic_rings", 0)),
                ))
            except (ValueError, TypeError) as e:
                logger.warning(f"Skipping compound {d.get('name', '?')}: {e}")
        return compounds

    def screen(
        self,
        binding_site: Dict[str, Any],
        pdb_content: Optional[str],
        compound_library: str = "fda_approved",
        max_compounds: int = 50,
        custom_compounds: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """
        Screen compounds against a binding site.

        Parameters
        ----------
        binding_site : dict
            Binding site from ProtChain binding analysis (center, volume,
            druggability_score, nearby_residues, hydrophobicity, etc.)
        pdb_content : str or None
            Accepted for API compatibility and IGNORED. This scorer works only
            from the pocket descriptors in `binding_site`; it never reads the
            receptor coordinates. Structure-based scoring lives in the Vina
            docking stage (molecular_docking.py).
        compound_library : str
            Library name: "fda_approved", "fragments", "combined", or "custom"
        max_compounds : int
            Maximum number of top hits to return
        custom_compounds : list of dicts or None
            User-uploaded compounds (each dict has Compound fields).
            When provided, these are used instead of built-in libraries.

        Returns
        -------
        dict with keys: top_compounds, compounds_screened, hits_found,
        binding_site_used, method
        """
        logger.info(f"Starting virtual screening with library={compound_library}, max={max_compounds}")

        if custom_compounds:
            library = self._compounds_from_dicts(custom_compounds)
            logger.info(f"Using {len(library)} custom compounds")
        else:
            library = _get_library(compound_library)
        pocket_features = self._extract_pocket_features(binding_site)

        # Score every compound
        scored: List[Dict[str, Any]] = []
        for compound in library:
            score_breakdown = self._score_compound(compound, pocket_features)
            total = score_breakdown["total_score"]
            scored.append({
                "name": compound.name,
                "smiles": compound.smiles,
                # The identity of the structure, carried with the result. A
                # name is not an identifier: nineteen entries in this library
                # once had a name and a structure that were different
                # molecules, and nothing downstream could have told.
                "pubchem_cid": compound.pubchem_cid,
                "inchikey": compound.inchikey,
                "heavy_atoms": compound.heavy_atoms,
                "molecular_weight": compound.molecular_weight,
                "logP": compound.logp,
                "category": compound.category,
                # NOTE: deliberately no kcal/mol here. This stage does not compute
                # a binding free energy — it ranks ligands by complementarity to
                # pocket descriptors. Affinity in kcal/mol comes from the Vina
                # docking stage as `vina_score_kcal`.
                "score": round(total, 4),
                "score_units": "dimensionless (0-1, higher is better)",
                "score_breakdown": {
                    "shape_complementarity": round(score_breakdown["shape"], 4),
                    "electrostatic": round(score_breakdown["electrostatic"], 4),
                    "hydrophobic_match": round(score_breakdown["hydrophobic"], 4),
                    "hbond_potential": round(score_breakdown["hbond"], 4),
                    "lipinski_compliance": round(score_breakdown["lipinski"], 4),
                },
                "lipinski_violations": self._lipinski_violations(compound),
                "hbd": compound.hbd,
                "hba": compound.hba,
                "rotatable_bonds": compound.rotatable_bonds,
                "tpsa": compound.tpsa,
                "charge": compound.charge,
            })

        term_statistics = self._term_statistics(scored)

        # Sort by score descending
        scored.sort(key=lambda x: x["score"], reverse=True)

        top = scored[:max_compounds]

        binding_site_summary = {
            "center": binding_site.get("center"),
            "volume": binding_site.get("volume"),
            "druggability_score": binding_site.get("druggability_score"),
            "hydrophobicity": binding_site.get("hydrophobicity"),
            "nearby_residue_count": len(binding_site.get("nearby_residues", [])),
        }

        return {
            "status": "success",
            "method": "descriptor_complementarity_prefilter",
            "method_description": (
                "Heuristic pre-filter. Ranks ligands by the complementarity of their "
                "physicochemical descriptors (MW, logP, HBD/HBA, charge at pH 7.4, "
                "TPSA) to summary descriptors of the pocket (volume, residue "
                "composition, hydrophobicity). It does NOT use the 3D receptor "
                "structure, does not generate poses, and does not estimate binding "
                "free energy. Its weights are set from a measurement on 1050 ChEMBL "
                "actives and 3000 decoys over seven targets, reported in `validation` "
                "with every result: mean ROC AUC 0.711, enrichment factor 2.4 in the "
                "top 1%. Four of its five terms measured at or below chance and now "
                "carry zero weight; they are still computed and reported. Use it to "
                "narrow a library before docking; use the Vina docking stage for "
                "structure-based scoring."
            ),
            "computes_binding_affinity": False,
            "top_compounds": top,
            "compounds_screened": len(library),
            # There is no count of hits here, and the absence is deliberate.
            # The score is a relative complementarity measure with no activity
            # threshold behind it, so a fixed cut-off counts the pocket rather
            # than the compounds: on a small hydrophobic pocket the old
            # score >= 0.50 rule called 0 of 41 compounds hits, and on a polar
            # one it called 39 of 41 hits, from the same library.
            "hits_found": None,
            "hits_definition": (
                "None. This stage ranks compounds against each other for one "
                "pocket; it does not classify them. A score here is only "
                "comparable with other scores from the same run."
            ),
            "binding_site_used": binding_site_summary,
            # What each term did for this pocket. A term whose spread is zero
            # moved nothing and its weight was spent on nothing: the charge
            # term does this for any pocket with as many acidic residues as
            # basic ones, which is most of them. Reported rather than left for
            # the reader to assume.
            "scoring_weights": dict(SCORE_WEIGHTS),
            # How much the ranking above is worth, measured. Carried with the
            # result so nobody has to go looking for it, and so a stored run
            # records the enrichment claimed at the time it was made.
            "validation": dict(VALIDATION),
            "term_statistics": term_statistics,
            # These are descriptor-based proxies, not physical interaction terms:
            # e.g. "shape" compares ligand MW to pocket volume, it does not
            # evaluate steric fit of a pose.
            "scoring_components": [
                "size_match (one-sided: a penalty for exceeding the pocket's "
                "volume, no reward for any particular fill)",
                "charge_match (ligand charge at pH 7.4 vs the count of basic "
                "minus acidic lining residues; histidine excluded)",
                "hydrophobicity_match (fraction of the ligand's heavy atoms "
                "that are carbon or sulfur vs fraction of lining residues that "
                "are hydrophobic — two different measurements of greasiness)",
                "hbond_capacity (ligand HBD+HBA count)",
                "lipinski_drug_likeness",
            ],
        }

    @staticmethod
    def _term_statistics(scored: List[Dict[str, Any]]) -> Dict[str, Dict[str, float]]:
        """Range and spread of every term over the compounds screened."""
        stats: Dict[str, Dict[str, float]] = {}
        if not scored:
            return stats
        for key in scored[0]["score_breakdown"]:
            values = [c["score_breakdown"][key] for c in scored]
            stats[key] = {
                "min": round(min(values), 4),
                "max": round(max(values), 4),
                "spread": round(max(values) - min(values), 4),
                "weight": SCORE_WEIGHTS.get(_BREAKDOWN_TO_TERM.get(key, key), None),
            }
        return stats

    # ------------------------------------------------------------------
    # Pocket feature extraction
    # ------------------------------------------------------------------

    def _extract_pocket_features(self, site: Dict[str, Any]) -> Dict[str, float]:
        """Derive numeric pocket descriptors from binding site data."""
        residues = site.get("nearby_residues", [])

        hydrophobic_res = {"ALA", "VAL", "LEU", "ILE", "PHE", "TRP", "MET", "PRO"}
        polar_res = {"SER", "THR", "ASN", "GLN", "TYR", "CYS"}
        # Histidine is not here. Its side chain pKa is about 6.0, so at pH 7.4
        # roughly one in ten is protonated; counting it as a full positive
        # charge alongside arginine, as this did, overstates the charge of
        # every histidine-lined pocket — which is a great many of them.
        positive_res = {"ARG", "LYS"}
        negative_res = {"ASP", "GLU"}
        aromatic_res = {"PHE", "TRP", "TYR", "HIS"}

        n = max(len(residues), 1)
        res_names = [r.get("residue_name", "") for r in residues]

        hydrophobic_ratio = sum(1 for r in res_names if r in hydrophobic_res) / n
        polar_ratio = sum(1 for r in res_names if r in polar_res) / n
        positive_count = sum(1 for r in res_names if r in positive_res)
        negative_count = sum(1 for r in res_names if r in negative_res)
        positive_ratio = positive_count / n
        negative_ratio = negative_count / n
        aromatic_ratio = sum(1 for r in res_names if r in aromatic_res) / n
        # Elementary charges, counted. The old expression was
        # (positive_ratio - negative_ratio) * n, which is the same number by a
        # longer route, but only its sign was ever read.
        net_charge = float(positive_count - negative_count)

        volume = site.get("volume", 400.0)
        druggability = site.get("druggability_score", 0.5)
        hydrophobicity_score = site.get("hydrophobicity", hydrophobic_ratio)
        enclosure = site.get("enclosure_score", 0.5)

        return {
            "volume": volume,
            "druggability": druggability,
            "hydrophobic_ratio": hydrophobic_ratio,
            "polar_ratio": polar_ratio,
            "positive_ratio": positive_ratio,
            "negative_ratio": negative_ratio,
            "aromatic_ratio": aromatic_ratio,
            "net_charge": net_charge,
            "enclosure": enclosure,
            "hydrophobicity": hydrophobicity_score,
            "n_residues": len(residues),
        }

    # ------------------------------------------------------------------
    # Compound scoring
    # ------------------------------------------------------------------

    def _score_compound(
        self, compound: Compound, pocket: Dict[str, float]
    ) -> Dict[str, float]:
        """Multi-component scoring function."""
        shape = self._shape_complementarity(compound, pocket)
        elec = self._electrostatic_score(compound, pocket)
        hydro = self._hydrophobic_score(compound, pocket)
        hbond = self._hbond_score(compound, pocket)
        lip = self._lipinski_score(compound)

        total = (
            SCORE_WEIGHTS["shape"] * shape
            + SCORE_WEIGHTS["electrostatic"] * elec
            + SCORE_WEIGHTS["hydrophobic"] * hydro
            + SCORE_WEIGHTS["hbond"] * hbond
            + SCORE_WEIGHTS["lipinski"] * lip
        )

        return {
            "total_score": total,
            "shape": shape,
            "electrostatic": elec,
            "hydrophobic": hydro,
            "hbond": hbond,
            "lipinski": lip,
        }

    def _shape_complementarity(
        self, compound: Compound, pocket: Dict[str, float]
    ) -> float:
        """
        How plausible the compound's bulk is for this pocket.

        This used to be a bell curve rewarding a fill fraction near 0.5 and
        falling away sharply on both sides. Measured on nine complexes solved
        with their ligand, the fill fraction of a real, bound ligand — its
        weight in daltons over the detected pocket volume — ranges from 0.10
        to 5.22:

            2CPP camphor / P450cam          0.10
            1M17 erlotinib / EGFR           0.25
            3PTB benzamidine / trypsin      0.56
            1HPV amprenavir / HIV protease  0.67
            1STP biotin / streptavidin      1.25
            1FKF FK506 / FKBP12             5.22

        The old curve gave biotin in streptavidin 0.0009 and FK506 in FKBP12
        effectively zero — two of the tightest protein-ligand complexes known,
        ranked last by the term carrying the largest weight. A grid-scanned
        cavity does not bound the size of the ligand that binds it: pockets
        open on binding, and the scan sees the closed form.

        So the term is one-sided now. Nothing is rewarded for filling a
        particular fraction; a compound is only marked down for being much
        larger than the cavity found, and the mark-down has a floor, because
        FK506 shows that even a fivefold overshoot can be a real ligand.
        """
        pocket_vol = pocket["volume"]
        if pocket_vol <= 0:
            # No pocket volume is no information, not evidence against.
            return NO_INFORMATION_SCORE

        compound_vol = compound.molecular_weight * VOLUME_PER_DALTON
        fill_fraction = compound_vol / pocket_vol

        if fill_fraction <= 1.0:
            score = 1.0
        else:
            score = math.exp(
                -((fill_fraction - 1.0) ** 2) / (OVERSIZE_TOLERANCE ** 2)
            )
            score = max(score, OVERSIZE_FLOOR)

        # Bonus for aromatic stacking potential in aromatic-rich pockets
        if compound.aromatic_rings >= 2 and pocket["aromatic_ratio"] >= 0.2:
            score = min(1.0, score + 0.1)

        return min(max(score, 0.0), 1.0)

    def _electrostatic_score(
        self, compound: Compound, pocket: Dict[str, float]
    ) -> float:
        """
        Charge complementarity, as a continuous function of the two charges.

        This used to be four branches, and three of them were unreachable in
        practice. The salt-bridge branch required the pocket's charge to be
        non-zero, and the pocket's charge was the count of its basic residues
        minus its acidic ones — which comes out at or near zero for most real
        sites, because sites are usually balanced. Measured over the whole
        library in three pockets, including one built entirely from arginine,
        lysine, aspartate and glutamate, this term took exactly two values,
        0.55 and 0.60, in every case. It carried a fifth of the weight of the
        sum and discriminated between nothing.

        The replacement is smooth: the product of the two charges, with the
        sign flipped so that opposite charges score above the midpoint and
        like charges below it, squashed into nought-to-one. A neutral
        compound lands on the midpoint whatever the pocket, which is the
        honest answer — no charge means no information about charge.
        """
        pocket_charge = pocket["net_charge"]
        compound_charge = compound.charge

        if compound_charge == 0 or pocket_charge == 0:
            return NO_INFORMATION_SCORE

        complementarity = -(pocket_charge * compound_charge) / CHARGE_SCALE
        return 0.5 + 0.5 * math.tanh(complementarity)

    def _hydrophobic_score(
        self, compound: Compound, pocket: Dict[str, float]
    ) -> float:
        """Match compound hydrophobicity to pocket lipophilicity.

        Be aware of what this compares. The pocket's number is the fraction of
        its lining residues whose side chain is hydrophobic. The compound's is
        the fraction of its heavy atoms that are carbon or sulfur. They are
        both greasiness on a nought-to-one scale, but they are not the same
        measurement, and their typical ranges differ: residue fractions spread
        across the whole scale, while the carbon fraction of a drug-like
        organic molecule sits between about 0.55 and 0.8.

        Measured over the library, this term's rank correlation with the final
        score is 0.83 to 0.91 depending on the pocket — it is most of the
        ranking. That is reported in term_statistics rather than left implicit,
        because it means the prefilter's ordering is largely an ordering by how
        close a compound's carbon content is to the pocket's hydrophobic
        residue count, and a reader should be able to see that and discount it.
        """
        pocket_hydro = pocket["hydrophobicity"]
        compound_hydro = compound.hydrophobic_fraction

        # Similarity score (1 − |diff|)
        diff = abs(pocket_hydro - compound_hydro)
        score = max(0, 1.0 - diff * 1.5)

        # logP penalty: very high logP compounds are poorly soluble
        if compound.logp > 5:
            score *= 0.7
        elif compound.logp < -1:
            score *= 0.8

        return min(max(score, 0.0), 1.0)

    def _hbond_score(
        self, compound: Compound, pocket: Dict[str, float]
    ) -> float:
        """Hydrogen bond complementarity with pocket polar/charged residues."""
        pocket_polar = pocket["polar_ratio"] + pocket["positive_ratio"] + pocket["negative_ratio"]

        # Compounds with more H-bond donors/acceptors match polar pockets better
        hb_capacity = (compound.hbd + compound.hba) / 15.0  # normalise
        hb_capacity = min(hb_capacity, 1.0)

        if pocket_polar >= 0.3:
            # Polar pocket — reward HB capacity
            score = 0.3 + 0.7 * hb_capacity
        else:
            # Hydrophobic pocket — moderate HB is fine, excess penalised
            if hb_capacity > 0.6:
                score = 0.4
            else:
                score = 0.5 + 0.3 * hb_capacity

        return min(max(score, 0.0), 1.0)

    def _lipinski_score(self, compound: Compound) -> float:
        """Lipinski Rule-of-5 drug-likeness."""
        violations = self._lipinski_violations(compound)
        if violations == 0:
            return 1.0
        elif violations == 1:
            return 0.75
        elif violations == 2:
            return 0.40
        else:
            return 0.15

    @staticmethod
    def _lipinski_violations(compound: Compound) -> int:
        """Count Lipinski Rule-of-5 violations."""
        v = 0
        if compound.molecular_weight > 500:
            v += 1
        if compound.logp > 5:
            v += 1
        if compound.hbd > 5:
            v += 1
        if compound.hba > 10:
            v += 1
        return v


# Singleton
_screener: Optional[VirtualScreener] = None


def get_screener() -> VirtualScreener:
    global _screener
    if _screener is None:
        _screener = VirtualScreener()
    return _screener
