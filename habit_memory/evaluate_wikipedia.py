"""Evaluate frozen agent-labeled evidence; never derives labels from predictions."""
import argparse
import json
from pathlib import Path
import tempfile

from habit_memory.wikipedia_extraction import extract
from a_quantale_theoretic_approach.core_representation.sexpr import parse_s_expr, flatten_sexpr


def metrics(tp, fp, fn):
    return dict(tp=tp, fp=fp, fn=fn,
                precision=tp / (tp + fp) if tp + fp else None,
                recall=tp / (tp + fn) if tp + fn else None)


def evaluate(corpus, vocabulary, configuration, extractor=extract):
    rows = json.loads(Path(corpus).read_text())
    identities = [(r["url"], r["sentence_id"]) for r in rows]
    if len(set(identities)) != len(rows):
        raise ValueError("duplicate evaluation source unit")
    totals = {"relations": [0, 0, 0], "observed_concepts": [0, 0, 0]}
    details, covered, typed = [], 0, 0
    with tempfile.TemporaryDirectory() as temporary:
        sample = Path(temporary) / "sentence.json"
        for unit in rows:
            sample.write_text(json.dumps([unit]))
            drafts = parse_s_expr(extractor(sample, vocabulary, configuration))[0][1]
            predicted = {tuple([d[2]] + r) for d in drafts for r in d[5]}
            expected = {tuple(r) for r in unit["gold_relations"]}
            concepts = {c for d in drafts for c in d[4]}
            gold_concepts = set(unit["gold_concepts"])
            for name, actual, gold in (("relations", predicted, expected),
                                        ("observed_concepts", concepts, gold_concepts)):
                for i, value in enumerate((len(actual & gold), len(actual - gold), len(gold - actual))):
                    totals[name][i] += value
            covered += bool(drafts)
            typed += bool(predicted)
            details.append(dict(url=unit["url"], sentence_id=unit["sentence_id"],
                                predicted_relations=sorted(predicted), missing_relations=sorted(expected-predicted),
                                false_relations=sorted(predicted-expected), missing_concepts=sorted(gold_concepts-concepts)))
    return dict(sentences=len(rows), articles=len({r['url'] for r in rows}),
                annotation_status="agent-labeled diagnostic sample; independent review pending",
                observation_coverage=covered / len(rows) if rows else None,
                typed_sentence_coverage=typed / len(rows) if rows else None,
                **{k: metrics(*v) for k, v in totals.items()}, details=details)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--vocabulary", type=Path, required=True)
    parser.add_argument("--configuration", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    vocab = flatten_sexpr(parse_s_expr(args.vocabulary.read_text()))
    config = flatten_sexpr(parse_s_expr(args.configuration.read_text()))
    report = evaluate(args.corpus, vocab, config)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: v for k, v in report.items() if k != 'details'}, indent=2))
