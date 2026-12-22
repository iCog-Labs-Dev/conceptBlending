"""Presentation and candidate projection for the runnable Objective 3 demo."""
import os
from pathlib import Path
from habit_memory.pathmap_storage import entry_execution
from a_quantale_theoretic_approach.core_representation.sexpr import parse_s_expr, flatten_sexpr

ROOT = Path(__file__).resolve().parents[1]


def checkpoint():
    return os.environ.get("HABIT_CHECKPOINT", str(ROOT / "habit_memory/.cache/objective3-demo.paths"))


def corpus():
    return str(ROOT / "habit_memory/tests/fixtures/wikipedia_sample.json")


def candidates(samples):
    """Project sampled activation coordinates onto declared source-property pairs."""
    root = parse_s_expr(str(samples))[0]
    pairs = [("camping_knife", "camping"), ("knife", "cutting")]
    result = []
    for block in root[1]:
        for vector in block[2]:
            if len(vector) != len(pairs):
                raise ValueError("unexpected demo sampling dimension")
            properties = sorted({p for value, pair in zip(vector, pairs)
                                 if float(value) >= 0.5 for p in pair})
            result.append(["DemoCandidate", f"candidate-{len(result)}", properties, vector])
    return flatten_sexpr(result)


def break_pairs(properties):
    names = parse_s_expr(str(properties))[0]
    # Explicit controlled pair-emergence input, not an inferred emergence metric.
    return flatten_sexpr([[a, b, "0.5"] for i, a in enumerate(names) for b in names[i+1:]])
