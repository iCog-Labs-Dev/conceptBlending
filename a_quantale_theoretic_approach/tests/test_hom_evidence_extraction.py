from __future__ import annotations

import json
from pathlib import Path

import pytest

from a_quantale_theoretic_approach.hom_extraction import (
    CanonicalJsonlEvidenceProvider,
    EvidenceOrigin,
    EvidenceTruth,
    ExtractionStatus,
    InMemoryEvidenceProvider,
    MettaVPredicateEvidenceProvider,
    PathMapEvidenceProvider,
    PerspectiveEvidenceExtractor,
    PropertyEvidence,
    ProviderRelationEvidence,
    SpaceKind,
    WorldSupportEvidence,
)
from a_quantale_theoretic_approach.hom_extraction.cli import main as cli_main


TRUTH = EvidenceTruth(0.9, 0.8)


def prop(evidence_id: str, property_id: str, name: str, provenance: str = "fixture"):
    return PropertyEvidence(
        evidence_id,
        property_id,
        "robot",
        name,
        "functional_use",
        TRUTH,
        (provenance,),
        EvidenceOrigin.ASSERTED,
    )


def world(
    evidence_id: str,
    property_id: str,
    *,
    perspective: str = "functional_use",
    provenance: str = "fixture",
):
    return WorldSupportEvidence(
        evidence_id,
        property_id,
        "laboratory",
        perspective,
        EvidenceTruth(0.8, 0.75),
        (provenance,),
        EvidenceOrigin.ASSERTED,
    )


def relation(
    evidence_id: str,
    *,
    target: str = "acting",
    strength: float = 0.75,
    provenance: str = "fixture",
):
    return ProviderRelationEvidence(
        evidence_id,
        "capable_of",
        "sensing",
        target,
        "functional_use",
        EvidenceTruth(strength, 0.8),
        (provenance,),
        EvidenceOrigin.ASSERTED,
        "behavioral_process",
    )


def prepare(provider):
    return PerspectiveEvidenceExtractor(provider).prepare(
        space_name="RobotInput",
        concept_name="robot",
        space_kind=SpaceKind.INPUT,
        perspective="functional_use",
    )


def semantic_signature(result):
    assert result.request is not None
    return (
        tuple(item.property_name for item in result.request.properties),
        tuple(world.label for world in result.request.universe),
        tuple(
            (
                item.relation,
                item.source.property_name,
                item.target.property_name,
                tuple(sorted(world.label for world in item.worlds)),
            )
            for item in result.evidence
        ),
    )


def canonical_records():
    provenance = {
        "source": "fixture",
        "source_record_id": "record",
        "source_uri": "https://example.test/fixture",
        "source_version": "1",
        "license": "MIT",
        "transformation": "fixture_transform",
        "origin": "asserted",
    }
    truth = {"strength": 0.9, "confidence": 0.8}
    return [
        {
            "contract_version": "v-predicate/1",
            "kind": "has_scoped_property",
            "evidence_id": "prop_sensing",
            "edge_id": "prop_sensing",
            "concept": "robot",
            "perspective": "functional_use",
            "property_id": "property_sensing",
            "property_name": "sensing",
            "truth": truth,
            "provenance": provenance,
        },
        {
            "contract_version": "v-predicate/1",
            "kind": "has_scoped_property",
            "evidence_id": "prop_acting",
            "edge_id": "prop_acting",
            "concept": "robot",
            "perspective": "functional_use",
            "property_id": "property_acting",
            "property_name": "acting",
            "truth": truth,
            "provenance": provenance,
        },
        {
            "contract_version": "v-predicate/1",
            "kind": "scoped_property_holds_in",
            "evidence_id": "world_sensing",
            "edge_id": "world_sensing",
            "property_id": "property_sensing",
            "perspective": "spatial_context",
            "world": "laboratory",
            "truth": {"strength": 0.8, "confidence": 0.75},
            "provenance": provenance,
        },
        {
            "contract_version": "v-predicate/1",
            "kind": "scoped_property_holds_in",
            "evidence_id": "world_acting",
            "edge_id": "world_acting",
            "property_id": "property_acting",
            "perspective": "functional_use",
            "world": "laboratory",
            "truth": {"strength": 0.8, "confidence": 0.75},
            "provenance": provenance,
        },
        {
            "contract_version": "v-predicate/1",
            "kind": "has_predicate",
            "evidence_id": "relation_capable",
            "edge_id": "relation_capable",
            "concept": "robot",
            "perspective": "functional_use",
            "predicate": "(capable_of sensing acting)",
            "truth": {"strength": 0.75, "confidence": 0.8},
            "provenance": provenance,
        },
    ]


