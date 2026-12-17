"""
Molecular docking with AutoDock Vina.

Pipeline:
1. Prepare receptor: strip water and everything the crystallographer soaked
   in, keep the protein and its structural ions, PDB -> PDBQT (Open Babel)
2. Prepare ligands: SMILES -> pH 7.4 ionisation -> conformers (RDKit,
   MMFF94) -> PDBQT (Meeko)
3. Build the search box from the pocket's extent
4. Dock each compound in parallel, keeping every pose
5. Return results ranked by score, with binding energy per heavy atom and
   SDF pose data

How well it works, and how that is known
----------------------------------------
Redocking is the test: take a structure solved with its ligand bound, remove
the ligand from the receptor, dock it back and measure how far the pose that
comes out is from the pose that was seen. Under two angstrom is the
conventional line. The benchmark is in tests/test_virtual_screening.py and
needs ``pytest -m network``.

Two things that benchmark showed, which a reader of a single result should
know:

  - The reported pose is Vina's best-scoring pose, and the best-scoring pose
    is not always the right one. Redocking amprenavir into 1HPV finds the
    crystal pose at 0.94 angstrom — ranked fifth. Every pose is returned, with
    its energy, for this reason.

  - The box has to cover the pocket. It used to be a 20 angstrom cube on the
    pocket's centroid, and erlotinib could not be redocked into 1M17 at all
    because twelve of its twenty-nine atoms lay outside that cube.

A Vina score is not a measured affinity, and it grows with ligand size, so a
table sorted by it is partly a table sorted by molecular weight. Binding
energy per heavy atom is reported beside it.
"""

import logging
import os
import tempfile
import shutil
import time
from typing import Any, Dict, Iterable, List, Optional, Tuple
from dataclasses import dataclass, field
from concurrent.futures import ProcessPoolExecutor, as_completed
from concurrent.futures import TimeoutError as FuturesTimeoutError

import numpy as np
from Bio.Data import PDBData as PDB

import cofactors
from provenance import build_provenance, hash_text

logger = logging.getLogger(__name__)

# Check for optional dependencies at import time
VINA_AVAILABLE = False
try:
    import vina as _vina_check  # noqa: F401
    VINA_AVAILABLE = True
except ImportError:
    logger.warning("AutoDock Vina not installed — Vina docking will not be available")

OPENBABEL_AVAILABLE = False
try:
    from openbabel import openbabel as _ob_check  # noqa: F401
    OPENBABEL_AVAILABLE = True
except ImportError:
    logger.warning("Open Babel not installed — receptor PDBQT preparation will not be available")

MEEKO_AVAILABLE = False
try:
    import meeko as _meeko_check  # noqa: F401
    MEEKO_AVAILABLE = True
except ImportError:
    logger.warning("Meeko not installed — ligand PDBQT preparation will not be available")

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

DEFAULT_EXHAUSTIVENESS = 8
DEFAULT_N_POSES = 9
DEFAULT_ENERGY_RANGE = 3.0

# Threads each Vina call may use. The batch runs MAX_WORKERS of them at once,
# and Vina's default of cpu=0 means "every core", so the two multiplied.
VINA_THREADS_PER_WORKER = 2

# What this stage is willing to call a hit. A Vina score is not a measured
# affinity and neither number is a prediction of activity; they are the
# conventional lines a medicinal chemist uses to decide what is worth a second
# look, and they are stated in the response so a reader can disagree with them.
HIT_SCORE_KCAL = -6.0
HIT_LIGAND_EFFICIENCY = 0.3

# Search box geometry, in angstrom.
BOX_PADDING = 4.0       # beyond the pocket on every side
MIN_BOX_SIZE = 20.0     # never smaller than the cube this pipeline used before
MAX_BOX_SIZE = 30.0


# AutoDock Vina's Monte-Carlo search is stochastic, and the Vina library
# treats seed=0 as "pick a random seed". Leaving it unset meant the same
# ligand in the same box scored differently on every run — so a committed
# hash of a docking result recorded one draw from a distribution, and no
# third party could reproduce it. Fixed by default, overridable per request
# for anyone who wants to sample the spread deliberately.
#
# Matches the RDKit conformer seed above so the whole ligand path is
# reproducible from one number.
DEFAULT_VINA_SEED = 42
MAX_WORKERS = 4
DOCKING_TIMEOUT = 120  # seconds per compound

# Ligand preparation settings
MAX_MW_FOR_DOCKING = 900.0      # Da — reject ligands above this
MAX_HEAVY_ATOMS = 100           # reject if too many heavy atoms
MAX_ROTATABLE_BONDS = 20        # reject if too flexible for Vina
WARN_ROTATABLE_BONDS = 12       # log warning if high
NUM_CONFORMERS = 5              # generate N conformers, keep best
MMFF_MAX_ITERS = 500            # increased from 200 for better convergence


@dataclass
class DockingConfig:
    center_x: float
    center_y: float
    center_z: float
    size_x: float
    size_y: float
    size_z: float
    exhaustiveness: int = DEFAULT_EXHAUSTIVENESS
    n_poses: int = DEFAULT_N_POSES
    energy_range: float = DEFAULT_ENERGY_RANGE
    seed: int = DEFAULT_VINA_SEED


@dataclass
class DockingResult:
    name: str
    smiles: str
    vina_score: float
    all_scores: List[float] = field(default_factory=list)
    pose_sdf: str = ""
    status: str = "success"
    error_message: str = ""
    docking_time_seconds: float = 0.0


# ---------------------------------------------------------------------------
# Receptor preparation (PDB -> PDBQT via Open Babel)
# ---------------------------------------------------------------------------

# Monatomic ions that are part of the protein's functional state and must stay
# in the receptor: the catalytic zinc of a metalloprotease, the magnesium of a
# kinase. Removing these would dock against a protein that cannot do its job.
STRUCTURAL_IONS = {
    "ZN", "MG", "CA", "FE", "FE2", "MN", "CU", "CU1", "NI", "CO",
    "NA", "K", "CL", "CD", "HG",
}


