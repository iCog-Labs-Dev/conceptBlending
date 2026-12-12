"""Relationship-preservation, reconstruction and colimit-comparison evidence.

Three kinds of evidence are produced from a ``MappingSet``:

1. ``preservation_report``: how each ordered source pair's Hom-value relates to its
   image under a mapping, in the product order shared with ``VMorphism`` validation.
2. ``reconstruction_report``: how well ``r(i(a))`` recovers each input property ``a``.
   The strict verdict is whether the reverse mapping is a valid ``VMorphism``.  The
   graded verdict is computed on the full subcategory of the blend over the properties
   that have a preimage: ``recoverability`` (``q-split-object-score``) and
   ``functoriality`` (the degree to which the reverse mapping preserves blend Homs).
3. ``verify_colimit_scope``: whether the candidate is a cocone, whether it is the
   object-level quotient of the inputs (``quotient_failures``), and whether each
   *supplied* comparison cocone factors through it.

Comparison cocones are only supplied, never inferred, and mediators are computed from
their legs, never from name similarity.  ``Exhaustive`` is the supplier's declaration.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType

from a_quantale_theoretic_approach.core_representation.product_quantale import ProductQuantale
from a_quantale_theoretic_approach.core_representation.v_enriched import VCategory, VCocone, VMorphism, q_leq

from .contracts import PropertyObject
from .diagnostics import HomDiagnostic, Severity, log_diagnostics, log_stage
from .mappings import EnrichedMapping, MappingKind, MappingSet
from .quantale_ops import has_support, meet

_MAX_LISTED_VIOLATIONS = 3


# ---------------------------------------------------------------------------
# Relationship preservation
# ---------------------------------------------------------------------------

class RelationshipClass(str, Enum):
    PRESERVED = "preserved"          # image Hom equals source Hom
    STRENGTHENED = "strengthened"    # source Hom < image Hom
    WEAKENED = "weakened"            # image Hom < source Hom and still supported
    TRANSFORMED = "transformed"      # incomparable in the product order
    UNSUPPORTED = "unsupported"      # image holds in no world, or an endpoint is unmapped


def classify_relationship(
    source: ProductQuantale, image: ProductQuantale, *, tolerance: float = 1e-12
) -> tuple[RelationshipClass, bool]:
    """Return ``(class, emergent)``; ``emergent`` marks a relation present only in the image."""
    below = q_leq(source, image, tolerance=tolerance)
    above = q_leq(image, source, tolerance=tolerance)
    if below and above:
        return RelationshipClass.PRESERVED, False
    if below:
        return RelationshipClass.STRENGTHENED, not has_support(source)
    if above:
        return (RelationshipClass.WEAKENED if has_support(image) else RelationshipClass.UNSUPPORTED), False
    return RelationshipClass.TRANSFORMED, False


@dataclass(frozen=True)
class PreservationEntry:
    source_pair: tuple[str, str]
    image_pair: tuple[str, str] | None     # ``None`` when an endpoint has no image
    source_value: ProductQuantale
    image_value: ProductQuantale | None
    relationship: RelationshipClass
    emergent: bool = False


@dataclass(frozen=True)
class PreservationReport:
    """Ordered pairs with a supported Hom-value on at least one side."""

    mapping: str
    entries: tuple[PreservationEntry, ...]
    counts: Mapping[RelationshipClass, int]

    @property
    def lost(self) -> tuple[PreservationEntry, ...]:
        return tuple(e for e in self.entries if e.relationship is RelationshipClass.UNSUPPORTED)

    @property
    def emergent(self) -> tuple[PreservationEntry, ...]:
        return tuple(e for e in self.entries if e.emergent)

    @property
    def accommodates_source(self) -> bool:
        """True iff every source Hom is below its image: the enriched-functor condition."""
        return all(
            e.relationship in (RelationshipClass.PRESERVED, RelationshipClass.STRENGTHENED)
            for e in self.entries
        )

    def summary(self) -> str:
        return "/".join(f"{key.value[0]}{self.counts[key]}" for key in RelationshipClass)


def preservation_report(mapping: EnrichedMapping) -> PreservationReport | None:
    """Compare Hom-values before and after ``mapping``; ``None`` if its categories were not built."""
    source, target = mapping.source, mapping.target
    if source is None or target is None:
        return None
    entries: list[PreservationEntry] = []
    for p in source.objects:
        for q in source.objects:
            if p == q:
                continue
            source_value = source.hom(p, q)
            fp, fq = mapping.object_map.get(p), mapping.object_map.get(q)
            pair = (p.property_name, q.property_name)
            if fp is None or fq is None:
                if has_support(source_value):
                    entries.append(PreservationEntry(
                        pair, None, source_value, None, RelationshipClass.UNSUPPORTED))
                continue
            image_value = target.hom(fp, fq)
            if not has_support(source_value) and not has_support(image_value):
                continue
            relationship, emergent = classify_relationship(
                source_value, image_value, tolerance=source.tolerance)
            entries.append(PreservationEntry(
                pair, (fp.property_name, fq.property_name),
                source_value, image_value, relationship, emergent))
    counter = Counter(e.relationship for e in entries)
    counts = MappingProxyType({key: counter.get(key, 0) for key in RelationshipClass})
    return PreservationReport(mapping.name, tuple(entries), counts)


# ---------------------------------------------------------------------------
# Reconstruction (unpacking) evidence
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ReconstructionEntry:
    source_property: str
    image_property: str
    reconstructed_property: str
    forward_hom: ProductQuantale     # Hom(a, r i a) in the input category
    backward_hom: ProductQuantale    # Hom(r i a, a) in the input category
    score: ProductQuantale           # meet of the two
    exact: bool                      # r i a is a itself


@dataclass(frozen=True)
class ReconstructionReport:
    """Strict and graded recovery of one input from the blend.

    ``strict`` is the categorical verdict: the reverse mapping is a total, Hom-preserving
    ``VMorphism``.  ``recoverability`` and ``functoriality`` are evidence on the full
    subcategory of the blend over the properties that have a preimage, and exist whether
    or not ``strict`` holds.
    """

    side: str
    forward: str
    reverse: str
    strict: bool
    entries: tuple[ReconstructionEntry, ...]
    unreconstructable: tuple[str, ...]        # input properties whose image has no reconstruction
    recoverability: ProductQuantale | None    # meet of entry scores; ``None`` without entries
    functoriality: ProductQuantale | None     # meet over blend pairs of Hom_blend => Hom_input
    violations: int                           # blend pairs the reverse mapping does not preserve

    @property
    def complete(self) -> bool:
        return not self.unreconstructable and self.recoverability is not None

    @property
    def graded(self) -> ProductQuantale | None:
        """Recoverability and functoriality together, as a meet."""
        if self.recoverability is None or self.functoriality is None:
            return None
        return meet(self.recoverability, self.functoriality)


def _functoriality(reverse: EnrichedMapping) -> tuple[ProductQuantale | None, int]:
    """Meet over ordered blend pairs with a preimage of ``Hom_blend(c, c') => Hom_input(r c, r c')``."""
    blend, source = reverse.source, reverse.target
    if blend is None or source is None:
        return None, 0
    degree = ProductQuantale.unit(blend.universe)
    violations = 0
    for c, r_c in reverse.object_map.items():
        for d, r_d in reverse.object_map.items():
            blend_hom = blend.hom(c, d)
            if c == d or not has_support(blend_hom):
                continue
            image_hom = source.hom(r_c, r_d)
            degree = meet(degree, blend_hom.residuation(image_hom))
            violations += not q_leq(blend_hom, image_hom, tolerance=blend.tolerance)
    return degree, violations


def reconstruction_report(
    forward: EnrichedMapping, reverse: EnrichedMapping, side: str
) -> ReconstructionReport | None:
    """Evidence computed on object maps even when ``reverse`` is not a valid ``VMorphism``."""
    if forward.source is None or not forward.object_map:
        return None
    entries: list[ReconstructionEntry] = []
    missing: list[str] = []
    recoverability: ProductQuantale | None = None
    for obj in forward.source.objects:
        image = forward.object_map.get(obj)
        back = reverse.object_map.get(image) if image is not None else None
        if back is None:
            missing.append(obj.property_name)
            continue
        forward_hom = forward.source.hom(obj, back)
        backward_hom = forward.source.hom(back, obj)
        score = meet(forward_hom, backward_hom)
        recoverability = score if recoverability is None else meet(recoverability, score)
        entries.append(ReconstructionEntry(
            obj.property_name, image.property_name, back.property_name,
            forward_hom, backward_hom, score, back == obj))
    functoriality, violations = _functoriality(reverse)
    return ReconstructionReport(
        side, forward.name, reverse.name, reverse.is_valid, tuple(entries), tuple(missing),
        recoverability, functoriality, violations)


def unpacking_degree(reports: Mapping[str, ReconstructionReport]) -> ProductQuantale | None:
    """Paper Equation (33): the join over the inputs of each side's graded recovery."""
    values = [report.graded for report in reports.values() if report.graded is not None]
    if not values:
        return None
    degree = values[0]
    for value in values[1:]:
        degree = degree.join(value)
    return degree


