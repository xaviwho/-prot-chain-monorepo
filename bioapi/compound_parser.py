"""
Compound Parser Module for ProtChain BioAPI

Parses user-uploaded CSV or SDF compound files and computes molecular
descriptors from SMILES strings using RDKit.
"""

import csv
import io
import logging
import tempfile
import os
from typing import Dict, Any, List, Tuple

logger = logging.getLogger(__name__)

MAX_COMPOUNDS = 10000

# Common column-name aliases → canonical name
_NAME_ALIASES = {
    "name", "mol_name", "molecule_name", "compound_name", "compound",
    "mol", "drug_name", "drug", "ligand_name", "ligand", "title",
    "iupac_name", "common_name", "id", "mol_id", "molecule_id",
    "compound_id",
}
_SMILES_ALIASES = {
    "smiles", "canonical_smiles", "isomeric_smiles", "smi",
    "canonical_smi", "molecule_smiles", "mol_smiles", "structure",
}


# ---------------------------------------------------------------------------
# Net charge at physiological pH
# ---------------------------------------------------------------------------
#
# The screening prefilter weights charge complementarity at 0.20, so the number
# matters. It used to come from two different places: the built-in library
# carried a hand-typed charge "at pH 7", while an uploaded file got
# Chem.GetFormalCharge of the SMILES as written, which is zero for every
# neutral-form structure. Aspirin was therefore -1 as a library entry and 0 as
# an uploaded one, and the same molecule scored differently depending on how it
# arrived.
#
# Both paths now use the rules below: a short, readable list of the ionisable
# groups that actually change state between pH 4 and pH 9, applied to the
# structure. It is not a pKa predictor. Its limits are known and tested:
# imidazole and aniline nitrogens are treated as neutral (they are roughly half
# and almost entirely so at 7.4), and at most one basic centre is protonated,
# which is right for a diamine whose second pKa is suppressed by the first
# charge and wrong for a genuine polycation.

_ACIDIC_GROUPS = (
    ("carboxylic_acid", "[CX3](=O)[OX2H1]"),
    ("tetrazole", "[nX2,nX3H1]1[nX2][nX2][nX2,nX3H1][cX3]1"),
    ("sulfonic_acid", "[SX4](=O)(=O)[OX2H1]"),
    ("phosphate", "[PX4](=O)([OX2H1])[OX2H1,OX1-]"),
    ("acyl_sulfonamide", "[CX3](=O)[NX3H1][SX4](=O)(=O)"),
)

# An sp3 nitrogen that is not an amide, aniline, sulfonamide, enamine or
# nitrile, plus the amidine/guanidine motif.
_BASIC_GROUPS = (
    (
        "aliphatic_amine",
        "[NX3;H2,H1,H0;!$(N[#6]=[O,N,S]);!$(N[#6;a]);!$(N[SX4]);"
        "!$(N[CX3]=[CX3]);!$(N#*);!$([N+]);!$(N[OX1,OX2]);!$(Na)]",
    ),
    ("amidine_guanidine", "[NX3;!$(N[#6]=[OX1])][CX3]=[NX2;!$(N[OX1])]"),
)

_SMARTS_CACHE = {}


def _acidic_donor(mol, match):
    """The atom of an acidic group that carries the proton, or None."""
    for index in match:
        atom = mol.GetAtomWithIdx(index)
        if atom.GetSymbol() in ("O", "N") and atom.GetTotalNumHs() > 0:
            return index
    return None


def _smarts(pattern):
    from rdkit import Chem

    if pattern not in _SMARTS_CACHE:
        _SMARTS_CACHE[pattern] = Chem.MolFromSmarts(pattern)
    return _SMARTS_CACHE[pattern]