def strip_receptor_pdb(
    pdb_content: str,
    keep_hetero: Optional[Iterable[str]] = None,
    drop_hetero: Optional[Iterable[str]] = None,
) -> Tuple[str, Dict[str, Any]]:
    """
    Remove everything from a PDB that must not be part of the docking receptor.

    A structure downloaded from the PDB is a record of a crystallography
    experiment, not a docking target. It carries ordered water, whatever the
    crystallographer soaked in, and — for most entries worth docking against —
    the inhibitor the structure was solved with. 1HPV, the entry this pipeline
    was run on, contains 80 waters and all 35 atoms of amprenavir.

    Handed to Open Babel unfiltered, every one of those atoms became part of
    the rigid receptor, so compounds were docked into a site already occupied
    by a known inhibitor. Scores from such a run describe the surface of
    another ligand, not the protein.

    What is kept: amino acids, including modified ones such as
    selenomethionine; monatomic ions that are part of the protein's function;
    and the cofactors in ``cofactors.COFACTORS``. What goes: water, and every
    other hetero group.

    Cofactors used to go too, and that was wrong. Keeping only monatomic ions
    removed every polyatomic one, so cytochrome P450cam was docked without its
    heme — camphor binds on the heme iron, and the receptor had a hole where
    the catalytic centre belongs. Redocking camphor into 2CPP moved from a top
    pose 2.86 A out at rank six to 0.52 A at rank one once the heme stayed,
    and the score from -5.74 to -7.88 kcal/mol. On a structure with no
    polyatomic cofactor the keep-list changes nothing: 1AQ1 returns the same
    receptor, the same pocket and the same pose either way.

    Parameters
    ----------
    keep_hetero
        Residue codes to retain beyond the defaults — a cofactor the list does
        not know, or a water the user has reason to keep.
    drop_hetero
        Residue codes to remove even though the defaults keep them, for
        screening against a cofactor site or working with an apo form.

    Returns the filtered text and a record of what was kept and taken out, so
    both appear in the results rather than happening silently.
    """
    keep_set, keep_policy = cofactors.resolve_keep_set(keep_hetero, drop_hetero)

    kept_lines = []
    removed_waters = 0
    removed_groups = {}
    kept_groups = {}

    for line in pdb_content.splitlines():
        record = line[:6].strip()

        if record == "ATOM":
            kept_lines.append(line)
            continue

        if record == "HETATM":
            resname = line[17:20].strip().upper()

            # Water is dropped unless the user named it: a conserved bridging
            # water is sometimes part of the site, and only they know.
            if resname in ("HOH", "WAT", "DOD") and resname not in keep_set:
                removed_waters += 1
                continue

            # A modified residue of the chain, such as MSE, is written as
            # HETATM but is part of the protein.
            if resname in PDB.protein_letters_3to1_extended or resname in STRUCTURAL_IONS:
                kept_lines.append(line)
                continue

            if resname in keep_set:
                kept_lines.append(line)
                kept_groups[resname] = kept_groups.get(resname, 0) + 1
                continue

            removed_groups[resname] = removed_groups.get(resname, 0) + 1
            continue

        if record in ("TER", "END"):
            kept_lines.append(line)

        # Everything else — headers, CONECT records that may now point at
        # atoms that are gone, crystallographic annotation — is dropped.
        # Open Babel needs none of it to build the receptor.

    summary = {
        "waters_removed": removed_waters,
        "hetero_groups_removed": removed_groups,
        "atoms_removed": removed_waters + sum(removed_groups.values()),
        "atoms_kept": sum(1 for ln in kept_lines if ln[:6].strip() in ("ATOM", "HETATM")),
        "cofactors_kept": kept_groups,
        # What each kept group is, so the results say "heme b" rather than
        # leaving the reader to look up a three-letter code.
        "cofactors_identified": {
            name: cofactors.describe(name) or "kept at the user's request"
            for name in sorted(kept_groups)
        },
        "cofactor_policy": keep_policy,
    }

    if kept_groups:
        logger.info(
            "Receptor preparation kept cofactors %s",
            ", ".join(f"{name} ({n} atoms)" for name, n in sorted(kept_groups.items())),
        )

    if removed_groups:
        logger.info(
            "Receptor preparation removed %d water atoms and hetero groups %s",
            removed_waters,
            ", ".join(f"{name} ({n} atoms)" for name, n in sorted(removed_groups.items())),
        )
    else:
        logger.info("Receptor preparation removed %d water atoms", removed_waters)

    return "\n".join(kept_lines) + "\n", summary


def prepare_receptor_pdbqt(
    pdb_content: str,
    work_dir: str,
    keep_hetero: Optional[Iterable[str]] = None,
    drop_hetero: Optional[Iterable[str]] = None,
) -> Tuple[str, Dict[str, Any]]:
    """Convert PDB content to PDBQT receptor file using Open Babel.

    ``keep_hetero`` and ``drop_hetero`` are passed to
    :func:`strip_receptor_pdb`; see there for what they do. Open Babel types
    the cofactors that survive: on 2CPP the heme iron comes through as an
    AutoDock ``Fe`` atom, which Vina accepts, and the porphyrin as aromatic
    carbon.
    """
    from openbabel import openbabel as ob

    pdb_path = os.path.join(work_dir, "receptor.pdb")
    pdbqt_path = os.path.join(work_dir, "receptor.pdbqt")

    cleaned_pdb, strip_summary = strip_receptor_pdb(pdb_content, keep_hetero, drop_hetero)

    if strip_summary["atoms_kept"] == 0:
        raise RuntimeError(
            "Receptor preparation left no atoms. The supplied PDB has no ATOM "
            "records, so it does not contain a protein to dock against."
        )

    with open(pdb_path, "w") as f:
        f.write(cleaned_pdb)

    conv = ob.OBConversion()
    conv.SetInAndOutFormats("pdb", "pdbqt")
    conv.AddOption("r", ob.OBConversion.OUTOPTIONS)  # rigid receptor, no torsion tree
    # Open Babel's "p" is "preserve atom indices from input file", not
    # "preserve hydrogens" as the comment here used to say; "h" is the one that
    # keeps hydrogens. Keeping the indices is what we want, and not keeping the
    # hydrogens is also what we want: Vina's scoring function is united-atom,
    # so non-polar hydrogens are merged into the carbon they sit on.
    conv.AddOption("p", ob.OBConversion.OUTOPTIONS)

    mol = ob.OBMol()
    conv.ReadFile(mol, pdb_path)

    # Hydrogens at physiological pH, so that the polar ones Vina does score are
    # placed where pH 7.4 puts them.
    mol.AddHydrogens(False, True, 7.4)

    # Gasteiger partial charges. These go into the PDBQT because the format has
    # a column for them, but the Vina scoring function used here does not read
    # them: its terms are steric, hydrophobic and hydrogen-bonding, assigned
    # from atom types. They matter only if the scoring function is changed to
    # one that is electrostatic, such as AD4.
    charge_model = ob.OBChargeModel.FindType("gasteiger")
    if charge_model:
        charge_model.ComputeCharges(mol)

    conv.WriteFile(mol, pdbqt_path)

    if not os.path.exists(pdbqt_path) or os.path.getsize(pdbqt_path) == 0:
        raise RuntimeError("Receptor PDBQT preparation failed — output file is empty")

    logger.info(f"Receptor PDBQT prepared: {pdbqt_path} ({os.path.getsize(pdbqt_path)} bytes)")
    return pdbqt_path, strip_summary


