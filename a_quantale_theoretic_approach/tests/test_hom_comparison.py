"""Relationship classification, reconstruction evidence and colimit verification."""

from __future__ import annotations

import pytest

from hom_fixtures import TRUTH, provider, spaces_inputs
from a_quantale_theoretic_approach.core_representation.product_quantale import ProductQuantale
from a_quantale_theoretic_approach.core_representation.v_enriched import VCategory, VMorphism, q_leq
from a_quantale_theoretic_approach.hom_extraction.assembly import (
    assemble_spaces, parse_property_mappings, parse_vpredicate_space,
)
from a_quantale_theoretic_approach.hom_extraction.comparison import (
    ComparisonCocone, ComparisonScope, ComparisonStatus, MediatorWitness, RelationshipClass, VerificationStatus,
    build_comparison_evidence, classify_relationship, preservation_report, verify_colimit_scope,
)
from a_quantale_theoretic_approach.hom_extraction.mappings import build_mappings

U = ("w1", "w2")
BLEND_WITH_EXTRA_PROPERTY = (
    "(Concept vehicle functional_use (V-predicate (Property ("
    "(has_hull (WorldSpecSet (blended)) 0.9) (has_engine (WorldSpecSet (blended)) 0.9) "
    "((Unified floats rolls) (WorldSpecSet (blended)) 0.85) (carries_cargo (WorldSpecSet (blended)) 0.7) "
    "(houseboat_comfort (WorldSpecSet (blended)) 0.6)))))")


def q(worlds, degree):
    return ProductQuantale.from_worlds(worlds, degree, U)


def build(drop=(), **overrides):
    args = spaces_inputs()
    args.update(overrides)
    assembled = assemble_spaces(**args, provider=provider(drop))
    family = assembled.build_family()
    return family, build_mappings(assembled, family)


def test_classification_uses_the_product_order():
    cls = classify_relationship
    assert cls(q(("w1",), 0.5), q(("w1",), 0.5)) == (RelationshipClass.PRESERVED, False)
    assert cls(q(("w1",), 0.5), q(("w1", "w2"), 0.7)) == (RelationshipClass.STRENGTHENED, False)
    assert cls(q(("w1", "w2"), 0.7), q(("w1",), 0.5)) == (RelationshipClass.WEAKENED, False)
    assert cls(q(("w1",), 0.9), q(("w2",), 0.5)) == (RelationshipClass.TRANSFORMED, False)
    assert cls(q(("w1",), 0.5), ProductQuantale.bottom(U)) == (RelationshipClass.UNSUPPORTED, False)
    assert cls(ProductQuantale.bottom(U), q(("w1",), 0.5)) == (RelationshipClass.STRENGTHENED, True)


def test_a_hom_value_without_worlds_is_not_a_relation():
    cls = classify_relationship
    assert cls(q((), 0.5), q(("w1",), 0.5)) == (RelationshipClass.STRENGTHENED, True)
    assert cls(q(("w1",), 0.5), q((), 0.5)) == (RelationshipClass.UNSUPPORTED, False)


def test_clean_blend_preserves_every_input_relation():
    _, mappings = build()
    report = preservation_report(mappings.a_to_blend)
    assert report.accommodates_source and not report.lost and not report.emergent
    assert report.counts[RelationshipClass.PRESERVED] == 3        # hull->floats, floats->cargo, hull->cargo
    assert sum(report.counts.values()) == 3


def test_relation_contributed_only_by_the_other_input_is_reported_as_emergent():
    # A keeps no floats -> carries_cargo; the blend still has it, pushed from B.
    _, mappings = build(drop=("r_boat_2",))
    report = preservation_report(mappings.a_to_blend)
    emergent = {entry.source_pair for entry in report.emergent}
    assert emergent == {("floats", "carries_cargo"), ("has_hull", "carries_cargo")}
    assert all(e.relationship is RelationshipClass.STRENGTHENED for e in report.emergent)
    assert report.accommodates_source      # strengthening still accommodates the source