# ---------------------------------------------------------------------------
# Colimit verification within a declared finite scope
# ---------------------------------------------------------------------------

class VerificationStatus(str, Enum):
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"    # mappings or comparison inputs unusable
    FAILED_VERIFICATION = "failed_verification"        # a counter-example was found
    COMPATIBLE_COCONE = "compatible_cocone"            # candidate is a cocone; scope not certified
    SCOPED_COLIMIT_VERIFIED = "scoped_colimit_verified"


class ComparisonStatus(str, Enum):
    MEDIATED = "mediated"
    FAILED = "failed"
    INVALID_INPUT = "invalid_input"


@dataclass(frozen=True)
class ComparisonCocone:
    """A supplied alternative cocone over the same span: legs given by property name."""

    name: str
    category: VCategory
    leg_a: Mapping[str, object]      # input-A property name -> object of ``category``
    leg_b: Mapping[str, object]
    provenance: tuple[str, ...] = ("external",)


@dataclass(frozen=True)
class MediatorWitness:
    """A supplier's own mediator for one comparison cocone: checked against the legs, never trusted."""

    comparison: str
    mediator: VMorphism


@dataclass(frozen=True)
class ComparisonScope:
    """The supplier's declaration about the supplied comparison cocones.

    ``comparisons`` optionally names the cocones the supplier claims to be exhaustive; when given,
    it must equal the supplied names, otherwise verification is insufficient.
    """

    exhaustive: bool = False
    description: str = ""
    comparisons: tuple[str, ...] | None = None


