"""ProductQuantale helpers used by the Hom stages.

``meet`` is the product-quantale meet (``q-meet``): the worlds common to both operands and the smaller degree.
"""

from __future__ import annotations

from a_quantale_theoretic_approach.core_representation.product_quantale import ProductQuantale


def meet(left: ProductQuantale, right: ProductQuantale) -> ProductQuantale:
    """Greatest lower bound: intersect worlds, take the smaller degree (``q-meet``)."""
    if right.universal_set != left.universal_set:
        raise ValueError("meet requires values over one universe.")
    return ProductQuantale.from_worlds(
        left.logic.value & right.logic.value,
        min(left.tv.value, right.tv.value),
        left.universal_set,
    )
