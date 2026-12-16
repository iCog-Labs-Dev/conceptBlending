;; Opt-in effects. Caller loads evolution, habit dynamics, candidate evaluation,
;; retrieval, perspectives, observations, aggregates, selected_blends,
;; checkpoint_session, pathmap_storage.metta/.py once each.
(= (hs-checkpoint-selections $generation ()) ())
(= (hs-checkpoint-selections $generation (cons $candidate $remaining))
   (cons-atom
      (SelectedBlend
         (sread (py-call (pathmap_storage.selection_key $generation
            (repr (hs-candidate-identity $candidate)))))
         (hs-candidate-property-names (hs-candidate-blend $candidate)) ())
      (hs-checkpoint-selections $generation $remaining)))
(= (hs-checkpoint-results-accepted? ()) True)
(= (hs-checkpoint-results-accepted? (cons $result $remaining))
   (if (habit-selection-accepted? $result)
       (hs-checkpoint-results-accepted? $remaining) False))

(= (hs-update-search-habits-from-front $memory (ParetoFront $successful)
      (CheckpointHabitEvolution $legacy-configuration
         (HabitCheckpointLifecycle $path $execution $perspective $config $observations $aggregates))
      $generation)
   (let* (($events (hs-checkpoint-selections $generation $successful))
          ((SelectedBlendBatchUpdate (Results $results) $refresh)
             (record-selected-blends! $observations $aggregates $config
                $execution $perspective $events)))
      (if (hs-checkpoint-results-accepted? $results)
          (let* (($saved (save-habit-pathmap! $path $observations $aggregates))
                 ((HabitEvolutionResult $updated $trace)
                    (hs-update-habit-memory-from-successful $memory $successful $legacy-configuration)))
             (HabitEvolutionResult $updated
                (CheckpointHabitTrace $trace (Generation $generation) (Results $results) $refresh $saved)))
          (py-call (pathmap_storage.lifecycle_failure (repr $results))))))

(= (hs-checkpoint-peircean $aggregates $p
      (PeirceanEvaluationEvidence $alpha $strengths $break-evidence))
   (PerspectivePeirceanEvaluationEvidence $alpha (HabitAtomspace $aggregates) (Perspective $p) $break-evidence))
(= (hs-checkpoint-peircean $aggregates $p
      (PerspectivePeirceanEvaluationEvidence $alpha $old-memory $old-p $break-evidence))
   (PerspectivePeirceanEvaluationEvidence $alpha (HabitAtomspace $aggregates) (Perspective $p) $break-evidence))
(= (hs-checkpoint-context $aggregates $p
      (HybridEvaluationContext $a $b $coherence $optimality $peircean))
   (HybridEvaluationContext $a $b $coherence $optimality
      (hs-checkpoint-peircean $aggregates $p $peircean)))
(= (hs-checkpoint-generation-contexts $aggregates $p ()) ())
(= (hs-checkpoint-generation-contexts $aggregates $p (cons $entry $remaining))
   (cons-atom
      ((index-atom $entry 0) (index-atom $entry 1)
       (hs-checkpoint-context $aggregates $p (index-atom $entry 2))
       (hs-checkpoint-context $aggregates $p (index-atom $entry 3)))
      (hs-checkpoint-generation-contexts $aggregates $p $remaining)))

(= (run-checkpointed-hybrid-search!
      (HabitCheckpointLifecycle $path $execution $p $config $observations $aggregates)
      $initialization $context $refinement $evolution $habits $generation-contexts)
   (if (and (habit-selection-key-valid? $execution) (habit-perspective-known? $config $p))
       (let $start (habit-checkpoint-start! $path $observations $aggregates)
          (if (or (== $start (PathMapCheckpointNew)) (== $start (PathMapCheckpointLoaded)))
              (let* (($result (run-hybrid-search-loop $initialization
                               (hs-checkpoint-context $aggregates $p $context)
                               $refinement $evolution
                               (CheckpointHabitEvolution $habits
                                  (HabitCheckpointLifecycle $path $execution $p $config $observations $aggregates))
                               (hs-checkpoint-generation-contexts $aggregates $p $generation-contexts)))
                     ($saved (save-habit-pathmap! $path $observations $aggregates)))
                 (CheckpointedHybridSearchResult $start $result $saved))
              (CheckpointedHybridSearchRejected $start)))
       (CheckpointedHybridSearchRejected InvalidLifecycleIdentity)))