@dataclass(frozen=True)
class ComparisonOutcome:
    name: str
    status: ComparisonStatus
    cocone: VCocone | None
    mediator: VMorphism | None
    diagnostics: tuple[HomDiagnostic, ...]
    provenance: tuple[str, ...]


@dataclass(frozen=True)
class ColimitVerification:
    status: VerificationStatus
    candidate: VCocone | None
    outcomes: tuple[ComparisonOutcome, ...]
    scope: ComparisonScope
    diagnostics: tuple[HomDiagnostic, ...]

    @property
    def certificate_ready(self) -> bool:
        return self.status is VerificationStatus.SCOPED_COLIMIT_VERIFIED


def quotient_failures(mappings: MappingSet) -> tuple[HomDiagnostic, ...]:
    """Object-level universal property of the pushout, checked without comparison cocones.

    The pushout's objects are the inputs' objects modulo the equivalence generated by
    ``sigma_A g ~ sigma_B g``.  The candidate must send each class to one blend object,
    distinct classes to distinct blend objects, and hit every blend object.  Classes sent
    to several objects are reported by the cocone check; this reports the other two.
    """
    parent: dict[tuple[str, PropertyObject], tuple[str, PropertyObject]] = {}

    def find(node):
        parent.setdefault(node, node)
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    for g, a_object in mappings.generic_to_a.object_map.items():
        parent[find(("a", a_object))] = find(("b", mappings.generic_to_b.object_map[g]))

    classes_of_image: dict[PropertyObject, set] = {}
    for side, mapping in (("a", mappings.a_to_blend), ("b", mappings.b_to_blend)):
        for obj, blend_object in mapping.object_map.items():
            classes_of_image.setdefault(blend_object, set()).add(find((side, obj)))

    diagnostics = []
    for blend_object in mappings.a_to_blend.target.objects:
        classes = classes_of_image.get(blend_object, set())
        name = blend_object.property_name
        if not classes:
            diagnostics.append(HomDiagnostic(
                "blend-object-without-source", Severity.ERROR, f"candidate:{name}",
                "no input property maps to this blend property, so the blend is not the pushout"))
        elif len(classes) > 1:
            diagnostics.append(HomDiagnostic(
                "merged-without-correspondence", Severity.ERROR, f"candidate:{name}",
                "the blend identifies input properties that no generic property relates"))
    return tuple(diagnostics)


