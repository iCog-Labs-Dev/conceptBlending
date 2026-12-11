"""Assemble the four construction inputs (input A, input B, generic, blend).

``PerspectiveEvidenceExtractor.prepare`` derives an input space from a knowledge
base keyed by concept name.  A generic space or a colimit blend is not a concept in
that knowledge base, so those two spaces had no construction path.  This module
closes that gap and applies the one world rewrite (see ``world_clusters``).

Authority rules
---------------
* The V-predicate of each space decides its objects and their support (worlds,
  degree).  The knowledge base supplies only relation evidence.
* Input A and B support worlds are rewritten into blend worlds.
* The generic space is discrete unless relation evidence is supplied: nothing in
  the pipeline asserts relations between generic properties.
* The blend's relation evidence is the push-forward of the inputs' evidence along
  the colimit's property map (origin ``GENERATED``).  It is never looked up by
  name similarity.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from a_quantale_theoretic_approach.core_representation.product_quantale import ProductQuantale
from a_quantale_theoretic_approach.core_representation.sexpr import AtomTree, atom_name, parse_s_expr

from .construction import EnrichedCategoryFamily, HomConstructionInput, PerspectiveHomConstructor
from .contracts import (
    EvidenceOrigin,
    ExtractionStatus,
    HomExtractionRequest,
    PropertyObject,
    RelationshipEvidence,
    SpaceKind,
)
from .diagnostics import HomDiagnostic, Severity, log_diagnostics, log_stage
from .evidence import EvidenceProvider, canonical_identifier
from .extraction import EvidenceExtractionResult, PerspectiveEvidenceExtractor
from .quantale_ops import meet
from .world_clusters import WorldClusterMap, WorldRole


# ---------------------------------------------------------------------------
# V-predicate and correspondence parsing
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class VPredicateProperty:
    name: str                  # canonical identifier
    worlds: tuple[str, ...]    # raw world names as written in the V-predicate
    degree: float


@dataclass(frozen=True)
class VPredicateSpace:
    concept_name: str          # canonical identifier
    perspective: str           # canonical identifier, "" when the form carries none
    properties: tuple[VPredicateProperty, ...]


def blend_property_name(raw_a: str, raw_b: str) -> str:
    """Name of a unified blend property.

    Equals the Python colimit's ``a_b`` (and ``a`` when both raw names are equal)
    and the PeTTa colimit's ``(Unified a b)`` flattened, then canonicalized.
    """
    return canonical_identifier(raw_a if raw_a == raw_b else f"{raw_a}_{raw_b}")


def _flat_atoms(node: AtomTree) -> list[str]:
    if isinstance(node, list):
        return [atom for child in node for atom in _flat_atoms(child)]
    return [atom_name(node)]


def _property_name(node: AtomTree) -> str:
    if isinstance(node, list):
        if len(node) == 3 and node[0] == "Unified":
            return blend_property_name(atom_name(node[1]), atom_name(node[2]))
        return canonical_identifier("_".join(_flat_atoms(node)))
    return canonical_identifier(atom_name(node))


def parse_vpredicate_space(source: str | list) -> VPredicateSpace:
    """Parse ``(Concept name [perspective] (V-predicate (Property ...)))``.

    Accepts both property layouts used in the repository (entries listed directly
    or wrapped in one list), flat or wrapped world names, and the PeTTa colimit's
    ``(Unified a b)`` property names.
    """
    tree = source
    if isinstance(source, str):
        expressions = [node for node in parse_s_expr(source) if isinstance(node, list) and node[:1] == ["Concept"]]
        if len(expressions) != 1:
            raise ValueError(f"Expected exactly one Concept expression, found {len(expressions)}.")
        tree = expressions[0]
    if not isinstance(tree, list) or len(tree) < 3 or tree[0] != "Concept":
        raise ValueError("Expected (Concept name [perspective] (V-predicate ...)).")
    body = next((c for c in tree if isinstance(c, list) and c[:1] == ["V-predicate"]), None)
    block = next((c for c in (body or []) if isinstance(c, list) and c[:1] == ["Property"]), None)
    if block is None:
        raise ValueError("Concept has no (V-predicate (Property ...)) block.")
    entries = block[1:]
    if len(entries) == 1 and isinstance(entries[0], list) and (not entries[0] or isinstance(entries[0][0], list)):
        entries = entries[0]
    perspective = ""
    if len(tree) == 4 and not isinstance(tree[2], list):
        perspective = canonical_identifier(atom_name(tree[2]))
    properties: list[VPredicateProperty] = []
    for entry in entries:
        if not isinstance(entry, list) or len(entry) != 3:
            raise ValueError("Property entry must be (name (WorldSpecSet (...)) degree).")
        world_node = entry[1]
        if not isinstance(world_node, list) or world_node[:1] != ["WorldSpecSet"]:
            raise ValueError("Property entry must contain (WorldSpecSet (...)).")
        worlds = tuple(dict.fromkeys(w.strip() for w in _flat_atoms(world_node[1:]) if w.strip()))
        degree = float(atom_name(entry[2]))
        if not 0.0 <= degree <= 1.0:
            raise ValueError("Property degree must be in [0, 1].")
        properties.append(VPredicateProperty(_property_name(entry[0]), worlds, degree))
    names = [item.name for item in properties]
    if len(names) != len(set(names)):
        raise ValueError("Property names must be unique after canonicalization.")
    return VPredicateSpace(canonical_identifier(atom_name(tree[1])), perspective, tuple(properties))


@dataclass(frozen=True)
class PropertyCorrespondence:
    """One ``(Generic A B)`` row: the generic property and its two source properties (raw names)."""

    generic: str
    source_a: str
    source_b: str


def parse_property_mappings(value: str | Iterable[Sequence[str] | PropertyCorrespondence]) -> tuple[PropertyCorrespondence, ...]:
    """Accept the colimit's ``((G A B) ...)`` (or ``(PropertyMappings (GenericPropertyMapping G A B) ...)``)."""
    rows: list[Sequence[str]] = []
    if isinstance(value, str):
        expressions = parse_s_expr(value) if value.strip() else []
        if expressions and expressions[0]:
            root = expressions[0]
            items = root[1:] if root[0] == "PropertyMappings" else root
            for item in items:
                if isinstance(item, list) and item[:1] == ["GenericPropertyMapping"]:
                    item = item[1:]
                if not isinstance(item, list) or len(item) != 3:
                    raise ValueError(f"Property mapping must be (Generic A B); got {item!r}.")
                rows.append([atom_name(part) for part in item])
    else:
        for item in value:
            rows.append(
                (item.generic, item.source_a, item.source_b)
                if isinstance(item, PropertyCorrespondence)
                else tuple(str(part) for part in item)
            )
    return tuple(PropertyCorrespondence(*row) for row in rows)


