from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
import logging

from a_quantale_theoretic_approach.core_representation.product_quantale import ProductQuantale
from a_quantale_theoretic_approach.core_representation.sexpr import AtomTree, atom_name, parse_s_expr, flatten_sexpr
from a_quantale_theoretic_approach.core_representation.v_enriched import q_meet
from a_quantale_theoretic_approach.core_representation.world_atom import metta_atom

from .builder import PerspectivePolicy, policies
from .construction import EnrichedCategoryFamily, HomConstructionInput, PerspectiveHomConstructor
from .contracts import (
    EvidenceOrigin,
    ExtractionStatus,
    HomExtractionRequest,
    PropertyObject,
    RelationshipEvidence,
    SpaceKind,
)
from .evidence import EvidenceProvider, canonical_identifier
from .extraction import EvidenceExtractionResult, PerspectiveEvidenceExtractor

LOGGER = logging.getLogger("a_quantale_theoretic_approach.hom_extraction")


@dataclass(frozen=True)
class Diag:
    code: str
    subject: str
    message: str
    severity: str = "error"

    def to_dict(self) -> dict[str, str]:
        return {"code": self.code, "severity": self.severity, "subject": self.subject, "message": self.message}

    def to_metta(self) -> str:
        return (
            f"(HomDiagnostic {metta_atom(self.code)} {self.severity} "
            f"{metta_atom(self.subject or 'none')} {metta_atom(self.message)})"
        )


@dataclass(frozen=True)
class PropSpec:
    name: str
    worlds: tuple[str, ...]
    degree: float
    term: str = ""  # original MeTTa spelling, e.g. (Unified a b)


@dataclass(frozen=True)
class SpaceSpec:
    concept_name: str
    perspective: str
    properties: tuple[PropSpec, ...]


@dataclass(frozen=True)
class Correspondence:
    generic: str
    source_a: str
    source_b: str
    strength: float = 1.0


@dataclass(frozen=True)
class WorldCluster:
    generic_world: str
    blend_world: str
    source_worlds: tuple[str, ...]


@dataclass(frozen=True)
class AssembledSpaces:
    perspective: str
    names: tuple[str, str, str, str]  # (input_a, input_b, generic, blend)
    inputs: tuple[HomConstructionInput, ...]
    correspondences: tuple[Correspondence, ...]
    naming_a: Mapping[str, str]
    naming_b: Mapping[str, str]
    partners_a: Mapping[str, tuple[str, ...]]
    partners_b: Mapping[str, tuple[str, ...]]
    diagnostics: tuple[Diag, ...]
    blend_terms: Mapping[str, str] = field(default_factory=dict)

    @property
    def blocked(self) -> bool:
        return not self.inputs

    def build_family(self, constructor: PerspectiveHomConstructor | None = None) -> EnrichedCategoryFamily:
        if self.blocked:
            raise ValueError("blocked assembly has no construction inputs")
        return (constructor or PerspectiveHomConstructor()).build(self.inputs)


def _flat(node: AtomTree) -> list[str]:
    if isinstance(node, list):
        return [item for child in node for item in _flat(child)]
    return [atom_name(node)]


def _blend_name(raw_a: str, raw_b: str) -> str:
    a, b = canonical_identifier(raw_a), canonical_identifier(raw_b)
    return a if a == b else f"{a}_{b}"


def _prop_name(node: AtomTree) -> str:
    if isinstance(node, list):
        if len(node) == 3 and node[0] == "Unified":
            return _blend_name(atom_name(node[1]), atom_name(node[2]))
        return canonical_identifier("_".join(_flat(node)))
    return canonical_identifier(atom_name(node))