def _leg(name: str, source: VCategory, target: VCategory, by_name: Mapping[str, object]
         ) -> tuple[VMorphism | None, list[HomDiagnostic]]:
    diagnostics: list[HomDiagnostic] = []
    object_map = {}
    for obj in source.objects:
        image = by_name.get(obj.property_name)
        subject = f"{name}:{obj.property_name}"
        if image is None:
            diagnostics.append(HomDiagnostic(
                "leg-unmapped", Severity.ERROR, subject, "comparison leg does not map this property"))
        elif image not in target.object_set:
            diagnostics.append(HomDiagnostic(
                "leg-target-missing", Severity.ERROR, subject,
                f"{image!r} is not an object of the comparison category"))
        else:
            object_map[obj] = image
    if diagnostics:
        return None, diagnostics
    morphism = VMorphism(name, source, target, object_map, validate=False)
    for item in morphism.enrichment_violations()[:_MAX_LISTED_VIOLATIONS]:
        diagnostics.append(HomDiagnostic(
            "leg-hom-violation", Severity.ERROR,
            f"{name}:{item.source_object.property_name}->{item.target_object.property_name}",
            "comparison leg does not preserve this Hom-value"))
    return (None if diagnostics else morphism), diagnostics


def _outcome(comparison: ComparisonCocone, status: ComparisonStatus, diagnostics: list[HomDiagnostic],
             cocone: VCocone | None = None, mediator: VMorphism | None = None) -> ComparisonOutcome:
    return ComparisonOutcome(comparison.name, status, cocone, mediator, tuple(diagnostics), comparison.provenance)


def _witness_problems(candidate: VCocone, comparison: ComparisonCocone, leg_a: VMorphism, leg_b: VMorphism,
                      witness: MediatorWitness) -> list[HomDiagnostic]:
    """A supplied mediator must run blend -> comparison category and factor both legs through the blend."""
    subject = f"{comparison.name}:witness"
    mediator = witness.mediator
    if mediator.source is not candidate.apex or mediator.target is not comparison.category:
        return [HomDiagnostic("witness-endpoints", Severity.ERROR, subject,
                              "supplied mediator is not a map from the blend to the comparison category")]
    problems = []
    for side, to_apex, leg in (("a", candidate.left_to_apex, leg_a), ("b", candidate.right_to_apex, leg_b)):
        for obj, apex_object in to_apex.object_map.items():
            if mediator.map_object(apex_object) != leg.map_object(obj):
                problems.append(HomDiagnostic(
                    "witness-triangle", Severity.ERROR, f"{subject}:{side}:{obj.property_name}",
                    "supplied mediator does not factor the comparison leg through the blend"))
    for item in mediator.enrichment_violations()[:_MAX_LISTED_VIOLATIONS]:
        problems.append(HomDiagnostic(
            "witness-hom-violation", Severity.ERROR,
            f"{subject}:{item.source_object.property_name}->{item.target_object.property_name}",
            "supplied mediator does not preserve this Hom-value"))
    return problems


