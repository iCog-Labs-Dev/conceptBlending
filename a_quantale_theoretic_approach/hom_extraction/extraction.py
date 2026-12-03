"""Deterministic preparation of property-level Hom inputs from provider evidence."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
from typing import Iterable

from a_quantale_theoretic_approach.core_representation.product_quantale import (
    ProductQuantale,
)

from .builder import PerspectivePolicy, policies
from .contracts import (
    EvidenceOrigin,
    ExtractionStatus,
    HomExtractionRequest,
    PropertyObject,
    RelationshipEvidence,
    SpaceKind,
)
from .evidence import (
    EvidenceProvider,
    PropertyEvidence,
    RelationEvidence,
    WorldSupportEvidence,
    canonical_identifier,
    canonical_relation,
)


@dataclass(frozen=True, order=True)
class ExtractionDiagnostic:
    code: str
    message: str
    evidence_id: str = ""

    def __post_init__(self) -> None:
        if not self.code or not self.message:
            raise ValueError("diagnostics require a code and message")


@dataclass(frozen=True)
class EvidenceExtractionResult:
    status: ExtractionStatus
    request: HomExtractionRequest | None
    evidence: tuple[RelationshipEvidence, ...]
    diagnostics: tuple[ExtractionDiagnostic, ...]
    excluded_properties: int = 0
    excluded_worlds: int = 0
    excluded_relations: int = 0


def _origin_rank(origin: EvidenceOrigin) -> int:
    return {
        EvidenceOrigin.CORRECTED: 5,
        EvidenceOrigin.ASSERTED: 4,
        EvidenceOrigin.INFERRED: 3,
        EvidenceOrigin.GENERATED: 2,
        EvidenceOrigin.SESSION: 1,
    }[origin]


def _best_origin(origins: Iterable[EvidenceOrigin]) -> EvidenceOrigin:
    return max(origins, key=_origin_rank)


def _all_provenance(*groups: Iterable[str]) -> tuple[str, ...]:
    return tuple(sorted({item for group in groups for item in group if item}))


class PerspectiveEvidenceExtractor:
    """Prepare Hom objects, world support, and relations from any provider."""

    def __init__(self, provider: EvidenceProvider):
        if not isinstance(provider, EvidenceProvider):
            raise TypeError("provider must implement EvidenceProvider")
        self.provider = provider

    def prepare(
        self,
        *,
        space_name: str,
        concept_name: str,
        space_kind: SpaceKind,
        perspective: str,
        include_cross_perspective_worlds: bool = True,
        policy: PerspectivePolicy | None = None,
    ) -> EvidenceExtractionResult:
        concept_key = canonical_identifier(concept_name)
        perspective_key = canonical_identifier(perspective)
        selected_policy = policy if policy is not None else policies.get(perspective_key)
        diagnostics: list[ExtractionDiagnostic] = []

        raw_properties = tuple(self.provider.properties(concept_key, perspective_key))
        property_groups: dict[str, list[PropertyEvidence]] = {}
        property_ids: dict[str, str] = {}
        excluded_properties = 0
        for item in raw_properties:
            if (
                canonical_identifier(item.concept) != concept_key
                or canonical_identifier(item.perspective) != perspective_key
            ):
                excluded_properties += 1
                continue
            name = canonical_identifier(item.property_name)
            property_groups.setdefault(name, []).append(item)
            for property_record in property_groups[name]:
                property_ids[canonical_identifier(property_record.property_id)] = name

        if not property_groups:
            diagnostics.append(
                ExtractionDiagnostic(
                    "missing-properties",
                    f"no represented properties for {concept_key} at {perspective_key}",
                )
            )
            return EvidenceExtractionResult(
                ExtractionStatus.BLOCKED,
                None,
                (),
                tuple(diagnostics),
                excluded_properties=excluded_properties,
            )

        selected_ids = frozenset(property_ids)
        world_groups: dict[str, list[WorldSupportEvidence]] = {
            name: [] for name in property_groups
        }
        excluded_worlds = 0
        for item in self.provider.worlds(concept_key, perspective_key, selected_ids):
            prop_name = property_ids.get(canonical_identifier(item.property_id))
            if prop_name is None:
                excluded_worlds += 1
                continue
            evaluation = canonical_identifier(item.evaluation_perspective)
            if not include_cross_perspective_worlds and evaluation != perspective_key:
                excluded_worlds += 1
                continue
            world_groups[prop_name].append(item)

        universe = tuple(
            sorted(
                {
                    canonical_identifier(item.world)
                    for values in world_groups.values()
                    for item in values
                }
            )
        )
        if not universe:
            diagnostics.append(
                ExtractionDiagnostic(
                    "missing-world-universe",
                    f"selected properties for {concept_key} have no possible-world support",
                )
            )
            return EvidenceExtractionResult(
                ExtractionStatus.BLOCKED,
                None,
                (),
                tuple(diagnostics),
                excluded_properties=excluded_properties,
                excluded_worlds=excluded_worlds,
            )

        objects: list[PropertyObject] = []
        for name in sorted(property_groups):
            declarations = property_groups[name]
            supports = world_groups[name]
            worlds = tuple(sorted({canonical_identifier(item.world) for item in supports}))
            if not worlds:
                diagnostics.append(
                    ExtractionDiagnostic(
                        "missing-world-support",
                        f"property {name} has no possible-world mapping",
                        declarations[0].evidence_id,
                    )
                )
            declaration_degree = max(item.truth.degree for item in declarations)
            support_degree = max((item.truth.degree for item in supports), default=0.0)
            degree = min(declaration_degree, support_degree) if supports else 0.0
            provenance = _all_provenance(
                *(item.provenance + (f"evidence:{item.evidence_id}",) for item in declarations),
                *(item.provenance + (f"evidence:{item.evidence_id}",) for item in supports),
            )
            objects.append(
                PropertyObject(
                    space_name=space_name,
                    concept_name=concept_key,
                    property_name=name,
                    perspective=perspective_key,
                    support=ProductQuantale.from_worlds(worlds, degree, universe),
                    provenance=provenance,
                    world_contexts=tuple(
                        (
                            canonical_identifier(item.evaluation_perspective),
                            canonical_identifier(item.world),
                        )
                        for item in supports
                    ),
                )
            )

        request = HomExtractionRequest(
            space_name=space_name,
            concept_name=concept_key,
            space_kind=space_kind,
            perspective=perspective_key,
            universe=universe,
            properties=tuple(objects),
        )
        object_lookup = {item.property_name: item for item in objects}
        for property_id, name in property_ids.items():
            object_lookup[property_id] = object_lookup[name]

        normalized: list[RelationshipEvidence] = []
        excluded_relations = 0
        for item in self.provider.relations(concept_key, perspective_key):
            if canonical_identifier(item.perspective) != perspective_key:
                excluded_relations += 1
                continue
            relation = canonical_relation(item.relation)
            if selected_policy is not None and not selected_policy.accepts(relation):
                excluded_relations += 1
                continue
            source = object_lookup.get(canonical_identifier(item.source))
            target = object_lookup.get(canonical_identifier(item.target))
            if source is None or target is None:
                excluded_relations += 1
                diagnostics.append(
                    ExtractionDiagnostic(
                        "unsupported-relation-endpoint",
                        f"relation {relation} does not connect two selected properties",
                        item.evidence_id,
                    )
                )
                continue
            worlds = source.support.logic.value & target.support.logic.value
            if not worlds:
                diagnostics.append(
                    ExtractionDiagnostic(
                        "missing-relation-world-support",
                        f"relation {relation} has no shared possible world",
                        item.evidence_id,
                    )
                )
                excluded_relations += 1
                continue
            discount = selected_policy.discount(relation) if selected_policy else 1.0
            normalized.append(
                RelationshipEvidence(
                    evidence_id=item.evidence_id,
                    relation=relation,
                    source=source,
                    target=target,
                    perspective=perspective_key,
                    evaluation_perspective=(
                        canonical_identifier(item.evaluation_perspective)
                        if item.evaluation_perspective
                        else None
                    ),
                    value=ProductQuantale.from_worlds(
                        worlds,
                        min(1.0, item.truth.degree * discount),
                        universe,
                    ),
                    provenance=_all_provenance(
                        item.provenance,
                        (f"evidence:{item.evidence_id}",),
                    ),
                    origin=item.origin,
                )
            )

        evidence = self._merge_relations(normalized, universe)
        for message in sorted(set(self.provider.diagnostics())):
            diagnostics.append(ExtractionDiagnostic("provider-evidence", message))
        status = ExtractionStatus.INCOMPLETE if diagnostics else ExtractionStatus.COMPLETE
        return EvidenceExtractionResult(
            status,
            request,
            evidence,
            tuple(sorted(set(diagnostics))),
            excluded_properties,
            excluded_worlds,
            excluded_relations,
        )

    @staticmethod
    def _merge_relations(
        evidence: Iterable[RelationshipEvidence],
        universe: tuple[str, ...],
    ) -> tuple[RelationshipEvidence, ...]:
        groups: dict[
            tuple[tuple[str, str, str, str], tuple[str, str, str, str], str, str, str],
            list[RelationshipEvidence],
        ] = {}
        for item in evidence:
            key = (
                item.source.key,
                item.target.key,
                item.relation,
                item.perspective,
                item.evaluation_perspective or "",
            )
            groups.setdefault(key, []).append(item)

        merged: list[RelationshipEvidence] = []
        for key in sorted(groups):
            values = sorted(groups[key], key=lambda item: item.evidence_id)
            value = ProductQuantale.bottom(universe)
            for item in values:
                value = value.join(item.value)
            evidence_ids = tuple(item.evidence_id for item in values)
            merged_id = (
                evidence_ids[0]
                if len(evidence_ids) == 1
                else "merged_" + hashlib.sha256("\x1f".join(evidence_ids).encode()).hexdigest()[:16]
            )
            merged.append(
                RelationshipEvidence(
                    evidence_id=merged_id,
                    relation=values[0].relation,
                    source=values[0].source,
                    target=values[0].target,
                    perspective=values[0].perspective,
                    evaluation_perspective=values[0].evaluation_perspective,
                    value=value,
                    provenance=_all_provenance(*(item.provenance for item in values)),
                    origin=_best_origin(item.origin for item in values),
                )
            )
        return tuple(merged)