def parse_vpredicate(source: str | list) -> SpaceSpec:
    """Parse (Concept name [perspective] (V-predicate (Property ...)))."""
    if isinstance(source, str):
        concepts = [n for n in parse_s_expr(source) if isinstance(n, list) and n[:1] == ["Concept"]]
        if len(concepts) != 1:
            raise ValueError(f"expected exactly one Concept expression, found {len(concepts)}")
        tree = concepts[0]
    else:
        tree = source
    if not isinstance(tree, list) or len(tree) < 3 or tree[0] != "Concept":
        raise ValueError("expected (Concept name [perspective] (V-predicate ...))")
    vp = next((c for c in tree if isinstance(c, list) and c[:1] == ["V-predicate"]), None)
    block = next((c for c in (vp or []) if isinstance(c, list) and c[:1] == ["Property"]), None)
    if block is None:
        raise ValueError("missing (V-predicate (Property ...)) block")
    entries = block[1:]
    if len(entries) == 1 and isinstance(entries[0], list) and (not entries[0] or isinstance(entries[0][0], list)):
        entries = entries[0]
    perspective = canonical_identifier(atom_name(tree[2])) if len(tree) == 4 and not isinstance(tree[2], list) else ""
    props: list[PropSpec] = []
    for entry in entries:
        if not isinstance(entry, list) or len(entry) != 3 or not isinstance(entry[1], list) or entry[1][:1] != ["WorldSpecSet"]:
            raise ValueError("expected (name (WorldSpecSet (...)) degree)")
        worlds = tuple(dict.fromkeys(w.strip() for w in _flat(entry[1][1:]) if w.strip()))
        degree = float(atom_name(entry[2]))
        if not 0.0 <= degree <= 1.0:
            raise ValueError("property degree must be in [0, 1]")
        props.append(PropSpec(_prop_name(entry[0]), worlds, degree, flatten_sexpr(entry[0])))
    if len({p.name for p in props}) != len(props):
        raise ValueError("duplicate property names after canonicalization")
    return SpaceSpec(canonical_identifier(atom_name(tree[1])), perspective, tuple(props))


def parse_clusters(text: str) -> tuple[WorldCluster, ...]:
    """Parse ((Generic Blend (Source...)) ...)."""
    exprs = parse_s_expr(text) if text.strip() else []
    if not exprs or exprs[0] == []:
        return ()
    out: list[WorldCluster] = []
    for node in exprs[0]:
        if not isinstance(node, list) or len(node) != 3 or not isinstance(node[2], list):
            raise ValueError(f"invalid world cluster: {node!r}")
        out.append(WorldCluster(atom_name(node[0]), atom_name(node[1]), tuple(atom_name(w) for w in node[2])))
    return tuple(out)


def rewrite_worlds(worlds: Iterable[str], clusters: Sequence[WorldCluster], role: str = "source") -> tuple[str, ...]:
    """First-match world rewrite matching ws-rewrite-world."""
    out: list[str] = []
    for raw in worlds:
        w = raw.strip()
        if role == "blend":
            mapped = w
        else:
            mapped = next(
                (c.blend_world for c in clusters if role == "generic" and c.generic_world == w),
                next((c.blend_world for c in clusters if w in c.source_worlds), w),
            )
        if mapped not in out:
            out.append(mapped)
    return tuple(out)


def cluster_overlaps(clusters: Sequence[WorldCluster]) -> tuple[tuple[str, tuple[str, ...]], ...]:
    seen: dict[str, list[str]] = {}
    for c in clusters:
        for w in c.source_worlds:
            bucket = seen.setdefault(w.strip(), [])
            if c.blend_world not in bucket:
                bucket.append(c.blend_world)
    return tuple((w, tuple(blends)) for w, blends in sorted(seen.items()) if len(blends) > 1)


def parse_rows(value: str | Iterable[Sequence[str] | Correspondence]) -> tuple[Correspondence, ...]:
    """Parse ((G A B) ...), (PropertyMappings (GenericPropertyMapping G A B) ...), or (PairResolutions ...)."""
    if isinstance(value, str):
        exprs = parse_s_expr(value) if value.strip() else []
        if not exprs or not exprs[0]:
            return ()
        root = exprs[0]
        if root[0] == "PairResolutions":
            items = root[1:]
            if len(items) == 1 and isinstance(items[0], list) and (not items[0] or isinstance(items[0][0], list)):
                items = items[0]
            rows: list[Correspondence] = []
            for item in items:
                if isinstance(item, list) and len(item) == 4 and item[0] == "PairResolution":
                    pair, truth = item[1], item[3]
                    if isinstance(pair, list) and len(pair) == 3 and pair[0] == "PropertyPairId":
                        strength = 1.0
                        if isinstance(truth, list) and len(truth) == 3 and truth[0] == "stv":
                            strength = max(0.0, min(1.0, float(atom_name(truth[1])) * float(atom_name(truth[2]))))
                        rows.append(Correspondence(atom_name(item[2]), atom_name(pair[1]), atom_name(pair[2]), strength))
            return tuple(rows)
        items = root[1:] if root[0] == "PropertyMappings" else root
        out: list[Correspondence] = []
        for item in items:
            if isinstance(item, list) and item[:1] == ["GenericPropertyMapping"]:
                item = item[1:]
            if not isinstance(item, list) or len(item) != 3:
                raise ValueError(f"expected (Generic A B), got {item!r}")
            out.append(Correspondence(atom_name(item[0]), atom_name(item[1]), atom_name(item[2])))
        return tuple(out)
    return tuple(
        item if isinstance(item, Correspondence) else Correspondence(str(item[0]), str(item[1]), str(item[2]))
        for item in value
    )


