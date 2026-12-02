!(import! &self a_quantale_theoretic_approach/core_representation/v_enriched)

; Shape emitted by hom_extraction.serialization.category_to_metta.
(= (ExtractedBirdCategory)
   (VCategory BirdFunctions
      (functional_world physical_world)
      (has_wings flies)
      ((flies flies (Q (functional_world physical_world) 1.0))
       (has_wings has_wings (Q (functional_world physical_world) 1.0))
       (has_wings flies (Q (functional_world physical_world) 0.75)))))

!(ve-vcategory-valid (ExtractedBirdCategory))
