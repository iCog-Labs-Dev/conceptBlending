import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from habit_memory import pathmap_storage

ROOT = Path(__file__).resolve().parents[2]


class CheckpointEntryTests(unittest.TestCase):
    def run_entry(self, path, execution="demo-run-1"):
        env = dict(os.environ, HABIT_CHECKPOINT=str(path), HABIT_EXECUTION=execution)
        return subprocess.run(["sh", "PeTTa/run.sh", "habit_memory/checkpoint_main.metta"],
                              cwd=ROOT, env=env, text=True, capture_output=True, timeout=60)

    def test_first_run_restart_and_duplicate(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "habits.paths"
            first = self.run_entry(path)
            self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
            self.assertIn("PathMapCheckpointNew", first.stdout)
            self.assertIn("(Stored observation|blend|demo-run-1|winner|functional)", first.stdout)
            before = path.read_bytes()
            second = self.run_entry(path)
            self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
            self.assertIn("PathMapCheckpointLoaded", second.stdout)
            self.assertIn("(Duplicate observation|blend|demo-run-1|winner|functional)", second.stdout)
            self.assertEqual(before, path.read_bytes())
            third = self.run_entry(path, "demo-run-2")
            self.assertEqual(third.returncode, 0, third.stdout + third.stderr)
            self.assertIn("(Stored observation|blend|demo-run-2|winner|functional)", third.stdout)
            loaded = pathmap_storage.load(path)
            self.assertIn("(PerspectivePairCount functional cutting knife 2)", loaded)

    def test_corrupt_checkpoint_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "habits.paths"
            path.write_bytes(b"corrupt")
            result = self.run_entry(path)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(path.read_bytes(), b"corrupt")


if __name__ == "__main__":
    unittest.main()
