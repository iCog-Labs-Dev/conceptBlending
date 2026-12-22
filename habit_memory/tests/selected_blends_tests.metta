!(import! &self ../perspectives)
!(import! &self ../observations)
!(import! &self ../aggregates)
!(import! &self ../selected_blends)
!(import! &self ../habit_memory)
!(import! &self ../retrieval)
!(bind! &config (new-space))
!(import! &config ../perspective_config)
!(bind! &observations (new-space))
!(bind! &stats (new-space))

!(test (record-selected-blend! &observations &stats &config run-a winner functional
   (knife cutting knife) ((knife UsedFor cutting)))
   (SelectedBlendUpdate (Stored observation|blend|run-a|winner|functional) (AggregatesRebuilt 5)))
!(test (get-habit-observation &observations observation|blend|run-a|winner|functional)
   ((Observation observation|blend|run-a|winner|functional (functional)
      (blend|run-a|winner) (knife cutting) ((knife UsedFor cutting)))))
!(test (get-habit-count &stats functional knife cutting) 1)
!(test (get-habit-relations &stats functional knife cutting) ((UsedFor 1)))
!(test (record-selected-blend! &observations &stats &config run-a winner functional
   (cutting knife) ((knife UsedFor cutting)))
   (SelectedBlendUpdate (Duplicate observation|blend|run-a|winner|functional) (AggregatesRebuilt 5)))
!(test (get-habit-count &stats functional knife cutting) 1)
!(test (record-selected-blend! &observations &stats &config run-a winner functional
   (knife kitchen) ())
   (SelectedBlendUpdate (Conflict ObservationId observation|blend|run-a|winner|functional)
      (AggregatesUnchanged)))
!(test (record-selected-blend! &observations &stats &config run-b winner functional
   (knife cutting) ((knife UsedFor cutting)))
   (SelectedBlendUpdate (Stored observation|blend|run-b|winner|functional) (AggregatesRebuilt 5)))
!(test (get-habit-count &stats functional knife cutting) 2)
!(test (record-selected-blend! &observations &stats &config run-a winner general
   (knife cutting) ())
   (SelectedBlendUpdate (Stored observation|blend|run-a|winner|general) (AggregatesRebuilt 9)))
!(test (get-habit-count &stats general knife cutting) 1)
!(test (get-habit-count &stats functional knife cutting) 2)

; Invalid events neither write observations nor refresh unrelated/stale stats.
!(test (record-selected-blend! &observations &stats &config run-a bad unknown (knife) ())
   (SelectedBlendUpdate (Invalid Perspective) (AggregatesUnchanged)))
!(test (record-selected-blend! &observations &stats &config run-a bad structural
   (knife cutting) ((knife UsedFor cutting)))
   (SelectedBlendUpdate (Invalid Relations) (AggregatesUnchanged)))
!(test (record-selected-blend! &observations &stats &config run-a bad functional () ())
   (SelectedBlendUpdate (Invalid Concepts) (AggregatesUnchanged)))
!(test (record-selected-blend! &observations &stats &config run|bad bad functional (knife) ())
   (SelectedBlendUpdate (Invalid SelectionIdentity) (AggregatesUnchanged)))
!(test (record-selected-blend! &observations &stats &config () bad functional (knife) ())
   (SelectedBlendUpdate (Invalid SelectionIdentity) (AggregatesUnchanged)))
!(test (size-atom (collapse (match &observations (HabitObservation $id) $id))) 3)

; Explicit refresh on duplicate repairs stale or empty summaries.
!(bind! &fresh-stats (new-space))
!(test (record-selected-blend! &observations &fresh-stats &config run-a winner functional
   (knife cutting) ((knife UsedFor cutting)))
   (SelectedBlendUpdate (Duplicate observation|blend|run-a|winner|functional) (AggregatesRebuilt 9)))
!(test (get-habit-count &fresh-stats functional knife cutting) 2)

