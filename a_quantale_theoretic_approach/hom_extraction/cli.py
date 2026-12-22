"""Command-line entry point for automatic property-level Hom extraction."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

from a_quantale_theoretic_approach.core_representation.product_quantale import (
    ProductQuantale,
)

from .atomspace import ConceptAtomspaceReader
from .builder import HomBuilder, normalize_raw_evidence, policies
from .contracts import (
    ExtractionStatus,
    HomExtractionRequest,
    HomExtractionResult,
    PropertyObject,
    SpaceKind,
)
from .extraction import PerspectiveEvidenceExtractor
from .providers import (
    CanonicalJsonlEvidenceProvider,
    MettaVPredicateEvidenceProvider,
    PathMapEvidenceProvider,
)
from .serialization import result_to_metta, write_result_json


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(
        description="Derive properties/worlds and build a finite property-level enriched category."
    )
    result.add_argument(
        "evidence",
        nargs="*",
        help="Canonical JSONL/MeTTa inputs, a PathMap index, or legacy raw evidence",
    )
    result.add_argument("--name", default="DerivedPropertyCategory")
    result.add_argument("--concept", required=True)
    result.add_argument(
        "--space-kind", choices=[item.value for item in SpaceKind], default="input"
    )
    result.add_argument("--perspective", required=True)
    result.add_argument(
        "--provider",
        choices=("canonical-jsonl", "metta", "pathmap", "raw"),
        default=None,
        help="Storage adapter (defaults to canonical JSONL, or raw for legacy manual inputs).",
    )
    result.add_argument(
        "--pathmap-cli",
        type=Path,
        help="PathMap query executable (required with --provider pathmap).",
    )
    result.add_argument(
        "--properties",
        "--objects",
        dest="properties",
        nargs="+",
        help="Legacy raw-mode property names (`--objects` is a compatibility alias).",
    )
    result.add_argument(
        "--world",
        action="append",
        dest="worlds",
        help="Legacy raw-mode worlds; canonical providers derive these automatically.",
    )
    result.add_argument("--json", type=Path, help="Write the versioned artifact as JSON")
    result.add_argument("--metta", type=Path, help="Write the VCategory result as MeTTa")
    return result


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    if not args.evidence:
        raise SystemExit("at least one evidence source is required")
    if args.provider is None:
        args.provider = "raw" if args.properties or args.worlds else "canonical-jsonl"

    if args.provider == "raw":
        if not args.properties or not args.worlds:
            raise SystemExit("raw provider requires --properties and --world")
        extraction = _legacy_raw_extraction(args)
    else:
        provider = _provider_from_args(args)
        prepared = PerspectiveEvidenceExtractor(provider).prepare(
            space_name=args.name,
            concept_name=args.concept,
            space_kind=SpaceKind(args.space_kind),
            perspective=args.perspective,
        )
        for diagnostic in prepared.diagnostics:
            print(
                f"[{diagnostic.code}] {diagnostic.message}"
                + (f" ({diagnostic.evidence_id})" if diagnostic.evidence_id else ""),
                file=sys.stderr,
            )
        if prepared.request is None:
            return 2
        built = HomBuilder().build(prepared.request, prepared.evidence)
        extraction = HomExtractionResult(
            request=built.request,
            status=prepared.status,
            category=built.category,
            traces=built.traces,
            diagnostics=tuple(item.message for item in prepared.diagnostics),
            source_fingerprint=built.source_fingerprint,
        )

    if extraction.status is ExtractionStatus.BLOCKED:
        return 2
    if args.json:
        write_result_json(extraction, args.json)
    metta = result_to_metta(extraction) + "\n"
    if args.metta:
        args.metta.parent.mkdir(parents=True, exist_ok=True)
        args.metta.write_text(metta, encoding="utf-8")
    if not args.json and not args.metta:
        print(metta, end="")
    return 0


def _provider_from_args(args: argparse.Namespace):
    if args.provider == "canonical-jsonl":
        if len(args.evidence) != 1:
            raise SystemExit("canonical-jsonl provider requires exactly one publication path")
        return CanonicalJsonlEvidenceProvider(args.evidence[0])
    if args.provider == "metta":
        return MettaVPredicateEvidenceProvider(args.evidence)
    if len(args.evidence) != 1 or args.pathmap_cli is None:
        raise SystemExit("pathmap provider requires one index and --pathmap-cli")
    return PathMapEvidenceProvider(args.evidence[0], executable=args.pathmap_cli)


def _legacy_raw_extraction(args: argparse.Namespace) -> HomExtractionResult:
    """Retain the prototype mode while canonical providers become the default."""
    universe = tuple(args.worlds)
    support = ProductQuantale.unit(universe)
    properties = tuple(
        PropertyObject(
            space_name=args.name,
            concept_name=args.concept,
            property_name=name,
            perspective=args.perspective,
            support=support,
            provenance=("manual-cli-property",),
        )
        for name in args.properties
    )
    request = HomExtractionRequest(
        space_name=args.name,
        concept_name=args.concept,
        space_kind=SpaceKind(args.space_kind),
        perspective=args.perspective,
        universe=universe,
        properties=properties,
    )
    reader = ConceptAtomspaceReader(support_worlds=universe)
    if args.perspective not in policies:
        raise SystemExit(f"raw provider has no relation policy for {args.perspective}")
    evidence = normalize_raw_evidence(
        request,
        reader.read_paths(args.evidence),
        policies[args.perspective],
    )
    return HomBuilder().build(request, evidence)


if __name__ == "__main__":
    raise SystemExit(main())
