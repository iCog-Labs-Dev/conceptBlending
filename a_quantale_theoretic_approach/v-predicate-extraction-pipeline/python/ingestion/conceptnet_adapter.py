"""ConceptNet 5th knowledge source adapter producing canonical v-predicate/1 records."""

from __future__ import annotations

import gzip
import json
import logging
from pathlib import Path
import re
from typing import Any, Iterable, Iterator, Optional, Set, Tuple, Union
import zlib

from .acquisition import (
    ProvenanceType,
    SourceArtifact,
)
from .base_adapter import BaseSourceAdapter
from v_predicate_contract import (
    FactOrigin,
    FactRecord,
    Perspective,
    PredicateFact,
    PropertyFact,
    Provenance,
    SortFact,
    TruthValue,
    stable_evidence_id,
)

logger = logging.getLogger(__name__)

PIPELINE_ROOT = Path(__file__).resolve().parents[2]
_SYMBOL_CLEANER = re.compile(r"[^A-Za-z0-9_]")


def _sanitize_symbol(raw: str) -> str:
    """Normalize raw concept labels or relation names into canonical MeTTa symbols."""
    cleaned = raw.strip()
    if cleaned.startswith("/c/"):
        # Strip language prefix e.g. /c/en/
        parts = cleaned.split("/")
        if len(parts) > 3:
            cleaned = parts[3]
        elif len(parts) == 3:
            cleaned = parts[2]
        else:
            cleaned = cleaned.lstrip("/c/")
    elif cleaned.startswith("/r/"):
        cleaned = cleaned[len("/r/"):]

    # Remove trailing language or POS tags like /n, /v
    if "/" in cleaned:
        cleaned = cleaned.split("/")[0]

    # Replace spaces and hyphens with underscores
    cleaned = cleaned.replace(" ", "_").replace("-", "_")
    cleaned = _SYMBOL_CLEANER.sub("", cleaned).lower().strip("_")

    if not cleaned:
        cleaned = "unknown"
    if cleaned[0].isdigit():
        cleaned = f"n_{cleaned}"
    return cleaned


def _extract_language(concept_uri: str) -> Optional[str]:
    """Extract language code from ConceptNet concept URI (e.g. '/c/en/dog' -> 'en')."""
    if concept_uri.startswith("/c/"):
        parts = concept_uri.split("/")
        if len(parts) > 2 and parts[2]:
            return parts[2].lower()
    return None


def _check_language(concept_uri: str, allowed_languages: Set[str]) -> bool:
    """Check if concept matches allowed languages. Fixture bare concepts match by default."""
    lang = _extract_language(concept_uri)
    if lang is not None:
        return lang in allowed_languages
    return True


