"""#125: enriched mappings, structured diagnostics, and the shared validator helper."""

from __future__ import annotations

import pytest

from hom_fixtures import provider, spaces_inputs
from a_quantale_theoretic_approach.core_representation.v_enriched import VMorphism
from a_quantale_theoretic_approach.hom_extraction.assembly import (
    assemble_spaces, parse_property_mappings, parse_vpredicate_space,
)
from a_quantale_theoretic_approach.hom_extraction.mappings import (
    MappingProvenance, MappingStatus, ProvenanceSource, build_mappings,
)


def build(**overrides):
    args = spaces_inputs()
    args.update(overrides)
    assembled = assemble_spaces(**args, provider=provider())
    family = assembled.build_family()
    return assembled, family, build_mappings(assembled, family)


def codes(mapping):
    return {d.code for d in mapping.diagnostics}


def test_forward_mappings_are_total_valid_and_the_cocone_commutes():
    _, family, mappings = build()
    assert mappings.forward_valid
    for item in mappings.forward:
        assert item.status is MappingStatus.VALID and item.morphism is not None
        assert set(item.object_map) == set(item.source.objects)          # total over declared source
        assert all(t in item.target.object_set for t in item.object_map.values())
        assert item.morphism.source is item.source                       # exact family category instances
    assert mappings.span_commutation_failures() == ()
    cocone = mappings.cocone()
    assert cocone is not None and cocone.apex is family.categories["blend_vehicle"]
    by_name = {o.property_name: t.property_name for o, t in mappings.a_to_blend.object_map.items()}
    assert by_name == {"has_hull": "has_hull", "floats": "floats_rolls", "carries_cargo": "carries_cargo"}


def test_reconstruction_is_partial_not_exact_and_says_why():
    _, _, mappings = build()
    back = mappings.blend_to_a
    # has_engine comes only from input B, so the blend has no A preimage for it
    assert back.status is MappingStatus.PARTIAL and back.morphism is None
    assert back.exact_inverse is False
    unmapped = [d for d in back.diagnostics if d.code == "unmapped-object"]
    assert [d.subject for d in unmapped] == ["blend_to_a:has_engine"]
    assert "no contribution from input A" in unmapped[0].message
    assert back.provenance == MappingProvenance(ProvenanceSource.DERIVED, "inverse-of:a_to_blend")
    assert str(back.provenance) == "derived:inverse-of:a_to_blend"


def test_ambiguous_generic_property_is_reported_and_blocks_only_that_mapping():
    _, _, mappings = build(correspondences=parse_property_mappings(
        "((locomotion floats rolls) (locomotion has_hull has_engine) (hauling carries_cargo carries_cargo))"))
    assert mappings.generic_to_a.status is MappingStatus.AMBIGUOUS
    assert mappings.generic_to_a.morphism is None
    ambiguous = [d for d in mappings.generic_to_a.diagnostics if d.code == "ambiguous-target"]
    assert ambiguous and "floats" in ambiguous[0].message and "has_hull" in ambiguous[0].message
    assert mappings.cocone() is None


def test_colimit_first_match_is_flagged_and_breaks_commutation_visibly():
    blend = parse_vpredicate_space(
        "(Concept vehicle functional_use (V-predicate (Property ("
        "(has_hull (WorldSpecSet (blended)) 0.9) ((Unified floats rolls) (WorldSpecSet (blended)) 0.85) "
        "((Unified floats has_engine) (WorldSpecSet (blended)) 0.9) (carries_cargo (WorldSpecSet (blended)) 0.7)))))")
    _, _, mappings = build(blend=blend, correspondences=parse_property_mappings(
        "((g1 floats rolls) (g2 floats has_engine) (hauling carries_cargo carries_cargo))"))
    assert "ambiguous-correspondence" in codes(mappings.a_to_blend)
    failures = mappings.span_commutation_failures()
    assert failures and failures[0][0] == "g2"
    assert mappings.cocone() is None


def test_missing_target_property_is_invalid_with_a_diagnostic():
    blend = parse_vpredicate_space(
        "(Concept vehicle functional_use (V-predicate (Property ("
        "(has_hull (WorldSpecSet (blended)) 0.9) ((Unified floats rolls) (WorldSpecSet (blended)) 0.85) "
        "(carries_cargo (WorldSpecSet (blended)) 0.7)))))")
    _, _, mappings = build(blend=blend)
    assert mappings.b_to_blend.status is MappingStatus.INVALID      # has_engine is not in this blend
    assert "target-missing" in codes(mappings.b_to_blend)
    assert mappings.b_to_blend.morphism is None


def test_hom_preservation_violation_is_listed_per_pair():
    # has_hull holds only in another world, so the pushed relation has no shared world and is lost.
    blend = parse_vpredicate_space(
        "(Concept vehicle functional_use (V-predicate (Property ("
        "(has_hull (WorldSpecSet (elsewhere)) 0.9) (has_engine (WorldSpecSet (blended)) 0.9) "
        "((Unified floats rolls) (WorldSpecSet (blended)) 0.85) (carries_cargo (WorldSpecSet (blended)) 0.7)))))")
    _, _, mappings = build(blend=blend)
    mapping = mappings.a_to_blend
    assert mapping.status is MappingStatus.INVALID and mapping.morphism is None
    violation = [d for d in mapping.diagnostics if d.code == "hom-violation"]
    assert violation and violation[0].subject.startswith("a_to_blend:has_hull->")


def test_validator_helper_agrees_with_the_raising_validator():
    _, family, mappings = build()
    morphism = mappings.a_to_blend.morphism
    assert morphism.enrichment_violations() == ()
    morphism.validate_enrichment()
    # a deliberately wrong map: send floats to has_engine in the blend
    blend = family.categories["blend_vehicle"]
    wrong = dict(morphism.object_map)
    floats = next(o for o in wrong if o.property_name == "floats")
    wrong[floats] = next(o for o in blend.objects if o.property_name == "has_engine")
    bad = VMorphism("bad", morphism.source, blend, wrong, validate=False)
    assert bad.enrichment_violations()
    with pytest.raises(ValueError, match="does not preserve Hom"):
        bad.validate_enrichment()


def test_forward_provenance_names_its_producer_and_a_caller_can_override_it():
    assembled, family, mappings = build()
    assert mappings.generic_to_a.provenance == MappingProvenance(ProvenanceSource.GENERALIZER, "property-correspondences")
    assert mappings.a_to_blend.provenance == MappingProvenance(ProvenanceSource.COLIMIT, "property-map")
    curated = MappingProvenance(ProvenanceSource.EXTERNAL, "hand-curated")
    overridden = build_mappings(assembled, family, correspondence_provenance=curated)
    assert overridden.generic_to_a.provenance is curated and overridden.generic_to_b.provenance is curated
    assert overridden.a_to_blend.provenance.source is ProvenanceSource.COLIMIT


def test_a_blend_property_without_a_preimage_from_the_other_side_keeps_both_reconstructions_partial():
    _, _, mappings = build()
    for back, missing in ((mappings.blend_to_a, "has_engine"), (mappings.blend_to_b, "has_hull")):
        assert back.status is MappingStatus.PARTIAL and back.morphism is None and back.exact_inverse is False
        assert [d.subject.split(":")[1] for d in back.diagnostics if d.code == "unmapped-object"] == [missing]
