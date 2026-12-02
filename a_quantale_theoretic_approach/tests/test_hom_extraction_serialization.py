from __future__ import annotations

import io
import json

from a_quantale_theoretic_approach.core_representation.product_quantale import (
    ProductQuantale,
)
from a_quantale_theoretic_approach.hom_extraction import (
    ConceptAtomspaceReader,
    EvidenceOrigin,
    HomBuilder,
    HomExtractionRequest,
    PropertyObject,
    RelationshipEvidence,
    SpaceKind,
    category_to_metta,
    evidence_from_dict,
    evidence_to_dict,
    normalize_raw_evidence,
    policies,
    read_result_json,
    request_from_dict,
    request_to_dict,
    result_from_dict,
    result_to_dict,
    result_to_metta,
    write_result_json,
)
from a_quantale_theoretic_approach.hom_extraction.cli import main as cli_main


UNIVERSE = ("functional_world", "physical_world")
RAW = """
(weight (capableOf has_wings flies) 3)
(weight (hasPrerequisite flies has_wings) 1)
"""


def build_fixture():
    support = ProductQuantale.unit(UNIVERSE)
    properties = tuple(
        PropertyObject(
            space_name="BirdFunctions",
            concept_name="bird",
            property_name=name,
            perspective="functional_use",
            support=support,
            provenance=(f"fixture:{name}",),
        )
        for name in ("has_wings", "flies")
    )
    request = HomExtractionRequest(
        space_name="BirdFunctions",
        concept_name="bird",
        space_kind=SpaceKind.INPUT,
        perspective="functional_use",
        universe=UNIVERSE,
        properties=properties,
    )
    raw = ConceptAtomspaceReader(support_worlds=UNIVERSE).read_lines(
        io.StringIO(RAW), source_ref="fixture"
    )
    evidence = normalize_raw_evidence(request, raw, policies["functional_use"])
    return request, evidence, HomBuilder().build(request, evidence)


def test_request_and_evidence_contracts_round_trip():
    request, evidence, _ = build_fixture()
    loaded_request = request_from_dict(request_to_dict(request))
    loaded_evidence = evidence_from_dict(evidence_to_dict(evidence[0]), loaded_request)
    assert loaded_request == request
    assert evidence_to_dict(loaded_evidence) == evidence_to_dict(evidence[0])


def test_result_json_round_trip_is_versioned_and_deterministic(tmp_path):
    _, _, result = build_fixture()
    path = tmp_path / "hom-result.json"
    write_result_json(result, path)
    first_text = path.read_text(encoding="utf-8")
    loaded = read_result_json(path)
    write_result_json(loaded, path)
    assert path.read_text(encoding="utf-8") == first_text
    assert result_to_dict(loaded) == result_to_dict(result)
    assert json.loads(first_text)["schema"] == "hom-extraction-result/v1"


def test_result_dict_rejects_unknown_schema():
    _, _, result = build_fixture()
    value = result_to_dict(result)
    value["schema"] = "hom-extraction-result/v999"
    try:
        result_from_dict(value)
    except ValueError as error:
        assert "schema" in str(error)
    else:
        raise AssertionError("unknown schema was accepted")


def test_metta_uses_standard_vcategory_q_shape_and_property_objects():
    _, _, result = build_fixture()
    assert result.category is not None
    category = category_to_metta(result.category)
    artifact = result_to_metta(result)
    assert category.startswith("(VCategory BirdFunctions")
    assert "(has_wings flies (Q (functional_world physical_world) 0.75))" in category
    assert "(bird bird" not in category
    assert "(HomExtractionResult complete (VCategory" in artifact


def test_evidence_round_trip_preserves_origin_and_evaluation_perspective():
    request, _, _ = build_fixture()
    source, target = request.properties
    evidence = RelationshipEvidence(
        evidence_id="generated-edge",
        relation="enables",
        source=source,
        target=target,
        perspective="functional_use",
        evaluation_perspective="physical_context",
        value=ProductQuantale.from_worlds(
            ("functional_world",), 0.8, request.universe
        ),
        provenance=("generated:test",),
        origin=EvidenceOrigin.GENERATED,
    )
    loaded = evidence_from_dict(evidence_to_dict(evidence), request)
    assert loaded.origin is EvidenceOrigin.GENERATED
    assert loaded.evaluation_perspective == "physical_context"


def test_compatibility_cli_emits_json_and_metta_artifacts(tmp_path):
    source = tmp_path / "relations.metta"
    json_path = tmp_path / "result.json"
    metta_path = tmp_path / "result.metta"
    source.write_text(RAW, encoding="utf-8")
    assert (
        cli_main(
            [
                str(source),
                "--name",
                "BirdFunctions",
                "--concept",
                "bird",
                "--perspective",
                "functional_use",
                "--properties",
                "has_wings",
                "flies",
                "--world",
                "functional_world",
                "--world",
                "physical_world",
                "--json",
                str(json_path),
                "--metta",
                str(metta_path),
            ]
        )
        == 0
    )
    assert read_result_json(json_path).category is not None
    assert metta_path.read_text(encoding="utf-8").startswith("(HomExtractionResult complete")
