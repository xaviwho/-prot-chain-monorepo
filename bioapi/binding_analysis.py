import logging
import requests
import tempfile
import os
import numpy as np
from Bio import PDB
from Bio.PDB import PDBParser
from typing import Dict, Any, List, Optional
from scipy.spatial import cKDTree

import cofactors

logger = logging.getLogger(__name__)

#: Retained so existing provenance records keep the same field. Detection no
#: longer draws random numbers: the lattice is regular and no subsampling is
#: done, so a run is a function of the structure alone.
DETECTION_SEED = 42

#: Lattice spacing. Widened only if the grid would not fit in MAX_GRID_POINTS.
GRID_SPACING = 1.0
MAX_GRID_POINTS = 8_000_000
BOX_PADDING = 5.0

#: A grid point counts as inside the protein if it falls within this of a
#: heavy atom. Calibrated on the twelve holo structures in
#: tests/test_binding_sites.py: at the van der Waals radius alone (1.7-2.0 A)
#: the pockets stay connected to the surrounding solvent and merge into one
#: region per protein, and at van der Waals plus a full water probe (3.1 A)
#: narrow pockets erode to nothing — four of the twelve returned no pocket at
#: all. 2.4 A separates pockets without closing them.
OCCUPANCY_RADIUS = 2.4

#: The seven axes scanned for protein-solvent-protein events: three Cartesian
#: and four cube diagonals. A free point enclosed along at least PSP_MIN_AXES
#: of them is a pocket point. Five of seven is LIGSITE's threshold, and it
#: measured better here than four: 9 of 12 top-ranked against 7.
PSP_DIRECTIONS = (
    (1, 0, 0), (0, 1, 0), (0, 0, 1),
    (1, 1, 1), (1, 1, -1), (1, -1, 1), (1, -1, -1),
)
PSP_MIN_AXES = 5

#: A pocket smaller than this cannot hold a drug-sized molecule.
MIN_POCKET_VOLUME = 100.0

#: Residues with a heavy atom this close to any pocket point line the pocket.
LINING_RADIUS = 5.0

#: Reported pockets, largest first. A protein has a handful worth examining.
MAX_REPORTED_SITES = 10


def _is_receptor_residue(residue, keep_hetero=frozenset()) -> bool:
    """Part of the thing a ligand binds to. Water and ligands are not.

    A cofactor is. Burial is what this function feeds, and a heme occupies
    space exactly as the protein does: counting it as empty makes the pocket
    swallow the cofactor's volume and puts the centre in the wrong place. On
    2CPP the top-ranked pocket falls from 1561 to 839 A^3 once the heme is
    treated as receptor, because half of what was being called cavity was the
    heme itself.

    ``keep_hetero`` is the same set receptor preparation uses, so detection
    and docking see one structure rather than two.
    """
    resname = residue.get_resname().strip().upper()
    if resname in ("HOH", "WAT", "DOD") and resname not in keep_hetero:
        return False
    if PDB.is_aa(residue):
        return True
    return resname in keep_hetero


def _is_amino_acid(residue) -> bool:
    """Backwards-compatible name: the receptor test with no cofactors kept."""
    return _is_receptor_residue(residue)


def _shift(mask: np.ndarray, offset) -> np.ndarray:
    """``result[i] = mask[i + offset]``, with zeros shifted in at the edges."""
    out = np.zeros_like(mask)
    src = [slice(None)] * 3
    dst = [slice(None)] * 3
    for axis, step in enumerate(offset):
        if step > 0:
            src[axis] = slice(step, None)
            dst[axis] = slice(None, -step)
        elif step < 0:
            src[axis] = slice(None, step)
            dst[axis] = slice(-step, None)
    out[tuple(dst)] = mask[tuple(src)]
    return out


def _protein_lies_along(occupied: np.ndarray, direction) -> np.ndarray:
    """
    True at every point that has protein somewhere along ``direction``.

    Computed by doubling the shift each round, so a grid 256 points across
    needs eight passes rather than 256.
    """
    reach = _shift(occupied, direction)
    step = 1
    span = max(occupied.shape)
    while step < span:
        reach |= _shift(reach, tuple(c * step for c in direction))
        step *= 2
    return reach