def test_lost_relation_is_unsupported_and_listed():
    blend_vp = ("(Concept vehicle functional_use (V-predicate (Property ("
                "(has_hull (WorldSpecSet (elsewhere)) 0.9) (has_engine (WorldSpecSet (blended)) 0.9) "
                "((Unified floats rolls) (WorldSpecSet (blended)) 0.85) (carries_cargo (WorldSpecSet (blended)) 0.7)))))")
    _, mappings = build(blend=parse_vpredicate_space(blend_vp))
    report = preservation_report(mappings.a_to_blend)        # invalid mapping still yields evidence
    assert mappings.a_to_blend.morphism is None
    assert {e.source_pair for e in report.lost} == {("has_hull", "floats"), ("has_hull", "carries_cargo")}
    assert not report.accommodates_source


def test_graded_recovery_exists_when_the_strict_reverse_mapping_does_not():
    _, mappings = build()
    a = build_comparison_evidence(mappings).reconstruction["a"]
    assert a.strict is False                        # has_engine has no contribution from input A
    assert a.complete and all(entry.exact for entry in a.entries)
    assert a.recoverability.tv.value == pytest.approx(1.0)
    assert a.violations == 0 and a.functoriality.tv.value == pytest.approx(1.0)
    assert {entry.reconstructed_property for entry in a.entries} == {"has_hull", "floats", "carries_cargo"}


def test_relation_only_the_other_input_has_lowers_functoriality_not_recoverability():
    _, mappings = build(drop=("r_boat_2",))         # A has no floats -> carries_cargo; B does
    evidence = build_comparison_evidence(mappings)
    a, b = evidence.reconstruction["a"], evidence.reconstruction["b"]
    assert a.recoverability.tv.value == pytest.approx(1.0)
    assert a.violations == 2                        # floats_rolls -> carries_cargo and has_hull -> carries_cargo
    assert a.functoriality.tv.value == 0.0 and a.graded.tv.value == 0.0
    assert b.violations == 0
    assert evidence.unpacking.tv.value == pytest.approx(1.0)      # join over the two sides


def blend_copy_category(family, mappings):
    """The blend itself as a comparison category, with legs given by the colimit maps."""
    blend = mappings.a_to_blend.target
    leg_a = {o.property_name: t for o, t in mappings.a_to_blend.object_map.items()}
    leg_b = {o.property_name: t for o, t in mappings.b_to_blend.object_map.items()}
    return ComparisonCocone("blend_itself", blend, leg_a, leg_b, ("fixture",))


def test_candidate_without_comparisons_is_only_a_compatible_cocone():
    _, mappings = build()
    result = verify_colimit_scope(mappings)
    assert result.status is VerificationStatus.COMPATIBLE_COCONE and result.candidate is not None


def test_scoped_verification_requires_mediators_and_a_declared_scope():
    family, mappings = build()
    comparison = blend_copy_category(family, mappings)
    declared = verify_colimit_scope(mappings, [comparison], ComparisonScope(True, "blend itself"))
    assert declared.status is VerificationStatus.SCOPED_COLIMIT_VERIFIED
    outcome = declared.outcomes[0]
    assert outcome.status is ComparisonStatus.MEDIATED
    assert all(k == v for k, v in outcome.mediator.object_map.items())      # identity mediator
    undeclared = verify_colimit_scope(mappings, [comparison], ComparisonScope(False))
    assert undeclared.status is VerificationStatus.COMPATIBLE_COCONE
    assert "scope-not-declared-exhaustive" in {d.code for d in undeclared.diagnostics}


def d_category(universe):
    q1 = ProductQuantale.from_worlds(("blended",), TRUTH.degree, universe)
    q2 = q1.tensor(q1)
    unit = ProductQuantale.unit(universe)
    objects = ["h", "e", "loco", "c"]
    homs = {(o, o): unit for o in objects}
    homs.update({("h", "loco"): q1, ("e", "loco"): q1, ("loco", "c"): q1, ("h", "c"): q2, ("e", "c"): q2})
    return VCategory("D", objects, homs, universe=universe)


def test_blend_that_merges_properties_by_name_is_not_the_pushout():
    only_loco = parse_property_mappings("((locomotion floats rolls))")
    _, mappings = build(correspondences=only_loco)
    assert mappings.forward_valid                   # the maps are fine; the identification is unjustified
    result = verify_colimit_scope(mappings)
    assert result.status is VerificationStatus.FAILED_VERIFICATION
    assert [(d.code, d.subject) for d in result.diagnostics] == [
        ("merged-without-correspondence", "candidate:carries_cargo")]


