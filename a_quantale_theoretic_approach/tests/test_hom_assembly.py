"""#124 gap: generic and blend construction inputs, parsing, and the world rewrite."""

from __future__ import annotations

import pytest

from hom_fixtures import (
    BLEND_VP, TRUTH, provider, spaces_inputs,
)
from a_quantale_theoretic_approach.hom_extraction import EvidenceOrigin, ExtractionStatus
from a_quantale_theoretic_approach.hom_extraction.assembly import (
    assemble_spaces, blend_property_name, colimit_naming, parse_property_mappings,
    parse_vpredicate_space,
)
from a_quantale_theoretic_approach.hom_extraction.world_clusters import (
    WorldClusterMap, WorldRole,
)


def test_world_rewrite_is_first_match_with_identity_for_unlisted_worlds():
    clusters = WorldClusterMap.from_metta("((vehicle blended (boat car)) (g2 other (ferry)))")
    assert clusters.rewrite("boat", WorldRole.SOURCE) == "blended"
    assert clusters.rewrite("vehicle", WorldRole.GENERIC) == "blended"
    assert clusters.rewrite("elsewhere", WorldRole.SOURCE) == "elsewhere"
    assert clusters.rewrite("boat", WorldRole.BLEND) == "boat"
    assert WorldClusterMap.from_metta("()").clusters == ()


def test_vpredicate_parser_handles_unified_names_and_both_layouts():
    blend = parse_vpredicate_space(BLEND_VP)
    assert [p.name for p in blend.properties] == ["has_hull", "has_engine", "floats_rolls", "carries_cargo"]
    flat = parse_vpredicate_space(
        "(Concept c (V-predicate (Property (p1 (WorldSpecSet (w)) 0.5) (p2 (WorldSpecSet ((w))) 0.4))))")
    assert [(p.name, p.worlds) for p in flat.properties] == [("p1", ("w",)), ("p2", ("w",))]
    assert blend_property_name("x", "x") == "x" and blend_property_name("a", "b") == "a_b"


def test_colimit_naming_follows_first_match_and_exposes_ambiguity():
    naming = colimit_naming(parse_property_mappings("((g1 a b1) (g2 a b2))"))
    assert naming.blend_name_a("a") == "a_b1"          # first triple wins, as in the colimit
    assert naming.a_partners["a"] == ("b1", "b2")      # ambiguity stays visible
    assert naming.blend_name_b("b2") == "a_b2"
    assert naming.blend_name_a("untouched") == "untouched"


def test_assembly_puts_every_space_in_blend_worlds_and_pushes_evidence_forward():
    assembled = assemble_spaces(**spaces_inputs(), provider=provider())
    assert not assembled.blocked
    family = assembled.build_family()
    assert {w.label for w in family.universe} == {"blended"}
    assert family.status is ExtractionStatus.COMPLETE
    names = assembled.names
    blend = family.categories[names.blend]
    by_name = {o.property_name: o for o in blend.objects}
    assert set(by_name) == {"has_hull", "has_engine", "floats_rolls", "carries_cargo"}
    # A's has_hull -> floats and B's has_engine -> rolls both land on floats_rolls
    assert blend.hom(by_name["has_hull"], by_name["floats_rolls"]).tv.value == pytest.approx(TRUTH.degree)
    assert blend.hom(by_name["has_engine"], by_name["floats_rolls"]).tv.value == pytest.approx(TRUTH.degree)
    # composition through the merged property: has_hull -> floats_rolls -> carries_cargo
    assert blend.hom(by_name["has_hull"], by_name["carries_cargo"]).tv.value == pytest.approx(TRUTH.degree ** 2)
    generated = [e for e in assembled.inputs[3].evidence]
    assert generated and all(e.origin is EvidenceOrigin.GENERATED for e in generated)
    # the generic space is discrete: identities only
    generic = family.categories[names.generic]
    assert {o.property_name for o in generic.objects} == {"locomotion", "hauling"}
    assert len(generic.homs) == 2


def test_missing_provider_is_incomplete_not_fabricated():
    assembled = assemble_spaces(**spaces_inputs(), provider=None)
    family = assembled.build_family()
    assert family.status is ExtractionStatus.INCOMPLETE
    codes = {d.code for d in assembled.diagnostics}
    assert {"no-evidence-provider", "no-relation-evidence"} <= codes
    blend = family.categories[assembled.names.blend]
    assert len(blend.homs) == len(list(blend.objects))   # identities only


def test_no_correspondences_blocks_with_explicit_diagnostic():
    args = spaces_inputs()
    args["correspondences"] = ()
    assembled = assemble_spaces(**args, provider=provider())
    assert assembled.blocked
    assert [d.code for d in assembled.diagnostics] == ["no-property-correspondences"]
    with pytest.raises(ValueError):
        assembled.build_family()


def test_properties_shared_by_name_without_a_correspondence_are_warned():
    args = spaces_inputs()
    args["correspondences"] = parse_property_mappings("((locomotion floats rolls))")
    warned = [d for d in assemble_spaces(**args, provider=provider()).diagnostics if d.code == "implicit-name-merge"]
    assert [d.subject for d in warned] == ["carries_cargo"]
    clean = assemble_spaces(**spaces_inputs(), provider=provider())
    assert "implicit-name-merge" not in {d.code for d in clean.diagnostics}


def test_many_source_worlds_collapse_into_one_blend_world_and_unlisted_worlds_stay():
    clusters = WorldClusterMap.from_metta("((vehicle blended (boat car)) (g2 other (ferry)))")
    worlds = ["boat", "car", "elsewhere"]
    assert clusters.rewrite_worlds(worlds, WorldRole.SOURCE) == ("blended", "elsewhere")
    assert clusters.merged_count(worlds, WorldRole.SOURCE) == 1
    assert clusters.rewrite_worlds(["vehicle", "boat"], WorldRole.GENERIC) == ("blended",)
    assert clusters.merged_count(["blended"], WorldRole.BLEND) == 0
