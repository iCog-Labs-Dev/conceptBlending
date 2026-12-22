;; Lightweight sampling boundary. Caller supplies habit_memory/retrieval and
;; the registered hs_habit_target Python bridge; no corpus/backend bootstrap.
(= (hs-generic-property-mappings $generic-result)
   (let $mapping-block (index-atom $generic-result 2)
      (cdr-atom $mapping-block)))

(= (hs-habit-target-from-strengths
      $source-a $source-b $generic-result $strengths $kappa)
   (sread (py-call
      (builtins.hs_habit_target
         (repr $source-a) (repr $source-b)
         (repr $generic-result)
         (repr $strengths) $kappa))))

(= (hs-habit-strengths $memory $perspective ()) ())
(= (hs-habit-strengths $memory $perspective
      (cons (GenericPropertyMapping $generic $property-a $property-b) $remaining))
   (cons-atom
      (HabitStrength $generic $property-a $property-b
         (get-habit-strength $memory $perspective $property-a $property-b))
      (hs-habit-strengths $memory $perspective $remaining)))

(= (hs-build-habit-target
      $source-a $source-b $generic-result $memory $perspective $kappa)
   (let $strengths
      (HabitStrengths
         (hs-habit-strengths $memory $perspective
            (hs-generic-property-mappings $generic-result)))
      (hs-habit-target-from-strengths
         $source-a $source-b $generic-result $strengths $kappa)))

;; Existing callers keep their legacy memory. The new entry point uses the
;; supplied aggregates for sampling and leaves downstream scoring memory alone.
(= (hs-initialization-memory (LegacySamplingEvidence) $source-a $source-b)
   (hs-memory-for-sources $source-a $source-b))
(= (hs-initialization-memory (PerspectiveSamplingEvidence $aggregates) $source-a $source-b)
   (memory-from-imported-history))
(= (hs-initialization-target (LegacySamplingEvidence)
      $source-a $source-b $generic $memory $perspective $kappa)
   (hs-build-habit-target $source-a $source-b $generic $memory $kappa))
(= (hs-initialization-target (PerspectiveSamplingEvidence $aggregates)
      $source-a $source-b $generic $memory $perspective $kappa)
   (hs-build-habit-target $source-a $source-b $generic $aggregates $perspective $kappa))