def net_charge_at_ph(mol) -> Tuple[int, Dict[str, int]]:
    """Net charge of a molecule at pH 7.4, and which groups produced it.

    Returns ``(charge, groups)``. Starts from the formal charge written into
    the structure, so a SMILES already drawn as an ion is respected, then
    deprotonates the acids and protonates one basic centre.
    """
    from rdkit import Chem

    groups: Dict[str, int] = {}
    charge = Chem.GetFormalCharge(mol)

    claimed = set()
    for label, pattern in _ACIDIC_GROUPS:
        for match in mol.GetSubstructMatches(_smarts(pattern)):
            if any(atom in claimed for atom in match):
                continue
            # Only a group that still holds its proton has one to lose. A
            # tetrazole drawn as its anion matches the pattern too, and
            # counting it would take the charge off twice. The same test is
            # applied in protonate_at_ph, so the count and the structure it
            # produces cannot disagree.
            if _acidic_donor(mol, match) is None:
                continue
            claimed.update(match)
            charge -= 1
            groups[label] = groups.get(label, 0) + 1

    basic = set()
    for label, pattern in _BASIC_GROUPS:
        for match in mol.GetSubstructMatches(_smarts(pattern)):
            nitrogen = match[0]
            if nitrogen in basic:
                continue
            basic.add(nitrogen)
            groups[label] = groups.get(label, 0) + 1

    # One proton, however many basic centres: the second amine of a diamine has
    # its pKa pushed below 7.4 by the charge on the first. Piperazine, imatinib
    # and metformin all behave this way.
    if basic:
        charge += 1

    return int(charge), groups


def protonate_at_ph(mol):
    """Return a copy of ``mol`` with formal charges set for pH 7.4.

    The same rules as :func:`net_charge_at_ph`, applied to the structure
    rather than counted.

    Nothing in the pipeline docks this form: redocking showed that handing
    Vina an ionised ligand never improved the pose and sometimes ruined it.
    What this function is for is checking the rules -- counting charges on
    matched groups is only meaningful if the assignment can be realised as a
    structure that sanitises and that MMFF94 can type, and the tests use it to
    verify exactly that for every library compound.
    """
    from rdkit import Chem

    work = Chem.RWMol(mol)

    claimed = set()
    for _label, pattern in _ACIDIC_GROUPS:
        for match in work.GetSubstructMatches(_smarts(pattern)):
            if any(atom in claimed for atom in match):
                continue
            donor = _acidic_donor(work, match)
            if donor is None:
                continue
            claimed.update(match)
            atom = work.GetAtomWithIdx(donor)
            atom.SetFormalCharge(atom.GetFormalCharge() - 1)
            atom.SetNumExplicitHs(max(atom.GetTotalNumHs() - 1, 0))
            atom.SetNoImplicit(True)

    basic = []
    for _label, pattern in _BASIC_GROUPS:
        for match in work.GetSubstructMatches(_smarts(pattern)):
            nitrogen = match[0]
            if nitrogen not in basic:
                basic.append(nitrogen)

    # One proton, as in net_charge_at_ph. Where there is a choice, the most
    # basic centre takes it: an amidine or guanidine nitrogen over a plain
    # amine, and otherwise the first found, which keeps the result stable.
    if basic:
        amidine = {
            match[0]
            for match in work.GetSubstructMatches(_smarts(_BASIC_GROUPS[1][1]))
        }
        chosen = next((n for n in basic if n in amidine), basic[0])
        atom = work.GetAtomWithIdx(chosen)
        atom.SetFormalCharge(atom.GetFormalCharge() + 1)
        atom.SetNumExplicitHs(atom.GetTotalNumHs() + 1)
        atom.SetNoImplicit(True)

    out = work.GetMol()
    try:
        Chem.SanitizeMol(out)
    except Exception as exc:  # pragma: no cover - a structure we cannot ionise
        logger.warning("pH protonation left an unsanitisable molecule (%s); "
                       "docking the neutral form", exc)
        return mol
    return out


def _import_rdkit():
    """Lazy-import RDKit so module loads even if rdkit is missing."""
    from rdkit import Chem
    from rdkit.Chem import Descriptors, rdMolDescriptors
    return Chem, Descriptors, rdMolDescriptors


