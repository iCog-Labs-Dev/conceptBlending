"""Compare a frozen baseline source file with current extraction on both splits."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path

from habit_memory.evaluate_wikipedia import evaluate
from habit_memory import wikipedia_extraction
from a_quantale_theoretic_approach.core_representation.sexpr import parse_s_expr, flatten_sexpr


def compare(baseline_source):
    fixture = Path(__file__).parent / "tests/fixtures"
    spec = importlib.util.spec_from_file_location("wikipedia_frozen_baseline", baseline_source)
    baseline = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(baseline)
    config = flatten_sexpr(parse_s_expr(Path(__file__).with_name("perspective_config.metta").read_text()))
    split_names = (("development", "wikipedia_labeled.json", "wikipedia_evaluation_vocabulary.metta"),
                   ("heldout", "wikipedia_heldout.json", "wikipedia_heldout_vocabulary.metta"))
    article_sets = [{u['url'] for u in json.loads((fixture / data).read_text())} for _, data, _ in split_names]
    if article_sets[0] & article_sets[1]:
        raise ValueError("article leakage between development and held-out samples")
    result = dict(baseline_sha256=hashlib.sha256(Path(baseline_source).read_bytes()).hexdigest(),
                  current_sha256=hashlib.sha256(Path(wikipedia_extraction.__file__).read_bytes()).hexdigest())
    for name, data, vocabulary in split_names:
        vocab = flatten_sexpr(parse_s_expr((fixture / vocabulary).read_text()))
        result[name] = {"baseline": evaluate(fixture / data, vocab, config, baseline.extract),
                        "updated": evaluate(fixture / data, vocab, config)}
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline-source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = compare(args.baseline_source)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    for split in ("development", "heldout"):
        for version, report in result[split].items():
            print(split, version, json.dumps({k:v for k,v in report.items() if k != "details"}))