@dataclass(frozen=True)
class ColimitNaming:
    """Source-property -> blend-property names exactly as the colimit assigns them.

    ``q-map-a-property-name`` takes the *first* triple that mentions the property, so a
    property that occurs in several triples is silently resolved by the colimit.  The
    ``*_partners`` maps keep every distinct partner so that ambiguity is reportable.
    """

    a_to_blend: Mapping[str, str]
    b_to_blend: Mapping[str, str]
    a_partners: Mapping[str, tuple[str, ...]]
    b_partners: Mapping[str, tuple[str, ...]]

    def blend_name_a(self, name: str) -> str:
        return self.a_to_blend.get(name, name)

    def blend_name_b(self, name: str) -> str:
        return self.b_to_blend.get(name, name)


def colimit_naming(correspondences: Iterable[PropertyCorrespondence]) -> ColimitNaming:
    a_to_blend: dict[str, str] = {}
    b_to_blend: dict[str, str] = {}
    a_partners: dict[str, list[str]] = {}
    b_partners: dict[str, list[str]] = {}
    for row in correspondences:
        a, b = canonical_identifier(row.source_a), canonical_identifier(row.source_b)
        unified = blend_property_name(row.source_a, row.source_b)
        a_to_blend.setdefault(a, unified)
        b_to_blend.setdefault(b, unified)
        a_partners.setdefault(a, [])
        if b not in a_partners[a]:
            a_partners[a].append(b)
        b_partners.setdefault(b, [])
        if a not in b_partners[b]:
            b_partners[b].append(a)
    return ColimitNaming(
        a_to_blend, b_to_blend,
        {k: tuple(v) for k, v in a_partners.items()},
        {k: tuple(v) for k, v in b_partners.items()},
    )


