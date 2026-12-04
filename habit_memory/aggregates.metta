; Rebuildable materialized statistics over validated HabitObservation facts.
; Caller-owned spaces keep the storage boundary independent of SQLite/PathMap.

(= (habit-aggregate-concept-keys $perspective ()) ())
(= (habit-aggregate-concept-keys $perspective (cons $concept $remaining))
   (cons-atom (ConceptKey $perspective $concept)
      (habit-aggregate-concept-keys $perspective $remaining)))

(= (habit-aggregate-pairs-with $perspective $left ()) ())
(= (habit-aggregate-pairs-with $perspective $left (cons $right $remaining))
   (cons-atom (PairKey $perspective $left $right)
      (habit-aggregate-pairs-with $perspective $left $remaining)))
(= (habit-aggregate-pair-keys $perspective ()) ())
(= (habit-aggregate-pair-keys $perspective (cons $left $remaining))
   (append (habit-aggregate-pairs-with $perspective $left $remaining)
      (habit-aggregate-pair-keys $perspective $remaining)))

(= (habit-aggregate-relation-keys $perspective ()) ())
(= (habit-aggregate-relation-keys $perspective
      (cons ($left $relation $right) $remaining))
   (cons-atom (RelationKey $perspective $left $relation $right)
      (habit-aggregate-relation-keys $perspective $remaining)))

(= (habit-observation-aggregate-keys $store $id $perspective)
   (let* (($concepts (sort-atom (unique-atom
              (collapse (match $store (ObservedConcept $id $c) $c)))))
          ($relations (unique-atom
              (collapse (match $store (ObservedRelation $id $a $r $b) ($a $r $b))))))
      (unique-atom (cons-atom (ObservationKey $perspective)
         (append (habit-aggregate-concept-keys $perspective $concepts)
            (append (habit-aggregate-pair-keys $perspective $concepts)
               (habit-aggregate-relation-keys $perspective $relations)))))))

(= (habit-collect-aggregate-keys $store ()) ())
(= (habit-collect-aggregate-keys $store (cons ($id $perspective) $remaining))
   (append (habit-observation-aggregate-keys $store $id $perspective)
      (habit-collect-aggregate-keys $store $remaining)))

(= (habit-aggregate-key-count $key ()) 0)
(= (habit-aggregate-key-count $key (cons $head $remaining))
   (+ (if (== $key $head) 1 0)
      (habit-aggregate-key-count $key $remaining)))

(= (habit-aggregate-fact (ObservationKey $p) $count)
   (PerspectiveObservationCount $p $count))
(= (habit-aggregate-fact (ConceptKey $p $concept) $count)
   (PerspectiveConceptCount $p $concept $count))
(= (habit-aggregate-fact (PairKey $p $left $right) $count)
   (PerspectivePairCount $p $left $right $count))
(= (habit-aggregate-fact (RelationKey $p $left $relation $right) $count)
   (PerspectiveRelationCount $p $left $relation $right $count))

(= (habit-tally-aggregate-keys () $all) ())
(= (habit-tally-aggregate-keys (cons $key $remaining) $all)
   (cons-atom (habit-aggregate-fact $key (habit-aggregate-key-count $key $all))
      (habit-tally-aggregate-keys $remaining $all)))

; Pure snapshot: no facts are written. Pair endpoints are sorted canonical atoms.
(= (build-habit-aggregates $observations)
   (let $keys
      (habit-collect-aggregate-keys $observations
         (unique-atom (collapse
            (match $observations (HabitObservation $id)
               (match $observations (ObservationPerspective $id $perspective)
                  ($id $perspective))))))
      (HabitAggregates (habit-tally-aggregate-keys (unique-atom $keys) $keys))))

(= (habit-stored-aggregate-facts $store)
   (unique-atom (collapse (superpose
      ((match $store (PerspectiveObservationCount $p $n)
         (PerspectiveObservationCount $p $n))
       (match $store (PerspectiveConceptCount $p $c $n)
         (PerspectiveConceptCount $p $c $n))
       (match $store (PerspectivePairCount $p $a $b $n)
         (PerspectivePairCount $p $a $b $n))
       (match $store (PerspectiveRelationCount $p $a $r $b $n)
         (PerspectiveRelationCount $p $a $r $b $n)))))))

(= (habit-remove-aggregate-facts! $store ()) ())
(= (habit-remove-aggregate-facts! $store (cons $fact $remaining))
   (let $removed (remove-atom $store $fact)
      (habit-remove-aggregate-facts! $store $remaining)))
(= (habit-write-aggregate-facts! $store ()) ())
(= (habit-write-aggregate-facts! $store (cons $fact $remaining))
   (let $written (add-atom $store $fact)
      (habit-write-aggregate-facts! $store $remaining)))

(= (habit-replace-aggregates! $store (HabitAggregates $facts))
   (let* (($removed (habit-remove-aggregate-facts! $store (habit-stored-aggregate-facts $store)))
          ($written (habit-write-aggregate-facts! $store $facts)))
      (AggregatesRebuilt (size-atom $facts))))

; Compute the full snapshot before replacing old statistics. Single writer only;
; durable transactions remain the responsibility of the future backend adapter.
(= (rebuild-habit-aggregates! $observations $aggregates)
   (let $snapshot (build-habit-aggregates $observations)
      (habit-replace-aggregates! $aggregates $snapshot)))
