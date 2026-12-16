"""Dynamic workflow config.yaml schema parsing, diffing, and comment-preserving I/O."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from WorkflowHub.apps.amplicon_flow.core.paths import get_paths
from WorkflowHub.common.io import write_text_atomic

PATH_KEYS = {"sample_sheet", "res_dir", "results_dir"}
DUPLICATED_REGIONS_MAPQ_KEY = "mapping_min_mapq"
_KEY_LINE_RE = re.compile(r"^([A-Za-z0-9_.-]+)\s*:\s*(.*)$")


@dataclass(frozen=True)
class MasterRegulatorSpec:
    """High-level setting that synchronizes related parameters across multiple tools."""

    id: str
    label: str
    description: str
    value_type: str  # "int" or "float"
    target_keys: tuple[str, ...]
    cap_keys: tuple[str, ...] = ()
    min_value: int | float = 0
    max_value: int | float | None = None
    step: int | float = 1


MASTER_REGULATOR_SPECS: tuple[MasterRegulatorSpec, ...] = (
    MasterRegulatorSpec(
        id="base_quality",
        label="Base Quality (Phred)",
        description=(
            "Sets minimum Phred base quality across fastp QC, iVar primer trimming, "
            "iVar consensus, iVar variant calling, and BAMdash coverage "
            "(leaves samtools mpileup -Q unchanged)."
        ),
        value_type="int",
        target_keys=(
            "fastp_min_base_quality",
            "ivar_trim_min_base_quality",
            "consensus_min_base_quality",
            "ivar_variants_min_base_quality",
            "bamdash_min_base_quality",
        ),
        min_value=0,
        max_value=93,
        step=1,
    ),
    MasterRegulatorSpec(
        id="min_depth",
        label="Minimum Depth",
        description=(
            "Sets minimum read depth / coverage threshold across iVar consensus, "
            "LoFreq variant filtering, BAMdash coverage recovery, and ResPro."
        ),
        value_type="int",
        target_keys=(
            "consensus_min_depth",
            "variant_filter_min_depth",
            "bamdash_min_coverage_threshold",
            "respro_min_depth",
        ),
        min_value=0,
        max_value=None,
        step=1,
    ),
    MasterRegulatorSpec(
        id="variant_min_af",
        label="Variant Min Freq",
        description=(
            "Sets minimum variant allele frequency (0–1) for LoFreq variant filtering "
            "and ResPro. If set lower than ivar_variants_min_allele_frequency, "
            "also lowers iVar's caller threshold so variants are not dropped upstream."
        ),
        value_type="float",
        target_keys=(
            "variant_filter_min_allele_frequency",
            "respro_min_allele_frequency",
        ),
        cap_keys=("ivar_variants_min_allele_frequency",),
        min_value=0.0,
        max_value=1.0,
        step=0.01,
    ),
    MasterRegulatorSpec(
        id="consensus_cutoff",
        label="Consensus Cutoffs",
        description=(
            "Sets minimum allele frequency (-t) and insertion frequency (-c) "
            "thresholds (0–1) for iVar consensus calling."
        ),
        value_type="float",
        target_keys=(
            "consensus_min_allele_frequency",
            "consensus_min_insertion_frequency",
        ),
        min_value=0.0,
        max_value=1.0,
        step=0.05,
    ),
)


@dataclass(frozen=True)
class ConfigFieldSpec:
    """Metadata for a single parameter parsed from the workflow's config.yaml."""

    key: str
    default: Any
    help_text: str


@dataclass(frozen=True)
class ConfigSectionSpec:
    """A logical section of parameters parsed from comment headers in workflow config.yaml."""

    title: str
    fields: list[ConfigFieldSpec]


