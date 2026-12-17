"""Does the prefilter actually enrich for actives?

Everything in this file is a measurement, not a convention. The data is
tests/data/screening_benchmark.json.gz: 1050 compounds from ChEMBL with a
measured pChEMBL of 7 or better (100 nM or tighter) against seven targets,
3000 further ChEMBL molecules as decoys, and the top-ranked pocket of each
target as found by this pipeline's own detector and frozen into the file so
these tests need no network.

The benchmark is honest about what it is. Decoys are assumed inactive because
nothing records them as active, which is how every retrospective screening
benchmark is built and is not the same as having been tested. The actives are
larger and carry more hydrogen-bond donors and acceptors than the decoys, so
part of any separation measured here is molecular size rather than fit to a
pocket. Both caveats are why the numbers below are modest and why they are
written down rather than rounded up.
"""
import gzip
import json
import os

import pytest

import compound_parser
import virtual_screening as vs

DATA = os.path.join(os.path.dirname(__file__), "data", "screening_benchmark.json.gz")
TERMS = ["shape", "electrostatic", "hydrophobic", "hbond", "lipinski"]

# What the weights were before they were measured. Kept so the test can show
# that the change was an improvement and not merely a change.
PREVIOUS_WEIGHTS = {
    "shape": 0.30, "electrostatic": 0.20, "hydrophobic": 0.20,
    "hbond": 0.15, "lipinski": 0.15,
}


def _auc(scores, labels):
    """Rank-based ROC AUC, ties averaged. 0.5 is a coin toss."""
    pairs = sorted(zip(scores, labels))
    ranks, i = [0.0] * len(pairs), 0
    while i < len(pairs):
        j = i
        while j + 1 < len(pairs) and pairs[j + 1][0] == pairs[i][0]:
            j += 1
        avg = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[k] = avg
        i = j + 1
    npos = sum(1 for _, l in pairs if l)
    nneg = len(pairs) - npos
    rpos = sum(r for r, (_, l) in zip(ranks, pairs) if l)
    return (rpos - npos * (npos + 1) / 2.0) / (npos * nneg)


def _enrichment(scores, labels, fraction):
    """Enrichment factor in the top slice, with ties broken at random.

    This matters more than it sounds. The winning term counts hydrogen-bond
    donors and acceptors, which is an integer, so hundreds of compounds share
    a score and the 1% cut falls inside a block of ties. Taking the first n
    rows of a stable sort would then measure the order the rows were built in
    -- actives are listed before decoys here, which flattered the result by
    about 0.3 before this was fixed. Counting the expected number of actives
    in the slice removes the dependence on row order entirely.
    """
    n = max(1, int(round(len(scores) * fraction)))
    order = sorted(range(len(scores)), key=lambda i: -scores[i])
    found, taken, i = 0.0, 0, 0
    while taken < n and i < len(order):
        j = i
        while j + 1 < len(order) and scores[order[j + 1]] == scores[order[i]]:
            j += 1
        size = j - i + 1
        actives_in_block = sum(labels[k] for k in order[i:j + 1])
        slots = min(size, n - taken)
        found += actives_in_block * (slots / size)
        taken += slots
        i = j + 1
    base = sum(labels) / len(labels)
    return (found / n) / base


@pytest.fixture(scope="module")
def benchmark():
    with gzip.open(DATA, "rb") as fh:
        return json.load(fh)


@pytest.fixture(scope="module")
def scored(benchmark):
    """Every benchmark compound's five term values, per target."""
    screener = vs.VirtualScreener()

    def compound(entry):
        d = compound_parser.compute_descriptors(entry["smiles"])
        return vs.Compound(
            name=entry["id"], smiles=entry["smiles"],
            molecular_weight=d["molecular_weight"], logp=d["logp"],
            hbd=d["hbd"], hba=d["hba"], rotatable_bonds=0, tpsa=d["tpsa"],
            charge=d["charge"], category="benchmark",
            hydrophobic_fraction=d["hydrophobic_fraction"],
            aromatic_rings=d["aromatic_rings"], heavy_atoms=d["heavy_atoms"],
        )

    decoys = [compound(e) for e in benchmark["decoys"]]
    out = {}
    for pdb, target in benchmark["targets"].items():
        pocket = benchmark["pockets"][pdb]
        actives = [compound(e) for e in target["actives"]]
        active_ids = {c.name for c in actives}
        rows, labels = [], []
        for c in actives:
            rows.append(screener._score_compound(c, pocket))
            labels.append(1)
        for c in decoys:
            if c.name in active_ids:
                continue
            rows.append(screener._score_compound(c, pocket))
            labels.append(0)
        out[pdb] = (rows, labels)
    return out


def _total(rows, weights):
    return [sum(weights[t] * r[t] for t in TERMS) for r in rows]


def test_the_benchmark_is_what_it_claims_to_be(benchmark):
    assert sorted(benchmark["targets"]) == ["1AQ1", "1FKF", "1HSG", "1M17",
                                            "3ERT", "3PTB", "6LU7"]
    assert sum(len(t["actives"]) for t in benchmark["targets"].values()) == 1050
    assert len(benchmark["decoys"]) == 3000
    assert benchmark["pchembl_min"] >= 7.0
    # Every target needs a pocket, or its enrichment is unmeasurable.
    assert set(benchmark["pockets"]) == set(benchmark["targets"])


