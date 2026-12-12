"""Which hetero groups are part of the protein and which are not.

A PDB entry's HETATM records are a mixed bag: the catalytic heme of a
cytochrome, the sulfate that happened to be in the crystallisation drop, the
inhibitor the structure was solved with, and the sugars hanging off the
surface. Docking needs them sorted, because keeping the wrong one blocks the
site you are aiming at and dropping the wrong one deletes the chemistry.

Until this module existed, receptor preparation kept monatomic ions
(``molecular_docking.STRUCTURAL_IONS``) and dropped every other hetero group.
That silently removed every polyatomic cofactor. Cytochrome P450cam (2CPP)
was docked without its heme — camphor binds directly on the heme iron, so the
receptor had a hole where the catalytic centre belongs. Redocking camphor
into the stripped receptor put the top pose 2.86 A from the crystal position,
ranked sixth. With the heme kept it is 0.52 A, ranked first, and the score
moves from -5.74 to -7.88 kcal/mol. The pocket itself nearly halves, from
1561 to 839 A^3, because half of what was being called cavity was the heme.

The list below is deliberately short. A group earns a place by being part of
what the protein *is* rather than what it was caught holding: remove it and
the enzyme cannot do its job. Everything else is dropped, and the user can
override both directions per run.

Deliberate exclusions matter as much as inclusions and are recorded in
``NOT_COFACTORS`` with the reason. Biotin is the clearest case: it looks like
a vitamin cofactor, but in streptavidin structures it is the ligand, so a
keep-list containing BTN would have 1STP dock biotin into a site already
occupied by biotin. Nucleotides are the same story for kinases, where the ATP
site is the target.

Residue codes follow the PDB Chemical Component Dictionary.
"""
from typing import Any, Dict, FrozenSet, Iterable, List, Optional, Tuple

#: Hetero groups kept in the receptor by default, with what each one is.
#: Keeping these is the difference between docking against the enzyme and
#: docking against a cavity where its chemistry used to be.
COFACTORS: Dict[str, str] = {
    # Hemes and other porphyrins. The iron is the catalytic centre; substrate
    # binds on it. 2CPP is the measured case above.
    "HEM": "protoporphyrin IX with Fe (heme b)",
    "HEA": "heme a",
    "HEB": "heme b",
    "HEC": "heme c",
    "HDD": "cis-heme D hydroxychlorin",
    "DHE": "heme d",
    "HAS": "heme-As",
    "SRM": "siroheme",
    "VEA": "heme-like Fe-porphyrin",
    "F43": "coenzyme F430, the nickel tetrapyrrole of methyl-CoM reductase",
    # Chlorophylls and pheophytins: structural pigments of photosystems.
    "CLA": "chlorophyll a",
    "CHL": "chlorophyll b",
    "BCL": "bacteriochlorophyll a",
    "BCB": "bacteriochlorophyll b",
    "PHO": "pheophytin a",
    # Flavins. Covalently or very tightly bound; the redox centre itself.
    "FAD": "flavin adenine dinucleotide",
    "FDA": "dihydro-flavin adenine dinucleotide",
    "FMN": "flavin mononucleotide",
    # Nicotinamides. These sit on the fence: in a dehydrogenase the Rossmann
    # site is distinct from the substrate site, so keeping NAD is right when
    # the substrate site is the target and wrong when the NAD site is. Kept
    # by default because the first is the common case; drop them per run with
    # drop_hetero when the cofactor site is what you are screening against.
    "NAD": "NAD+",
    "NAI": "NADH",
    "NAP": "NADP+",
    "NDP": "NADPH",
    # Iron-sulfur clusters. Electron transfer; nothing works without them.
    "SF4": "iron-sulfur cluster, 4Fe-4S",
    "FES": "iron-sulfur cluster, 2Fe-2S",
    "F3S": "iron-sulfur cluster, 3Fe-4S",
    "CFM": "iron-molybdenum cofactor of nitrogenase",
    "CLF": "iron-iron cofactor of nitrogenase",
    # Vitamin-derived catalytic cofactors, bound at the active site and part
    # of the mechanism.
    "PLP": "pyridoxal-5'-phosphate",
    "PMP": "pyridoxamine-5'-phosphate",
    "TPP": "thiamine diphosphate",
    "TDP": "thiamine diphosphate",
    "B12": "cobalamin",
    "COB": "co-methylcobalamin",
    "CNC": "cyanocobalamin",
    "MGD": "molybdopterin guanine dinucleotide",
    "MTE": "molybdopterin",
    "PQQ": "pyrroloquinoline quinone",
    # Covalently bound chromophore of the rhodopsins.
    "RET": "retinal",
}

