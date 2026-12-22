"""Canonical ProductQuantale closure for property-level Hom extraction."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Callable, Iterable, Mapping

from a_quantale_theoretic_approach.core_representation.product_quantale import (
    ProductQuantale,
)
from a_quantale_theoretic_approach.core_representation.v_enriched import VCategory

from .atomspace import RawRelationEvidence
from .contracts import (
    EvidenceOrigin,
    ExtractionStatus,
    HomExtractionRequest,
    HomExtractionResult,
    HomTrace,
    PropertyObject,
    RelationshipEvidence,
)


WeightCalibrator = Callable[[float], float]


def saturating_weight(weight: float) -> float:
    """Map non-negative Concept AtomSpace weights to ``[0, 1)``."""
    weight = max(0.0, float(weight))
    return weight / (1.0 + weight)


@dataclass(frozen=True)
class PerspectivePolicy:
    name: str
    relations: frozenset[str]
    bidirectional: frozenset[str] = frozenset({"synonym", "formof"})
    relation_discounts: Mapping[str, float] = field(default_factory=dict)

    def accepts(self, relation: str) -> bool:
        return relation.lower() in self.relations

    def discount(self, relation: str) -> float:
        return float(self.relation_discounts.get(relation.lower(), 1.0))

    def is_bidirectional(self, relation: str) -> bool:
        return relation.lower() in self.bidirectional


policies: dict[str, PerspectivePolicy] = {
    "taxonomic_kind": PerspectivePolicy(
        "taxonomic_kind",
        frozenset({"isa", "instanceof", "definedas", "synonym", "formof"}),
    ),
    "structural_composition": PerspectivePolicy(
        "structural_composition",
        frozenset({"partof", "madeof", "hasa", "synonym", "formof"}),
    ),
    "functional_use": PerspectivePolicy(
        "functional_use",
        frozenset({"usedfor", "capableof", "hasprerequisite", "hassubevent", "synonym"}),
    ),
    "descriptive_property": PerspectivePolicy(
        "descriptive_property",
        frozenset({"hasproperty", "relatedto", "synonym"}),
        relation_discounts={"relatedto": 0.75},
    ),
}


def normalize_raw_evidence(
    request: HomExtractionRequest,
    raw_evidence: Iterable[RawRelationEvidence],
    policy: PerspectivePolicy,
    *,
    calibrate_weight: WeightCalibrator = saturating_weight,
) -> tuple[RelationshipEvidence, ...]:
    """Compatibility adapter from the prototype's raw weighted triples.

    Only endpoints that name represented properties are retained. The relation
    support is restricted to worlds supporting both endpoint properties.
    Automated source/provider extraction is deliberately left to child #123.
    """
    if policy.name != request.perspective:
        raise ValueError("Perspective policy must match the extraction request.")
    properties = {item.property_name: item for item in request.properties}
    normalized: list[RelationshipEvidence] = []
    for item in raw_evidence:
        if (
            item.source not in properties
            or item.target not in properties
            or not policy.accepts(item.relation)
        ):
            continue
        source = properties[item.source]
        target = properties[item.target]
        worlds = (
            frozenset(request.universe)
            & source.support.logic.value
            & target.support.logic.value
            & frozenset(
                world
                for world in request.universe
                if world.label in item.worlds
            )
        )
        degree = min(
            1.0,
            calibrate_weight(item.weight) * policy.discount(item.relation),
        )
        value = ProductQuantale.from_worlds(worlds, degree, request.universe)
        provenance = (item.source_ref or "raw-concept-atomspace",)
        normalized.append(
            RelationshipEvidence(
                evidence_id=item.evidence_id,
                relation=item.relation,
                source=source,
                target=target,
                perspective=request.perspective,
                value=value,
                provenance=provenance,
                origin=EvidenceOrigin.ASSERTED,
            )
        )
        if policy.is_bidirectional(item.relation) and source != target:
            normalized.append(
                RelationshipEvidence(
                    evidence_id=f"{item.evidence_id}:reverse",
                    relation=item.relation,
                    source=target,
                    target=source,
                    perspective=request.perspective,
                    value=value,
                    provenance=provenance,
                    origin=EvidenceOrigin.ASSERTED,
                )
            )
    return tuple(normalized)


class HomBuilder:
    def __init__(
        self,
        *,
        max_traces_per_hom: int = 8,
        max_path_length: int | None = None,
    ) -> None:
        if max_traces_per_hom < 1:
            raise ValueError("max_traces_per_hom must be positive.")
        if max_path_length is not None and max_path_length < 1:
            raise ValueError("max_path_length must be positive when supplied.")
        self.max_traces_per_hom = max_traces_per_hom
        self.max_path_length = max_path_length

    def build(
        self,
        request: HomExtractionRequest,
        evidence: Iterable[RelationshipEvidence],
    ) -> HomExtractionResult:
        if not isinstance(request, HomExtractionRequest):
            raise TypeError("HomBuilder.build requires a HomExtractionRequest.")
        evidence = tuple(sorted(evidence, key=self._evidence_sort_key))
        object_set = request.property_set
        canonical_objects = {item.key: item for item in request.properties}
        for item in evidence:
            if not isinstance(item, RelationshipEvidence):
                raise TypeError("HomBuilder evidence must be normalized RelationshipEvidence.")
            if item.source not in object_set or item.target not in object_set:
                raise ValueError("Relationship evidence endpoint is outside the request.")
            for endpoint in (item.source, item.target):
                canonical = canonical_objects[endpoint.key]
                if endpoint.support != canonical.support:
                    raise ValueError(
                        "Relationship evidence endpoint support differs from the request."
                    )
            if item.perspective != request.perspective:
                raise ValueError("Relationship evidence perspective does not match the request.")
            if item.value.universal_set != frozenset(request.universe):
                raise ValueError("Relationship evidence uses an incompatible universe.")

        homs = {
            (source, target): ProductQuantale.bottom(request.universe)
            for source in request.properties
            for target in request.properties
        }
        traces: dict[tuple[PropertyObject, PropertyObject], list[HomTrace]] = {
            key: [] for key in homs
        }

        for obj in request.properties:
            value = ProductQuantale.unit(request.universe)
            homs[(obj, obj)] = value
            traces[(obj, obj)] = [
                HomTrace(
                    nodes=(obj,),
                    relations=("identity",),
                    evidence_ids=(),
                    value=value,
                )
            ]

        for item in evidence:
            key = (item.source, item.target)
            homs[key] = homs[key] + item.value
            self._append_trace(
                traces[key],
                HomTrace(
                    nodes=(item.source, item.target),
                    relations=(item.relation,),
                    evidence_ids=(item.evidence_id,),
                    value=item.value,
                ),
            )

        # Floyd-Warshall closure over the idempotent ProductQuantale semiring.
        for middle in request.properties:
            for source in request.properties:
                for target in request.properties:
                    candidate = homs[(source, middle)] * homs[(middle, target)]
                    current = homs[(source, target)]
                    joined = current + candidate
                    if joined != current:
                        homs[(source, target)] = joined

                    # A Hom-value is the join of every contributing path, but one
                    # provenance trace must describe one actual path.  Never label
                    # the aggregate ``candidate`` as though it came from a single
                    # evidence chain.
                    for left_trace in tuple(traces[(source, middle)]):
                        for right_trace in tuple(traces[(middle, target)]):
                            composed = self._compose_trace(
                                left_trace,
                                right_trace,
                                max_path_length=self._effective_path_length(request),
                            )
                            if composed is not None:
                                self._append_trace(traces[(source, target)], composed)

        non_bottom = {
            key: value
            for key, value in homs.items()
            if value != ProductQuantale.bottom(request.universe)
        }
        category = VCategory(
            request.space_name,
            request.properties,
            non_bottom,
            universe=request.universe,
        )
        fingerprint = self._fingerprint(request, evidence)
        return HomExtractionResult(
            request=request,
            status=ExtractionStatus.COMPLETE,
            category=category,
            traces={
                key: tuple(value)
                for key, value in traces.items()
                if key in non_bottom and value
            },
            source_fingerprint=fingerprint,
        )

    def _append_trace(self, traces: list[HomTrace], trace: HomTrace) -> None:
        signature = (
            tuple(node.key for node in trace.nodes),
            trace.relations,
            trace.evidence_ids,
        )
        if any(
            (
                tuple(node.key for node in item.nodes),
                item.relations,
                item.evidence_ids,
            )
            == signature
            for item in traces
        ):
            return
        traces.append(trace)
        traces.sort(
            key=lambda item: (
                -item.value.tv.value,
                len(item.nodes),
                tuple(node.key for node in item.nodes),
                item.relations,
                item.evidence_ids,
                tuple(
                    world.sort_key()
                    for world in sorted(
                        item.value.logic.value, key=lambda value: value.sort_key()
                    )
                ),
            )
        )
        del traces[self.max_traces_per_hom :]

    @staticmethod
    def _compose_trace(
        left_trace: HomTrace,
        right_trace: HomTrace,
        *,
        max_path_length: int,
    ) -> HomTrace | None:
        if left_trace.nodes[-1] != right_trace.nodes[0]:
            return None
        nodes = left_trace.nodes + right_trace.nodes[1:]
        relations = tuple(
            relation
            for relation in left_trace.relations + right_trace.relations
            if relation != "identity"
        )
        evidence_ids = left_trace.evidence_ids + right_trace.evidence_ids
        if not relations:
            return None
        if len(relations) > max_path_length:
            return None
        # Cycles cannot improve a ProductQuantale path: tensor is intersection
        # and multiplication.  Excluding repeated nodes keeps provenance paths
        # finite without changing the closure value.
        if len(set(nodes)) != len(nodes):
            return None
        return HomTrace(
            nodes=nodes,
            relations=relations,
            evidence_ids=evidence_ids,
            value=left_trace.value * right_trace.value,
        )

    def _effective_path_length(self, request: HomExtractionRequest) -> int:
        simple_path_bound = max(1, len(request.properties) - 1)
        if self.max_path_length is None:
            return simple_path_bound
        return min(self.max_path_length, simple_path_bound)

    @staticmethod
    def _evidence_sort_key(item: RelationshipEvidence) -> tuple[object, ...]:
        return (
            item.source.key,
            item.target.key,
            item.relation,
            item.evidence_id,
            item.perspective,
            item.evaluation_perspective or "",
            item.origin.value,
            item.provenance,
            item.value.tv.value,
            tuple(
                world.sort_key()
                for world in sorted(
                    item.value.logic.value, key=lambda value: value.sort_key()
                )
            ),
        )

    @staticmethod
    def _fingerprint(
        request: HomExtractionRequest,
        evidence: tuple[RelationshipEvidence, ...],
    ) -> str:
        lines = [
            f"request|{request.space_name}|{request.concept_name}|"
            f"{request.perspective}|{request.space_kind.value}"
        ]
        lines.append(
            "universe|"
            + ",".join(
                world.label
                for world in sorted(
                    request.universe, key=lambda value: value.sort_key()
                )
            )
        )
        lines.extend(
            f"property|{'|'.join(item.key)}|{item.support.tv.value}|"
            f"{','.join(sorted(world.label for world in item.support.logic.value))}"
            for item in request.properties
        )
        lines.extend(
            f"evidence|{item.evidence_id}|{item.relation}|"
            f"{'|'.join(item.source.key)}|{'|'.join(item.target.key)}|"
            f"{item.strength}|{','.join(sorted(world.label for world in item.worlds))}"
            for item in sorted(evidence, key=lambda value: value.evidence_id)
        )
        return hashlib.sha256("\n".join(lines).encode()).hexdigest()
