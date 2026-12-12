"""Enriched mappings between generic, input and blend categories.

Six mappings are produced from the categories of one ``EnrichedCategoryFamily``:

    generic -> A, generic -> B        (from the generalizer's property correspondences)
    A -> blend, B -> blend            (from the colimit's property naming)
    blend -> A, blend -> B            (reconstruction; derived, never assumed exact)

Every mapping is checked for totality over its source objects, endpoint existence in
its target, and Hom preservation for every ordered source pair.  A mapping that fails
any check is *recorded* with structured diagnostics and a status; no exception is
raised and no ``VMorphism`` is fabricated.  ``VMorphism`` objects are built only from
the exact ``VCategory`` instances of the family, because composition and cocone
checks compare categories by identity.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType

from a_quantale_theoretic_approach.core_representation.v_enriched import (
    VCategory,
    VCocone,
    VMorphism,
)

from .assembly import AssembledSpaces, ColimitNaming, PropertyCorrespondence
from .construction import EnrichedCategoryFamily
from .contracts import PropertyObject
from .diagnostics import HomDiagnostic, Severity, has_errors, log_diagnostics, log_stage
from .evidence import canonical_identifier

_MAX_VIOLATION_DIAGNOSTICS = 5


class MappingKind(str, Enum):
    GENERIC_TO_A = "generic_to_a"
    GENERIC_TO_B = "generic_to_b"
    A_TO_BLEND = "a_to_blend"
    B_TO_BLEND = "b_to_blend"
    BLEND_TO_A = "blend_to_a"
    BLEND_TO_B = "blend_to_b"


class MappingStatus(str, Enum):
    VALID = "valid"              # total, endpoints exist, Hom preserved; a VMorphism exists
    AMBIGUOUS = "ambiguous"      # a source object has several distinct targets
    PARTIAL = "partial"          # some source objects have no target
    UNSUPPORTED = "unsupported"  # no evidence defines any object image
    INVALID = "invalid"          # a target is missing, universes differ, or Hom is not preserved


FORWARD_KINDS = (
    MappingKind.GENERIC_TO_A, MappingKind.GENERIC_TO_B,
    MappingKind.A_TO_BLEND, MappingKind.B_TO_BLEND,
)
RECONSTRUCTION_KINDS = (MappingKind.BLEND_TO_A, MappingKind.BLEND_TO_B)


class ProvenanceSource(str, Enum):
    """Which component supplied the evidence a mapping rests on."""

    GENERALIZER = "generalizer"   # generic-space property correspondences
    COLIMIT = "colimit"           # the colimit's property naming
    DERIVED = "derived"           # computed here from another mapping (reconstruction)
    EXTERNAL = "external"         # supplied by a caller that is neither of the above


@dataclass(frozen=True)
class MappingProvenance:
    source: ProvenanceSource
    detail: str = ""

    def __str__(self) -> str:
        return f"{self.source.value}:{self.detail}" if self.detail else self.source.value


@dataclass(frozen=True)
class EnrichedMapping:
    """One attempted functor: its object map, its status, and a ``VMorphism`` only when valid."""

    kind: MappingKind
    name: str
    source: VCategory | None
    target: VCategory | None
    object_map: Mapping[PropertyObject, PropertyObject]
    morphism: VMorphism | None
    status: MappingStatus
    diagnostics: tuple[HomDiagnostic, ...]
    provenance: MappingProvenance
    exact_inverse: bool | None = None   # reconstruction only: True iff forward is a bijection onto the blend

    @property
    def is_valid(self) -> bool:
        return self.status is MappingStatus.VALID and self.morphism is not None


def _unavailable(kind: MappingKind, reason: str, provenance: MappingProvenance,
                 source: VCategory | None = None, target: VCategory | None = None) -> EnrichedMapping:
    return EnrichedMapping(
        kind, kind.value, source, target, MappingProxyType({}), None, MappingStatus.UNSUPPORTED,
        (HomDiagnostic("mapping-unavailable", Severity.ERROR, kind.value, reason),),
        provenance,
    )


def build_mapping(
    *,
    kind: MappingKind,
    source: VCategory,
    target: VCategory,
    candidates: Mapping[str, Sequence[str]],
    provenance: MappingProvenance,
    extra_diagnostics: Sequence[HomDiagnostic] = (),
    unmapped_reason: str = "no correspondence evidence for this object",
    exact_inverse: bool | None = None,
) -> EnrichedMapping:
    """Check and build one mapping from ``source`` property name -> candidate target names."""
    name = kind.value
    target_objects = {obj.property_name: obj for obj in target.objects}
    diagnostics: list[HomDiagnostic] = list(extra_diagnostics)
    object_map: dict[PropertyObject, PropertyObject] = {}
    for obj in source.objects:
        distinct = tuple(dict.fromkeys(candidates.get(obj.property_name, ())))
        subject = f"{name}:{obj.property_name}"
        if not distinct:
            diagnostics.append(HomDiagnostic("unmapped-object", Severity.ERROR, subject, unmapped_reason))
        elif len(distinct) > 1:
            diagnostics.append(HomDiagnostic(
                "ambiguous-target", Severity.ERROR, subject,
                f"several distinct targets: {', '.join(distinct)}"))
        elif distinct[0] not in target_objects:
            diagnostics.append(HomDiagnostic(
                "target-missing", Severity.ERROR, subject,
                f"target property {distinct[0]!r} is not in category {target.name!r}"))
        else:
            object_map[obj] = target_objects[distinct[0]]
    if source.universe != target.universe:
        diagnostics.append(HomDiagnostic(
            "universe-mismatch", Severity.ERROR, name, "source and target categories use different universes"))

    morphism: VMorphism | None = None
    if not has_errors(diagnostics):
        candidate = VMorphism(name, source, target, object_map, validate=False)
        violations = candidate.enrichment_violations()
        for item in violations[:_MAX_VIOLATION_DIAGNOSTICS]:
            diagnostics.append(HomDiagnostic(
                "hom-violation", Severity.ERROR,
                f"{name}:{item.source_object.property_name}->{item.target_object.property_name}",
                f"source Hom {item.source_hom.to_metta()} is not accommodated by image Hom {item.image_hom.to_metta()}"))
        if len(violations) > _MAX_VIOLATION_DIAGNOSTICS:
            diagnostics.append(HomDiagnostic(
                "hom-violation-truncated", Severity.INFO, name,
                f"{len(violations) - _MAX_VIOLATION_DIAGNOSTICS} further violations not listed"))
        if not violations:
            morphism = candidate

    codes = {item.code for item in diagnostics if item.severity is Severity.ERROR}
    if morphism is not None:
        status = MappingStatus.VALID
    elif codes & {"target-missing", "hom-violation", "universe-mismatch"}:
        status = MappingStatus.INVALID
    elif "ambiguous-target" in codes:
        status = MappingStatus.AMBIGUOUS
    elif object_map:
        status = MappingStatus.PARTIAL
    else:
        status = MappingStatus.UNSUPPORTED
    return EnrichedMapping(
        kind, name, source, target, MappingProxyType(dict(object_map)), morphism, status,
        tuple(diagnostics), provenance, exact_inverse,
    )


@dataclass(frozen=True)
class MappingSet:
    """The six mappings of one blend construction, tied to the family they were built on."""

    family: EnrichedCategoryFamily
    generic_to_a: EnrichedMapping
    generic_to_b: EnrichedMapping
    a_to_blend: EnrichedMapping
    b_to_blend: EnrichedMapping
    blend_to_a: EnrichedMapping
    blend_to_b: EnrichedMapping

    @property
    def mappings(self) -> tuple[EnrichedMapping, ...]:
        return (self.generic_to_a, self.generic_to_b, self.a_to_blend, self.b_to_blend,
                self.blend_to_a, self.blend_to_b)

    @property
    def forward(self) -> tuple[EnrichedMapping, ...]:
        return self.mappings[:4]

    @property
    def forward_valid(self) -> bool:
        return all(item.is_valid for item in self.forward)

    @property
    def diagnostics(self) -> tuple[HomDiagnostic, ...]:
        return tuple(d for item in self.mappings for d in item.diagnostics)

    def span_commutation_failures(self) -> tuple[tuple[str, str, str], ...]:
        """Generic properties g with i_A(sigma_A g) != i_B(sigma_B g), judged on attempted maps."""
        failures = []
        for g in self.generic_to_a.object_map:
            left = self.a_to_blend.object_map.get(self.generic_to_a.object_map[g])
            right = (self.b_to_blend.object_map.get(self.generic_to_b.object_map[g])
                     if g in self.generic_to_b.object_map else None)
            if left is None or right is None:
                continue
            if left != right:
                failures.append((g.property_name, left.property_name, right.property_name))
        return tuple(failures)

    def cocone(self) -> VCocone | None:
        """The checked cocone, or ``None`` unless all four forward mappings are valid and commute."""
        if not self.forward_valid or self.span_commutation_failures():
            return None
        return VCocone(
            self.generic_to_a.morphism, self.generic_to_b.morphism,
            self.a_to_blend.morphism, self.b_to_blend.morphism, name="candidate_cocone",
        )


def _candidates_from_correspondences(
    correspondences: Sequence[PropertyCorrespondence], side: str
) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    for row in correspondences:
        target = row.source_a if side == "a" else row.source_b
        result.setdefault(canonical_identifier(row.generic), []).append(canonical_identifier(target))
    return result


def _forward_naming_candidates(
    source: VCategory, naming_of, partners: Mapping[str, tuple[str, ...]], kind: MappingKind,
) -> tuple[dict[str, list[str]], list[HomDiagnostic]]:
    candidates: dict[str, list[str]] = {}
    warnings: list[HomDiagnostic] = []
    for obj in source.objects:
        name = obj.property_name
        candidates[name] = [naming_of(name)]
        if len(partners.get(name, ())) > 1:
            warnings.append(HomDiagnostic(
                "ambiguous-correspondence", Severity.WARNING, f"{kind.value}:{name}",
                f"appears in several (Generic A B) rows with partners {', '.join(partners[name])}; "
                "the colimit used the first row"))
    return candidates, warnings


def _reconstruction(forward: EnrichedMapping, kind: MappingKind, side: str) -> EnrichedMapping:
    provenance = MappingProvenance(ProvenanceSource.DERIVED, f"inverse-of:{forward.kind.value}")
    if forward.source is None or forward.target is None or not forward.object_map:
        return _unavailable(kind, f"{forward.kind.value} defines no object images to invert", provenance,
                            forward.target, forward.source)
    preimages: dict[str, list[str]] = {}
    for obj, image in forward.object_map.items():
        preimages.setdefault(image.property_name, []).append(obj.property_name)
    candidates = {image: [names[0]] for image, names in preimages.items()}
    warnings = [
        HomDiagnostic(
            "non-injective-forward", Severity.WARNING, f"{kind.value}:{image}",
            f"{', '.join(names)} map to the same blend property; reconstruction picks {names[0]}")
        for image, names in preimages.items() if len(names) > 1
    ]
    total = len(preimages) == len(list(forward.target.objects))
    bijective = total and all(len(names) == 1 for names in preimages.values()) and len(forward.object_map) == len(preimages)
    return build_mapping(
        kind=kind, source=forward.target, target=forward.source, candidates=candidates,
        provenance=provenance, extra_diagnostics=warnings,
        unmapped_reason=f"blend property has no contribution from input {side.upper()}",
        exact_inverse=bijective,
    )


def build_mappings(
    assembled: AssembledSpaces,
    family: EnrichedCategoryFamily,
    *,
    correspondence_provenance: MappingProvenance = MappingProvenance(
        ProvenanceSource.GENERALIZER, "property-correspondences"),
    colimit_provenance: MappingProvenance = MappingProvenance(ProvenanceSource.COLIMIT, "property-map"),
) -> MappingSet:
    """Build and check all six mappings; reports problems as diagnostics, never raises."""
    names = assembled.names
    categories = family.categories
    cat_a, cat_b = categories.get(names.input_a), categories.get(names.input_b)
    cat_g, cat_c = categories.get(names.generic), categories.get(names.blend)

    def forward(kind, source, target, candidates, provenance, extra=()):
        if source is None or target is None:
            return _unavailable(kind, "a required category was not built (blocked extraction)",
                                provenance, source, target)
        return build_mapping(
            kind=kind, source=source, target=target, candidates=candidates,
            provenance=provenance, extra_diagnostics=extra)

    g_a = forward(MappingKind.GENERIC_TO_A, cat_g, cat_a,
                  _candidates_from_correspondences(assembled.correspondences, "a"),
                  correspondence_provenance)
    g_b = forward(MappingKind.GENERIC_TO_B, cat_g, cat_b,
                  _candidates_from_correspondences(assembled.correspondences, "b"),
                  correspondence_provenance)
    naming: ColimitNaming = assembled.naming
    a_candidates, a_warn = _forward_naming_candidates(
        cat_a, naming.blend_name_a, naming.a_partners, MappingKind.A_TO_BLEND) if cat_a else ({}, [])
    b_candidates, b_warn = _forward_naming_candidates(
        cat_b, naming.blend_name_b, naming.b_partners, MappingKind.B_TO_BLEND) if cat_b else ({}, [])
    a_c = forward(MappingKind.A_TO_BLEND, cat_a, cat_c, a_candidates,
                  colimit_provenance, a_warn)
    b_c = forward(MappingKind.B_TO_BLEND, cat_b, cat_c, b_candidates,
                  colimit_provenance, b_warn)
    result = MappingSet(
        family, g_a, g_b, a_c, b_c,
        _reconstruction(a_c, MappingKind.BLEND_TO_A, "a"),
        _reconstruction(b_c, MappingKind.BLEND_TO_B, "b"),
    )
    failures = result.span_commutation_failures()
    log_diagnostics("mappings", result.diagnostics)
    log_stage(
        "mappings",
        **{item.kind.value: item.status.value for item in result.mappings},
        cocone_commutes=not failures and result.forward_valid,
    )
    return result
