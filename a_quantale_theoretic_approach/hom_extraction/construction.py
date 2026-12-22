"""Perspective-scoped construction of compatible enriched-category families."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType

from a_quantale_theoretic_approach.core_representation.v_enriched import VCategory
from a_quantale_theoretic_approach.core_representation.world_atom import WorldAtom

from .builder import HomBuilder
from .contracts import (
    ExtractionStatus,
    HomExtractionRequest,
    HomExtractionResult,
    PropertyObject,
    RelationshipEvidence,
    SpaceKind,
)


@dataclass(frozen=True)
class HomConstructionInput:
    """One prepared space supplied to a perspective-level construction."""

    request: HomExtractionRequest
    evidence: tuple[RelationshipEvidence, ...] = ()
    status: ExtractionStatus = ExtractionStatus.COMPLETE
    diagnostics: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.request, HomExtractionRequest):
            raise TypeError("HomConstructionInput.request must be a HomExtractionRequest.")
        evidence = tuple(self.evidence)
        if any(not isinstance(item, RelationshipEvidence) for item in evidence):
            raise TypeError(
                "HomConstructionInput.evidence must contain RelationshipEvidence values."
            )
        object.__setattr__(self, "evidence", evidence)
        if not isinstance(self.status, ExtractionStatus):
            object.__setattr__(self, "status", ExtractionStatus(self.status))
        diagnostics = tuple(str(item).strip() for item in self.diagnostics)
        if any(not item for item in diagnostics):
            raise ValueError("Construction diagnostics must be non-empty strings.")
        if self.status is not ExtractionStatus.COMPLETE and not diagnostics:
            raise ValueError("Incomplete or blocked construction input requires diagnostics.")
        object.__setattr__(self, "diagnostics", diagnostics)


@dataclass(frozen=True)
class EnrichedCategoryFamily:
    """Categories for one perspective, all enriched over exactly one universe."""

    perspective: str
    universe: tuple[WorldAtom, ...]
    results: Mapping[str, HomExtractionResult]

    def __post_init__(self) -> None:
        perspective = str(self.perspective).strip()
        if not perspective:
            raise ValueError("EnrichedCategoryFamily.perspective must be non-empty.")
        universe = tuple(self.universe)
        if not universe:
            raise ValueError("EnrichedCategoryFamily requires a non-empty universe.")
        if len(set(universe)) != len(universe):
            raise ValueError("EnrichedCategoryFamily universe entries must be unique.")
        expected_universe = frozenset(universe)
        copied = dict(self.results)
        if not copied:
            raise ValueError("EnrichedCategoryFamily requires at least one space result.")
        for space_name, result in copied.items():
            if not isinstance(result, HomExtractionResult):
                raise TypeError("Family results must be HomExtractionResult values.")
            if space_name != result.request.space_name:
                raise ValueError("Family result keys must equal their request space names.")
            if result.request.perspective != perspective:
                raise ValueError("Every family result must use the family perspective.")
            if frozenset(result.request.universe) != expected_universe:
                raise ValueError("Every family request must use the shared universe.")
            if result.category is not None:
                if result.category.universe != expected_universe:
                    raise ValueError("Every family category must use the shared universe.")
                result.category.validate_axioms()
        object.__setattr__(self, "perspective", perspective)
        object.__setattr__(self, "universe", universe)
        object.__setattr__(self, "results", MappingProxyType(copied))

    @property
    def status(self) -> ExtractionStatus:
        statuses = {result.status for result in self.results.values()}
        if ExtractionStatus.BLOCKED in statuses:
            return ExtractionStatus.BLOCKED
        if ExtractionStatus.INCOMPLETE in statuses:
            return ExtractionStatus.INCOMPLETE
        return ExtractionStatus.COMPLETE

    def results_for(self, kind: SpaceKind) -> tuple[HomExtractionResult, ...]:
        if not isinstance(kind, SpaceKind):
            kind = SpaceKind(kind)
        return tuple(
            result
            for result in self.results.values()
            if result.request.space_kind is kind
        )

    @property
    def input_results(self) -> tuple[HomExtractionResult, ...]:
        return self.results_for(SpaceKind.INPUT)

    @property
    def generic_results(self) -> tuple[HomExtractionResult, ...]:
        return self.results_for(SpaceKind.GENERIC)

    @property
    def blend_results(self) -> tuple[HomExtractionResult, ...]:
        return self.results_for(SpaceKind.BLEND)

    @property
    def categories(self) -> Mapping[str, VCategory]:
        return MappingProxyType(
            {
                name: result.category
                for name, result in self.results.items()
                if result.category is not None
            }
        )

    def validate_role_coverage(
        self,
        *,
        minimum_inputs: int = 2,
        require_generic: bool = True,
        require_blend: bool = True,
    ) -> None:
        """Validate the normal two-input blending construction shape."""
        if minimum_inputs < 0:
            raise ValueError("minimum_inputs cannot be negative.")
        if len(self.input_results) < minimum_inputs:
            raise ValueError(
                f"Construction requires at least {minimum_inputs} input categories."
            )
        if require_generic and not self.generic_results:
            raise ValueError("Construction requires a generic-space category.")
        if require_blend and not self.blend_results:
            raise ValueError("Construction requires at least one blend category.")


class PerspectiveHomConstructor:
    """Build a compatible family of property-level enriched categories."""

    def __init__(self, builder: HomBuilder | None = None) -> None:
        self.builder = builder or HomBuilder()

    def build(
        self,
        spaces: Iterable[HomConstructionInput],
    ) -> EnrichedCategoryFamily:
        inputs = tuple(spaces)
        if not inputs:
            raise ValueError("PerspectiveHomConstructor requires at least one space.")
        if any(not isinstance(item, HomConstructionInput) for item in inputs):
            raise TypeError("spaces must contain HomConstructionInput values.")

        names = [item.request.space_name for item in inputs]
        if len(names) != len(set(names)):
            raise ValueError("Construction space names must be unique.")
        perspectives = {item.request.perspective for item in inputs}
        if len(perspectives) != 1:
            raise ValueError("A construction family must use one requested perspective.")

        universe = tuple(
            sorted(
                {
                    world
                    for item in inputs
                    for world in item.request.universe
                },
                key=lambda world: world.sort_key(),
            )
        )
        results: dict[str, HomExtractionResult] = {}
        for item in sorted(inputs, key=lambda value: value.request.space_name):
            request, evidence = self._rebase(item, universe)
            if item.status is ExtractionStatus.BLOCKED:
                result = HomExtractionResult(
                    request=request,
                    status=ExtractionStatus.BLOCKED,
                    category=None,
                    diagnostics=item.diagnostics,
                )
            else:
                built = self.builder.build(request, evidence)
                result = HomExtractionResult(
                    request=request,
                    status=item.status,
                    category=built.category,
                    traces=built.traces,
                    diagnostics=item.diagnostics,
                    source_fingerprint=built.source_fingerprint,
                )
            results[request.space_name] = result
        return EnrichedCategoryFamily(perspectives.pop(), universe, results)

    @staticmethod
    def _rebase(
        item: HomConstructionInput,
        universe: tuple[WorldAtom, ...],
    ) -> tuple[HomExtractionRequest, tuple[RelationshipEvidence, ...]]:
        request = item.request
        properties = tuple(
            PropertyObject(
                space_name=value.space_name,
                concept_name=value.concept_name,
                property_name=value.property_name,
                perspective=value.perspective,
                support=value.support.with_universe(universe),
                provenance=value.provenance,
                world_contexts=value.world_contexts,
            )
            for value in request.properties
        )
        property_by_key = {value.key: value for value in properties}
        rebased_request = HomExtractionRequest(
            space_name=request.space_name,
            concept_name=request.concept_name,
            space_kind=request.space_kind,
            perspective=request.perspective,
            universe=universe,
            properties=properties,
        )
        evidence = tuple(
            RelationshipEvidence(
                evidence_id=value.evidence_id,
                relation=value.relation,
                source=property_by_key[value.source.key],
                target=property_by_key[value.target.key],
                perspective=value.perspective,
                value=value.value.with_universe(universe),
                provenance=value.provenance,
                origin=value.origin,
                evaluation_perspective=value.evaluation_perspective,
            )
            for value in item.evidence
        )
        return rebased_request, evidence
