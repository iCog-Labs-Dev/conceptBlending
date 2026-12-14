; Runnable checkpoint demonstration. Edit the selected event below, or import
; checkpoint_session from another entry point for programmatic selections.
!(import! &self perspectives)
!(import! &self observations)
!(import! &self aggregates)
!(import! &self selected_blends)
!(import! &self habit_memory)
!(import! &self retrieval)
!(import! &self "pathmap_storage.py")
!(import! &self pathmap_storage)
!(import! &self checkpoint_session)
!(bind! &config (new-space))
!(import! &config perspective_config)
!(bind! &observations (new-space))
!(bind! &aggregates (new-space))

(= (selected-execution) (sread (py-call (pathmap_storage.entry_execution))))
(= (selected-id) winner)
(= (selected-perspective) functional)
(= (selected-properties) (knife cutting))
(= (selected-relations) ((knife UsedFor cutting)))

!(println! (run-habit-checkpoint-session!
   (py-call (pathmap_storage.entry_checkpoint)) &observations &aggregates &config
   (selected-execution) (selected-id) (selected-perspective)
   (selected-properties) (selected-relations)))