def _compare_one(candidate: VCocone, comparison: ComparisonCocone,
                 witnesses: Sequence[MediatorWitness] = ()) -> ComparisonOutcome:
    if comparison.category.universe != candidate.apex.universe:
        return _outcome(comparison, ComparisonStatus.INVALID_INPUT, [HomDiagnostic(
            "universe-mismatch", Severity.ERROR, comparison.name,
            "comparison category uses a different universe")])
    leg_a, diagnostics = _leg(f"{comparison.name}_a", candidate.left, comparison.category, comparison.leg_a)
    leg_b, leg_b_diagnostics = _leg(f"{comparison.name}_b", candidate.right, comparison.category, comparison.leg_b)
    diagnostics += leg_b_diagnostics
    if leg_a is None or leg_b is None:
        return _outcome(comparison, ComparisonStatus.INVALID_INPUT, diagnostics)
    for g in candidate.generic.objects:
        via_a = leg_a.map_object(candidate.generic_to_left.map_object(g))
        via_b = leg_b.map_object(candidate.generic_to_right.map_object(g))
        if via_a != via_b:
            diagnostics.append(HomDiagnostic(
                "cocone-noncommuting", Severity.ERROR, f"{comparison.name}:{g.property_name}",
                f"legs disagree on the shared generic property: {via_a!r} vs {via_b!r}"))
    if diagnostics:
        return _outcome(comparison, ComparisonStatus.INVALID_INPUT, diagnostics)
    comparison_cocone = VCocone(
        candidate.generic_to_left, candidate.generic_to_right, leg_a, leg_b, name=comparison.name)

    # Mediator apex -> comparison category, defined from the supplied legs only.
    images: dict[PropertyObject, list[object]] = {obj: [] for obj in candidate.apex.objects}
    for obj, apex_object in candidate.left_to_apex.object_map.items():
        images[apex_object].append(leg_a.map_object(obj))
    for obj, apex_object in candidate.right_to_apex.object_map.items():
        images[apex_object].append(leg_b.map_object(obj))
    mediator_map = {}
    for apex_object, candidates in images.items():
        distinct = list(dict.fromkeys(candidates))
        if len(distinct) == 1:
            mediator_map[apex_object] = distinct[0]
        else:
            diagnostics.append(HomDiagnostic(
                "mediator-undefined", Severity.ERROR, f"{comparison.name}:{apex_object.property_name}",
                "the legs give this blend property " + (
                    "no image" if not distinct else "several images: " + ", ".join(repr(item) for item in distinct))))
    if diagnostics:
        return _outcome(comparison, ComparisonStatus.FAILED, diagnostics, comparison_cocone)
    mediator = VMorphism(f"mediator_{comparison.name}", candidate.apex, comparison.category,
                         mediator_map, validate=False)
    for item in mediator.enrichment_violations()[:_MAX_LISTED_VIOLATIONS]:
        diagnostics.append(HomDiagnostic(
            "mediator-hom-violation", Severity.ERROR,
            f"{comparison.name}:{item.source_object.property_name}->{item.target_object.property_name}",
            "the comparison category does not accommodate this blend Hom-value"))
    if diagnostics:
        return _outcome(comparison, ComparisonStatus.FAILED, diagnostics, comparison_cocone)
    for witness in witnesses:
        diagnostics.extend(_witness_problems(candidate, comparison, leg_a, leg_b, witness))
    if diagnostics:
        return _outcome(comparison, ComparisonStatus.INVALID_INPUT, diagnostics, comparison_cocone)
    return _outcome(comparison, ComparisonStatus.MEDIATED, diagnostics, comparison_cocone, mediator)


