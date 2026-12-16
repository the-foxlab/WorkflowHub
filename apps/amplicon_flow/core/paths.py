"""Configurable workspace paths and run-ID helpers for AmpliconFlow."""

from __future__ import annotations

import argparse
import os
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping, Sequence

from WorkflowHub.common.paths import (
    UI_DIR,
    build_workspace_paths,
    configure_workspace_paths,
    display_run_name,
    load_project_yaml,
    resolve_opt,
    sanitize_run_name,
)

AMPLICON_FLOW_DIR = Path(__file__).resolve().parents[1]
VALID_SAMPLE_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")

_PATH_OPTION_SPECS: tuple[tuple[str, str, str, str], ...] = (
    ("snakefile", "--snakefile", "CVG_SNAKEFILE", "snakefile"),
    ("workflow_config", "--workflow-config", "CVG_WORKFLOW_CONFIG", "workflow_config"),
    ("fastq_dir", "--fastq-dir", "CVG_FASTQ_DIR", "fastq_dir"),
    ("bed_dir", "--bed-dir", "CVG_BED_DIR", "bed_dir"),
    ("respro_dir", "--respro-dir", "CVG_RESPRO_DIR", "respro_dir"),
    ("sample_sheets_dir", "--sample-sheets-dir", "CVG_SAMPLE_SHEETS_DIR", "sample_sheets_dir"),
    ("config_file", "--config-file", "CVG_CONFIG_FILE", "config_file"),
)


@dataclass(frozen=True)
class ProjectPaths:
    """Resolved filesystem paths for the AmpliconFlow pipeline and UI workspace."""

    workspace_root: Path
    snakefile: Path
    workflow_config: Path
    input_dir: Path
    fastq_dir: Path
    ref_dir: Path
    bed_dir: Path
    respro_dir: Path
    sample_sheets_dir: Path
    config_file: Path
    results_dir: Path
    ui_static_link: Path
    ui_runs_dir: Path
    max_cores: int = 45
    snakemake_conda_env: str = "ampliconflow_base"

    def display_rel(self, path: Path) -> str:
        """Return path relative to workspace_root when inside it, else absolute."""
        try:
            return str(path.resolve().relative_to(self.workspace_root.resolve()))
        except ValueError:
            return str(path)


def _default_snakefile(workspace_root: Path) -> Path:
    """Return the default AmpliconFlow Snakefile path, falling back to legacy checkouts."""
    canonical = workspace_root / "pipelines" / "AmpliconFlow" / "workflow" / "Snakefile"
    if canonical.is_file():
        return canonical
    for candidate in (
        workspace_root / "pipelines" / "CVG_Amplicon_Flow" / "workflow" / "Snakefile",
        workspace_root / "pipelines" / "CVG_Amplicon_Flow" / "Snakefile",
    ):
        if candidate.is_file():
            return candidate
    return canonical


def _default_workflow_config(snakefile: Path) -> Path:
    """Derive the workflow's base config.yaml path from the Snakefile location."""
    if snakefile.parent.name == "workflow":
        return snakefile.parent.parent / "config" / "config.yaml"
    nested = snakefile.parent / "config" / "config.yaml"
    if nested.is_file():
        return nested
    return snakefile.parent / "config.yaml"


def _default_snakemake_conda_env() -> str:
    """Return the default Snakemake Conda env, preserving existing legacy env installs."""
    for env_name in ("ampliconflow_base", "cvg_amp_flow_base"):
        for base in (Path.home() / ".conda" / "envs", Path("/opt/miniconda3/envs")):
            if (base / env_name).is_dir():
                return env_name
    return "ampliconflow_base"


