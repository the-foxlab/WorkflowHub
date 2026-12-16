"""Cached VCF/GFF3 discovery and reference FASTA length lookup for virHEAT."""

from __future__ import annotations

import csv
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from WorkflowHub.common.genomics import ContigRef, file_stat_key, index_reference_fastas, read_fasta_names
from WorkflowHub.common.paths import RESERVED_RESULT_DIRS

_CONTIG_HEADER_RE = re.compile(r"^##contig=<[^>]*\bID=([^,>]+)")


@dataclass(frozen=True)
class VcfSummary:
    """Metadata extracted from a single VCF file."""

    sample: str
    source_path: Path | None
    contig_variants: dict[str, int]
    header_contigs: tuple[str, ...]

    @property
    def total_variants(self) -> int:
        return sum(self.contig_variants.values())

    @property
    def all_contigs(self) -> tuple[str, ...]:
        ordered: list[str] = list(self.contig_variants.keys())
        seen = set(ordered)
        for c in self.header_contigs:
            if c not in seen:
                seen.add(c)
                ordered.append(c)
        return tuple(ordered)

    def variant_count_for(self, ref_id: str) -> int:
        return self.contig_variants.get(ref_id, 0)

    def matches_contig(self, ref_id: str) -> bool:
        return ref_id in self.contig_variants or ref_id in self.header_contigs


@dataclass(frozen=True)
class Gff3Summary:
    """Feature types and coordinate bounds parsed from a GFF3 file."""

    seqids: tuple[str, ...]
    feature_types: tuple[str, ...]
    max_end_by_seqid: dict[str, int]


def parse_vcf_lines(lines: Iterable[str]) -> tuple[dict[str, int], tuple[str, ...]]:
    """Count variants per #CHROM and collect ##contig header IDs."""
    counts: dict[str, int] = {}
    header_contigs: list[str] = []
    seen_headers: set[str] = set()

    for raw in lines:
        if not raw:
            continue
        if raw.startswith("##"):
            m = _CONTIG_HEADER_RE.match(raw)
            if m:
                cid = m.group(1).strip()
                if cid and cid not in seen_headers:
                    seen_headers.add(cid)
                    header_contigs.append(cid)
            continue
        if raw.startswith("#"):
            continue
        tab = raw.find("\t")
        chrom = (raw[:tab] if tab != -1 else raw).strip()
        if chrom:
            counts[chrom] = counts.get(chrom, 0) + 1

    return counts, tuple(header_contigs)


@lru_cache(maxsize=512)
def _summarize_vcf_cached(
    resolved_path: str, _mtime_ns: int, _size: int
) -> tuple[tuple[tuple[str, int], ...], tuple[str, ...]]:
    with open(resolved_path, encoding="utf-8", errors="replace") as handle:
        counts, headers = parse_vcf_lines(handle)
    return tuple(counts.items()), headers


def summarize_vcf_file(vcf_path: Path, sample_name: str | None = None) -> VcfSummary:
    """Summarize a local VCF file (cached by mtime and size)."""
    counts_items, headers = _summarize_vcf_cached(*file_stat_key(vcf_path))
    return VcfSummary(
        sample=sample_name or vcf_path.stem,
        source_path=vcf_path,
        contig_variants=dict(counts_items),
        header_contigs=headers,
    )


def summarize_vcf_bytes(filename: str, content: bytes) -> VcfSummary:
    """Summarize an uploaded VCF byte payload."""
    text = content.decode("utf-8", errors="replace")
    counts, headers = parse_vcf_lines(text.splitlines())
    return VcfSummary(
        sample=Path(filename).stem,
        source_path=None,
        contig_variants=counts,
        header_contigs=headers,
    )


