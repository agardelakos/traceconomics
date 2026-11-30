"""Append-only storage for raw source files.

Layout under the archive root:

    raw/{source}/{dataset}/{stamp}/payload{.ext}   bytes exactly as received
    raw/{source}/{dataset}/{stamp}/manifest.json   where, when and how they were fetched
    raw/index.jsonl                                one line per attempt: stored, unchanged or failed
    raw/runs.jsonl                                 one line per job run
    tmp/                                           partial downloads, renamed into place when complete

`stamp` is the UTC fetch time without colons (Windows forbids them in names),
e.g. 20261018T110000Z. Nothing under raw/ is ever changed or deleted.

A new snapshot is stored only when the content differs from the latest one.
For most files the content is the bytes themselves. For web pages the caller
passes a hash of the extracted content instead, so that session tokens or
timestamps in the HTML don't count as a change.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from traceconomics import __version__

RAW = "raw"
INDEX = "index.jsonl"
RUNS = "runs.jsonl"


def utc_now() -> datetime:
    """The current time in UTC, to the whole second."""
    return datetime.now(UTC).replace(microsecond=0)


def iso(ts: datetime) -> str:
    """The time in UTC as ISO 8601 text, e.g. 2026-10-18T11:00:00Z."""
    return ts.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def stamp(ts: datetime) -> str:
    """The time in UTC without colons, as snapshot folders are named, e.g. 20261018T110000Z."""
    return ts.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def sha256_file(path: Path) -> str:
    """The SHA-256 of a file's bytes, in hex."""
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_text(text: str) -> str:
    """The SHA-256 of a text's UTF-8 bytes, in hex."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _safe_name(part: str) -> str:
    bad = '<>:"/\\|?*'
    if not part or part in (".", "..") or any(c in bad for c in part):
        raise ValueError(f"Not a safe path part: {part!r}")
    return part


def _write_atomic(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".part")
    with tmp.open("wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(path)


def _append_line(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
        f.flush()
        os.fsync(f.fileno())


def read_jsonl(path: Path) -> list[dict]:
    """Every record in a JSON Lines file, blank lines skipped; an empty list if there is no file."""
    if not path.is_file():
        return []
    out = []
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


@dataclass(frozen=True)
class StoreResult:
    """The outcome of storing one file: a new snapshot (`stored`), or the same content as before (`unchanged`)."""

    status: str  # "stored" or "unchanged"
    source: str
    dataset: str
    sha256: str
    path: Path | None  # payload path when stored


class Archive:
    """The raw archive under one root folder, creating `raw/` and `tmp/` if they are missing.

    The stored snapshots are read from the index once, when the archive is opened.
    """

    def __init__(self, root: Path):
        self.root = Path(root)
        self.raw = self.root / RAW
        self.tmp = self.root / "tmp"
        self.raw.mkdir(parents=True, exist_ok=True)
        self.tmp.mkdir(parents=True, exist_ok=True)
        self._snapshots: dict[tuple[str, str], list[dict]] = {}
        for rec in read_jsonl(self.raw / INDEX):
            if rec.get("status") == "stored":
                self._snapshots.setdefault((rec["source"], rec["dataset"]), []).append(rec)

    # -- reading ---------------------------------------------------------

    def datasets(self) -> list[tuple[str, str]]:
        """Every (source, dataset) with at least one stored snapshot."""
        return sorted(self._snapshots)

    def snapshots(self, source: str, dataset: str) -> list[dict]:
        """Stored snapshots of one dataset, oldest first by fetch time."""
        return sorted(self._snapshots.get((source, dataset), []), key=lambda r: r["retrieved_at"])

    def latest(self, source: str, dataset: str) -> dict | None:
        """The newest stored snapshot of one dataset (its index record), or None."""
        snaps = self.snapshots(source, dataset)
        return snaps[-1] if snaps else None

    def manifest(self, record: dict) -> dict:
        """The manifest stored beside a snapshot's payload, given its index record."""
        path = self.root / record["path"]
        return json.loads((path.parent / "manifest.json").read_text(encoding="utf-8"))

    def index(self) -> list[dict]:
        """Every line of the index: stored, unchanged and failed attempts, in the order logged."""
        return read_jsonl(self.raw / INDEX)

    def runs(self) -> list[dict]:
        """Every job run's record, in the order logged."""
        return read_jsonl(self.raw / RUNS)

    def stored_since(self, logged_after: str | None) -> list[dict]:
        """Index entries stored after a given log time (ISO, UTC), for backup lists."""
        return [
            r
            for r in self.index()
            if r.get("status") == "stored" and (logged_after is None or r["logged_at"] > logged_after)
        ]

    # -- writing ---------------------------------------------------------

    def new_tmp(self, suffix: str = "") -> Path:
        """A new, unused path under `tmp/` for a partial download; the file isn't created."""
        return self.tmp / f"{uuid.uuid4().hex}{suffix}.part"

    def store_file(
        self,
        source: str,
        dataset: str,
        tmp_file: Path,
        *,
        url: str | None,
        retrieved_at: datetime,
        ext: str = "",
        content_sha256: str | None = None,
        http: dict | None = None,
        kind: str = "fetched",
        dedupe: str = "latest",
        extra: dict | None = None,
        move: bool = True,
    ) -> StoreResult:
        """Store a complete file unless its content matches an existing snapshot.

        dedupe="latest" compares with the newest snapshot (normal fetches);
        dedupe="any" compares with every snapshot (back-filling older files).
        With move=False the file is copied and the original left in place.
        """
        source, dataset = _safe_name(source), _safe_name(dataset)
        sha = sha256_file(tmp_file)
        content = content_sha256 or sha
        snaps = self.snapshots(source, dataset)
        if dedupe == "latest":
            compare = snaps[-1:]
        elif dedupe == "any":
            compare = snaps
        else:
            raise ValueError(dedupe)
        if any(s.get("content_sha256", s["sha256"]) == content for s in compare):
            if move:
                tmp_file.unlink(missing_ok=True)
            self._log(
                {
                    "status": "unchanged",
                    "source": source,
                    "dataset": dataset,
                    "url": url,
                    "sha256": sha,
                    "content_sha256": content,
                    "retrieved_at": iso(retrieved_at),
                }
            )
            return StoreResult("unchanged", source, dataset, sha, None)

        folder = self._new_folder(source, dataset, retrieved_at)
        payload = folder / f"payload{ext}"
        if move:
            tmp_file.replace(payload)
        else:
            part = payload.with_name(payload.name + ".part")
            shutil.copyfile(tmp_file, part)
            part.replace(payload)
        manifest: dict[str, object] = {
            "source": source,
            "dataset": dataset,
            "url": url,
            "retrieved_at": iso(retrieved_at),
            "sha256": sha,
            "content_sha256": content,
            "size": payload.stat().st_size,
            "kind": kind,
            "code_version": __version__,
        }
        if http:
            manifest["http"] = http
        if extra:
            manifest.update(extra)
        _write_atomic(folder / "manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"))
        rec = self._log(
            {
                "status": "stored",
                "source": source,
                "dataset": dataset,
                "url": url,
                "sha256": sha,
                "content_sha256": content,
                "retrieved_at": iso(retrieved_at),
                "path": payload.relative_to(self.root).as_posix(),
                "kind": kind,
            }
        )
        self._snapshots.setdefault((source, dataset), []).append(rec)
        return StoreResult("stored", source, dataset, sha, payload)

    def store_bytes(self, source: str, dataset: str, data: bytes, **kw) -> StoreResult:
        """Write bytes to a temporary file and store it as `store_file` does, with the same keywords."""
        tmp = self.new_tmp()
        _write_atomic(tmp, data)
        return self.store_file(source, dataset, tmp, **kw)

    def log_failure(self, source: str, dataset: str, url: str | None, error: str) -> None:
        """Record a failed fetch attempt in the index."""
        self._log({"status": "failed", "source": source, "dataset": dataset, "url": url, "error": error})

    def log_unchanged_check(self, source: str, dataset: str, url: str | None, note: str) -> None:
        """Record that a cheap check (e.g. a "last updated" time) showed no change."""
        self._log({"status": "unchanged", "source": source, "dataset": dataset, "url": url, "note": note})

    def append_run(self, record: dict) -> None:
        """Add one job run's record to `runs.jsonl`."""
        _append_line(self.raw / RUNS, record)

    def clean_tmp(self) -> None:
        """Delete the partial downloads left in `tmp/`."""
        for p in self.tmp.glob("*.part"):
            p.unlink(missing_ok=True)

    # -- internals -------------------------------------------------------

    def _new_folder(self, source: str, dataset: str, ts: datetime) -> Path:
        base = self.raw / source / dataset
        name = stamp(ts)
        folder = base / name
        n = 2
        while folder.exists():
            folder = base / f"{name}-{n}"
            n += 1
        folder.mkdir(parents=True)
        return folder

    def _log(self, record: dict) -> dict:
        record = {"logged_at": iso(utc_now())} | record
        _append_line(self.raw / INDEX, record)
        return record