class ConceptNetAdapter(BaseSourceAdapter):
    """Adapter for ConceptNet commonsense assertions under the v-predicate/1 contract."""

    def __init__(
        self,
        fixture_path: Optional[Path] = None,
        cache_dir: Optional[Path] = None,
        languages: Optional[Set[str]] = None,
        relations: Optional[Set[str]] = None,
        concepts: Optional[Set[str]] = None,
        source_uri: Optional[str] = None,
        expected_sha256: Optional[str] = None,
    ) -> None:
        self.fixture_path = (
            fixture_path.resolve()
            if fixture_path
            else (PIPELINE_ROOT / "fixtures" / "conceptnet_sub.json").resolve()
        )
        self.cache_dir = (
            cache_dir.resolve()
            if cache_dir
            else (PIPELINE_ROOT / "data" / "cache" / "conceptnet").resolve()
        )
        self.languages = set(languages) if languages is not None else {"en"}
        self.relations = set(relations) if relations is not None else None
        self.concepts = set(concepts) if concepts is not None else None

        self.source_name = "conceptnet"
        self.version = "5.7.0"
        self.license = "CC-BY-SA-4.0"
        self.transformation = "conceptnet_adapter_v1"
        self.source_uri = source_uri or "https://s3.amazonaws.com/conceptnet/downloads/2019/edges/conceptnet-assertions-5.7.0.csv.gz"
        self.expected_sha256 = expected_sha256
        self.target_filename = "conceptnet-assertions-5.7.0.csv.gz"

    def fetch_artifact(
        self,
        download: bool = False,
        cache_dir: Optional[Path] = None,
        force_refresh: bool = False,
    ) -> SourceArtifact:
        """Acquire ConceptNet assertion dataset using the unified acquisition engine."""
        cache = cache_dir.resolve() if cache_dir else self.cache_dir
        cache.mkdir(parents=True, exist_ok=True)

        artifact = self.acquisition_engine.acquire(
            source_key="conceptnet",
            source_uri=self.source_uri,
            target_filename=self.target_filename,
            cache_dir=cache,
            download=download,
            force_refresh=force_refresh,
            fixture_path=self.fixture_path,
            expected_sha256=self.expected_sha256,
            version=self.version,
            license_str=self.license,
        )
        self.last_artifact = artifact
        self.version = artifact.source_version
        return artifact

    def fetch(self, download: bool = False, cache_dir: Optional[Path] = None) -> Path:
        """Locate or retrieve raw ConceptNet file path (backward compatible wrapper)."""
        return self.fetch_artifact(download=download, cache_dir=cache_dir).local_path

    @staticmethod
    def _parse_edge_weight(meta_raw: Any) -> float:
        """Parse ConceptNet edge metadata JSON/scalar into a numeric weight."""
        if isinstance(meta_raw, (int, float)) and not isinstance(meta_raw, bool):
            return float(meta_raw)
        if not meta_raw:
            return 1.0
        try:
            meta = json.loads(meta_raw)
            if isinstance(meta, dict):
                return float(meta.get("weight", 1.0))
            if isinstance(meta, (int, float)) and not isinstance(meta, bool):
                return float(meta)
        except Exception:
            try:
                return float(meta_raw)
            except Exception:
                return 1.0
        return 1.0

    @staticmethod
    def _iter_tsv_raw_lines(lines: Iterable[str]) -> Iterator[Tuple[str, str, str, str]]:
        """Yield raw (rel_raw, start_raw, end_raw, meta_raw) fields from TSV assertion lines."""
        for line in lines:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split("\t")
            if len(parts) < 4:
                continue
            meta_raw = parts[4] if len(parts) > 4 else "{}"
            yield parts[1], parts[2], parts[3], meta_raw

    def _stream_raw_lines(
        self, source_file: Path
    ) -> Iterator[Tuple[str, str, str, Union[str, float]]]:
        """Stream raw (rel_raw, start_raw, end_raw, meta_raw_or_weight) lazily without eager JSON parsing."""
        if str(source_file).endswith(".gz"):
            try:
                with gzip.open(source_file, "rt", encoding="utf-8", errors="replace") as f:
                    yield from self._iter_tsv_raw_lines(f)
            except (gzip.BadGzipFile, EOFError, zlib.error) as err:
                logger.error("Corrupted compressed ConceptNet archive at %s: %s", source_file, err)
                raise ValueError(f"Corrupted compressed ConceptNet archive at {source_file}: {err}") from err
        elif str(source_file).endswith(".json"):
            with open(source_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            edges = data.get("edges", [])
            for edge in edges:
                rel_raw = edge.get("relation", "")
                start_raw = edge.get("start", "")
                end_raw = edge.get("end", "")
                weight = float(edge.get("weight", 1.0))
                yield rel_raw, start_raw, end_raw, weight
        else:
            with open(source_file, "r", encoding="utf-8", errors="replace") as f:
                yield from self._iter_tsv_raw_lines(f)

    def _stream_raw_entries(self, source_file: Path) -> Iterator[Tuple[str, str, str, float]]:
        """Stream raw (rel_raw, start_raw, end_raw, weight) tuples from source file."""
        for rel_raw, start_raw, end_raw, meta_raw in self._stream_raw_lines(source_file):
            weight = (
                meta_raw
                if isinstance(meta_raw, float)
                else self._parse_edge_weight(meta_raw)
            )
            yield rel_raw, start_raw, end_raw, weight

    def stream_facts(
        self,
        limit: Optional[int] = None,
        relations: Optional[Set[str]] = None,
        concepts: Optional[Set[str]] = None,
        languages: Optional[Set[str]] = None,
    ) -> Iterator[FactRecord]:
        """Stream canonical typed V-predicate fact records from ConceptNet assertions."""
        if limit is not None and limit <= 0:
            return
        artifact = self.last_artifact if self.last_artifact is not None else self.fetch_artifact(download=False)
        source_file = artifact.local_path

        active_languages = set(languages) if languages is not None else self.languages
        active_relations = set(relations) if relations is not None else self.relations
        active_concepts = set(concepts) if concepts is not None else self.concepts

        normalized_relations = (
            {_sanitize_symbol(r) for r in active_relations}
            if active_relations is not None
            else None
        )
        normalized_concepts = (
            {_sanitize_symbol(c) for c in active_concepts}
            if active_concepts is not None
            else None
        )

        emitted_count = 0
        prov_uri = artifact.source_uri if artifact.provenance_type != ProvenanceType.FIXTURE else self.source_uri

        supported_rel_names = {
            "isa",
            "usedfor",
            "capableof",
            "atlocation",
            "partof",
            "hasproperty",
            "causes",
        }

        for rel_raw, start_raw, end_raw, meta_raw in self._stream_raw_lines(source_file):
            if not rel_raw or not start_raw or not end_raw:
                continue
            if any(
                raw_uri.startswith("/c/")
                and (len(raw_uri.split("/")) < 4 or not raw_uri.split("/")[3].strip())
                for raw_uri in (start_raw, end_raw)
            ):
                continue

            # 1. Language filter
            if active_languages:
                if not _check_language(start_raw, active_languages) or not _check_language(end_raw, active_languages):
                    continue

            start = _sanitize_symbol(start_raw)
            end = _sanitize_symbol(end_raw)
            rel_symbol = _sanitize_symbol(rel_raw)

            if not start or not end:
                continue

            # 2. Concept seed filter
            if normalized_concepts is not None and start not in normalized_concepts:
                continue

            # 3. Relation filter
            if normalized_relations is not None:
                if rel_symbol not in normalized_relations and (active_relations is None or rel_raw not in active_relations):
                    continue

            rel_lower = rel_raw.strip().lower()
            rel_name = rel_lower.rstrip("/").rsplit("/", 1)[-1]
            if rel_name not in supported_rel_names:
                continue

            # Parse edge metadata JSON only after all lightweight filters succeed
            weight = (
                meta_raw
                if isinstance(meta_raw, float)
                else self._parse_edge_weight(meta_raw)
            )

            # Scale weight to strength and confidence
            strength = round(min(1.0, max(0.0, weight / 5.0)), 3)
            confidence = round(min(0.95, max(0.1, 0.5 + 0.1 * min(weight, 4.0))), 3)
            truth = TruthValue(strength=strength, confidence=confidence)
            edge_sig = f"{start_raw}|{end_raw}|{strength:.3f}_{confidence:.3f}"

            provenance = Provenance(
                source=self.source_name,
                source_record_id=f"{start}_{rel_symbol}_{end}",
                source_uri=prov_uri,
                source_version=self.version,
                license=self.license,
                transformation=self.transformation,
                origin=FactOrigin.ASSERTED,
            )

            fact: Optional[FactRecord] = None

            if rel_name == "isa":
                edge_id = stable_evidence_id("sort", "conceptnet", edge_sig, start, end)
                fact = SortFact(
                    evidence_id=edge_id,
                    edge_id=edge_id,
                    concept=start,
                    perspective=Perspective.TAXONOMIC_KIND,
                    sort=end,
                    truth=truth,
                    provenance=provenance,
                )

            elif rel_name == "usedfor":
                edge_id = stable_evidence_id("predicate", "conceptnet", edge_sig, start, "used_for", end)
                fact = PredicateFact(
                    evidence_id=edge_id,
                    edge_id=edge_id,
                    concept=start,
                    perspective=Perspective.FUNCTIONAL_USE,
                    predicate=f"(used_for {start} {end})",
                    truth=truth,
                    provenance=provenance,
                )

            elif rel_name == "capableof":
                edge_id = stable_evidence_id("predicate", "conceptnet", edge_sig, start, "capable_of", end)
                fact = PredicateFact(
                    evidence_id=edge_id,
                    edge_id=edge_id,
                    concept=start,
                    perspective=Perspective.BEHAVIORAL_PROCESS,
                    predicate=f"(capable_of {start} {end})",
                    truth=truth,
                    provenance=provenance,
                )

            elif rel_name == "atlocation":
                edge_id = stable_evidence_id("predicate", "conceptnet", edge_sig, start, "at_location", end)
                fact = PredicateFact(
                    evidence_id=edge_id,
                    edge_id=edge_id,
                    concept=start,
                    perspective=Perspective.SPATIAL_CONTEXT,
                    predicate=f"(at_location {start} {end})",
                    truth=truth,
                    provenance=provenance,
                )

            elif rel_name == "partof":
                edge_id = stable_evidence_id("predicate", "conceptnet", edge_sig, start, "part_of", end)
                fact = PredicateFact(
                    evidence_id=edge_id,
                    edge_id=edge_id,
                    concept=start,
                    perspective=Perspective.STRUCTURAL_COMPOSITION,
                    predicate=f"(part_of {start} {end})",
                    truth=truth,
                    provenance=provenance,
                )

            elif rel_name == "hasproperty":
                prop_id = stable_evidence_id("prop", "conceptnet", edge_sig, start, end)
                edge_id = stable_evidence_id("property", "conceptnet", edge_sig, start, end)
                fact = PropertyFact(
                    evidence_id=edge_id,
                    edge_id=edge_id,
                    concept=start,
                    perspective=Perspective.DESCRIPTIVE_PROPERTY,
                    property_id=prop_id,
                    property_name=end,
                    truth=truth,
                    provenance=provenance,
                )

            elif rel_name == "causes":
                edge_id = stable_evidence_id("predicate", "conceptnet", edge_sig, start, "causes", end)
                fact = PredicateFact(
                    evidence_id=edge_id,
                    edge_id=edge_id,
                    concept=start,
                    perspective=Perspective.CAUSAL_PREREQUISITE,
                    predicate=f"(causes {start} {end})",
                    truth=truth,
                    provenance=provenance,
                )

            if fact is not None:
                yield fact
                emitted_count += 1
                if limit is not None and emitted_count >= limit:
                    return