def build_naming(
    rows: Sequence[Correspondence],
) -> tuple[dict[str, str], dict[str, str], dict[str, tuple[str, ...]], dict[str, tuple[str, ...]]]:
    a_map: dict[str, str] = {}
    b_map: dict[str, str] = {}
    pa: dict[str, list[str]] = {}
    pb: dict[str, list[str]] = {}
    for r in rows:
        a, b = canonical_identifier(r.source_a), canonical_identifier(r.source_b)
        unified = _blend_name(r.source_a, r.source_b)
        a_map.setdefault(a, unified)
        b_map.setdefault(b, unified)
        if b not in pa.setdefault(a, []):
            pa[a].append(b)
        if a not in pb.setdefault(b, []):
            pb[b].append(a)
    return a_map, b_map, {k: tuple(v) for k, v in pa.items()}, {k: tuple(v) for k, v in pb.items()}


def parse_colimit_map(
    source_a: SpaceSpec, source_b: SpaceSpec, colimit_map: str | Mapping[str, Mapping[str, str]]
) -> tuple[dict[str, str], dict[str, str]]:
    if isinstance(colimit_map, str):
        exprs = parse_s_expr(colimit_map)
        root = exprs[0] if exprs else []
        if root[:1] == ["PropertyContributionMap"]:
            root = root[1] if len(root) == 2 and isinstance(root[1], list) else root[1:]
        sides = {atom_name(s[0]): s[1] for s in root if isinstance(s, list) and len(s) == 2}
        parsed: dict[str, dict[str, str]] = {}
        for key, spec in (("A", source_a), ("B", source_b)):
            renamed = sides.get(key)
            if not isinstance(renamed, list) or len(renamed) != len(spec.properties):
                raise ValueError(f"colimit property map side {key} length mismatch")
            parsed[key] = {
                p.name: _prop_name(entry[0])
                for p, entry in zip(spec.properties, renamed)
                if isinstance(entry, list) and entry
            }
            if len(parsed[key]) != len(spec.properties):
                raise ValueError(f"colimit property map side {key} has malformed entry")
        return parsed["A"], parsed["B"]
    return (
        {canonical_identifier(k): canonical_identifier(v) for k, v in colimit_map.get("A", {}).items()},
        {canonical_identifier(k): canonical_identifier(v) for k, v in colimit_map.get("B", {}).items()},
    )


