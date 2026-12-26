from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType

from a_quantale_theoretic_approach.core_representation.v_enriched import VCategory, VCocone, VMorphism

from .construction import EnrichedCategoryFamily
from .contracts import PropertyObject
from .evidence import canonical_identifier
from .serialization import object_label
from .spaces import AssembledSpaces, Correspondence, Diag

FORWARD_KINDS = ("generic_to_a", "generic_to_b", "a_to_blend", "b_to_blend")
ALL_KINDS = FORWARD_KINDS + ("blend_to_a", "blend_to_b")
_MAX_VIOLATIONS = 5


class MappingStatus(str, Enum):
    VALID = "valid"
    AMBIGUOUS = "ambiguous"
    PARTIAL = "partial"
    UNSUPPORTED = "unsupported"
    INVALID = "invalid"


@dataclass(frozen=True)
class EnrichedMapping:
    kind: str
    status: MappingStatus
    source: VCategory | None
    target: VCategory | None
    object_map: Mapping[PropertyObject, PropertyObject]
    morphism: VMorphism | None
    provenance: str
    diagnostics: tuple[Diag, ...] = ()
    exact_inverse: bool | None = None

    @property
    def is_valid(self) -> bool:
        return self.status is MappingStatus.VALID and self.morphism is not None

    def to_dict(self) -> dict[str, object]:
        return {
            "kind": self.kind,
            "status": self.status.value,
            "source": None if self.source is None else self.source.name,
            "target": None if self.target is None else self.target.name,
            "object_map": {
                object_label(s): object_label(t)
                for s, t in sorted(self.object_map.items(), key=lambda kv: object_label(kv[0]))
            },
            "exact_inverse": self.exact_inverse,
            "provenance": self.provenance,
            "diagnostics": [d.to_dict() for d in self.diagnostics],
        }


def build_mapping(
    kind: str,
    source: VCategory | None,
    target: VCategory | None,
    candidates: Mapping[str, Sequence[str]],
    provenance: str,
    *,
    extra: Sequence[Diag] = (),
    unmapped_reason: str = "no correspondence evidence for this object",
    exact_inverse: bool | None = None,
) -> EnrichedMapping:
    if source is None or target is None:
        return EnrichedMapping(
            kind, MappingStatus.UNSUPPORTED, source, target, MappingProxyType({}), None,
            provenance, (*extra, Diag("mapping-unavailable", kind, "required category not built")), exact_inverse,
        )

    diags = list(extra)
    target_by_name = {object_label(obj): obj for obj in target.objects}
    obj_map: dict[PropertyObject, PropertyObject] = {}
    for obj in source.objects:
        distinct = tuple(dict.fromkeys(candidates.get(object_label(obj), ())))
        subj = f"{kind}:{object_label(obj)}"
        if not distinct:
            diags.append(Diag("unmapped-object", subj, unmapped_reason))
        elif len(distinct) > 1:
            diags.append(Diag("ambiguous-target", subj, f"multiple targets: {', '.join(distinct)}"))
        elif distinct[0] not in target_by_name:
            diags.append(Diag("target-missing", subj, f"{distinct[0]!r} not in {target.name!r}"))
        else:
            obj_map[obj] = target_by_name[distinct[0]]

    if source.universe != target.universe:
        diags.append(Diag("universe-mismatch", kind, "source and target universes differ"))

    morphism: VMorphism | None = None
    if not any(d.severity == "error" for d in diags):
        cand = VMorphism(kind, source, target, obj_map, validate=False)
        violations = cand.enrichment_violations()
        for v in violations[:_MAX_VIOLATIONS]:
            diags.append(Diag(
                "hom-violation", f"{kind}:{object_label(v.source_object)}->{object_label(v.target_object)}",
                "source Hom exceeds image Hom",
            ))
        if len(violations) > _MAX_VIOLATIONS:
            diags.append(Diag("hom-violation-truncated", kind, f"{len(violations) - _MAX_VIOLATIONS} more", "info"))
        if not violations:
            morphism = cand

    err_codes = {d.code for d in diags if d.severity == "error"}
    if morphism is not None:
        status = MappingStatus.VALID
    elif err_codes & {"target-missing", "hom-violation", "universe-mismatch"}:
        status = MappingStatus.INVALID
    elif "ambiguous-target" in err_codes:
        status = MappingStatus.AMBIGUOUS
    elif obj_map:
        status = MappingStatus.PARTIAL
    else:
        status = MappingStatus.UNSUPPORTED

    return EnrichedMapping(kind, status, source, target, MappingProxyType(obj_map), morphism, provenance, tuple(diags), exact_inverse)


def inverse_on_image(forward: EnrichedMapping, kind: str, side: str) -> EnrichedMapping:
    """Reverse mapping using singleton fibers only; never guesses on merges."""
    prov = f"derived:singleton-fiber:{forward.kind}"
    if not forward.is_valid or forward.source is None or forward.target is None:
        return build_mapping(
            kind, None, None, {}, prov,
            extra=(Diag("forward-not-valid", kind, f"{forward.kind} is {forward.status.value}"),),
        )

    fibers: dict[str, list[str]] = {}
    for src, img in forward.object_map.items():
        fibers.setdefault(object_label(img), []).append(object_label(src))

    # Singleton fibers only; multi-preimage targets stay ambiguous, blend-only stay unmapped.
    candidates = {img: sorted(names) for img, names in fibers.items()}
    blend_only = sorted(object_label(obj) for obj in forward.target.objects if object_label(obj) not in fibers)
    extra: list[Diag] = []
    if blend_only:
        extra.append(Diag("reconstruction-partial-by-construction", kind, f"{len(blend_only)} blend-only properties", "info"))
    exact = len(fibers) == len(forward.target.objects) and all(len(v) == 1 for v in fibers.values())
    return build_mapping(
        kind, forward.target, forward.source, candidates, prov,
        extra=extra, unmapped_reason=f"no preimage in input {side.upper()}", exact_inverse=exact,
    )


