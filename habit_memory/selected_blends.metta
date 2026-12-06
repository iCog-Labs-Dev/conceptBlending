; Caller loads perspectives, observations, and aggregates once. These explicit
; effects accept already-selected property sets; they do not perform selection.
(= (habit-selection-key-valid? $value)
   (if (== (get-metatype $value) Symbol)
       (if (habit-observation-member? | (atom_chars $value)) False True)
       False))
(= (habit-selection-source $execution $selection)
   (atom_concat blend| (atom_concat $execution (atom_concat | $selection))))

(= (habit-store-selected-blend! $observations $config
      $execution $selection $perspective $properties $relations)
   (if (and (habit-selection-key-valid? $execution)
            (and (habit-selection-key-valid? $selection)
                 (habit-selection-key-valid? $perspective)))
       (let $source (habit-selection-source $execution $selection)
          (store-habit-observation! $observations $config
             (atom_concat observation| (atom_concat $source (atom_concat | $perspective)))
             $perspective $source $properties $relations))
       (Invalid SelectionIdentity)))

; Rebuild on Stored or Duplicate: a retry can repair stale summaries after an
; interrupted prior refresh. Invalid/conflicting events do not trigger rebuild.
(= (habit-selection-accepted? $result)
   (or (== (index-atom $result 0) Stored) (== (index-atom $result 0) Duplicate)))
(= (habit-refresh-selected-result! $observations $aggregates $result)
   (if (habit-selection-accepted? $result)
       (rebuild-habit-aggregates! $observations $aggregates)
       (AggregatesUnchanged)))
(= (record-selected-blend! $observations $aggregates $config
      $execution $selection $perspective $properties $relations)
   (let* (($result (habit-store-selected-blend! $observations $config
                    $execution $selection $perspective $properties $relations))
          ($refresh (habit-refresh-selected-result! $observations $aggregates $result)))
      (SelectedBlendUpdate $result $refresh)))

(= (habit-store-selected-list! $observations $config $execution $perspective ()) ())
(= (habit-store-selected-list! $observations $config $execution $perspective
      (cons (SelectedBlend $selection $properties $relations) $remaining))
   (let $result (habit-store-selected-blend! $observations $config
                    $execution $selection $perspective $properties $relations)
      (cons-atom $result
         (habit-store-selected-list! $observations $config $execution $perspective $remaining))))
(= (habit-any-selection-accepted? ()) False)
(= (habit-any-selection-accepted? (cons $result $remaining))
   (if (habit-selection-accepted? $result) True (habit-any-selection-accepted? $remaining)))
(= (habit-selected-list-shape-valid? $selected)
   (if (== (get-metatype $selected) Expression)
       (habit-selected-list-shape-valid-list? $selected)
       False))
(= (habit-selected-list-shape-valid-list? ()) True)
(= (habit-selected-list-shape-valid-list? (cons $event $remaining))
   (if (== (get-metatype $event) Expression)
       (if (== (size-atom $event) 4)
           (if (== (index-atom $event 0) SelectedBlend)
               (habit-selected-list-shape-valid? $remaining)
               False)
           False)
       False))
(= (record-selected-blends! $observations $aggregates $config $execution $perspective $selected)
   (if (habit-selected-list-shape-valid? $selected)
       (habit-record-selected-list! $observations $aggregates $config $execution $perspective $selected)
       (SelectedBlendBatchUpdate (Invalid SelectedList) (AggregatesUnchanged))))
(= (habit-record-selected-list! $observations $aggregates $config $execution $perspective $selected)
   (let* (($results (habit-store-selected-list! $observations $config $execution $perspective $selected))
          ($refresh (if (habit-any-selection-accepted? $results)
                       (rebuild-habit-aggregates! $observations $aggregates)
                       (AggregatesUnchanged))))
      (SelectedBlendBatchUpdate (Results $results) $refresh)))
