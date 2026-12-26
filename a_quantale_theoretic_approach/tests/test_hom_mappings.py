from a_quantale_theoretic_approach.core_representation.product_quantale import ProductQuantale
from a_quantale_theoretic_approach.core_representation.v_enriched import VCategory
from a_quantale_theoretic_approach.hom_extraction import (
    Correspondence,
    MappingStatus,
    align_rows,
    assemble_spaces,
    build_cocone,
    build_mapping,
    build_mappings,
    inverse_on_image,
    parse_clusters,
    parse_rows,
    parse_vpredicate,
)
from a_quantale_theoretic_approach.tests.test_hom_spaces import BLEND, CLUSTERS, ROWS, SRC_A, SRC_B, _provider


def test_build_mappings_six_directions_and_partial_inverse():
    assembled = assemble_spaces(
        perspective="functional_use",
        source_a=parse_vpredicate(SRC_A),
        source_b=parse_vpredicate(SRC_B),
        blend=parse_vpredicate(BLEND),
        rows=parse_rows(ROWS),
        clusters=parse_clusters(CLUSTERS),
        provider=_provider(),
    )
    family = assembled.build_family()
    maps = build_mappings(assembled, family)
    assert all(maps[k].is_valid for k in ("generic_to_a", "generic_to_b", "a_to_blend", "b_to_blend"))
    assert maps["blend_to_a"].exact_inverse is True
    assert maps["blend_to_a"].provenance.startswith("derived:")
    assert maps["generic_to_a"].provenance.startswith("generalizer:")
    assert maps["a_to_blend"].provenance.startswith("colimit:")
    assert build_cocone(maps) is not None


def _cat(name, objs, extra=(), universe=("w",)):
    unit = ProductQuantale.unit(universe)
    homs = {(o, o): unit for o in objs}
    for s, t, d in extra:
        homs[(s, t)] = ProductQuantale.from_worlds(universe, d, universe)
    return VCategory(name, objs, homs, universe=universe)


def test_align_rows_is_explicit_and_ambiguous_stays_ambiguous():
    rows = (
        Correspondence("g", "a1", "b1", 0.9),
        Correspondence("g", "a1", "b2", 0.3),
        Correspondence("h", "a2", "b1", 0.5),
    )
    selected, diags = align_rows(rows)
    assert [(r.generic, r.source_a, r.source_b) for r in selected] == [("g", "a1", "b1")]
    assert len(diags) == 2

    src = _cat("G", ("g",))
    tgt = _cat("A", ("a1", "a2"))
    m = build_mapping("generic_to_a", src, tgt, {"g": ["a1", "a2"]}, "generalizer:test")
    assert m.status is MappingStatus.AMBIGUOUS and m.morphism is None


def test_non_injective_forward_does_not_guess_inverse():
    src = _cat("A", ("x", "y"))
    tgt = _cat("C", ("xy", "z"))
    fwd = build_mapping("a_to_blend", src, tgt, {"x": ["xy"], "y": ["xy"]}, "colimit:test")
    assert fwd.is_valid
    rev = inverse_on_image(fwd, "blend_to_a", "a")
    assert rev.status is MappingStatus.AMBIGUOUS
    assert rev.morphism is None
    assert rev.exact_inverse is False


def test_hom_violation_returns_invalid_without_morphism():
    src = _cat("S", ("a", "b"), (("a", "b", 0.9),))
    tgt = _cat("T", ("a", "b"), (("a", "b", 0.2),))
    m = build_mapping("s_to_t", src, tgt, {"a": ["a"], "b": ["b"]}, "external:test")
    assert m.status is MappingStatus.INVALID and m.morphism is None
    assert any(d.code == "hom-violation" for d in m.diagnostics)


def test_mapping_between_plain_string_categories_serialises():
    universe = ("w",)
    category = VCategory("S", ("a",), {("a", "a"): ProductQuantale.unit(universe)}, universe=universe)
    assert build_mapping("m", category, category, {"a": ["a"]}, "test").to_dict()["object_map"] == {"a": "a"}
