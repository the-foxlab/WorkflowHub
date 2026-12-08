"""Validation, staging, CLI construction, and synchronous execution for virHEAT."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from WorkflowHub.common.io import sanitize_slug

CLUSTER_METHODS = ("average", "single", "complete", "weighted", "centroid", "median", "ward")
CLUSTER_METRICS = ("euclidean", "cityblock", "cosine", "correlation", "jaccard", "hamming")
EUCLIDEAN_ONLY_METHODS = frozenset({"ward", "centroid", "median"})
OUTPUT_FORMATS = ("png", "pdf", "svg", "jpg", "tiff", "bmp")
FORMAT_MIME = {
    "png": "image/png",
    "pdf": "application/pdf",
    "svg": "image/svg+xml",
    "jpg": "image/jpeg",
    "tiff": "image/tiff",
    "bmp": "image/bmp",
}
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


@dataclass(frozen=True)
class VcfInput:
    """A selected VCF from either a local path or uploaded bytes."""

    sample: str
    path: Path | None = None
    content: bytes | None = None


@dataclass(frozen=True)
class ScoreTrack:
    """Optional external score CSV track passed via virheat -s."""

    filename: str
    content: bytes
    pos_col: str
    score_col: str
    score_name: str = ""


@dataclass(frozen=True)
class VirHeatConfig:
    """Full parameter set for a virHEAT invocation (v0.8.0+)."""

    reference: str
    genome_length: int | None = None
    gff3_name: str | None = None
    gff3_bytes: bytes | None = None
    gff3_annotations: tuple[str, ...] = ("gene",)
    gene_arrows: bool = False
    threshold_min: float = 0.0
    threshold_max: float = 1.0
    delete_common: bool = True
    delete_n: int = 0
    zoom_enabled: bool = False
    zoom_start: int = 0
    zoom_stop: int = 0
    ordering: str = "original"  # "original" | "sort" | "cluster"
    cluster_method: str = "average"
    cluster_metric: str = "euclidean"
    min_cov: int = 20
    scores: tuple[ScoreTrack, ...] = ()
    output_name: str = "virHEAT_plot"
    output_format: str = "png"

    @property
    def output_filename(self) -> str:
        stem = sanitize_slug(self.output_name, allow_dot=False, fallback="virHEAT_plot")
        fmt = self.output_format.lower() if self.output_format.lower() in OUTPUT_FORMATS else "png"
        return f"{stem}.{fmt}"


@dataclass(frozen=True)
class VirHeatResult:
    """Outcome of a virHEAT run, including rendered bytes and diagnostics."""

    success: bool
    plot_bytes: bytes | None
    preview_png_bytes: bytes | None
    filename: str
    mime_type: str
    command: list[str]
    stdout: str
    stderr: str
    error: str = ""


def strip_ansi(text: str) -> str:
    return _ANSI_RE.sub("", text or "")


def find_virheat_executable() -> str:
    """Locate the virheat CLI binary inside the active Python environment or PATH."""
    candidate = Path(sys.executable).parent / "virheat"
    if candidate.is_file() and os.access(candidate, os.X_OK):
        return str(candidate)
    return shutil.which("virheat") or "virheat"


def validate_config(cfg: VirHeatConfig, vcf_count: int) -> tuple[list[str], list[str]]:
    """Validate virHEAT parameters before execution. Returns (errors, warnings)."""
    errors: list[str] = []
    warnings: list[str] = []

    if vcf_count < 1:
        errors.append("Select or upload at least one VCF file.")
    elif vcf_count == 1 and cfg.ordering == "cluster":
        warnings.append("Hierarchical clustering requires at least 2 samples; dendrogram will be skipped.")

    if not cfg.reference.strip():
        errors.append("Reference identifier (-r) is required.")

    has_gff3 = cfg.gff3_bytes is not None and len(cfg.gff3_bytes) > 0
    has_len = cfg.genome_length is not None and cfg.genome_length > 0
    if not has_gff3 and not has_len:
        errors.append("Provide either a reference sequence length (-l > 0) or a GFF3 file (-g).")
    if cfg.genome_length is not None and cfg.genome_length <= 0:
        errors.append("Sequence length (-l) must be greater than zero.")

    if not (0.0 <= cfg.threshold_min < cfg.threshold_max <= 1.0):
        errors.append("Allele frequency threshold must satisfy 0.0 <= min < max <= 1.0.")

    if cfg.delete_n < 0:
        errors.append("Minimum occurrence filter (-n) cannot be negative.")

    if cfg.zoom_enabled:
        if cfg.zoom_start < 0 or cfg.zoom_stop <= cfg.zoom_start:
            errors.append("Zoom range must satisfy 0 <= start < stop.")
        elif has_len and cfg.genome_length is not None and cfg.zoom_stop > cfg.genome_length:
            errors.append(f"Zoom stop ({cfg.zoom_stop}) exceeds sequence length ({cfg.genome_length}).")

    if cfg.ordering == "cluster":
        if cfg.cluster_method not in CLUSTER_METHODS:
            errors.append(f"Unsupported clustering method: {cfg.cluster_method}")
        if cfg.cluster_metric not in CLUSTER_METRICS:
            errors.append(f"Unsupported clustering metric: {cfg.cluster_metric}")
        if cfg.cluster_method in EUCLIDEAN_ONLY_METHODS and cfg.cluster_metric != "euclidean":
            errors.append(
                f"Clustering method '{cfg.cluster_method}' requires the 'euclidean' distance metric."
            )

    if cfg.min_cov < 0:
        errors.append("Minimum coverage (--min-cov) cannot be negative.")

    for idx, track in enumerate(cfg.scores, start=1):
        if not track.pos_col or not track.score_col:
            errors.append(f"Score track #{idx} ({track.filename}) requires both position and score columns.")

    return errors, warnings


def build_virheat_command(
    input_dir: Path,
    output_dir: Path,
    cfg: VirHeatConfig,
    *,
    gff3_path: Path | None = None,
    staged_scores: Sequence[tuple[Path, str, str, str]] = (),
    output_filename: str | None = None,
    executable: str | None = None,
) -> list[str]:
    """Build the virheat CLI command list from VirHeatConfig."""
    cmd = [
        executable or find_virheat_executable(),
        str(input_dir),
        str(output_dir),
        "-r",
        cfg.reference.strip(),
        "--name",
        output_filename or cfg.output_filename,
    ]

    if gff3_path is not None:
        cmd.extend(["-g", str(gff3_path)])
        annotations = [a.strip() for a in cfg.gff3_annotations if a.strip()]
        if annotations:
            cmd.append("-a")
            cmd.extend(annotations)
        if cfg.gene_arrows:
            cmd.append("--gene-arrows")

    if cfg.genome_length is not None and cfg.genome_length > 0:
        cmd.extend(["-l", str(cfg.genome_length)])

    cmd.extend(["-t", f"{cfg.threshold_min:g}", f"{cfg.threshold_max:g}"])
    cmd.append("--delete" if cfg.delete_common else "--no-delete")
    if cfg.delete_n > 0:
        cmd.extend(["-n", str(cfg.delete_n)])

    if cfg.zoom_enabled:
        cmd.extend(["-z", str(cfg.zoom_start), str(cfg.zoom_stop)])

    if cfg.ordering == "sort":
        cmd.append("--sort")
    elif cfg.ordering == "cluster":
        cmd.extend(["--cluster", cfg.cluster_method, "--cluster-metric", cfg.cluster_metric])

    cmd.extend(["--min-cov", str(cfg.min_cov)])

    for score_path, pos_col, score_col, score_name in staged_scores:
        cmd.extend(["-s", str(score_path), pos_col, score_col, score_name])

    return cmd


def stage_inputs(
    work_dir: Path,
    vcfs: Sequence[VcfInput],
    cfg: VirHeatConfig,
    coverage_tsvs: Sequence[tuple[str, bytes]] = (),
) -> tuple[Path, Path | None, list[tuple[Path, str, str, str]]]:
    """Stage VCFs, optional coverage TSVs, GFF3, and score CSVs into a temp directory."""
    input_dir = work_dir / "vcfs"
    aux_dir = work_dir / "aux"
    input_dir.mkdir(parents=True, exist_ok=True)
    aux_dir.mkdir(parents=True, exist_ok=True)

    used_names: set[str] = set()
    for vcf in vcfs:
        base = sanitize_slug(vcf.sample, allow_dot=True, fallback="sample")
        name = base
        counter = 1
        while name in used_names:
            name = f"{base}_{counter}"
            counter += 1
        used_names.add(name)

        target = input_dir / f"{name}.vcf"
        if vcf.path is not None:
            os.symlink(vcf.path.resolve(), target)
        elif vcf.content is not None:
            target.write_bytes(vcf.content)

    for fname, data in coverage_tsvs:
        stem = sanitize_slug(Path(fname).stem, allow_dot=True, fallback="cov")
        (input_dir / f"{stem}.tsv").write_bytes(data)

    gff3_path: Path | None = None
    if cfg.gff3_bytes:
        gff_name = sanitize_slug(Path(cfg.gff3_name or "annotations.gff3").stem, allow_dot=True)
        gff3_path = aux_dir / f"{gff_name}.gff3"
        gff3_path.write_bytes(cfg.gff3_bytes)

    staged_scores: list[tuple[Path, str, str, str]] = []
    for idx, track in enumerate(cfg.scores, start=1):
        csv_stem = sanitize_slug(Path(track.filename).stem, allow_dot=True, fallback=f"scores_{idx}")
        csv_path = aux_dir / f"{idx}_{csv_stem}.csv"
        csv_path.write_bytes(track.content)
        label = track.score_name.strip() or csv_stem
        staged_scores.append((csv_path, track.pos_col, track.score_col, label))

    return input_dir, gff3_path, staged_scores


def run_virheat(
    cfg: VirHeatConfig,
    vcfs: Sequence[VcfInput],
    *,
    coverage_tsvs: Sequence[tuple[str, bytes]] = (),
    timeout_sec: int = 120,
    executable: str | None = None,
) -> VirHeatResult:
    """Stage inputs, execute virheat synchronously, and return rendered plot bytes."""
    out_filename = cfg.output_filename
    fmt = cfg.output_format.lower()
    mime = FORMAT_MIME.get(fmt, "application/octet-stream")

    errors, _ = validate_config(cfg, len(vcfs))
    if errors:
        return VirHeatResult(
            success=False,
            plot_bytes=None,
            preview_png_bytes=None,
            filename=out_filename,
            mime_type=mime,
            command=[],
            stdout="",
            stderr="",
            error=" ".join(errors),
        )

    with tempfile.TemporaryDirectory(prefix="virheat_") as tmp:
        work_dir = Path(tmp)
        output_dir = work_dir / "out"
        input_dir, gff3_path, staged_scores = stage_inputs(work_dir, vcfs, cfg, coverage_tsvs)

        cmd = build_virheat_command(
            input_dir,
            output_dir,
            cfg,
            gff3_path=gff3_path,
            staged_scores=staged_scores,
            output_filename=out_filename,
            executable=executable,
        )

        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout_sec,
                check=False,
            )
        except FileNotFoundError:
            return VirHeatResult(
                success=False,
                plot_bytes=None,
                preview_png_bytes=None,
                filename=out_filename,
                mime_type=mime,
                command=cmd,
                stdout="",
                stderr="",
                error=f"`virheat` executable not found ({cmd[0]}). Install via `conda env create -f WorkflowHub/hub_env.yaml`.",
            )
        except subprocess.TimeoutExpired:
            return VirHeatResult(
                success=False,
                plot_bytes=None,
                preview_png_bytes=None,
                filename=out_filename,
                mime_type=mime,
                command=cmd,
                stdout="",
                stderr="",
                error=f"virHEAT timed out after {timeout_sec}s.",
            )

        stdout = strip_ansi(proc.stdout)
        stderr = strip_ansi(proc.stderr)
        out_path = output_dir / out_filename

        if proc.returncode != 0 or not out_path.is_file():
            err_msg = (stderr or stdout or f"virHEAT exited with code {proc.returncode}.").strip()
            return VirHeatResult(
                success=False,
                plot_bytes=None,
                preview_png_bytes=None,
                filename=out_filename,
                mime_type=mime,
                command=cmd,
                stdout=stdout,
                stderr=stderr,
                error=err_msg,
            )

        plot_bytes = out_path.read_bytes()
        preview_png: bytes | None = plot_bytes if fmt == "png" else None

        # Generate a lightweight inline PNG preview when requested format isn't directly displayable
        if fmt not in {"png", "jpg"}:
            preview_cmd = build_virheat_command(
                input_dir,
                output_dir,
                cfg,
                gff3_path=gff3_path,
                staged_scores=staged_scores,
                output_filename="_preview.png",
                executable=executable,
            )
            try:
                prev_proc = subprocess.run(
                    preview_cmd,
                    capture_output=True,
                    text=True,
                    timeout=timeout_sec,
                    check=False,
                )
                prev_path = output_dir / "_preview.png"
                if prev_proc.returncode == 0 and prev_path.is_file():
                    preview_png = prev_path.read_bytes()
            except Exception:
                preview_png = None

        return VirHeatResult(
            success=True,
            plot_bytes=plot_bytes,
            preview_png_bytes=preview_png,
            filename=out_filename,
            mime_type=mime,
            command=cmd,
            stdout=stdout,
            stderr=stderr,
        )
