"""#124 gap: correspondence reading and selection, colimit-map authority, world diagnostics."""

from __future__ import annotations

import random

import pytest

from hom_fixtures import BLEND_VP, CAR_VP, BOAT_VP, provider, spaces_inputs
from a_quantale_theoretic_approach.hom_extraction.assembly import (
    PropertyCorrespondence, assemble_spaces, naming_from_colimit_map, parse_property_mappings,
    parse_vpredicate_space, colimit_naming,
)
from a_quantale_theoretic_approach.hom_extraction.builder import PerspectivePolicy
from a_quantale_theoretic_approach.hom_extraction.correspondence import (
    align_correspondences, parse_pair_resolutions, with_name_identities,
)
from a_quantale_theoretic_approach.hom_extraction.world_clusters import WorldClusterMap, WorldRole

RESOLUTIONS = """(PairResolutions
  ((PairResolution (PropertyPairId floats rolls) locomotion (stv 0.9 0.8))
   (PairResolution (PropertyPairId floats has_engine) propulsion (stv 0.4 0.5))
   (PairResolution (PropertyPairId has_hull rolls) locomotion (stv 0.3 0.5))
   (PairResolution (PropertyPairId carries_cargo carries_cargo) hauling (stv 1.0 1.0))))"""


def codes(assembled):
    return {item.code for item in assembled.diagnostics}


# ---- correspondences ------------------------------------------------------

def test_pair_resolutions_are_read_with_strength():
    rows = parse_pair_resolutions(RESOLUTIONS)
    assert [(r.generic, r.source_a, r.source_b) for r in rows][0] == ("locomotion", "floats", "rolls")
    assert rows[0].strength == pytest.approx(0.72)


def test_alignment_is_one_to_one_deterministic_and_reports_dropped_rows():
    rows = parse_pair_resolutions(RESOLUTIONS)
    first = align_correspondences(rows)
    shuffled = list(rows)
    random.Random(3).shuffle(shuffled)
    second = align_correspondences(shuffled)
    assert [(r.generic, r.source_a, r.source_b) for r in first.selected] == [
        (r.generic, r.source_a, r.source_b) for r in second.selected]
    chosen = {(r.source_a, r.source_b) for r in first.selected}
    assert chosen == {("carries_cargo", "carries_cargo"), ("floats", "rolls")}
    reasons = {(row.source_a, row.source_b): why for row, why in first.dropped}
    assert reasons[("floats", "has_engine")] == "a-already-aligned"
    assert reasons[("has_hull", "rolls")] == "b-already-aligned"
    assert {d.code for d in first.diagnostics} == {"correspondence-dropped"}
    assert len(align_correspondences(rows, min_strength=0.9).selected) == 1


def test_selected_alignment_never_trips_the_strict_ambiguity_check():
    naming = colimit_naming(align_correspondences(parse_pair_resolutions(RESOLUTIONS)).selected)
    assert all(len(p) == 1 for p in naming.a_partners.values())
    assert all(len(p) == 1 for p in naming.b_partners.values())


def test_name_identities_are_explicit_rows_for_unaligned_same_names():
    a, b = parse_vpredicate_space(BOAT_VP), parse_vpredicate_space(CAR_VP)
    rows = with_name_identities(parse_property_mappings("((locomotion floats rolls))"), a, b)
    assert [(r.generic, r.source_a, r.source_b) for r in rows][-1] == ("carries_cargo", "carries_cargo", "carries_cargo")
    assert with_name_identities(rows, a, b) == rows       # already aligned: unchanged


# ---- single naming authority ----------------------------------------------

PETTA_MAP = """((A ((has_hull (WorldSpecSet (blended)) 0.9) (floats_rolls (WorldSpecSet (blended)) 0.8)
                    (carries_cargo (WorldSpecSet (blended)) 0.7)))
               (B ((has_engine (WorldSpecSet (blended)) 0.9) ((Unified floats rolls) (WorldSpecSet (blended)) 0.85)
                   (carries_cargo (WorldSpecSet (blended)) 0.6))))"""


