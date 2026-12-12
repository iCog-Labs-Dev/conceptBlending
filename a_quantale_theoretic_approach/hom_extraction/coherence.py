"""Weakness and coherence of a blend category (paper Definitions 3.2 and 3.7).

``weakness`` is ``w(C)``, the join of the property supports under a uniform valuation.
``internal_weakness`` is ``w_int(C)``, the join of ``m(p) (x) m(q)`` over the pairs that
should cohere.  ``coherence`` is ``(w (x) w) => w_int``: the division of the definition
read as residuation.  The pair set is derived from the blend category in one of two ways:

* ``HOM_VALUE`` (default): pairs with a supported Hom-value, composed paths included;
  each contributes ``m(p) (x) Hom(p, q) (x) m(q)``.
* ``INDIVIDUAL_MORPHISM``: pairs joined by a direct evidence arrow, taken from the
  bounded provenance traces of ``HomBuilder``; each contributes ``m(p) (x) m(q)``.
"""

from __future__ import annotations

from enum import Enum

from a_quantale_theoretic_approach.core_representation.product_quantale import ProductQuantale
from a_quantale_theoretic_approach.core_representation.v_enriched import VCategory
from a_quantale_theoretic_approach.core_representation.world_atom import metta_atom

from .contracts import HomExtractionResult
from .quantale_ops import has_support, support_degree


class CoherenceFormulation(str, Enum):
    HOM_VALUE = "hom_value"
    INDIVIDUAL_MORPHISM = "individual_morphism"


def _category(result: HomExtractionResult) -> VCategory:
    if result.category is None:
        raise ValueError("A blocked extraction result has no category to evaluate.")
    return result.category


def weakness(result: HomExtractionResult) -> ProductQuantale:
    category = _category(result)
    value = ProductQuantale.bottom(category.universe)
    for obj in category.objects:
        value = value.join(obj.support)
    return value


def _has_direct_arrow(result: HomExtractionResult, p, q) -> bool:
    return any(
        trace.relations != ("identity",) and len(trace.relations) == 1
        for trace in result.traces.get((p, q), ())
    )


def internal_weakness(
    result: HomExtractionResult, formulation: CoherenceFormulation = CoherenceFormulation.HOM_VALUE
) -> ProductQuantale:
    category = _category(result)
    unit = ProductQuantale.unit(category.universe)
    value = ProductQuantale.bottom(category.universe)
    for p in category.objects:
        for q in category.objects:
            if p == q:
                continue
            hom = category.hom(p, q)
            if not has_support(hom):
                continue
            if formulation is CoherenceFormulation.HOM_VALUE:
                weight = hom
            elif _has_direct_arrow(result, p, q):
                weight = unit
            else:
                continue
            value = value.join(p.support.tensor(weight).tensor(q.support))
    return value


def coherence(
    result: HomExtractionResult, formulation: CoherenceFormulation = CoherenceFormulation.HOM_VALUE
) -> ProductQuantale:
    w = weakness(result)
    return w.tensor(w).residuation(internal_weakness(result, formulation))


def semantic_pairs(result: HomExtractionResult) -> tuple[tuple[str, str, float], ...]:
    """Each unordered property pair with ``max(Hom(p,q), Hom(q,p))`` reduced to a degree.

    The reduction is ``support_degree``: a Hom-value that holds in no world scores ``0.0``.
    """
    category = _category(result)
    objects = tuple(category.objects)
    return tuple(
        (
            p.property_name,
            q.property_name,
            max(support_degree(category.hom(p, q)), support_degree(category.hom(q, p))),
        )
        for index, p in enumerate(objects)
        for q in objects[index + 1:]
    )


def semantic_pairs_metta(result: HomExtractionResult) -> str:
    """``(SemanticCoherenceEvidence ((SemanticPair p q s) ...))`` as read by ``hs-evaluate-coherence``."""
    body = " ".join(
        f"(SemanticPair {metta_atom(p)} {metta_atom(q)} {score:.12g})"
        for p, q, score in semantic_pairs(result)
    )
    return f"(SemanticCoherenceEvidence ({body}))"