def test_blend_property_without_an_input_source_is_not_the_pushout():
    _, mappings = build(blend=parse_vpredicate_space(BLEND_WITH_EXTRA_PROPERTY))
    assert mappings.forward_valid
    result = verify_colimit_scope(mappings)
    assert result.status is VerificationStatus.FAILED_VERIFICATION
    assert [(d.code, d.subject) for d in result.diagnostics] == [
        ("blend-object-without-source", "candidate:houseboat_comfort")]


def test_comparison_that_is_not_a_cocone_is_insufficient_evidence_not_a_counterexample():
    family, mappings = build()
    bad = ComparisonCocone(
        "bad", d_category(family.universe),
        {"has_hull": "h", "floats": "loco", "carries_cargo": "c"},
        {"has_engine": "e", "rolls": "h", "carries_cargo": "c"})      # rolls != floats' image
    result = verify_colimit_scope(mappings, [bad], ComparisonScope(True))
    assert result.status is VerificationStatus.INSUFFICIENT_EVIDENCE
    assert result.outcomes[0].status is ComparisonStatus.INVALID_INPUT


def test_invalid_forward_mapping_means_insufficient_evidence():
    _, mappings = build(correspondences=parse_property_mappings(
        "((g floats rolls) (g has_hull has_engine))"))
    assert verify_colimit_scope(mappings).status is VerificationStatus.INSUFFICIENT_EVIDENCE


def test_public_order_is_the_validators_order():
    low = q(("w1",), 0.5)
    high = ProductQuantale.from_worlds(("w1",), 0.5 + 1e-13, U)
    assert q_leq(high, low) and q_leq(low, high)          # inside the 1e-12 tolerance
    assert not q_leq(q(("w1",), 0.6), low)


def blend_witness(mappings, name="blend_itself", object_map=None):
    blend = mappings.a_to_blend.target
    return MediatorWitness(name, VMorphism("witness", blend, blend, object_map or {o: o for o in blend.objects}, validate=False))


def test_scope_that_differs_from_the_supplied_comparisons_is_insufficient_evidence():
    family, mappings = build()
    comparison = blend_copy_category(family, mappings)
    matching = verify_colimit_scope(mappings, [comparison], ComparisonScope(True, "blend itself", ("blend_itself",)))
    assert matching.status is VerificationStatus.SCOPED_COLIMIT_VERIFIED
    wrong = verify_colimit_scope(mappings, [comparison], ComparisonScope(True, "blend itself", ("another",)))
    assert wrong.status is VerificationStatus.INSUFFICIENT_EVIDENCE and not wrong.certificate_ready
    assert [d.code for d in wrong.diagnostics] == ["scope-mismatch"]


def test_supplied_mediator_that_factors_the_legs_is_accepted_and_changes_nothing():
    family, mappings = build()
    comparison = blend_copy_category(family, mappings)
    result = verify_colimit_scope(mappings, [comparison], ComparisonScope(True), witnesses=[blend_witness(mappings)])
    assert result.status is VerificationStatus.SCOPED_COLIMIT_VERIFIED
    assert result.outcomes[0].status is ComparisonStatus.MEDIATED


def test_supplied_mediator_that_does_not_factor_the_legs_is_rejected_as_evidence_not_as_a_counterexample():
    family, mappings = build()
    comparison = blend_copy_category(family, mappings)
    blend = mappings.a_to_blend.target
    hull = next(o for o in blend.objects if o.property_name == "has_hull")
    constant = blend_witness(mappings, object_map={o: hull for o in blend.objects})
    result = verify_colimit_scope(mappings, [comparison], ComparisonScope(True), witnesses=[constant])
    assert result.status is VerificationStatus.INSUFFICIENT_EVIDENCE and not result.certificate_ready
    assert result.outcomes[0].status is ComparisonStatus.INVALID_INPUT
    assert "witness-triangle" in {d.code for d in result.outcomes[0].diagnostics}


def test_mediator_witness_for_an_unsupplied_comparison_is_insufficient_evidence():
    family, mappings = build()
    comparison = blend_copy_category(family, mappings)
    result = verify_colimit_scope(mappings, [comparison], ComparisonScope(True), witnesses=[blend_witness(mappings, "missing")])
    assert result.status is VerificationStatus.INSUFFICIENT_EVIDENCE
    assert [d.code for d in result.diagnostics] == ["witness-unknown-comparison"]