def write_jsonl(path: Path) -> None:
    path.write_text(
        "".join(json.dumps(item, sort_keys=True) + "\n" for item in canonical_records()),
        encoding="utf-8",
    )


def write_metta(path: Path) -> None:
    lines: list[str] = []
    for record in canonical_records():
        if record["kind"] == "has_scoped_property":
            expression = (
                f"(has_scoped_property {record['edge_id']} {record['concept']} "
                f"{record['perspective']} {record['property_id']} {record['property_name']})"
            )
        elif record["kind"] == "scoped_property_holds_in":
            expression = (
                f"(scoped_property_holds_in {record['edge_id']} {record['property_id']} "
                f"{record['perspective']} {record['world']})"
            )
        else:
            expression = (
                f"(has_predicate {record['edge_id']} {record['concept']} "
                f"{record['perspective']} {record['predicate']})"
            )
        truth = record["truth"]
        lines.append(
            f"(: {record['evidence_id']} (≞ {expression} "
            f"(stv {truth['strength']} {truth['confidence']})))"
        )
        provenance = record["provenance"]
        lines.append(
            f"(: {record['evidence_id']}_provenance "
            f"(≞ (evidence_provenance {record['evidence_id']} fixture \"record\" "
            f"\"https://example.test/fixture\" \"1\" \"MIT\" fixture_transform "
            f"{provenance['origin']}) (stv 1 1)))"
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def pathmap_provider(tmp_path: Path):
    index = tmp_path / "index"
    index.mkdir(exist_ok=True)
    executable = tmp_path / "pathmap"
    executable.touch()

    def row(family, feature, evidence, *, world_value="-", evaluation="-"):
        return (
            f"concept=robot\tfamily={family}\tfeature={feature}\tworld={world_value}"
            f"\tevaluation_perspective={evaluation}\tstrength=0.800\tconfidence=0.750"
            f"\tpayload=-\tevidence={evidence}\torigin=asserted\tprovenance=fixture"
        )

    def runner(command):
        operation = command[1]
        if operation == "properties":
            return "\n".join(
                (
                    row("property", "sensing", "prop_sensing"),
                    row("property", "acting", "prop_acting"),
                )
            )
        if operation == "worlds":
            property_name = command[command.index("--property") + 1]
            evaluation = "spatial_context" if property_name == "sensing" else "functional_use"
            return row(
                "property-world",
                property_name,
                f"world_{property_name}",
                world_value="laboratory",
                evaluation=evaluation,
            )
        return row(
            "predicate",
            "(capable_of sensing acting)",
            "relation_capable",
        )

    return PathMapEvidenceProvider(index, executable=executable, runner=runner)


def test_derives_objects_worlds_merges_duplicates_and_preserves_context():
    provider = InMemoryEvidenceProvider(
        property_records=(
            prop("p1", "property_sensing", "sensing", "source-a"),
            prop("p2", "property_sensing_2", "sensing", "source-b"),
            prop("p3", "property_acting", "acting"),
        ),
        world_records=(
            world("w1", "property_sensing", perspective="spatial_context"),
            world("w2", "property_sensing_2", perspective="spatial_context"),
            world("w3", "property_acting"),
        ),
        relation_records=(
            relation("r1", strength=0.5, provenance="relation-a"),
            relation("r2", strength=0.9, provenance="relation-b"),
        ),
    )
    result = prepare(provider)
    assert result.status is ExtractionStatus.COMPLETE
    assert result.request is not None
    assert [item.property_name for item in result.request.properties] == ["acting", "sensing"]
    sensing = next(item for item in result.request.properties if item.property_name == "sensing")
    assert sensing.world_contexts == (("spatial_context", "laboratory"),)
    assert {"source-a", "source-b"}.issubset(sensing.provenance)
    assert len(result.evidence) == 1
    assert result.evidence[0].evidence_id.startswith("merged_")
    assert {"relation-a", "relation-b"}.issubset(result.evidence[0].provenance)
    assert result.evidence[0].evaluation_perspective == "behavioral_process"


def test_reports_missing_and_unsupported_evidence_explicitly():
    missing_world_provider = InMemoryEvidenceProvider(
        property_records=(prop("p1", "property_sensing", "sensing"),),
    )
    blocked = prepare(missing_world_provider)
    assert blocked.status is ExtractionStatus.BLOCKED
    assert blocked.request is None
    assert {item.code for item in blocked.diagnostics} == {"missing-world-universe"}

    unsupported_provider = InMemoryEvidenceProvider(
        property_records=(
            prop("p1", "property_sensing", "sensing"),
            prop("p2", "property_acting", "acting"),
        ),
        world_records=(world("w1", "property_sensing"), world("w2", "property_acting")),
        relation_records=(relation("bad", target="unknown_property"),),
    )
    incomplete = prepare(unsupported_provider)
    assert incomplete.status is ExtractionStatus.INCOMPLETE
    assert incomplete.evidence == ()
    assert {item.code for item in incomplete.diagnostics} == {
        "unsupported-relation-endpoint"
    }


def test_filters_irrelevant_perspectives_and_can_disable_cross_perspective_worlds():
    provider = InMemoryEvidenceProvider(
        property_records=(
            prop("p1", "property_sensing", "sensing"),
            prop("p2", "property_acting", "acting"),
            PropertyEvidence(
                "irrelevant_property",
                "irrelevant_property",
                "robot",
                "red",
                "descriptive_property",
                TRUTH,
                ("fixture",),
                EvidenceOrigin.ASSERTED,
            ),
        ),
        world_records=(
            world("w1", "property_sensing", perspective="spatial_context"),
            world("w2", "property_acting"),
        ),
        relation_records=(
            relation("r1"),
            ProviderRelationEvidence(
                "irrelevant_relation",
                "has_property",
                "sensing",
                "acting",
                "descriptive_property",
                TRUTH,
                ("fixture",),
                EvidenceOrigin.ASSERTED,
            ),
        ),
    )
    cross = prepare(provider)
    assert semantic_signature(cross)[0] == ("acting", "sensing")
    assert len(cross.evidence) == 1

    strict = PerspectiveEvidenceExtractor(provider).prepare(
        space_name="RobotInput",
        concept_name="robot",
        space_kind=SpaceKind.INPUT,
        perspective="functional_use",
        include_cross_perspective_worlds=False,
    )
    assert strict.status is ExtractionStatus.INCOMPLETE
    assert strict.excluded_worlds == 1
    assert "missing-world-support" in {item.code for item in strict.diagnostics}


def test_jsonl_metta_pathmap_and_memory_providers_have_semantic_parity(tmp_path):
    jsonl_path = tmp_path / "canonical_records.jsonl"
    metta_path = tmp_path / "facts.metta"
    write_jsonl(jsonl_path)
    write_metta(metta_path)
    memory = InMemoryEvidenceProvider(
        property_records=(
            prop("prop_sensing", "property_sensing", "sensing"),
            prop("prop_acting", "property_acting", "acting"),
        ),
        world_records=(
            world("world_sensing", "property_sensing", perspective="spatial_context"),
            world("world_acting", "property_acting"),
        ),
        relation_records=(relation("relation_capable"),),
    )
    providers = (
        memory,
        CanonicalJsonlEvidenceProvider(jsonl_path),
        MettaVPredicateEvidenceProvider((metta_path,)),
        pathmap_provider(tmp_path),
    )
    results = tuple(prepare(provider) for provider in providers)
    assert all(result.status is ExtractionStatus.COMPLETE for result in results)
    assert len({semantic_signature(result) for result in results}) == 1
    for result in results:
        assert result.request is not None
        sensing = next(
            item for item in result.request.properties if item.property_name == "sensing"
        )
        assert ("spatial_context", "laboratory") in sensing.world_contexts


def test_canonical_cli_no_longer_requires_manual_properties_or_worlds(tmp_path):
    jsonl_path = tmp_path / "canonical_records.jsonl"
    artifact = tmp_path / "hom.json"
    write_jsonl(jsonl_path)
    assert (
        cli_main(
            [
                str(jsonl_path),
                "--concept",
                "robot",
                "--perspective",
                "functional_use",
                "--json",
                str(artifact),
            ]
        )
        == 0
    )
    payload = json.loads(artifact.read_text(encoding="utf-8"))
    assert payload["request"]["properties"]
    assert payload["request"]["universe"]


def test_jsonl_provider_rejects_unsupported_contract(tmp_path):
    path = tmp_path / "bad.jsonl"
    record = canonical_records()[0]
    record["contract_version"] = "v-predicate/999"
    path.write_text(json.dumps(record) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="unsupported contract"):
        tuple(CanonicalJsonlEvidenceProvider(path).properties("robot", "functional_use"))