# ---------------------------------------------------------------------------
# Space assembly
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class SpaceNames:
    input_a: str
    input_b: str
    generic: str
    blend: str


@dataclass(frozen=True)
class AssembledSpaces:
    """The four construction inputs plus the naming needed to map between them."""

    perspective: str
    names: SpaceNames
    inputs: tuple[HomConstructionInput, ...]      # input A, input B, generic, blend
    correspondences: tuple[PropertyCorrespondence, ...]
    naming: ColimitNaming
    diagnostics: tuple[HomDiagnostic, ...]

    @property
    def blocked(self) -> bool:
        return not self.inputs

    def build_family(self, constructor: PerspectiveHomConstructor | None = None) -> EnrichedCategoryFamily:
        if self.blocked:
            raise ValueError("Blocked assembly has no construction inputs; inspect diagnostics.")
        return (constructor or PerspectiveHomConstructor()).build(self.inputs)


def _text(diagnostics: Iterable[HomDiagnostic]) -> tuple[str, ...]:
    return tuple(f"[{item.code}] {item.message}" for item in diagnostics)


def _project_input(
    *,
    space_name: str,
    vpredicate: VPredicateSpace,
    perspective: str,
    world_map: WorldClusterMap,
    prepared: EvidenceExtractionResult | None,
    provider_attached: bool,
) -> tuple[HomConstructionInput | None, list[HomDiagnostic]]:
    diagnostics: list[HomDiagnostic] = []
    rewritten = {
        item.name: world_map.rewrite_worlds(item.worlds, WorldRole.SOURCE) for item in vpredicate.properties
    }
    universe = tuple(sorted({world for worlds in rewritten.values() for world in worlds}))
    if not vpredicate.properties or not universe:
        diagnostics.append(HomDiagnostic(
            "missing-world-universe", Severity.ERROR, space_name,
            f"{vpredicate.concept_name} has no properties or no possible-world support to build a category from."))
        return None, diagnostics

    kb_objects = {}
    if prepared is not None and prepared.request is not None:
        kb_objects = {item.property_name: item for item in prepared.request.properties}
    objects: dict[str, PropertyObject] = {}
    for item in vpredicate.properties:
        worlds = rewritten[item.name]
        if not worlds:
            diagnostics.append(HomDiagnostic(
                "property-without-worlds", Severity.WARNING, f"{space_name}:{item.name}",
                "property has no possible worlds; its support is empty"))
        kb = kb_objects.get(item.name)
        provenance = (f"vpredicate:{vpredicate.concept_name}",) + (kb.provenance if kb is not None else ())
        objects[item.name] = PropertyObject(
            space_name=space_name,
            concept_name=vpredicate.concept_name,
            property_name=item.name,
            perspective=perspective,
            support=ProductQuantale.from_worlds(worlds, item.degree, universe),
            provenance=tuple(dict.fromkeys(provenance)),
        )

    evidence: list[RelationshipEvidence] = []
    excluded = no_shared_world = 0
    if prepared is not None:
        for record in prepared.evidence:
            source = objects.get(record.source.property_name)
            target = objects.get(record.target.property_name)
            if source is None or target is None:
                excluded += 1
                continue
            worlds = source.support.logic.value & target.support.logic.value
            if not worlds:
                no_shared_world += 1
                continue
            evidence.append(RelationshipEvidence(
                evidence_id=record.evidence_id,
                relation=record.relation,
                source=source,
                target=target,
                perspective=perspective,
                value=ProductQuantale.from_worlds(worlds, record.value.tv.value, universe),
                provenance=record.provenance,
                origin=record.origin,
                evaluation_perspective=record.evaluation_perspective,
            ))
    if no_shared_world:
        diagnostics.append(HomDiagnostic(
            "missing-relation-world-support", Severity.WARNING, space_name,
            f"{no_shared_world} relations have no shared possible world after the V-predicate restriction"))

    if not provider_attached:
        diagnostics.append(HomDiagnostic(
            "no-evidence-provider", Severity.WARNING, space_name,
            "no evidence provider supplied; the category has identities only"))
    elif prepared is None or prepared.request is None:
        diagnostics.append(HomDiagnostic(
            "kb-concept-missing", Severity.WARNING, space_name,
            f"knowledge base has no represented properties for {vpredicate.concept_name}"))
    elif not evidence:
        diagnostics.append(HomDiagnostic(
            "no-relation-evidence", Severity.WARNING, space_name,
            "no relation evidence connects two V-predicate properties"))
    status = ExtractionStatus.INCOMPLETE if diagnostics and any(
        item.code in {"no-evidence-provider", "kb-concept-missing", "no-relation-evidence"} for item in diagnostics
    ) else ExtractionStatus.COMPLETE
    request = HomExtractionRequest(
        space_name=space_name, concept_name=vpredicate.concept_name, space_kind=SpaceKind.INPUT,
        perspective=perspective, universe=universe, properties=tuple(objects.values()),
    )
    return HomConstructionInput(request, tuple(evidence), status, _text(diagnostics)), diagnostics


