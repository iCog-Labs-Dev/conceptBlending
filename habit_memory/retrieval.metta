; Caller imports habit_memory.metta for shared strength formulas and weights.
; All reads target a caller-owned aggregate space; no backend-specific API.
(= (habit-retrieval-number $values)
   (if (== $values ()) 0 (index-atom $values 0)))
(= (habit-exact-concept-count $memory $p $concept)
   (habit-retrieval-number
      (collapse (match $memory (PerspectiveConceptCount $p $concept $n) $n))))
(= (habit-exact-pair-count $memory $p $left $right)
   (if (== $left $right)
       (habit-exact-concept-count $memory $p $left)
       (let ($a $b) (sort-atom ($left $right))
          (habit-retrieval-number
             (collapse (match $memory (PerspectivePairCount $p $a $b $n) $n))))))
(= (habit-pair-evidence-perspective $memory $p $left $right)
   (if (> (habit-exact-pair-count $memory $p $left $right) 0)
       $p
       general))

(= (get-habit-count $memory $perspective $left $right)
   (habit-exact-pair-count $memory
      (habit-pair-evidence-perspective $memory $perspective $left $right) $left $right))

; Relations are directed; an exact co-occurrence without a relation stays empty.
(= (get-habit-relations $memory $perspective $left $right)
   (let $p (habit-pair-evidence-perspective $memory $perspective $left $right)
      (sort-atom (unique-atom (collapse
         (match $memory (PerspectiveRelationCount $p $left $r $right $n) ($r $n)))))))

(= (habit-exact-strength $memory $p $left $right)
   (let* (($a (habit-exact-concept-count $memory $p $left))
          ($b (habit-exact-concept-count $memory $p $right))
          ($pair (habit-exact-pair-count $memory $p $left $right))
          ($total (habit-retrieval-number
             (collapse (match $memory (PerspectiveObservationCount $p $n) $n)))))
      (combine-weighted-habit-strengths
         (calculate-jaccard-strength $a $b $pair)
         (calculate-pmi-strength $a $b $pair $total)
         0.0 (habit-strength-jaccard-weight) (habit-strength-pmi-weight) 0.0)))

; Four-argument overload coexists with the legacy three-argument memory API.
(= (get-habit-strength $memory $perspective $left $right)
   (habit-exact-strength $memory
      (habit-pair-evidence-perspective $memory $perspective $left $right) $left $right))

(= (habit-exact-neighbor-names $memory $p $concept)
   (sort-atom (unique-atom (collapse (superpose
      ((match $memory (PerspectivePairCount $p $concept $right $n)
         (if (and (> $n 0) (!= $concept $right)) $right (empty)))
       (match $memory (PerspectivePairCount $p $left $concept $n)
         (if (and (> $n 0) (!= $concept $left)) $left (empty)))))))))

; Alphabetically sorted inputs plus stable insertion give deterministic ties.
(= (habit-insert-neighbor $neighbor ()) ($neighbor))
(= (habit-insert-neighbor (Neighbor $name $score)
      (cons (Neighbor $other $other-score) $remaining))
   (if (> $score $other-score)
       (cons-atom (Neighbor $name $score)
          (cons-atom (Neighbor $other $other-score) $remaining))
       (cons-atom (Neighbor $other $other-score)
          (habit-insert-neighbor (Neighbor $name $score) $remaining))))
(= (habit-rank-neighbors $memory $p $concept () $ranked) $ranked)
(= (habit-rank-neighbors $memory $p $concept (cons $name $remaining) $ranked)
   (habit-rank-neighbors $memory $p $concept $remaining
      (habit-insert-neighbor
         (Neighbor $name (habit-exact-strength $memory $p $concept $name)) $ranked)))
(= (habit-take-neighbors $limit $neighbors)
   (if (<= $limit 0) () (habit-take-positive-neighbors $limit $neighbors)))
(= (habit-take-positive-neighbors $limit ()) ())
(= (habit-take-positive-neighbors $limit (cons $head $tail))
   (cons-atom $head (habit-take-neighbors (- $limit 1) $tail)))

(= (get-habit-neighbors $memory $perspective $concept $limit)
   (if (<= $limit 0)
       ()
       (let* (($exact (habit-exact-neighbor-names $memory $perspective $concept))
              ($p (if (== $exact ()) general $perspective))
              ($names (if (== $exact ())
                         (habit-exact-neighbor-names $memory general $concept) $exact)))
          (habit-take-neighbors $limit
             (habit-rank-neighbors $memory $p $concept $names ())))))
