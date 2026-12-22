; Caller loads observation, aggregate, selected-blend and PathMap modules once.
(= (habit-checkpoint-start! $path $observations $aggregates)
   (if (== (sread (py-call (pathmap_storage.checkpoint_exists $path))) Present)
       (load-habit-pathmap! $path $observations $aggregates)
       (PathMapCheckpointNew)))
(= (run-habit-checkpoint-session! $path $observations $aggregates $config
      $execution $selection $perspective $properties $relations)
   (let $start (habit-checkpoint-start! $path $observations $aggregates)
      (if (or (== $start (PathMapCheckpointLoaded)) (== $start (PathMapCheckpointNew)))
          (let* (($update (record-selected-blend! $observations $aggregates $config
                           $execution $selection $perspective $properties $relations))
                 ($status (index-atom $update 1)))
             (if (habit-selection-accepted? $status)
                 (let $saved (save-habit-pathmap! $path $observations $aggregates)
                    (HabitCheckpointSession $start $update $saved))
                 (HabitCheckpointSession $start $update (CheckpointNotSaved))))
          (HabitCheckpointSession $start (CheckpointNotSaved)))))
