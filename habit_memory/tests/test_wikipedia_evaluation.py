import json
from pathlib import Path
import tempfile
import unittest
from habit_memory.evaluate_wikipedia import evaluate, metrics


class WikipediaEvaluationTests(unittest.TestCase):
    def test_no_predictions_is_undefined_precision(self):
        self.assertEqual(metrics(0, 0, 2), dict(tp=0, fp=0, fn=2, precision=None, recall=0.0))

    def test_wrong_direction_and_perspective_are_false_positives(self):
        unit = dict(url="https://en.wikipedia.org/wiki/Knife", sentence_id="synthetic-metric-test",
                    text="A knife is used for cutting.", gold_concepts=["knife", "cutting"],
                    gold_relations=[["structural", "cutting", "UsedFor", "knife"]])
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "sample.json"
            path.write_text(json.dumps([unit]))
            report = evaluate(path, "((Concept knife) (Concept cutting))",
                              "((Perspective functional) (RelationPerspective UsedFor functional))")
            self.assertEqual(report["relations"], metrics(0, 1, 1))
            self.assertEqual(report["observed_concepts"], metrics(2, 0, 0))
            path.write_text(json.dumps([unit, unit]))
            with self.assertRaises(ValueError):
                evaluate(path, "()", "()")
