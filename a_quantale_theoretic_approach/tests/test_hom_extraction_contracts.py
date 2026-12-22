from __future__ import annotations

import pytest

from a_quantale_theoretic_approach.core_representation.product_quantale import (
    ProductQuantale,
)
from a_quantale_theoretic_approach.core_representation.v_enriched import VCategory
from a_quantale_theoretic_approach.hom_extraction import (
    EvidenceOrigin,
    ExtractionStatus,
    HomExtractionRequest,
    HomExtractionResult,
    HomTrace,
    PropertyObject,
    RelationshipEvidence,
    SpaceKind,
)


UNIVERSE = ("physical_world", "functional_world")


def q(worlds, degree):
    return ProductQuantale.from_worlds(worlds, degree, UNIVERSE)


def prop(name: str, *, space: str = "BirdInput", concept: str = "bird"):
    return PropertyObject(
        space_name=space,
        concept_name=concept,
        property_name=name,
        perspective="functional_use",
        support=q(UNIVERSE, 0.8),
        provenance=("fixture",),
    )


def request(*properties: PropertyObject):
    return HomExtractionRequest(
        space_name="BirdInput",
        concept_name="bird",
        space_kind=SpaceKind.INPUT,
        perspective="functional_use",
        universe=UNIVERSE,
        properties=properties,
    )


def test_property_identity_is_metadata_based_not_quantale_based():
    first = prop("flies")
    second = PropertyObject(
        space_name="BirdInput",
        concept_name="bird",
        property_name="flies",
        perspective="functional_use",
        support=q(("functional_world",), 0.2),
    )
    assert first == second
    assert first.key == ("BirdInput", "bird", "functional_use", "flies")


def test_request_requires_property_metadata_and_universe_to_match():
    with pytest.raises(ValueError, match="metadata"):
        request(prop("flies", space="OtherInput"))
    incompatible = PropertyObject(
        space_name="BirdInput",
        concept_name="bird",
        property_name="flies",
        perspective="functional_use",
        support=ProductQuantale.from_worlds(("other",), 0.8, ("other",)),
    )
    with pytest.raises(ValueError, match="universe"):
        request(incompatible)


def test_relationship_evidence_exposes_worlds_strength_origin_and_provenance():
    source = prop("has_wings")
    target = prop("flies")
    evidence = RelationshipEvidence(
        evidence_id="edge-1",
        relation="enables",
        source=source,
        target=target,
        perspective="functional_use",
        evaluation_perspective="physical_context",
        value=q(("functional_world",), 0.75),
        provenance=("concept-atomspace:edge-1",),
        origin=EvidenceOrigin.ASSERTED,
    )
    assert {world.label for world in evidence.worlds} == {"functional_world"}
    assert evidence.strength == 0.75
    assert evidence.origin is EvidenceOrigin.ASSERTED


def test_relationship_evidence_rejects_cross_space_hom_endpoints():
    with pytest.raises(ValueError, match="one space"):
        RelationshipEvidence(
            evidence_id="edge-1",
            relation="enables",
            source=prop("has_wings"),
            target=prop("flies", space="OtherInput"),
            perspective="functional_use",
            value=q(("functional_world",), 0.75),
            provenance=("fixture",),
            origin=EvidenceOrigin.ASSERTED,
        )


def test_result_distinguishes_complete_incomplete_and_blocked_outcomes():
    flies = prop("flies")
    extraction_request = request(flies)
    category = VCategory(
        "BirdInput",
        (flies,),
        {(flies, flies): ProductQuantale.unit(UNIVERSE)},
        universe=UNIVERSE,
    )
    trace = HomTrace(
        nodes=(flies,),
        relations=("identity",),
        evidence_ids=(),
        value=ProductQuantale.unit(UNIVERSE),
    )
    complete = HomExtractionResult(
        request=extraction_request,
        status=ExtractionStatus.COMPLETE,
        category=category,
        traces={(flies, flies): (trace,)},
    )
    incomplete = HomExtractionResult(
        request=extraction_request,
        status=ExtractionStatus.INCOMPLETE,
        category=category,
        diagnostics=("missing relationship evidence",),
    )
    blocked = HomExtractionResult(
        request=extraction_request,
        status=ExtractionStatus.BLOCKED,
        category=None,
        diagnostics=("world universe unavailable",),
    )
    assert complete.status is ExtractionStatus.COMPLETE
    assert incomplete.diagnostics
    assert blocked.category is None
    with pytest.raises(ValueError, match="complete"):
        HomExtractionResult(
            request=extraction_request,
            status=ExtractionStatus.COMPLETE,
            category=None,
        )
