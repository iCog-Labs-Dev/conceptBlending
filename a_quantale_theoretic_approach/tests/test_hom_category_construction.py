from __future__ import annotations

import json

import pytest

from a_quantale_theoretic_approach.core_representation.product_quantale import (
    ProductQuantale,
)
from a_quantale_theoretic_approach.core_representation.v_enriched import VCategory
from a_quantale_theoretic_approach.hom_extraction import (
    EnrichedCategoryFamily,
    EvidenceOrigin,
    ExtractionStatus,
    HomConstructionInput,
    HomExtractionRequest,
    PerspectiveHomConstructor,
    PropertyObject,
    RelationshipEvidence,
    SpaceKind,
    family_from_dict,
    family_to_dict,
    family_to_metta,
    read_family_json,
    write_family_json,
)


def construction_input(
    space_name: str,
    kind: SpaceKind,
    world: str,
    *,
    perspective: str = "functional_use",
    status: ExtractionStatus = ExtractionStatus.COMPLETE,
) -> HomConstructionInput:
    universe = (world,)
    properties = tuple(
        PropertyObject(
            space_name=space_name,
            concept_name=space_name.lower(),
            property_name=f"{space_name.lower()}_{suffix}",
            perspective=perspective,
            support=ProductQuantale.unit(universe),
            provenance=(f"fixture:{space_name}",),
        )
        for suffix in ("source", "target")
    )
    request = HomExtractionRequest(
        space_name=space_name,
        concept_name=space_name.lower(),
        space_kind=kind,
        perspective=perspective,
        universe=universe,
        properties=properties,
    )
    evidence = (
        RelationshipEvidence(
            evidence_id=f"edge_{space_name.lower()}",
            relation="enables",
            source=properties[0],
            target=properties[1],
            perspective=perspective,
            value=ProductQuantale.from_worlds(universe, 0.8, universe),
            provenance=(f"fixture:{space_name}:edge",),
            origin=EvidenceOrigin.ASSERTED,
        ),
    )
    diagnostics = () if status is ExtractionStatus.COMPLETE else (f"{status.value} fixture",)
    return HomConstructionInput(request, evidence, status, diagnostics)


def full_construction() -> tuple[HomConstructionInput, ...]:
    return (
        construction_input("InputA", SpaceKind.INPUT, "world_a"),
        construction_input("InputB", SpaceKind.INPUT, "world_b"),
        construction_input("Generic", SpaceKind.GENERIC, "world_generic"),
        construction_input("Blend", SpaceKind.BLEND, "world_blend"),
    )


def test_builds_input_generic_and_blend_categories_over_one_universe():
    family = PerspectiveHomConstructor().build(reversed(full_construction()))
    expected_worlds = {"world_a", "world_b", "world_generic", "world_blend"}

    assert isinstance(family, EnrichedCategoryFamily)
    assert family.status is ExtractionStatus.COMPLETE
    assert len(family.input_results) == 2
    assert len(family.generic_results) == 1
    assert len(family.blend_results) == 1
    family.validate_role_coverage()
    assert {world.label for world in family.universe} == expected_worlds
    assert tuple(family.results) == ("Blend", "Generic", "InputA", "InputB")

    for result in family.results.values():
        assert result.category is not None
        category = result.category
        assert {world.label for world in category.universe} == expected_worlds
        for source in category.objects:
            for target in category.objects:
                assert category.hom(source, target).universal_set == category.universe
        source, target = category.objects
        assert category.hom(source, source) == ProductQuantale.unit(family.universe)
        assert category.hom(source, target).tv.value == pytest.approx(0.8)
        assert category.hom(target, source) == ProductQuantale.bottom(family.universe)


def test_normalized_universe_participates_in_source_fingerprint():
    one_space = construction_input("InputA", SpaceKind.INPUT, "world_a")
    first = PerspectiveHomConstructor().build((one_space,))
    expanded = PerspectiveHomConstructor().build(
        (one_space, construction_input("InputB", SpaceKind.INPUT, "world_b"))
    )
    assert (
        first.results["InputA"].source_fingerprint
        != expanded.results["InputA"].source_fingerprint
    )


def test_propagates_incomplete_and_blocked_spaces_without_using_bottom_as_failure():
    spaces = list(full_construction())
    spaces[1] = construction_input(
        "InputB",
        SpaceKind.INPUT,
        "world_b",
        status=ExtractionStatus.INCOMPLETE,
    )
    incomplete = PerspectiveHomConstructor().build(spaces)
    assert incomplete.status is ExtractionStatus.INCOMPLETE
    assert incomplete.results["InputB"].category is not None

    spaces[-1] = construction_input(
        "Blend",
        SpaceKind.BLEND,
        "world_blend",
        status=ExtractionStatus.BLOCKED,
    )
    blocked = PerspectiveHomConstructor().build(spaces)
    assert blocked.status is ExtractionStatus.BLOCKED
    assert blocked.results["Blend"].category is None
    assert blocked.results["InputA"].category is not None


def test_rejects_mixed_perspectives_duplicate_spaces_and_missing_roles():
    constructor = PerspectiveHomConstructor()
    first = construction_input("InputA", SpaceKind.INPUT, "world_a")
    other_perspective = construction_input(
        "InputB",
        SpaceKind.INPUT,
        "world_b",
        perspective="structural_composition",
    )
    with pytest.raises(ValueError, match="one requested perspective"):
        constructor.build((first, other_perspective))
    with pytest.raises(ValueError, match="unique"):
        constructor.build((first, first))
    with pytest.raises(ValueError, match="at least 2 input"):
        constructor.build((first,)).validate_role_coverage()


def test_enriched_validation_rejects_invalid_identity_and_composition():
    item = construction_input("InputA", SpaceKind.INPUT, "world_a")
    request = item.request
    source, target = request.properties
    with pytest.raises(ValueError, match="identity axiom"):
        VCategory(
            "InvalidIdentity",
            request.properties,
            {},
            universe=request.universe,
        )

    middle = PropertyObject(
        space_name=request.space_name,
        concept_name=request.concept_name,
        property_name="inputa_middle",
        perspective=request.perspective,
        support=ProductQuantale.unit(request.universe),
    )
    objects = (source, middle, target)
    unit = ProductQuantale.unit(request.universe)
    homs = {(obj, obj): unit for obj in objects}
    homs[(source, middle)] = ProductQuantale.from_worlds(request.universe, 0.9, request.universe)
    homs[(middle, target)] = ProductQuantale.from_worlds(request.universe, 0.8, request.universe)
    with pytest.raises(ValueError, match="composition axiom"):
        VCategory(
            "InvalidComposition",
            objects,
            homs,
            universe=request.universe,
        )


def test_family_artifact_round_trips_deterministically_to_json_and_metta(tmp_path):
    family = PerspectiveHomConstructor().build(full_construction())
    path = tmp_path / "category-family.json"
    write_family_json(family, path)
    first = path.read_text(encoding="utf-8")
    loaded = read_family_json(path)
    write_family_json(loaded, path)

    assert path.read_text(encoding="utf-8") == first
    assert family_to_dict(loaded) == family_to_dict(family)
    assert json.loads(first)["schema"] == "hom-category-family/v1"
    assert family_from_dict(json.loads(first)).status is ExtractionStatus.COMPLETE

    metta = family_to_metta(family)
    assert metta.startswith(
        "(EnrichedCategoryFamily functional_use complete (Universe ("
    )
    assert "(SpaceResult InputA (HomExtractionResult complete (VCategory InputA" in metta
