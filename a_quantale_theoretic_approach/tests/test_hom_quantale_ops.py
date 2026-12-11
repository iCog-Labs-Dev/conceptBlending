"""Quantale helpers used by the Hom stages."""
from __future__ import annotations

from a_quantale_theoretic_approach.core_representation.product_quantale import ProductQuantale
from a_quantale_theoretic_approach.hom_extraction.quantale_ops import meet

U = ("w1", "w2")


def q(worlds, degree):
    return ProductQuantale.from_worlds(worlds, degree, U)


def test_meet_intersects_worlds_and_takes_the_smaller_degree():
    assert meet(q(("w1", "w2"), 0.7), q(("w2",), 0.9)) == q(("w2",), 0.7)
