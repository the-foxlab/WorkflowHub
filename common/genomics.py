"""Cached pure-Python FASTA/BED parsing and reference directory indexing."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

FASTA_SUFFIXES = (".fasta", ".fa", ".fna")


@dataclass(frozen=True)
class ContigRef:
    """Resolved reference contig length and matching FASTA files in ref_dir."""

    contig: str
    length: int
    fasta_paths: tuple[Path, ...]
    conflicting_lengths: tuple[int, ...] = ()


def file_stat_key(path: Path) -> tuple[str, int, int]:
    """Return a cache key invalidated whenever a file's mtime or size changes."""
    st = path.stat()
    return str(path.resolve()), st.st_mtime_ns, st.st_size


@lru_cache(maxsize=256)
def _read_fasta_lengths_cached(
    resolved_path: str, _mtime_ns: int, _size: int
) -> tuple[tuple[str, int], ...]:
    records: list[tuple[str, int]] = []
    seen: set[str] = set()
    cur_name: str | None = None
    cur_len = 0

    with open(resolved_path, encoding="utf-8") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line:
                continue
            if line.startswith(">"):
                if cur_name is not None:
                    records.append((cur_name, cur_len))
                name = line[1:].strip().split()[0]
                if name in seen:
                    raise ValueError(f"Duplicate FASTA record name '{name}' in {resolved_path}")
                seen.add(name)
                cur_name = name
                cur_len = 0
            elif cur_name is not None:
                cur_len += len(line)

    if cur_name is not None:
        records.append((cur_name, cur_len))
    if not records:
        raise ValueError(f"No FASTA records found in {resolved_path}")
    return tuple(records)


@lru_cache(maxsize=256)
def _read_bed_names_cached(resolved_path: str, _mtime_ns: int, _size: int) -> tuple[str, ...]:
    names: list[str] = []
    seen: set[str] = set()
    with open(resolved_path, encoding="utf-8") as handle:
        for line in handle:
            if not line.strip() or line.startswith(("#", "track", "browser")):
                continue
            parts = line.rstrip("\n").split("\t")
            if len(parts) >= 3 and parts[0].strip():
                name = parts[0].strip()
                if name not in seen:
                    seen.add(name)
                    names.append(name)
    return tuple(names)


def read_fasta_lengths(fasta_path: str | Path) -> dict[str, int]:
    """Return {contig_name: bp_length} in order of appearance (cached by mtime/size)."""
    return dict(_read_fasta_lengths_cached(*file_stat_key(Path(fasta_path))))


def read_fasta_names(fasta_path: str | Path) -> list[str]:
    """Return unique FASTA record names in order of appearance (cached by mtime/size)."""
    return [name for name, _ in _read_fasta_lengths_cached(*file_stat_key(Path(fasta_path)))]


def read_bed_names(bed_path: str | Path) -> list[str]:
    """Return unique chromosome/contig names referenced in a BED file (cached by mtime/size)."""
    return list(_read_bed_names_cached(*file_stat_key(Path(bed_path))))


@lru_cache(maxsize=16)
def _index_reference_fastas_cached(
    file_keys: tuple[tuple[str, int, int], ...],
) -> dict[str, ContigRef]:
    by_contig: dict[str, list[tuple[Path, int]]] = {}
    for resolved_path, mtime_ns, size in file_keys:
        try:
            records = _read_fasta_lengths_cached(resolved_path, mtime_ns, size)
        except Exception:
            continue
        p = Path(resolved_path)
        for name, length in records:
            by_contig.setdefault(name, []).append((p, length))

    index: dict[str, ContigRef] = {}
    for contig, entries in by_contig.items():
        lengths = sorted({length for _, length in entries})
        index[contig] = ContigRef(
            contig=contig,
            length=entries[0][1],
            fasta_paths=tuple(p for p, _ in entries),
            conflicting_lengths=tuple(lengths) if len(lengths) > 1 else (),
        )
    return index


def index_reference_fastas(ref_dir: str | Path) -> dict[str, ContigRef]:
    """Index all FASTA files in ref_dir as {contig_id: ContigRef} (cached by file stats)."""
    root = Path(ref_dir)
    if not root.is_dir():
        return {}
    file_keys: list[tuple[str, int, int]] = []
    for f in sorted(root.iterdir()):
        if f.is_file() and f.suffix.lower() in FASTA_SUFFIXES:
            try:
                file_keys.append(file_stat_key(f))
            except OSError:
                continue
    return dict(_index_reference_fastas_cached(tuple(file_keys)))
