"""ProductQuantale helpers used by the Hom stages.

Category validation keeps the full ``(worlds, degree)`` value.  ``meet`` is ``q-meet``.  ``has_support`` is the
explicit verdict applied where a relation must hold somewhere: composition intersects worlds but multiplies
degrees independently, so a composed Hom-value can have positive degree and no world in which it holds.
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


def has_support(value: ProductQuantale) -> bool:
    """True when the value holds in at least one world with positive degree."""
    return bool(value.logic.value) and value.tv.value > 0.0