def _assemble_generic(
    *,
    space_name: str,
    concept_name: str,
    perspective: str,
    correspondences: Sequence[PropertyCorrespondence],
    input_a: HomConstructionInput,
    input_b: HomConstructionInput,
    generic_vpredicate: VPredicateSpace | None,
    world_map: WorldClusterMap,
) -> tuple[HomConstructionInput, list[HomDiagnostic]]:
    diagnostics: list[HomDiagnostic] = []
    universe = tuple(sorted({world.label for world in (*input_a.request.universe, *input_b.request.universe)}))
    a_objects = {item.property_name: item for item in input_a.request.properties}
    b_objects = {item.property_name: item for item in input_b.request.properties}
    supplied = {item.name: item for item in generic_vpredicate.properties} if generic_vpredicate else {}
    supports: dict[str, ProductQuantale] = {}
    provenance: dict[str, list[str]] = {}
    for row in correspondences:
        generic = canonical_identifier(row.generic)
        supports.setdefault(generic, ProductQuantale.bottom(universe))
        provenance.setdefault(generic, [])
        a = a_objects.get(canonical_identifier(row.source_a))
        b = b_objects.get(canonical_identifier(row.source_b))
        if generic in supplied:
            item = supplied[generic]
            worlds = world_map.rewrite_worlds(item.worlds, WorldRole.GENERIC)
            supports[generic] = ProductQuantale.from_worlds(worlds, item.degree, universe)
            provenance[generic] = ["generic-vpredicate"]
        elif a is not None and b is not None:
            common = meet(a.support.with_universe(universe), b.support.with_universe(universe))
            supports[generic] = supports[generic].join(common)
            provenance[generic].append(f"generalizer:{row.generic}<-{row.source_a},{row.source_b}")
        else:
            diagnostics.append(HomDiagnostic(
                "generic-source-missing", Severity.WARNING, f"{space_name}:{generic}",
                f"correspondence ({row.generic} {row.source_a} {row.source_b}) names a property absent from an input"))
    objects = tuple(
        PropertyObject(space_name, concept_name, name, perspective, support,
                       tuple(dict.fromkeys(provenance[name])) or ("generalizer",))
        for name, support in supports.items()
    )
    request = HomExtractionRequest(space_name, concept_name, SpaceKind.GENERIC, perspective, universe, objects)
    return HomConstructionInput(request, (), ExtractionStatus.COMPLETE), diagnostics