class RealBindingSiteDetection:
    def __init__(self):
        self.parser = PDBParser(QUIET=True)
        self._rng = np.random.default_rng(seed=DETECTION_SEED)
        # Grid settings chosen by the most recent detection run, for
        # provenance. Read immediately after detect_binding_sites returns.
        self._last_grid_params: Dict[str, Any] = {}

    def detect_binding_sites(
        self,
        pdb_id: str,
        structure_data: Optional[str] = None,
        keep_hetero: Optional[List[str]] = None,
        drop_hetero: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        """Detect binding sites using real geometric cavity detection.

        ``keep_hetero`` and ``drop_hetero`` select which hetero groups count
        as part of the receptor, exactly as in
        ``molecular_docking.strip_receptor_pdb``. Pass the same values to both
        or the box will be built for a structure that was not docked.
        """
        try:
            # Reseed per call. This object is a module-level singleton, so a
            # generator seeded only in __init__ keeps advancing its state
            # across requests: the same protein analysed twice in one process
            # drew different random grids and returned different cavities.
            # Seeding once per detection makes the result a function of the
            # input alone.
            self._rng = np.random.default_rng(seed=DETECTION_SEED)

            if structure_data:
                structure = self._parse_structure_data(structure_data, pdb_id)
            else:
                structure = self._download_and_parse_pdb(pdb_id)
            
            if not structure:
                return []
                
            # Perform real geometric cavity detection
            # Resolved here so detection and receptor preparation agree on
            # what counts as protein.
            keep_set, _ = cofactors.resolve_keep_set(keep_hetero, drop_hetero)
            binding_sites = self._geometric_cavity_detection(
                structure, pdb_id, keep_set
            )
            return binding_sites
            
        except Exception as e:
            logger.error(f"Binding site detection error for {pdb_id}: {str(e)}")
            return []
    
    def _download_and_parse_pdb(self, pdb_id: str):
        """Download PDB file and parse structure"""
        try:
            pdb_url = f"https://files.rcsb.org/download/{pdb_id.upper()}.pdb"
            response = requests.get(pdb_url, timeout=30)
            
            if response.status_code != 200:
                return None
            
            with tempfile.NamedTemporaryFile(mode='w', suffix='.pdb', delete=False) as temp_file:
                temp_file.write(response.text)
                temp_file_path = temp_file.name
            
            structure = self.parser.get_structure(pdb_id, temp_file_path)
            os.unlink(temp_file_path)
            
            return structure
            
        except Exception as e:
            logger.error(f"PDB download error: {str(e)}")
            return None
    
    def _parse_structure_data(self, structure_data: str, pdb_id: str):
        """Parse structure from provided data"""
        try:
            with tempfile.NamedTemporaryFile(mode='w', suffix='.pdb', delete=False) as temp_file:
                temp_file.write(structure_data)
                temp_file_path = temp_file.name
            
            structure = self.parser.get_structure(pdb_id, temp_file_path)
            os.unlink(temp_file_path)
            
            return structure
            
        except Exception as e:
            logger.error(f"Structure parsing error: {str(e)}")
            return None
    
    def _geometric_cavity_detection(
        self, structure, pdb_id: str, keep_set=frozenset()
    ) -> List[Dict[str, Any]]:
        """
        Find pockets by burial, using the LIGSITE protein-solvent-protein scan
        (Hendlich 1997; Huang & Schroeder 2006).

        What this replaced selected every grid point between 2.5 and 8.0 A of
        the protein. That is the solvent shell, not a set of cavities: on
        trypsin it came to 51,108 A^3, almost twice the protein's own volume,
        with 55% of it further than 5 A from any atom — open solvent. Clustered
        and ranked, it produced 22 to 89 "binding sites" per protein, each
        lined by two to five residues, and on six holo structures the
        top-ranked site was 18 to 51 A from the ligand the protein was
        crystallised with. Never once the real site. Virtual screening takes
        site one and boxes the docking around it.

        Burial is the property that distinguishes a pocket from a dent. A free
        point is counted as enclosed along an axis when protein lies on both
        sides of it; a point inside a pocket is enclosed along most axes, a
        point on an open surface along few. Seven axes are scanned — three
        Cartesian and four cube diagonals — and a point needs five of them.

        The scan is a regular lattice with no sampling, so the result is a
        function of the structure alone.
        """
        try:
            model = list(structure)[0]
            chains = list(model)

            protein_coords = []
            atom_info = []

            for chain in chains:
                for residue in chain:
                    if _is_receptor_residue(residue, keep_set):
                        for atom in residue:
                            if atom.element.strip().upper() in ("H", "D"):
                                continue
                            protein_coords.append(atom.get_coord())
                            atom_info.append({
                                'chain': chain.id,
                                'residue': residue.get_id()[1],
                                'resname': residue.get_resname(),
                                'atom': atom.get_name()
                            })

            if len(protein_coords) == 0:
                return []

            protein_coords = np.array(protein_coords)

            # Spacing is widened only if the lattice would not fit in memory.
            # It is recorded, because volume scales with its cube.
            spacing = GRID_SPACING
            min_coords = np.min(protein_coords, axis=0) - BOX_PADDING
            max_coords = np.max(protein_coords, axis=0) + BOX_PADDING

            while True:
                shape = np.ceil((max_coords - min_coords) / spacing).astype(int) + 1
                if int(np.prod(shape)) <= MAX_GRID_POINTS or spacing >= 2.0:
                    break
                spacing += 0.25

            axes = [min_coords[i] + np.arange(shape[i]) * spacing for i in range(3)]
            grid = np.stack(np.meshgrid(*axes, indexing='ij'), axis=-1)
            flat = grid.reshape(-1, 3)

            logger.info(
                f"LIGSITE grid for {pdb_id}: {shape.tolist()} at {spacing:.2f} A "
                f"({len(flat)} points, {len(protein_coords)} atoms)"
            )

            # A point is inside the protein if it lies within a heavy atom's
            # van der Waals radius plus a water probe: no ligand atom could
            # sit there.
            tree = cKDTree(protein_coords)
            nearest, _ = tree.query(flat, workers=-1)
            occupied = (nearest < OCCUPANCY_RADIUS).reshape(shape)
            free = ~occupied

            psp = np.zeros(shape, dtype=np.uint8)
            for direction in PSP_DIRECTIONS:
                forward = _protein_lies_along(occupied, direction)
                backward = _protein_lies_along(occupied, tuple(-c for c in direction))
                psp += (forward & backward).astype(np.uint8)

            pocket_mask = free & (psp >= PSP_MIN_AXES)

            self._last_grid_params = {
                "algorithm": "ligsite_psp",
                "num_atoms": int(len(protein_coords)),
                "grid_spacing_angstrom": float(spacing),
                "grid_shape": [int(n) for n in shape],
                "points_used": int(flat.shape[0]),
                "point_volume_angstrom3": float(spacing ** 3),
                "box_padding_angstrom": float(BOX_PADDING),
                "occupancy_radius_angstrom": float(OCCUPANCY_RADIUS),
                "psp_axes": len(PSP_DIRECTIONS),
                "psp_min_axes": PSP_MIN_AXES,
                "sampling_mode": "regular_lattice",
            }

            if not pocket_mask.any():
                logger.info(f"No buried pockets found for {pdb_id}")
                return []

            binding_sites = self._describe_pockets(
                pocket_mask, psp, grid, spacing, protein_coords, atom_info
            )

            logger.info(f"Detected {len(binding_sites)} pockets for {pdb_id}")
            return binding_sites

        except Exception as e:
            logger.error(f"Cavity detection error: {str(e)}")
            return []

    def _describe_pockets(
        self,
        pocket_mask: np.ndarray,
        psp: np.ndarray,
        grid: np.ndarray,
        spacing: float,
        protein_coords: np.ndarray,
        atom_info: List[Dict],
    ) -> List[Dict[str, Any]]:
        """
        Turn connected regions of pocket points into described sites.

        Regions come from 26-connected labelling of the lattice, so each one is
        a contiguous void and every point belongs to exactly one. The previous
        code clustered a subsample of points by average linkage at a 6 A
        threshold and then merged the results by centre distance, which could
        both split one cavity and join two that never touch.
        """
        from scipy import ndimage

        labels, n_labels = ndimage.label(pocket_mask, structure=np.ones((3, 3, 3)))
        point_volume = spacing ** 3

        sites = []
        for label in range(1, n_labels + 1):
            selection = labels == label
            n_points = int(selection.sum())
            volume = n_points * point_volume

            if volume < MIN_POCKET_VOLUME:
                continue

            points = grid[selection]
            center = points.mean(axis=0)
            lower = points.min(axis=0)
            upper = points.max(axis=0)

            # Mean burial over the pocket, 0 to 1. Reported as the pocket's
            # own property rather than re-derived from twelve rays cast from
            # its centre, which is what enclosure_score used to be.
            enclosure = float(psp[selection].mean()) / len(PSP_DIRECTIONS)

            nearby_residues = self._lining_residues(points, protein_coords, atom_info)
            hydrophobicity = self._calculate_hydrophobicity(nearby_residues)
            druggability = self._calculate_druggability_score(
                volume, nearby_residues, enclosure
            )

            sites.append({
                "site_id": 0,
                "center": {
                    "x": float(center[0]),
                    "y": float(center[1]),
                    "z": float(center[2]),
                },
                "volume": round(volume, 1),
                # The extent of the pocket, not just where its middle is. A
                # docking box built from a centre and a nominal size can cut a
                # groove in half; one built from these cannot. See
                # molecular_docking.compute_vina_box, which is what this is
                # for.
                #
                # Centring the box on the pocket's most buried point was the
                # other candidate and it was much worse: on trypsin and on
                # CDK2 it put the box 19 angstrom from the ligand, because the
                # deepest point of a large pocket need not be in the part a
                # ligand occupies.
                "bounds": {
                    "min": [float(v) for v in lower],
                    "max": [float(v) for v in upper],
                },
                "druggability_score": round(druggability, 3),
                "hydrophobicity": round(hydrophobicity, 3),
                "nearby_residues": nearby_residues,
                "cavity_points": n_points,
                "enclosure_score": round(enclosure, 3),
                "surface_accessibility": self._calculate_surface_accessibility(
                    center, protein_coords
                ),
            })

        # Ranked by volume, which is LIGSITE's own criterion and the one its
        # published hit rates were measured with. The druggability heuristic
        # is reported alongside, not used to order: it is a weighted sum of
        # cutoffs, and it returned the same 0.840 for most sites, so ordering
        # by it was in practice ordering by cluster index.
        sites.sort(key=lambda s: s["volume"], reverse=True)
        sites = sites[:MAX_REPORTED_SITES]

        for idx, site in enumerate(sites):
            site["site_id"] = idx + 1

        return sites

    def _lining_residues(
        self,
        pocket_points: np.ndarray,
        protein_coords: np.ndarray,
        atom_info: List[Dict],
    ) -> List[Dict[str, Any]]:
        """
        Residues with a heavy atom within LINING_RADIUS of any pocket point.

        This used to measure from the pocket's centre only, so a pocket wider
        than the radius reported just the residues near its middle and missed
        the ones lining its ends — which is why sites came back with two or
        three residues where a real pocket has fifteen to thirty.
        """
        try:
            tree = cKDTree(pocket_points)
            distances, _ = tree.query(protein_coords, workers=-1)
            close = np.where(distances <= LINING_RADIUS)[0]

            residues: Dict[str, Dict[str, Any]] = {}
            for idx in close:
                atom = atom_info[idx]
                key = f"{atom['chain']}_{atom['residue']}_{atom['resname']}"
                distance = float(distances[idx])
                if key not in residues or distance < residues[key]["distance"]:
                    residues[key] = {
                        "chain": atom['chain'],
                        "residue_number": atom['residue'],
                        "residue_name": atom['resname'],
                        "distance": distance,
                    }

            lining = list(residues.values())
            lining.sort(key=lambda r: r["distance"])
            return lining

        except Exception as e:
            logger.error(f"Lining residue error: {str(e)}")
            return []

    def _calculate_druggability_score(
        self, volume: float, nearby_residues: List[Dict], enclosure: float
    ) -> float:
        """
        A weighted sum of cutoffs over pocket size, lining composition and
        burial. A triage heuristic, not a trained model: it has never been
        fitted to measured druggability, and it is reported beside the pockets
        rather than used to rank them.
        """
        try:
            
            # Optimal binding site volume is 300-1000 Ų (Lipinski-like)
            if volume < 200:
                size_score = 0.1  # Too small for drug binding
            elif volume > 1500:
                size_score = 0.3  # Too large, likely not specific
            elif 300 <= volume <= 800:
                size_score = 1.0  # Optimal size
            else:
                size_score = 0.7  # Acceptable size
            
            # Enhanced hydrophobicity analysis
            hydrophobic_residues = ['ALA', 'VAL', 'LEU', 'ILE', 'PHE', 'TRP', 'MET', 'PRO']
            polar_residues = ['SER', 'THR', 'ASN', 'GLN', 'TYR']
            charged_residues = ['ARG', 'LYS', 'ASP', 'GLU', 'HIS']
            
            if not nearby_residues:
                return 0.1
            
            hydrophobic_count = sum(1 for res in nearby_residues if res['residue_name'] in hydrophobic_residues)
            polar_count = sum(1 for res in nearby_residues if res['residue_name'] in polar_residues)
            charged_count = sum(1 for res in nearby_residues if res['residue_name'] in charged_residues)
            
            total_residues = len(nearby_residues)
            hydrophobic_ratio = hydrophobic_count / total_residues
            polar_ratio = polar_count / total_residues
            charged_ratio = charged_count / total_residues
            
            # Optimal binding sites have balanced hydrophobic/polar character
            if 0.3 <= hydrophobic_ratio <= 0.7 and polar_ratio >= 0.2:
                composition_score = 1.0  # Balanced composition
            elif hydrophobic_ratio > 0.8:
                composition_score = 0.4  # Too hydrophobic
            elif hydrophobic_ratio < 0.2:
                composition_score = 0.3  # Too polar
            else:
                composition_score = 0.6  # Acceptable
            
            # Penalty for too many charged residues (reduces selectivity)
            if charged_ratio > 0.4:
                composition_score *= 0.7
            
            # Burial, straight from the pocket scan. This used to be inferred
            # from how many residues sat near the pocket centre, which scored
            # a well-formed pocket lined by thirty residues as "too exposed"
            # while rewarding a blob in solvent with five neighbours.
            depth_score = enclosure

            final_score = (size_score * 0.4 + composition_score * 0.3 + depth_score * 0.3)
            
            return min(final_score, 1.0)
            
        except Exception as e:
            logger.error(f"Druggability calculation error: {str(e)}")
            return 0.1
    
    def _calculate_hydrophobicity(self, nearby_residues: List[Dict]) -> float:
        """Calculate hydrophobicity score"""
        try:
            if not nearby_residues:
                return 0.0
            
            hydrophobic_residues = ['ALA', 'VAL', 'LEU', 'ILE', 'PHE', 'TRP', 'MET', 'PRO']
            hydrophobic_count = sum(1 for res in nearby_residues if res['residue_name'] in hydrophobic_residues)
            
            return hydrophobic_count / len(nearby_residues)
            
        except Exception as e:
            logger.error(f"Hydrophobicity calculation error: {e}")
            return 0.0
    
    def _calculate_surface_accessibility(self, center: np.ndarray, protein_coords: np.ndarray) -> float:
        """Calculate surface accessibility score based on distance to protein surface"""
        try:
            # Find distances to all protein atoms
            distances = np.linalg.norm(protein_coords - center, axis=1)
            min_distance = np.min(distances)
            
            # Surface accessibility based on minimum distance to protein atoms
            # Deeper pockets (further from surface) have lower accessibility
            if min_distance < 2.0:
                return 0.1  # Very buried
            elif min_distance < 4.0:
                return 0.3  # Moderately buried
            elif min_distance < 6.0:
                return 0.6  # Accessible
            else:
                return 0.9  # Highly accessible
                
        except Exception as e:
            logger.error(f"Surface accessibility calculation error: {e}")
            return 0.5
