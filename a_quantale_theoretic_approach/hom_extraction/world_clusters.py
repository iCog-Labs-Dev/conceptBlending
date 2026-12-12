"""Rewrite input, generic and blend worlds into the blend's world names.

The quantale colimit (``q-vpredicate-integrated-colimit``) rewrites both inputs
through ``$world-clusters`` before building the blend, so the blend lives over the
clusters' ``BlendedWorld`` names while the inputs' knowledge-base worlds do not.
``VMorphism`` requires one shared universe and compares Hom-values literally, so
every space must be expressed over the same world names *before* its category is
built.  This module is that single rewrite, applied once at space assembly.

Cluster format (identical to the PeTTa colimit input):

    ((GenericWorld BlendedWorld (SourceWorldA SourceWorldB ...)) ...)

A world that appears in no cluster keeps its own name; this is the existing
behaviour of ``ws-rewrite-world``, not a compatibility fallback.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum

from a_quantale_theoretic_approach.core_representation.sexpr import atom_name, parse_s_expr


class WorldRole(str, Enum):
    """Which space a world name comes from; it decides which cluster field matches."""

    SOURCE = "source"      # input A or input B: matched against a cluster's source worlds
    GENERIC = "generic"    # generic space: matched against a cluster's generic world first
    BLEND = "blend"        # already in blend worlds: never rewritten


@dataclass(frozen=True)
class WorldCluster:
    generic_world: str
    blend_world: str
    source_worlds: tuple[str, ...]

    def __post_init__(self) -> None:
        if not self.generic_world.strip() or not self.blend_world.strip():
            raise ValueError("WorldCluster generic and blend world names must be non-empty.")


class WorldClusterMap:
    """First-match rewrite of world names, mirroring ``ws-cluster-for-source-world``."""

    def __init__(self, clusters: Iterable[WorldCluster] = ()) -> None:
        self.clusters = tuple(clusters)

    @classmethod
    def from_metta(cls, text: str) -> "WorldClusterMap":
        expressions = parse_s_expr(text) if text.strip() else []
        if not expressions or expressions[0] == []:
            return cls(())
        clusters = []
        for node in expressions[0]:
            if not isinstance(node, list) or len(node) != 3 or not isinstance(node[2], list):
                raise ValueError(f"World cluster must be (Generic Blend (Sources...)); got {node!r}.")
            clusters.append(
                WorldCluster(
                    atom_name(node[0]),
                    atom_name(node[1]),
                    tuple(atom_name(world) for world in node[2]),
                )
            )
        return cls(clusters)

    def rewrite(self, world: str, role: WorldRole) -> str:
        """Return the blend-world name for ``world`` as seen from ``role``."""
        world = world.strip()
        if role is WorldRole.BLEND:
            return world
        if role is WorldRole.GENERIC:
            for cluster in self.clusters:
                if cluster.generic_world == world:
                    return cluster.blend_world
        for cluster in self.clusters:
            if world in cluster.source_worlds:
                return cluster.blend_world
        return world

    def rewrite_worlds(self, worlds: Iterable[str], role: WorldRole) -> tuple[str, ...]:
        """Image of a world set; many-to-one clusters collapse, order is first-seen."""
        return tuple(dict.fromkeys(self.rewrite(world, role) for world in worlds))

    def merged_count(self, worlds: Iterable[str], role: WorldRole) -> int:
        """How many distinct input worlds were merged into another name (for logging)."""
        originals = tuple(dict.fromkeys(world.strip() for world in worlds))
        return len(originals) - len(self.rewrite_worlds(originals, role))
