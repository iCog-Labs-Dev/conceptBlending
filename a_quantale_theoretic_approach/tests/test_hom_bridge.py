"""The staged text boundary: text in, one MeTTa expression out, never an uncaught exception."""

from __future__ import annotations

import importlib.util
from pathlib import Path

from hom_fixtures import BLEND_VP, BOAT_VP, CAR_VP, CLUSTERS, MAPPINGS, PERSPECTIVE
from a_quantale_theoretic_approach.core_representation.sexpr import parse_s_expr
from a_quantale_theoretic_approach.hom_extraction.enrichment import build_hom_enrichment

BRIDGE = Path(__file__).resolve().parents[1] / "integration" / "python" / "hom_enrichment_support.py"


def load_bridge():
    spec = importlib.util.spec_from_file_location("hom_enrichment_support", BRIDGE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_bridge_returns_a_parseable_result_for_frozen_text():
    bridge = load_bridge()
    text = bridge.build_hom_enrichment_text(
        PERSPECTIVE, BOAT_VP, CAR_VP, BLEND_VP, MAPPINGS, CLUSTERS, "(EvidenceSource none)", "()", "vehicle")
    tree = parse_s_expr(text)[0]
    assert tree[0] == "HomEnrichmentResult" and tree[1] == "Incomplete"
    assert [part[0] for part in tree[2:]] == [
        "Categories", "Artifacts", "SemanticCoherence", "Recoverability", "Verification", "Diagnostics"]
    assert tree[3][1][0] == "HomEnrichmentArtifacts"


def test_bridge_turns_unexpected_failures_into_a_blocked_result():
    bridge = load_bridge()
    text = bridge.build_hom_enrichment_text(PERSPECTIVE, "not a concept", BOAT_VP, BLEND_VP, MAPPINGS, "", "()", "()")
    tree = parse_s_expr(text)[0]
    assert tree[:2] == ["HomEnrichmentResult", "Blocked"]
    assert "bridge-exception" in text


def test_bridge_logging_configuration_is_idempotent():
    bridge = load_bridge()
    assert bridge.configure_logging() and bridge.configure_logging()
    from a_quantale_theoretic_approach.hom_extraction.diagnostics import LOGGER
    assert len(LOGGER.handlers) == 1
    LOGGER.handlers.clear()
    LOGGER.propagate = True


def external_text():
    terms = build_hom_enrichment(
        perspective=PERSPECTIVE, source_a=BOAT_VP, source_b=CAR_VP, blend=BLEND_VP, property_mappings=MAPPINGS,
        world_clusters=CLUSTERS, provider=None, generic_name="vehicle").category_terms()
    families = " ".join(f"(VitalRelationFamily {PERSPECTIVE} {terms[role]} ())" for role in ("InputA", "InputB", "Blend"))
    return f"(ExternalOptimalityEvidence {families} () () ())"


def test_bridge_emits_the_complete_artifacts_atom_for_the_pipeline_argument():
    bridge = load_bridge()
    text = bridge.build_optimality_artifacts_text(
        PERSPECTIVE, BOAT_VP, CAR_VP, BLEND_VP, MAPPINGS, CLUSTERS, "(EvidenceSource none)", "()", "vehicle", external_text())
    tree = parse_s_expr(text)[0]
    assert tree[0] == "OptimalityEnrichmentArtifacts" and len(tree) == 14


def test_bridge_artifacts_are_empty_without_valid_input_and_never_raise():
    bridge = load_bridge()
    args = (PERSPECTIVE, BOAT_VP, CAR_VP, BLEND_VP, MAPPINGS, CLUSTERS, "(EvidenceSource none)", "()", "vehicle")
    assert bridge.build_optimality_artifacts_text(*args, "()") == "()"
    assert bridge.build_optimality_artifacts_text(*args, "(ExternalOptimalityEvidence (x))") == "()"
    assert bridge.build_optimality_artifacts_text(PERSPECTIVE, "not a concept", *args[2:], external_text()) == "()"