# ---------------------------------------------------------------------------
# Ligand preparation helpers
# ---------------------------------------------------------------------------

def _standardize_mol(mol):
    """Standardize molecule: remove salts, normalize functional groups."""
    from rdkit import Chem
    from rdkit.Chem.MolStandardize import rdMolStandardize

    try:
        # Remove salts/counterions — keep largest fragment
        mol = rdMolStandardize.FragmentParent(mol)

        # Normalize functional groups (nitro, charge separation, etc.)
        normalizer = rdMolStandardize.Normalizer()
        mol = normalizer.normalize(mol)

        # Remove unnecessary formal charges
        uncharger = rdMolStandardize.Uncharger()
        mol = uncharger.uncharge(mol)
    except Exception as e:
        logger.warning(f"Molecule standardization failed, using original: {e}")

    return mol


def _canonical_tautomer(mol):
    """Pick the canonical tautomer (e.g. keto over enol), keeping stereochemistry.

    RDKit's tautomer canonicaliser defaults to erasing stereochemistry at any
    centre it considers touched by a tautomeric system, and it is generous
    about what counts. With the defaults, every ligand this pipeline has ever
    docked went into the box with part of its stereochemistry missing:

        4-hydroxytamoxifen   double bond geometry lost
        indinavir            2 of its 5 stereocentres lost
        benzamidine          amidine geometry lost

    The geometry of tamoxifen's double bond is the difference between the drug
    and an inactive isomer, so this is not a cosmetic loss -- the report named
    one molecule and Vina was given a mixture of configurations to pick from.

    Redocking eight complexes solved with their ligand, everything else held
    fixed, RMSD of the top pose to the crystal pose:

        3PTB  benzamidine          17.38 -> 0.62
        1HSG  indinavir            10.53 -> 0.92
        3ERT  4-hydroxytamoxifen    4.74 -> 1.24
        1HPV, 1STP, 1AQ1, 2CPP, 1M17        unchanged

    Only the three that were losing stereochemistry move, and the top pose
    comes within two angstrom for five of the eight instead of two.

    Both flags are needed: one for sp3 centres, one for double bonds.
    """
    from rdkit.Chem.MolStandardize import rdMolStandardize

    try:
        params = rdMolStandardize.CleanupParameters()
        params.tautomerRemoveSp3Stereo = False
        params.tautomerRemoveBondStereo = False
        enumerator = rdMolStandardize.TautomerEnumerator(params)
        mol = enumerator.Canonicalize(mol)
    except Exception as e:
        logger.warning(f"Tautomer canonicalization failed, using original: {e}")

    return mol


def _ionisation_state_for_docking(mol):
    """Return the molecule in the form that goes into the box: neutral.

    Ligands used to be run through Open Babel's pH model, which disagrees with
    the literature in ways anyone can check -- it protonates both nitrogens of
    metformin and both of imatinib's piperazine, and leaves 4-aminopyridine,
    pKa 9.1, neutral. Replacing it with the group rules in compound_parser
    fixed the charge *number* printed beside the result, so the table and the
    structure finally agreed. Applying those rules to the structure as well
    was the obvious next step, and it was wrong.

    Redocking four complexes in both ionisation states, in two boxes each,
    RMSD of the best pose found to the crystal pose:

        3PTB  benzamidine  +1, pKa 11.6   neutral 0.38   ionised 0.40
        1STP  biotin       -1             neutral 0.61   ionised 0.69
        1HSG  indinavir    +1, pKa 5.9    neutral 0.85   ionised 2.52
        1HPV  amprenavir    0             neutral 0.94   ionised 0.94

    Ionising never helped, including for benzamidine, which really is a cation
    at 7.4. That is not surprising once you look at what Vina scores: steric,
    hydrophobic, hydrogen bonding and torsion terms, and no Coulomb term at
    all. A formal charge reaches the score only by changing how Meeko types
    the atom, and on this evidence that change costs accuracy rather than
    buying it.

    So the charge stays a descriptor -- compound_parser.net_charge_at_ph, which
    reproduces the literature for every case in the test table, and which the
    prefilter's electrostatic term uses -- and the structure handed to Vina is
    the neutral one that _standardize_mol already produces.
    """
    return mol


def _generate_best_conformer(mol, num_confs=NUM_CONFORMERS, name="ligand"):
    """Generate multiple 3D conformers, minimize each, keep lowest energy."""
    from rdkit.Chem import AllChem

    params = AllChem.ETKDGv3()
    params.randomSeed = 42
    params.numThreads = 0  # use all cores

    # Generate multiple conformers
    conf_ids = list(AllChem.EmbedMultipleConfs(mol, numConfs=num_confs, params=params))

    if len(conf_ids) == 0:
        # Fallback: try with random coordinates
        params.useRandomCoords = True
        conf_ids = list(AllChem.EmbedMultipleConfs(mol, numConfs=num_confs, params=params))
        if len(conf_ids) == 0:
            raise ValueError(f"3D conformer generation failed for {name}")

    # Minimize each conformer with MMFF94 and track energies
    results = AllChem.MMFFOptimizeMoleculeConfs(mol, maxIters=MMFF_MAX_ITERS)

    if not results:
        # MMFF could not type the molecule, so nothing was minimised. Saying so
        # matters: without it the function silently returns the raw embedded
        # geometry while the response records MMFF94 as the force field used.
        raise ValueError(
            f"MMFF94 could not minimise {name}; no force field energy is "
            "available for its conformers."
        )

    unconverged = sum(1 for not_converged, _ in results if not_converged)
    if unconverged:
        logger.warning(
            "%s: %d of %d conformers did not converge in %d MMFF iterations.",
            name, unconverged, len(results), MMFF_MAX_ITERS,
        )

    # Pick conformer with lowest energy
    # results[i] = (not_converged, energy) — not_converged=0 means converged
    best_conf_id = conf_ids[0]
    best_energy = float('inf')
    for conf_id, (not_converged, energy) in zip(conf_ids, results):
        if energy < best_energy:
            best_energy = energy
            best_conf_id = conf_id

    # Remove all conformers except the best one
    for cid in sorted(conf_ids, reverse=True):
        if cid != best_conf_id:
            mol.RemoveConformer(cid)

    logger.debug(
        f"Conformer selection for {name}: {len(conf_ids)} generated, "
        f"best energy = {best_energy:.1f} kcal/mol (conf {best_conf_id})"
    )

    return mol


# ---------------------------------------------------------------------------
# Ligand preparation (SMILES -> prepared 3D conformer -> PDBQT)
# ---------------------------------------------------------------------------

