from __future__ import annotations

import io

from a_quantale_theoretic_approach.core_representation.product_quantale import (
    ProductQuantale,
)
from a_quantale_theoretic_approach.hom_extraction import (
    ConceptAtomspaceReader,
    ExtractionStatus,
    HomBuilder,
    HomExtractionRequest,
    PropertyObject,
    SpaceKind,
    normalize_raw_evidence,
    policies,
)


RAW = """
(isA feathered warm_blooded)
(source (isA feathered warm_blooded) bird)
(weight (isA feathered warm_blooded) 3)
(isA warm_blooded mobile)
(weight (isA warm_blooded mobile) 1)
(antonym feathered mobile)
(weight (antonym feathered mobile) 100)
"""
UNIVERSE = ("biological_world",)


def q(degree: float = 1.0):
    return ProductQuantale.from_worlds(UNIVERSE, degree, UNIVERSE)


def extraction_request():
    properties = tuple(
        PropertyObject(
            space_name="BirdProperties",
            concept_name="bird",
            property_name=name,
            perspective="taxonomic_kind",
            support=q(),
            provenance=("fixture",),
        )
        for name in ("feathered", "warm_blooded", "mobile")
    )
    return HomExtractionRequest(
        space_name="BirdProperties",
        concept_name="bird",
        space_kind=SpaceKind.INPUT,
        perspective="taxonomic_kind",
        universe=UNIVERSE,
        properties=properties,
    )


def by_name(request):
    return {item.property_name: item for item in request.properties}


def normalized(request):
    raw = ConceptAtomspaceReader(support_worlds=UNIVERSE).read_lines(
        io.StringIO(RAW), source_ref="fixture"
    )
    return normalize_raw_evidence(request, raw, policies["taxonomic_kind"])


def test_reader_streams_raw_weight_records():
    records = list(
        ConceptAtomspaceReader(support_worlds=UNIVERSE).read_lines(
            io.StringIO(RAW), source_ref="fixture"
        )
    )
    assert [(item.relation, item.source, item.target, item.weight) for item in records] == [
        ("isA", "feathered", "warm_blooded", 3.0),
        ("isA", "warm_blooded", "mobile", 1.0),
        ("antonym", "feathered", "mobile", 100.0),
    ]


def test_normalization_keeps_only_policy_relations_between_properties():
    request = extraction_request()
    evidence = normalized(request)
    assert [(item.relation, item.source.label, item.target.label) for item in evidence] == [
        ("isA", "feathered", "warm_blooded"),
        ("isA", "warm_blooded", "mobile"),
    ]
    assert all(item.provenance == ("fixture",) for item in evidence)


def test_builder_uses_property_objects_and_canonical_product_quantale():
    request = extraction_request()
    objects = by_name(request)
    result = HomBuilder().build(request, normalized(request))
    assert result.status is ExtractionStatus.COMPLETE
    assert result.category is not None
    assert result.category.object_set == frozenset(request.properties)
    assert "bird" not in {item.property_name for item in result.category.objects}
    assert result.category.hom(objects["feathered"], objects["feathered"]) == q(1.0)
    assert result.category.hom(objects["feathered"], objects["warm_blooded"]) == q(0.75)
    assert result.category.hom(objects["warm_blooded"], objects["mobile"]) == q(0.5)
    assert result.category.hom(objects["feathered"], objects["mobile"]) == q(0.375)
    assert result.traces[(objects["feathered"], objects["mobile"])][0].relations == (
        "isA",
        "isA",
    )
    result.category.validate_axioms()


def test_builder_joins_multiple_direct_evidence_and_bounds_traces():
    request = extraction_request()
    evidence = list(normalized(request))
    evidence.append(
        type(evidence[0])(
            evidence_id="second-edge",
            relation=evidence[0].relation,
            source=evidence[0].source,
            target=evidence[0].target,
            perspective=evidence[0].perspective,
            value=q(0.9),
            provenance=("second-source",),
            origin=evidence[0].origin,
        )
    )
    result = HomBuilder(max_traces_per_hom=1).build(request, evidence)
    objects = by_name(request)
    assert result.category is not None
    assert result.category.hom(objects["feathered"], objects["warm_blooded"]) == q(0.9)
    assert len(result.traces[(objects["feathered"], objects["warm_blooded"])]) == 1
    assert result.source_fingerprint


def test_composed_traces_are_individual_paths_and_order_independent():
    request = extraction_request()
    evidence = list(normalized(request))
    second_first_edge = type(evidence[0])(
        evidence_id="stronger-first-edge",
        relation=evidence[0].relation,
        source=evidence[0].source,
        target=evidence[0].target,
        perspective=evidence[0].perspective,
        value=q(0.9),
        provenance=("second-source",),
        origin=evidence[0].origin,
    )
    evidence.append(second_first_edge)

    forward = HomBuilder().build(request, evidence)
    reverse = HomBuilder().build(request, reversed(evidence))
    objects = by_name(request)
    key = (objects["feathered"], objects["mobile"])

    assert forward.category is not None
    assert reverse.category is not None
    assert forward.category.hom(*key) == q(0.45)
    assert forward.category.hom(*key) == reverse.category.hom(*key)
    assert forward.traces[key] == reverse.traces[key]
    # The strongest path is 0.9 tensor 0.5.  It must not claim the joined
    # closure value unless that value was produced by this actual path.
    assert forward.traces[key][0].value == q(0.45)
    assert forward.traces[key][0].evidence_ids == (
        "stronger-first-edge",
        evidence[1].evidence_id,
    )


def test_composed_provenance_paths_are_simple_and_configurably_bounded():
    request = extraction_request()
    evidence = normalized(request)
    objects = by_name(request)
    result = HomBuilder(max_path_length=1).build(request, evidence)

    assert result.category is not None
    assert result.category.hom(objects["feathered"], objects["mobile"]) == q(0.375)
    assert (objects["feathered"], objects["mobile"]) not in result.traces
