"""Quantale helpers used by the Hom stages."""
from __future__ import annotations

from a_quantale_theoretic_approach.core_representation.product_quantale import ProductQuantale
from a_quantale_theoretic_approach.hom_extraction.quantale_ops import has_support, meet, support_degree

U = ("w1", "w2")


def q(worlds, degree):
    return ProductQuantale.from_worlds(worlds, degree, U)


def test_support_requires_a_world_and_a_positive_degree():
    assert has_support(q(("w1",), 0.5))
    assert not has_support(q((), 0.5))
    assert not has_support(q(("w1",), 0.0))
    assert not has_support(ProductQuantale.bottom(U))


def test_support_degree_is_zero_without_worlds():
    assert support_degree(q(("w1",), 0.5)) == 0.5
    assert support_degree(q((), 0.5)) == 0.0


def test_meet_intersects_worlds_and_takes_the_smaller_degree():
    assert meet(q(("w1", "w2"), 0.7), q(("w2",), 0.9)) == q(("w2",), 0.7)
