from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
HS = "a_quantale_theoretic_approach/optimization/hybrid_search"
PRELUDE = "\n".join(f'!(import! &self {m})' for m in (
    f'{HS}/hybrid-search-habit-dynamics', "habit_memory/retrieval", f'{HS}/candidate-evaluation',
    f'{HS}/hybrid-search-evolution', "habit_memory/perspectives", "habit_memory/observations",
    "habit_memory/aggregates", "habit_memory/selected_blends",
    "habit_memory/pathmap_storage", "habit_memory/checkpoint_session",
    f'"{ROOT}/habit_memory/pathmap_storage.py"', f'{HS}/hybrid-search-checkpoint-lifecycle')) + '''
!(bind! &config (new-space))
!(import! &config habit_memory/perspective_config)
!(bind! &obs (new-space))
!(bind! &stats (new-space))
(= (lifecycle-parent $id $left $right $fitness)
   (HybridCandidate (CandidateId 0 $id 0) (Vector (0.8 0.7))
      (Blend (Concept blend functional (V-predicate
         (Property (($left (WorldSpecSet ()) 0.8) ($right (WorldSpecSet ()) 0.7))))))
      (RefinementState Unrefined) (CandidateFitness ())
      (FitnessVector Evaluated ($fitness $fitness $fitness $fitness))))
(= (lifecycle-context)
   (HybridEvaluationContext source-a source-b coherence optimality
      (PerspectivePeirceanEvaluationEvidence 0.6 (HabitAtomspace &stats)
         (Perspective functional) (HabitBreakEvidence ()))))
'''


class SearchCheckpointLifecycleTests(unittest.TestCase):
    def run_script(self, directory, code, accepted=True):
        script = directory / "search.metta"
        script.write_text(PRELUDE + code)
        result = subprocess.run(["sh", "PeTTa/run.sh", str(script)], cwd=ROOT,
                                text=True, capture_output=True, timeout=60)
        if accepted:
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertNotIn("❌", result.stdout + result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        return result

    def generation(self, path, execution, generation=1, changed=False):
        return f'''
!(habit-checkpoint-start! "{path}" &obs &stats)
!(let $result (hs-evolve-aggregated-generation-with-habits
   (AggregatedPopulationRefinement Evaluated schema mean habit sampler provenance refinement
      (Population ((lifecycle-parent 0 alpha {'gamma' if changed else 'beta'} 0.9)
                   (lifecycle-parent 1 ignored dominated 0.1))))
   {generation} (lifecycle-context) (lifecycle-context)
   (HybridEvolutionConfiguration 1 0 0.0 0.0 0.0 19)
   (habit-memory ())
   (CheckpointHabitEvolution (HabitEvolutionConfiguration 1.0)
      (HabitCheckpointLifecycle "{path}" {execution} functional &config &obs &stats)))
   (test (index-atom $result 0) HybridHabitGenerationResult))
'''

    def test_restart_duplicate_and_new_execution(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            path = directory / "habits.paths"
            assertions = '''
!(test (get-habit-count &stats functional alpha beta) 1)
!(test (get-habit-count &stats functional ignored dominated) 0)
!(test (habit-bonus &stats functional (alpha beta)) 0.5714285714285715)
'''
            self.run_script(directory, self.generation(path, "run-a") + assertions)
            before = path.read_bytes()
            self.run_script(directory, self.generation(path, "run-a") + assertions)
            self.assertEqual(before, path.read_bytes())
            self.run_script(directory, self.generation(path, "run-b") + '''
!(test (get-habit-count &stats functional alpha beta) 2)
''')
            self.run_script(directory, f'!(load-habit-pathmap! "{path}" &obs &stats)\n'
                            '!(test (get-habit-count &stats functional alpha beta) 2)')

    def test_conflicting_retry_preserves_checkpoint(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            path = directory / "habits.paths"
            self.run_script(directory, self.generation(path, "run-a"))
            before = path.read_bytes()
            self.run_script(directory, self.generation(path, "run-a", changed=True), accepted=False)
            self.assertEqual(before, path.read_bytes())

    def test_public_wrapper_empty_run_and_context_perspective(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            path = directory / "habits.paths"
            code = f'''
(= (hs-log-stage $stage) True)
!(test (hs-checkpoint-generation-contexts &stats functional
   ((GenerationContexts 1 (lifecycle-context) (lifecycle-context))))
   ((GenerationContexts 1 (lifecycle-context) (lifecycle-context))))
!(let $result (run-checkpointed-hybrid-search!
   (HabitCheckpointLifecycle "{path}" run-empty functional &config &obs &stats)
   (HybridSearchInitializationResult Ready
      (Sources source-a source-b) (GenericSpace generic) (HabitTargetResult target)
      (SamplingPopulations sampling)
      (AggregatedPopulation (AggregatedPopulationInitialization Ready schema mean habit sampler
         (SamplingProvenance ()) (Population ())))
      (HabitMemory (habit-memory ())))
   (lifecycle-context)
   (McBrideRefinementConfiguration 0.05 1 0.001 1 0 19)
   (HybridEvolutionConfiguration 1 0 0 0 0 19)
   (HabitEvolutionConfiguration 1) ())
   (test (index-atom (index-atom $result 2) 1) Complete))
!(test (size-atom (collapse (match &obs (HabitObservation $id) $id))) 0)
'''
            self.run_script(directory, code)
            self.assertTrue(path.exists())
            self.run_script(directory, code)
