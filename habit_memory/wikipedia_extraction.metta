; Caller loads observations, perspectives, and wikipedia_extraction.py once.
(= (import-wikipedia-sample! $store $config $vocabulary $path)
   (let $extraction
      (sread (py-call (wikipedia_extraction.extract $path
         (repr (collapse (get-atoms $vocabulary))) (repr (collapse (get-atoms $config))))))
      (WikipediaImportResult
         (habit-import-wikipedia-drafts! $store $config (index-atom $extraction 1))
         (index-atom $extraction 2))))
(= (habit-import-wikipedia-drafts! $store $config ()) ())
(= (habit-import-wikipedia-drafts! $store $config
      (cons (WikipediaDraft $id $p $source $concepts $relations $url $text) $remaining))
   (let* (($result (store-habit-observation! $store $config $id $p $source $concepts $relations))
          ($reference (if (or (== (index-atom $result 0) Stored) (== (index-atom $result 0) Duplicate))
             (if (== (collapse (match $store (WikipediaSource $source $url $text) True)) ())
                 (add-atom $store (WikipediaSource $source $url $text)) True) False)))
      (cons-atom $result (habit-import-wikipedia-drafts! $store $config $remaining))))
