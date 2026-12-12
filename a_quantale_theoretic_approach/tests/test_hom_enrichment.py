"""Enrichment orchestration: MeTTa artifact shapes, coherence evidence, logging and blocked paths."""

from __future__ import annotations

import json
import logging

import pytest

from hom_fixtures import TRUTH, provider, spaces_inputs
from a_quantale_theoretic_approach.core_representation.sexpr import parse_s_expr
from a_quantale_theoretic_approach.hom_extraction.assembly import parse_property_mappings
from a_quantale_theoretic_approach.hom_extraction.coherence import (
    CoherenceFormulation, coherence, internal_weakness, semantic_pairs, weakness,
)
from a_quantale_theoretic_approach.hom_extraction.comparison import ComparisonScope
from a_quantale_theoretic_approach.hom_extraction.contracts import ExtractionStatus
from a_quantale_theoretic_approach.hom_extraction.enrichment import (
    ExternalOptimalityEvidence, build_hom_enrichment, parse_comparisons, parse_evidence_source,
    parse_external_evidence,
)
from a_quantale_theoretic_approach.hom_extraction.mapping_serialization import (
    category_from_metta, write_json,
)
from a_quantale_theoretic_approach.hom_extraction.serialization import category_to_metta


def run(provider_=..., **overrides):
    args = spaces_inputs()
    args.update(overrides)
    args["property_mappings"] = args.pop("correspondences")
    args["source_a"], args["source_b"], args["blend"] = args.pop("source_a"), args.pop("source_b"), args.pop("blend")
    return build_hom_enrichment(provider=provider() if provider_ is ... else provider_, **args)


def term(text):
    return parse_s_expr(text)[0]


# ---- test-only structural reading of the VColimit rules in v_enriched.metta ----

def objects_of(category):            # (VCategory Name (Worlds) (Objects) (Homs))
    return list(category[3])


def map_of(morphism):                # (VMorphism Name Source Target ((s t) ...))
    return {s: t for s, t in morphism[4]}


def structurally_valid_morphism(morphism):
    mapping = map_of(morphism)
    return set(mapping) == set(objects_of(morphism[2])) and set(mapping.values()) <= set(objects_of(morphism[3]))


def structurally_valid_cocone(cocone):  # (VCocone Name GL GR LA RA)
    _, _, gl, gr, la, ra = cocone
    chain = (gl[2] == gr[2], gl[3] == la[2], gr[3] == ra[2], la[3] == ra[3],
             all(structurally_valid_morphism(m) for m in (gl, gr, la, ra)))
    commutes = all(map_of(la)[map_of(gl)[g]] == map_of(ra)[map_of(gr)[g]] for g in objects_of(gl[2]))
    return all(chain) and commutes


def test_complete_run_emits_artifacts_that_satisfy_the_certificate_structure():
    result = run()
    assert result.status is ExtractionStatus.COMPLETE and result.verification_status == "compatible_cocone"
    atom = term(result.artifacts_metta())
    assert atom[0] == "HomEnrichmentArtifacts" and len(atom) == 8
    assert atom[1] == []                                    # no certificate without comparison cocones
    for morphism in atom[2:6]:
        assert morphism[0] == "VMorphism" and structurally_valid_morphism(morphism)
    assert atom[6] == [] and atom[7] == []                  # reconstruction partial on both sides


