"""Shared boat/car fixture for the Hom stage tests.

Two inputs, one unified property, one name-collision property, one cluster:

* boat:  has_hull -> floats -> carries_cargo      (worlds: boat)
* car:   has_engine -> rolls -> carries_cargo     (worlds: car)
* correspondences: (locomotion floats rolls), (hauling carries_cargo carries_cargo)
* cluster: (vehicle blended (boat car))
* blend:  has_hull, has_engine, floats_rolls, carries_cargo  (world: blended)
"""

from __future__ import annotations

from a_quantale_theoretic_approach.hom_extraction import (
    EvidenceOrigin,
    EvidenceTruth,
    InMemoryEvidenceProvider,
    PropertyEvidence,
    ProviderRelationEvidence,
    WorldSupportEvidence,
)
from a_quantale_theoretic_approach.hom_extraction.assembly import (
    parse_property_mappings,
    parse_vpredicate_space,
)
from a_quantale_theoretic_approach.hom_extraction.world_clusters import WorldClusterMap

PERSPECTIVE = "functional_use"
TRUTH = EvidenceTruth(0.9, 0.8)   # degree 0.72

BOAT_VP = """(Concept boat functional_use (V-predicate (Property (
  (has_hull (WorldSpecSet (boat)) 0.9)
  (floats (WorldSpecSet (boat)) 0.8)
  (carries_cargo (WorldSpecSet (boat)) 0.7)))))"""
CAR_VP = """(Concept car functional_use (V-predicate (Property (
  (has_engine (WorldSpecSet (car)) 0.9)
  (rolls (WorldSpecSet (car)) 0.85)
  (carries_cargo (WorldSpecSet (car)) 0.6)))))"""
BLEND_VP = """(Concept vehicle functional_use (V-predicate (Property (
  (has_hull (WorldSpecSet (blended)) 0.9)
  (has_engine (WorldSpecSet (blended)) 0.9)
  ((Unified floats rolls) (WorldSpecSet (blended)) 0.85)
  (carries_cargo (WorldSpecSet (blended)) 0.7)))))"""
MAPPINGS = "((locomotion floats rolls) (hauling carries_cargo carries_cargo))"
CLUSTERS = "((vehicle blended (boat car)))"


def spaces_inputs():
    return dict(
        perspective=PERSPECTIVE,
        source_a=parse_vpredicate_space(BOAT_VP),
        source_b=parse_vpredicate_space(CAR_VP),
        blend=parse_vpredicate_space(BLEND_VP),
        correspondences=parse_property_mappings(MAPPINGS),
        world_clusters=WorldClusterMap.from_metta(CLUSTERS),
        generic_name="vehicle",
    )


def provider(drop_relations: tuple[str, ...] = ()) -> InMemoryEvidenceProvider:
    props, worlds = [], []
    for concept, names in (("boat", ("has_hull", "floats", "carries_cargo")),
                           ("car", ("has_engine", "rolls", "carries_cargo"))):
        for name in names:
            pid = f"{concept}_{name}"
            props.append(PropertyEvidence(f"p_{pid}", pid, concept, name, PERSPECTIVE, TRUTH,
                                          (f"fixture:{concept}",), EvidenceOrigin.ASSERTED))
            worlds.append(WorldSupportEvidence(f"w_{pid}", pid, "kbworld", PERSPECTIVE, TRUTH,
                                               (f"fixture:{concept}",), EvidenceOrigin.ASSERTED))
    def rel(eid, source, target, relation="capableOf"):
        return ProviderRelationEvidence(eid, relation, source, target, PERSPECTIVE, TRUTH,
                                        (f"fixture:{eid}",), EvidenceOrigin.ASSERTED)
    relations = [
        rel("r_boat_1", "has_hull", "floats"),
        rel("r_boat_2", "floats", "carries_cargo"),
        rel("r_car_1", "has_engine", "rolls"),
        rel("r_car_2", "rolls", "carries_cargo"),
    ]
    relations = [r for r in relations if r.evidence_id not in drop_relations]
    return InMemoryEvidenceProvider(tuple(props), tuple(worlds), tuple(relations))
