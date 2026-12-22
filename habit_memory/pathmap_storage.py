"""Explicit PathMap checkpoints for caller-owned observation/aggregate spaces."""
import os
import re
import hashlib
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from a_quantale_theoretic_approach.core_representation.sexpr import parse_s_expr, flatten_sexpr

OBSERVATION_HEADS = {"HabitObservation", "ObservationPerspective", "ObservationSource",
                     "ObservedConcept", "ObservedRelation", "WikipediaSource"}
AGGREGATE_HEADS = {"PerspectiveObservationCount", "PerspectiveConceptCount",
                   "PerspectivePairCount", "PerspectiveRelationCount"}


def entry_checkpoint():
    return os.environ.get("HABIT_CHECKPOINT", str(ROOT / "habit_memory/.cache/habits.paths"))


def checkpoint_exists(path):
    return "Present" if Path(str(path)).exists() else "Missing"


def entry_execution():
    value = os.environ.get("HABIT_EXECUTION", "demo-run-1")
    if not re.fullmatch(r"[a-z][A-Za-z0-9_-]*", value):
        raise ValueError("HABIT_EXECUTION must be a symbolic execution ID")
    return value


def selection_key(generation, identity):
    return "selection-" + hashlib.sha256(f"{generation}\n{identity}".encode()).hexdigest()


def lifecycle_failure(result):
    raise RuntimeError(f"habit checkpoint update rejected: {result}")


def _binary():
    default = ROOT / "a_quantale_theoretic_approach/v-predicate-extraction-pipeline/prototype/pathmap-kb/target/debug/habit-snapshot"
    return os.environ.get("HABIT_PATHMAP_BINARY", str(default))


def _facts(text, allowed):
    nodes = parse_s_expr(str(text))
    if len(nodes) != 1 or not isinstance(nodes[0], list):
        raise ValueError("expected a fact list")
    facts = nodes[0]
    for fact in facts:
        if not isinstance(fact, list) or not fact or fact[0] not in allowed:
            raise ValueError("unexpected fact in habit checkpoint")
    return facts


def save(path, observations, aggregates):
    rows = ["O " + flatten_sexpr(f) for f in _facts(observations, OBSERVATION_HEADS)]
    rows += ["A " + flatten_sexpr(f) for f in _facts(aggregates, AGGREGATE_HEADS)]
    subprocess.run([_binary(), "save", str(path)], input="\n".join(rows) + ("\n" if rows else ""),
                   text=True, check=True, capture_output=True)
    return "(PathMapCheckpointSaved)"


def load(path):
    result = subprocess.run([_binary(), "load", str(path)], text=True, check=True, capture_output=True)
    observations, aggregates = [], []
    for row in result.stdout.splitlines():
        if row.startswith("O "):
            observations.extend(_facts("(" + row[2:] + ")", OBSERVATION_HEADS))
        elif row.startswith("A "):
            aggregates.extend(_facts("(" + row[2:] + ")", AGGREGATE_HEADS))
        else:
            raise ValueError("invalid checkpoint row")
    return "(PathMapCheckpoint " + flatten_sexpr(observations) + " " + flatten_sexpr(aggregates) + ")"
