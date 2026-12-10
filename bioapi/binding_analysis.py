import logging
import requests
import tempfile
import os
import numpy as np
from Bio import PDB
from Bio.PDB import PDBParser
from typing import Dict, Any, List, Optional
from scipy.spatial.distance import cdist

logger = logging.getLogger(__name__)

#: Seed for the stochastic paths of cavity detection — Monte-Carlo grid
#: sampling on large proteins, and cavity-point subsampling. Fixed so a
#: detection run can be reproduced.
DETECTION_SEED = 42


class RealBindingSiteDetection:
    def __init__(self):
        self.parser = PDBParser(QUIET=True)
        self._rng = np.random.default_rng(seed=DETECTION_SEED)
        # Grid settings chosen by the most recent detection run, for
        # provenance. Read immediately after detect_binding_sites returns.
        self._last_grid_params: Dict[str, Any] = {}

    def detect_binding_sites(self, pdb_id: str, structure_data: Optional[str] = None) -> List[Dict[str, Any]]:
        """Detect binding sites using real geometric cavity detection"""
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
            binding_sites = self._geometric_cavity_detection(structure, pdb_id)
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
    
    def _geometric_cavity_detection(self, structure, pdb_id: str) -> List[Dict[str, Any]]:
        """Perform real geometric cavity detection algorithm"""
        try:
            model = list(structure)[0]  # Use first model
            chains = list(model)
            
            # Extract all heavy atom coordinates
            protein_coords = []
            atom_info = []
            
            for chain in chains:
                for residue in chain:
                    if PDB.is_aa(residue):
                        for atom in residue:
                            if atom.element != 'H':  # Skip hydrogens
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
            
            # Adaptive grid spacing based on protein size
            num_atoms = len(protein_coords)
            if num_atoms > 5000:
                grid_spacing = 2.0  # Larger spacing for big proteins
                max_grid_points = 20000  # Limit grid points
            else:
                grid_spacing = 1.5
                max_grid_points = 50000
            
            logger.info(f"Using grid spacing {grid_spacing}Å for {num_atoms} atoms")
            
            # Create 3D grid around protein
            min_coords = np.min(protein_coords, axis=0) - 5.0
            max_coords = np.max(protein_coords, axis=0) + 5.0
            
            # Generate grid points
            x_points = np.arange(min_coords[0], max_coords[0], grid_spacing)
            y_points = np.arange(min_coords[1], max_coords[1], grid_spacing)
            z_points = np.arange(min_coords[2], max_coords[2], grid_spacing)
            
            total_grid_points = len(x_points) * len(y_points) * len(z_points)
            
            # Volume represented by each probe point. This must follow however the
            # points were produced, otherwise cavity volumes are systematically
            # wrong (and they feed the docking box and the druggability cutoffs).
            if total_grid_points > max_grid_points:
                # Use random sampling for very large grids
                logger.info(f"Large grid detected ({total_grid_points} points), using random sampling")
                grid_points = np.column_stack([
                    self._rng.uniform(min_coords[0], max_coords[0], size=max_grid_points),
                    self._rng.uniform(min_coords[1], max_coords[1], size=max_grid_points),
                    self._rng.uniform(min_coords[2], max_coords[2], size=max_grid_points),
                ])
                # Monte-Carlo sampling: each point represents an equal share of the
                # bounding box, not a grid cell.
                box_volume = float(np.prod(max_coords - min_coords))
                point_volume = box_volume / float(max_grid_points)
            else:
                # Generate full grid
                xx, yy, zz = np.meshgrid(x_points, y_points, z_points)
                grid_points = np.column_stack([xx.ravel(), yy.ravel(), zz.ravel()])
                # Regular lattice: one cubic cell per point.
                point_volume = grid_spacing ** 3

            # Record what this run actually used, for the provenance record.
            # Grid spacing and the sampling mode are chosen from protein size
            # rather than passed in, so they are not visible to the caller
            # otherwise — and they change the reported cavity volumes.
            self._last_grid_params = {
                "num_atoms": int(num_atoms),
                "grid_spacing_angstrom": float(grid_spacing),
                "max_grid_points": int(max_grid_points),
                "sampling_mode": (
                    "monte_carlo" if total_grid_points > max_grid_points else "regular_lattice"
                ),
                "points_used": int(len(grid_points)),
                "point_volume_angstrom3": float(point_volume),
                "box_padding_angstrom": 5.0,
            }

            logger.info(f"Generated {len(grid_points)} grid points")
            
            # Find cavity points (points not too close to protein atoms)
            min_distance = 2.5  # Minimum distance from protein atoms
            max_distance = 8.0   # Maximum distance (to stay near protein surface)
            
            # Calculate distances in chunks to manage memory
            chunk_size = 10000
            cavity_points = []
            
            for i in range(0, len(grid_points), chunk_size):
                chunk = grid_points[i:i+chunk_size]
                distances = cdist(chunk, protein_coords)
                min_distances = np.min(distances, axis=1)
                
                # Points that are in the cavity range
                valid_mask = (min_distances >= min_distance) & (min_distances <= max_distance)
                cavity_points.extend(chunk[valid_mask])
            
            cavity_points = np.array(cavity_points)
            logger.info(f"Found {len(cavity_points)} cavity points")
            
            if len(cavity_points) == 0:
                return []
            
            # Cluster cavity points into binding sites
            binding_sites = self._cluster_cavity_points(
                cavity_points, protein_coords, atom_info, point_volume
            )
            
            logger.info(f"Detected {len(binding_sites)} binding sites for {pdb_id}")
            return binding_sites
            
        except Exception as e:
            logger.error(f"Geometric cavity detection error: {str(e)}")
            return []
    
    def _cluster_cavity_points(self, cavity_points: np.ndarray, protein_coords: np.ndarray, atom_info: List[Dict], point_volume: float) -> List[Dict[str, Any]]:
        """Cluster cavity points into distinct binding sites using hierarchical clustering"""
        try:
            if len(cavity_points) == 0:
                return []

            from scipy.cluster.hierarchy import fcluster, linkage

            # For very large cavity point sets, use subsampling
            if len(cavity_points) > 8000:
                logger.info(f"Large cavity point set ({len(cavity_points)}), subsampling to 5000")
                # Each retained point now stands for several discarded ones, so
                # scale its volume up by the subsampling factor.
                point_volume = point_volume * (len(cavity_points) / 5000.0)
                indices = self._rng.choice(len(cavity_points), 5000, replace=False)
                cavity_points = cavity_points[indices]

            # Use hierarchical clustering for proper pocket separation
            # Distance threshold 6Å: points within this distance belong to same pocket
            linkage_matrix = linkage(cavity_points, method='average', metric='euclidean')
            cluster_labels = fcluster(linkage_matrix, t=6.0, criterion='distance')

            unique_labels = np.unique(cluster_labels)

            # Protein size-aware minimum cluster size (larger = stricter filtering)
            num_atoms = len(protein_coords)
            if num_atoms < 1000:
                min_cluster_size = 8
            elif num_atoms < 3000:
                min_cluster_size = 12
            else:
                min_cluster_size = 20

            clusters = []
            for label in unique_labels:
                mask = cluster_labels == label
                cluster_pts = cavity_points[mask]
                if len(cluster_pts) >= min_cluster_size:
                    clusters.append(cluster_pts)

            logger.info(f"Found {len(clusters)} cavity clusters (from {len(unique_labels)} raw)")

            # Convert clusters to binding site descriptions
            binding_sites = []
            for i, cluster in enumerate(clusters):
                center = np.mean(cluster, axis=0)
                # KNOWN LIMITATION: this counts only points that survived
                # clustering. Points in sub-threshold fragments are dropped, so
                # the volume is a lower bound on the true cavity volume -- the
                # shortfall grows at coarse grid spacing and under Monte-Carlo
                # sampling (measured: ~0% at 1.5 A, ~20% at 2.0 A, ~45% sampled
                # on an isolated synthetic cavity). Compare volumes only between
                # pockets detected in the same run.
                volume = len(cluster) * point_volume  # ų

                nearby_residues = self._find_nearby_residues(center, protein_coords, atom_info, radius=6.0)
                druggability = self._calculate_druggability_score(cluster, nearby_residues, point_volume)
                hydrophobicity = self._calculate_hydrophobicity(nearby_residues)
                enclosure = self._calculate_enclosure(cluster, protein_coords)

                binding_sites.append({
                    "site_id": i + 1,
                    "center": {
                        "x": float(center[0]),
                        "y": float(center[1]),
                        "z": float(center[2])
                    },
                    "volume": round(volume, 1),
                    "druggability_score": round(druggability, 3),
                    "hydrophobicity": round(hydrophobicity, 3),
                    "nearby_residues": nearby_residues,
                    "cavity_points": len(cluster),
                    "enclosure_score": round(enclosure, 3),
                    "surface_accessibility": self._calculate_surface_accessibility(center, protein_coords)
                })

            # Sort by druggability score (best first)
            binding_sites.sort(key=lambda x: x['druggability_score'], reverse=True)

            merged = self._merge_and_filter_sites(binding_sites)
            logger.info(f"Final binding sites after filtering/merging: {len(merged)}")
            return merged

        except Exception as e:
            logger.error(f"Clustering error: {str(e)}")
            return []

    def _merge_and_filter_sites(self, binding_sites: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Drop non-viable pockets, then merge ones whose centres lie within 8 A.

        A merged pocket keeps the highest-scoring member as its representative
        and takes the combined volume and cavity-point count of the group; the
        underlying clusters are disjoint point sets, so these are additive.
        """
        # Require minimum volume (200 ų) and druggability (0.45)
        viable_sites = [
            s for s in binding_sites
            if s['druggability_score'] >= 0.45 and s['volume'] >= 200.0
        ]

        # Fallback: if nothing passes the strict threshold, relax for top sites
        if not viable_sites and binding_sites:
            viable_sites = [
                s for s in binding_sites
                if s['druggability_score'] >= 0.30 and s['volume'] >= 100.0
            ][:5]

        merged: List[Dict[str, Any]] = []
        used = set()
        for i, a in enumerate(viable_sites):
            if i in used:
                continue
            group = [a]
            for j, b in enumerate(viable_sites):
                if j <= i or j in used:
                    continue
                ca = np.array([a['center']['x'], a['center']['y'], a['center']['z']])
                cb = np.array([b['center']['x'], b['center']['y'], b['center']['z']])
                if np.linalg.norm(ca - cb) < 8.0:
                    used.add(j)
                    group.append(b)

            best = max(group, key=lambda s: s['druggability_score'])
            if len(group) > 1:
                best = dict(best)
                best['volume'] = round(sum(s['volume'] for s in group), 1)
                best['cavity_points'] = sum(s['cavity_points'] for s in group)
                best['merged_from'] = len(group)
            merged.append(best)

        for idx, site in enumerate(merged):
            site['site_id'] = idx + 1

        return merged

    def _calculate_enclosure(self, cluster_points: np.ndarray, protein_coords: np.ndarray) -> float:
        """Calculate how enclosed a pocket is (higher = more enclosed = better drug target)"""
        try:
            center = np.mean(cluster_points, axis=0)
            directions = np.array([
                [1,0,0], [-1,0,0], [0,1,0], [0,-1,0], [0,0,1], [0,0,-1],
                [1,1,0], [-1,1,0], [1,-1,0], [-1,-1,0], [0,1,1], [0,-1,-1]
            ], dtype=float)
            directions = directions / np.linalg.norm(directions, axis=1, keepdims=True)

            enclosed_count = 0
            for d in directions:
                relative = protein_coords - center
                proj = np.dot(relative, d)
                lateral = np.linalg.norm(relative - proj[:, np.newaxis] * d, axis=1)
                in_cone = (proj > 0) & (proj < 12.0) & (lateral < 5.0)
                if np.any(in_cone):
                    enclosed_count += 1

            return enclosed_count / len(directions)
        except Exception:
            return 0.5
    
    def _find_nearby_residues(self, center: np.ndarray, protein_coords: np.ndarray, atom_info: List[Dict], radius: float = 6.0) -> List[Dict[str, Any]]:
        """Find residues near the binding site center"""
        try:
            distances = np.linalg.norm(protein_coords - center, axis=1)
            nearby_indices = np.where(distances <= radius)[0]
            
            # Group by residue
            residue_dict = {}
            for idx in nearby_indices:
                atom = atom_info[idx]
                res_key = f"{atom['chain']}_{atom['residue']}_{atom['resname']}"
                
                if res_key not in residue_dict:
                    residue_dict[res_key] = {
                        "chain": atom['chain'],
                        "residue_number": atom['residue'],
                        "residue_name": atom['resname'],
                        "distance": float(distances[idx])
                    }
                else:
                    # Keep minimum distance
                    residue_dict[res_key]["distance"] = min(
                        residue_dict[res_key]["distance"],
                        float(distances[idx])
                    )
            
            # Convert to list and sort by distance
            nearby_residues = list(residue_dict.values())
            nearby_residues.sort(key=lambda x: x['distance'])
            
            return nearby_residues
            
        except Exception as e:
            logger.error(f"Nearby residues error: {str(e)}")
            return []
    
    def _calculate_druggability_score(self, cluster_points: np.ndarray, nearby_residues: List[Dict], point_volume: float) -> float:
        """Calculate enhanced druggability score based on cavity properties and pharmaceutical criteria"""
        try:
            # Volume in ų, using the same per-point volume as the caller so the
            # size cutoffs below are applied to the real cavity size.
            volume = len(cluster_points) * point_volume
            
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
            
            # Depth assessment based on nearby residue count
            if total_residues < 5:
                depth_score = 0.2  # Too shallow
            elif total_residues > 20:
                depth_score = 0.6  # Too exposed
            else:
                depth_score = 1.0  # Good depth
            
            # Final druggability score (weighted combination)
            final_score = (size_score * 0.4 + composition_score * 0.4 + depth_score * 0.2)
            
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
