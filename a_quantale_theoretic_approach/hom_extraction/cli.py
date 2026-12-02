"""Command-line compatibility entry point for property-level Hom extraction."""

from __future__ import annotations

import argparse
from pathlib import Path

from a_quantale_theoretic_approach.core_representation.product_quantale import (
    ProductQuantale,
)

from .atomspace import ConceptAtomspaceReader
from .builder import HomBuilder, normalize_raw_evidence, policies
from .contracts import HomExtractionRequest, PropertyObject, SpaceKind
from .serialization import result_to_metta, write_result_json


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(
        description="Build a finite property-level enriched category from relation evidence."
    )
    result.add_argument("evidence", nargs="+", help="Raw Concept AtomSpace .metta files")
    result.add_argument("--name", default="DerivedPropertyCategory")
    result.add_argument("--concept", required=True)
    result.add_argument("--space-kind", choices=[item.value for item in SpaceKind], default="input")
    result.add_argument("--perspective", choices=sorted(policies), required=True)
    result.add_argument(
        "--properties",
        "--objects",
        dest="properties",
        nargs="+",
        required=True,
        help="Represented property names (`--objects` is a deprecated compatibility alias).",
    )
    result.add_argument("--world", action="append", dest="worlds", required=True)
    result.add_argument("--json", type=Path, help="Write the versioned artifact as JSON")
    result.add_argument("--metta", type=Path, help="Write the VCategory result as MeTTa")
    return result


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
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
    evidence = normalize_raw_evidence(
        request,
        reader.read_paths(args.evidence),
        policies[args.perspective],
    )
    extraction = HomBuilder().build(request, evidence)
    if args.json:
        write_result_json(extraction, args.json)
    metta = result_to_metta(extraction) + "\n"
    if args.metta:
        args.metta.parent.mkdir(parents=True, exist_ok=True)
        args.metta.write_text(metta, encoding="utf-8")
    if not args.json and not args.metta:
        print(metta, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
