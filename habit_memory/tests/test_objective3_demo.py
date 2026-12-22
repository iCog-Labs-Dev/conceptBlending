import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from habit_memory import pathmap_storage

ROOT = Path(__file__).resolve().parents[2]


class Objective3DemoTests(unittest.TestCase):
    def run_demo(self, path, execution, nested=False):
        env = dict(os.environ, HABIT_CHECKPOINT=str(path), HABIT_EXECUTION=execution)
        command = ["sh", "run.sh", "../habit_memory/objective3_demo.metta"] if nested else [
            "sh", "PeTTa/run.sh", "habit_memory/objective3_demo.metta"]
        result = subprocess.run(command, cwd=ROOT / "PeTTa" if nested else ROOT,
                                env=env, text=True, capture_output=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Objective3DemoComplete", result.stdout)
        for stage in range(1, 9):
            self.assertIn(f"STEP {stage}", result.stdout)
        self.assertEqual(result.stdout.count("(Candidate candidate-"), 50)
        return result.stdout

    def test_actual_entry_first_run_restart_and_new_execution(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "habits.paths"
            first = self.run_demo(path, "demo-run-1")
            self.assertIn("PathMapCheckpointNew", first)
            self.assertIn("NormalizedObservationsAndSources", first)
            self.assertIn("WikipediaSource", first)
            self.assertIn("(Stored observation|blend|demo-run-1|winner|functional)", first)
            self.assertIn("(PerspectivePairCount functional camping camping_knife 2)", pathmap_storage.load(path))
            second = self.run_demo(path, "demo-run-1", nested=True)
            self.assertIn("PathMapCheckpointLoaded", second)
            self.assertIn("(Duplicate observation|blend|demo-run-1|winner|functional)", second)
            self.assertIn("(PerspectivePairCount functional camping camping_knife 2)", pathmap_storage.load(path))
            third = self.run_demo(path, "demo-run-2")
            self.assertIn("(Stored observation|blend|demo-run-2|winner|functional)", third)
            self.assertIn("(PerspectivePairCount functional camping camping_knife 3)", pathmap_storage.load(path))
