"""The cofactor keep-list: what stays in the receptor, and what must not.

Receptor preparation used to keep monatomic ions and drop every other hetero
group, which removed every polyatomic cofactor. These tests hold the fix in
place from both sides: the cofactors that have to stay, and the groups that
look like cofactors but would block the very site being docked into.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import cofactors  # noqa: E402
import molecular_docking as md  # noqa: E402


# ── The list itself ───────────────────────────────────────────────────

def test_the_catalytic_cofactors_are_kept():
    """Remove any of these and the enzyme cannot do its job."""
    for name in ("HEM", "FAD", "FMN", "PLP", "SF4", "FES", "B12", "RET", "TPP"):
        assert name in cofactors.DEFAULT_KEEP, f"{name} should be receptor"
        assert cofactors.describe(name), f"{name} should say what it is"


@pytest.mark.parametrize("name", sorted(cofactors.NOT_COFACTORS))
def test_the_deliberate_exclusions_stay_excluded(name):
    """
    Each of these would break something concrete.

    Biotin is the sharpest case: it looks like a vitamin cofactor, but in
    streptavidin structures it is the ligand. Keeping BTN would make 1STP
    dock biotin into a site already holding biotin — the exact bug receptor
    stripping was written to prevent. Nucleotides are the same story for
    kinases, where the ATP site is the target.
    """
    assert name not in cofactors.DEFAULT_KEEP
    assert cofactors.why_dropped(name), "an exclusion has to carry its reason"


def test_the_benchmark_ligands_are_never_receptor():
    """
    No structure in either benchmark may have its ligand kept as receptor.

    This is the test that would have caught a well-meaning addition of BTN
    or ATP to the keep-list.
    """
    benchmark_ligands = {
        "478", "BEN", "BTN", "02J", "AQ4", "FK5", "MID",
        "OHT", "STU", "MK1", "CAM",
    }
    assert not (benchmark_ligands & cofactors.DEFAULT_KEEP)


def test_every_kept_group_says_what_it_is():
    for name, description in cofactors.COFACTORS.items():
        assert name == name.upper() and 1 <= len(name) <= 3, name
        assert description and not description.endswith("."), name


# ── Resolving a user's choice ─────────────────────────────────────────

def test_defaults_need_no_argument():
    keep, policy = cofactors.resolve_keep_set()
    assert keep == cofactors.DEFAULT_KEEP
    assert policy["policy"] == "default_cofactors"
    assert policy["user_kept"] == [] and policy["user_dropped"] == []


def test_a_user_can_add_a_group_the_list_does_not_know():
    keep, policy = cofactors.resolve_keep_set(keep_hetero=["xyz"])
    assert "XYZ" in keep
    assert policy["user_kept"] == ["XYZ"]
    assert policy["policy"] == "user_modified"


def test_a_user_can_drop_a_default():
    """Screening against the cofactor site itself is a real experiment."""
    keep, policy = cofactors.resolve_keep_set(drop_hetero=["HEM"])
    assert "HEM" not in keep
    assert policy["overrode_default"] == ["HEM"]


def test_dropping_beats_keeping():
    """An explicit removal is a stronger statement than a default."""
    keep, _ = cofactors.resolve_keep_set(keep_hetero=["HEM"], drop_hetero=["HEM"])
    assert "HEM" not in keep


def test_resolution_tolerates_junk():
    keep, policy = cofactors.resolve_keep_set(keep_hetero=["", "  ", "heme-b"])
    assert policy["user_kept"] == ["HEM"], "codes are three characters, upper case"
    assert "" not in keep


# ── What reaches the receptor ─────────────────────────────────────────

def _pdb_line(record, serial, atom, resname, resseq, x, y, z, element):
    return (f"{record:<6s}{serial:>5d} {atom:<4s}{resname:>4s} A{resseq:>4d}    "
            f"{x:8.3f}{y:8.3f}{z:8.3f}  1.00  0.00          {element:>2s}")


def _structure_with(*hetero_resnames):
    """One alanine, one water, and one residue of each named hetero group."""
    lines = [
        _pdb_line("ATOM", 1, "N", "ALA", 1, 0.0, 0.0, 0.0, "N"),
        _pdb_line("ATOM", 2, "CA", "ALA", 1, 1.5, 0.0, 0.0, "C"),
        _pdb_line("HETATM", 3, "O", "HOH", 2, 9.0, 9.0, 9.0, "O"),
    ]
    for i, name in enumerate(hetero_resnames):
        lines.append(_pdb_line("HETATM", 10 + i, "FE", name, 100 + i,
                               float(i), 2.0, 2.0, "FE"))
    return "\n".join(lines) + "\nEND\n"


def test_a_cofactor_reaches_the_receptor_and_a_ligand_does_not():
    text = _structure_with("HEM", "STU")
    cleaned, summary = md.strip_receptor_pdb(text)

    assert "HEM" in cleaned, "the heme is part of the enzyme"
    assert "STU" not in cleaned, "staurosporine is the thing being displaced"
    assert summary["cofactors_kept"] == {"HEM": 1}
    assert summary["hetero_groups_removed"] == {"STU": 1}
    assert "heme" in summary["cofactors_identified"]["HEM"]


def test_water_still_goes_unless_it_is_asked_for():
    cleaned, summary = md.strip_receptor_pdb(_structure_with())
    assert "HOH" not in cleaned
    assert summary["waters_removed"] == 1

    kept, summary = md.strip_receptor_pdb(_structure_with(), keep_hetero=["HOH"])
    assert "HOH" in kept, "a conserved bridging water is sometimes the site"
    assert summary["waters_removed"] == 0


def test_the_user_can_drop_a_cofactor_from_the_receptor():
    text = _structure_with("HEM")
    cleaned, summary = md.strip_receptor_pdb(text, drop_hetero=["HEM"])
    assert "HEM" not in cleaned
    assert summary["cofactors_kept"] == {}
    assert summary["cofactor_policy"]["overrode_default"] == ["HEM"]


def test_the_receptor_records_its_cofactor_policy():
    """A run that kept a heme and one that did not are different experiments."""
    _, plain = md.strip_receptor_pdb(_structure_with("HEM"))
    _, apo = md.strip_receptor_pdb(_structure_with("HEM"), drop_hetero=["HEM"])
    assert plain["cofactor_policy"] != apo["cofactor_policy"]
    assert plain["atoms_kept"] == apo["atoms_kept"] + 1


def test_amino_acids_and_ions_are_unaffected_by_the_keep_list():
    """The change must not alter structures that have no polyatomic cofactor."""
    text = _structure_with("SO4")
    before, _ = md.strip_receptor_pdb(text, drop_hetero=sorted(cofactors.DEFAULT_KEEP))
    after, _ = md.strip_receptor_pdb(text)
    assert before == after


def test_pocket_detection_uses_the_same_definition_of_receptor():
    """
    Detection and docking have to see one structure.

    A pocket found with the heme treated as empty space and a box built for a
    receptor that contains the heme is how a run ends up aiming at a cofactor
    it has already deleted. On 2CPP the top pocket falls from 1561 to 839
    cubic angstrom once the heme counts as receptor: half of what was being
    called cavity was the heme.
    """
    import binding_analysis

    class _Residue:
        def __init__(self, name):
            self._name = name

        def get_resname(self):
            return self._name

    keep, _ = cofactors.resolve_keep_set()
    assert binding_analysis._is_receptor_residue(_Residue("HEM"), keep)
    assert not binding_analysis._is_receptor_residue(_Residue("HEM"), frozenset())
    assert not binding_analysis._is_receptor_residue(_Residue("HOH"), keep)
    assert not binding_analysis._is_receptor_residue(_Residue("STU"), keep)