def compute_descriptors(smiles: str) -> Dict[str, Any]:
    """
    Compute molecular descriptors from a SMILES string using RDKit.

    Returns a dict with:
        molecular_weight, logp, hbd, hba, rotatable_bonds, tpsa,
        charge (at pH 7.4), formal_charge, ionizable_groups,
        hydrophobic_fraction, aromatic_rings, heavy_atoms,
        lipinski_violations
    """
    Chem, Descriptors, rdMolDescriptors = _import_rdkit()

    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        raise ValueError(f"Invalid SMILES: {smiles}")

    mw = Descriptors.MolWt(mol)
    logp = Descriptors.MolLogP(mol)
    hbd = Descriptors.NumHDonors(mol)
    hba = Descriptors.NumHAcceptors(mol)
    rot = Descriptors.NumRotatableBonds(mol)
    tpsa = Descriptors.TPSA(mol)
    charge, charge_groups = net_charge_at_ph(mol)
    charge = float(charge)
    aromatic_rings = Descriptors.NumAromaticRings(mol)

    # Approximate hydrophobic fraction:
    # ratio of carbon + sulfur atoms to total heavy atoms
    heavy = mol.GetNumHeavyAtoms()
    if heavy > 0:
        c_s = sum(
            1 for atom in mol.GetAtoms()
            if atom.GetAtomicNum() in (6, 16)  # C, S
        )
        hydrophobic_fraction = round(c_s / heavy, 3)
    else:
        hydrophobic_fraction = 0.0

    # Lipinski Rule-of-5 violations
    lipinski = 0
    if mw > 500: lipinski += 1
    if logp > 5: lipinski += 1
    if hbd > 5: lipinski += 1
    if hba > 10: lipinski += 1

    return {
        "molecular_weight": round(mw, 2),
        "logp": round(logp, 2),
        "hbd": int(hbd),
        "hba": int(hba),
        "rotatable_bonds": int(rot),
        "tpsa": round(tpsa, 2),
        # Net charge at pH 7.4 from the group rules above, not the formal
        # charge of the structure as drawn. Both are reported: the rules make
        # an estimate, and the estimate should be separable from the fact.
        "charge": charge,
        "formal_charge": float(Chem.GetFormalCharge(mol)),
        "ionizable_groups": charge_groups,
        "hydrophobic_fraction": hydrophobic_fraction,
        "aromatic_rings": int(aromatic_rings),
        # Needed to express a docking score per heavy atom. Vina's score grows
        # with ligand size, so a ranking of raw scores is partly a ranking by
        # size; ligand efficiency is the usual correction and it cannot be
        # computed downstream without this number.
        "heavy_atoms": int(heavy),
        "lipinski_violations": lipinski,
    }


def parse_csv(file_content: str) -> Dict[str, Any]:
    """
    Parse a CSV file of compounds.

    Required columns: ``name``, ``smiles``
    Optional columns: ``molecular_weight``, ``logp``, ``hbd``, ``hba``,
        ``rotatable_bonds``, ``tpsa``, ``charge``, ``category``,
        ``hydrophobic_fraction``, ``aromatic_rings``

    Missing descriptor columns are computed from SMILES via RDKit.

    Returns ``{ "compounds": [...], "warnings": [...], "count": int }``
    """
    compounds: List[Dict[str, Any]] = []
    warnings: List[str] = []

    # Auto-detect delimiter (tab vs comma vs semicolon)
    try:
        sample = file_content[:4096]
        dialect = csv.Sniffer().sniff(sample, delimiters=',\t;|')
        delimiter = dialect.delimiter
    except csv.Error:
        # Fallback: if first line has tabs, use tab; otherwise comma
        first_line = file_content.split('\n', 1)[0]
        delimiter = '\t' if '\t' in first_line else ','

    reader = csv.DictReader(io.StringIO(file_content), delimiter=delimiter)
    headers = [h.strip().lower() for h in (reader.fieldnames or [])]

    # Flexible column matching: find which header maps to 'name' and 'smiles'
    name_col = None
    smiles_col = None
    for h in headers:
        if h in _NAME_ALIASES and name_col is None:
            name_col = h
        if h in _SMILES_ALIASES and smiles_col is None:
            smiles_col = h

    if smiles_col is None:
        return {
            "compounds": [],
            "warnings": [
                f"CSV must have a SMILES column. Accepted names: {', '.join(sorted(_SMILES_ALIASES))}. "
                f"Found columns: {', '.join(headers)}"
            ],
            "count": 0,
        }

    if name_col is None:
        # No name column — we'll auto-generate names
        warnings.append("No name column found; compounds will be auto-numbered")

    for idx, row in enumerate(reader):
        if len(compounds) >= MAX_COMPOUNDS:
            warnings.append(
                f"Stopped at {MAX_COMPOUNDS} compounds (limit reached)"
            )
            break

        # Normalise keys
        row = {k.strip().lower(): v.strip() for k, v in row.items()}
        name = row.get(name_col, "").strip() if name_col else ""
        smiles = row.get(smiles_col, "").strip()

        if not smiles:
            warnings.append(f"Row {idx + 2}: missing SMILES, skipped")
            continue

        if not name:
            name = f"compound_{idx + 1}"

        # Compute descriptors from SMILES (or use provided values)
        try:
            desc = compute_descriptors(smiles)
        except Exception as e:
            warnings.append(f"Row {idx + 2} ({name}): invalid SMILES — {e}")
            continue

        # Build compound dict — prefer user-supplied values over computed
        compound = {
            "name": name,
            "smiles": smiles,
            "molecular_weight": _float_or(row.get("molecular_weight"), desc["molecular_weight"]),
            "logp": _float_or(row.get("logp"), desc["logp"]),
            "hbd": _int_or(row.get("hbd"), desc["hbd"]),
            "hba": _int_or(row.get("hba"), desc["hba"]),
            "rotatable_bonds": _int_or(row.get("rotatable_bonds"), desc["rotatable_bonds"]),
            "tpsa": _float_or(row.get("tpsa"), desc["tpsa"]),
            "charge": _float_or(row.get("charge"), desc["charge"]),
            "category": row.get("category", "custom").strip() or "custom",
            "hydrophobic_fraction": _float_or(row.get("hydrophobic_fraction"), desc["hydrophobic_fraction"]),
            "aromatic_rings": _int_or(row.get("aromatic_rings"), desc["aromatic_rings"]),
            "lipinski_violations": _int_or(row.get("lipinski_violations"), desc["lipinski_violations"]),
        }
        compounds.append(compound)

    return {"compounds": compounds, "warnings": warnings, "count": len(compounds)}