; Batch imports rebuild once and report every result, including partial rejection.
!(test (record-selected-blends! &observations &stats &config run-c functional
   ((SelectedBlend one (knife cutting) ())
    (SelectedBlend one (cutting knife) ())
    (SelectedBlend bad () ())
    (SelectedBlend two (knife kitchen) ())))
   (SelectedBlendBatchUpdate
      (Results ((Stored observation|blend|run-c|one|functional)
                (Duplicate observation|blend|run-c|one|functional)
                (Invalid Concepts) (Stored observation|blend|run-c|two|functional)))
      (AggregatesRebuilt 11)))
!(test (get-habit-count &stats functional knife cutting) 3)
!(test (get-habit-count &stats functional knife kitchen) 1)
!(test (record-selected-blends! &observations &stats &config run-c functional ())
   (SelectedBlendBatchUpdate (Results ()) (AggregatesUnchanged)))
!(test (record-selected-blends! &observations &stats &config run-c functional
   ((SelectedBlend bad () ())))
   (SelectedBlendBatchUpdate (Results ((Invalid Concepts))) (AggregatesUnchanged)))
!(test (record-selected-blends! &observations &stats &config run-c functional
   ((SelectedBlend never-written (knife) ()) malformed))
   (SelectedBlendBatchUpdate (Invalid SelectedList) (AggregatesUnchanged)))
!(test (get-habit-observation &observations observation|blend|run-c|never-written|functional) ())
!(test (record-selected-blends! &observations &stats &config run-c functional not-a-list)
   (SelectedBlendBatchUpdate (Invalid SelectedList) (AggregatesUnchanged)))

; Hybrid handoff uses already-selected candidate properties, not fitness values.
!(import! &self ../../a_quantale_theoretic_approach/optimization/hybrid_search/candidate-evaluation)
!(import! &self ../../a_quantale_theoretic_approach/optimization/hybrid_search/hybrid-search-observation-updates)
(= (selected-test-candidate)
   (HybridCandidate (CandidateId 0 0 1) (Vector (0.8 0.7))
      (Blend (Concept selected functional
         (V-predicate (Property ((alpha (WorldSpecSet ()) 0.8) (beta (WorldSpecSet ()) 0.7))))))
      refinement fitness fitness-vector))
!(bind! &hybrid-observations (new-space))
!(bind! &hybrid-stats (new-space))
!(test (habit-bonus &hybrid-stats functional (alpha beta)) 0.0)
!(test (hs-record-selected-blend! &hybrid-observations &hybrid-stats &config run-h generation-1-candidate-0
   functional (selected-test-candidate) ())
   (SelectedBlendUpdate (Stored observation|blend|run-h|generation-1-candidate-0|functional)
      (AggregatesRebuilt 4)))
!(test (habit-bonus &hybrid-stats functional (alpha beta)) 0.5714285714285715)
!(test (habit-bonus &hybrid-stats structural (alpha beta)) 0.0)
!(test (get-habit-observation &hybrid-observations observation|blend|run-h|generation-1-candidate-0|functional)
   ((Observation observation|blend|run-h|generation-1-candidate-0|functional (functional)
      (blend|run-h|generation-1-candidate-0) (alpha beta) ())))
!(test (hs-record-selected-blends! &hybrid-observations &hybrid-stats &config run-h functional
   ((SelectedCandidate generation-1-candidate-0 (selected-test-candidate) ())
    (SelectedCandidate generation-2-candidate-0 (selected-test-candidate) ())))
   (SelectedBlendBatchUpdate
      (Results ((Duplicate observation|blend|run-h|generation-1-candidate-0|functional)
                (Stored observation|blend|run-h|generation-2-candidate-0|functional)))
      (AggregatesRebuilt 4)))
!(test (get-habit-count &hybrid-stats functional alpha beta) 2)
; Same-space operation preserves observations across repeated rebuilds.
!(bind! &shared (new-space))
!(test (record-selected-blend! &shared &shared &config run-s winner functional (knife) ())
   (SelectedBlendUpdate (Stored observation|blend|run-s|winner|functional) (AggregatesRebuilt 2)))
!(test (record-selected-blend! &shared &shared &config run-s winner functional (knife) ())
   (SelectedBlendUpdate (Duplicate observation|blend|run-s|winner|functional) (AggregatesRebuilt 2)))
!(test (size-atom (collapse (match &shared (HabitObservation $id) $id))) 1)