def test_certificate_is_emitted_only_for_a_scoped_verified_colimit_and_is_structurally_valid():
    first = run()
    # The supplied comparison cocone is the blend category itself, written as text like an external producer would.
    blend_term = first.category_terms()["Blend"]
    legs_a = {o.property_name: t.property_name for o, t in first.mappings.a_to_blend.object_map.items()}
    legs_b = {o.property_name: t.property_name for o, t in first.mappings.b_to_blend.object_map.items()}
    pairs = lambda m: " ".join(f"({k} {v})" for k, v in m.items())
    text = (f'(Comparisons (Scope Exhaustive "blend itself") (ComparisonCocone blend_copy {blend_term} '
            f'({pairs(legs_a)}) ({pairs(legs_b)})))')
    cocones, scope = parse_comparisons(text)
    args = spaces_inputs()
    args["property_mappings"] = args.pop("correspondences")
    verified = build_hom_enrichment(provider=provider(), comparisons=cocones, scope=scope, **args)
    assert verified.verification_status == "scoped_colimit_verified"
    atom = term(verified.artifacts_metta())
    colimit = atom[1]
    assert colimit[0] == "VColimit"
    _, _, candidate, witnesses, scope_term = colimit
    assert structurally_valid_cocone(candidate)
    comparisons = scope_term[1]
    assert scope_term[2] == "Exhaustive" and len(comparisons) == 1 == len(witnesses[1])
    comparison_cocone = comparisons[0]
    assert structurally_valid_cocone(comparison_cocone)
    assert comparison_cocone[2] == candidate[2] and comparison_cocone[3] == candidate[3]    # shared diagram
    _, witnessed, mediator = witnesses[1][0]
    assert witnessed == comparison_cocone
    assert mediator[2] == candidate[4][3] and mediator[3] == comparison_cocone[4][3]       # apex -> comparison apex
    med = map_of(mediator)
    for leg, cmp_leg in ((candidate[4], comparison_cocone[4]), (candidate[5], comparison_cocone[5])):
        assert all(med[map_of(leg)[o]] == map_of(cmp_leg)[o] for o in objects_of(leg[2]))


def test_emitted_category_term_round_trips_through_the_python_parser():
    result = run()
    for role, text in result.category_terms().items():
        parsed = category_from_metta(text)
        original = result.family.categories[{"InputA": result.assembled.names.input_a,
                                             "InputB": result.assembled.names.input_b,
                                             "Generic": result.assembled.names.generic,
                                             "Blend": result.assembled.names.blend}[role]]
        assert [str(o) for o in parsed.objects] == [o.property_name for o in original.objects]
        assert {(str(a), str(b)): v.tv.value for (a, b), v in parsed.homs.items()} == pytest.approx(
            {(a.property_name, b.property_name): v.tv.value for (a, b), v in original.homs.items()})
        assert category_to_metta(parsed) == text


def test_missing_provider_is_incomplete_and_still_emits_valid_forward_artifacts():
    result = run(provider_=None)
    assert result.status is ExtractionStatus.INCOMPLETE
    atom = term(result.artifacts_metta())
    assert atom[0] == "HomEnrichmentArtifacts" and all(structurally_valid_morphism(m) for m in atom[2:6])
    assert result.to_metta().startswith("(HomEnrichmentResult Incomplete ")
    assert {d.code for d in result.diagnostics} >= {"no-evidence-provider", "no-relation-evidence"}


def test_ambiguous_correspondences_block_without_artifacts():
    result = run(correspondences=parse_property_mappings(
        "((locomotion floats rolls) (locomotion has_hull has_engine))"))
    assert result.status is ExtractionStatus.BLOCKED
    assert result.artifacts_metta() == "()" and result.category_terms() == {}
    assert result.to_metta().startswith("(HomEnrichmentResult Blocked (Categories ()) (Artifacts ())")
    assert "ambiguous-target" in {d.code for d in result.diagnostics}


def test_coherence_uses_hom_derived_pairs_and_both_formulations():
    result = run()
    blend = result.family.results[result.assembled.names.blend]
    pairs = {(a, b): s for a, b, s in semantic_pairs(blend)}
    assert len(pairs) == 6
    assert pairs[("has_hull", "floats_rolls")] == pytest.approx(TRUTH.degree)
    assert pairs[("has_hull", "carries_cargo")] == pytest.approx(TRUTH.degree ** 2)
    assert pairs[("has_hull", "has_engine")] == 0.0
    assert weakness(blend).tv.value == pytest.approx(0.9)
    individual = internal_weakness(blend, CoherenceFormulation.INDIVIDUAL_MORPHISM).tv.value
    hom_value = internal_weakness(blend, CoherenceFormulation.HOM_VALUE).tv.value
    assert individual == pytest.approx(0.9 * 0.85) and hom_value == pytest.approx(0.9 * TRUTH.degree * 0.85)
    assert coherence(blend, CoherenceFormulation.INDIVIDUAL_MORPHISM).tv.value == pytest.approx(0.9 * 0.85 / 0.81)
    assert result.semantic_coherence_metta().startswith("(SemanticCoherenceEvidence ((SemanticPair has_hull has_engine 0)")


def test_default_coherence_formulation_is_hom_value():
    blend = run().family.results[run().assembled.names.blend]
    assert coherence(blend) == coherence(blend, CoherenceFormulation.HOM_VALUE)