def align_rows(rows: Iterable[Correspondence], *, min_strength: float = 0.0) -> tuple[tuple[Correspondence, ...], tuple[Diag, ...]]:
    """Explicit greedy one-to-one alignment ordered by (-strength, generic, a, b)."""
    if not 0.0 <= min_strength <= 1.0:
        raise ValueError("min_strength must be in [0, 1]")
    dedup = {
        (canonical_identifier(r.generic), canonical_identifier(r.source_a), canonical_identifier(r.source_b)): r
        for r in rows
    }
    ordered = sorted(dedup.items(), key=lambda kv: (-kv[1].strength, kv[0]))
    used_a: set[str] = set()
    used_b: set[str] = set()
    used_g: set[str] = set()
    selected: list[Correspondence] = []
    diags: list[Diag] = []
    for (g, a, b), row in ordered:
        reason = (
            "below-threshold" if row.strength < min_strength
            else "a-already-aligned" if a in used_a
            else "b-already-aligned" if b in used_b
            else "generic-already-used" if g in used_g
            else ""
        )
        if reason:
            diags.append(Diag("correspondence-dropped", f"{row.generic}:{row.source_a}:{row.source_b}", reason, "warning"))
        else:
            used_a.add(a)
            used_b.add(b)
            used_g.add(g)
            selected.append(row)
    return tuple(selected), tuple(diags)


def span_commutation_failures(mappings: Mapping[str, EnrichedMapping]) -> tuple[tuple[str, str, str], ...]:
    ga, gb = mappings["generic_to_a"], mappings["generic_to_b"]
    ac, bc = mappings["a_to_blend"], mappings["b_to_blend"]
    failures: list[tuple[str, str, str]] = []
    for g, a_obj in ga.object_map.items():
        b_obj = gb.object_map.get(g)
        left = ac.object_map.get(a_obj)
        right = bc.object_map.get(b_obj) if b_obj is not None else None
        if left is not None and right is not None and left != right:
            failures.append((object_label(g), object_label(left), object_label(right)))
    return tuple(failures)


def build_cocone(mappings: Mapping[str, EnrichedMapping], name: str = "candidate_cocone") -> VCocone | None:
    if not all(mappings[k].is_valid for k in FORWARD_KINDS) or span_commutation_failures(mappings):
        return None
    return VCocone(
        mappings["generic_to_a"].morphism, mappings["generic_to_b"].morphism,  # type: ignore[arg-type]
        mappings["a_to_blend"].morphism, mappings["b_to_blend"].morphism,  # type: ignore[arg-type]
        name=name,
    )


def build_mappings(
    assembled: AssembledSpaces,
    family: EnrichedCategoryFamily,
    *,
    correspondence_provenance: str = "generalizer:property-correspondences",
    colimit_provenance: str = "colimit:property-map",
) -> dict[str, EnrichedMapping]:
    na, nb, ng, nc = assembled.names
    cats = family.categories
    ca, cb, cg, cc = cats.get(na), cats.get(nb), cats.get(ng), cats.get(nc)

    g_to_a: dict[str, list[str]] = {}
    g_to_b: dict[str, list[str]] = {}
    for row in assembled.correspondences:
        g_to_a.setdefault(canonical_identifier(row.generic), []).append(canonical_identifier(row.source_a))
        g_to_b.setdefault(canonical_identifier(row.generic), []).append(canonical_identifier(row.source_b))

    def forward_map(cat: VCategory | None, naming: Mapping[str, str], partners: Mapping[str, tuple[str, ...]], kind: str):
        cands = {object_label(obj): [naming.get(object_label(obj), object_label(obj))] for obj in cat.objects} if cat else {}
        warns = [
            Diag("ambiguous-correspondence", f"{kind}:{p}", f"multiple partners: {', '.join(ps)}", "warning")
            for p, ps in partners.items() if len(ps) > 1
        ]
        return cands, warns

    a_cands, a_warn = forward_map(ca, assembled.naming_a, assembled.partners_a, "a_to_blend")
    b_cands, b_warn = forward_map(cb, assembled.naming_b, assembled.partners_b, "b_to_blend")

    out = {
        "generic_to_a": build_mapping("generic_to_a", cg, ca, g_to_a, correspondence_provenance),
        "generic_to_b": build_mapping("generic_to_b", cg, cb, g_to_b, correspondence_provenance),
        "a_to_blend": build_mapping("a_to_blend", ca, cc, a_cands, colimit_provenance, extra=a_warn),
        "b_to_blend": build_mapping("b_to_blend", cb, cc, b_cands, colimit_provenance, extra=b_warn),
    }
    out["blend_to_a"] = inverse_on_image(out["a_to_blend"], "blend_to_a", "a")
    out["blend_to_b"] = inverse_on_image(out["b_to_blend"], "blend_to_b", "b")
    return out
