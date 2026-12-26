from dataclasses import replace

from a_quantale_theoretic_approach.core_representation.product_quantale import ProductQuantale
from a_quantale_theoretic_approach.core_representation.v_enriched import has_support, q_leq, q_meet, support_degree
from a_quantale_theoretic_approach.hom_extraction import (
    EvidenceOrigin,
    EvidenceTruth,
    ExtractionStatus,
    InMemoryEvidenceProvider,
    PropertyEvidence,
    ProviderRelationEvidence,
    WorldSupportEvidence,
    assemble_spaces,
    cluster_overlaps,
    parse_clusters,
    parse_rows,
    parse_vpredicate,
    reassemble_blend,
    rewrite_worlds,
)


def _provider():
    t = EvidenceTruth(0.8, 1.0)
    return InMemoryEvidenceProvider(
        property_records=(
            PropertyEvidence("p1", "comp:compute", "comp", "compute", "functional_use", t, ("kb:a",), EvidenceOrigin.ASSERTED),
            PropertyEvidence("p2", "comp:display", "comp", "display", "functional_use", t, ("kb:a",), EvidenceOrigin.ASSERTED),
            PropertyEvidence("p3", "phone:call", "phone", "call", "functional_use", t, ("kb:b",), EvidenceOrigin.ASSERTED),
            PropertyEvidence("p4", "phone:compute", "phone", "compute", "functional_use", t, ("kb:b",), EvidenceOrigin.ASSERTED),
        ),
        world_records=(
            # Relation holds ONLY in w_shared (intersection of endpoints), not w_a.
            WorldSupportEvidence("w1", "comp:compute", "w_shared", "functional_use", t, ("kb:a",), EvidenceOrigin.ASSERTED),
            WorldSupportEvidence("w2", "comp:display", "w_shared", "functional_use", t, ("kb:a",), EvidenceOrigin.ASSERTED),
            WorldSupportEvidence("w3", "phone:call", "w_b", "functional_use", t, ("kb:b",), EvidenceOrigin.ASSERTED),
            WorldSupportEvidence("w4", "phone:compute", "w_b", "functional_use", t, ("kb:b",), EvidenceOrigin.ASSERTED),
        ),
        relation_records=(
            ProviderRelationEvidence("r1", "usedfor", "comp:compute", "comp:display", "functional_use", t, ("kb:a",), EvidenceOrigin.ASSERTED),
            ProviderRelationEvidence("r2", "usedfor", "phone:compute", "phone:call", "functional_use", t, ("kb:b",), EvidenceOrigin.ASSERTED),
        ),
    )


SRC_A = """(Concept Comp functional_use (V-predicate (Property
  (compute (WorldSpecSet (w_a w_shared)) 0.9)
  (display (WorldSpecSet (w_a w_shared)) 0.8))))"""
SRC_B = """(Concept Phone functional_use (V-predicate (Property
  (compute (WorldSpecSet (w_b)) 0.7)
  (call (WorldSpecSet (w_b)) 0.85))))"""
BLEND = """(Concept Smartphone functional_use (V-predicate (Property
  (compute (WorldSpecSet (w_shared w_a)) 0.9)
  ((Unified display call) (WorldSpecSet (w_shared w_a)) 0.8))))"""
CLUSTERS = "((Shared w_shared (w_b w_shared)))"
ROWS = "((processing compute compute) (io display call))"


def test_quantale_helpers():
    u = ("w1", "w2")
    a = ProductQuantale.from_worlds(("w1",), 0.5, u)
    b = ProductQuantale.from_worlds(("w1", "w2"), 0.8, u)
    dead = ProductQuantale.from_worlds((), 0.9, u)
    assert q_leq(a, b) and not q_leq(b, a)
    assert q_meet(a, b) == a
    assert has_support(a) and not has_support(dead)
    assert support_degree(dead) == 0.0 and support_degree(a) == 0.5