def read_config_yaml(config_path: Path | None = None) -> dict[str, Any]:
    """Read top-level key-value pairs from a YAML file."""
    path = config_path or get_paths().config_file
    if not path.is_file():
        return {}
    with path.open("r", encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


def _extract_inline_comment(value_and_comment: str) -> str:
    """Extract a trailing `# comment` outside quoted strings or brackets."""
    in_single = False
    in_double = False
    depth = 0
    for idx, ch in enumerate(value_and_comment):
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif not in_single and not in_double:
            if ch in "[{":
                depth += 1
            elif ch in "]}" and depth > 0:
                depth -= 1
            elif ch == "#" and depth == 0:
                return value_and_comment[idx + 1 :].strip()
    return ""


def parse_workflow_config_schema(
    workflow_config_path: Path | None = None,
) -> tuple[list[ConfigSectionSpec], dict[str, Any]]:
    """Dynamically parse sections, defaults, and inline help from the workflow's config.yaml."""
    paths = get_paths()
    template_path = workflow_config_path or paths.workflow_config
    if not template_path.is_file():
        template_path = paths.config_file
    if not template_path.is_file():
        return [], {}

    defaults = read_config_yaml(template_path)
    raw_lines = template_path.read_text(encoding="utf-8").splitlines()

    sections: list[ConfigSectionSpec] = []
    current_title: str | None = None
    current_fields: list[ConfigFieldSpec] = []
    pending_comments: list[str] = []
    seen_keys: set[str] = set()

    def _flush_section() -> None:
        nonlocal current_fields
        if current_fields:
            sections.append(ConfigSectionSpec(title=current_title or "General parameters", fields=current_fields))
            current_fields = []

    for line in raw_lines:
        stripped = line.strip()
        if not stripped:
            pending_comments = []
            continue
        if stripped.startswith("#"):
            text = stripped.lstrip("#").strip()
            if text:
                pending_comments.append(text)
            continue

        match = _KEY_LINE_RE.match(line)
        if not match:
            pending_comments = []
            continue

        key, rest = match.group(1), match.group(2)
        if key in PATH_KEYS:
            pending_comments = []
            continue

        if pending_comments:
            new_title = pending_comments[-1]
            if new_title != current_title:
                _flush_section()
                current_title = new_title
            pending_comments = []

        if key in seen_keys:
            continue
        seen_keys.add(key)

        current_fields.append(
            ConfigFieldSpec(
                key=key,
                default=defaults.get(key),
                help_text=_extract_inline_comment(rest),
            )
        )

    _flush_section()
    return sections, defaults


def _config_values_equal(a: Any, b: Any) -> bool:
    """Compare two config values, treating numerically equal int/float scalars as equal."""
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return math.isclose(float(a), float(b), rel_tol=0.0, abs_tol=1e-9)
    return a == b


def diff_configs(
    workflow_defaults: dict[str, Any],
    active_config: dict[str, Any],
) -> dict[str, Any]:
    """Compare active config.yaml against the workflow's base config.yaml (ignoring PATH_KEYS)."""
    modified: dict[str, dict[str, Any]] = {}
    missing_in_active: dict[str, Any] = {}

    for key, default_val in workflow_defaults.items():
        if key in PATH_KEYS:
            continue
        if key not in active_config:
            missing_in_active[key] = default_val
        elif not _config_values_equal(active_config[key], default_val):
            modified[key] = {"default": default_val, "active": active_config[key]}

    only_in_active = {
        key: active_val
        for key, active_val in active_config.items()
        if key not in PATH_KEYS and key not in workflow_defaults
    }

    return {
        "modified": modified,
        "missing_in_active": missing_in_active,
        "only_in_active": only_in_active,
    }


def summarize_config_deviations(
    workflow_defaults: dict[str, Any],
    active_config: dict[str, Any],
) -> dict[str, Any]:
    """Summarize whether active config.yaml deviates from workflow defaults."""
    diff = diff_configs(workflow_defaults, active_config)
    modified = diff["modified"]
    missing = diff["missing_in_active"]
    only_active = diff["only_in_active"]
    results_key = get_results_dir_config_key(workflow_defaults)
    legacy_results_key = "res_dir" if results_key == "results_dir" else "results_dir"
    has_legacy_results_key = (
        legacy_results_key in active_config and legacy_results_key not in workflow_defaults
    )
    total_non_default = len(modified) + len(missing) + len(only_active) + (1 if has_legacy_results_key else 0)
    return {
        "is_default": total_non_default == 0,
        "modified": modified,
        "missing_in_active": missing,
        "only_in_active": only_active,
        "has_legacy_results_key": has_legacy_results_key,
        "modified_count": len(modified),
        "out_of_sync_count": len(missing) + len(only_active) + (1 if has_legacy_results_key else 0),
    }


def _format_yaml_value(val: Any) -> str:
    """Format a top-level YAML scalar or list cleanly on a single line."""
    if isinstance(val, bool):
        return "True" if val else "False"
    if isinstance(val, (int, float)):
        return str(val)
    if isinstance(val, list):
        return json.dumps(val)
    if val is None:
        return "null"
    dumped = yaml.safe_dump(str(val), default_flow_style=True, allow_unicode=True, width=4096).strip()
    if dumped.endswith("\n..."):
        dumped = dumped[:-4].rstrip()
    elif dumped.endswith("..."):
        dumped = dumped[:-3].rstrip()
    return dumped


def update_config_yaml_in_place(
    updates: dict[str, Any],
    config_path: Path | None = None,
    remove_keys: set[str] | None = None,
) -> None:
    """Atomically update top-level keys in config.yaml while preserving comments and layout."""
    target = config_path or get_paths().config_file
    if not target.is_file():
        wf_cfg = get_paths().workflow_config
        seed = wf_cfg.read_text(encoding="utf-8") if wf_cfg.is_file() else ""
        write_text_atomic(target, seed)

    lines = target.read_text(encoding="utf-8").splitlines(keepends=True)
    remaining = dict(updates)
    to_remove = set(remove_keys or set())
    new_lines: list[str] = []

    for line in lines:
        stripped = line.lstrip()
        if not stripped or stripped.startswith("#"):
            new_lines.append(line)
            continue

        key_match = _KEY_LINE_RE.match(line)
        key_name = key_match.group(1) if key_match else None

        if key_name and key_name in to_remove and key_name not in remaining:
            continue

        if key_name and key_name in remaining:
            inline = _extract_inline_comment(key_match.group(2) if key_match else "")
            comment = f" # {inline}" if inline else ""
            val_str = _format_yaml_value(remaining.pop(key_name))
            eol = "\n" if line.endswith("\n") else ""
            new_lines.append(f"{key_name}: {val_str}{comment}{eol}")
        else:
            new_lines.append(line)

    for key, val in remaining.items():
        if new_lines and not new_lines[-1].endswith("\n"):
            new_lines[-1] += "\n"
        new_lines.append(f"{key}: {_format_yaml_value(val)}\n")

    write_text_atomic(target, "".join(new_lines))


def get_results_dir_config_key(workflow_defaults: dict[str, Any] | None = None) -> str:
    """Return the workflow config key used for the output directory ('results_dir' or legacy 'res_dir')."""
    defaults = workflow_defaults if workflow_defaults is not None else read_config_yaml(get_paths().workflow_config)
    if "results_dir" in defaults:
        return "results_dir"
    if "res_dir" in defaults:
        return "res_dir"
    return "results_dir"


def _coerce_regulator_value(spec: MasterRegulatorSpec, raw: Any) -> int | float:
    val: int | float = int(round(float(raw))) if spec.value_type == "int" else float(raw)
    if val < spec.min_value:
        val = spec.min_value
    if spec.max_value is not None and val > spec.max_value:
        val = spec.max_value
    return int(val) if spec.value_type == "int" else round(float(val), 6)


def _values_equal(spec: MasterRegulatorSpec, a: int | float, b: int | float) -> bool:
    if spec.value_type == "int":
        return int(a) == int(b)
    return math.isclose(float(a), float(b), rel_tol=0.0, abs_tol=1e-9)


def resolve_master_regulators(workflow_defaults: dict[str, Any]) -> list[MasterRegulatorSpec]:
    """Return master regulators filtered to keys present in the workflow's base config.yaml."""
    resolved: list[MasterRegulatorSpec] = []
    for spec in MASTER_REGULATOR_SPECS:
        targets = tuple(k for k in spec.target_keys if k in workflow_defaults)
        if not targets:
            continue
        caps = tuple(k for k in spec.cap_keys if k in workflow_defaults)
        resolved.append(
            MasterRegulatorSpec(
                id=spec.id,
                label=spec.label,
                description=spec.description,
                value_type=spec.value_type,
                target_keys=targets,
                cap_keys=caps,
                min_value=spec.min_value,
                max_value=spec.max_value,
                step=spec.step,
            )
        )
    return resolved


def summarize_regulator_state(
    spec: MasterRegulatorSpec,
    effective_config: dict[str, Any],
) -> dict[str, Any]:
    """Inspect whether all target parameters for a master regulator currently agree."""
    values_by_key: dict[str, int | float] = {}
    for key in spec.target_keys:
        raw = effective_config.get(key)
        if raw is None:
            continue
        try:
            values_by_key[key] = _coerce_regulator_value(spec, raw)
        except (TypeError, ValueError):
            continue

    ordered_vals = list(values_by_key.values())
    distinct: list[int | float] = []
    for v in ordered_vals:
        if not any(_values_equal(spec, v, existing) for existing in distinct):
            distinct.append(v)
    distinct.sort()

    representative = ordered_vals[0] if ordered_vals else spec.min_value
    targets_synced = len(distinct) <= 1

    cap_exceeded: list[str] = []
    for cap_key in spec.cap_keys:
        raw_cap = effective_config.get(cap_key)
        if raw_cap is None:
            continue
        try:
            cap_val = _coerce_regulator_value(spec, raw_cap)
        except (TypeError, ValueError):
            continue
        if float(cap_val) > float(representative) + 1e-9:
            cap_exceeded.append(cap_key)

    return {
        "is_synced": targets_synced and not cap_exceeded,
        "targets_synced": targets_synced,
        "value": representative,
        "distinct_values": distinct,
        "values_by_key": values_by_key,
        "cap_exceeded": cap_exceeded,
    }


def build_master_regulator_updates(
    spec: MasterRegulatorSpec,
    new_value: int | float,
    effective_config: dict[str, Any],
) -> dict[str, int | float]:
    """Compute config.yaml key updates for applying a master regulator value."""
    coerced = _coerce_regulator_value(spec, new_value)
    updates: dict[str, int | float] = {key: coerced for key in spec.target_keys}

    for cap_key in spec.cap_keys:
        raw_cap = effective_config.get(cap_key)
        if raw_cap is None:
            continue
        try:
            cap_val = _coerce_regulator_value(spec, raw_cap)
        except (TypeError, ValueError):
            continue
        if float(cap_val) > float(coerced) + 1e-9:
            updates[cap_key] = coerced

    return updates


def build_duplicated_regions_update(
    expect_duplicated: bool,
    workflow_defaults: dict[str, Any],
) -> dict[str, int]:
    """Return the mapping_min_mapq update for the duplicated-regions toggle."""
    if DUPLICATED_REGIONS_MAPQ_KEY not in workflow_defaults:
        return {}
    if expect_duplicated:
        return {DUPLICATED_REGIONS_MAPQ_KEY: 0}
    default_val = workflow_defaults.get(DUPLICATED_REGIONS_MAPQ_KEY, 15)
    try:
        restored = int(default_val)
    except (TypeError, ValueError):
        restored = 15
    return {DUPLICATED_REGIONS_MAPQ_KEY: restored if restored > 0 else 15}


def reset_config_to_workflow_defaults(
    config_path: Path | None = None,
    workflow_config_path: Path | None = None,
) -> dict[str, int]:
    """Reset active config.yaml cleanly to the workflow template while preserving path keys."""
    paths = get_paths()
    target = config_path or paths.config_file
    wf_path = workflow_config_path or paths.workflow_config
    if not wf_path.is_file():
        return {"updated": 0, "removed": 0}

    active = read_config_yaml(target)
    wf_defaults = read_config_yaml(wf_path)
    diff = diff_configs(wf_defaults, active)

    results_key = get_results_dir_config_key(wf_defaults)
    legacy_results_key = "res_dir" if results_key == "results_dir" else "results_dir"

    preserved_paths: dict[str, Any] = {}
    if active.get("sample_sheet"):
        preserved_paths["sample_sheet"] = active["sample_sheet"]
    existing_results = active.get(results_key) or active.get(legacy_results_key)
    if existing_results:
        preserved_paths[results_key] = existing_results

    write_text_atomic(target, wf_path.read_text(encoding="utf-8"))
    if preserved_paths:
        update_config_yaml_in_place(preserved_paths, config_path=target)

    removed = len(diff["only_in_active"]) + (
        1 if legacy_results_key in active and legacy_results_key not in wf_defaults else 0
    )
    updated = len(diff["modified"]) + len(diff["missing_in_active"])
    return {"updated": updated, "removed": removed}


def sync_config_with_workflow_defaults(
    config_path: Path | None = None,
    workflow_config_path: Path | None = None,
    reset_all: bool = False,
    prune_removed: bool = False,
) -> dict[str, int]:
    """Sync active config.yaml with workflow defaults while preserving path keys."""
    if reset_all:
        return reset_config_to_workflow_defaults(
            config_path=config_path,
            workflow_config_path=workflow_config_path,
        )

    paths = get_paths()
    target = config_path or paths.config_file
    wf_path = workflow_config_path or paths.workflow_config
    if not wf_path.is_file():
        return {"updated": 0, "removed": 0}

    active = read_config_yaml(target)
    wf_defaults = read_config_yaml(wf_path)
    diff = diff_configs(wf_defaults, active)

    updates = dict(diff["missing_in_active"])
    remove_keys = set(diff["only_in_active"].keys()) if prune_removed else set()

    # Migrate results directory key name (res_dir <-> results_dir) while keeping its value.
    results_key = get_results_dir_config_key(wf_defaults)
    legacy_results_key = "res_dir" if results_key == "results_dir" else "results_dir"
    if results_key not in active and legacy_results_key in active:
        updates[results_key] = active[legacy_results_key]
    if prune_removed and legacy_results_key in active and legacy_results_key not in wf_defaults:
        remove_keys.add(legacy_results_key)

    if updates or remove_keys:
        update_config_yaml_in_place(updates, config_path=target, remove_keys=remove_keys)
    return {"updated": len(updates), "removed": len(remove_keys)}