#: Groups that look like cofactors but are dropped, and why. This is not a
#: filter — anything absent from COFACTORS is dropped anyway — it is a record
#: of decisions that were considered and made, so they are not quietly
#: revisited. Each one would break a structure in the redocking benchmark or
#: a common class of target.
NOT_COFACTORS: Dict[str, str] = {
    "BTN": "biotin is the ligand in streptavidin structures such as 1STP, "
           "not a bound cofactor",
    "ATP": "the ATP site is the target in kinase screening; keeping it blocks "
           "the pocket being docked into",
    "ADP": "see ATP",
    "AMP": "see ATP",
    "ANP": "AMP-PNP, a non-hydrolysable ATP analogue soaked in to mark the "
           "ATP site; see ATP",
    "AGS": "ATP-gamma-S; see ATP",
    "ACP": "AMP-PCP; see ATP",
    "GTP": "see ATP",
    "GDP": "see ATP",
    "GNP": "GMP-PNP; see ATP",
    "GSP": "GTP-gamma-S; see ATP",
    "SAM": "S-adenosylmethionine is the cosubstrate methyltransferase "
           "programmes aim to displace",
    "SAH": "S-adenosylhomocysteine, the product of the above",
    "COA": "coenzyme A thioesters are substrates, not fixed cofactors",
    "ACO": "acetyl coenzyme A; see COA",
    "NAG": "N-linked glycan; surface decoration, rarely lines a pocket, and "
           "it inflates the receptor",
    "NDG": "N-linked glycan; see NAG",
    "BMA": "glycan; see NAG",
    "MAN": "glycan; see NAG",
    "FUC": "glycan; see NAG",
    "GAL": "glycan; see NAG",
    "SIA": "sialic acid; see NAG",
    "SO4": "crystallisation additive",
    "PO4": "crystallisation additive",
    "GOL": "glycerol, a cryoprotectant",
    "EDO": "ethylene glycol, a cryoprotectant",
    "MPD": "2-methyl-2,4-pentanediol, a precipitant",
    "PEG": "polyethylene glycol, a precipitant",
    "DMS": "dimethyl sulfoxide, the compound solvent",
    "TRS": "Tris buffer",
    "MES": "MES buffer",
    "EPE": "HEPES buffer",
    "ACT": "acetate, a buffer component",
    "CIT": "citrate, a buffer component",
    "IMD": "imidazole, from affinity purification",
}

#: Default keep set, as the resolver sees it.
DEFAULT_KEEP: FrozenSet[str] = frozenset(COFACTORS)


def normalise(name: str) -> str:
    """A PDB residue code: upper case, trimmed, at most three characters."""
    return str(name).strip().upper()[:3]


def resolve_keep_set(
    keep_hetero: Optional[Iterable[str]] = None,
    drop_hetero: Optional[Iterable[str]] = None,
) -> Tuple[FrozenSet[str], Dict[str, Any]]:
    """Work out which hetero groups to retain, and record why.

    Parameters
    ----------
    keep_hetero
        Residue codes to retain in addition to the defaults. This is how a
        user keeps a cofactor the list does not know, or a structural water
        they have reason to trust.
    drop_hetero
        Residue codes to remove even though the defaults would keep them.
        This is how a user screens against the cofactor site itself, or works
        with an apo form on purpose.

    ``drop_hetero`` wins where the two overlap: an explicit removal is a
    stronger statement than a default.

    Returns the set and a provenance record naming every departure from the
    default, so the receptor in the results can be reproduced from it.
    """
    added = sorted({normalise(n) for n in (keep_hetero or []) if normalise(n)})
    dropped = sorted({normalise(n) for n in (drop_hetero or []) if normalise(n)})

    keep = (DEFAULT_KEEP | set(added)) - set(dropped)

    return frozenset(keep), {
        "policy": "default_cofactors" if not (added or dropped) else "user_modified",
        "defaults": len(DEFAULT_KEEP),
        "user_kept": added,
        "user_dropped": dropped,
        # Named so a reader of the results can tell a deliberate retention
        # from one that happened to be in the default list.
        "overrode_default": sorted(set(dropped) & DEFAULT_KEEP),
    }


def describe(resname: str) -> Optional[str]:
    """What a kept group is, for the results. None if it is not a known one."""
    return COFACTORS.get(normalise(resname))


def why_dropped(resname: str) -> Optional[str]:
    """Why a group that looks like a cofactor is not treated as one."""
    return NOT_COFACTORS.get(normalise(resname))