def _project_input(
    space_name: str,
    spec: SpaceSpec,
    perspective: str,
    clusters: Sequence[WorldCluster],
    prepared: EvidenceExtractionResult | None,
    provider_attached: bool,
) -> tuple[HomConstructionInput | None, list[Diag]]:
    diags: list[Diag] = []
    rewritten = {p.name: rewrite_worlds(p.worlds, clusters, "source") for p in spec.properties}
    universe = tuple(sorted({w for ws in rewritten.values() for w in ws}))
    if not spec.properties or not universe:
        diags.append(Diag("missing-world-universe", space_name, "no properties or world support"))
        return None, diags

    kb_props = {p.property_name: p for p in prepared.request.properties} if prepared and prepared.request else {}
    objects: dict[str, PropertyObject] = {}
    for p in spec.properties:
        if not rewritten[p.name]:
            diags.append(Diag("property-without-worlds", f"{space_name}:{p.name}", "empty world support", "warning"))
        kb = kb_props.get(p.name)
        prov = tuple(dict.fromkeys((f"vpredicate:{spec.concept_name}",) + (kb.provenance if kb else ())))
        objects[p.name] = PropertyObject(
            space_name, spec.concept_name, p.name, perspective,
            ProductQuantale.from_worlds(rewritten[p.name], p.degree, universe), prov,
        )

    evidence: list[RelationshipEvidence] = []
    no_world = 0
    if prepared is not None:
        for rec in prepared.evidence:
            src, tgt = objects.get(rec.source.property_name), objects.get(rec.target.property_name)
            if src is None or tgt is None:
                continue
            rec_worlds = frozenset(rewrite_worlds((w.label for w in rec.value.logic.value), clusters, "source"))
            worlds = {w for w in src.support.logic.value & tgt.support.logic.value if w.label in rec_worlds}
            if not worlds:
                no_world += 1
                continue
            evidence.append(RelationshipEvidence(
                rec.evidence_id, rec.relation, src, tgt, perspective,
                ProductQuantale.from_worlds(worlds, rec.value.tv.value, universe),
                rec.provenance, rec.origin, rec.evaluation_perspective,
            ))

    if prepared is not None:
        diags += [Diag(d.code, f"{space_name}:{d.evidence_id}" if d.evidence_id else space_name, d.message, "warning") for d in prepared.diagnostics]
    if no_world:
        diags.append(Diag("missing-relation-world-support", space_name, f"{no_world} relations lack shared worlds", "warning"))
    if not provider_attached:
        diags.append(Diag("no-evidence-provider", space_name, "no provider supplied; identities only", "warning"))
    elif prepared is None or prepared.request is None:
        diags.append(Diag("kb-concept-missing", space_name, f"no KB properties for {spec.concept_name}", "warning"))
    elif not evidence:
        diags.append(Diag("no-relation-evidence", space_name, "no relation evidence between properties", "warning"))

    # unsupported-relation-endpoint is reported but not counted: providers also return relations to unrelated terms
    lost = {"no-evidence-provider", "kb-concept-missing", "no-relation-evidence", "missing-relation-world-support", "missing-world-support"}
    incomplete = any(d.code in lost for d in diags)
    status = ExtractionStatus.INCOMPLETE if incomplete else ExtractionStatus.COMPLETE
    req = HomExtractionRequest(space_name, spec.concept_name, SpaceKind.INPUT, perspective, universe, tuple(objects.values()))
    return HomConstructionInput(req, tuple(evidence), status, tuple(f"[{d.code}] {d.message}" for d in diags)), diags


def _assemble_blend(
    space_name: str,
    blend: SpaceSpec,
    perspective: str,
    inputs: Sequence[tuple[str, HomConstructionInput, Mapping[str, str]]],
    inputs_incomplete: bool,
) -> tuple[HomConstructionInput | None, list[Diag]]:
    diags: list[Diag] = []
    universe = tuple(sorted({w for p in blend.properties for w in p.worlds}))
    if not blend.properties or not universe:
        diags.append(Diag("missing-world-universe", space_name, "blend has no properties or world support"))
        return None, diags

    objects = {
        p.name: PropertyObject(
            space_name, blend.concept_name, p.name, perspective,
            ProductQuantale.from_worlds(p.worlds, p.degree, universe),
            (f"colimit-blend:{blend.concept_name}",),
        )
        for p in blend.properties
    }
    evidence: list[RelationshipEvidence] = []
    missing = no_world = collapsed = 0
    for tag, src_input, name_map in inputs:
        for rec in src_input.evidence:
            cs = name_map.get(rec.source.property_name, rec.source.property_name)
            ct = name_map.get(rec.target.property_name, rec.target.property_name)
            if cs not in objects or ct not in objects:
                missing += 1
                continue
            if cs == ct:
                collapsed += 1
                continue
            rec_worlds = {w.label for w in rec.value.logic.value}
            worlds = {w for w in objects[cs].support.logic.value & objects[ct].support.logic.value if w.label in rec_worlds}
            if not worlds:
                no_world += 1
                continue
            prov = tuple(dict.fromkeys(rec.provenance + (f"pushforward:{src_input.request.space_name}->{space_name}",)))
            evidence.append(RelationshipEvidence(
                f"{rec.evidence_id}@{tag}", rec.relation, objects[cs], objects[ct], perspective,
                ProductQuantale.from_worlds(worlds, rec.value.tv.value, universe),
                prov, EvidenceOrigin.GENERATED, rec.evaluation_perspective,
            ))

    if missing:
        diags.append(Diag("pushforward-target-missing", space_name, f"{missing} relations map outside blend", "warning"))
    if no_world:
        diags.append(Diag("missing-relation-world-support", space_name, f"{no_world} pushed relations lack shared worlds", "warning"))
    if collapsed:
        diags.append(Diag("collapsed-relation", space_name, f"{collapsed} relations collapsed to identities", "info"))
    if not evidence:
        diags.append(Diag("no-relation-evidence", space_name, "no input relations pushed into blend", "warning"))
    elif inputs_incomplete:
        diags.append(Diag("derived-from-incomplete-input", space_name, "derived from incomplete input", "warning"))

    incomplete = any(d.code in {"no-relation-evidence", "derived-from-incomplete-input", "missing-relation-world-support"} for d in diags)
    status = ExtractionStatus.INCOMPLETE if incomplete else ExtractionStatus.COMPLETE
    req = HomExtractionRequest(space_name, blend.concept_name, SpaceKind.BLEND, perspective, universe, tuple(objects.values()))
    text = tuple(f"[{d.code}] {d.message}" for d in diags) if incomplete else ()
    return HomConstructionInput(req, tuple(evidence), status, text), diags


