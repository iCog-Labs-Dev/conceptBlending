"""Property correspondences: reading the generalizer's output and selecting an alignment.

Where ``(Generic A B)`` rows come from
--------------------------------------
The Hom stage never invents correspondences.  They are the output of the
generalization component: ``hs-resolve-properties`` asks ``resolve-pair-requests`` for a
generic name for **every** property pair in A x B and returns

    (PairResolutions ((PairResolution (PropertyPairId a b) generic (stv s c)) ...))

``parse_pair_resolutions`` reads that form and keeps ``s * c`` as the row's strength.
The already-supported ``(PropertyMappings (GenericPropertyMapping G A B) ...)`` and
``((G A B) ...)`` forms are read by ``assembly.parse_property_mappings``.

Why a selection step exists
---------------------------
Cartesian output is a relation, not a function: one A property appears in many rows and
two rows can share a generic name.  A generic object must map to exactly one property in
each input (``sigma_A`` and ``sigma_B`` are functions), and the colimit renames a source
property through one row.  ``align_correspondences`` selects a one-to-one alignment
(each A property, each B property and each generic name used at most once) greedily by
descending strength, with a deterministic tie-break, and reports every dropped row.  The
Hom stage stays strict: it blocks on ambiguity instead of choosing silently, so selection
is the caller's explicit decision and is recorded in diagnostics.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from a_quantale_theoretic_approach.core_representation.sexpr import atom_name, parse_s_expr

from .assembly import PropertyCorrespondence, VPredicateSpace
from .diagnostics import HomDiagnostic, Severity
from .evidence import canonical_identifier


def parse_pair_resolutions(text: str) -> tuple[PropertyCorrespondence, ...]:
    """Read generalizer ``PairResolution`` rows into correspondences with a strength."""
    expressions = parse_s_expr(text) if text.strip() else []
    if not expressions or not expressions[0]:
        return ()
    root = expressions[0]
    items = root[1:] if root[0] == "PairResolutions" else root
    if len(items) == 1 and isinstance(items[0], list) and (not items[0] or isinstance(items[0][0], list)):
        items = items[0]
    rows: list[PropertyCorrespondence] = []
    for item in items:
        if not isinstance(item, list) or item[:1] != ["PairResolution"] or len(item) != 4:
            continue
        pair = item[1]
        if not isinstance(pair, list) or len(pair) != 3 or pair[0] != "PropertyPairId":
            continue
        strength = 1.0
        truth = item[3]
        if isinstance(truth, list) and len(truth) == 3 and truth[0] == "stv":
            strength = max(0.0, min(1.0, float(atom_name(truth[1])) * float(atom_name(truth[2]))))
        rows.append(PropertyCorrespondence(
            atom_name(item[2]), atom_name(pair[1]), atom_name(pair[2]), strength))
    return tuple(rows)


@dataclass(frozen=True)
class AlignmentResult:
    selected: tuple[PropertyCorrespondence, ...]
    dropped: tuple[tuple[PropertyCorrespondence, str], ...]
    diagnostics: tuple[HomDiagnostic, ...]


def align_correspondences(
    rows: Iterable[PropertyCorrespondence],
    *,
    min_strength: float = 0.0,
) -> AlignmentResult:
    """Select a one-to-one alignment, greedily by descending strength.

    Tie-break order is (-strength, generic, a, b) over canonical names, so the result
    does not depend on the order of ``rows``.  A row is dropped when its strength is
    below ``min_strength`` or when its A property, B property or generic name is already
    used by a stronger selected row.
    """
    if not 0.0 <= min_strength <= 1.0:
        raise ValueError("min_strength must be in [0, 1].")
    ordered = sorted(
        {
            (canonical_identifier(r.generic), canonical_identifier(r.source_a), canonical_identifier(r.source_b)): r
            for r in rows
        }.items(),
        key=lambda pair: (-pair[1].strength, pair[0]),
    )
    used_a: set[str] = set()
    used_b: set[str] = set()
    used_generic: set[str] = set()
    selected: list[PropertyCorrespondence] = []
    dropped: list[tuple[PropertyCorrespondence, str]] = []
    for (generic, a, b), row in ordered:
        if row.strength < min_strength:
            dropped.append((row, "below-threshold"))
        elif a in used_a:
            dropped.append((row, "a-already-aligned"))
        elif b in used_b:
            dropped.append((row, "b-already-aligned"))
        elif generic in used_generic:
            dropped.append((row, "generic-already-used"))
        else:
            used_a.add(a)
            used_b.add(b)
            used_generic.add(generic)
            selected.append(row)
    diagnostics = tuple(
        HomDiagnostic(
            "correspondence-dropped", Severity.WARNING, f"{row.generic}:{row.source_a}:{row.source_b}",
            f"row dropped by alignment selection: {reason} (strength {row.strength:.3g})")
        for row, reason in dropped
    )
    return AlignmentResult(tuple(selected), tuple(dropped), diagnostics)


def with_name_identities(
    rows: Sequence[PropertyCorrespondence],
    source_a: VPredicateSpace,
    source_b: VPredicateSpace,
) -> tuple[PropertyCorrespondence, ...]:
    """Add an explicit ``(name name name)`` row for same-named properties not yet aligned.

    The colimit merges equal property names whether or not a row relates them.  Making
    that identification an explicit correspondence keeps the generic space, the maps and
    the colimit consistent.  A same-named property that already appears in another row
    is left alone: its alignment was a decision, not an omission.
    """
    aligned_a = {canonical_identifier(r.source_a) for r in rows}
    aligned_b = {canonical_identifier(r.source_b) for r in rows}
    used_generic = {canonical_identifier(r.generic) for r in rows}
    names_b = {item.name for item in source_b.properties}
    added: list[PropertyCorrespondence] = []
    for item in source_a.properties:
        if item.name in names_b and item.name not in aligned_a and item.name not in aligned_b:
            generic = item.name if item.name not in used_generic else f"{item.name}_identity"
            used_generic.add(generic)
            added.append(PropertyCorrespondence(generic, item.name, item.name, 1.0))
    return (*rows, *added)
