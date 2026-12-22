; Import perspectives.metta in the caller. All state lives in the supplied space.
; Source identifies one sentence, assertion, or blend execution, not a document.

(= (habit-observation-member? $item $items)
   (if (== (get-metatype $items) Expression)
       (habit-observation-member-list? $item $items)
       False))
(= (habit-observation-member-list? $item ()) False)
(= (habit-observation-member-list? $item (cons $head $tail))
   (if (== $item $head) True (habit-observation-member? $item $tail)))

(= (habit-observation-symbols? $items)
   (if (== (get-metatype $items) Expression)
       (habit-observation-symbol-list? $items)
       False))
(= (habit-observation-symbol-list? ()) True)
(= (habit-observation-symbol-list? (cons $head $tail))
   (if (== (get-metatype $head) Symbol)
       (habit-observation-symbols? $tail)
       False))

(= (habit-observation-relations-valid? $config $perspective $concepts $relations)
   (if (== (get-metatype $relations) Expression)
       (habit-observation-relation-list-valid? $config $perspective $concepts $relations)
       False))
(= (habit-observation-relation-list-valid? $config $perspective $concepts ()) True)
(= (habit-observation-relation-list-valid? $config $perspective $concepts
      (cons $relation $remaining))
   (if (habit-observation-relation-valid? $config $perspective $concepts $relation)
       (habit-observation-relations-valid? $config $perspective $concepts $remaining)
       False))
(= (habit-observation-relation-valid? $config $perspective $concepts $relation)
   (if (habit-observation-symbols? $relation)
       (if (== (size-atom $relation) 3)
           (and
              (habit-observation-member? (index-atom $relation 0) $concepts)
              (and
                 (habit-observation-member? (index-atom $relation 2) $concepts)
                 (habit-observation-member? $perspective
                    (habit-relation-perspectives $config (index-atom $relation 1)))))
           False)
       False))

(= (validate-habit-observation $config $id $perspective $source $concepts $relations)
   (if (and (== (get-metatype $id) Symbol) (== (get-metatype $source) Symbol))
       (if (and (== (get-metatype $perspective) Symbol)
                (habit-perspective-known? $config $perspective))
           (if (and (habit-observation-symbols? $concepts) (!= $concepts ()))
               (if (habit-observation-relations-valid? $config $perspective $concepts $relations)
                   Valid
                   (Invalid Relations))
               (Invalid Concepts))
           (Invalid Perspective))
       (Invalid Identity)))

(= (habit-observation-subset? () $right) True)
(= (habit-observation-subset? (cons $head $tail) $right)
   (if (habit-observation-member? $head $right)
       (habit-observation-subset? $tail $right)
       False))
(= (habit-observation-same-set? $left $right)
   (and (habit-observation-subset? $left $right)
        (habit-observation-subset? $right $left)))

; These are the storage boundary: only standard match/add-atom operations.
(= (get-habit-observation $store $id)
   (collapse
      (match $store (HabitObservation $id)
         (Observation $id
            (collapse (match $store (ObservationPerspective $id $p) $p))
            (collapse (match $store (ObservationSource $id $s) $s))
            (collapse (match $store (ObservedConcept $id $c) $c))
            (collapse (match $store (ObservedRelation $id $a $r $b) ($a $r $b)))))))

(= (habit-observation-matches? $store $id $perspective $source $concepts $relations)
   (and
      (== (collapse (match $store (ObservationPerspective $id $p) $p)) ($perspective))
      (and
         (== (collapse (match $store (ObservationSource $id $s) $s)) ($source))
         (and
            (habit-observation-same-set? $concepts
               (collapse (match $store (ObservedConcept $id $c) $c)))
            (habit-observation-same-set? $relations
               (collapse (match $store (ObservedRelation $id $a $r $b) ($a $r $b))))))))

(= (store-habit-observation! $store $config $id $perspective $source $concepts $relations)
   (let $validation
      (validate-habit-observation $config $id $perspective $source $concepts $relations)
      (if (== $validation Valid)
          (habit-store-validated! $store $id $perspective $source
             (unique-atom $concepts) (unique-atom $relations))
          $validation)))

(= (habit-store-validated! $store $id $perspective $source $concepts $relations)
   (if (== (get-habit-observation $store $id) ())
       (let $existing
          (collapse
             (match $store (ObservationSource $other $source)
                (match $store (ObservationPerspective $other $perspective) $other)))
          (if (== $existing ())
              (habit-write-observation! $store $id $perspective $source $concepts $relations)
              (habit-check-source-duplicate $store (index-atom $existing 0)
                 $perspective $source $concepts $relations)))
       (if (habit-observation-matches? $store $id $perspective $source $concepts $relations)
           (Duplicate $id)
           (Conflict ObservationId $id))))

(= (habit-check-source-duplicate $store $existing $perspective $source $concepts $relations)
   (if (habit-observation-matches? $store $existing $perspective $source $concepts $relations)
       (Duplicate $existing)
       (Conflict SourcePerspective $existing)))

(= (habit-write-concepts! $store $id ()) ())
(= (habit-write-concepts! $store $id (cons $concept $remaining))
   (let $written (add-atom $store (ObservedConcept $id $concept))
      (habit-write-concepts! $store $id $remaining)))
(= (habit-write-relations! $store $id ()) ())
(= (habit-write-relations! $store $id (cons ($left $relation $right) $remaining))
   (let $written (add-atom $store (ObservedRelation $id $left $relation $right))
      (habit-write-relations! $store $id $remaining)))
(= (habit-write-observation! $store $id $perspective $source $concepts $relations)
   (let* (($p (add-atom $store (ObservationPerspective $id $perspective)))
          ($s (add-atom $store (ObservationSource $id $source)))
          ($c (habit-write-concepts! $store $id $concepts))
          ($r (habit-write-relations! $store $id $relations))
          ($marker (add-atom $store (HabitObservation $id))))
      (Stored $id)))
