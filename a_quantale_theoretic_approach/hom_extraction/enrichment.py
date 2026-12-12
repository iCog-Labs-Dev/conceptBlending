"""One call from V-predicates to the Hom-owned optimality artifacts.

``build_hom_enrichment`` runs, in order: space assembly (with the world rewrite),
category construction, the six enriched mappings, and the comparison evidence.  It
returns a ``HomEnrichmentResult`` whose status is:

* ``COMPLETE``    all categories have relation evidence and every forward mapping is valid;
* ``INCOMPLETE``  forward mappings are valid but some category lacks relation evidence
                  (its Hom-values are identities only; the gap is in the diagnostics);
* ``BLOCKED``     no usable artifacts: nothing is fabricated, the reason is in the diagnostics.

Reconstruction maps and the ``VColimit`` certificate are optional: when absent they render
as ``()``, which ``q-unpacking-op`` and ``q-vcolimit-integration-op`` already treat as
``Blocked``.  The vital-relation families, cross-space correspondences and relevance
evidence are owned elsewhere; ``HomEnrichmentResult`` exposes the category terms those
producers must build on.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from a_quantale_theoretic_approach.core_representation.sexpr import atom_name, flatten_sexpr, parse_s_expr

from .assembly import (
    AssembledSpaces, VPredicateSpace, assemble_spaces, parse_property_mappings, parse_vpredicate_space,
)
from .coherence import semantic_pairs_metta
from .comparison import (
    ComparisonCocone, ComparisonEvidence, ComparisonScope, build_comparison_evidence,
)
from .construction import EnrichedCategoryFamily
from .contracts import ExtractionStatus
from .diagnostics import HomDiagnostic, Severity, log_diagnostics, log_stage
from .evidence import EvidenceProvider
from .mapping_serialization import (
    category_from_tree, comparison_to_dict, mappings_to_dict, morphism_to_metta, vcolimit_to_metta,
)
from .mappings import EnrichedMapping, MappingSet, build_mappings
from .providers import CanonicalJsonlEvidenceProvider, MettaVPredicateEvidenceProvider, PathMapEvidenceProvider
from .serialization import category_to_metta, quantale_to_metta
from .world_clusters import WorldClusterMap

RESULT_SCHEMA = "hom-enrichment-result/v1"
_STATUS_WORD = {
    ExtractionStatus.COMPLETE: "Ready",
    ExtractionStatus.INCOMPLETE: "Incomplete",
    ExtractionStatus.BLOCKED: "Blocked",
}


# ---------------------------------------------------------------------------
# Text inputs used by the PeTTa bridge and the command line
# ---------------------------------------------------------------------------

def provider_from_spec(kind: str, paths: Sequence[str | Path] = ()) -> EvidenceProvider | None:
    """``none`` | ``canonical-jsonl PATH`` | ``metta PATH...`` | ``pathmap INDEX CLI``."""
    kind = kind.strip().lower()
    if kind == "none":
        return None
    if kind == "canonical-jsonl" and len(paths) == 1:
        return CanonicalJsonlEvidenceProvider(paths[0])
    if kind == "metta" and paths:
        return MettaVPredicateEvidenceProvider(paths)
    if kind == "pathmap" and len(paths) == 2:
        return PathMapEvidenceProvider(paths[0], executable=paths[1])
    raise ValueError(f"Unsupported evidence source: {kind!r} with {len(paths)} path(s).")


def parse_evidence_source(text: str) -> EvidenceProvider | None:
    """Parse ``(EvidenceSource kind path ...)``; empty text means no provider."""
    if not text.strip() or text.strip() == "()":
        return None
    tree = parse_s_expr(text)[0]
    if not isinstance(tree, list) or tree[:1] != ["EvidenceSource"] or len(tree) < 2:
        raise ValueError("Expected (EvidenceSource kind path...).")
    return provider_from_spec(atom_name(tree[1]), [atom_name(item) for item in tree[2:]])


def parse_comparisons(text: str) -> tuple[tuple[ComparisonCocone, ...], ComparisonScope]:
    """Parse ``(Comparisons (Scope Exhaustive|Open "note") (ComparisonCocone Name Category LegA LegB) ...)``."""
    if not text.strip() or text.strip() == "()":
        return (), ComparisonScope()
    tree = parse_s_expr(text)[0]
    if not isinstance(tree, list) or tree[:1] != ["Comparisons"]:
        raise ValueError("Expected (Comparisons ...).")
    scope, cocones = ComparisonScope(), []
    for item in tree[1:]:
        if not isinstance(item, list):
            raise ValueError("Comparison entries must be lists.")
        if item[:1] == ["Scope"]:
            scope = ComparisonScope(atom_name(item[1]) == "Exhaustive", atom_name(item[2]) if len(item) > 2 else "")
        elif item[:1] == ["ComparisonCocone"] and len(item) == 5:
            cocones.append(ComparisonCocone(
                atom_name(item[1]), category_from_tree(item[2]),
                {atom_name(a): atom_name(b) for a, b in item[3]},
                {atom_name(a): atom_name(b) for a, b in item[4]},
                ("external",),
            ))
        else:
            raise ValueError(f"Unrecognized comparison entry: {item[:1]!r}.")
    return tuple(cocones), scope


@dataclass(frozen=True)
class ExternalOptimalityEvidence:
    """MeTTa text of the optimality inputs this stage does not own (vital-relation producers, provenance, relevance).

    The three families must be ``(VitalRelationFamily Perspective Category Relations)`` over the categories this
    stage generates (``HomEnrichmentResult.category_terms``); ``q-build-optimality-context`` requires exactly that.
    """

    family_a: str
    family_b: str
    blend_family: str
    correspondences: str = "()"
    property_evidence: str = "()"
    relevance_evidence: str = "()"


def parse_external_evidence(text: str) -> ExternalOptimalityEvidence | None:
    """``(ExternalOptimalityEvidence FamilyA FamilyB BlendFamily Correspondences PropertyEvidence RelevanceEvidence)``."""
    tree = parse_s_expr(text.strip() or "()")[0]
    if not tree:
        return None
    if tree[0] != "ExternalOptimalityEvidence" or len(tree) != 7:
        raise ValueError("Expected (ExternalOptimalityEvidence FamilyA FamilyB BlendFamily Correspondences "
                         "PropertyEvidence RelevanceEvidence).")
    return ExternalOptimalityEvidence(*(flatten_sexpr(item) for item in tree[1:]))


# ---------------------------------------------------------------------------
# Result
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class HomEnrichmentResult:
    status: ExtractionStatus
    assembled: AssembledSpaces
    family: EnrichedCategoryFamily | None
    mappings: MappingSet | None
    evidence: ComparisonEvidence | None
    diagnostics: tuple[HomDiagnostic, ...]

    @property
    def verification_status(self) -> str:
        return self.evidence.verification.status.value if self.evidence else "none"

    def _mapping_term(self, mapping: EnrichedMapping) -> str:
        return morphism_to_metta(mapping.morphism) if mapping.is_valid else "()"

    def category_terms(self) -> dict[str, str]:
        """MeTTa ``VCategory`` terms the vital-relation producers must build their families on."""
        if self.family is None or self.status is ExtractionStatus.BLOCKED:
            return {}
        names = self.assembled.names
        return {role: category_to_metta(self.family.categories[name]) for role, name in (
            ("InputA", names.input_a), ("InputB", names.input_b),
            ("Generic", names.generic), ("Blend", names.blend))}

    def _hom_terms(self) -> tuple[str, str]:
        """The certificate, and the six maps in the order both artifact atoms use; ``()`` where unavailable."""
        m, verification = self.mappings, self.evidence.verification
        certificate = vcolimit_to_metta(verification) if verification.certificate_ready else "()"
        maps = " ".join(self._mapping_term(item) for item in (
            m.generic_to_a, m.generic_to_b, m.a_to_blend, m.b_to_blend, m.blend_to_a, m.blend_to_b))
        return certificate, maps

    def artifacts_metta(self) -> str:
        """``(HomEnrichmentArtifacts VColimit GenericToA GenericToB AToBlend BToBlend BlendToA BlendToB)``."""
        if self.status is ExtractionStatus.BLOCKED or self.mappings is None or self.evidence is None:
            return "()"
        certificate, maps = self._hom_terms()
        return f"(HomEnrichmentArtifacts {certificate} {maps})"

    def external_problems(self, external: ExternalOptimalityEvidence) -> tuple[HomDiagnostic, ...]:
        """Families that are not built on the generated category they must share with the maps."""
        terms = self.category_terms()
        problems = []
        for label, text, role in (("family_a", external.family_a, "InputA"), ("family_b", external.family_b, "InputB"),
                                  ("blend_family", external.blend_family, "Blend")):
            try:
                family = parse_s_expr(text)[0]
                scoped = (isinstance(family, list) and len(family) == 4 and family[0] == "VitalRelationFamily"
                          and flatten_sexpr(family[2]) == flatten_sexpr(parse_s_expr(terms[role])[0]))
            except (ValueError, KeyError):
                scoped = False
            if not scoped:
                problems.append(HomDiagnostic(
                    "family-scope-mismatch", Severity.ERROR, label,
                    f"{label} must be (VitalRelationFamily Perspective Category Relations) over the generated {role} category"))
        return tuple(problems)

    def optimality_artifacts_metta(self, external: ExternalOptimalityEvidence | None) -> str:
        """The complete ``OptimalityEnrichmentArtifacts`` atom, or ``()`` (Blocked) when it cannot be assembled.

        Nothing is substituted for missing external evidence: without it, with a blocked Hom stage, or with a
        family that is not scoped on the generated categories, the atom is ``()``.
        """
        if external is None or self.status is ExtractionStatus.BLOCKED or self.mappings is None or self.evidence is None:
            return "()"
        if self.external_problems(external):
            return "()"
        certificate, maps = self._hom_terms()
        return (
            f"(OptimalityEnrichmentArtifacts {certificate} {external.family_a} {external.family_b} "
            f"{external.blend_family} {external.correspondences} {maps} "
            f"{external.property_evidence} {external.relevance_evidence})"
        )

    def semantic_coherence_metta(self) -> str:
        if self.family is None or self.status is ExtractionStatus.BLOCKED:
            return "()"
        return semantic_pairs_metta(self.family.results[self.assembled.names.blend])

    def recoverability_metta(self) -> str:
        """``(Recoverability ((Side a Strict Graded) ...) Unpacking)``, with ``()`` fields when no side is reconstructable.

        ``Strict`` is whether the reverse mapping is a valid ``VMorphism`` (the artifact handed to
        ``q-unpacking-op``).  ``Graded`` and ``Unpacking`` are the quantale-valued recovery evidence,
        which exists even when the strict verdict is false.
        """
        reports = {} if self.evidence is None else self.evidence.reconstruction
        if self.status is ExtractionStatus.BLOCKED or not reports:
            return "(Recoverability () ())"

        def value(item) -> str:
            return "()" if item is None else quantale_to_metta(item)

        sides = " ".join(
            f"(Side {side} {report.strict} {value(report.graded)})" for side, report in sorted(reports.items())
        )
        return f"(Recoverability ({sides}) {value(self.evidence.unpacking)})"

    def to_metta(self) -> str:
        roles = self.category_terms()
        categories = "(" + " ".join(f"({role} {term})" for role, term in roles.items()) + ")" if roles else "()"
        diagnostics = " ".join(item.to_metta() for item in self.diagnostics)
        return (
            f"(HomEnrichmentResult {_STATUS_WORD[self.status]} (Categories {categories}) "
            f"(Artifacts {self.artifacts_metta()}) (SemanticCoherence {self.semantic_coherence_metta()}) "
            f"{self.recoverability_metta()} "
            f"(Verification {self.verification_status}) (Diagnostics ({diagnostics})))"
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": RESULT_SCHEMA,
            "status": self.status.value,
            "verification": self.verification_status,
            "mappings": None if self.mappings is None else mappings_to_dict(self.mappings),
            "comparison": None if self.evidence is None else comparison_to_dict(self.evidence),
            "diagnostics": [item.to_dict() for item in self.diagnostics],
        }


def _blocked(assembled: AssembledSpaces, diagnostics: Sequence[HomDiagnostic],
             family=None, mappings=None, evidence=None) -> HomEnrichmentResult:
    result = HomEnrichmentResult(ExtractionStatus.BLOCKED, assembled, family, mappings, evidence, tuple(diagnostics))
    log_stage("enrichment", status="blocked", verification=result.verification_status, artifacts=False)
    return result


def build_hom_enrichment(
    *,
    perspective: str,
    source_a: str | VPredicateSpace,
    source_b: str | VPredicateSpace,
    blend: str | VPredicateSpace,
    property_mappings: str | Sequence,
    world_clusters: str | WorldClusterMap = "",
    provider: EvidenceProvider | None = None,
    generic_name: str | None = None,
    generic_vpredicate: str | VPredicateSpace | None = None,
    comparisons: Sequence[ComparisonCocone] = (),
    scope: ComparisonScope | None = None,
) -> HomEnrichmentResult:
    """Assemble, construct, map and compare; missing evidence yields diagnostics, not exceptions."""
    def as_space(value: str | VPredicateSpace) -> VPredicateSpace:
        return parse_vpredicate_space(value) if isinstance(value, str) else value

    clusters = WorldClusterMap.from_metta(world_clusters) if isinstance(world_clusters, str) else world_clusters
    assembled = assemble_spaces(
        perspective=perspective, source_a=as_space(source_a), source_b=as_space(source_b), blend=as_space(blend),
        correspondences=parse_property_mappings(property_mappings), world_clusters=clusters, provider=provider,
        generic_name=generic_name, generic_vpredicate=as_space(generic_vpredicate) if generic_vpredicate else None)
    if assembled.blocked:
        return _blocked(assembled, assembled.diagnostics)
    try:
        family = assembled.build_family()
    except ValueError as error:
        failure = HomDiagnostic("construction-failed", Severity.ERROR, "family", str(error))
        log_diagnostics("construction", [failure])
        return _blocked(assembled, (*assembled.diagnostics, failure))
    log_stage("construction", status=family.status.value, spaces=len(family.results), universe=len(family.universe))
    mappings = build_mappings(assembled, family)
    evidence = build_comparison_evidence(mappings, comparisons, scope)
    diagnostics = (
        *assembled.diagnostics, *mappings.diagnostics, *evidence.verification.diagnostics,
        *(d for outcome in evidence.verification.outcomes for d in outcome.diagnostics),
    )
    if not mappings.forward_valid:
        return _blocked(assembled, diagnostics, family, mappings, evidence)
    status = ExtractionStatus.COMPLETE if family.status is ExtractionStatus.COMPLETE else ExtractionStatus.INCOMPLETE
    result = HomEnrichmentResult(status, assembled, family, mappings, evidence, tuple(diagnostics))
    log_stage(
        "enrichment", status=status.value, verification=result.verification_status,
        vcolimit=evidence.verification.certificate_ready,
        reconstruction="/".join(f"{side}:strict={r.strict}" for side, r in sorted(evidence.reconstruction.items())),
    )
    return result
