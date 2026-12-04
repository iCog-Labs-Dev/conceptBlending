; Import each owning module once: PeTTa repeats definitions on repeated imports.
!(import! &self ../../a_quantale_theoretic_approach/optimization/hybrid_search/hybrid-search-habit-dynamics)
!(import! &self ../retrieval)
!(import! &self ../../a_quantale_theoretic_approach/optimization/hybrid_search/candidate-evaluation)
!(bind! &stats (new-space))
(= (refresh-scoring-evidence)
   (PerspectivePeirceanEvaluationEvidence 1.0 (HabitAtomspace &stats) (Perspective functional)
      (HabitBreakEvidence ((CandidateHabitBreakPairs 0 0 ())))))
(= (refresh-scoring-candidate)
   (Concept blend functional (V-predicate
      (Property ((alpha (WorldSpecSet ()) 0.8) (beta (WorldSpecSet ()) 0.6))))))
!(test (hs-refresh-peircean-evidence (habit-memory ()) (refresh-scoring-evidence))
   (refresh-scoring-evidence))
!(test (hs-refresh-evaluation-context-habits (habit-memory ())
   (HybridEvaluationContext source-a source-b coherence optimality (refresh-scoring-evidence)))
   (HybridEvaluationContext source-a source-b coherence optimality (refresh-scoring-evidence)))
!(test (hs-objective-score (hs-evaluate-peircean 0 0 (refresh-scoring-candidate) 0.5
   (refresh-scoring-evidence))) 0.0)
; Subsequent evaluations read current aggregates without a cached strength list.
!(add-atom &stats (PerspectiveObservationCount functional 8))
!(add-atom &stats (PerspectiveConceptCount functional alpha 4))
!(add-atom &stats (PerspectiveConceptCount functional beta 2))
!(add-atom &stats (PerspectivePairCount functional alpha beta 2))
!(test (hs-objective-score (hs-evaluate-peircean 0 0 (refresh-scoring-candidate) 0.5
   (hs-refresh-peircean-evidence (habit-memory ()) (refresh-scoring-evidence)))) 0.5)
!(test (get-habit-count &stats functional alpha beta) 2)