def assemble_spaces(
    *,
    perspective: str,
    source_a: SpaceSpec,
    source_b: SpaceSpec,
    blend: SpaceSpec,
    rows: Sequence[Correspondence],
    clusters: Sequence[WorldCluster] = (),
    provider: EvidenceProvider | None = None,
    generic_name: str | None = None,
    generic_spec: SpaceSpec | None = None,
    policy: PerspectivePolicy | None = None,
    colimit_property_map: str | Mapping[str, Mapping[str, str]] | None = None,
) -> AssembledSpaces:
    """Assemble input A, input B, discrete generic, and push-forward blend inputs."""
    persp = canonical_identifier(perspective)
    g_concept = canonical_identifier(generic_name or blend.concept_name)
    names = (f"input_a_{source_a.concept_name}", f"input_b_{source_b.concept_name}", f"generic_{g_concept}", f"blend_{blend.concept_name}")
    naming_a, naming_b, pa, pb = build_naming(rows)
    row_names = set(naming_a) | set(naming_b)  # before a colimit map overrides the naming
    diags: list[Diag] = []

    def blocked(extra: Sequence[Diag]) -> AssembledSpaces:
        all_diags = tuple(diags) + tuple(extra)
        for d in all_diags:
            LOGGER.log(logging.WARNING if d.severity != "info" else logging.INFO, "[HOM] %s %s: %s", d.code, d.subject, d.message)
        return AssembledSpaces(persp, names, (), tuple(rows), naming_a, naming_b, pa, pb, all_diags)

    if colimit_property_map is not None:
        try:
            ca, cb = parse_colimit_map(source_a, source_b, colimit_property_map)
        except ValueError as err:
            return blocked([Diag("colimit-map-mismatch", names[3], str(err))])
        for side, mine, theirs in (("A", naming_a, ca), ("B", naming_b, cb)):
            for k, expected in sorted(mine.items()):
                if theirs.get(k, k) != expected:
                    diags.append(Diag("naming-drift", f"{side}:{k}", f"rows say {expected!r}, colimit says {theirs.get(k, k)!r}", "warning"))
        naming_a, naming_b = ca, cb

    if not rows:
        return blocked([Diag("no-property-correspondences", names[2], "empty generic space (disjoint union not built)")])
    if provider is not None and policy is None and persp not in policies:
        diags.append(Diag("unfiltered-perspective-policy", persp, "no policy for perspective; accepting all relations", "warning"))

    extractor = PerspectiveEvidenceExtractor(provider) if provider is not None else None
    prep = {
        key: extractor.prepare(space_name=sname, concept_name=spec.concept_name, space_kind=SpaceKind.INPUT, perspective=persp, policy=policy)
        if extractor else None
        for key, sname, spec in (("a", names[0], source_a), ("b", names[1], source_b))
    }
    in_a, da = _project_input(names[0], source_a, persp, clusters, prep["a"], provider is not None)
    in_b, db = _project_input(names[1], source_b, persp, clusters, prep["b"], provider is not None)
    diags += da + db
    if in_a is None or in_b is None:
        return blocked([])

    shared = {p.property_name for p in in_a.request.properties} & {p.property_name for p in in_b.request.properties}
    for name in sorted(shared - row_names):
        diags.append(Diag("implicit-name-merge", name, "both inputs share name with no correspondence row", "warning"))

    g_uni = tuple(sorted({w.label for w in (*in_a.request.universe, *in_b.request.universe)}))
    a_obj = {p.property_name: p for p in in_a.request.properties}
    b_obj = {p.property_name: p for p in in_b.request.properties}
    supplied = {p.name: p for p in generic_spec.properties} if generic_spec else {}
    g_sup: dict[str, ProductQuantale] = {}
    g_prov: dict[str, list[str]] = {}
    for r in rows:
        gn = canonical_identifier(r.generic)
        g_sup.setdefault(gn, ProductQuantale.bottom(g_uni))
        g_prov.setdefault(gn, [])
        if gn in supplied:
            item = supplied[gn]
            g_sup[gn] = ProductQuantale.from_worlds(rewrite_worlds(item.worlds, clusters, "generic"), item.degree, g_uni)
            g_prov[gn] = ["generic-vpredicate"]
        elif (ap := a_obj.get(canonical_identifier(r.source_a))) and (bp := b_obj.get(canonical_identifier(r.source_b))):
            g_sup[gn] = g_sup[gn].join(q_meet(ap.support.with_universe(g_uni), bp.support.with_universe(g_uni)))
            g_prov[gn].append(f"generalizer:{r.generic}<-{r.source_a},{r.source_b}")
        else:
            diags.append(Diag("generic-source-missing", f"{names[2]}:{gn}", "correspondence endpoint missing from input", "warning"))
    g_objs = tuple(
        PropertyObject(names[2], g_concept, name, persp, sup, tuple(dict.fromkeys(g_prov[name])) or ("generalizer",))
        for name, sup in g_sup.items()
    )
    in_g = HomConstructionInput(HomExtractionRequest(names[2], g_concept, SpaceKind.GENERIC, persp, g_uni, g_objs))

    incomplete_inputs = ExtractionStatus.INCOMPLETE in (in_a.status, in_b.status)
    in_c, dc = _assemble_blend(names[3], blend, persp, (("A", in_a, naming_a), ("B", in_b, naming_b)), incomplete_inputs)
    diags += dc
    if in_c is None:
        return blocked([])

    for w, blends in cluster_overlaps(clusters):
        diags.append(Diag("world-cluster-overlap", w, f"world maps to multiple blends {list(blends)}", "warning"))
    wa = {w.label for p in in_a.request.properties for w in p.support.logic.value}
    wb = {w.label for p in in_b.request.properties for w in p.support.logic.value}
    if not wa & wb:
        diags.append(Diag("inputs-share-no-world", names[3], "inputs share no world after rewrite", "warning"))

    return AssembledSpaces(persp, names, (in_a, in_b, in_g, in_c), tuple(rows), naming_a, naming_b, pa, pb, tuple(diags),
                           {p.name: p.term for p in blend.properties if p.term})


