from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
PRELUDE = "\n".join(f'!(import! &self {name})' for name in (
    "habit_memory/perspectives", "habit_memory/observations", "habit_memory/aggregates",
    "habit_memory/selected_blends", "habit_memory/habit_memory", "habit_memory/retrieval",
    f'"{ROOT}/habit_memory/pathmap_storage.py"', "habit_memory/pathmap_storage")) + '''
!(bind! &config (new-space))
!(import! &config habit_memory/perspective_config)
!(bind! &obs (new-space))
!(bind! &stats (new-space))
'''


class PathMapPersistenceTests(unittest.TestCase):
    def run_metta(self, directory, code):
        script = directory / "process.metta"
        script.write_text(PRELUDE + code)
        result = subprocess.run(["sh", str(ROOT / "PeTTa/run.sh"), str(script)],
                                cwd=ROOT, text=True, capture_output=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("❌", result.stdout + result.stderr)

    def test_empty_snapshot_and_corrupt_file(self):
        from habit_memory import pathmap_storage
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "empty.paths"
            pathmap_storage.save(path, "()", "()")
            self.assertEqual(pathmap_storage.load(path), "(PathMapCheckpoint () ())")
            previous = path.read_bytes()
            with self.assertRaises(ValueError):
                pathmap_storage.save(path, "((= executable bad))", "()")
            self.assertEqual(path.read_bytes(), previous)
            path.write_bytes(b"invalid snapshot")
            with self.assertRaises(subprocess.CalledProcessError):
                pathmap_storage.load(path)

    def test_restart_replay_conflict_and_new_execution(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            checkpoint = directory / "habits.paths"
            save = f'!(test (save-habit-pathmap! "{checkpoint}" &obs &stats) (PathMapCheckpointSaved))\n'
            load = f'!(test (load-habit-pathmap! "{checkpoint}" &obs &stats) (PathMapCheckpointLoaded))\n'
            self.run_metta(directory, '''
!(record-selected-blend! &obs &stats &config run-a winner functional
    (knife cutting) ((knife UsedFor cutting)))
!(test (get-habit-count &stats functional knife cutting) 1)
''' + save)
            self.assertTrue(checkpoint.read_bytes().startswith(b"habit-pathmap/1\n"))
            self.run_metta(directory, load + '''
!(test (get-habit-count &stats functional knife cutting) 1)
!(test (get-habit-relations &stats functional knife cutting) ((UsedFor 1)))
!(test (record-selected-blend! &obs &stats &config run-a winner functional
    (cutting knife) ((knife UsedFor cutting)))
    (SelectedBlendUpdate (Duplicate observation|blend|run-a|winner|functional) (AggregatesRebuilt 5)))
!(test (record-selected-blend! &obs &stats &config run-a winner functional (knife kitchen) ())
    (SelectedBlendUpdate (Conflict ObservationId observation|blend|run-a|winner|functional) (AggregatesUnchanged)))
!(test (get-habit-count &stats functional knife cutting) 1)
!(record-selected-blend! &obs &stats &config run-b winner functional (knife cutting) ((knife UsedFor cutting)))
!(record-selected-blend! &obs &stats &config run-b winner general (knife kitchen) ())
''' + save)
            self.run_metta(directory, load + '''
!(test (get-habit-count &stats functional knife cutting) 2)
!(test (get-habit-count &stats general knife kitchen) 1)
!(test (get-habit-relations &stats functional knife cutting) ((UsedFor 2)))
!(test (size-atom (collapse (match &obs (HabitObservation $id) $id))) 3)
''' + f'!(test (load-habit-pathmap! "{checkpoint}" &obs &stats) (PathMapRestoreRejected NonemptySpaces))')


if __name__ == "__main__":
    unittest.main()
