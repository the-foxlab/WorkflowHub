"""Shared workspace path configuration, run-name helpers, and run directory discovery."""

from __future__ import annotations

import argparse
import os
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping, Sequence

import yaml

from WorkflowHub.common.io import sanitize_slug

UI_DIR = Path(__file__).resolve().parents[1]
DEFAULT_WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
RUN_ID_SUFFIX_RE = re.compile(r"__\d{8}_\d{6}(?:_\d+)?$")
RESERVED_RESULT_DIRS = frozenset({"references", ".snakemake", "logs", "_ui_exports"})


@dataclass(frozen=True)
class WorkspacePaths:
    """Shared filesystem roots used across FoxLab WorkflowHub apps."""

    workspace_root: Path
    input_dir: Path
    ref_dir: Path
    results_dir: Path
    ui_runs_dir: Path

    def display_rel(self, path: Path) -> str:
        """Return path relative to workspace_root when inside it, else absolute."""
        try:
            return str(path.resolve().relative_to(self.workspace_root.resolve()))
        except ValueError:
            return str(path)


def resolve_opt(value: str | Path | None, base: Path, default: Path) -> Path:
    if value is None or str(value).strip() == "":
        return default
    p = Path(str(value)).expanduser()
    return p if p.is_absolute() else base / p


def load_project_yaml(
    argv: Sequence[str] | None = None,
    env: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Load optional --project-config / WORKFLOWHUB_PROJECT_CONFIG YAML mapping."""
    environ = os.environ if env is None else env
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--project-config", default=None)
    args, _ = parser.parse_known_args(list(argv) if argv is not None else [])
    cfg_path = args.project_config or environ.get("WORKFLOWHUB_PROJECT_CONFIG")
    if cfg_path:
        cfg_file = Path(cfg_path).expanduser()
        if cfg_file.is_file():
            return yaml.safe_load(cfg_file.read_text(encoding="utf-8")) or {}
    return {}


def build_workspace_paths(
    argv: Sequence[str] | None = None,
    env: Mapping[str, str] | None = None,
) -> WorkspacePaths:
    """Resolve shared workspace paths from CLI args > env vars > project YAML > defaults."""
    environ = os.environ if env is None else env
    yaml_cfg = load_project_yaml(argv=argv, env=environ)

    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--workspace-root", default=None)
    parser.add_argument("--input-dir", default=None)
    parser.add_argument("--ref-dir", default=None)
    parser.add_argument("--results-dir", default=None)
    args, _ = parser.parse_known_args(list(argv) if argv is not None else [])

    def _pick(cli_val: Any, env_key: str, yaml_key: str) -> Any:
        for candidate in (cli_val, environ.get(env_key), yaml_cfg.get(yaml_key)):
            if candidate is not None and str(candidate).strip() != "":
                return candidate
        return None

    workspace_root = resolve_opt(
        _pick(args.workspace_root, "WORKFLOWHUB_WORKSPACE_ROOT", "workspace_root"),
        Path.cwd(),
        DEFAULT_WORKSPACE_ROOT,
    ).resolve()
    input_dir = resolve_opt(
        _pick(args.input_dir, "WORKFLOWHUB_INPUT_DIR", "input_dir"),
        workspace_root,
        workspace_root / "input",
    )
    ref_dir = resolve_opt(
        _pick(args.ref_dir, "WORKFLOWHUB_REF_DIR", "ref_dir"),
        workspace_root,
        input_dir / "amplicon_flow" / "fasta_references",
    )
    results_dir = resolve_opt(
        _pick(args.results_dir, "WORKFLOWHUB_RESULTS_DIR", "results_dir"),
        workspace_root,
        workspace_root / "results" / "amplicon_flow",
    )
    return WorkspacePaths(
        workspace_root=workspace_root,
        input_dir=input_dir,
        ref_dir=ref_dir,
        results_dir=results_dir,
        ui_runs_dir=UI_DIR / ".runs",
    )


_ACTIVE_WORKSPACE: WorkspacePaths = build_workspace_paths()


def configure_workspace_paths(
    argv: Sequence[str] | None = None,
    env: Mapping[str, str] | None = None,
) -> WorkspacePaths:
    """Configure shared WorkspacePaths once at Hub startup."""
    global _ACTIVE_WORKSPACE
    _ACTIVE_WORKSPACE = build_workspace_paths(argv=argv, env=env)
    return _ACTIVE_WORKSPACE


def get_workspace_paths() -> WorkspacePaths:
    """Return active shared WorkspacePaths."""
    return _ACTIVE_WORKSPACE


def sanitize_run_name(name: str) -> str:
    """Sanitize a run name for safe directory and file naming."""
    return sanitize_slug(
        name,
        lower=False,
        allow_dot=True,
        fallback=f"run_{datetime.now().strftime('%Y%m%d_%H%M%S')}",
    )


def display_run_name(folder_or_id: str) -> str:
    """Strip the internal appended run ID suffix for clean UI display."""
    cleaned = RUN_ID_SUFFIX_RE.sub("", folder_or_id.strip())
    return cleaned or folder_or_id


def is_dedicated_run_dir(child: Path) -> bool:
    """Return True if a directory under results_dir represents a dedicated run folder."""
    if not child.is_dir() or child.name in RESERVED_RESULT_DIRS:
        return False
    if (child / f"{child.name}.consensus.fasta").is_file() or (child / f"{child.name}.bam").is_file():
        return False
    if (
        (child / "report_summary.html").is_file()
        or (child / "references").is_dir()
        or (child / "logs").is_dir()
    ):
        return True
    try:
        return any(
            (sub / f"{sub.name}.consensus.fasta").is_file()
            or (sub / f"{sub.name}.bam").is_file()
            or (sub / f"{sub.name}.vcf").is_file()
            for sub in child.iterdir()
            if sub.is_dir()
        )
    except OSError:
        return False


def run_mtime(path: Path) -> float:
    report = path / "report_summary.html"
    try:
        return report.stat().st_mtime if report.is_file() else path.stat().st_mtime
    except OSError:
        return 0.0


def discover_result_directories(results_root: Path | None = None) -> list[dict[str, Any]]:
    """Find completed or in-progress run output directories under results_dir."""
    root = results_root or get_workspace_paths().results_dir
    found: list[dict[str, Any]] = []
    if not root.is_dir():
        return found

    def _summarize(path: Path, display_label: str, is_legacy_root: bool = False) -> dict[str, Any] | None:
        report = path / "report_summary.html"
        sample_dirs = [
            d
            for d in path.iterdir()
            if d.is_dir()
            and d.name not in RESERVED_RESULT_DIRS
            and not (is_legacy_root and is_dedicated_run_dir(d))
            and (any(d.glob("*.consensus.fasta")) or any(d.glob("*.vcf")))
        ]
        if not report.is_file() and not sample_dirs:
            return None
        return {
            "label": display_label,
            "folder_name": path.name,
            "is_legacy_root": is_legacy_root,
            "path": path,
            "has_report": report.is_file(),
            "report_path": report if report.is_file() else None,
            "sample_count": len(sample_dirs),
            "mtime": run_mtime(path),
        }

    for child in root.iterdir():
        if is_dedicated_run_dir(child):
            summary = _summarize(child, display_run_name(child.name))
            if summary:
                found.append(summary)

    root_summary = _summarize(root, f"{root.name} (default root)", is_legacy_root=True)
    if root_summary:
        found.append(root_summary)

    found.sort(key=lambda item: item["mtime"], reverse=True)
    return found