def _sample_sheet_contigs(
    run_dir: Path,
    ui_runs_dir: Path | None,
    ref_dir: Path | None = None,
) -> dict[str, tuple[str, ...]]:
    """Read optional .runs/<run_id>/sample_sheet.csv to map 0-variant samples to reference contigs."""
    if ui_runs_dir is None:
        return {}
    sheet = ui_runs_dir / run_dir.name / "sample_sheet.csv"
    if not sheet.is_file():
        return {}

    mapping: dict[str, tuple[str, ...]] = {}
    try:
        with sheet.open("r", encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                sample = (row.get("sample") or "").strip()
                fasta_str = (row.get("reference_fasta") or "").strip()
                if not sample or not fasta_str:
                    continue
                fasta_path = Path(fasta_str)
                if not fasta_path.is_file() and ref_dir is not None:
                    fallback = ref_dir / fasta_path.name
                    if fallback.is_file():
                        fasta_path = fallback
                if fasta_path.is_file():
                    try:
                        mapping[sample] = tuple(read_fasta_names(fasta_path))
                    except Exception:
                        continue
    except OSError:
        return {}
    return mapping


def discover_run_vcfs(
    run_dir: Path,
    ui_runs_dir: Path | None = None,
    ref_dir: Path | None = None,
) -> list[VcfSummary]:
    """Discover VCFs in either a nested AmpliconFlow run folder or a flat VCF folder."""
    if not run_dir.is_dir():
        return []

    sheet_contigs = _sample_sheet_contigs(run_dir, ui_runs_dir, ref_dir=ref_dir)
    vcfs: list[VcfSummary] = []

    # Flat VCFs directly inside run_dir
    for f in sorted(run_dir.iterdir()):
        if f.is_file() and f.suffix.lower() == ".vcf":
            vcfs.append(summarize_vcf_file(f))

    # Nested <run_dir>/<sample>/*.vcf (AmpliconFlow layout)
    for child in sorted(run_dir.iterdir()):
        if not child.is_dir() or child.name in RESERVED_RESULT_DIRS or child.name.startswith("."):
            continue
        preferred = child / f"{child.name}.vcf"
        candidates = [preferred] if preferred.is_file() else sorted(child.glob("*.vcf"))
        for vcf_file in candidates:
            if not vcf_file.is_file():
                continue
            summary = summarize_vcf_file(vcf_file, sample_name=vcf_file.stem)
            extra = sheet_contigs.get(summary.sample) or sheet_contigs.get(child.name)
            if extra:
                merged = tuple(dict.fromkeys((*summary.header_contigs, *extra)))
                summary = VcfSummary(
                    sample=summary.sample,
                    source_path=summary.source_path,
                    contig_variants=summary.contig_variants,
                    header_contigs=merged,
                )
            vcfs.append(summary)

    return vcfs


def summarize_contigs(vcfs: Sequence[VcfSummary]) -> list[dict[str, Any]]:
    """Aggregate discovered contigs across VCFs sorted by total variants descending."""
    stats: dict[str, dict[str, Any]] = {}
    for vcf in vcfs:
        for contig in vcf.all_contigs:
            entry = stats.setdefault(
                contig,
                {"contig": contig, "variant_samples": 0, "mapped_samples": 0, "total_variants": 0},
            )
            entry["mapped_samples"] += 1
            n_var = vcf.variant_count_for(contig)
            if n_var > 0:
                entry["variant_samples"] += 1
                entry["total_variants"] += n_var

    return sorted(
        stats.values(),
        key=lambda item: (-item["total_variants"], -item["variant_samples"], item["contig"].lower()),
    )


def parse_gff3_text(text: str) -> Gff3Summary:
    """Parse seqids, feature types (col 3), and max end positions from GFF3 text."""
    seqids: list[str] = []
    seen_seqids: set[str] = set()
    feature_types: list[str] = []
    seen_types: set[str] = set()
    max_end: dict[str, int] = {}

    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 9:
            continue
        seqid, _, ftype, _, end_str = parts[0], parts[1], parts[2], parts[3], parts[4]
        if seqid and seqid not in seen_seqids:
            seen_seqids.add(seqid)
            seqids.append(seqid)
        if ftype and ftype not in seen_types:
            seen_types.add(ftype)
            feature_types.append(ftype)
        try:
            end_val = int(end_str)
            if end_val > max_end.get(seqid, 0):
                max_end[seqid] = end_val
        except ValueError:
            pass

    return Gff3Summary(
        seqids=tuple(seqids),
        feature_types=tuple(feature_types),
        max_end_by_seqid=max_end,
    )


def resolve_reference_contig(ref_id: str, ref_dir: Path) -> ContigRef | None:
    """Look up a contig ID in the cached FASTA index for ref_dir."""
    if not ref_id:
        return None
    return index_reference_fastas(ref_dir).get(ref_id)