def test_parse_unified_and_clusters():
    spec = parse_vpredicate(BLEND)
    assert [p.name for p in spec.properties] == ["compute", "display_call"]
    clusters = parse_clusters("((G w1 (wa)) (G w2 (wa)))")
    assert cluster_overlaps(clusters) == (("wa", ("w1", "w2")),)
    assert rewrite_worlds(("w_b", "w_other"), parse_clusters(CLUSTERS)) == ("w_shared", "w_other")


def test_assemble_intersects_record_worlds_and_builds_family():
    assembled = assemble_spaces(
        perspective="functional_use",
        source_a=parse_vpredicate(SRC_A),
        source_b=parse_vpredicate(SRC_B),
        blend=parse_vpredicate(BLEND),
        rows=parse_rows(ROWS),
        clusters=parse_clusters(CLUSTERS),
        provider=_provider(),
    )
    assert not assembled.blocked
    in_a, in_b, in_g, in_c = assembled.inputs
    assert {w.label for w in in_a.evidence[0].value.logic.value} == {"w_shared"}
    assert {w.label for w in in_c.evidence[0].value.logic.value} == {"w_shared"}
    assert in_g.evidence == ()
    family = assembled.build_family()
    assert family.status is ExtractionStatus.COMPLETE
    assert len(family.categories) == 4
    assert all(cat.universe == family.categories[assembled.names[0]].universe for cat in family.categories.values())

    # Without provider: INCOMPLETE (distinct from BLOCKED), categories still valid with bottom off-diagonals.
    no_prov = assemble_spaces(
        perspective="functional_use",
        source_a=parse_vpredicate(SRC_A),
        source_b=parse_vpredicate(SRC_B),
        blend=parse_vpredicate(BLEND),
        rows=parse_rows(ROWS),
        clusters=parse_clusters(CLUSTERS),
    )
    assert no_prov.build_family().status is ExtractionStatus.INCOMPLETE


def test_empty_rows_blocked_and_reassemble_blend():
    blocked = assemble_spaces(
        perspective="functional_use",
        source_a=parse_vpredicate(SRC_A),
        source_b=parse_vpredicate(SRC_B),
        blend=parse_vpredicate(BLEND),
        rows=(),
    )
    assert blocked.blocked and blocked.diagnostics[0].code == "no-property-correspondences"

    assembled = assemble_spaces(
        perspective="functional_use",
        source_a=parse_vpredicate(SRC_A),
        source_b=parse_vpredicate(SRC_B),
        blend=parse_vpredicate(BLEND),
        rows=parse_rows(ROWS),
        clusters=parse_clusters(CLUSTERS),
        provider=_provider(),
    )
    smaller_blend = parse_vpredicate("(Concept Smartphone functional_use (V-predicate (Property (compute (WorldSpecSet (w_shared)) 0.9))))")
    rebuilt = reassemble_blend(assembled, smaller_blend)
    assert rebuilt.inputs[:3] == assembled.inputs[:3]
    assert len(rebuilt.inputs[3].request.properties) == 1


def _assemble(**overrides):
    args = dict(
        perspective="functional_use", source_a=parse_vpredicate(SRC_A), source_b=parse_vpredicate(SRC_B),
        blend=parse_vpredicate(BLEND), rows=parse_rows(ROWS), clusters=parse_clusters(CLUSTERS), provider=_provider(),
    )
    return assemble_spaces(**{**args, **overrides})


def test_extractor_diagnostics_are_reported_and_survive_reassembly():
    base = _provider()
    bad = InMemoryEvidenceProvider(
        base.property_records, base.world_records,
        base.relation_records + (replace(base.relation_records[0], evidence_id="r9", target="comp:nothing"),),
    )
    assembled = _assemble(provider=bad)
    again = reassemble_blend(assembled, parse_vpredicate(BLEND))
    for result in (assembled, again):
        assert any(d.code == "unsupported-relation-endpoint" for d in result.diagnostics)


def test_implicit_merge_is_reported_when_a_colimit_map_is_supplied():
    cmap = {"A": {"compute": "compute", "display": "display_call"}, "B": {"compute": "compute", "call": "display_call"}}
    assembled = _assemble(rows=parse_rows("((io display call))"), colimit_property_map=cmap)
    assert any(d.code == "implicit-name-merge" for d in assembled.diagnostics)