def parse_sdf(file_content: bytes) -> Dict[str, Any]:
    """
    Parse an SDF (Structure-Data File) using RDKit.

    Extracts molecule names from the title line or ``_Name`` property.
    Computes all descriptors from the molecular graph.

    Returns ``{ "compounds": [...], "warnings": [...], "count": int }``
    """
    Chem, _, _ = _import_rdkit()

    compounds: List[Dict[str, Any]] = []
    warnings: List[str] = []

    # Write bytes to a temp file for SDMolSupplier
    with tempfile.NamedTemporaryFile(delete=False, suffix=".sdf", mode="wb") as tmp:
        tmp.write(file_content)
        tmp_path = tmp.name

    try:
        supplier = Chem.SDMolSupplier(tmp_path, removeHs=True)

        for idx, mol in enumerate(supplier):
            if len(compounds) >= MAX_COMPOUNDS:
                warnings.append(
                    f"Stopped at {MAX_COMPOUNDS} compounds (limit reached)"
                )
                break

            if mol is None:
                warnings.append(f"Molecule {idx + 1}: could not be parsed, skipped")
                continue

            # Extract name
            name = mol.GetProp("_Name") if mol.HasProp("_Name") else ""
            if not name:
                name = f"compound_{idx + 1}"

            smiles = Chem.MolToSmiles(mol)
            if not smiles:
                warnings.append(f"Molecule {idx + 1} ({name}): could not generate SMILES, skipped")
                continue

            try:
                desc = compute_descriptors(smiles)
            except Exception as e:
                warnings.append(f"Molecule {idx + 1} ({name}): descriptor error — {e}")
                continue

            compound = {
                "name": name,
                "smiles": smiles,
                "category": "custom",
                **desc,
            }
            compounds.append(compound)
    finally:
        os.unlink(tmp_path)

    return {"compounds": compounds, "warnings": warnings, "count": len(compounds)}


# ── helpers ──────────────────────────────────────────────────────────────────

def _float_or(val, default: float) -> float:
    """Return float(val) if truthy, else default."""
    if val is not None and str(val).strip():
        try:
            return round(float(val), 3)
        except (ValueError, TypeError):
            pass
    return default


def _int_or(val, default: int) -> int:
    """Return int(val) if truthy, else default."""
    if val is not None and str(val).strip():
        try:
            return int(float(val))
        except (ValueError, TypeError):
            pass
    return default
