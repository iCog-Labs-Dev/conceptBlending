"""Compatibility exports for the canonical Hom-extraction contracts.

The original prototype defined a second Q-value and category model here. Those
duplicates were removed; callers should use ``ProductQuantale`` and ``VCategory``.
"""

from a_quantale_theoretic_approach.core_representation.product_quantale import (
    ProductQuantale,
)
from a_quantale_theoretic_approach.core_representation.v_enriched import VCategory

from .contracts import HomExtractionResult, HomTrace, PropertyObject

__all__ = [
    "HomExtractionResult",
    "HomTrace",
    "ProductQuantale",
    "PropertyObject",
    "VCategory",
]