def build_project_paths(
    argv: Sequence[str] | None = None,
    env: Mapping[str, str] | None = None,
) -> ProjectPaths:
    """Build ProjectPaths from CLI args > env vars > project YAML > defaults."""
    environ = os.environ if env is None else env
    base = build_workspace_paths(argv=argv, env=environ)
    yaml_cfg = load_project_yaml(argv=argv, env=environ)

    parser = argparse.ArgumentParser(add_help=False)
    for _, flag, _, _ in _PATH_OPTION_SPECS:
        parser.add_argument(flag, default=None)
    parser.add_argument("--max-cores", type=int, default=None)
    parser.add_argument("--snakemake-env", default=None)
    args, _ = parser.parse_known_args(list(argv) if argv is not None else [])

    def _pick(cli_val: Any, env_key: str, yaml_key: str) -> Any:
        for candidate in (cli_val, environ.get(env_key), yaml_cfg.get(yaml_key)):
            if candidate is not None and str(candidate).strip() != "":
                return candidate
        return None

    raw_opts = {
        name: _pick(getattr(args, name), env_key, yaml_key)
        for name, _, env_key, yaml_key in _PATH_OPTION_SPECS
    }

    snakefile = resolve_opt(
        raw_opts["snakefile"],
        base.workspace_root,
        _default_snakefile(base.workspace_root),
    )
    amplicon_input_dir = base.input_dir / "amplicon_flow"
    defaults: dict[str, Path] = {
        "workflow_config": _default_workflow_config(snakefile),
        "fastq_dir": amplicon_input_dir / "fastq_files",
        "bed_dir": amplicon_input_dir / "bed_files",
        "respro_dir": amplicon_input_dir / "respro_databases",
        "sample_sheets_dir": amplicon_input_dir / "sample_sheets",
        "config_file": amplicon_input_dir / "config.yaml",
    }
    resolved = {
        key: resolve_opt(raw_opts[key], base.workspace_root, default_path)
        for key, default_path in defaults.items()
    }

    raw_max_cores = _pick(args.max_cores, "CVG_MAX_CORES", "max_cores")
    try:
        max_cores = max(1, int(raw_max_cores)) if raw_max_cores is not None else 45
    except (TypeError, ValueError):
        max_cores = 45

    raw_snakemake_env = _pick(args.snakemake_env, "CVG_SNAKEMAKE_ENV", "snakemake_conda_env")
    snakemake_conda_env = (
        str(raw_snakemake_env).strip()
        if raw_snakemake_env is not None
        else _default_snakemake_conda_env()
    )

    return ProjectPaths(
        workspace_root=base.workspace_root,
        snakefile=snakefile,
        input_dir=amplicon_input_dir,
        ref_dir=base.ref_dir,
        results_dir=base.results_dir,
        ui_static_link=UI_DIR / "static",
        ui_runs_dir=base.ui_runs_dir,
        max_cores=max_cores,
        snakemake_conda_env=snakemake_conda_env,
        **resolved,
    )


_ACTIVE_PATHS: ProjectPaths = build_project_paths()


def configure_paths(
    argv: Sequence[str] | None = None,
    env: Mapping[str, str] | None = None,
) -> ProjectPaths:
    """Configure active AmpliconFlow paths and shared workspace paths at app startup."""
    global _ACTIVE_PATHS
    configure_workspace_paths(argv=argv, env=env)
    _ACTIVE_PATHS = build_project_paths(argv=argv, env=env)
    return _ACTIVE_PATHS


def get_paths() -> ProjectPaths:
    """Return active AmpliconFlow ProjectPaths."""
    return _ACTIVE_PATHS


def make_run_id(
    base_name: str,
    results_root: Path | None = None,
    ui_runs_dir: Path | None = None,
) -> str:
    """Generate a unique run ID (<base_name>__YYYYMMDD_HHMMSS) shared by results and .runs."""
    p = get_paths()
    res_dir = results_root or p.results_dir
    runs_dir = ui_runs_dir or p.ui_runs_dir
    base = sanitize_run_name(display_run_name(base_name))
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    candidate = f"{base}__{stamp}"
    counter = 1
    while (res_dir / candidate).exists() or (runs_dir / candidate).exists():
        candidate = f"{base}__{stamp}_{counter}"
        counter += 1
    return candidate
