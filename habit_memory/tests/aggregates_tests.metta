!(import! &self ../perspectives)
!(import! &self ../observations)
!(import! &self ../aggregates)
!(bind! &config (new-space))
!(import! &config ../perspective_config)
!(bind! &observations (new-space))
!(bind! &aggregates (new-space))

!(test (build-habit-aggregates &observations) (HabitAggregates ()))
!(test (rebuild-habit-aggregates! &observations &aggregates) (AggregatesRebuilt 0))
!(store-habit-observation! &observations &config obs-a functional sentence-a
   (knife cutting kitchen knife) ((knife UsedFor cutting) (knife UsedFor cutting)))
!(store-habit-observation! &observations &config obs-b functional sentence-b
   (cutting knife) ((knife UsedFor cutting)))
!(store-habit-observation! &observations &config obs-c general sentence-c (knife cutting) ())
!(store-habit-observation! &observations &config obs-d descriptive sentence-d (knife) ())
!(test (rebuild-habit-aggregates! &observations &aggregates) (AggregatesRebuilt 14))
!(test (collapse (match &aggregates (PerspectiveObservationCount functional $n) $n)) (2))
!(test (collapse (match &aggregates (PerspectiveConceptCount functional knife $n) $n)) (2))
!(test (collapse (match &aggregates (PerspectiveConceptCount functional kitchen $n) $n)) (1))
!(test (collapse (match &aggregates (PerspectivePairCount functional cutting knife $n) $n)) (2))
!(test (collapse (match &aggregates (PerspectivePairCount functional kitchen knife $n) $n)) (1))
!(test (collapse (match &aggregates (PerspectivePairCount functional cutting kitchen $n) $n)) (1))
!(test (collapse (match &aggregates (PerspectivePairCount functional knife cutting $n) $n)) ())
!(test (collapse (match &aggregates (PerspectiveRelationCount functional knife UsedFor cutting $n) $n)) (2))
!(test (collapse (match &aggregates (PerspectiveRelationCount functional cutting UsedFor knife $n) $n)) ())
!(test (collapse (match &aggregates (PerspectivePairCount general cutting knife $n) $n)) (1))
!(test (collapse (match &aggregates (PerspectiveObservationCount general $n) $n)) (1))
!(test (collapse (match &aggregates (PerspectiveConceptCount descriptive knife $n) $n)) (1))
!(test (collapse (match &aggregates (PerspectivePairCount descriptive $a $b $n) ($a $b $n))) ())
!(test (collapse (match &aggregates (PerspectivePairCount $p $a $a $n) ($p $a $n))) ())

; Replays and rebuilds do not inflate counts; unrelated facts survive.
!(test (store-habit-observation! &observations &config replay functional sentence-a
   (kitchen knife cutting) ((knife UsedFor cutting))) (Duplicate obs-a))
!(add-atom &aggregates (KeepMe untouched))
!(test (rebuild-habit-aggregates! &observations &aggregates) (AggregatesRebuilt 14))
!(test (collapse (match &aggregates (PerspectiveObservationCount functional $n) $n)) (2))
!(test (collapse (match &aggregates (KeepMe $value) $value)) (untouched))

; Independent evidence increases counts. Directed relation reversal stays separate.
!(store-habit-observation! &observations &config obs-e functional sentence-e
   (knife cutting) ((cutting UsedFor knife)))
!(test (rebuild-habit-aggregates! &observations &aggregates) (AggregatesRebuilt 15))
!(test (collapse (match &aggregates (PerspectiveObservationCount functional $n) $n)) (3))
!(test (collapse (match &aggregates (PerspectivePairCount functional cutting knife $n) $n)) (3))
!(test (collapse (match &aggregates (PerspectiveRelationCount functional knife UsedFor cutting $n) $n)) (2))
!(test (collapse (match &aggregates (PerspectiveRelationCount functional cutting UsedFor knife $n) $n)) (1))

; Replacement removes stale statistics, including a perspective no longer present.
!(bind! &empty-observations (new-space))
!(test (rebuild-habit-aggregates! &empty-observations &aggregates) (AggregatesRebuilt 0))
!(test (habit-stored-aggregate-facts &aggregates) ())
!(test (collapse (match &aggregates (KeepMe $value) $value)) (untouched))
!(test (size-atom (collapse (match &observations (HabitObservation $id) $id))) 5)

; Observation and aggregate layers may share a space without deleting evidence.
!(test (rebuild-habit-aggregates! &observations &observations) (AggregatesRebuilt 15))
!(test (rebuild-habit-aggregates! &observations &observations) (AggregatesRebuilt 15))
!(test (size-atom (collapse (match &observations (HabitObservation $id) $id))) 5)
!(test (collapse (match &observations (PerspectiveObservationCount functional $n) $n)) (3))

; Pure snapshot, self-relations, and uncommitted facts.
!(bind! &single (new-space))
!(store-habit-observation! &single &config self-observation functional self-source
   (knife) ((knife UsedFor knife)))
!(add-atom &single (ObservationPerspective unfinished functional))
!(add-atom &single (ObservedConcept unfinished cutting))
!(test (build-habit-aggregates &single)
   (HabitAggregates
      ((PerspectiveObservationCount functional 1)
       (PerspectiveConceptCount functional knife 1)
       (PerspectiveRelationCount functional knife UsedFor knife 1))))
!(test (habit-stored-aggregate-facts &single) ())

!(bind! &multi (new-space))
!(store-habit-observation! &multi &config multi-observation functional multi-source
   (knife cutting) ((knife UsedFor cutting) (knife CapableOf cutting)))
!(test (rebuild-habit-aggregates! &multi &multi) (AggregatesRebuilt 6))
!(test (collapse (match &multi (PerspectivePairCount functional cutting knife $n) $n)) (1))
!(test (collapse (match &multi (PerspectiveRelationCount functional knife $r cutting $n) ($r $n)))
   ((UsedFor 1) (CapableOf 1)))

; End-to-end: import binary assertions, replay, then rebuild.
!(import! &self ../concept_import)
!(bind! &kb (new-space))
!(add-atom &kb (UsedFor knife cutting))
!(add-atom &kb (PartOf blade knife))
!(bind! &imported (new-space))
!(bind! &imported-stats (new-space))
!(let $import (import-concept-atomspace! &imported &config &kb &kb fixture)
   (test (rebuild-habit-aggregates! &imported &imported-stats) (AggregatesRebuilt 10)))
!(test (collapse (match &imported-stats (PerspectivePairCount functional cutting knife $n) $n)) (1))
!(test (collapse (match &imported-stats (PerspectivePairCount structural blade knife $n) $n)) (1))
!(let $replay (import-concept-atomspace! &imported &config &kb &kb fixture)
   (test (rebuild-habit-aggregates! &imported &imported-stats) (AggregatesRebuilt 10)))
!(test (collapse (match &imported-stats (PerspectiveObservationCount functional $n) $n)) (1))
