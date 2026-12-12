"""Deterministic MeTTa terms and JSON artifacts for mappings and comparison evidence.

MeTTa terms follow ``core_representation/v_enriched.metta`` exactly.  Note the
argument order of ``VCocone`` there: Name, GenericToLeft, GenericToRight,
LeftToApex, RightToApex (the Python dataclass keeps ``name`` last).  Terms embed the
full category terms, so the validators' structural ``==`` comparisons hold between
every occurrence of the same category.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any
import json

from a_quantale_theoretic_approach.core_representation.sexpr import atom_name, parse_s_expr
from a_quantale_theoretic_approach.core_representation.product_quantale import ProductQuantale
from a_quantale_theoretic_approach.core_representation.v_enriched import VCategory, VCocone, VMorphism
from a_quantale_theoretic_approach.core_representation.world_atom import metta_atom

from .comparison import ColimitVerification, ComparisonEvidence, PreservationReport, ReconstructionReport
from .mappings import EnrichedMapping, MappingSet
from .serialization import object_label, category_to_metta

MAPPINGS_SCHEMA = "hom-mappings/v1"
COMPARISON_SCHEMA = "hom-comparison-evidence/v1"


def morphism_to_metta(morphism: VMorphism) -> str:
    pairs = " ".join(
        f"({metta_atom(object_label(obj))} {metta_atom(object_label(morphism.map_object(obj)))})"
        for obj in morphism.source.objects
    )
    return (
        f"(VMorphism {metta_atom(morphism.name)} {category_to_metta(morphism.source)} "
        f"{category_to_metta(morphism.target)} ({pairs}))"
    )


def cocone_to_metta(cocone: VCocone) -> str:
    return (
        f"(VCocone {metta_atom(cocone.name)} {morphism_to_metta(cocone.generic_to_left)} "
        f"{morphism_to_metta(cocone.generic_to_right)} {morphism_to_metta(cocone.left_to_apex)} "
        f"{morphism_to_metta(cocone.right_to_apex)})"
    )


def vcolimit_to_metta(verification: ColimitVerification, name: str = "blend_colimit") -> str:
    """The ``VColimit`` certificate; only a scoped-verified result may be rendered."""
    if not verification.certificate_ready:
        raise ValueError("Only a scoped-verified colimit can be rendered as a VColimit certificate.")
    comparisons = " ".join(cocone_to_metta(o.cocone) for o in verification.outcomes)
    witnesses = " ".join(
        f"(MediatingWitness {cocone_to_metta(o.cocone)} {morphism_to_metta(o.mediator)})"
        for o in verification.outcomes
    )
    return (
        f"(VColimit {metta_atom(name)} {cocone_to_metta(verification.candidate)} "
        f"(MediatingWitnesses ({witnesses})) (ComparisonScope ({comparisons}) Exhaustive))"
    )


def category_from_metta(text: str) -> VCategory:
    """Parse ``(VCategory Name (Worlds...) (Objects...) ((s t (Q (worlds...) degree)) ...))``.

    Objects become plain strings; used for supplied comparison categories and for the
    round-trip test of ``category_to_metta``.
    """
    return category_from_tree(parse_s_expr(text)[0])


def category_from_tree(tree) -> VCategory:
    """Same as ``category_from_metta`` for an already parsed expression."""
    if not isinstance(tree, list) or len(tree) != 5 or tree[0] != "VCategory":
        raise ValueError("Expected (VCategory Name (Worlds) (Objects) (Homs)).")
    universe = tuple(atom_name(w) for w in tree[2])
    objects = tuple(atom_name(o) for o in tree[3])
    homs = {}
    for entry in tree[4]:
        source, target, value = entry
        if not isinstance(value, list) or value[0] != "Q":
            raise ValueError("Hom entries must end in (Q (worlds...) degree).")
        homs[(atom_name(source), atom_name(target))] = ProductQuantale.from_worlds(
            tuple(atom_name(w) for w in value[1]), float(atom_name(value[2])), universe)
    return VCategory(atom_name(tree[1]), objects, homs, universe=universe)


# ----------------------------- JSON artifacts --------------------------------

def mapping_to_dict(mapping: EnrichedMapping) -> dict[str, Any]:
    return {
        "kind": mapping.kind.value,
        "status": mapping.status.value,
        "source": None if mapping.source is None else mapping.source.name,
        "target": None if mapping.target is None else mapping.target.name,
        "object_map": {
            source.property_name: target.property_name
            for source, target in sorted(mapping.object_map.items(), key=lambda kv: kv[0].property_name)
        },
        "exact_inverse": mapping.exact_inverse,
        "provenance": {"source": mapping.provenance.source.value, "detail": mapping.provenance.detail},
        "diagnostics": [item.to_dict() for item in mapping.diagnostics],
    }


def mappings_to_dict(family: MappingSet) -> dict[str, Any]:
    return {
        "schema": MAPPINGS_SCHEMA,
        "perspective": family.family.perspective,
        "forward_valid": family.forward_valid,
        "mappings": [mapping_to_dict(item) for item in family.mappings],
    }


def _preservation_to_dict(report: PreservationReport) -> dict[str, Any]:
    return {
        "mapping": report.mapping,
        "counts": {key.value: value for key, value in report.counts.items()},
        "accommodates_source": report.accommodates_source,
        "lost": [list(entry.source_pair) for entry in report.lost],
        "emergent": [list(entry.source_pair) for entry in report.emergent],
    }


def _reconstruction_to_dict(report: ReconstructionReport) -> dict[str, Any]:
    def value(item):
        return None if item is None else item.to_metta()

    return {
        "side": report.side,
        "forward": report.forward,
        "reverse": report.reverse,
        "strict": report.strict,
        "complete": report.complete,
        "unreconstructable": list(report.unreconstructable),
        "recoverability": value(report.recoverability),
        "functoriality": value(report.functoriality),
        "graded": value(report.graded),
        "violations": report.violations,
        "exact_on_all": all(entry.exact for entry in report.entries),
    }


def comparison_to_dict(evidence: ComparisonEvidence) -> dict[str, Any]:
    verification = evidence.verification
    return {
        "schema": COMPARISON_SCHEMA,
        "verification": {
            "status": verification.status.value,
            "exhaustive_declared": verification.scope.exhaustive,
            "scope": verification.scope.description,
            "declared_comparisons": None if verification.scope.comparisons is None else list(verification.scope.comparisons),
            "comparisons": [
                {"name": o.name, "status": o.status.value, "provenance": list(o.provenance),
                 "diagnostics": [d.to_dict() for d in o.diagnostics]}
                for o in verification.outcomes
            ],
            "diagnostics": [d.to_dict() for d in verification.diagnostics],
        },
        "preservation": {k.value: _preservation_to_dict(v) for k, v in evidence.preservation.items()},
        "reconstruction": {k: _reconstruction_to_dict(v) for k, v in evidence.reconstruction.items()},
        "unpacking": None if evidence.unpacking is None else evidence.unpacking.to_metta(),
    }


def write_json(value: Mapping[str, Any], path: str | Path) -> None:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