_BLEND_CODES = frozenset({
    "missing-world-universe", "pushforward-target-missing", "missing-relation-world-support",
    "collapsed-relation", "no-relation-evidence", "derived-from-incomplete-input",
})


def reassemble_blend(assembled: AssembledSpaces, blend: SpaceSpec) -> AssembledSpaces:
    if assembled.blocked or len(assembled.inputs) != 4:
        raise ValueError("reassemble_blend requires an unblocked assembly")
    in_a, in_b, in_g, _ = assembled.inputs
    incomplete = ExtractionStatus.INCOMPLETE in (in_a.status, in_b.status)
    in_c, dc = _assemble_blend(
        assembled.names[3], blend, assembled.perspective,
        (("A", in_a, assembled.naming_a), ("B", in_b, assembled.naming_b)), incomplete,
    )
    terms = {**assembled.blend_terms, **{p.name: p.term for p in blend.properties if p.term}}
    kept = tuple(d for d in assembled.diagnostics if not (d.subject == assembled.names[3] and d.code in _BLEND_CODES))
    if in_c is None:
        return AssembledSpaces(
            assembled.perspective, assembled.names, (), assembled.correspondences,
            assembled.naming_a, assembled.naming_b, assembled.partners_a, assembled.partners_b, (*kept, *dc), terms,
        )
    return AssembledSpaces(
        assembled.perspective, assembled.names, (in_a, in_b, in_g, in_c), assembled.correspondences,
        assembled.naming_a, assembled.naming_b, assembled.partners_a, assembled.partners_b, (*kept, *dc), terms,
    )
