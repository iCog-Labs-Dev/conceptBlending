; Configuration is explicit so these operations do not depend on a storage backend.
(= (habit-perspectives $config)
   (collapse (match $config (Perspective $perspective) $perspective)))

(= (habit-perspective-known? $config $perspective)
   (if (== (collapse (match $config (Perspective $perspective) True)) ())
       False
       True))

; Return only declared perspectives; unknown relations return (). Multiple
; mappings are allowed, so callers can emit separate perspective observations.
(= (habit-relation-perspectives $config $relation)
   (habit-valid-perspectives $config
      (collapse
         (match $config (RelationPerspective $relation $perspective)
            $perspective))))

(= (habit-valid-perspectives $config ()) ())
(= (habit-valid-perspectives $config (cons $perspective $remaining))
   (if (habit-perspective-known? $config $perspective)
       (cons-atom $perspective (habit-valid-perspectives $config $remaining))
       (habit-valid-perspectives $config $remaining)))