def test_the_prefilter_enriches_for_actives(scored):
    """The headline claim, and the one worth breaking a build over."""
    aucs = {pdb: _auc(_total(rows, vs.SCORE_WEIGHTS), labels)
            for pdb, (rows, labels) in scored.items()}
    mean = sum(aucs.values()) / len(aucs)
    assert mean == pytest.approx(0.711, abs=0.02), aucs
    # Better than a coin toss on every single target, not just on average.
    for pdb, a in aucs.items():
        assert a > 0.5, f"{pdb} ranks actives no better than random: {a:.3f}"


def test_the_top_one_percent_is_richer_in_actives_than_random(scored):
    efs = {pdb: _enrichment(_total(rows, vs.SCORE_WEIGHTS), labels, 0.01)
           for pdb, (rows, labels) in scored.items()}
    mean = sum(efs.values()) / len(efs)
    assert mean == pytest.approx(2.39, abs=0.3), efs
    assert mean > 1.0


def test_the_weights_that_shipped_before_were_worse_than_random(scored):
    """Why this changed at all.

    The previous weights did not merely fail to help. Their top 1% was
    depleted of actives: an enrichment factor below 1 means a researcher
    following this ranking would have done better drawing compounds out of a
    hat. This test exists so the old numbers stay on the record.
    """
    aucs, efs = [], []
    for rows, labels in scored.values():
        total = _total(rows, PREVIOUS_WEIGHTS)
        aucs.append(_auc(total, labels))
        efs.append(_enrichment(total, labels, 0.01))
    mean_auc = sum(aucs) / len(aucs)
    mean_ef = sum(efs) / len(efs)
    assert mean_auc == pytest.approx(0.433, abs=0.02)
    assert mean_auc < 0.5
    assert mean_ef == pytest.approx(0.19, abs=0.15)
    assert mean_ef < 1.0


def test_every_term_is_measured_and_only_one_earns_its_weight(scored):
    """A term with a weight should be a term that works.

    Measured alone against the benchmark, four of the five terms are at or
    below chance. They keep zero weight for that reason, and this test fails
    if a future change gives weight to a term without first showing it works.
    """
    per_term = {}
    for t in TERMS:
        w = {k: (1.0 if k == t else 0.0) for k in TERMS}
        per_term[t] = sum(_auc(_total(rows, w), labels)
                          for rows, labels in scored.values()) / len(scored)

    assert per_term["hbond"] > 0.65, per_term
    for t in ("shape", "electrostatic", "hydrophobic", "lipinski"):
        assert per_term[t] < 0.55, f"{t} now measures {per_term[t]:.3f}"
        assert vs.SCORE_WEIGHTS[t] == 0.0

    informative = [t for t in TERMS if vs.SCORE_WEIGHTS[t] > 0]
    assert informative == ["hbond"]


def test_the_shape_term_is_constant_on_most_real_pockets(scored):
    """Why the largest weight was doing the least.

    A compound smaller than the cavity scores 1.0, and most detected cavities
    are larger than most drug-sized compounds, so on a large pocket the term
    returns 1.0 for every compound in the library. It held 0.30 of the weight.
    """
    flat = [pdb for pdb, (rows, _) in scored.items()
            if len({round(r["shape"], 6) for r in rows}) == 1]
    assert len(flat) >= 3, f"only {flat} were constant"


def test_the_published_validation_numbers_match_what_is_measured(scored):
    """Documentation that disagrees with the code is worse than none.

    vs.VALIDATION is returned to callers with every screening result. If the
    scoring changes and these are not re-measured, this fails.
    """
    aucs = [_auc(_total(rows, vs.SCORE_WEIGHTS), labels)
            for rows, labels in scored.values()]
    efs = [_enrichment(_total(rows, vs.SCORE_WEIGHTS), labels, 0.01)
           for rows, labels in scored.values()]
    assert vs.VALIDATION["mean_roc_auc"] == pytest.approx(
        sum(aucs) / len(aucs), abs=0.02)
    assert vs.VALIDATION["mean_enrichment_factor_1pct"] == pytest.approx(
        sum(efs) / len(efs), abs=0.3)
    assert vs.VALIDATION["targets"] == len(scored)


def test_a_screening_result_carries_its_own_validation():
    """A stored run should record what the ranking was worth when it was made."""
    screener = vs.VirtualScreener()
    site = {"volume": 800.0, "druggability_score": 0.6, "enclosure_score": 0.5,
            "hydrophobicity": 0.5,
            "nearby_residues": [{"residue_name": n} for n in
                                ["ALA", "VAL", "SER", "ASP", "ARG", "PHE"]]}
    result = screener.screen(binding_site=site, pdb_content=None,
                             compound_library="fda_approved", max_compounds=5)
    assert result["validation"]["mean_roc_auc"] == vs.VALIDATION["mean_roc_auc"]
    assert "confounded" in result["validation"]["caveat"].lower()
    assert result["scoring_weights"]["hbond"] == 1.0