def _assemble_blend(
    *,
    space_name: str,
    blend: VPredicateSpace,
    perspective: str,
    inputs: Sequence[tuple[str, HomConstructionInput, object]],
    inputs_incomplete: bool,
) -> tuple[HomConstructionInput | None, list[HomDiagnostic]]:
    diagnostics: list[HomDiagnostic] = []
    universe = tuple(sorted({world for item in blend.properties for world in item.worlds}))
    if not blend.properties or not universe:
        diagnostics.append(HomDiagnostic(
            "missing-world-universe", Severity.ERROR, space_name,
            "blend V-predicate has no properties or no possible-world support"))
        return None, diagnostics
    objects = {
        item.name: PropertyObject(
            space_name, blend.concept_name, item.name, perspective,
            ProductQuantale.from_worlds(item.worlds, item.degree, universe),
            (f"colimit-blend:{blend.concept_name}",),
        )
        for item in blend.properties
    }
    evidence: list[RelationshipEvidence] = []
    pushed = collapsed = missing = no_world = 0
    for tag, source_input, name_of in inputs:
        for record in source_input.evidence:
            c_source = name_of(record.source.property_name)
            c_target = name_of(record.target.property_name)
            if c_source not in objects or c_target not in objects:
                missing += 1
                continue
            if c_source == c_target:
                collapsed += 1
                continue
            worlds = objects[c_source].support.logic.value & objects[c_target].support.logic.value
            if not worlds:
                no_world += 1
                continue
            evidence.append(RelationshipEvidence(
                evidence_id=f"{record.evidence_id}@{tag}",
                relation=record.relation,
                source=objects[c_source],
                target=objects[c_target],
                perspective=perspective,
                value=ProductQuantale.from_worlds(worlds, record.value.tv.value, universe),
                provenance=tuple(dict.fromkeys(
                    record.provenance + (f"pushforward:{source_input.request.space_name}->{space_name}",)
                )),
                origin=EvidenceOrigin.GENERATED,
                evaluation_perspective=record.evaluation_perspective,
            ))
            pushed += 1
    if missing:
        diagnostics.append(HomDiagnostic(
            "pushforward-target-missing", Severity.WARNING, space_name,
            f"{missing} input relations map to blend properties absent from the blend V-predicate"))
    if no_world:
        diagnostics.append(HomDiagnostic(
            "missing-relation-world-support", Severity.WARNING, space_name,
            f"{no_world} pushed relations have no shared possible world in the blend"))
    if collapsed:
        diagnostics.append(HomDiagnostic(
            "collapsed-relation", Severity.INFO, space_name,
            f"{collapsed} input relations became identities because both endpoints merged"))
    if not evidence:
        diagnostics.append(HomDiagnostic(
            "no-relation-evidence", Severity.WARNING, space_name,
            "no input relation evidence could be pushed into the blend"))
    elif inputs_incomplete:
        diagnostics.append(HomDiagnostic(
            "derived-from-incomplete-input", Severity.WARNING, space_name,
            "blend relations derive from an input with incomplete evidence"))
    incomplete = any(
        item.code in {"no-relation-evidence", "derived-from-incomplete-input"} for item in diagnostics
    )
    status = ExtractionStatus.INCOMPLETE if incomplete else ExtractionStatus.COMPLETE
    request = HomExtractionRequest(
        space_name, blend.concept_name, SpaceKind.BLEND, perspective, universe, tuple(objects.values())
    )
    return HomConstructionInput(request, tuple(evidence), status, _text(diagnostics) if incomplete else ()), diagnostics