def prepare_ligand_pdbqt(smiles: str, name: str = "ligand") -> str:
    """Convert SMILES to PDBQT string with full ligand preparation.

    Pipeline:
    1. Parse and validate SMILES
    2. Pre-docking validation (MW, heavy atoms, rotatable bonds)
    3. Standardize (remove salts, normalize functional groups)
    4. Canonicalize tautomer
    5. Ionisation state: neutral — measured, see _ionisation_state_for_docking
    6. Add explicit hydrogens
    7. Generate multiple 3D conformers, minimize, keep best
    8. Convert to PDBQT via Meeko
    """
    from rdkit import Chem
    from rdkit.Chem import AllChem, Descriptors
    from meeko import MoleculePreparation, PDBQTWriterLegacy

    # Step 1: Parse SMILES
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        raise ValueError(f"Invalid SMILES: {smiles}")

    # Step 2: Pre-docking validation
    mw = Descriptors.ExactMolWt(mol)
    if mw > MAX_MW_FOR_DOCKING:
        raise ValueError(
            f"MW too high for docking ({mw:.0f} Da > {MAX_MW_FOR_DOCKING:.0f}): {name}"
        )

    heavy_atoms = mol.GetNumHeavyAtoms()
    if heavy_atoms > MAX_HEAVY_ATOMS:
        raise ValueError(
            f"Too many heavy atoms ({heavy_atoms} > {MAX_HEAVY_ATOMS}): {name}"
        )

    rot_bonds = Descriptors.NumRotatableBonds(mol)
    if rot_bonds > MAX_ROTATABLE_BONDS:
        raise ValueError(
            f"Too many rotatable bonds ({rot_bonds} > {MAX_ROTATABLE_BONDS}): {name}"
        )
    if rot_bonds > WARN_ROTATABLE_BONDS:
        logger.warning(f"High rotatable bonds ({rot_bonds}) for {name} — docking accuracy may be reduced")

    # Step 3: Standardize molecule
    mol = _standardize_mol(mol)

    # Step 4: Canonical tautomer
    mol = _canonical_tautomer(mol)

    # Step 5: Ionisation state. Measured, not assumed — see the docstring.
    mol = _ionisation_state_for_docking(mol)

    # Step 6: Add explicit hydrogens
    mol = Chem.AddHs(mol)

    # Step 7: Generate multiple 3D conformers, keep best
    mol = _generate_best_conformer(mol, num_confs=NUM_CONFORMERS, name=name)

    # Step 8: Convert to PDBQT via Meeko
    preparator = MoleculePreparation()
    mol_setups = preparator.prepare(mol)

    pdbqt_string, is_ok, error_msg = PDBQTWriterLegacy.write_string(mol_setups[0])
    if not is_ok:
        raise ValueError(f"Meeko PDBQT error for {name}: {error_msg}")

    return pdbqt_string


# ---------------------------------------------------------------------------
# Vina box computation from binding site geometry
# ---------------------------------------------------------------------------

def _heavy_atom_count(smiles: str) -> Optional[int]:
    """Heavy atoms of a SMILES, or None if it will not parse."""
    try:
        from rdkit import Chem

        mol = Chem.MolFromSmiles(smiles)
        return mol.GetNumHeavyAtoms() if mol is not None else None
    except Exception:
        return None


def compute_vina_box(binding_site: dict) -> DockingConfig:
    """Build the Vina search box around a pocket.

    The box used to be a cube of ``volume ** (1/3) + 8`` angstrom, floored at
    20 and capped at 30. The floor won every time: a 1,600 cubic angstrom
    pocket gives 11.7 + 8 = 19.7, so a pocket would have had to exceed 1,728
    cubic angstrom before the formula had any effect at all. Every docking run
    this pipeline ever did used a 20 angstrom cube, and the pocket volume it
    was supposedly derived from changed nothing.

    A cube that size, centred on a pocket's centroid, is too small for a long
    groove and wrongly placed for a bent one. Redocking erlotinib into its own
    structure (1M17) missed at 5.98 angstrom because 12 of the ligand's 29
    atoms lay outside the box: the pose could not be produced, however hard
    Vina searched.

    So the box is now built from the pocket's extent, which the detector
    reports, padded to leave room for the part of a ligand that sits in the
    mouth rather than the cavity.

    It is floored at 20 angstrom, the size of the cube it replaces, so a box
    may grow to cover a pocket but never shrink below what the pipeline used
    before. That floor is not cosmetic. FK506 in FKBP12 (1FKF) detects as a
    small pocket, and an 18 angstrom floor gave an 18x18x21 box holding 53 of
    the ligand's 57 atoms; at 20 the box is 20x20x21, holds all 57, and the
    top pose goes from 7.38 to 2.58 angstrom. One structure decided that
    number, so it is chosen as "no worse than before", not fitted.

    Be clear about what this is and is not worth. Redocking nine complexes
    with the ligand prepared identically, the cube and the extent box put the
    top pose within two angstrom equally often -- five of nine each -- and the
    six structures whose ligand already fitted inside the cube agree to within
    0.04 angstrom. The box earns its place by not excluding atoms, which it
    did in three of nine cases, and by what that costs in the worst ones:

        1FKF  FK506         9.32 -> 2.58    55/57 -> 57/57 atoms in the box
        1M17  erlotinib     7.72 -> 4.70    17/29 -> 26/29
        3PTB  benzamidine   0.62 -> 0.38     6/9  -> 9/9

    It is not a general accuracy improvement, and the counts above say so.

    Pockets detected before the extent was reported carry only a centre and a
    volume; for those the old cube is still built, so results committed under
    the previous version can be re-run.
    """
    center = binding_site.get("center", {})

    if isinstance(center, dict):
        cx = float(center.get("x", 0))
        cy = float(center.get("y", 0))
        cz = float(center.get("z", 0))
    elif isinstance(center, (list, tuple)) and len(center) >= 3:
        cx, cy, cz = float(center[0]), float(center[1]), float(center[2])
    else:
        raise ValueError(f"Invalid binding site center format: {center}")

    bounds = binding_site.get("bounds") or {}
    lower = bounds.get("min")
    upper = bounds.get("max")

    if (
        isinstance(lower, (list, tuple)) and len(lower) == 3
        and isinstance(upper, (list, tuple)) and len(upper) == 3
    ):
        lower = [float(v) for v in lower]
        upper = [float(v) for v in upper]
        centre = [(lo + hi) / 2.0 for lo, hi in zip(lower, upper)]
        sizes = [
            min(max((hi - lo) + 2 * BOX_PADDING, MIN_BOX_SIZE), MAX_BOX_SIZE)
            for lo, hi in zip(lower, upper)
        ]
        cx, cy, cz = centre
    else:
        volume = float(binding_site.get("volume", 500.0))
        side = volume ** (1.0 / 3.0)
        edge = min(max(side + 2 * BOX_PADDING, MIN_BOX_SIZE), MAX_BOX_SIZE)
        sizes = [edge, edge, edge]

    # Exhaustiveness is left at Vina's default and does not scale with the box.
    # The obvious thing is to raise it as the search volume grows, and it was
    # tried: redocking five complexes at 8 and at 32 moved the top pose by at
    # most 0.03 A and made two of the five slightly worse, for three to four
    # times the runtime. On this pipeline's boxes the limit is where the box
    # is, not how hard Vina looks inside it. The knob is still on DockingConfig
    # for anyone who wants to spend the time.

    return DockingConfig(
        center_x=cx,
        center_y=cy,
        center_z=cz,
        size_x=sizes[0],
        size_y=sizes[1],
        size_z=sizes[2],
    )