def test_colimit_contribution_map_is_read_in_source_order():
    kw = spaces_inputs()
    naming = naming_from_colimit_map(kw["source_a"], kw["source_b"], PETTA_MAP, colimit_naming(kw["correspondences"]))
    assert naming.a_to_blend == {"has_hull": "has_hull", "floats": "floats_rolls", "carries_cargo": "carries_cargo"}
    assert naming.b_to_blend["rolls"] == "floats_rolls"


def test_python_colimit_map_form_is_accepted_and_drift_is_reported():
    kw = spaces_inputs()
    agree = assemble_spaces(**kw, provider=provider(),
                            colimit_property_map={"A": {"floats": "floats_rolls"}, "B": {"rolls": "floats_rolls"}})
    assert "naming-drift" not in codes(agree)
    drift = assemble_spaces(**kw, provider=provider(),
                            colimit_property_map={"A": {"floats": "floats_other"}, "B": {"rolls": "floats_rolls"}})
    finding = next(d for d in drift.diagnostics if d.code == "naming-drift")
    assert finding.subject == "A:floats" and not drift.blocked
    assert drift.naming.blend_name_a("floats") == "floats_other"      # the colimit's map wins


def test_malformed_colimit_map_blocks_instead_of_guessing():
    assembled = assemble_spaces(**spaces_inputs(), provider=provider(), colimit_property_map="((A (x)) (B (y)))")
    assert assembled.blocked and "colimit-map-mismatch" in codes(assembled)


# ---- world clusters and concept-named worlds -------------------------------

def test_overlapping_clusters_are_reported_and_normalized_independent_of_order():
    forward = WorldClusterMap.from_metta("((g1 b1 (w1 w2)) (g2 b2 (w2 w3)))")
    backward = WorldClusterMap.from_metta("((g2 b2 (w2 w3)) (g1 b1 (w1 w2)))")
    assert forward.rewrite("w2", WorldRole.SOURCE) != backward.rewrite("w2", WorldRole.SOURCE)   # first-match
    assert forward.overlaps() == (("w2", ("b1", "b2")),)
    assert forward.normalized().clusters == backward.normalized().clusters
    merged = forward.normalized().clusters
    assert len(merged) == 1 and merged[0].blend_world == "b1" and merged[0].source_worlds == ("w1", "w2", "w3")
    assert WorldClusterMap.from_metta("((g b (w)))").overlaps() == ()


def test_assembly_warns_about_overlaps_and_reports_concept_named_worlds():
    kw = spaces_inputs()
    kw["world_clusters"] = WorldClusterMap.from_metta("((vehicle blended (boat car)) (other blended2 (car)))")
    found = assemble_spaces(**kw, provider=provider())
    assert {"world-cluster-overlap", "self-world-support", "self-worlds-merged"} <= codes(found)


def test_inputs_with_no_shared_world_are_reported():
    kw = spaces_inputs()
    kw["world_clusters"] = WorldClusterMap()
    kw["blend"] = parse_vpredicate_space(BLEND_VP.replace("blended", "boat"))
    found = assemble_spaces(**kw, provider=provider())
    assert "inputs-share-no-world" in codes(found)
    assert "inputs-share-no-world" not in codes(assemble_spaces(**spaces_inputs(), provider=provider()))


def test_blend_world_outside_inputs_and_clusters_is_reported():
    kw = spaces_inputs()
    kw["blend"] = parse_vpredicate_space(BLEND_VP.replace("blended", "elsewhere"))
    assert "blend-world-unexplained" in codes(assemble_spaces(**kw, provider=provider()))


# ---- perspective policy -----------------------------------------------------

def test_perspective_without_a_policy_is_reported_and_an_explicit_policy_silences_it():
    kw = spaces_inputs()
    kw["perspective"] = "behavioral_process"
    open_policy = assemble_spaces(**kw, provider=provider())
    assert "unfiltered-perspective-policy" in codes(open_policy)
    explicit = assemble_spaces(**kw, provider=provider(),
                               policy=PerspectivePolicy("behavioral_process", frozenset({"capableof"})))
    assert "unfiltered-perspective-policy" not in codes(explicit)
    assert "unfiltered-perspective-policy" not in codes(assemble_spaces(**spaces_inputs(), provider=provider()))