def verify_colimit_scope(
    mappings: MappingSet,
    comparisons: Sequence[ComparisonCocone] = (),
    scope: ComparisonScope | None = None,
    witnesses: Sequence[MediatorWitness] = (),
) -> ColimitVerification:
    """Classify the candidate as insufficient, failed, a compatible cocone, or scoped-verified."""
    scope = scope or ComparisonScope()
    diagnostics: list[HomDiagnostic] = []

    def finish(status: VerificationStatus, candidate=None, outcomes=()) -> ColimitVerification:
        log_diagnostics("comparison", diagnostics + [d for o in outcomes for d in o.diagnostics])
        log_stage("comparison", status=status.value, comparisons=len(outcomes),
                  mediated=sum(o.status is ComparisonStatus.MEDIATED for o in outcomes),
                  exhaustive_declared=scope.exhaustive)
        return ColimitVerification(status, candidate, tuple(outcomes), scope, tuple(diagnostics))

    if not mappings.forward_valid:
        invalid = [item.name for item in mappings.forward if not item.is_valid]
        diagnostics.append(HomDiagnostic(
            "forward-mappings-unusable", Severity.ERROR, "candidate",
            "invalid forward mappings: " + ", ".join(invalid)))
        return finish(VerificationStatus.INSUFFICIENT_EVIDENCE)
    for g, via_a, via_b in mappings.span_commutation_failures():
        diagnostics.append(HomDiagnostic(
            "cocone-noncommuting", Severity.ERROR, f"candidate:{g}",
            f"i_A sigma_A gives {via_a} but i_B sigma_B gives {via_b}"))
    diagnostics.extend(quotient_failures(mappings))
    if diagnostics:
        return finish(VerificationStatus.FAILED_VERIFICATION)
    candidate = mappings.cocone()
    names = [item.name for item in comparisons]
    if len(names) != len(set(names)):
        diagnostics.append(HomDiagnostic(
            "duplicate-comparison", Severity.ERROR, "comparisons", "comparison cocone names must be unique"))
        return finish(VerificationStatus.INSUFFICIENT_EVIDENCE, candidate)
    declared = scope.comparisons
    if declared is not None and set(declared) != set(names):
        diagnostics.append(HomDiagnostic(
            "scope-mismatch", Severity.ERROR, "scope",
            f"declared scope lists {sorted(declared)} but the supplied comparisons are {sorted(names)}"))
        return finish(VerificationStatus.INSUFFICIENT_EVIDENCE, candidate)
    unknown = sorted({item.comparison for item in witnesses} - set(names))
    if unknown:
        diagnostics.append(HomDiagnostic(
            "witness-unknown-comparison", Severity.ERROR, "witnesses",
            "mediator witnesses name no supplied comparison: " + ", ".join(unknown)))
        return finish(VerificationStatus.INSUFFICIENT_EVIDENCE, candidate)
    if not comparisons:
        diagnostics.append(HomDiagnostic(
            "no-comparison-cocones", Severity.INFO, "candidate",
            "candidate is the object-level pushout; no comparison cocones were supplied"))
        return finish(VerificationStatus.COMPATIBLE_COCONE, candidate)
    outcomes = [
        _compare_one(candidate, item, [w for w in witnesses if w.comparison == item.name]) for item in comparisons]
    if any(o.status is ComparisonStatus.INVALID_INPUT for o in outcomes):
        return finish(VerificationStatus.INSUFFICIENT_EVIDENCE, candidate, outcomes)
    if any(o.status is ComparisonStatus.FAILED for o in outcomes):
        return finish(VerificationStatus.FAILED_VERIFICATION, candidate, outcomes)
    if not scope.exhaustive:
        diagnostics.append(HomDiagnostic(
            "scope-not-declared-exhaustive", Severity.WARNING, "scope",
            "all supplied comparisons factor, but the scope is not declared exhaustive"))
        return finish(VerificationStatus.COMPATIBLE_COCONE, candidate, outcomes)
    return finish(VerificationStatus.SCOPED_COLIMIT_VERIFIED, candidate, outcomes)


# ---------------------------------------------------------------------------
# One-call evidence bundle
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ComparisonEvidence:
    preservation: Mapping[MappingKind, PreservationReport]
    reconstruction: Mapping[str, ReconstructionReport]
    verification: ColimitVerification

    @property
    def unpacking(self) -> ProductQuantale | None:
        return unpacking_degree(self.reconstruction)


def build_comparison_evidence(
    mappings: MappingSet,
    comparisons: Sequence[ComparisonCocone] = (),
    scope: ComparisonScope | None = None,
    witnesses: Sequence[MediatorWitness] = (),
) -> ComparisonEvidence:
    preservation = {
        item.kind: report for item in mappings.forward
        if (report := preservation_report(item)) is not None
    }
    log_stage("preservation", **{kind.value: report.summary() for kind, report in preservation.items()})
    reconstruction = {
        side: report
        for side, forward, reverse in (
            ("a", mappings.a_to_blend, mappings.blend_to_a),
            ("b", mappings.b_to_blend, mappings.blend_to_b),
        )
        if (report := reconstruction_report(forward, reverse, side)) is not None
    }
    log_stage("reconstruction", **{
        side: f"strict={r.strict} complete={r.complete} violations={r.violations}"
        for side, r in reconstruction.items()})
    return ComparisonEvidence(
        MappingProxyType(preservation), MappingProxyType(reconstruction),
        verify_colimit_scope(mappings, comparisons, scope, witnesses))