def assemble_spaces(
    *,
    perspective: str,
    source_a: VPredicateSpace,
    source_b: VPredicateSpace,
    blend: VPredicateSpace,
    correspondences: Sequence[PropertyCorrespondence],
    world_clusters: WorldClusterMap | None = None,
    provider: EvidenceProvider | None = None,
    generic_name: str | None = None,
    generic_vpredicate: VPredicateSpace | None = None,
) -> AssembledSpaces:
    """Build the four ``HomConstructionInput`` values; never raises on missing evidence."""
    perspective = canonical_identifier(perspective)
    world_map = world_clusters or WorldClusterMap()
    names = SpaceNames(
        f"input_a_{source_a.concept_name}",
        f"input_b_{source_b.concept_name}",
        f"generic_{canonical_identifier(generic_name or blend.concept_name)}",
        f"blend_{blend.concept_name}",
    )
    naming = colimit_naming(correspondences)
    diagnostics: list[HomDiagnostic] = []

    def blocked(extra: list[HomDiagnostic]) -> AssembledSpaces:
        log_diagnostics("assembly", diagnostics + extra)
        log_stage("assembly", status="blocked", spaces=0)
        return AssembledSpaces(perspective, names, (), tuple(correspondences), naming, tuple(diagnostics + extra))

    if not correspondences:
        return blocked([HomDiagnostic(
            "no-property-correspondences", Severity.ERROR, names.generic,
            "no (Generic A B) rows: the generic space would have no objects")])

    extractor = PerspectiveEvidenceExtractor(provider) if provider is not None else None
    prepared = {}
    for key, space_name, vp in (("a", names.input_a, source_a), ("b", names.input_b, source_b)):
        prepared[key] = (
            extractor.prepare(
                space_name=space_name, concept_name=vp.concept_name,
                space_kind=SpaceKind.INPUT, perspective=perspective,
            ) if extractor is not None else None
        )
    assembled_a, diag_a = _project_input(
        space_name=names.input_a, vpredicate=source_a, perspective=perspective,
        world_map=world_map, prepared=prepared["a"], provider_attached=provider is not None)
    assembled_b, diag_b = _project_input(
        space_name=names.input_b, vpredicate=source_b, perspective=perspective,
        world_map=world_map, prepared=prepared["b"], provider_attached=provider is not None)
    diagnostics += diag_a + diag_b
    if assembled_a is None or assembled_b is None:
        return blocked([])
    shared = {p.property_name for p in assembled_a.request.properties} & {
        p.property_name for p in assembled_b.request.properties}
    for name in sorted(shared - set(naming.a_to_blend) - set(naming.b_to_blend)):
        diagnostics.append(HomDiagnostic(
            "implicit-name-merge", Severity.WARNING, name,
            "both inputs have this property and no (Generic A B) row relates them; "
            "the colimit merges them by name"))

    generic_input, diag_g = _assemble_generic(
        space_name=names.generic, concept_name=canonical_identifier(generic_name or blend.concept_name),
        perspective=perspective, correspondences=correspondences, input_a=assembled_a, input_b=assembled_b,
        generic_vpredicate=generic_vpredicate, world_map=world_map)
    diagnostics += diag_g
    blend_input, diag_c = _assemble_blend(
        space_name=names.blend, blend=blend, perspective=perspective,
        inputs=(("A", assembled_a, naming.blend_name_a), ("B", assembled_b, naming.blend_name_b)),
        inputs_incomplete=ExtractionStatus.INCOMPLETE in (assembled_a.status, assembled_b.status))
    diagnostics += diag_c
    if blend_input is None:
        return blocked([])

    merged = sum(
        world_map.merged_count(item.worlds, WorldRole.SOURCE)
        for vp in (source_a, source_b) for item in vp.properties
    )
    log_diagnostics("assembly", diagnostics)
    log_stage(
        "assembly", status="ready", perspective=perspective,
        properties=f"A:{len(assembled_a.request.properties)}/B:{len(assembled_b.request.properties)}"
                   f"/G:{len(generic_input.request.properties)}/C:{len(blend_input.request.properties)}",
        relations=f"A:{len(assembled_a.evidence)}/B:{len(assembled_b.evidence)}/C:{len(blend_input.evidence)}",
        world_clusters=len(world_map.clusters), merged_worlds=merged,
    )
    return AssembledSpaces(
        perspective, names, (assembled_a, assembled_b, generic_input, blend_input),
        tuple(correspondences), naming, tuple(diagnostics),
    )