def test_recoverability_reports_strict_and_graded_values_per_side():
    atom = term(run().recoverability_metta())
    assert atom[0] == "Recoverability"
    sides = {side[1]: side for side in atom[1]}
    assert set(sides) == {"a", "b"}
    assert all(side[2] == "False" and side[3][0] == "Q" for side in sides.values())   # strict fails, graded exists
    assert atom[2][0] == "Q"                                                           # joined unpacking degree


def test_blocked_result_has_empty_recoverability():
    result = run(correspondences=parse_property_mappings(
        "((locomotion floats rolls) (locomotion has_hull has_engine))"))
    assert result.recoverability_metta() == "(Recoverability () ())"
    assert "(Recoverability () ())" in result.to_metta()


def test_parsers_for_text_inputs(tmp_path):
    assert parse_evidence_source("") is None and parse_evidence_source("(EvidenceSource none)") is None
    with pytest.raises(ValueError):
        parse_evidence_source("(EvidenceSource canonical-jsonl)")
    assert parse_comparisons("()") == ((), ComparisonScope())


def test_logging_is_one_line_per_stage_and_json_artifact_is_serializable(caplog, tmp_path):
    with caplog.at_level(logging.INFO, logger="a_quantale_theoretic_approach.hom_extraction"):
        result = run()
    stages = [r.getMessage().split()[1:2] for r in caplog.records if "[HOM][STAGE]" in r.getMessage()]
    assert [s[0] for s in stages] == ["assembly", "construction", "mappings", "preservation",
                                      "reconstruction", "comparison", "enrichment"]
    assert len(caplog.records) <= 12                      # warnings are summarized per code, not per item
    write_json(result.to_dict(), tmp_path / "enrichment.json")
    payload = json.loads((tmp_path / "enrichment.json").read_text())
    assert payload["schema"] == "hom-enrichment-result/v1" and payload["status"] == "complete"


def family_text(result, role):
    return f"(VitalRelationFamily functional_use {result.category_terms()[role]} ())"


def external_for(result, **override):
    fields = dict(family_a=family_text(result, "InputA"), family_b=family_text(result, "InputB"),
                  blend_family=family_text(result, "Blend"))
    fields.update(override)
    return ExternalOptimalityEvidence(**fields)


def test_optimality_artifacts_combine_the_hom_slots_with_the_external_families():
    result = run()
    atom = term(result.optimality_artifacts_metta(external_for(result)))
    assert atom[0] == "OptimalityEnrichmentArtifacts" and len(atom) == 14
    assert atom[1] == []                                              # no certificate without comparison cocones
    assert [atom[i][0] for i in (2, 3, 4)] == ["VitalRelationFamily"] * 3
    assert atom[5] == []                                              # no correspondences were supplied
    assert [m[0] for m in atom[6:10]] == ["VMorphism"] * 4
    assert atom[10] == [] and atom[11] == []                          # reconstruction partial on both sides
    assert atom[12] == [] and atom[13] == []


def test_family_on_another_category_is_rejected_and_nothing_is_emitted():
    result = run()
    wrong = external_for(result, family_a=family_text(result, "InputB"))
    assert result.optimality_artifacts_metta(wrong) == "()"
    assert [(d.code, d.subject) for d in result.external_problems(wrong)] == [("family-scope-mismatch", "family_a")]
    malformed = external_for(result, blend_family="(not a family)")
    assert [d.subject for d in result.external_problems(malformed)] == ["blend_family"]


def test_no_external_evidence_or_a_blocked_result_emits_nothing():
    good = run()
    assert good.optimality_artifacts_metta(None) == "()"
    blocked = run(correspondences="()")
    assert blocked.status is ExtractionStatus.BLOCKED
    assert blocked.optimality_artifacts_metta(external_for(good)) == "()"


def test_external_evidence_text_parser():
    assert parse_external_evidence("()") is None
    parsed = parse_external_evidence("(ExternalOptimalityEvidence (fa) (fb) (fc) () () ())")
    assert [term(parsed.family_a), term(parsed.blend_family), term(parsed.correspondences)] == [["fa"], ["fc"], []]
    with pytest.raises(ValueError):
        parse_external_evidence("(ExternalOptimalityEvidence (fa))")
