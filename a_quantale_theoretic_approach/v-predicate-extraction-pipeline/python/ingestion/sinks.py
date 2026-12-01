"""Sinks for persisting transformed MeTTa facts into files and test memory buffers."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import fields, is_dataclass
from enum import Enum
import fcntl
from functools import lru_cache
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from typing import Any, Dict, List, Optional, Union
import weakref

from v_predicate_contract import CONTRACT_VERSION


@lru_cache(maxsize=64)
def _dataclass_field_names(cls: type) -> tuple[str, ...]:
    return tuple(f.name for f in fields(cls))


def _normalize_dict_values(val: Any) -> Any:
    """Normalize Enum, dataclass, and nested structures to standard JSON primitives."""
    if isinstance(val, Enum):
        return val.value
    if val is None or isinstance(val, (str, int, float, bool)):
        return val
    if is_dataclass(val) and not isinstance(val, type):
        return {
            name: _normalize_dict_values(getattr(val, name))
            for name in _dataclass_field_names(type(val))
        }
    if isinstance(val, dict):
        return {k: _normalize_dict_values(v) for k, v in val.items()}
    if isinstance(val, (list, tuple)):
        return [_normalize_dict_values(v) for v in val]
    return val


def fact_to_dict(fact: Any) -> Dict[str, Any]:
    """Convert a FactRecord or generic fact object into a canonical dictionary."""
    if hasattr(fact, "to_dict") and callable(fact.to_dict):
        return _normalize_dict_values(fact.to_dict())
    if is_dataclass(fact) and not isinstance(fact, type):
        data = {
            name: _normalize_dict_values(getattr(fact, name))
            for name in _dataclass_field_names(type(fact))
        }
        if hasattr(fact, "kind"):
            kind = getattr(fact, "kind")
            data["kind"] = kind.value if hasattr(kind, "value") else str(kind)
        return data
    if isinstance(fact, dict):
        return _normalize_dict_values(fact)
    return {"raw": str(fact)}


def _cleanup_disk_key_set(
    conn: sqlite3.Connection,
    temp_dir: tempfile.TemporaryDirectory[str],
) -> None:
    """Release SQLite connection and delete temporary directory without referencing owner."""
    try:
        conn.close()
    except sqlite3.Error:
        pass
    try:
        temp_dir.cleanup()
    except OSError:
        pass


class DiskKeySet:
    """Bounded-RAM disk-backed key deduplication set using temporary SQLite B-tree storage."""

    def __init__(
        self,
        db_dir: Optional[Union[str, Path]] = None,
        batch_size: int = 5000,
    ) -> None:
        base_dir = str(Path(db_dir).resolve()) if db_dir is not None else None
        if base_dir is not None:
            Path(base_dir).mkdir(parents=True, exist_ok=True)
        self._temp_dir: tempfile.TemporaryDirectory[str] = tempfile.TemporaryDirectory(
            dir=base_dir,
            prefix=".diskkeyset-",
        )
        self._db_path = Path(self._temp_dir.name) / "keys.sqlite"
        self._batch_size = max(1, batch_size)
        self._in_tx = False
        self._pending_ops = 0
        self._closed = False

        self._conn = sqlite3.connect(str(self._db_path), isolation_level=None)
        self._conn.execute("PRAGMA journal_mode = OFF")
        self._conn.execute("PRAGMA synchronous = OFF")
        self._conn.execute("PRAGMA temp_store = FILE")
        self._conn.execute("PRAGMA cache_size = -2048")
        self._conn.execute("PRAGMA locking_mode = EXCLUSIVE")
        self._conn.execute("CREATE TABLE IF NOT EXISTS keys (k TEXT PRIMARY KEY)")

        self._finalizer = weakref.finalize(
            self,
            _cleanup_disk_key_set,
            self._conn,
            self._temp_dir,
        )

    def _begin_if_needed(self) -> None:
        if not self._in_tx:
            self._conn.execute("BEGIN")
            self._in_tx = True

    def flush(self) -> None:
        """Commit any open batched write transaction."""
        if not self._closed and self._in_tx:
            self._conn.execute("COMMIT")
            self._in_tx = False
            self._pending_ops = 0

    def contains_or_add(self, key: str) -> bool:
        """Insert key if absent; return True when newly added, False if already present."""
        if self._closed:
            raise RuntimeError("DiskKeySet is closed")
        self._begin_if_needed()
        cur = self._conn.execute("INSERT OR IGNORE INTO keys(k) VALUES (?)", (key,))
        inserted = cur.rowcount == 1
        cur.close()
        self._pending_ops += 1
        if self._pending_ops >= self._batch_size:
            self.flush()
        return inserted

    def close(self) -> None:
        """Commit pending operations, close SQLite handle, and remove temporary storage."""
        if self._closed:
            return
        try:
            self.flush()
        except sqlite3.Error:
            if self._in_tx:
                try:
                    self._conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                self._in_tx = False
        finally:
            self._closed = True
            self._finalizer()

    def __enter__(self) -> "DiskKeySet":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()


class BaseSink(ABC):
    """Abstract interface for writing knowledge facts and records into storage sinks."""

    @abstractmethod
    def write_fact(self, fact: Any) -> bool:
        """Write a single fact record to the sink."""

    @abstractmethod
    def flush(self) -> None:
        """Flush buffered facts to underlying storage."""

    def close(self) -> None:
        """Flush and release any resources held by the sink."""
        self.flush()

    def register_atomspace_record(self, record: Any) -> Any:
        """Register atomspace record (optional hook for sinks supporting it)."""
        pass


class _BufferedDiskDedupSink(BaseSink):
    """Shared disk-backed deduplication, buffered file flush, and lifecycle handling."""

    def __init__(
        self,
        target_path: Union[str, Path],
        buffer_size: int = 1000,
        deduplicate: bool = True,
        fsync_on_flush: bool = False,
    ) -> None:
        self.target_path = Path(target_path).resolve()
        self.target_path.parent.mkdir(parents=True, exist_ok=True)
        self.buffer_size = max(1, buffer_size)
        self._deduplicate = deduplicate
        self._fsync_on_flush = fsync_on_flush
        self._buffer: List[str] = []
        self._key_set: Optional[DiskKeySet] = DiskKeySet() if deduplicate else None
        if self._key_set is not None:
            self._load_existing_keys()

    def _load_existing_keys(self) -> None:
        """Stream pre-existing keys from target file into DiskKeySet."""
        raise NotImplementedError

    def _check_or_record_key(self, key: str) -> bool:
        if self._key_set is None:
            return True
        return self._key_set.contains_or_add(key)

    def _append_and_maybe_flush(self, lines: List[str]) -> None:
        self._buffer.extend(lines)
        if len(self._buffer) >= self.buffer_size:
            self.flush()

    def _write_lines_locked(self, lines: List[str]) -> None:
        if not lines:
            return
        payload = "\n".join(lines) + "\n"
        with self.target_path.open("a", encoding="utf-8") as f:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
            try:
                f.write(payload)
                f.flush()
                if self._fsync_on_flush:
                    os.fsync(f.fileno())
            finally:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)

    def close(self) -> None:
        """Flush buffered writes and release any disk-backed deduplication index."""
        try:
            self.flush()
        finally:
            if self._key_set is not None:
                self._key_set.close()

    def __enter__(self) -> "_BufferedDiskDedupSink":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()


class JsonlFileSink(_BufferedDiskDedupSink):
    """Persists canonical v-predicate/1 facts to a newline-delimited JSON (.jsonl) file."""

    def __init__(
        self,
        target_path: Union[str, Path],
        buffer_size: int = 1000,
        deduplicate: bool = True,
        fsync_on_flush: bool = False,
    ) -> None:
        super().__init__(
            target_path=target_path,
            buffer_size=buffer_size,
            deduplicate=deduplicate,
            fsync_on_flush=fsync_on_flush,
        )
        self._json_encoder = json.JSONEncoder(ensure_ascii=False)

    def _load_existing_keys(self) -> None:
        """Stream pre-existing evidence IDs into DiskKeySet for standalone idempotence."""
        if self._key_set is None or not self.target_path.exists():
            return
        try:
            with self.target_path.open("r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        record = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(record, dict) and "evidence_id" in record:
                        self._key_set.contains_or_add(str(record["evidence_id"]))
                    else:
                        self._key_set.contains_or_add(line)
            self._key_set.flush()
        except OSError:
            pass

    def write_fact(self, fact: Any) -> bool:
        """Write a fact record to the JSONL sink with bounded-RAM deduplication."""
        ev_id: Optional[str] = None
        if hasattr(fact, "evidence_id"):
            ev_id = str(fact.evidence_id)
        elif isinstance(fact, dict) and "evidence_id" in fact:
            ev_id = str(fact["evidence_id"])

        if ev_id is not None:
            if not self._check_or_record_key(ev_id):
                return False
            json_str = self._json_encoder.encode(fact_to_dict(fact))
        else:
            json_str = self._json_encoder.encode(fact_to_dict(fact))
            if not self._check_or_record_key(json_str):
                return False

        self._append_and_maybe_flush([json_str])
        return True

    def flush(self) -> None:
        """Persist buffered lines to the target .jsonl file with file locking."""
        if not self._buffer:
            return
        self._write_lines_locked(self._buffer)
        self._buffer.clear()


class MettaFileSink(_BufferedDiskDedupSink):
    """Persists canonical v-predicate/1 or legacy MeTTa facts to a .metta knowledge base file."""

    def __init__(
        self,
        target_path: Union[str, Path],
        header: Optional[str] = None,
        buffer_size: int = 1000,
        deduplicate: bool = True,
        fsync_on_flush: bool = False,
    ) -> None:
        self._header = header or f"; V-predicate contract: {CONTRACT_VERSION}"
        super().__init__(
            target_path=target_path,
            buffer_size=buffer_size,
            deduplicate=deduplicate,
            fsync_on_flush=fsync_on_flush,
        )

    def _load_existing_keys(self) -> None:
        """Stream pre-existing evidence IDs / expressions into DiskKeySet."""
        if self._key_set is None or not self.target_path.exists():
            return
        try:
            with self.target_path.open("r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith(";"):
                        continue
                    if line.startswith("(: ") and " (≞ " in line:
                        parts = line.split(None, 2)
                        if len(parts) >= 2:
                            self._key_set.contains_or_add(parts[1])
                    else:
                        parts = line.rsplit("(stv", 1)
                        self._key_set.contains_or_add(parts[0].strip())
            self._key_set.flush()
        except OSError:
            pass

    def write_fact(self, fact: Any) -> bool:
        """Accept either a canonical FactRecord or a legacy MettaFact."""
        if hasattr(fact, "evidence_id") and hasattr(fact, "to_metta_lines"):
            ev_id = str(fact.evidence_id)
            if not self._check_or_record_key(ev_id):
                return False
            lines = fact.to_metta_lines(include_provenance=True)
            self._append_and_maybe_flush(lines)
            return True
        if hasattr(fact, "expression") and hasattr(fact, "to_metta_line"):
            expr = str(fact.expression)
            if not self._check_or_record_key(expr):
                return False
            self._append_and_maybe_flush([fact.to_metta_line()])
            return True
        text = str(fact)
        if not self._check_or_record_key(text):
            return False
        self._append_and_maybe_flush([text])
        return True

    def flush(self) -> None:
        """Persist buffered lines to the target .metta file with file locking."""
        is_new = not self.target_path.exists()
        if not is_new and not self._buffer:
            return

        payload_lines: List[str] = []
        if is_new:
            payload_lines.append(self._header)
        payload_lines.extend(self._buffer)
        if not payload_lines:
            return

        self._write_lines_locked(payload_lines)
        self._buffer.clear()


class InMemoryTestSink(BaseSink):
    """In-memory test sink for collecting facts and records during verification runs.

    Renamed from PathMapSink in accordance with Rule 9 (Honest Sink Semantics),
    as genuine PathMap shard generation and C++ compilation occur in Objective 1, KR 1.
    """

    def __init__(self) -> None:
        self._registered_records: List[Any] = []
        self._buffered_facts: List[Any] = []

    def register_atomspace_record(self, record: Any) -> bool:
        """Accept a normalized or raw record for in-memory inspection."""
        self._registered_records.append(record)
        return True

    def get_registered_records(self) -> List[Any]:
        return list(self._registered_records)

    def write_fact(self, fact: Any) -> bool:
        self._buffered_facts.append(fact)
        return True

    def get_written_facts(self) -> List[Any]:
        return list(self._buffered_facts)

    def flush(self) -> None:
        pass


# Backward compatibility alias (Rule 9)
PathMapSink = InMemoryTestSink