# ---------------------------------------------------------------------------
# PDBQT pose -> SDF conversion for 3Dmol.js visualization
# ---------------------------------------------------------------------------

def _pdbqt_pose_to_sdf(pdbqt_string: str, smiles: str) -> str:
    """Convert Vina output PDBQT pose to SDF using Meeko reverse mapping."""
    try:
        from meeko import PDBQTMolecule, RDKitMolCreate
        from rdkit import Chem

        pdbqt_mol = PDBQTMolecule(pdbqt_string, is_dlg=False, skip_typing=True)
        rdmols = RDKitMolCreate.from_pdbqt_mol(pdbqt_mol)

        if rdmols and len(rdmols) > 0:
            mol = rdmols[0]
            mol.SetProp("_Name", "docked_pose")
            return Chem.MolToMolBlock(mol)
    except Exception as e:
        logger.warning(f"PDBQT->SDF conversion failed: {e}")

    # Fallback: return PDBQT directly (3Dmol.js can parse PDBQT too)
    return pdbqt_string


# ---------------------------------------------------------------------------
# Single compound docking (runs in worker process)
# ---------------------------------------------------------------------------

def _dock_single_compound(
    receptor_pdbqt_path: str,
    ligand_pdbqt_string: str,
    config: dict,
    compound_name: str,
    compound_smiles: str,
    work_dir: str,
) -> dict:
    """Dock a single compound against the receptor. Runs in a worker process."""
    t0 = time.time()

    try:
        from vina import Vina

        # Write ligand PDBQT to file
        safe_name = compound_name.replace(" ", "_").replace("/", "_")[:50]
        lig_path = os.path.join(work_dir, f"{safe_name}_lig.pdbqt")
        with open(lig_path, "w") as f:
            f.write(ligand_pdbqt_string)

        # Initialize Vina. The seed is explicit: Vina treats 0 as "random",
        # so omitting it makes the result unreproducible.
        # cpu is pinned. Vina defaults to every core it can see, and this
        # function runs inside a process pool that is already using several —
        # four workers each claiming sixteen threads is sixty-four threads on
        # sixteen cores, which spends most of its time in the scheduler.
        v = Vina(
            sf_name="vina",
            seed=int(config.get("seed", DEFAULT_VINA_SEED)),
            cpu=int(config.get("cpu", VINA_THREADS_PER_WORKER)),
            verbosity=0,
        )
        v.set_receptor(receptor_pdbqt_path)
        v.set_ligand_from_file(lig_path)
        v.compute_vina_maps(
            center=[config["center_x"], config["center_y"], config["center_z"]],
            box_size=[config["size_x"], config["size_y"], config["size_z"]],
        )

        n_poses = int(config.get("n_poses", DEFAULT_N_POSES))
        energy_range = float(config.get("energy_range", DEFAULT_ENERGY_RANGE))

        v.dock(
            exhaustiveness=config.get("exhaustiveness", DEFAULT_EXHAUSTIVENESS),
            n_poses=n_poses,
        )

        # energy_range was carried in the config and written into the
        # provenance record, but never reached Vina. It is not an argument of
        # dock() in the Python bindings — it selects which of the docked poses
        # are returned — so it belongs here. energies() was also being called
        # with no arguments, which asks for nine poses whatever was docked.
        energies = v.energies(n_poses=n_poses, energy_range=energy_range)
        all_scores = [float(e[0]) for e in energies] if energies is not None else []
        best_score = all_scores[0] if all_scores else 0.0

        # Every pose, not only the best-scoring one. Redocking ten complexes
        # whose answer is known, the crystal pose of amprenavir in 1HPV came
        # back at 1.24 A — ranked tenth. Vina had found it; its scoring
        # function put nine others above it. Reporting only pose one discards
        # that, and the user has no way to see it.
        pose_pdbqt = v.poses(n_poses=n_poses, energy_range=energy_range)
        pose_blocks = [
            "MODEL" + chunk for chunk in pose_pdbqt.split("MODEL")[1:]
        ] or [pose_pdbqt]
        all_poses_sdf = [_pdbqt_pose_to_sdf(b, compound_smiles) for b in pose_blocks]
        pose_sdf = all_poses_sdf[0] if all_poses_sdf else ""

        elapsed = time.time() - t0
        return {
            "name": compound_name,
            "smiles": compound_smiles,
            "vina_score": round(best_score, 2),
            "all_scores": [round(s, 2) for s in all_scores],
            "pose_sdf": pose_sdf,
            "all_poses_sdf": all_poses_sdf,
            "status": "success",
            "error_message": "",
            "docking_time_seconds": round(elapsed, 1),
        }

    except Exception as e:
        elapsed = time.time() - t0
        logger.warning(f"Docking failed for {compound_name}: {e}")
        return {
            "name": compound_name,
            "smiles": compound_smiles,
            "vina_score": None,
            "all_scores": [],
            "pose_sdf": "",
            "all_poses_sdf": [],
            "status": "failed",
            "error_message": str(e),
            "docking_time_seconds": round(elapsed, 1),
        }


# ---------------------------------------------------------------------------
# Batch docking orchestrator
# ---------------------------------------------------------------------------

