; Caller imports perspectives and observations. Alias edges point to the
; preferred canonical target; ambiguous targets/cycles are reported, not guessed.
(= (habit-canonical-concept $vocabulary $concept)
   (habit-resolve-concept $vocabulary $concept ()))
(= (habit-resolve-concept $vocabulary $concept $visited)
   (if (== (get-metatype $concept) Symbol)
       (if (habit-observation-member? $concept $visited)
           (Unresolved AliasCycle $concept)
           (let $targets (unique-atom
              (collapse (superpose
                 ((match $vocabulary (FormOf $concept $target) $target)
                  (match $vocabulary (Synonym $concept $target) $target)))))
              (if (== $targets ())
                  (if (habit-vocabulary-concept? $vocabulary $concept)
                      (Canonical $concept)
                      (Unresolved UnknownConcept $concept))
                  (if (== (size-atom $targets) 1)
                      (habit-resolve-concept $vocabulary (index-atom $targets 0)
                         (cons-atom $concept $visited))
                      (Unresolved AmbiguousAlias $concept)))))
       (Unresolved InvalidConcept $concept)))

(= (habit-vocabulary-concept? $vocabulary $concept)
   (!= (collapse (superpose
      ((match $vocabulary (Concept $concept) True)
       (match $vocabulary (Property $concept) True)
       (match $vocabulary ($relation $concept $right) True)
       (match $vocabulary ($relation $left $concept) True)))) ()))

; Stable source keys include the dataset and original assertion, before aliases.
; Namespace and assertion symbols must not contain the reserved separator '|'.
(= (habit-assertion-source $namespace $relation $left $right)
   (atom_concat $namespace
      (atom_concat | (atom_concat $relation
         (atom_concat | (atom_concat $left (atom_concat | $right)))))))

(= (habit-source-key-parts-valid? ()) True)
(= (habit-source-key-parts-valid? (cons $part $remaining))
   (if (== (get-metatype $part) Symbol)
       (if (habit-observation-member? | (atom_chars $part))
           False
           (habit-source-key-parts-valid? $remaining))
       False))

(= (import-habit-assertion! $store $config $vocabulary $namespace $relation $left $right)
   (if (and (habit-observation-symbols? ($namespace $relation $left $right))
            (habit-source-key-parts-valid? ($namespace $relation $left $right)))
       (let $perspectives (unique-atom (habit-relation-perspectives $config $relation))
          (if (== $perspectives ())
              (Skipped UnmappedRelation $relation)
              (let* (($a (habit-canonical-concept $vocabulary $left))
                     ($b (habit-canonical-concept $vocabulary $right)))
                 (habit-import-resolved! $store $config $namespace $relation $left $right
                    $a $b $perspectives))))
       (Skipped InvalidAssertion)))

(= (habit-import-resolved! $store $config $namespace $relation $left $right
      $a $b $perspectives)
   (if (and (== (index-atom $a 0) Canonical) (== (index-atom $b 0) Canonical))
       (habit-import-perspectives! $store $config
          (habit-assertion-source $namespace $relation $left $right)
          $relation (index-atom $a 1) (index-atom $b 1) $perspectives)
       (Skipped UnresolvedConcepts $a $b)))

(= (habit-import-perspectives! $store $config $source $relation $left $right ()) ())
(= (habit-import-perspectives! $store $config $source $relation $left $right
      (cons $perspective $remaining))
   (let $result
      (store-habit-observation! $store $config
         (atom_concat observation| (atom_concat $source (atom_concat | $perspective)))
         $perspective $source ($left $right) (($left $relation $right)))
      (cons-atom $result
         (habit-import-perspectives! $store $config $source $relation $left $right $remaining))))

; Enumerate only configured relation types: metadata and lexical edges are not
; evidence observations. Explicit single-assertion imports report unmapped types.
(= (import-concept-atomspace! $store $config $vocabulary $assertions $namespace)
   (habit-import-assertion-list! $store $config $vocabulary $namespace
      (unique-atom
         (collapse
            (match $config (RelationPerspective $relation $perspective)
               (match $assertions ($relation $left $right) ($relation $left $right)))))))
(= (habit-import-assertion-list! $store $config $vocabulary $namespace ()) ())
(= (habit-import-assertion-list! $store $config $vocabulary $namespace
      (cons ($relation $left $right) $remaining))
   (let $result
      (import-habit-assertion! $store $config $vocabulary $namespace $relation $left $right)
      (cons-atom $result
         (habit-import-assertion-list! $store $config $vocabulary $namespace $remaining))))
