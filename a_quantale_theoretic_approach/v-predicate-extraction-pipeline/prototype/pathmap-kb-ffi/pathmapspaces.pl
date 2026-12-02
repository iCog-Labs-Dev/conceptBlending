pathmap_text(Value, Text) :-
    ( string(Value) -> Text = Value
    ; atom(Value) -> atom_string(Value, Text)
    ; number(Value) -> number_string(Value, Text)
    ; throw(error(type_error(pathmap_text, Value), _))
    ).

pathmap_request(Fields, Request) :-
    maplist(pathmap_text, Fields, TextFields),
    atomics_to_string(TextFields, "\t", Request).

pathmap_response(Response, _) :-
    sub_string(Response, 0, 5, _, "ERR: "), !,
    sub_string(Response, 5, _, 0, Message),
    throw(error(pathmap_kb_error(Message), _)).
pathmap_response(Response, Result) :-
    sread(Response, Result).

pathmap_typed(Command, Fields, Result) :-
    pathmap_request(Fields, Request),
    ( pathmap_kb_typed(Command, Request, Result)
    -> true
    ;  throw(error(pathmap_kb_error("typed query failed"), _))
    ).

pathmap_typed_limited(Command, Fields, Limit, Result) :-
    pathmap_request(Fields, Request),
    ( pathmap_kb_typed_limited(Command, Request, Limit, Result)
    -> true
    ;  throw(error(pathmap_kb_error("bounded typed query failed"), _))
    ).

'pathmap-open!'(Handle, Root, Result) :-
    pathmap_request([Handle, Root], Request),
    pathmap_kb("open", Request, Response),
    pathmap_response(Response, Result).

'pathmap-open-cached!'(Handle, Root, Capacity, Result) :-
    pathmap_request([Handle, Root, Capacity], Request),
    pathmap_kb("open-capacity", Request, Response),
    pathmap_response(Response, Result).

'pathmap-open-overlay!'(Handle, Root, Overlay, Capacity, Result) :-
    pathmap_request([Handle, Root, Overlay, Capacity], Request),
    pathmap_kb("open-overlay", Request, Response),
    pathmap_response(Response, Result).

'pathmap-open-snapshot!'(Handle, Repository, Capacity, Result) :-
    pathmap_request([Handle, Repository, Capacity], Request),
    pathmap_kb("open-snapshot", Request, Response),
    pathmap_response(Response, Result).

'pathmap-open-snapshot-overlay!'(Handle, Repository, Overlay, Capacity, Result) :-
    pathmap_request([Handle, Repository, Overlay, Capacity], Request),
    pathmap_kb("open-snapshot-overlay", Request, Response),
    pathmap_response(Response, Result).

'pathmap-switch-snapshot!'(Handle, Generation, Result) :-
    pathmap_request([Handle, Generation], Request),
    pathmap_kb("snapshot-switch", Request, Response),
    pathmap_response(Response, Result).

'pathmap-overlay-apply!'(Handle, ActionJson, Result) :-
    pathmap_request([Handle, ActionJson], Request),
    pathmap_kb("overlay-apply", Request, Response),
    pathmap_response(Response, Result).

'pathmap-overlay-clear!'(Handle, Result) :-
    pathmap_request([Handle], Request),
    pathmap_kb("overlay-clear", Request, Response),
    pathmap_response(Response, Result).

'pathmap-cache-stats'(Handle, Result) :-
    pathmap_request([Handle], Request),
    pathmap_kb("cache-stats", Request, Response),
    pathmap_response(Response, Result).

'pathmap-close!'(Handle, Result) :-
    pathmap_request([Handle], Request),
    pathmap_kb("close", Request, Response),
    pathmap_response(Response, Result).

'pathmap-query-algebra'(Handle, Perspective, Concept, Family, Result) :-
    pathmap_typed("query-algebra", [Handle, Perspective, Concept, Family], Result).

'pathmap-query-properties'(Handle, Perspective, Concept, Result) :-
    pathmap_typed("query-properties", [Handle, Perspective, Concept], Result).

'pathmap-query-worlds'(Handle, Perspective, Concept, Property, Result) :-
    pathmap_typed("query-worlds", [Handle, Perspective, Concept, Property], Result).

'pathmap-query-property-name'(Handle, Perspective, Property, Result) :-
    pathmap_typed("query-property-name", [Handle, Perspective, Property], Result).

'pathmap-query-perspective-relations'(Handle, Perspective, Family, Result) :-
    pathmap_typed("query-perspective-relations", [Handle, Perspective, Family], Result).