#: What this stage does on structures nobody chose. The nine complexes in
#: tests/test_docking_setup.py are the classic docking validation cases and
#: the top pose lands within 2 A on six of them; that figure describes those
#: nine, not the pipeline. Measured instead on 60 structures drawn by rule
#: from the 37,961 RCSB entries meeting stated criteria, with the 12 already
#: used here removed, the same production path places the top pose within 2 A
#: on 7 of the 36 that produced a pose at all.
#:
#: The record is tests/data/blind_redocking.json and the breakdown is in
#: tests/test_blind_generalisation.py. Reported with every docking result,
#: because a user deserves the number measured on structures like theirs
#: rather than the number measured on the examples.
BLIND_VALIDATION = {
    "benchmark": "60 structures sampled by rule from RCSB, none used in development",
    "attempted": 60,
    "produced_a_pose": 36,
    "top_pose_under_2A": 7,
    "best_pose_under_2A": 8,
    "median_top_pose_rmsd_angstrom": 13.7,
    "curated_nine_top_pose_under_2A": 6,
    "where_it_fails": (
        "Of 38 structures with a usable ligand, the box built from the "
        "top-ranked pocket covered the ligand in 17. In 16 no detected pocket "
        "covered it at all, and in 5 a pocket that did was ranked below one "
        "that did not. Where the box was right, 7 of 17 redocked under 2 A. "
        "So cavity detection is the larger limit and pose search the second; "
        "re-ranking the pockets found could reach at most 22 of 38."
    ),
    "read_this_as": (
        "A pose from this stage is a hypothesis to test, not a result. On a "
        "target resembling the curated nine it is far better than this "
        "number; on an arbitrary structure this is the number."
    ),
}


