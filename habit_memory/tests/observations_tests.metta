!(import! &self ../perspectives)
!(import! &self ../observations)
!(bind! &config (new-space))
!(import! &config ../perspective_config)
!(bind! &observations (new-space))

!(test (store-habit-observation! &observations &config observation-1042 functional
   wikipedia-sentence-9182 (knife cutting) ((knife UsedFor cutting)))
   (Stored observation-1042))
!(test (get-habit-observation &observations observation-1042)
   ((Observation observation-1042 (functional) (wikipedia-sentence-9182)
      (knife cutting) ((knife UsedFor cutting)))))
!(test (collapse (match &observations (HabitObservation $id) $id)) (observation-1042))
!(test (collapse (match &observations (ObservedRelation observation-1042 $a $r $b) ($a $r $b)))
   ((knife UsedFor cutting)))

; Replays, reordered fields, repeated fields, and a new ID for the same source.
!(test (store-habit-observation! &observations &config observation-1042 functional
   wikipedia-sentence-9182 (knife cutting) ((knife UsedFor cutting))) (Duplicate observation-1042))
!(test (store-habit-observation! &observations &config replay functional
   wikipedia-sentence-9182 (cutting knife knife) ((knife UsedFor cutting) (knife UsedFor cutting)))
   (Duplicate observation-1042))
!(test (get-habit-observation &observations replay) ())
!(test (store-habit-observation! &observations &config observation-1042 functional
   other-source (knife cutting) ((knife UsedFor cutting))) (Conflict ObservationId observation-1042))
!(test (store-habit-observation! &observations &config conflicting functional
   wikipedia-sentence-9182 (knife cutting kitchen) ((knife UsedFor cutting)))
   (Conflict SourcePerspective observation-1042))
!(test (get-habit-observation &observations conflicting) ())

; Independent sources are separate evidence; the same source can have another perspective.
!(test (store-habit-observation! &observations &config independent functional
   wikipedia-sentence-9999 (knife cutting) ((knife UsedFor cutting))) (Stored independent))
!(test (store-habit-observation! &observations &config general-observation general
   wikipedia-sentence-9182 (knife kitchen) ()) (Stored general-observation))
!(test (store-habit-observation! &observations &config singleton descriptive
   source-single (knife) ()) (Stored singleton))

; Invalid input must leave the store unchanged.
!(test (store-habit-observation! &observations &config bad unknown
   source-bad (knife cutting) ()) (Invalid Perspective))
!(test (store-habit-observation! &observations &config bad functional
   source-bad () ()) (Invalid Concepts))
!(test (store-habit-observation! &observations &config bad functional
   source-bad (knife 123) ()) (Invalid Concepts))
!(test (store-habit-observation! &observations &config bad functional
   source-bad knife ()) (Invalid Concepts))
!(test (store-habit-observation! &observations &config () functional
   source-bad (knife cutting) ()) (Invalid Identity))
!(test (store-habit-observation! &observations &config bad functional
   () (knife cutting) ()) (Invalid Identity))
!(test (store-habit-observation! &observations &config bad functional
   source-bad (knife cutting) ((knife UsedFor missing))) (Invalid Relations))
!(test (store-habit-observation! &observations &config bad structural
   source-bad (knife cutting) ((knife UsedFor cutting))) (Invalid Relations))
!(test (store-habit-observation! &observations &config bad functional
   source-bad (knife cutting) ((knife Unknown cutting))) (Invalid Relations))
!(test (store-habit-observation! &observations &config bad functional
   source-bad (knife cutting) ((knife UsedFor))) (Invalid Relations))
!(test (store-habit-observation! &observations &config bad functional
   source-bad (knife cutting) (malformed)) (Invalid Relations))
!(test (store-habit-observation! &observations &config bad functional
   source-bad (knife cutting) malformed) (Invalid Relations))
!(test (get-habit-observation &observations bad) ())
!(test (collapse (match &observations (ObservationSource $id source-bad) $id)) ())
!(test (collapse (match &observations (HabitObservation $id) $id))
   (observation-1042 independent general-observation singleton))

; Deduplicate content within a newly stored record and retain relation direction.
!(test (store-habit-observation! &observations &config observation-reverse functional
   reverse-source (knife cutting knife)
   ((cutting UsedFor knife) (cutting UsedFor knife))) (Stored observation-reverse))
!(test (get-habit-observation &observations observation-reverse)
   ((Observation observation-reverse (functional) (reverse-source) (knife cutting) ((cutting UsedFor knife)))))
!(test (get-habit-observation &observations missing) ())

!(test (validate-habit-observation &config variable-perspective $p source
   (knife cutting) ()) (Invalid Perspective))
!(test (validate-habit-observation &config variable-concept functional source
   (knife $concept) ()) (Invalid Concepts))
!(test (store-habit-observation! &observations &config multiple functional source-multiple
   (knife cutting slicing) ((knife UsedFor cutting) (knife CapableOf slicing)))
   (Stored multiple))
!(test (store-habit-observation! &observations &config multiple-replay functional source-multiple
   (slicing cutting knife) ((knife CapableOf slicing) (knife UsedFor cutting)))
   (Duplicate multiple))
!(test (store-habit-observation! &observations &config direction-conflict functional reverse-source
   (knife cutting) ((knife UsedFor cutting)))
   (Conflict SourcePerspective observation-reverse))

; Store handles are independent and configuration changes are respected.
!(bind! &other-store (new-space))
!(bind! &custom-config (new-space))
!(add-atom &custom-config (Perspective procedural))
!(add-atom &custom-config (RelationPerspective UsedFor procedural))
!(test (store-habit-observation! &other-store &custom-config observation-1042 procedural
   wikipedia-sentence-9182 (knife cutting) ((knife UsedFor cutting)))
   (Stored observation-1042))
!(test (get-habit-observation &other-store observation-1042)
   ((Observation observation-1042 (procedural) (wikipedia-sentence-9182)
      (knife cutting) ((knife UsedFor cutting)))))
!(test (get-habit-observation &observations observation-1042)
   ((Observation observation-1042 (functional) (wikipedia-sentence-9182)
      (knife cutting) ((knife UsedFor cutting)))))