'pathmap-build-specification'(Handle, Perspective, Concept, Result) :-
    pathmap_typed("build-specification", [Handle, Perspective, Concept], Result).

'pathmap-query-algebra-limited'(Handle, Perspective, Concept, Family, Limit, Result) :-
    pathmap_typed_limited("query-algebra", [Handle, Perspective, Concept, Family], Limit, Result).

'pathmap-query-properties-limited'(Handle, Perspective, Concept, Limit, Result) :-
    pathmap_typed_limited("query-properties", [Handle, Perspective, Concept], Limit, Result).

'pathmap-query-worlds-limited'(Handle, Perspective, Concept, Property, Limit, Result) :-
    pathmap_typed_limited("query-worlds", [Handle, Perspective, Concept, Property], Limit, Result).

'pathmap-query-property-name-limited'(Handle, Perspective, Property, Limit, Result) :-
    pathmap_typed_limited("query-property-name", [Handle, Perspective, Property], Limit, Result).

'pathmap-query-perspective-relations-limited'(Handle, Perspective, Family, Limit, Result) :-
    pathmap_typed_limited("query-perspective-relations", [Handle, Perspective, Family], Limit, Result).

'pathmap-build-specification-limited'(Handle, Perspective, Concept, Limit, Result) :-
    pathmap_typed_limited("build-specification", [Handle, Perspective, Concept], Limit, Result).

'pathmap-query-algebra-detailed'(Handle, Perspective, Concept, Family, Result) :-
    pathmap_typed("query-algebra-detailed", [Handle, Perspective, Concept, Family], Result).

'pathmap-query-properties-detailed'(Handle, Perspective, Concept, Result) :-
    pathmap_typed("query-properties-detailed", [Handle, Perspective, Concept], Result).

'pathmap-query-worlds-detailed'(Handle, Perspective, Concept, Property, Result) :-
    pathmap_typed("query-worlds-detailed", [Handle, Perspective, Concept, Property], Result).

'pathmap-query-property-name-detailed'(Handle, Perspective, Property, Result) :-
    pathmap_typed("query-property-name-detailed", [Handle, Perspective, Property], Result).

'pathmap-query-perspective-relations-detailed'(Handle, Perspective, Family, Result) :-
    pathmap_typed("query-perspective-relations-detailed", [Handle, Perspective, Family], Result).

'pathmap-build-specification-detailed'(Handle, Perspective, Concept, Result) :-
    pathmap_typed("build-specification-detailed", [Handle, Perspective, Concept], Result).

% Filter fields use * (or any) as a wildcard. Source matches the canonical provenance source;
% origin matches asserted/inferred/generated/session/corrected; evaluation applies to world rows.
'pathmap-query-algebra-filtered'(Handle, Perspective, Concept, Family, Source, Origin, Evaluation, Result) :-
    pathmap_typed("query-algebra-filtered", [Handle, Perspective, Concept, Family, Source, Origin, Evaluation], Result).

'pathmap-query-properties-filtered'(Handle, Perspective, Concept, Source, Origin, Evaluation, Result) :-
    pathmap_typed("query-properties-filtered", [Handle, Perspective, Concept, Source, Origin, Evaluation], Result).

'pathmap-query-worlds-filtered'(Handle, Perspective, Concept, Property, Source, Origin, Evaluation, Result) :-
    pathmap_typed("query-worlds-filtered", [Handle, Perspective, Concept, Property, Source, Origin, Evaluation], Result).

'pathmap-query-property-name-filtered'(Handle, Perspective, Property, Source, Origin, Evaluation, Result) :-
    pathmap_typed("query-property-name-filtered", [Handle, Perspective, Property, Source, Origin, Evaluation], Result).

'pathmap-query-perspective-relations-filtered'(Handle, Perspective, Family, Source, Origin, Evaluation, Result) :-
    pathmap_typed("query-perspective-relations-filtered", [Handle, Perspective, Family, Source, Origin, Evaluation], Result).

'pathmap-build-specification-filtered'(Handle, Perspective, Concept, Source, Origin, Evaluation, Result) :-
    pathmap_typed("build-specification-filtered", [Handle, Perspective, Concept, Source, Origin, Evaluation], Result).

:- library('pathmap_kb_ffi', 'pathmaplib.so', Library),
   ( exists_file(Library)
   -> use_foreign_library(Library)
   ;  throw(error(existence_error(file, Library), _))
   ).