class VinaDockingEngine:
    """Orchestrates parallel batch docking with AutoDock Vina."""

    def __init__(self, max_workers: int = MAX_WORKERS):
        self.max_workers = max_workers

    def check_dependencies(self):
        """Check that all required dependencies are available."""
        missing = []
        if not VINA_AVAILABLE:
            missing.append("vina (pip install vina)")
        if not OPENBABEL_AVAILABLE:
            missing.append("openbabel (pip install openbabel-wheel)")
        if not MEEKO_AVAILABLE:
            missing.append("meeko (pip install meeko)")
        if missing:
            raise RuntimeError(
                f"Vina docking requires the following packages: {', '.join(missing)}. "
                "Install them or run the BioAPI service in Docker."
            )

    def dock_batch(
        self,
        pdb_content: str,
        binding_site: dict,
        compounds: List[Dict[str, Any]],
        max_compounds: int = 50,
        keep_hetero: Optional[Iterable[str]] = None,
        drop_hetero: Optional[Iterable[str]] = None,
    ) -> Dict[str, Any]:
        """
        Dock a batch of compounds against a protein binding site.

        Parameters
        ----------
        pdb_content : str
            Raw PDB file text.
        binding_site : dict
            Binding site with center, volume, nearby_residues, etc.
        compounds : list of dict
            Each dict must have 'name' and 'smiles' keys.
        max_compounds : int
            Maximum compounds to dock.
        keep_hetero, drop_hetero : list of str or None
            Hetero groups to retain or remove beyond the cofactor defaults.
            See :func:`strip_receptor_pdb`.

        Returns
        -------
        dict with top_compounds, compounds_docked, docking_failures, etc.
        """
        self.check_dependencies()
        t_start = time.time()

        # Truncation is a scientific decision, not a formatting one: whatever
        # falls past the cap is never docked and cannot appear in the results,
        # and the compounds kept are the ones that happened to come first in
        # the library or in the uploaded file. That is selection by file order.
        # It is recorded here and reported, so a run that only looked at part
        # of a library says so.
        submitted = len(compounds)
        compounds = compounds[:max_compounds]
        dropped = submitted - len(compounds)
        if dropped:
            logger.warning(
                "Docking only %d of %d compounds: %d were dropped by "
                "max_compounds=%d, in the order they arrived.",
                len(compounds), submitted, dropped, max_compounds,
            )
        logger.info(f"Starting Vina batch docking: {len(compounds)} compounds, {self.max_workers} workers")

        work_dir = tempfile.mkdtemp(prefix="vina_docking_")

        try:
            # Step 1: Prepare receptor (once for all compounds)
            logger.info("Preparing receptor PDBQT...")
            receptor_path, receptor_prep = prepare_receptor_pdbqt(
                pdb_content, work_dir, keep_hetero, drop_hetero
            )

            # Step 2: Compute docking box from binding site
            docking_config = compute_vina_box(binding_site)
            config_dict = {
                "center_x": docking_config.center_x,
                "center_y": docking_config.center_y,
                "center_z": docking_config.center_z,
                "size_x": docking_config.size_x,
                "size_y": docking_config.size_y,
                "size_z": docking_config.size_z,
                "exhaustiveness": docking_config.exhaustiveness,
                "n_poses": docking_config.n_poses,
                "energy_range": docking_config.energy_range,
                "seed": docking_config.seed,
                "cpu": VINA_THREADS_PER_WORKER,
            }
            logger.info(
                "Vina box: center=(%.1f, %.1f, %.1f), size=%.1f x %.1f x %.1f A, "
                "exhaustiveness=%d",
                docking_config.center_x, docking_config.center_y, docking_config.center_z,
                docking_config.size_x, docking_config.size_y, docking_config.size_z,
                docking_config.exhaustiveness,
            )

            # Step 3: Prepare all ligand PDBQTs
            logger.info("Preparing ligand PDBQTs...")
            prepared_ligands = []
            prep_failures = []
            for comp in compounds:
                name = comp.get("name", "unknown")
                smiles = comp.get("smiles", "")
                if not smiles:
                    prep_failures.append({"name": name, "error": "No SMILES provided"})
                    continue
                try:
                    pdbqt_str = prepare_ligand_pdbqt(smiles, name)
                    prepared_ligands.append({
                        "name": name,
                        "smiles": smiles,
                        "pdbqt": pdbqt_str,
                        "compound_data": comp,
                    })
                except Exception as e:
                    prep_failures.append({"name": name, "error": str(e)})
                    logger.warning(f"Ligand prep failed for {name}: {e}")

            validation_failures = [f for f in prep_failures if "too high" in f.get("error", "") or "Too many" in f.get("error", "")]
            logger.info(
                f"Ligand prep: {len(prepared_ligands)} ready, {len(prep_failures)} failed "
                f"({len(validation_failures)} filtered by validation)"
            )

            # Step 4: Parallel docking
            results = []
            executor = ProcessPoolExecutor(max_workers=self.max_workers)
            try:
                future_to_lig = {}
                for lig in prepared_ligands:
                    safe_name = lig["name"].replace(" ", "_").replace("/", "_")[:50]
                    comp_dir = os.path.join(work_dir, safe_name)
                    os.makedirs(comp_dir, exist_ok=True)

                    future = executor.submit(
                        _dock_single_compound,
                        receptor_path,
                        lig["pdbqt"],
                        config_dict,
                        lig["name"],
                        lig["smiles"],
                        comp_dir,
                    )
                    future_to_lig[future] = lig

                # as_completed yields a future only once it has finished, so
                # the per-future timeout that used to sit on result() could
                # never fire: a ligand that hung stalled the whole stage with
                # no bound. The timeout belongs on as_completed, which counts
                # from here and raises while futures are still outstanding.
                budget = DOCKING_TIMEOUT * max(len(prepared_ligands), 1)
                pending = set(future_to_lig)
                try:
                    completed = list(as_completed(future_to_lig, timeout=budget))
                except FuturesTimeoutError:
                    completed = [f for f in future_to_lig if f.done()]
                    logger.warning(
                        "Docking batch hit its %.0fs budget with %d of %d compounds "
                        "finished; the rest are reported as timed out.",
                        budget, len(completed), len(future_to_lig),
                    )
                    for f in set(future_to_lig) - set(completed):
                        f.cancel()

                for future in completed:
                    pending.discard(future)
                    lig = future_to_lig[future]
                    try:
                        result = future.result()
                        results.append((result, lig["compound_data"]))
                    except Exception as e:
                        logger.warning(f"Worker exception for {lig['name']}: {e}")
                        results.append((
                            {
                                "name": lig["name"],
                                "smiles": lig["smiles"],
                                "vina_score": None,
                                "all_scores": [],
                                "pose_sdf": "",
                                "all_poses_sdf": [],
                                "status": "timeout",
                                "error_message": str(e),
                                "docking_time_seconds": 0.0,
                            },
                            lig["compound_data"],
                        ))

                for future in pending:
                    lig = future_to_lig[future]
                    results.append((
                        {
                            "name": lig["name"],
                            "smiles": lig["smiles"],
                            "vina_score": None,
                            "all_scores": [],
                            "pose_sdf": "",
                            "all_poses_sdf": [],
                            "status": "timeout",
                            "error_message": (
                                f"Not finished within the batch budget of {budget:.0f}s."
                            ),
                            "docking_time_seconds": 0.0,
                        },
                        lig["compound_data"],
                    ))
            finally:
                # Not a `with` block, and not wait=True. The context manager
                # waits for every worker, which would undo the budget above:
                # the one compound that hung would hold the stage open exactly
                # as it did before. Queued work is cancelled; a worker already
                # inside Vina is left to finish on its own and its result is
                # discarded, because there is no way to interrupt it that does
                # not risk the pool.
                executor.shutdown(wait=False, cancel_futures=True)

            # Step 5: Sort by Vina score (more negative = better binding)
            successful = [(r, c) for r, c in results if r["status"] == "success"]
            successful.sort(key=lambda x: x[0]["vina_score"])  # ascending (most negative first)

            failed = [(r, c) for r, c in results if r["status"] != "success"]

            total_time = round(time.time() - t_start, 1)

            # Step 6: Deduplicate by SMILES — merge poses from duplicate entries
            # If the same compound (same SMILES) was docked multiple times,
            # keep the best score and aggregate all pose scores and SDF data.
            deduped = {}  # keyed by canonical SMILES
            for r, comp_data in successful:
                smi = r["smiles"]
                if smi in deduped:
                    existing = deduped[smi]
                    # Merge pose scores
                    existing["all_scores"].extend(r["all_scores"])
                    existing["all_poses_sdf"].extend(r.get("all_poses_sdf", []))
                    existing["docking_time_seconds"] += r["docking_time_seconds"]
                    # Keep the better (more negative) score
                    if r["vina_score"] < existing["vina_score"]:
                        existing["vina_score"] = r["vina_score"]
                        existing["pose_sdf"] = r["pose_sdf"]
                else:
                    deduped[smi] = {
                        **r,
                        "all_poses_sdf": list(r.get("all_poses_sdf", [])),
                        "compound_data": comp_data,
                    }

            # Sort deduplicated compounds by best Vina score
            deduped_list = sorted(deduped.values(), key=lambda x: x["vina_score"])

            # Build output in frontend-compatible format
            top_compounds = []
            for rank, entry in enumerate(deduped_list, 1):
                comp_data = entry["compound_data"]
                mw = comp_data.get("molecular_weight", 0)
                logp = comp_data.get("logp", comp_data.get("logP", 0))
                hbd = comp_data.get("hbd", 0)
                hba = comp_data.get("hba", 0)
                heavy_atoms = comp_data.get("heavy_atoms") or _heavy_atom_count(
                    entry["smiles"]
                )

                # Compute Lipinski Rule-of-5 violations from descriptors
                lipinski = 0
                if mw and mw > 500: lipinski += 1
                if logp and logp > 5: lipinski += 1
                if hbd and hbd > 5: lipinski += 1
                if hba and hba > 10: lipinski += 1

                # Pose order, not sorted and not deduplicated. The viewer
                # labels pose i with all_poses_scores[i], so the two lists have
                # to line up; sorting the scores and dropping ties put a
                # different pose's energy under every picture.
                all_scores = [round(s, 2) for s in entry["all_scores"]]

                top_compounds.append({
                    "name": entry["name"],
                    "smiles": entry["smiles"],
                    # `vina_score_kcal` is the single canonical name for a real
                    # binding free energy. The old `predicted_binding_affinity_kcal`
                    # alias was dropped: the screening pre-filter used the same key
                    # for a fabricated number, so consumers could not tell a Vina
                    # result from a heuristic one.
                    "vina_score_kcal": entry["vina_score"],
                    # Vina's score grows with the number of heavy atoms, so a
                    # table sorted by it is partly a table sorted by size: in
                    # this library venetoclax has 60 heavy atoms and metformin
                    # 9, and no scoring function will put the fragment first.
                    # Ligand efficiency is the standard correction — binding
                    # energy per heavy atom — and 0.3 kcal/mol/atom is the
                    # usual line for a tractable starting point.
                    "heavy_atoms": heavy_atoms,
                    "ligand_efficiency_kcal_per_heavy_atom": (
                        round(-entry["vina_score"] / heavy_atoms, 3)
                        if heavy_atoms else None
                    ),
                    "all_poses_scores": all_scores,
                    "all_poses_sdf": entry.get("all_poses_sdf", []),
                    # No 0-1 "score" here any more. It was -vina/12 clamped,
                    # produced for the front end, and it shared its key and its
                    # colour rule with the prefilter's dimensionless
                    # complementarity score — two different quantities in one
                    # column, where 0.7 meant -8.4 kcal/mol in one row and
                    # nothing of the kind in another. The energy and the energy
                    # per heavy atom are what this stage computes.
                    "pose_sdf": entry["pose_sdf"],
                    "has_pose": bool(entry["pose_sdf"]),
                    "docking_time_seconds": entry["docking_time_seconds"],
                    "rank": rank,
                    "status": entry["status"],
                    # Compound descriptors
                    "molecular_weight": mw,
                    "logP": logp,
                    "category": comp_data.get("category", "unknown"),
                    "lipinski_violations": lipinski,
                    "hbd": hbd,
                    "hba": hba,
                    "rotatable_bonds": comp_data.get("rotatable_bonds"),
                    "tpsa": comp_data.get("tpsa"),
                })

            binding_site_summary = {
                "center": binding_site.get("center"),
                "volume": binding_site.get("volume"),
                "druggability_score": binding_site.get("druggability_score"),
                "box_center": [
                    docking_config.center_x,
                    docking_config.center_y,
                    docking_config.center_z,
                ],
                "box_size": [docking_config.size_x, docking_config.size_y, docking_config.size_z],
                # Whether the box was fitted to the pocket or fell back to a
                # cube around its centre. The two are not the same search.
                "box_built_from": (
                    "pocket_extent" if binding_site.get("bounds") else "pocket_volume"
                ),
            }

            return {
                "status": "success",
                "method": "autodock_vina",
                # What was taken out of the receptor is part of the result, not
                # a detail of how it was computed: whether the pocket was empty
                # decides what the scores mean.
                "receptor_preparation": receptor_prep,
                "provenance": build_provenance(
                    method="autodock_vina",
                    parameters={
                        "receptor_waters_removed": receptor_prep["waters_removed"],
                        "receptor_hetero_removed": receptor_prep["hetero_groups_removed"],
                        "exhaustiveness": docking_config.exhaustiveness,
                        "n_poses": docking_config.n_poses,
                        "energy_range": docking_config.energy_range,
                        "box_center": [
                            docking_config.center_x,
                            docking_config.center_y,
                            docking_config.center_z,
                        ],
                        "box_size": [
                            docking_config.size_x,
                            docking_config.size_y,
                            docking_config.size_z,
                        ],
                        "box_built_from": binding_site_summary["box_built_from"],
                        "box_padding": BOX_PADDING,
                        "scoring_function": "vina",
                        "vina_threads_per_worker": VINA_THREADS_PER_WORKER,
                        "conformers_generated": NUM_CONFORMERS,
                        "conformer_seed": 42,
                        "ligand_ionisation": "neutral",
                        "force_field": "MMFF94",
                        "max_compounds": max_compounds,
                        # Which hetero groups stayed in the receptor. A run
                        # that kept a heme and one that did not are different
                        # experiments and must not share a provenance hash.
                        "cofactors_kept": receptor_prep.get("cofactors_kept", {}),
                        "cofactor_policy": receptor_prep.get("cofactor_policy", {}),
                    },
                    inputs={
                        # Both the file as supplied and the receptor actually
                        # docked against: the second is what produced the
                        # scores, and the two differ by everything stripped.
                        "receptor_pdb_as_supplied": hash_text(pdb_content),
                        # The same keep-list the receptor was built with, so
                        # this hash is of what Vina actually saw and not of a
                        # differently stripped structure.
                        "receptor_pdb_docked": hash_text(
                            strip_receptor_pdb(pdb_content, keep_hetero, drop_hetero)[0]
                        ),
                        "compounds": hash_text(
                            "\n".join(sorted(c.get("smiles", "") for c in compounds))
                        ),
                    },
                    seed=docking_config.seed,
                    # Vina's search is seeded, but it runs multi-threaded and
                    # the order in which threads report can still perturb the
                    # final ranking of near-degenerate poses. Reproducible to
                    # within scoring noise, not bit-for-bit.
                    is_deterministic=False,
                    notes=(
                        "Seeded Monte-Carlo search. Repeat runs reproduce scores to "
                        "within Vina's scoring noise; exact bitwise equality is not "
                        "guaranteed under multi-threaded execution."
                    ),
                ),
                "top_compounds": top_compounds,
                "compounds_screened": len(compounds),
                "compounds_submitted": submitted,
                # How many never reached Vina because of max_compounds, and
                # how they were chosen. Zero is the answer worth having.
                "compounds_dropped_by_limit": dropped,
                "compound_selection": (
                    "all submitted compounds were docked" if not dropped else
                    f"the first {len(compounds)} of {submitted} compounds, in the "
                    f"order supplied; {dropped} were never docked. Order is the "
                    f"library's or the uploaded file's, not a ranking."
                ),
                "compounds_docked": len(successful),
                # What this stage is measured to do on structures nobody
                # picked. Carried with the result so a stored run records the
                # accuracy claimed at the time it was made.
                "validation": dict(BLIND_VALIDATION),
                "hits_found": len([
                    c for c in top_compounds
                    if c["vina_score_kcal"] <= HIT_SCORE_KCAL
                    and (c["ligand_efficiency_kcal_per_heavy_atom"] or 0)
                    >= HIT_LIGAND_EFFICIENCY
                ]),
                "hits_definition": (
                    f"Vina score at most {HIT_SCORE_KCAL} kcal/mol and ligand "
                    f"efficiency at least {HIT_LIGAND_EFFICIENCY} kcal/mol per "
                    "heavy atom. Both conditions, because the score alone "
                    "rewards size: a large molecule clears -6 kcal/mol by "
                    "filling the box, not by fitting it. Neither is a "
                    "prediction of activity."
                ),
                "docking_failures": len(failed) + len(prep_failures),
                "failure_details": [r for r, _ in failed] + prep_failures,
                "binding_site_used": binding_site_summary,
                "total_docking_time_seconds": total_time,
                "exhaustiveness": docking_config.exhaustiveness,
                "scoring_components": ["vina_score"],
                "ligand_preparation": {
                    "steps": [
                        "Molecule standardization (salt removal, charge normalization)",
                        "Tautomer canonicalization",
                        "Neutral ionisation state (measured: ionising the ligand did not improve redocking)",
                        "Multi-conformer generation (5 conformers, MMFF94 minimization)",
                        "Best conformer selection by lowest energy",
                    ],
                    "ligand_ionisation": "neutral",
                    "conformers_generated": NUM_CONFORMERS,
                    "force_field": "MMFF94",
                    "max_iterations": MMFF_MAX_ITERS,
                    "validation_thresholds": {
                        "max_mw": MAX_MW_FOR_DOCKING,
                        "max_heavy_atoms": MAX_HEAVY_ATOMS,
                        "max_rotatable_bonds": MAX_ROTATABLE_BONDS,
                    },
                    "compounds_passed_validation": len(prepared_ligands),
                    "compounds_failed_validation": len(validation_failures),
                    "compounds_failed_prep": len(prep_failures) - len(validation_failures),
                },
            }

        finally:
            try:
                shutil.rmtree(work_dir)
            except Exception:
                pass

# ---------------------------------------------------------------------------
# Singleton access
# ---------------------------------------------------------------------------

_docking_engine: Optional[VinaDockingEngine] = None


def get_docking_engine() -> VinaDockingEngine:
    global _docking_engine
    if _docking_engine is None:
        _docking_engine = VinaDockingEngine()
    return _docking_engine
