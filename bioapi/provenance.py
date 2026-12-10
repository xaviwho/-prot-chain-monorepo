"""
Method provenance for pipeline stages.

WHY THIS EXISTS
---------------
Committing a hash of a stage's results proves only that the bytes have not
changed since they were written. It says nothing about how they were produced,
so it cannot support a claim that the result is reproducible. Two runs of the
same stage on the same input can differ because a dependency moved, a
parameter changed, or a stochastic method drew a different seed — and the old
envelope recorded none of that.

This module builds a record of *how* a stage computed its result:

    - ``method``      the algorithm, named honestly (see METHOD notes below)
    - ``software``    resolved versions of every library that affected the number
    - ``parameters``  the knobs this run actually used
    - ``inputs``      hashes of the inputs consumed
    - ``seed``        the RNG seed, where the method is stochastic

``requirements.txt`` pins almost nothing (``rdkit`` and ``vina>=1.2.5`` float
freely), so the declared dependency is not the dependency that ran. Versions
here are therefore resolved at runtime from the imported modules, never read
from the requirements file.

This module deliberately does NOT hash anything. Hashing happens once, in
``protchain-ui/src/lib/canonicalJson.js``, because Python and JavaScript do not
always render the same float identically and a verifier disagreeing with the
committer over a trailing digit would report a false mismatch.
"""

from __future__ import annotations

import hashlib
import importlib
import logging
import os
import platform
import sys
from datetime import datetime, timezone
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

# Schema version for the provenance record itself. Bump when fields change
# meaning, so an old record is never read under new assumptions.
PROVENANCE_SCHEMA_VERSION = "1.0"

# Libraries whose version can change a reported number. Keys are the names
# that appear in the record; values are the importable module names.
#
# Anything that only moves bytes around (fastapi, pydantic, uvicorn) is
# excluded on purpose: listing it would imply it affects results.
_TRACKED_LIBRARIES = {
    "numpy": "numpy",
    "scipy": "scipy",
    "rdkit": "rdkit",
    "biopython": "Bio",
    "openmm": "openmm",
    "openmmforcefields": "openmmforcefields",
    "openbabel": "openbabel",
    "vina": "vina",
}

# Cache: versions cannot change within a process lifetime.
_software_cache: Optional[Dict[str, str]] = None


def _module_version(module_name: str) -> Optional[str]:
    """Resolve an imported module's version, or None if unavailable."""
    try:
        module = importlib.import_module(module_name)
    except Exception:
        return None  # not installed in this image

    for attribute in ("__version__", "version", "VERSION"):
        value = getattr(module, attribute, None)
        if isinstance(value, str) and value:
            return value

    # Some packages expose the version only through distribution metadata.
    try:
        from importlib.metadata import version as dist_version

        return dist_version(module_name)
    except Exception:
        return None


def get_software_versions() -> Dict[str, str]:
    """
    Resolved versions of result-affecting libraries present in this image.

    Absent libraries are omitted rather than recorded as null: a stage that
    ran without OpenMM should not carry an OpenMM field at all.
    """
    global _software_cache
    if _software_cache is not None:
        return dict(_software_cache)

    versions: Dict[str, str] = {
        "python": platform.python_version(),
    }
    for name, module_name in _TRACKED_LIBRARIES.items():
        resolved = _module_version(module_name)
        if resolved:
            versions[name] = resolved

    _software_cache = versions
    return dict(versions)


def hash_text(text: str) -> str:
    """SHA-256 of a UTF-8 string, lowercase hex. Used for structure files."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def hash_bytes(data: bytes) -> str:
    """SHA-256 of raw bytes, lowercase hex."""
    return hashlib.sha256(data).hexdigest()


def build_provenance(
    method: str,
    parameters: Optional[Dict[str, Any]] = None,
    inputs: Optional[Dict[str, str]] = None,
    seed: Optional[int] = None,
    is_deterministic: Optional[bool] = None,
    notes: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Build a provenance record for one stage execution.

    Args:
        method: The algorithm that produced the result, named for what it
            actually does. This must match the ``method`` the stage reports to
            the user; a provenance record that names a different method than
            the response is worse than none.
        parameters: The values this run used, after defaults were applied —
            not the defaults themselves. A parameter the caller did not set
            but that changed the number still belongs here.
        inputs: Map of input name to SHA-256 hex digest, e.g.
            ``{"structure_pdb": "ab12..."}``. Hash the input the stage
            consumed, not the identifier it was fetched by: a PDB ID is not
            stable over time, its contents are.
        seed: RNG seed, when the method is stochastic. Required for any
            method that samples; omitting it makes the run unreproducible
            and the record says so via ``is_deterministic``.
        is_deterministic: Whether re-running with this record's parameters and
            inputs is expected to reproduce the result exactly. Pass False for
            methods with uncontrolled nondeterminism (GPU reductions, thread
            scheduling) even when a seed is set. Inferred when omitted.
        notes: Free text for a caveat a consumer must see, e.g. that a
            fallback path ran.

    Returns:
        A JSON-serialisable provenance record.
    """
    if not method or not isinstance(method, str):
        raise ValueError("provenance requires a non-empty method name")

    if is_deterministic is None:
        # A stochastic method with no recorded seed cannot be reproduced.
        is_deterministic = seed is not None if seed is not None else True

    record: Dict[str, Any] = {
        "schema_version": PROVENANCE_SCHEMA_VERSION,
        "method": method,
        "computed_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "software": get_software_versions(),
        "platform": {
            "system": platform.system(),
            "machine": platform.machine(),
        },
        "parameters": parameters or {},
        "inputs": inputs or {},
        "is_deterministic": bool(is_deterministic),
    }

    if seed is not None:
        record["seed"] = int(seed)

    if notes:
        record["notes"] = notes

    # Image identity, when the deployment provides it. Lets a reader obtain
    # the exact environment rather than approximate it from version strings.
    image_digest = os.getenv("BIOAPI_IMAGE_DIGEST")
    if image_digest:
        record["image_digest"] = image_digest

    git_sha = os.getenv("BIOAPI_GIT_SHA")
    if git_sha:
        record["git_sha"] = git_sha

    return record


def attach_provenance(results: Dict[str, Any], provenance: Dict[str, Any]) -> Dict[str, Any]:
    """
    Attach a provenance record to a stage result in place, and return it.

    Kept as a named function so every stage attaches under the same key and
    a grep for ``attach_provenance`` finds all of them.
    """
    results["provenance"] = provenance
    return results
