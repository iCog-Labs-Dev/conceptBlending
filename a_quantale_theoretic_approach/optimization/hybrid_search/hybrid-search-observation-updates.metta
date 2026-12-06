;; Explicit post-selection adapter. Caller loads candidate-evaluation plus
;; habit_memory/{perspectives,observations,aggregates,selected_blends} once.
;; Selection IDs are stable caller-assigned symbols, including generation when
;; each generation should count as a separate successful selection event.
(= (hs-record-selected-blend! $observations $aggregates $config
      $execution $selection $perspective $candidate $relations)
   (record-selected-blend! $observations $aggregates $config
      $execution $selection $perspective
      (hs-candidate-property-names (hs-candidate-blend $candidate)) $relations))

(= (hs-selected-observation-records ()) ())
(= (hs-selected-observation-records
      (cons (SelectedCandidate $selection $candidate $relations) $remaining))
   (cons-atom
      (SelectedBlend $selection
         (hs-candidate-property-names (hs-candidate-blend $candidate)) $relations)
      (hs-selected-observation-records $remaining)))
(= (hs-record-selected-blends! $observations $aggregates $config
      $execution $perspective $selected)
   (record-selected-blends! $observations $aggregates $config $execution $perspective
      (hs-selected-observation-records $selected)))
