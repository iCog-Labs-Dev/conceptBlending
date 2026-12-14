"""Small, deterministic English sentence extractor; no network or model calls."""
import hashlib
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from a_quantale_theoretic_approach.core_representation.sexpr import parse_s_expr, flatten_sexpr

SAFE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_-]*$")
CUES = {"is used for": "UsedFor", "are used for": "UsedFor",
        "is part of": "PartOf", "are part of": "PartOf",
        "is a": "IsA", "is an": "IsA", "are": "IsA"}


def extract(path, vocabulary, configuration):
    facts = parse_s_expr(str(vocabulary))[0]
    config = parse_s_expr(str(configuration))[0]
    names, aliases = set(), {}
    for fact in facts:
        if not isinstance(fact, list):
            continue
        if len(fact) == 2 and fact[0] in ("Concept", "Property"):
            names.add(fact[1])
        if len(fact) == 3 and all(isinstance(x, str) and SAFE.fullmatch(x) for x in fact):
            names.update(fact[1:])
            if fact[0] in ("Synonym", "FormOf"):
                aliases.setdefault(fact[1], set()).add(fact[2])
    names = {n for n in names if isinstance(n, str) and SAFE.fullmatch(n)}
    perspectives = {f[1] for f in config if len(f) == 2 and f[0] == "Perspective"}
    mappings = {}
    for f in config:
        if len(f) == 3 and f[0] == "RelationPerspective" and f[2] in perspectives:
            mappings.setdefault(f[1], set()).add(f[2])

    def canonical(name):
        visited = set()
        while name in aliases:
            if name in visited or len(aliases[name]) != 1:
                return None
            visited.add(name)
            name = next(iter(aliases[name]))
        return name

    drafts, skipped = [], []
    for unit in json.loads(Path(str(path)).read_text()):
        url, text = unit["url"], unit["text"]
        if not re.fullmatch(r"https://en\.wikipedia\.org/wiki/[^\s]+", url):
            raise ValueError("expected an English Wikipedia article URL")
        tokens = list(re.finditer(r"[a-z]+", text.lower()))
        words = [t.group() for t in tokens]
        mentions, i = [], 0
        terms = sorted(names, key=lambda n: (-len(n.split("_")), n))
        while i < len(words):
            found = next((n for n in terms if words[i:i+len(n.split('_'))] == n.lower().split('_')), None)
            if found:
                end = i + len(found.split('_'))
                value = canonical(found)
                if value:
                    mentions.append((tokens[i].start(), tokens[end-1].end(), value))
                else:
                    skipped.append(["UnresolvedMention", found])
                i = end
            else:
                i += 1
        groups = {}
        # Conservative MVP: no typed assertions for negated, modal, or quoted text.
        uncertain = re.search(r"\b(not|never|no|may|might|could|would|if)\b|[\"?]", text.lower())
        if not uncertain:
            for left, right in zip(mentions, mentions[1:]):
                cue = " ".join(text[left[1]:right[0]].lower().split())
                relation = CUES.get(cue)
                for p in sorted(mappings.get(relation, ())):
                    groups.setdefault(p, set()).add((left[2], relation, right[2]))
        concepts = sorted({m[2] for m in mentions})
        if not groups and len(concepts) >= 2 and "general" in perspectives:
            groups["general"] = set()
        if not groups:
            skipped.append(["InsufficientEvidence", url])
        # Content-addressed source: same URL/revision/sentence/text replays exactly.
        identity = json.dumps([url, unit.get("revision", ""), unit["sentence_id"], text], ensure_ascii=True)
        source = "wikipedia-" + hashlib.sha256(identity.encode()).hexdigest()
        for p, relations in sorted(groups.items()):
            observed = sorted({x for a, _, b in relations for x in (a, b)}) if relations else concepts
            drafts.append(["WikipediaDraft", source + "-" + p, p, source, observed,
                           [list(r) for r in sorted(relations)], json.dumps(url), json.dumps(text)])
    return flatten_sexpr(["WikipediaExtraction", drafts, skipped])
