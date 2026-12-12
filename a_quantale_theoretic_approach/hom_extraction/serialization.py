"""Versioned JSON artifacts and PeTTa-compatible Hom result serialization."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

from a_quantale_theoretic_approach.core_representation.product_quantale import (
    ProductQuantale,
)
from a_quantale_theoretic_approach.core_representation.v_enriched import VCategory
from a_quantale_theoretic_approach.core_representation.world_atom import (
    WorldAtom,
    metta_atom,
)

from .contracts import (
    EvidenceOrigin,
    ExtractionStatus,
    HomExtractionRequest,
    HomExtractionResult,
    HomTrace,
    PropertyObject,
    RelationshipEvidence,
    SpaceKind,
)
from .construction import EnrichedCategoryFamily


RESULT_SCHEMA = "hom-extraction-result/v1"
REQUEST_SCHEMA = "hom-extraction-request/v1"
EVIDENCE_SCHEMA = "hom-relationship-evidence/v1"
FAMILY_SCHEMA = "hom-category-family/v1"


def _world_to_dict(world: WorldAtom) -> dict[str, Any]:
    return {"name": world.name, "kind": world.kind, "source": world.source}


def _world_from_dict(value: Mapping[str, Any]) -> WorldAtom:
    return WorldAtom(
        name=str(value["name"]),
        kind=value.get("kind", "world"),
        source=value.get("source"),
    )


def _q_to_dict(value: ProductQuantale) -> dict[str, Any]:
    return {
        "worlds": [
            _world_to_dict(world) for world in sorted(value.logic.value, key=lambda item: item.sort_key())
        ],
        "degree": value.tv.value,
    }


def _q_from_dict(value: Mapping[str, Any], universe: tuple[WorldAtom, ...]) -> ProductQuantale:
    return ProductQuantale.from_worlds(
        tuple(_world_from_dict(item) for item in value["worlds"]),
        float(value["degree"]),
        universe,
    )


def _property_to_dict(value: PropertyObject) -> dict[str, Any]:
    return {
        "space_name": value.space_name,
        "concept_name": value.concept_name,
        "property_name": value.property_name,
        "perspective": value.perspective,
        "support": _q_to_dict(value.support),
        "provenance": list(value.provenance),
        "world_contexts": [list(item) for item in value.world_contexts],
    }


def _property_from_dict(
    value: Mapping[str, Any], universe: tuple[WorldAtom, ...]
) -> PropertyObject:
    return PropertyObject(
        space_name=str(value["space_name"]),
        concept_name=str(value["concept_name"]),
        property_name=str(value["property_name"]),
        perspective=str(value["perspective"]),
        support=_q_from_dict(value["support"], universe),
        provenance=tuple(value.get("provenance", ())),
        world_contexts=tuple(
            (str(item[0]), str(item[1])) for item in value.get("world_contexts", ())
        ),
    )


def request_to_dict(request: HomExtractionRequest) -> dict[str, Any]:
    return {
        "schema": REQUEST_SCHEMA,
        "space_name": request.space_name,
        "concept_name": request.concept_name,
        "space_kind": request.space_kind.value,
        "perspective": request.perspective,
        "universe": [_world_to_dict(world) for world in request.universe],
        "properties": [_property_to_dict(item) for item in request.properties],
    }


def request_from_dict(value: Mapping[str, Any]) -> HomExtractionRequest:
    if value.get("schema") != REQUEST_SCHEMA:
        raise ValueError("Unsupported Hom extraction request schema.")
    universe = tuple(_world_from_dict(item) for item in value["universe"])
    return HomExtractionRequest(
        space_name=str(value["space_name"]),
        concept_name=str(value["concept_name"]),
        space_kind=SpaceKind(value["space_kind"]),
        perspective=str(value["perspective"]),
        universe=universe,
        properties=tuple(_property_from_dict(item, universe) for item in value["properties"]),
    )


def evidence_to_dict(evidence: RelationshipEvidence) -> dict[str, Any]:
    return {
        "schema": EVIDENCE_SCHEMA,
        "evidence_id": evidence.evidence_id,
        "relation": evidence.relation,
        "source_property": evidence.source.property_name,
        "target_property": evidence.target.property_name,
        "perspective": evidence.perspective,
        "evaluation_perspective": evidence.evaluation_perspective,
        "value": _q_to_dict(evidence.value),
        "provenance": list(evidence.provenance),
        "origin": evidence.origin.value,
    }


def evidence_from_dict(
    value: Mapping[str, Any], request: HomExtractionRequest
) -> RelationshipEvidence:
    if value.get("schema") != EVIDENCE_SCHEMA:
        raise ValueError("Unsupported relationship evidence schema.")
    properties = {item.property_name: item for item in request.properties}
    try:
        source = properties[str(value["source_property"])]
        target = properties[str(value["target_property"])]
    except KeyError as error:
        raise ValueError(f"Evidence refers to an unknown property: {error.args[0]}") from error
    return RelationshipEvidence(
        evidence_id=str(value["evidence_id"]),
        relation=str(value["relation"]),
        source=source,
        target=target,
        perspective=str(value["perspective"]),
        evaluation_perspective=value.get("evaluation_perspective"),
        value=_q_from_dict(value["value"], request.universe),
        provenance=tuple(value["provenance"]),
        origin=EvidenceOrigin(value["origin"]),
    )


def result_to_dict(result: HomExtractionResult) -> dict[str, Any]:
    homs = []
    if result.category is not None:
        for source, target in sorted(
            result.category.homs,
            key=lambda key: (key[0].property_name, key[1].property_name),
        ):
            homs.append(
                {
                    "source_property": source.property_name,
                    "target_property": target.property_name,
                    "value": _q_to_dict(result.category.hom(source, target)),
                    "traces": [
                        {
                            "nodes": [node.property_name for node in trace.nodes],
                            "relations": list(trace.relations),
                            "evidence_ids": list(trace.evidence_ids),
                            "value": _q_to_dict(trace.value),
                        }
                        for trace in result.traces.get((source, target), ())
                    ],
                }
            )
    return {
        "schema": RESULT_SCHEMA,
        "request": request_to_dict(result.request),
        "status": result.status.value,
        "category": None
        if result.category is None
        else {"name": result.category.name, "homs": homs},
        "diagnostics": list(result.diagnostics),
        "source_fingerprint": result.source_fingerprint,
    }


def result_from_dict(value: Mapping[str, Any]) -> HomExtractionResult:
    if value.get("schema") != RESULT_SCHEMA:
        raise ValueError("Unsupported Hom extraction result schema.")
    request = request_from_dict(value["request"])
    properties = {item.property_name: item for item in request.properties}
    category_value = value.get("category")
    category = None
    traces: dict[tuple[PropertyObject, PropertyObject], tuple[HomTrace, ...]] = {}
    if category_value is not None:
        homs = {}
        for entry in category_value["homs"]:
            source = properties[str(entry["source_property"])]
            target = properties[str(entry["target_property"])]
            key = (source, target)
            homs[key] = _q_from_dict(entry["value"], request.universe)
            traces[key] = tuple(
                HomTrace(
                    nodes=tuple(properties[str(name)] for name in trace["nodes"]),
                    relations=tuple(trace["relations"]),
                    evidence_ids=tuple(trace["evidence_ids"]),
                    value=_q_from_dict(trace["value"], request.universe),
                )
                for trace in entry.get("traces", ())
            )
        category = VCategory(
            str(category_value["name"]),
            request.properties,
            homs,
            universe=request.universe,
        )
    return HomExtractionResult(
        request=request,
        status=ExtractionStatus(value["status"]),
        category=category,
        traces=traces,
        diagnostics=tuple(value.get("diagnostics", ())),
        source_fingerprint=str(value.get("source_fingerprint", "")),
    )


def write_result_json(result: HomExtractionResult, path: str | Path) -> None:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(result_to_dict(result), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def read_result_json(path: str | Path) -> HomExtractionResult:
    return result_from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


def family_to_dict(family: EnrichedCategoryFamily) -> dict[str, Any]:
    return {
        "schema": FAMILY_SCHEMA,
        "perspective": family.perspective,
        "universe": [_world_to_dict(world) for world in family.universe],
        "status": family.status.value,
        "results": [result_to_dict(family.results[name]) for name in sorted(family.results)],
    }


def family_from_dict(value: Mapping[str, Any]) -> EnrichedCategoryFamily:
    if value.get("schema") != FAMILY_SCHEMA:
        raise ValueError("Unsupported enriched category family schema.")
    universe = tuple(_world_from_dict(item) for item in value["universe"])
    results: dict[str, HomExtractionResult] = {}
    for encoded in value["results"]:
        result = result_from_dict(encoded)
        name = result.request.space_name
        if name in results:
            raise ValueError(f"Duplicate family space result: {name}")
        results[name] = result
    family = EnrichedCategoryFamily(str(value["perspective"]), universe, results)
    declared_status = ExtractionStatus(value["status"])
    if declared_status is not family.status:
        raise ValueError("Family status does not match its member results.")
    return family


def write_family_json(family: EnrichedCategoryFamily, path: str | Path) -> None:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(family_to_dict(family), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def read_family_json(path: str | Path) -> EnrichedCategoryFamily:
    return family_from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


def quantale_to_metta(value: ProductQuantale) -> str:
    worlds = " ".join(
        world.to_metta_atom() for world in sorted(value.logic.value, key=lambda item: item.sort_key())
    )
    return f"(Q ({worlds}) {value.tv.value:.12g})"


def object_label(item) -> str:
    """Property name for ``PropertyObject`` objects; ``str`` for the plain objects of comparison categories."""
    return item.property_name if hasattr(item, "property_name") else str(item)


def category_to_metta(category: VCategory) -> str:
    objects = tuple(category.objects)
    worlds = " ".join(
        item.to_metta_atom() for item in sorted(category.universe, key=lambda item: item.sort_key())
    )
    object_names = " ".join(metta_atom(object_label(item)) for item in objects)
    homs = []
    for source, target in sorted(
        category.homs,
        key=lambda key: (object_label(key[0]), object_label(key[1])),
    ):
        homs.append(
            f"({metta_atom(object_label(source))} {metta_atom(object_label(target))} "
            f"{quantale_to_metta(category.hom(source, target))})"
        )
    return (
        f"(VCategory {metta_atom(category.name)} ({worlds}) ({object_names}) "
        f"({' '.join(homs)}))"
    )

def result_to_metta(result: HomExtractionResult) -> str:
    category = "()" if result.category is None else category_to_metta(result.category)
    diagnostics = " ".join(metta_atom(item) for item in result.diagnostics)
    fingerprint = metta_atom(result.source_fingerprint or "none")
    return (
        f"(HomExtractionResult {result.status.value} {category} "
        f"(Diagnostics ({diagnostics})) (SourceFingerprint {fingerprint}))"
    )


def family_to_metta(family: EnrichedCategoryFamily) -> str:
    worlds = " ".join(
        world.to_metta_atom()
        for world in sorted(family.universe, key=lambda item: item.sort_key())
    )
    results = " ".join(
        f"(SpaceResult {metta_atom(name)} {result_to_metta(family.results[name])})"
        for name in sorted(family.results)
    )
    return (
        f"(EnrichedCategoryFamily {metta_atom(family.perspective)} "
        f"{family.status.value} (Universe ({worlds})) ({results}))"
    )
